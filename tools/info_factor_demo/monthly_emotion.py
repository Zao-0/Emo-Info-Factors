"""Replay archived social expressions at the first eligible Shanghai noon."""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import fmean, pvariance
from tempfile import TemporaryDirectory
import unicodedata

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.emotions import AUTHOR, FEAR, ID, PLATFORM, SCORE, STAMP, clean_text, stamp
from workspace_paths import PROJECT_ROOT


ROOT = PROJECT_ROOT
BASE = ROOT / "data/info_factors/demo_20261026_20261125_boards_indices_v3"
CACHE = ROOT / "TEMP/noon_month_expression_candidates_20261026_20261125"
FIRST, LAST = "2026-10-26", "2026-11-25"
STOP = stamp(LAST + "T12:00:00+08:00")
START = stamp(FIRST + "T00:00:00+08:00")
VOCAB = sorted(SCORE.keys() | FEAR.keys(), key=len, reverse=True)
TOKEN = re.compile("|".join(VOCAB))
TERM = "(?:" + "|".join(VOCAB) + ")"
TEXT_FIELDS = ["run", "endpoint", "document_id", "author_id", "published_at", "raw_available_at",
               "input_available_at", "text", "source_path", "row_index"]


def queries(root):
    base = root / "data/raw_retail/cnopendata"
    items = []
    for f in sorted(base.glob("sentiment-*/result.json")):
        manifest = json.loads(f.read_bytes())
        for key, q in manifest.get("queries", {}).items():
            if q["endpoint"] not in PLATFORM or not q.get("response"):
                continue
            p = f.parent / "queries" / key / "responses" / Path(q["response"]).name
            items.append((f.parent.name, q["endpoint"], p.relative_to(root).as_posix(), int(q["rows"])))
    return items


def scan_page(item):
    run, ep, rel, count = item
    raw = (ROOT / rel).read_bytes()
    env = json.loads(raw)
    data = env["payload"]["data"]
    if env["endpoint"] != ep or len(data) != count or env.get("record_count",count) not in (None,count) or env["application_status"] != "api_success":
        raise ValueError(f"Response disagrees with query metadata: {rel}")
    received = stamp(env["available_at"])
    meta = dict(run=run, endpoint=ep, source_path=rel, payload_sha256=env["payload_sha256"],
                file_sha256=sha256(raw).hexdigest(), raw_available_at=received.isoformat(),
                rows=count, expression_candidates=0, excluded_late=received >= STOP)
    if not START <= received < STOP:
        return meta, []
    candidates = []
    for i, r in enumerate(data):
        if r.get("retweet_from") or not r.get(AUTHOR[ep]) or not r.get(ID[ep]) or not r.get(STAMP[ep]):
            continue
        a, b = r.get("title") or "", r.get("content") or ""
        if not (TOKEN.search(a) or TOKEN.search(b)) or "模拟组合" in a or "模拟组合" in b:
            continue
        pub = stamp(r[STAMP[ep]])
        if not START <= pub < STOP:
            continue
        a, b = clean_text(a), clean_text(b)
        value = b if not a or a in b else (a + "。" + b).strip("。")
        if not TOKEN.search(value):
            continue
        candidates.append((run, ep, f"{PLATFORM[ep]}:{ep}:{r[ID[ep]]}", str(r[AUTHOR[ep]]),
                           pub.isoformat(), received.isoformat(), max(pub,received).isoformat(), value, rel, i))
    meta["expression_candidates"] = len(candidates)
    return meta, candidates


def archived_probes(root):
    """Standalone archived response envelopes, including pilot pages before batch collection."""
    pages,rows=[],[]
    for path in sorted((root/"data/raw_retail/cnopendata").glob("*/responses/*.json")):
        env=json.loads(path.read_bytes())
        if env.get("endpoint") not in PLATFORM or env.get("application_status")!="api_success":
            continue
        docs=env.get("payload",{}).get("data")
        if not isinstance(docs,list):
            continue
        meta,found=scan_page((path.parent.parent.name,env["endpoint"],path.relative_to(root).as_posix(),len(docs)))
        pages.append(meta)
        rows.extend(found)
    return pd.DataFrame(pages),pd.DataFrame(rows,columns=TEXT_FIELDS)


