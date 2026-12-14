"""Replay newly received CLS/Jin10 reports against the constituent lists known before each noon."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

import pandas as pd
import pyarrow.parquet as pq

from workspace_paths import PROJECT_ROOT


TZ = timezone(timedelta(hours=8))
SOURCE_FILE = re.compile(r"(article|tele|flash|news)_(\d{8})\.json$")
TICKER = re.compile(r"[（(](\d{6})\.(SH|SZ|BJ)[)）]", re.I)
ANNOUNCE = r"(?:发布(?:公告|业绩|财报|报告)|公告|披露|在投资者互动平台(?:表示|回复)|在互动平台(?:表示|回复))"
VENUE = re.compile(r"港股|港交所|恒生|美股|纳斯达克|标普|道琼斯|台股|台湾加权|日经|韩股|欧洲股市")
PRODUCT = re.compile(r"ETF|联接基金|股指期货|指数期货|股指期权", re.I)
FORECAST = re.compile(r"有望|预计|可能|或将|预测|如果|假如|若能|配置价值|建议布局")
MOVE = (r"(?:指数)?(?:今日|盘中|早盘|盘初|开盘|盘前|午间|午盘|午后|半日|全天|尾盘|收盘|现|一度|集体|"
        r"再度|逆势|持续|小幅|大幅|短线|震荡|异动|反复|整体|强势|快速|加速|冲高回落|高开高走|低开低走|"
        r"表现|股)?(?:盘中|震荡|异动|持续|集体|午间|半日|一度|收盘|再度)?"
        r"(?:涨(?:幅居前|幅扩大|势扩大|超|逾|近|[0-9]|停潮)|跌(?:幅居前|幅扩大|势扩大|超|逾|近|[0-9])|"
        r"上涨|下跌|收涨|收跌|翻红|翻绿|拉升|上扬|走高|回升|走强|走弱|下挫|下探|下行|回落|"
        r"反弹|活跃|领涨|领跌|冲高|高开|低开|平开|飘红|飘绿)[0-9.％%]*")
ACTION = re.compile(MOVE)
DATED_ACTION = re.compile(r"(?:[0-1]?\d月[0-3]?\d日(?:\((?:周|星期)[一二三四五六日天]\))?)?(?:日内)?"+MOVE)
BOARD_MARK = re.compile(r"(概念(?:板块)?|板块|行业)(?=" + MOVE + r")")
CONTEXT_PREFIX = re.compile(r"(?:开盘|早盘|盘初|盘中|午间|午盘|盘面上|午后|尾盘|收盘|今日|昨日|周[一二三四五]|中国|A股|两市|方面|电|日讯|带动|与此同时)+$")
DOMESTIC_INDEX = re.compile(r"^(?:沪|深证|深成|深综|上证|国证|中证|北证|创业板|科创|央视|巨潮)")
PUNCT = re.compile(r"[\s、，。；：,;:!?！？【】|｜]")
LEAD_CHARS = 650
INDEX_ALIASES = {
    "沪指": "16:1A0001", "沪综指": "16:1A0001", "上证综指": "16:1A0001",
    "上证综合指数": "16:1A0001", "深成指": "32:399001", "深证成份指数": "32:399001",
    "创业板指数": "32:399006", "北证50指数": "144:899050",
}
BARE = {"沪深300", "创业板指", "沪指", "上证综指", "沪综指", "深成指", "深证成指", "上证50",
        "科创50", "科创综指", "北证50", "中证500", "中证1000", "中证2000", "国证2000", "中证A500"}
REVIEW = PROJECT_ROOT / "data/info_scope_audit/20261125/mapping_facts.parquet"


def stamp(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(TZ)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def token(value):
    return sha256(value.encode()).hexdigest()


def key(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text))).upper()

def board_names(name):
    label=key(name)
    stripped=re.sub(r"(?:概念板块|概念|板块)$","",label)
    return {n for n in (label,stripped) if len(n)>=2}


def evidence(doc, field, quote, start=None):
    pos = doc[field].find(quote) if start is None else start
    if pos < 0:
        raise ValueError("Missing source span")
    return dict(document_id=doc["document_id"], source=doc["source"], file=doc["file"], row=doc["row"],
                field=field, start=pos, end=pos+len(quote), quote=quote, url=doc["url"],
                body_sha256=doc["body_sha256"], published_at=doc["published_at"], available_at=doc["available_at"])


def inventory(days, master):
    """Scan by receipt time, including backfills stored under an older publication date."""
    sessions = json.loads((PROJECT_ROOT / "config/calendars/xshg-2019-2026.json").read_text())["sessions"]
    noons = [stamp(d + "T12:00:00+08:00") for d in sessions]
    close = noons[sessions.index(days[-1])]
    low = noons[sessions.index(days[0])-1]
    by_symbol = {r.symbol: r.stock_name for r in master.itertuples()}
    bindings, docs, counts = {}, {}, Counter()
    earlier_versions=set()
    filenames = {}
    for path in sorted((PROJECT_ROOT / "data/raw_news").glob("*/*.json")):
        m = SOURCE_FILE.fullmatch(path.name)
        if not m or m[2] > close.strftime("%Y%m%d"):
            continue
        rel = path.relative_to(PROJECT_ROOT).as_posix()
        source = path.parent.name
        data = path.read_bytes()
        relevant = False
        for n,r in enumerate(json.loads(data)):
            if not r.get("published_at_utc") or not r.get("first_received_at"):
                counts["raw_rows_without_publication_or_receipt"] += 1
                continue
            pub = stamp(r["published_at_utc"])
            avail = max(pub, stamp(r["first_received_at"]))
            if r.get("supersedes_record_id") and r.get("recorded_at"):
                avail=max(avail,stamp(r["recorded_at"]))
            if avail >= close:
                continue
            body = r.get("body") or ""
            did = r["document_id"]
            # A dated literal name/ticker binds the label without a later stock master name inference.
            for match in TICKER.finditer(body):
                sym = ".".join(match.groups()).upper()
                name = by_symbol.get(sym)
                if name and body[:match.start()].endswith(name):
                    bkey = (key(name), sym)
                    if bkey not in bindings or avail < bindings[bkey][0]:
                        bindings[bkey] = (avail, dict(document_id=did, file=rel, row=n, quote=name+match[0],
                            start=match.start()-len(name),end=match.end(),field="body",symbol=sym,stock_name=name,
                            body_sha256=token(body),published_at=pub.isoformat(),available_at=avail.isoformat()))
            title = r.get("headline") or ""
            identifier = (did, token(title+"\0"+body))
            if avail < low:
                earlier_versions.add(identifier)
                continue
            relevant = True
            counts["physical_in_window"] += 1
            body_digest = token(body)
            if identifier in docs and docs[identifier]["time"] <= avail:
                continue
            docs[identifier] = dict(document_id=did, revision=identifier[1], file=rel, row=n, source=source,
                                    url=r.get("source_url"), headline=title, body=body[:LEAD_CHARS],
                                    body_sha256=body_digest, time=avail, published_at=pub.isoformat(),
                                    available_at=avail.isoformat(), trade_date=sessions[bisect_right(noons,avail)],
                                    from_earlier_publication=pub<low)
        if relevant:
            filenames[rel] = sha256(data).hexdigest()
    retained=[d for k,d in docs.items() if k not in earlier_versions]
    return sorted(retained, key=lambda d:(d["time"], d["document_id"], d["revision"])), bindings, counts, filenames


def write_bindings(stage,master,bindings):
    known=master.groupby(["stock_name","symbol"]).stock_id.unique().to_dict()
    rows=[]
    for _,ev in bindings.values():
        ids=known.get((ev["stock_name"],ev["symbol"]),[])
        if len(ids)!=1:continue
        row={**ev,"stock_id":ids[0],"source_file":ev["file"],"source_row":ev["row"]}
        del row["file"],row["row"]
        rows.append(row)
    pd.DataFrame(rows).sort_values(["stock_name","symbol"]).to_parquet(
        stage/"news_name_ticker_bindings.parquet",index=False,compression="zstd")


class Targets:
    def __init__(self, stage, base, stock_days, bindings, master):
        cat = pd.read_parquet(stage/"noon_roster_catalog.parquet")
        self.daily = pd.read_parquet(stage/"noon_roster_daily.parquet").set_index(["trade_date","scope_id"])
        self.memberfile = stage/"noon_roster_members.parquet"
        self.marketfile = stage/"noon_stock_identity.parquet"
        self.board, self.index = defaultdict(set), defaultdict(set)
        self.boards_by_suffix = defaultdict(list)
        self.by_symbol = master.drop_duplicates(["stock_id","symbol","stock_name"]).set_index(["stock_id","symbol","stock_name"]).to_dict("index")
        self.names = defaultdict(set)
        for r in master.itertuples():
            self.names[key(r.stock_name)].add(r.stock_id)
        self.stocks = {d: g.set_index("stock_id") for d,g in stock_days.groupby("day")}
        self.bindings=bindings
        self.index_groups = defaultdict(set)
        self.group_known_at={}
        self.missing=set(cat.loc[cat.globally_excluded | cat.missing_index,"scope_id"])
        for row in cat.itertuples():
            name,sid = key(row.scope_name),row.scope_id
            if not name or name == "NAN": continue
            if row.scope_type=="index" or re.match(r"^(16|32|144):",sid):
                if pd.notna(row.economic_index_key):
                    self.index_groups[row.economic_index_key].add(sid)
                    known_at=getattr(row,"economic_index_key_known_at",None)
                    if pd.notna(known_at):
                        self.group_known_at[row.economic_index_key]=max(stamp(known_at),
                            self.group_known_at.get(row.economic_index_key,stamp(known_at)))
                for alias in {name,*(key(a) for a in row.aliases)}:
                    if not DOMESTIC_INDEX.match(alias):continue
                    self.index[alias].add(sid)
                    if not alias.endswith("指数"): self.index[alias+"指数"].add(sid)
            elif sid.startswith(("概念/","行业/","风格/","地域/")):
                for name in board_names(name):self.board[name].add(sid)
        source_names=self.daily.reset_index()[["scope_id","scope_name_at_source"]].dropna().drop_duplicates()
        for sid,name in source_names.itertuples(index=False,name=None):
            if sid.startswith(("概念/","行业/","风格/","地域/")):
                for n in board_names(name):self.board[n].add(sid)
        for name in self.board:
            if len(name)>=2: self.boards_by_suffix[name[-1]].append(name)
        for name,ids in INDEX_ALIASES.items(): self.index[key(name)].add(ids)
        self.index_re = re.compile("|".join(re.escape(n) for n in sorted(
            (n for n in self.index if n.endswith("指数") or n in BARE),key=len,reverse=True)) or r"(?!)")

    def choose(self, day, ids, typ):
        ids=sorted(ids)
        if len(ids)==1:return ids[0]
        noon=stamp(day+"T12:00:00+08:00")
        if typ=="index" and any(set(ids)<=g and k in self.group_known_at and self.group_known_at[k]<noon
                                for k,g in self.index_groups.items()):
            return next((q for q in ids if (day,q) in self.daily.index and self.daily.at[(day,q),"eligible"]),ids[0])
        return None

    def binding(self,doc,sid,label=None):
        day=doc["trade_date"]
        if sid not in self.stocks[day].index:return None,None
        current=self.stocks[day].loc[sid]; sym=current.symbol; label=label or current.stock_name
        r=self.by_symbol.get((sid,sym,label))
        if r is None:return None,None
        name=key(label)
        cutoff=stamp(day+"T12:00:00+08:00")
        binding=self.bindings.get((name,sym))
        if binding and binding[0]<cutoff:
            return "dated_name_ticker_in_source",binding[1]
        if r["name_valid_from"] and str(r["name_valid_from"])<=day and (not pd.notna(r["name_valid_to"]) or day<str(r["name_valid_to"])) and stamp(r["available_at"])<cutoff:
            return "dated_security_master",dict(symbol=sym,name=label,available_at=r["available_at"])
        return None,None

    def membership_for(self,observations):
        days=defaultdict(set)
        for obs in observations:
            if obs["scope_type"] in {"board","region","index"} and obs["scope_id"]:
                days[obs["trade_date"]].add(obs["scope_id"])
        result={}
        for day,ids in days.items():
            part=pq.read_table(self.memberfile,columns=["scope_id","stock_id","symbol","stock_available_at"],
                filters=[("trade_date","=",day),("scope_id","in",list(ids))]).to_pandas()
            for sid,g in part.groupby("scope_id"):
                result[day,sid]=g[["stock_id","symbol","stock_available_at"]].to_dict("records")
        return result


def local_subject(prefix):
    return not prefix or bool(PUNCT.fullmatch(prefix[-1])) or bool(CONTEXT_PREFIX.search(prefix))


def move_spans(text, targets):
    """Only a named basket as grammatical subject of a reported price/breadth movement."""
    clean=unicodedata.normalize("NFKC",text).upper()
    if len(clean)!=len(text):return  # offsets must always refer to original characters
    for match in targets.index_re.finditer(clean):
        tail=DATED_ACTION.match(clean,match.end())
        if tail and local_subject(clean[:match.start()]):
            yield "index",targets.index[match[0]],match.start(),tail.end(),match[0]
    for marker in BOARD_MARK.finditer(clean):
        head=clean[:marker.start()]
        if not head:continue
        tail=ACTION.match(clean,marker.end())
        candidates=[n for n in targets.boards_by_suffix.get(head[-1],()) if head.endswith(n) and local_subject(head[:-len(n)])]
        if not candidates:continue
        name=max(candidates,key=len); ids=targets.board[name]
        if marker[0].startswith("概念"):
            ids={q for q in ids if q.startswith("概念/")}
        if marker[0]=="行业":ids={q for q in ids if q.startswith("行业/")}
        if ids:yield "board",ids,marker.start()-len(name),tail.end(),name


def headline(text):
    m=re.match(r"^[【\[]([^】\]]+)[】\]]",text)
    if m:return m[1]
    return text.strip()


def issuer_subject(doc,targets):
    h=headline(doc["headline"])
    found=re.match(r"^([^：:，,。；;\s]{2,16})[：:]",h)
    if not found:return None
    label=found[1];ids=targets.names.get(key(label))
    if not ids:return None
    # A broker/quoted analyst in a title is a source; require a disclosure verb in the report itself.
    text=doc["body"]; offset=text.find("】")+1 if text.startswith("【") and "】" in text else 0
    match=re.search(re.escape(label)+r"(?:[（(]\d{6}\.(?:SH|SZ|BJ)[)）])?"+ANNOUNCE,text[offset:],re.I)
    if not match:return None
    return ids, (h, label, evidence(doc,"body",match[0],offset+match.start()))


class Replay:
    def __init__(self,targets,docs,*,clock_field="available_at"):
        self.targets=targets
        self.clock_field=clock_field
        self.docs=docs
        self.by_doc=defaultdict(list)
        for d in docs:self.by_doc[d["document_id"]].append(d)
        self.items={}
        self.covered=defaultdict(set)
        self.decisions=defaultdict(set)

    def add(self,day,typ,sid,criterion,claim,ev,*,group=None,status=None,unit=None,
            published_label_at=None,relation=None,identity=None,candidates=()):
        if not ev:return
        ev=sorted(ev,key=lambda e:stamp(e[self.clock_field]))
        if any(stamp(e[self.clock_field])>=stamp(day+"T12:00:00+08:00") for e in ev):
            raise ValueError(f"News evidence {self.clock_field} is at or after the cutoff")
        oid="news_"+token(group or "|".join([day,typ,sid or "",criterion,claim]))[:28]
        obs=self.items.get(oid)
        for e in ev:
            did=e["document_id"]
            self.covered[did].add((typ,sid))
            self.decisions[did].add(oid)
        if obs:
            if obs["trade_date"]!=day:return
            keys={(x["document_id"],x["field"],x["start"],x["end"]) for x in obs["spans"]}
            for e in ev:
                if (e["document_id"],e["field"],e["start"],e["end"]) not in keys:
                    obs["spans"].append(e)
            if unit and unit not in obs["unit_ids"]:obs["unit_ids"].append(unit)
            return
        self.items[oid]=dict(trade_date=day,observation_id=oid,scope_type=typ,scope_id=sid,
            rule=criterion,relation=relation,status=status,claim=claim,spans=ev,unit_ids=[unit] if unit else [],
            candidate_scope_ids=sorted(candidates),reviewed_label_available_at=published_label_at,
            identity_basis=identity[0] if identity else None,
            identity_evidence_json=encoded(identity[1]) if identity and identity[1] else None)

    def legacy(self,base,*,units=None,shared=None):
        if units is None:
            units=pd.read_parquet(base/"news_unit_lineage.parquet")
        for r in units.itertuples():
            raw=json.loads(r.evidence_json)
            ev=[]
            for e in raw:
                did=e["news_id"]
                matches=[d for d in self.by_doc.get(did,[]) if d["time"]<stamp(r.trade_date+"T12:00:00+08:00")
                         and (not e.get("body_sha256") or e["body_sha256"]==d["body_sha256"])]
                if not matches:continue
                doc=matches[0]
                ev.append(dict(document_id=did,source=doc["source"],file=doc["file"],row=doc["row"],url=doc["url"],
                    body_sha256=doc["body_sha256"],published_at=doc["published_at"],available_at=doc["available_at"],
                    field={"full_text":"body"}.get(e["field"],e["field"]),start=e["start"],end=e["end"],quote=e["quote"]))
            if not ev:continue
            typ="industry" if r.scope_level.startswith("industry") else r.scope_level
            restriction=pd.notna(r.projection_restriction)
            for sid in r.scope_targets:
                ident=None
                if typ=="stock":
                    cited=next((e["identity"] for e in raw if e.get("identity")),None)
                    active=self.targets.stocks[r.trade_date]
                    symbol=active.at[sid,"symbol"] if sid in active.index else None
                    if cited and symbol and (cited.get("symbol")==symbol or symbol in cited.get("quote","")) and stamp(cited["available_at"])<stamp(r.trade_date+"T12:00:00+08:00"):
                        ident=("original_unit_dated_issuer_identity",cited)
                    else:
                        ident=self.targets.binding(doc,sid)
                derived=r.derived_available_at if pd.notna(r.derived_available_at) else None
                self.add(r.trade_date,typ,sid,"original_"+r.origin,ev[0]["quote"],ev,
                    group=r.score_group_id+"|"+typ+"|"+sid,status="restricted_subgroup" if restriction else None,
                    unit=r.unit_id,published_label_at=derived,
                    relation="issuer_fact" if typ=="stock" else "formal_"+r.scope_level+"_context",identity=ident)
        if shared is None:
            shared=pd.read_parquet(base/"shared_scope_observations.parquet")
        for r in shared.itertuples():
            typ={"theme":"board","region":"region","index":"index"}[r.native_scope]
            sid=r.lookup_id if typ!="index" else {"指数/000688":"16:1B0688"}[r.lookup_id]
            ev=json.loads(r.evidence_json)
            native=[]
            for e in ev:
                for d in self.by_doc.get(e["document_id"],[]):
                    if d["body_sha256"]==e["body_sha256"] and d["trade_date"]==r.trade_date:
                        native.append(evidence(d,e["field"],e["quote"],e["start"]))
                        break
            self.add(r.trade_date,typ,sid,"original_shared",ev[0]["quote"],native,
                group=r.observation_id,unit=r.observation_id,relation=r.lookup_basis)

    def review_gaps(self):
        audit=pd.read_parquet(REVIEW,filters=[("layer","=","review_1123")])
        outside=0
        for r in audit.itertuples():
            admitted=[d for did in r.document_ids for d in self.by_doc.get(did,[])]
            if not admitted:
                outside+=1
                continue
            for target in json.loads(r.targets_json):
                docs={d["document_id"]:d for d in admitted}
                ev=[]
                for source in json.loads(r.evidence_json):
                    d=docs.get(source["document_id"])
                    if not d or d["body_sha256"]!=source["sha256"]:continue
                    ev.append(evidence(d,source["field"],source["quote"],source["start"]))
                if not ev:continue
                day=docs[ev[0]["document_id"]]["trade_date"]
                gap="research_lookup_only" if target.get("role")=="research_lookup" else None
                if gap is None and stamp(r.mapping_known_at)>=stamp(day+"T12:00:00+08:00"):
                    gap="review_decision_after_news_cutoff"
                self.add(day,target["level"],target["id"],"prior_scope_review",r.summary,ev,
                         group=r.key+"|"+target["id"],status=gap,unit=r.unit_id,
                         relation=r.relation,published_label_at=r.mapping_known_at)
        return outside

    def scan(self):
        t=self.targets
        for doc in self.docs:
            did=doc["document_id"];day=doc["trade_date"];h=doc["headline"]
            issuer=issuer_subject(doc,t)
            if issuer:
                ids,(title,label,span)=issuer
                for sid in ids if len(ids)==1 else [None]:
                    if ("stock",sid) in self.covered[did]:continue
                    ident=t.binding(doc,sid,label) if sid else None
                    self.add(day,"stock",sid,"issuer_disclosure_subject",title,[evidence(doc,"headline",title),span],
                        group="issuer|"+str(sid)+"|"+doc["published_at"][:10]+"|"+key(title),
                        status="ambiguous_security" if not sid else None,
                        relation="issuer_fact",identity=ident,candidates=ids if sid is None else ())
            for field in ["headline","body"]:
                text=doc[field]
                for typ,candidates,start,end,matched_name in move_spans(text,t):
                    left=max([text.rfind(p,0,start) for p in "。；；！？\n"]+[0])
                    prefix=text[left:start]
                    if FORECAST.search(prefix[-28:]):continue
                    if PRODUCT.search(h):
                        # A cash-index/board sentence may coexist with a separate ETF report.
                        # Admit only an independent sentence or clause with its own named subject.
                        clause=re.split("[，,。；;：:【】]",prefix)[-1]
                        if PRODUCT.search(clause) or re.match(r"(?:时|后若|的话|的情况下)",text[end:]):continue
                    if typ=="board" and VENUE.search(h+" "+text[max(0,start-65):end]) and not re.search("A股|沪深",prefix[-30:]):
                        continue
                    sid=t.choose(day,candidates,typ)
                    reason="ambiguous_scope_name" if not sid else None
                    if typ=="board" and sid and (day,sid) in t.daily.index:
                        ref=t.daily.loc[(day,sid)]
                        if ref.eligible and (pd.isna(ref.scope_name_at_source) or matched_name not in board_names(ref.scope_name_at_source)):
                            reason="board_name_unverified_at_noon"
                    if (typ,sid) in self.covered[did]:continue
                    if not sid and not candidates:continue
                    span=evidence(doc,field,text[start:end],start)
                    bucket=stamp(doc["published_at"]).hour
                    session="am" if bucket<12 else "pm" if bucket<15 else "close"
                    self.add(day,typ,sid,"reported_basket_move",span["quote"],[span],
                        group="move|"+str(sid or sorted(candidates))+"|"+doc["published_at"][:10]+"|"+session+"|"+key(span["quote"]),
                        status=reason,candidates=candidates if sid is None else (),
                        relation="index_market_observation" if typ=="index" else "same_name_THS_board_context")

    def edges(self):
        t=self.targets; links=[]
        constituents=t.membership_for(self.items.values())
        for obs in self.items.values():
            day,sid,typ=obs["trade_date"],obs["scope_id"],obs["scope_type"]
            used,version,available=[],None,None
            if obs["status"] is None:
                if typ in ("board","region","index"):
                    if typ=="index" and sid in t.missing:
                        obs["status"]="missing_or_excluded_index"
                    elif (day,sid) not in t.daily.index:
                        obs["status"]="no_historical_roster"
                    else:
                        ref=t.daily.loc[(day,sid)]
                        if ref.eligible:
                            used=constituents.get((day,sid),[])
                            version=ref.version_id;available=ref.available_at
                        else:obs["status"]=str(ref.status)
                elif typ=="stock":
                    stocks=t.stocks[day]
                    if sid in stocks.index and obs["identity_basis"]:
                        info=json.loads(obs["identity_evidence_json"])
                        available=info["available_at"]
                        used=[dict(stock_id=sid,symbol=stocks.at[sid,"symbol"])]
                    else:obs["status"]="issuer_identity_unavailable_at_noon"
                elif typ=="market":
                    used=pq.read_table(t.marketfile,columns=["stock_id","symbol","stock_available_at"],
                        filters=[("trade_date","=",day)]).to_pylist()
                    version="noon_stock_identity"
                    if not used:obs["status"]="unavailable_stock_snapshot"
                elif typ=="industry":
                    stocks=t.stocks[day]
                    cutoff=pd.Timestamp(day+"T12:00:00+08:00")
                    eligible=stocks[pd.to_datetime(stocks.stock_available_at,utc=True,format="mixed")<cutoff]
                    eligible=eligible[(eligible[["industry_l1_id","industry_l2_id","industry_l3_id"]]==sid).any(axis=1) &
                        (pd.to_datetime(eligible.industry_available_at,utc=True,format="mixed")<cutoff)]
                    used=eligible.reset_index()[["stock_id","symbol","stock_available_at","industry_available_at"]].to_dict("records")
                    version="prior_month_stock_day"
                    if not used:obs["status"]="unavailable_stock_or_SW_snapshot"
                else:
                    raise ValueError("Unknown news scope "+typ)
            if used:
                obs["status"]="mapped"
                for r in used:
                    at=available or r.get("stock_available_at")
                    if available and r.get("stock_available_at"):at=max(stamp(available),stamp(r["stock_available_at"])).isoformat()
                    if typ=="industry":at=max(stamp(at),stamp(r["industry_available_at"])).isoformat()
                    if not at or stamp(at)>=stamp(day+"T12:00:00+08:00"):
                        raise ValueError(f"Missing or future membership proof for {day} {sid}")
                    links.append(dict(trade_date=day,observation_id=obs["observation_id"],scope_type=typ,scope_id=sid,
                        stock_id=r["stock_id"],symbol=r["symbol"],version_id=version,membership_available_at=at))
            elif not obs["status"]:obs["status"]="empty_verified_A_projection"
            spans=sorted(obs.pop("spans"),key=lambda e:stamp(e[self.clock_field]))
            receipts=sorted((e["available_at"] for e in spans if e["available_at"]),key=stamp)
            obs.update(document_ids=sorted({e["document_id"] for e in spans}),raw_available_at=receipts[0] if receipts else None,
                       latest_evidence_available_at=receipts[-1] if len(receipts)==len(spans) else None,
                       evidence_json=encoded(spans),mapped_stock_count=len(used))
        return links

    def document_audit(self):
        rows=[]
        for d in self.docs:
            did=d["document_id"]
            obs=[self.items[o] for o in self.decisions[did] if self.items[o]["trade_date"]==d["trade_date"]]
            if obs:
                status="has_mapped_observation" if any(o["status"]=="mapped" for o in obs) else "identified_scope_without_projection"
            elif self.decisions[did]:status="repeated_already_observed_claim"
            elif not d["headline"] and not d["body"]:status="empty_text"
            elif PRODUCT.search(d["headline"]):status="product_or_derivative_without_separately_admitted_fact"
            elif VENUE.search(d["headline"]):status="foreign_market_or_mixed_context_unrouted"
            elif re.search("板块|概念|行业|指数",d["headline"]):status="scope_language_without_unique_admitted_predicate"
            else:status="no_admitted_subject_predicate"
            rows.append(dict(trade_date=d["trade_date"],document_id=did,revision=d["revision"],source=d["source"],
                headline=d["headline"],file=d["file"],source_row=d["row"],body_sha256=d["body_sha256"],
                published_at=d["published_at"],raw_available_at=d["available_at"],published_before_window=d["from_earlier_publication"],
                status=status,observation_ids=sorted(o["observation_id"] for o in obs)))
        return rows


def build(stage,base,rosters=None, *, issuer_review=None, publication_clock=False, scope_review=None, frozen_files=None):
    stage,base=Path(stage),Path(base)
    stock_days=pd.read_parquet(base/"stock_days.parquet")
    master=pd.read_parquet(base/"stock_master.parquet")
    days=sorted(stock_days.day.unique())
    if publication_clock:
        from tools.info_factor_demo import news_publication
        docs,bindings,counters,files=news_publication.inventory(stage,days,frozen_files=frozen_files)
        targets=news_publication.PublicationTargets(stage,base,stock_days,bindings,master)
    else:
        docs,bindings,counters,files=inventory(days,master)
        targets=Targets(stage,base,stock_days,bindings,master)
    write_bindings(stage,master,bindings)
    replay=Replay(targets,docs,clock_field="published_at" if publication_clock else "available_at")
    if publication_clock:
        units,shared=news_publication.dated_legacy(stage,base,docs)
        replay.legacy(base,units=units,shared=shared)
    else:
        replay.legacy(base)
    prior_reviews_outside_window=replay.review_gaps()
    replay.scan()
    if issuer_review is not None:
        issuer_review(replay, stage)
    if scope_review is not None:
        scope_review(replay, stage)
    links=replay.edges()
    observations=list(replay.items.values())
    documents=replay.document_audit()
    if publication_clock:
        news_publication.annotate_clocks(docs,observations,documents)
    for rows,name in [(observations,"observations"),(links,"links"),(documents,"documents")]:
        dataset=pd.DataFrame(rows)
        dataset.to_parquet(stage/f"monthly_news_{name}.parquet",index=False,compression="zstd")
    day_docs=pd.DataFrame(documents)
    obs_df=pd.DataFrame(observations)
    gap_rows=[]
    for day in days:
        today=day_docs[day_docs.trade_date==day]
        if today.empty:
            reason="no_source_publication_in_window" if publication_clock else "no_new_archived_receipt"
            gap_rows.append((day,"raw_documents",None,reason,0))
        for reason,n in today.status.value_counts().items():
            if reason!="has_mapped_observation":gap_rows.append((day,"document_versions",None,reason,int(n)))
        rejected=obs_df[(obs_df.trade_date==day)&(obs_df.status!="mapped")]
        for (typ,why),n in rejected.groupby(["scope_type","status"]).size().items():
            gap_rows.append((day,"scope_observations",typ,why,int(n)))
    pd.DataFrame(gap_rows,columns=["trade_date","level","scope_type","gap","count"]).to_parquet(
        stage/"monthly_news_gaps.parquet",index=False,compression="zstd")
    cov=dict(raw_files=files,decisions=days,physical_rows_in_receipt_window=counters["physical_in_window"],
        document_versions=len(documents),unique_documents=len({r["document_id"] for r in documents}),
        rules="All retained CLS/Jin10 archives are scanned. Assign max(publication, first receipt, content-revision record time if applicable) to the first strictly later noon. Retrospective extraction of previously scored economic facts, disclosed issuer subjects and explicitly reported named domestic cash-index/THS board movement in a headline or the first 650 body characters. Industry/board membership represents shared context. No tone or return is imputed to members.",
        scope_reviews_outside_raw_window=prior_reviews_outside_window,
        zero_new_receipt_days=[day for day in days if day not in set(day_docs.trade_date)],
        document_status=dict(Counter(r["status"] for r in documents)),
        obs_status=dict(Counter(r["status"] for r in observations)),
        mapped_by_type=dict(Counter(r["scope_type"] for r in observations if r["status"]=="mapped")),
        edges_by_type=dict(Counter(r["scope_type"] for r in links)),observations=len(observations),edges=len(links),
        gaps="Document dispositions include unreviewed, foreign or unadmitted texts. Observations retain membership and identification failures. Reposted exact claims coalesce by publication day and session for identical basket movement or by issuer and dated identical headline. Distinct documents may report related economic events.")
    (stage/"monthly_news_coverage.json").write_text(json.dumps(cov,ensure_ascii=False,indent=2),encoding="utf8")
    if publication_clock:
        news_publication.write_coverage(stage,cov,counters,obs_df,day_docs)
    return cov


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stage",type=Path,required=True);cli.add_argument("--base",type=Path,required=True)
    options=cli.parse_args();report=build(options.stage,options.base)
    print({k:v for k,v in report.items() if k not in ["raw_files","rules","gaps","decisions"]})