def prepare(cache=CACHE):
    cache = Path(cache)
    if (cache / "manifest.json").is_file():
        return
    cache.parent.mkdir(parents=True, exist_ok=True)
    tasks = queries(ROOT)
    tasks.sort(key=lambda t:(t[0], t[2]))
    with TemporaryDirectory(dir=cache.parent) as tmp:
        stage = Path(tmp) / "extract"
        stage.mkdir()
        meta = []
        schema = pa.schema([(f,pa.int32() if f=="row_index" else pa.string()) for f in TEXT_FIELDS])
        with pq.ParquetWriter(stage / "candidates.parquet", schema, compression="zstd") as pw, ProcessPoolExecutor(5) as pool:
            buf = []
            for n, (page, rows) in enumerate(pool.map(scan_page,tasks,chunksize=10), 1):
                meta.append(page)
                buf.extend(dict(zip(TEXT_FIELDS,r)) for r in rows)
                if len(buf) >= 5000:
                    pw.write_table(pa.Table.from_pylist(buf,schema=schema))
                    buf.clear()
                if n % 2000 == 0:
                    print(f"Reviewed {n}/{len(tasks)} source pages", flush=True)
            if buf:
                pw.write_table(pa.Table.from_pylist(buf,schema=schema))
        pd.DataFrame(meta).to_parquet(stage / "pages.parquet", index=False)
        (stage / "manifest.json").write_text(json.dumps({"pages":len(meta),"rows":sum(x["rows"] for x in meta),
            "observed_before_last_noon":sum(x["rows"] for x in meta if not x["excluded_late"]),
            "candidates":sum(x["expression_candidates"] for x in meta)},indent=2), encoding="utf8")
        if not cache.exists():
            stage.rename(cache)


def uid(*parts):
    return sha256(json.dumps(parts,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()[:32]


def norm(s):
    return "".join(unicodedata.normalize("NFKC",s).casefold().split())


MODIFIER = r"(?:(?:非常|坚定|坚决|明确|强烈|依然|仍然|仍|继续|还是|长期|短期|中期|比较|特别|相对|持续|一直|最|并|也|很|更))*"
SUBJECT = r"(?:我(?:个人)?|本人|个人)?"
POST_BOUND = re.compile("^"+SUBJECT+MODIFIER+"(?P<p>"+TERM+r")[\s：:]*(?P<target>.{1,62})$")
PRE_BOUND = re.compile(r"^(?P<target>.{1,62}?)[\s：:]*(?:我(?:个人)?|本人|个人)?"+MODIFIER+"(?P<p>"+TERM+")$")
SPLIT = re.compile(r"[，,。；;！!\n]+")
UNCERTAIN = re.compile(r"[？?‘’“”\x22「」]|若是|如果|假如|假设|但是|不过|反而|未必|并非|不代表|"
                      r"转发|转载|回复@|听说|别人|有人|据说|难道|狗头|调侃|反话|以前|去年|之前|原本|不再|嘲讽|呵呵")
OTHER_SPEAKER = re.compile(r"来源[:：]|原文链接|转载自|记者报道|记者获悉|机构观点|研报精选|转发@|//@|"
                           r"本文转自|投资者问|投资者提问|本报记者|文章来源|分析师(?:认为|称)|"
                           r"券商(?:称|认为)|证券时报|财联社.{0,9}讯")
NOT_EQUITY = re.compile("etf|etn|lof|基金|期货|转债|期指|期权|做空基金|联接",re.I)
MARKET_NAMES = {norm(s) for s in ("A股","A股市场","中国A股","国内A股","A股大盘","A股后市","A股行情")}
PREFIX_NAME = re.compile(r"^(?:对(?:于)?|我对|本人对|个人对)")
QUALIFIED_NAME = re.compile(r"指数$|(?:沪深|中证|上证|深证|国证|科创|创业板|北证|深创|深成)\d+|(?:创业板指|深证成指|深证综指)$",re.I)
CASH_TAG = re.compile(r"^\$(?P<label>[^$()（）\n]{1,28})[（(](?:SH|SZ|BJ)\d{6}[）)]\$",re.I)
TAG_SENTIMENT = re.compile(r"(?:(?:\[看多\]|\[看空\]|\[看涨\]|\[看跌\]|\[火箭\])+)") 


class Targets:
    def __init__(self,catalog,base,stocks):
        self.names = defaultdict(set)
        self.topic_names = defaultdict(set)
        self.all_stock = dict(zip(stocks.symbol,stocks.stock_id))
        self.stock_labels = defaultdict(set)
        for sym,n in stocks[["symbol","stock_name"]].drop_duplicates().itertuples(index=False,name=None):
            if n:
                self.stock_labels[norm(n)].add(sym)
        self.cash_codes = defaultdict(set)
        for r in catalog.itertuples():
            labels = {norm(x) for x in [r.scope_name, *r.aliases] if isinstance(x,str) and x}
            if not labels:
                continue
            cash = r.scope_type=="index"
            if cash:
                for label in labels:
                    if QUALIFIED_NAME.search(label):
                        self.names[label].add(("index",r.scope_id))
                    else:
                        self.topic_names[label].add(("index",r.scope_id))
                    if not label.endswith("指数"):
                        self.names[label+"指数"].add(("index",r.scope_id))
                display = getattr(r,"display_code",None)
                if isinstance(display,str):
                    self.cash_codes[display.upper()].add(("index",r.scope_id))
            else:
                suffixes = ("板块","概念") if r.scope_id.startswith("概念/") else ("板块","行业") if r.scope_id.startswith("行业/") else ("板块",)
                for label in labels:
                    self.topic_names[label].add(("board",r.scope_id))
                    for suffix in suffixes:
                        self.names[label if label.endswith(suffix) else label+suffix].add(("board",r.scope_id))
        # A cash-index tag carries a market-qualified display code; restrict to
        # frozen monthly catalogue identities. A bare six-digit code is ambiguous.
        path=base.parent.parent/"info_scope_audit/20261125_exchange/index_catalog.parquet"
        if path.exists():
            scope_ids=set(catalog.scope_id)
            for r in pd.read_parquet(path,columns=["quote_id","display_code"]).itertuples():
                if r.quote_id in scope_ids:
                    self.cash_codes[r.display_code.upper()].add(("index",r.quote_id))

    def identify(self, raw):
        label=raw.strip(" 。$#【】")
        label=PREFIX_NAME.sub("",label).strip(" $")
        if not label or NOT_EQUITY.search(label):
            return None
        token=norm(label)
        if token in MARKET_NAMES:
            return "market","CN_A","市场原文",label
        tag = re.fullmatch(r"[^$()（）\n]{1,28}[（(](SH|SZ|BJ)(\d{6})[）)]",label,re.I)
        if tag:
            market,code=tag[1].upper(),tag[2]
            symbol=code+"."+market
            if symbol in self.all_stock:
                return "self",symbol,"原文交易所及代码",label
            ids=self.cash_codes.get(market+code,set())
        else:
            ids=self.names.get(token,set()).copy()
            ids.update(("self",s) for s in self.stock_labels.get(token,()))
            if token in self.topic_names and not self.names.get(token):
                # "绿色电力"/"机器人" may mean an industry, a security or an
                # identically named thematic index. The unqualified noun cannot
                # select a formal basket. Explicit security and scope tags can.
                candidates=ids|self.topic_names[token]
                return "unqualified_theme","|".join(sorted(s for _,s in candidates)),"裸主题词",label
        if len(ids)==1:
            typ,key=next(iter(ids))
            basis="当日简称" if typ=="self" else "原文指数代码" if tag and typ=="index" else "作用域名称"
            return typ,key,basis,label
        if ids:
            return "ambiguous","|".join(sorted(key for typ,key in ids)),"名称多义",label
        if len(label)<=18 and re.fullmatch(r"[A-Za-z0-9\u4e00-\u9fff]{1,14}(?:板块|指数|概念|行业)",label):
            return "unknown",label,"未知作用域",label
        return None


def statements(text,targets):
    # Only declarative clauses that directly connect an author stance to
    # an identifiable object; ignore quotation, reported speech and questions.
    if OTHER_SPEAKER.search(text) or UNCERTAIN.search(text):
        return []
    found={}
    for clause in SPLIT.split(text):
        if len(clause)>110 or not TOKEN.search(clause):
            continue
        clause=clause.strip(" \t…~～：:")
        tag=CASH_TAG.match(clause)
        if tag:
            tag_value=targets.identify(tag.group())
            tail=clause[tag.end():].strip()
            if tag_value and tail:
                view=POST_BOUND.fullmatch(tail)
                token=None
                if view and (norm(view["target"])==norm(tag["label"]) or view["target"] in ("你","你哦")):
                    token=view["p"]
                elif TAG_SENTIMENT.fullmatch(tail):
                    polar={x for x in re.findall(r"\[(看多|看空|看涨|看跌)\]",tail)}
                    if len(polar)==1:
                        token=next(iter(polar))
                if token in SCORE:
                    found.setdefault((tag_value[0],tag_value[1],"STANCE"),[]).append((SCORE[token],clause,tag_value))
        for pattern in (POST_BOUND,PRE_BOUND):
            m=pattern.fullmatch(clause)
            if not m:
                continue
            result=targets.identify(m["target"])
            if result:
                metric="STANCE" if m["p"] in SCORE else "FEAR_SHARE"
                score=(SCORE if metric=="STANCE" else FEAR)[m["p"]]
                found.setdefault((result[0],result[1],metric),[]).append((score,clause,result))
    return [(metric,*items[0]) for (_,_,metric),items in found.items() if len(set(x[0] for x in items))==1]


def available_day(cutoffs,days,value):
    i=bisect_right(cutoffs,stamp(value))
    return days[i] if i<len(days) else None


def raw_evidence(base,catalog,stocks,days,extra_candidates, *, review=None):
    cutoffs=[stamp(d+"T12:00:00+08:00") for d in days]
    targets=Targets(catalog,base,stocks)
    frozen=pd.read_parquet(base/"emotion_evidence.parquet")
    config=json.loads((ROOT/"config/info_factor_demo_emo.json").read_bytes())
    excluded=set(config["review_exclusions"])
    result=[]
    counts=defaultdict(Counter)
    def retain(r):
        r["evidence_id"]=uid(r["document_id"],r["scope_type"],r["target_key"],r["metric"],r.get("thesis_id"),r["excerpt"])
        result.append(r)
    sid_symbols=dict(zip(stocks.stock_id,stocks.symbol))
    # Existing curated examples contain semantic evidence beyond literal stance tokens.
    for r in frozen.itertuples():
        if r.method=="explicit_expression_v1":
            continue
        kind="self" if r.slot=="SELF" else "market"
        key=sid_symbols[r.target_id] if kind=="self" else r.target_id
        if kind=="self":
            env=json.loads((ROOT/r.source_path).read_bytes())
            post=env["payload"]["data"][int(r.row_index)]
            symbol,market=key.split(".")
            original=" ".join(clean_text(post.get(v) or "") for v in ("title","content"))
            explicit=(market+symbol) in original or (market+symbol)==str(post.get("stock_code") or "").upper() or symbol==str(post.get("bar_code") or "")
            basis="原文或平台证券代码" if explicit else "当日简称"
        else:
            basis="市场原文"
        retain(dict(first_trade_date=available_day(cutoffs,days,r.input_available_at),scope_type=kind,target_key=key,
                    target_label=key,identity_basis=basis,metric=r.metric,score=r.score,excerpt=r.evidence,method=r.method,
                    author_id=r.author_id,document_id=r.document_id,platform=r.platform,source_path=r.source_path,row_index=r.row_index,
                    published_at=r.published_at,raw_available_at=r.raw_available_at,input_available_at=r.input_available_at,
                    thesis_id=None if pd.isna(r.thesis_id) else r.thesis_id))
    reviewed={(x["document_id"],x["target_key"],x["metric"]) for x in result}
    candidates=pd.concat([pd.read_parquet(CACHE/"candidates.parquet"),extra_candidates],ignore_index=True)
    candidates=candidates.sort_values(["input_available_at","source_path","row_index"])
    # Different receipts for an unchanged document are one author observation.
    # Each admitted statement competes only with statements already visible by its own cutoff.
    seen=set()
    utterances=set()
    def add_candidate(doc,platform,author,value,source,row,published,raw,available,is_kol=False):
        day=available_day(cutoffs,days,available)
        if not day:
            return
        if doc in excluded:
            counts[day]["review_excluded_occurrences"]+=1
            return
        statements_found=statements(value,targets)
        if review is not None:
            statements_found=review.resolve(statements_found,value,targets,doc,source,row,day)
        if not statements_found:
            counts[day]["unbound_or_ambiguous_expression_occurrences"]+=1
        for metric,score,quote,(kind,key,basis,label) in statements_found:
            if is_kol and metric!="STANCE":
                continue
            if is_kol:
                metric="KOL_OUTLOOK"
            else:
                prefix="COMMUNITY" if platform=="xueqiu" else "RETAIL"
                metric=prefix+"_"+metric
            event=(doc,kind,key,metric)
            speech=(day,platform,author,kind,key,metric,norm(value))
            if event in seen or speech in utterances or (doc,key,metric) in reviewed:
                counts[day]["deduplicated_or_reviewed_occurrences"]+=1
                continue
            seen.add(event);utterances.add(speech)
            method=review.method(doc,kind,key,quote) if review is not None else "明确对象及本人表达"
            retain(dict(first_trade_date=day,scope_type=kind,target_key=key,target_label=label,identity_basis=basis,
                        metric=metric,score=score,excerpt=quote,method=method,author_id=author,platform=platform,
                        document_id=doc,source_path=source,row_index=row,published_at=published,raw_available_at=raw,
                        input_available_at=available,thesis_id=None))

    for r in candidates.itertuples():
        add_candidate(r.document_id,PLATFORM[r.endpoint],r.author_id,r.text,r.source_path,r.row_index,
                      r.published_at,r.raw_available_at,r.input_available_at)

    registry={str(a["uid"]) for a in json.loads((ROOT/"config/bilibili_kol_registry.json").read_bytes())["accounts"]}
    kol_rows=[]
    for f in (ROOT/"data/raw_kol/bilibili").glob("[0-9]*/*/*/content/*/record.json"):
        r=json.loads(f.read_bytes());meta=r["metadata"]
        author=str(meta["author_uid"])
        if author not in registry or meta.get("publication_relation")=="repost" or not meta.get("published_at"):
            continue
        p,raw=stamp(meta["published_at"]),stamp(r["available_at"])
        if p<START or max(p,raw)>=STOP:
            continue
        body=f.parent/"original.txt"
        if not body.is_file():
            continue
        available=max(p,raw).isoformat();day=available_day(cutoffs,days,available)
        counts[day]["kol_original_text_revisions"]+=1
        kol_rows.append(("bilibili:"+r["content_id"],"bilibili",author,body.read_text(encoding="utf8"),
                         f.relative_to(ROOT).as_posix(),None,p.isoformat(),raw.isoformat(),available))
    for args in sorted(kol_rows,key=lambda r:(r[-1],r[4])):
        add_candidate(*args,is_kol=True)
    # A unique current short name alone cannot identify a stock before the local
    # master was available. A matching contemporaneous forum code corroborates it.
    by_source=defaultdict(list)
    for r in result:
        if r["scope_type"]=="self" and r["identity_basis"]=="当日简称" and r["platform"]!="bilibili":
            by_source[r["source_path"]].append(r)
    for path,claims in by_source.items():
        posts=json.loads((ROOT/path).read_bytes())["payload"]["data"]
        for r in claims:
            post=posts[int(r["row_index"])]
            code,market=r["target_key"].split(".")
            if str(post.get("bar_code") or "")==code or str(post.get("stock_code") or "").upper()==market+code:
                r["identity_basis"]="原文或平台证券代码"
    return pd.DataFrame(result),counts


def corroborate_names(evidence, stocks, cutoffs, path):
    """Attach contemporaneous identity evidence independently of the author's stance."""
    cols=("identity_reference_id","identity_reference_source","identity_reference_available_at",
          "identity_reference_published_at","identity_reference_quote","identity_reference_row")
    for col in cols:
        evidence[col]=pd.Series([None]*len(evidence),index=evidence.index,dtype="string")
    date_identity=stocks.set_index(["day","symbol"])
    by_name=defaultdict(list)
    if path.exists():
        for b in pd.read_parquet(path).itertuples():
            by_name[norm(b.stock_name)].append(NameProof(b.stock_id,b.symbol,str(b.available_at),
                str(b.published_at),b.document_id,b.source_file,str(b.source_row),b.quote,"此前新闻原文简称与交易所代码"))
    unresolved=evidence[evidence.identity_basis.eq("当日简称")]
    sought={norm(r.target_label) for r in unresolved.itertuples() if
            (r.first_trade_date,r.target_key) in date_identity.index and
            stamp(date_identity.loc[(r.first_trade_date,r.target_key)].stock_available_at)>=cutoffs[r.first_trade_date]}
    # Platform-native marked securities provide a second independent source for
    # historical names. Only inspect a bounded set of previously uncorroborated names.
    tagged=re.compile(r"\$(?P<label>[^$()（）\n]{1,28})[（(](?P<mkt>SH|SZ|BJ)(?P<code>\d{6})[）)]\$",re.I)
    stock_ids=dict(zip(stocks.symbol,stocks.stock_id))
    if sought:
        candidates=pd.read_parquet(CACHE/"candidates.parquet")
        for r in candidates[candidates.text.str.contains(r"\$",regex=True)].itertuples():
            for m in tagged.finditer(r.text):
                name=norm(m["label"])
                if name in sought:
                    sym=m["code"]+"."+m["mkt"].upper()
                    if sym in stock_ids:
                        by_name[name].append(NameProof(stock_ids[sym],sym,r.input_available_at,r.published_at,
                            r.document_id,r.source_path,str(r.row_index),m.group(),"此前社区原文证券标签"))
    # These original forum headers were located by searching the raw response
    # corpus after the signed news and native-tag passes. Verify the identity
    # again from the original archived row, including the exchange code range.
    for rel,row in HISTORICAL_FORUM_HEADERS:
        env=json.loads((ROOT/rel).read_bytes())
        assert env["endpoint"]=="posts" and env["application_status"]=="api_success"
        post=env["payload"]["data"][row]
        key=str(post["bar_name"]).removesuffix("吧")
        code=str(post["bar_code"])
        if norm(key) not in sought or not re.fullmatch(r"920\d{3}",code):
            continue
        sym=code+".BJ"
        received=max(stamp(env["available_at"]),stamp(post["post_time"])).isoformat()
        by_name[norm(key)].append(NameProof(stock_ids.get(sym),sym,received,stamp(post["post_time"]).isoformat(),
            "eastmoney_guba:posts:"+str(post["post_id"]),rel,str(row),post["bar_name"]+" / "+code,"此前股票吧名称与证券代码"))
    for e in evidence[evidence.identity_basis.eq("当日简称")].itertuples():
        stock_key=(e.first_trade_date,e.target_key)
        if stock_key not in date_identity.index:
            continue
        stock=date_identity.loc[stock_key]
        label=norm(e.target_label)
        if label!=norm(stock.stock_name) or (pd.notna(stock.stock_available_at)
                and stamp(stock.stock_available_at)<cutoffs[e.first_trade_date]):
            continue
        moment=min(stamp(e.published_at),stamp(e.input_available_at))
        known=[b for b in by_name.get(label,[]) if stamp(str(b.available_at))<=moment
               and stamp(str(b.published_at))<=moment]
        if not known or {(b.stock_id,b.symbol) for b in known}!={(stock.stock_id,e.target_key)}:
            continue
        b=min(known,key=lambda r:(stamp(r.available_at),r.document_id))
        evidence.loc[e.Index,list(cols)]=[b.document_id,b.source_file,str(b.available_at),str(b.published_at),b.quote,b.source_row]
        evidence.at[e.Index,"identity_basis"]=b.basis


@dataclass(frozen=True)
class NameProof:
    stock_id: str
    symbol: str
    available_at: str
    published_at: str
    document_id: str
    source_file: str
    source_row: str
    quote: str
    basis: str


HISTORICAL_FORUM_HEADERS = (
    ("data/raw_retail/cnopendata/sentiment-window-20261029-noon-20261030/queries/posts-s0000-p0005/responses/"
     "0000-a3f821a8870f264825c5a12dbb873621250726fb6ae351a459ac05eac1e7280c.json",557),
    ("data/raw_retail/cnopendata/sentiment-20261105-posts/queries/posts-s0031-p0002/responses/"
     "0000-6b68c1a87fb1e682506edd91efc0cc16aeeb049129cc2447617951bcb172d0d5.json",921),
)


def build(stage: Path, base: Path=BASE, rosters=None, *, review=None, extra_candidates=None, identity_bindings=None):
    """Build audit evidence, daily author-weighted metrics and eligible recipients."""
    stage,base=Path(stage),Path(base)
    stage.mkdir(parents=True,exist_ok=True)
    prepare()
    def save(name,frame):
        frame.to_parquet(stage/("monthly_emotion_"+name+".parquet"),index=False,compression="zstd")
    roster_dir=Path(rosters) if isinstance(rosters,(str,Path)) else stage
    catalog=pd.read_parquet(roster_dir/"noon_roster_catalog.parquet")
    stocks=pd.read_parquet(base/"stock_days.parquet",columns=["day","stock_id","symbol","stock_name","stock_available_at"])
    days=sorted(stocks.day.unique().tolist())
    cutoffs={d:stamp(d+"T12:00:00+08:00") for d in days}
    probe_pages,probe_candidates=archived_probes(ROOT)
    if extra_candidates is not None:
        probe_candidates=pd.concat([probe_candidates,extra_candidates],ignore_index=True)
    evidence,counts=raw_evidence(base,catalog,stocks,days,probe_candidates,review=review)
    corroborate_names(evidence,stocks,cutoffs,identity_bindings or stage/"news_name_ticker_bindings.parquet")
    save("evidence",evidence)
    sets=set(evidence.loc[evidence.scope_type.isin(["board","index"]),"target_key"])
    for value in evidence.loc[evidence.scope_type.eq("ambiguous"),"target_key"]:
        sets.update(value.split("|"))
    daily=pd.read_parquet(roster_dir/"noon_roster_daily.parquet")
    daily={ (r.trade_date,r.scope_id):r for r in daily[daily.scope_id.isin(sets)].itertuples() }
    members=defaultdict(list)
    if sets:
        paths=roster_dir/"noon_roster_members.parquet"
        for r in pd.read_parquet(paths,filters=[("scope_id","in",sorted(sets))]).itertuples():
            members[r.trade_date,r.scope_id].append((r.stock_id,r.symbol))
    catalogue={r.scope_id:r for r in catalog.itertuples()}
    day_stocks={day:g.set_index("symbol").to_dict("index") for day,g in stocks.groupby("day")}
    market={}
    latest_universe={}
    market_proofs={}
    identities=pd.read_parquet(roster_dir/"noon_stock_identity.parquet")
    for day in days:
        market[day]=[]
        clocks=[]
        for r in identities[identities.trade_date.eq(day)].itertuples():
            clock=stamp(r.stock_available_at)
            assert clock<cutoffs[day] and day_stocks[day][r.symbol]["stock_id"]==r.stock_id
            market[day].append((r.stock_id,r.symbol))
            clocks.append(clock)
            market_proofs[day,r.symbol]=(clock.isoformat(),r.stock_identity_source,r.stock_identity_basis)
        assert len(market[day])==len(set(market[day]))
        latest_universe[day]=max(clocks).isoformat() if clocks else None

    def scope_recipients(day,e):
        kind,key=e.scope_type,e.target_key
        if kind=="commodity":
            return kind,key,"native_commodity",None,None,[]
        if kind=="self":
            r=day_stocks[day].get(key)
            if r:
                if e.identity_basis=="当日简称":
                    if (not pd.notna(r["stock_available_at"]) or stamp(r["stock_available_at"])>=cutoffs[day]
                        or (e.target_label!=key and norm(e.target_label)!=norm(r["stock_name"]))):
                        return kind,r["stock_id"],"stock_name_unverified_at_noon",None,None,[]
                    clock=stamp(r["stock_available_at"]).isoformat()
                else:
                    clock=e.identity_reference_available_at if pd.notna(e.identity_reference_available_at) else None
                return kind,r["stock_id"],"mapped",None,clock,[(r["stock_id"],key)]
            return kind,key,"outside_stock_day_universe",None,None,[]
        if kind=="market":
            return (kind,key,"mapped" if market[day] else "no_asof_stock_universe",None,
                    latest_universe[day],market[day])
        if kind=="ambiguous":
            ids=key.split("|")
            same_key={getattr(catalogue.get(s),"economic_index_key",None) for s in ids}
            proofs=[getattr(catalogue.get(s),"economic_index_key_known_at",None) for s in ids]
            holdings=[set(members[day,s]) for s in ids]
            if (len(same_key)==1 and all(pd.notna(s) for s in same_key)
                    and all(pd.notna(t) and stamp(t)<cutoffs[day] for t in proofs)
                    and all((day,s) in daily and daily[day,s].eligible for s in ids)
                    and holdings[0] and all(v==holdings[0] for v in holdings[1:])):
                kind,key="index",sorted(ids)[0]
            else:
                return kind,key,"ambiguous_target",None,None,[]
        if kind=="unqualified_theme":
            return kind,key,"theme_without_explicit_security_or_scope",None,None,[]
        if kind=="unknown":
            return kind,key,"unknown_scope",None,None,[]
        if kind=="index" and e.identity_basis=="作用域名称":
            printed=norm(catalogue[key].scope_name)
            if (norm(e.target_label) not in {printed,printed+"指数"}
                    and cutoffs[day]<=stamp("2026-11-23T10:51:37+08:00")):
                return kind,key,"index_alias_not_yet_attested",None,None,[]
        rec=daily.get((day,key))
        if key not in catalogue or key=="16:1B0851" or "百发100" in str(catalogue[key].scope_name) or catalogue[key].globally_excluded:
            return kind,key,"excluded_scope",None,None,[]
        if rec is None or not rec.eligible:
            return kind,key,rec.status if rec is not None else "no_asof_roster",None,None,[]
        if (e.identity_basis=="作用域名称" and pd.notna(rec.scope_name_at_source)
                and norm(rec.scope_name_at_source)!=norm(catalogue[key].scope_name)
                and cutoffs[day]<=stamp("2026-11-23T10:51:37+08:00")):
            source_name=norm(rec.scope_name_at_source)
            if norm(e.target_label) not in {source_name+ending for ending in ("","指数","行业","概念","板块")}:
                return kind,key,"scope_name_not_yet_attested",None,None,[]
        if not members[day,key]:
            return kind,key,"no_eligible_a_share_members",rec.version_id,rec.available_at,[]
        assert stamp(rec.available_at)<cutoffs[day]
        return kind,key,"mapped",rec.version_id,rec.available_at,members[day,key]

    buckets=defaultdict(list)
    recipients={}
    for e in evidence.itertuples():
        if not e.first_trade_date:
            continue
        start=days.index(e.first_trade_date)
        window=5 if e.metric.startswith(("KOL_","PROFESSIONAL_")) else 1
        for day in days[start:start+window]:
            kind,key,status,version,clock,edges=scope_recipients(day,e)
            group=(day,kind,key,status,version,e.metric)
            buckets[group].append(e)
            recent_clock=recipients.get(group,(None,[]))[0]
            recipients[group]=(max(filter(None,[clock,recent_clock]),default=None),edges)
    observations=[]
    day_coverage=defaultdict(lambda:defaultdict(set))
    link_schema=pa.schema([(s,pa.string()) for s in
                          ("trade_date observation_id scope_type scope_id target_id stock_id symbol version_id "
                           "stock_identity_available_at stock_identity_source stock_identity_basis").split()])
    with pq.ParquetWriter(stage/"monthly_emotion_links.parquet",link_schema,compression="zstd") as writer:
        pending=[]
        for group,events in sorted(buckets.items(),key=lambda t:tuple(str(x) for x in t[0])):
            day,kind,key,status,version,metric=group
            clock,edges=recipients[group]
            by_author=defaultdict(list)
            for e in events:
                by_author[e.platform,e.author_id].append(e.score)
                assert stamp(e.input_available_at)<cutoffs[day]
            authors=[fmean(vals) for vals in by_author.values()]
            metric_values={metric:fmean(authors)}
            if metric=="PROFESSIONAL_THESIS_COUNT":
                metric_values[metric]=float(len({(e.platform,e.author_id,e.thesis_id) for e in events if e.thesis_id}))
            if metric.endswith("_STANCE") and len(authors)>=2:
                metric_values[metric.replace("_STANCE","_DISAGREEMENT")]=pvariance(authors)
            for name,value in metric_values.items():
                obs=uid(day,kind,key,status,name)
                platforms=sorted({e.platform for e in events})
                observations.append(dict(trade_date=day,day=day,scope_type=kind,slot=kind.upper(),scope_id=key,
                    target_id=key,scope_name=catalogue[key].scope_name if key in catalogue else events[0].target_label,
                    metric=name,value=value,author_count=len(authors),document_count=len({e.document_id for e in events}),
                    platforms=platforms,source_count=len(platforms),status=status,observation_id=obs,
                    evidence_ids=sorted({e.evidence_id for e in events}),recipient_count=len(edges),version_id=version,
                    market_universe_coverage=("complete_stock_day_universe" if len(edges)==len(day_stocks[day])
                        else "partial_asof_stock_universe" if edges else "no_asof_stock_universe") if kind=="market" else None,
                    raw_available_at=max(stamp(e.raw_available_at) for e in events).isoformat(),
                    input_available_at=max(stamp(e.input_available_at) for e in events).isoformat(),roster_available_at=clock))
                for sid,symbol in edges:
                    proof=market_proofs[day,symbol] if kind=="market" else (None,None,None)
                    pending.append(dict(zip(link_schema.names,(day,obs,kind,key,key,sid,symbol,version,*proof))))
                    day_coverage[day][kind].add(sid)
                if len(pending)>=20000:
                    writer.write_table(pa.Table.from_pylist(pending,schema=link_schema))
                    pending.clear()
        if pending:
            writer.write_table(pa.Table.from_pylist(pending,schema=link_schema))
    frame=pd.DataFrame(observations)
    assert frame.observation_id.is_unique and evidence.evidence_id.is_unique
    save("observations",frame)
    save("scope_daily",frame[frame.status.eq("mapped")])
    pages=pd.concat([pd.read_parquet(CACHE/"pages.parquet"),probe_pages],ignore_index=True)
    save("pages",pages)
    limits=list(cutoffs.values())
    pages["day"]=[available_day(limits,days,v) for v in pages.raw_available_at]
    coverage=[]
    gaps=[]
    for day in days:
        pg=pages[pages.day.eq(day)]
        ev=evidence[evidence.first_trade_date.eq(day)]
        f=frame[frame.trade_date.eq(day)]
        counter=counts[day]
        row=dict(trade_date=day,raw_response_pages=len(pg),raw_response_rows=int(pg.rows.sum()),
                 source_expression_row_versions=int(pg.expression_candidates.sum()),new_evidence=len(ev),
                 new_documents=ev.document_id.nunique(),observation_count=len(f),
                 mapped_observations=int(f.status.eq("mapped").sum()),stock_links=int(f.recipient_count.sum()),
                 distinct_stocks=len(set().union(*day_coverage[day].values())),
                 **{kind+"_stocks":len(day_coverage[day][kind]) for kind in ("self","market","board","index")})
        row.update(counter)
        coverage.append(row)
        for (kind,key,reason),sub in f[~f.status.isin(["mapped","native_commodity"])].groupby(["scope_type","scope_id","status"]):
            gaps.append(dict(trade_date=day,scope_type=kind,scope_id=key,reason=reason,count=len(sub),
                             unit="scope_day_metrics",observation_ids=sorted(sub.observation_id)))
        if not len(pg) and not counter["kol_original_text_revisions"]:
            gaps.append(dict(trade_date=day,scope_type=None,scope_id=None,reason="no_new_social_receipts_before_noon",
                             count=1,unit="trading_day",observation_ids=[]))
        if counter["unbound_or_ambiguous_expression_occurrences"]:
            gaps.append(dict(trade_date=day,scope_type=None,scope_id=None,reason="no_admitted_targeted_expression",
                             count=counter["unbound_or_ambiguous_expression_occurrences"],unit="source_row_versions_or_kol_originals",
                             observation_ids=[]))
    save("daily_coverage",pd.DataFrame(coverage).fillna(0))
    save("gaps",pd.DataFrame(gaps))
    return {"evidence":len(evidence),"observations":len(frame),"stock_links":int(frame.recipient_count.sum()),
            "documents":evidence.document_id.nunique(),"mapped_observations":int(frame.status.eq("mapped").sum())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--stage", type=Path)
    args = parser.parse_args()
    if args.prepare:
        prepare()
    elif args.stage:
        print(build(args.stage, BASE, None))
