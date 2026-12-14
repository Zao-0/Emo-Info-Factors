"""Apply the reviewed board naming, sector-statistic and named-stock price rules."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import re
from zipfile import ZipFile

import pandas as pd

from tools.info_factor_demo import monthly_news as news
from tools.info_factor_demo.client_rosters import _ini
from tools.info_factor_demo.monthly_client_receipt import ARCHIVE, PREFIX
from tools.info_factor_demo.news_publication import source_rows


EDGE_AI = "概念/ths-local:ABDB"
AI_ANCHOR = re.compile(r"端侧AI概念(?:板块)?(?:盘中|盘初|早盘|午后|午间)?(?:延续(?:昨日)?强势|" + news.MOVE + ")", re.I)
LOGISTICS = re.compile(r"(?:中国|我国)?(?:\d{1,2}月份?)?(?:中国)?物流业景气指数(?:为|是|报|录得|达到|降至|升至)?\s*\d+(?:\.\d+)?[%％]")
MOVEMENT = re.compile(
    r"(?:等多股|等|均|集体|全线|纷纷|双双|一度|盘中|盘初|直线|盘中一度|逼近|触及|此前|封住|走出|回封)*"
    r"(?:(?:\d+(?:cm|CM|厘米))?(?:涨停|跌停)|封板|涨幅居前|跌幅居前|(?:上涨|下跌|大涨|大跌|涨|跌)(?:幅(?:扩大至)?|超|逾|近|约|达)?"
    r"\d+(?:\.\d+)?[%％]|[跟领][涨跌]|(?:\d+天\d+板|\d+连板)|大幅(?:拉升|杀跌)|走强|走弱|拉升|下挫)"
)
CLAUSE = re.compile(r"[^，,。；;！!？?\n【】]+")
SOURCE_ANCHOR = re.compile(r"[。；;！!？?\n【】]")
NON_MARKET = re.compile(r"期货|合约|ETF|港股|美股|台股|期权", re.I)
DOCUMENTS = {"R01": "doc_cls_detail_2520129", "R02": "doc_jin10_20261106093421431800",
             "R03": "doc_jin10_20261103092629771800", "R04": "doc_cls_detail_2524570"}
DOMESTIC = re.compile(r"A股|沪深两市|沪指|上证指数|创业板指|深成指|深证成指|科创50指数|北证50")
FOREIGN = re.compile(r"港股|恒生|美股|韩国|韩股|日经|日本股市|台股|海外股市|沙特|欧洲股市|纳指|纳斯达克|标普|道琼斯")
PAST_OR_CONDITIONAL = re.compile(r"上周|上月|上季度|昨日|昨天|前日|此前数日|曾在|曾经|当时|回顾|以来|复盘历史|价格指数|期货|现货|批价|出厂价|零售价|批发价|吨价")


def named_moves(text, end, targets):
    """Read coordinated subjects with a common price predicate in the same sentence."""
    boundary = SOURCE_ANCHOR.search(text, end)
    sentence = text[end:boundary.start() if boundary else len(text)]
    for clause in CLAUSE.finditer(sentence):
        raw = clause[0]
        match = MOVEMENT.search(raw)
        if not match:
            if any(k in raw for k in ("板块", "概念", "方面", "消息面", "方面", "行业")):
                break
            continue
        names = raw[:match.start()].strip()
        labels = re.split(r"[、和及]", names) if names not in targets.names else [names]
        # Stock names can contain 和、及. Split only the enumeration delimiter used by the source.
        if any(news.key(n) not in targets.names for n in labels):
            labels = names.split("、")
        offset = end + clause.start() + len(raw[:match.start()]) - len(raw[:match.start()].lstrip())
        quote = text[offset:end + clause.start() + match.end()]
        if not names or any(news.key(n) not in targets.names for n in labels):
            yield None, quote, offset
            continue
        for label in labels:
            yield label, quote, offset


def prefer_industry(replay, obs):
    candidates = set(obs["candidate_scope_ids"])
    industry = [s for s in candidates if s.startswith("行业/")]
    if (obs["status"] != "ambiguous_scope_name" or len(industry) != 1 or
            not any(s.startswith("概念/") for s in candidates) or "概念" in obs["claim"]):
        return
    sid = industry[0]
    day = obs["trade_date"]
    name = obs["claim"].partition("板块")[0]
    daily = replay.targets.daily
    if "板块" not in obs["claim"] or (day, sid) not in daily.index:
        return
    ref = daily.loc[day, sid]
    mismatch = ref.eligible and (pd.isna(ref.scope_name_at_source) or news.key(name) not in news.board_names(ref.scope_name_at_source))
    obs.update(scope_id=sid, rule="review_R01_industry_default",
               relation="THS_industry_board_market_observation", status="board_name_unverified_at_noon" if mismatch else None)


@lru_cache(maxsize=12)
def native_concepts(expected_digest):
    """Read provider roles from the particular client version used in the dated member set."""
    with ZipFile(ARCHIVE) as archive:
        name = next(p for p in archive.namelist() if p.lower()==(PREFIX+"block_2b.ini").lower())
        raw = archive.read(name)
    if sha256(raw).hexdigest()!=expected_digest:
        root = news.PROJECT_ROOT / "data/reference_sources/ths_client"
        for manifest in sorted(root.glob("*/*.json")):
            archive_file = manifest.with_suffix(".zip")
            if not archive_file.exists():
                continue
            metadata = json.loads(manifest.read_bytes())
            if not isinstance(metadata,dict) or not isinstance(metadata.get("files"),list):
                continue
            entry = next((r for r in metadata["files"] if r["file"].lower()=="block_2b.ini"
                          and r["sha256"]==expected_digest),None)
            if entry:
                with ZipFile(archive_file) as archive:
                    raw = archive.read(entry["file"])
                if sha256(raw).hexdigest()!=expected_digest:
                    raise ValueError("Client role archive differs from " + str(manifest))
                break
        else:
            return {}
    cfg = _ini(raw)
    parents = {}
    for section, items in cfg.items():
        if section=="SUBDIVISION_BLOCK_TREE" or section.startswith("@"):
            for node, child_section in items.items():
                if child_section.startswith("@"):
                    for child in cfg.get(child_section,{}):
                        parents[child] = node
    result = {}
    for sec,role in (("SUBDIVISION_BLOCK_STOCK_CONTEXT","subdivision"),("BLOCK_STOCK_CONTEXT","main")):
        for node in cfg.get(sec,{}):
            path, current = [], node
            while current in parents and parents[current] not in path:
                current = parents[current]
                path.append(current)
            result[node] = role, [cfg.get("SUBDIVISION_BLOCK_NAME_MAP_TABLE",{}).get(k)
                                  or cfg.get("BLOCK_NAME_MAP_TABLE",{}).get(k, "") for k in path]
    return result


def concept_choice(day, name, ids, context, targets):
    main, sub = [], []
    for sid in ids:
        if (day,sid) not in targets.daily.index:
            return None, None
        ref = targets.daily.loc[day,sid]
        match = re.search(r"block_2b\.ini:([0-9a-f]+)#sha256=([0-9a-f]{64})",str(ref.source),re.I)
        if not ref.eligible or not match or news.key(name) not in news.board_names(ref.scope_name_at_source):
            return None, None
        nodes = native_concepts(match[2])
        if match[1] not in nodes:
            return None, None
        role, ancestors = nodes[match[1]]
        if role=="main":
            main.append(sid)
        else:
            sub.append((sid,ancestors))
    if not main or not sub:
        return None, None
    explicit = "细分" in context
    matched = [sid for sid,path in sub if path and path[0] and path[0] in context]
    if not matched:
        matched = [sid for sid,path in sub if any(p and re.search(
            re.escape(p)+r"(?:下(?:的)?|中的?|包含的|[→>／/：:])",context) for p in path)]
    if explicit and not matched:
        matched = [sid for sid,_ in sub]
    if explicit or matched:
        return (matched[0],"review_R02_explicit_subdivision") if len(matched)==1 else (None,None)
    return (main[0],"review_R02_main_concept") if len(main)==1 else (None,None)


def scope_patterns(targets):
    generic, duplicates = {}, {}
    for name, ids in targets.board.items():
        if name.endswith(("概念","板块","行业")):
            continue
        sectors = [q for q in ids if q.startswith("行业/")]
        concepts = {q for q in ids if q.startswith("概念/")}
        if len(sectors)==1 and concepts:
            generic[name] = sectors[0]
        if len(concepts)>1:
            duplicates[name] = concepts
    def pattern(names, ending):
        return re.compile("(?P<name>"+"|".join(re.escape(n) for n in sorted(names,key=len,reverse=True))+")"+ending,re.I)
    return (generic, pattern(generic, r"(?P<move>"+news.MOVE+")"),
            duplicates, pattern(duplicates,r"(?:细分(?:概念|板块)?|概念(?:板块)?|板块)?(?:"+news.MOVE+")"))


def bare_move_allowed(doc, text, match, targets, *, allow_homonym=False):
    start = match.start()
    before = text[:start]
    if not (news.local_subject(before) or re.search(r"(?:其中|板块方面|盘面上)\s*$",before)):
        return False
    move = match["move"]
    if move.startswith("指数") or (not allow_homonym and match["name"] in targets.names and not move.startswith("股")):
        return False
    if allow_homonym and match["name"] in targets.names:
        name = re.escape(match["name"])
        quote = SOURCE_ANCHOR.split(before)[-1] + SOURCE_ANCHOR.split(text[start:], maxsplit=1)[0]
        ticker = r"(?:\d{6}(?:\.(?:SZ|SH|BJ))?|(?:SZ|SH|BJ)\d{6})"
        if re.search(name+r"\s*[（(]\s*"+ticker+r"\s*[)）]|"+ticker+r"[：:\s]+"
                     +name+r"|(?:上市公司|个股|证券简称)[名为：:\s]*"+name,quote,re.I):
            return False
    # A quarterly product price or short historical comparison can appear inside a market close report.
    clause = re.split(r"[。；;\n【】]",before)[-1]
    if news.FORECAST.search(clause) or PAST_OR_CONDITIONAL.search(clause):
        return False
    local = before[-240:]
    domestic = list(DOMESTIC.finditer(local))
    foreign = list(FOREIGN.finditer(local))
    if foreign and (not domestic or foreign[-1].start()>domestic[-1].start()):
        return False
    if domestic:
        return True
    head = news.headline(doc["headline"]) or doc["headline"]
    return bool(DOMESTIC.search(head[:100]) and not FOREIGN.search(head[:100]))


def source_audit(stage, replay, scopes):
    """Resolve the native INI sections and parent names from the actual October source file."""
    if not any(d in replay.by_doc for d in DOCUMENTS.values()):
        return
    files = {}
    with ZipFile(ARCHIVE) as z:
        for source in ("block_2b.ini", "block_dff8.ini"):
            path = next(n for n in z.namelist() if n.lower() == (PREFIX + source).lower())
            files[source] = _ini(z.read(path))
    cols = []
    for case, day, sid, file, node in [
            ("R01", "2026-10-30", "行业/881273", "block_dff8.ini", "BC83"),
            ("R01", "2026-10-30", "概念/885525", "block_2b.ini", "DAE3"),
            ("R02", "2026-11-06", "概念/886053", "block_2b.ini", "C024"),
            ("R02", "2026-11-06", "概念/ths-local:AD4B", "block_2b.ini", "AD4B"),
            ("R03", "2026-11-03", "行业/881152", "block_dff8.ini", "DF9A"),
            ("R04", "2026-11-04", EDGE_AI, "block_2b.ini", "ABDB")]:
        if DOCUMENTS[case] not in replay.by_doc or (day, sid) not in replay.targets.daily.index:
            continue
        cfg = files[file]
        ref = replay.targets.daily.loc[day, sid]
        native = "BLOCK_STOCK_CONTEXT" if node in cfg.get("BLOCK_STOCK_CONTEXT", {}) else "SUBDIVISION_BLOCK_STOCK_CONTEXT"
        if sid.startswith("行业/"):
            native = "客户端行业层级及叶节点成分汇总"
        elif len([s for s in cfg[native][node].split(",") if s]) != ref.raw_count:
            raise ValueError("Native roster count mismatch: "+sid)
        parents = ""
        if native.startswith("SUBDIVISION"):
            parents = [cfg["SUBDIVISION_BLOCK_NAME_MAP_TABLE"][node]]
            child = node
            while True:
                sections = [k for k,v in cfg.items() if k.startswith("@") and child in v]
                if len(sections) != 1:
                    break
                parent_nodes = [k for sec,v in cfg.items() if sec.startswith("@") or sec=="SUBDIVISION_BLOCK_TREE"
                                for k,value in v.items() if value == sections[0]]
                if len(parent_nodes) != 1 or parent_nodes[0] == child:
                    break
                child = parent_nodes[0]
                parents.append(cfg["SUBDIVISION_BLOCK_NAME_MAP_TABLE"].get(child, cfg["BLOCK_NAME_MAP_TABLE"].get(child,child)))
            parents = " → ".join(reversed(parents))
        cols.append(dict(样例=case,交易日=day,原文ID=DOCUMENTS[case],当时名称=ref.scope_name_at_source,
                         作用域=sid,同花顺分类=sid.split("/")[0],客户端文件=file,客户端节点=node,原生成分区=native,
                         细分树路径=parents,原始成分数=int(ref.raw_count),在市A股数=ref.member_count,
                         名单实收时刻=ref.available_at,版本=ref.version_id,证据位置=ref.source,
                         当日股票代码="、".join(sorted(m["symbol"] for m in scopes[day, sid]))))
    pd.DataFrame(cols).to_csv(stage/"R01至R04名单来源.csv", encoding="utf-8-sig", index=False)


def apply(replay, stage, *, single_scope=False):
    stage = Path(stage)
    targets = replay.targets
    boards = defaultdict(list)
    for obs in replay.items.values():
        if obs["rule"] != "reported_basket_move" or obs["scope_type"] != "board":
            continue
        for did in {s["document_id"] for s in obs["spans"]}:
            boards[did].append(obs)
        prefer_industry(replay, obs)
    required = {"行业/881273","概念/885525","概念/886053","概念/ths-local:AD4B","行业/881152",EDGE_AI}
    requests = [dict(trade_date=day,scope_id=sid,scope_type="board")
                for day in targets.stocks for sid in required]
    rosters = targets.membership_for(requests)
    source_audit(stage, replay, rosters)
    audit = []
    tested = defaultdict(dict)
    generic, bare_pattern, duplicate_names, concept_pattern = scope_patterns(targets)
    concept_decisions = defaultdict(set)
    concept_audit = []
    for file, items in groupby(sorted(replay.docs, key=lambda d:d["file"]),key=lambda d:d["file"]):
        originals = source_rows(file)
        for original in items:
            doc = dict(original, body=originals[original["row"]].get("body") or "")
            day, did = doc["trade_date"], doc["document_id"]
            body = doc["body"]
            entries = boards.get(did, [])
            extra_anchors = defaultdict(list)
            concept_hits = []
            for field in ("body","headline"):
                text = doc[field]
                for match in bare_pattern.finditer(text):
                    name = news.key(match["name"])
                    sid = generic[name]
                    if not bare_move_allowed(doc,text,match,targets,allow_homonym=single_scope):
                        continue
                    if not single_scope:
                        if (day,sid) not in targets.daily.index:
                            continue
                        ref = targets.daily.loc[day,sid]
                        if not ref.eligible or name not in news.board_names(ref.scope_name_at_source):
                            continue
                    span = news.evidence(doc,field,match[0],match.start())
                    if single_scope:
                        concept_ids = {s for s in targets.board[name] if s.startswith("概念/")}
                        if len(concept_ids)==1:
                            concept = next(iter(concept_ids))
                        else:
                            concept, _ = concept_choice(day,name,concept_ids,match[0],targets)
                        fact = "single_bare|"+did+"|"+news.key(match[0])
                        for target in (sid,concept):
                            if not target:
                                continue
                            record = targets.daily.loc[day,target] if (day,target) in targets.daily.index else None
                            bad_label = (record is not None and record.eligible and
                                         name not in news.board_names(record.scope_name_at_source))
                            replay.add(day,"board",target,"single_bare_union",span["quote"],[span],
                                       group=fact+"|"+target,relation="explicit_scope_union",
                                       status="board_name_unverified_at_noon" if bad_label else None)
                    elif not any(o["scope_id"]==sid and o["relation"] in ("same_name_THS_board_context","THS_industry_board_market_observation") for o in entries):
                        replay.add(day,"board",sid,"review_R01_bare_industry",span["quote"],[span],
                                   group="review_bare_industry|"+did+"|"+sid,relation="THS_industry_board_market_observation")
                    extra_anchors[field].append((match.start(),match.end(),{sid}))
                for match in concept_pattern.finditer(text):
                    name = news.key(match["name"])
                    ids = duplicate_names[name]
                    prefix = text[:match.start()]
                    phrase = re.split(r"[。；;，,！!？?【】\n]",prefix)[-1][-45:] + match[0]
                    old = [o for o in entries if o["status"]=="ambiguous_scope_name" and set(o["candidate_scope_ids"])==ids]
                    chosen, rule = concept_choice(day,name,ids,phrase,targets)
                    if not chosen:
                        continue
                    if rule=="review_R02_main_concept" and not any(m in match[0] for m in ("板块","概念")):
                        continue
                    if not old:
                        if "概念" not in match[0] and name in generic and rule!="review_R02_explicit_subdivision":
                            continue
                        if rule!="review_R02_explicit_subdivision" and not news.local_subject(prefix):
                            continue
                        if news.FORECAST.search(phrase) or NON_MARKET.search(phrase) or (
                                FOREIGN.search(doc["headline"][:90]) and not DOMESTIC.search(phrase)):
                            continue
                    span = news.evidence(doc,field,match[0],match.start())
                    # Preserve the full qualifying phrase when the provider's subdivision is specifically named.
                    if rule=="review_R02_explicit_subdivision":
                        span = news.evidence(doc,field,phrase,match.end()-len(phrase))
                    repeated_head = field=="headline" or (text.startswith("【") and 0<=match.start()<text.find("】"))
                    concept_hits.append((name,chosen,rule,match[0],span,old,ids,repeated_head))
                    extra_anchors[field].append((match.start(),match.end(),ids))
            detailed = {name for name,_,rule,_,_,_,_,head in concept_hits if not head and rule=="review_R02_explicit_subdivision"}
            for name,chosen,rule,claim,span,old,ids,head in concept_hits:
                for o in old:
                    concept_decisions[o["observation_id"]].add(did)
                if head and name in detailed and rule=="review_R02_main_concept":
                    continue
                replay.add(day,"board",chosen,rule,claim,[span],group="review_concept|"+did+"|"+chosen,
                           relation="THS_main_or_subdivision_market_observation",candidates=ids)
                concept_audit.append(dict(交易日=day,原文ID=did,来源原句=span["quote"],采用规则=rule,选定名单=chosen,
                                          同名备选="、".join(sorted(ids))))
            if "物流业景气指数" in body and re.search(r"我国.{0,6}物流业景气指数|中国物流业景气指数|中国物流与采购联合会", body):
                for match in LOGISTICS.finditer(body):
                    sentence_start = max(body.rfind(p, 0, match.start()) for p in "。！？；【】") + 1
                    if re.search(r"美国|欧洲|全球|日本|韩国|海外|预测|预计",body[sentence_start:match.start()]):
                        continue
                    end = SOURCE_ANCHOR.search(body, match.end())
                    span = news.evidence(doc, "body", body[match.start():end.start() if end else match.end()], match.start())
                    ids = set(targets.board.get("物流", ()))
                    industry = [s for s in ids if s.startswith("行业/")]
                    chosen = industry or [s for s in ids if s.startswith("概念/")]
                    if len(chosen) == 1 and (day, chosen[0]) in targets.daily.index:
                        ref = targets.daily.loc[day, chosen[0]]
                        if ref.eligible and "物流" not in news.board_names(ref.scope_name_at_source):
                            continue
                        replay.add(day,"board",chosen[0],"review_R03_logistics_survey",span["quote"],[span],
                                   group="review_logistics|"+did,relation="domestic_industry_survey_context")
                    break
            if did not in boards and not extra_anchors and not AI_ANCHOR.search(body):
                continue
            original_scopes = {sid for obs in entries for sid in ([obs["scope_id"]] if obs["scope_id"] else obs["candidate_scope_ids"])}
            named = {}
            ai_names = set()
            incomplete_ai = False
            ai_proof = None
            for field in ("body", "headline"):
                text = doc[field]
                anchors = [(start,end,candidates) for typ,candidates,start,end,name in news.move_spans(text,targets)
                           if typ=="board" and original_scopes.intersection(candidates)]
                anchors.extend((m.start(),m.end(),{EDGE_AI}) for m in AI_ANCHOR.finditer(text))
                anchors.extend(extra_anchors[field])
                for start,end,ids in anchors:
                    left = max(text.rfind(p,0,start) for p in "。！？；【】") + 1
                    prefix = text[left:start]
                    if (news.FORECAST.search(prefix[-28:]) or NON_MARKET.search(prefix[-60:]) or
                            (news.VENUE.search(doc["headline"][:120]) and not re.search("A股|沪深",prefix[-30:]))):
                        continue
                    is_ai = EDGE_AI in ids and AI_ANCHOR.match(text,start)
                    if is_ai:
                        ai_proof = news.evidence(doc, field, text[start:end],start)
                    for label,quote,pos in named_moves(text,end,targets):
                        if not label:
                            if is_ai and quote:
                                incomplete_ai = True
                            continue
                        if is_ai:
                            ai_names.add(label)
                        if label not in named:
                            named[label] = news.evidence(doc,field,quote,pos)
            confirmed = {}
            for label,span in named.items():
                ids = targets.names[news.key(label)]
                sid = next(iter(ids)) if len(ids)==1 else None
                ident = targets.binding(doc,sid,label) if sid else (None,None)
                if sid and ident[0]:
                    confirmed[label] = sid
                replay.add(day,"stock",sid,"review_R04_named_stock_move",span["quote"],[span],
                           group="review_named_move|"+did+"|"+label,relation="reported_named_stock_price_move",
                           status="ambiguous_security" if sid is None else None,
                           identity=ident,candidates=ids if sid is None else ())
                candidates = {q for obs in entries for q in (obs["candidate_scope_ids"] or [obs["scope_id"]])}
                if ai_proof:
                    candidates.add(EDGE_AI)
                case = next((c for c,d in DOCUMENTS.items() if d==did),"")
                for scope in sorted(s for s in candidates if s in required):
                    members = {m["stock_id"] for m in rosters.get((day,scope),[])}
                    audit.append(dict(样例=case,交易日=day,原文ID=did,点名股票=label,证券代码=targets.stocks[day].at[sid,"symbol"] if sid in targets.stocks[day].index else "",
                        股票身份依据=ident[0],原句=span["quote"],待核名单=scope,当日名单内=sid in members if members else None))
            if ai_proof and (day, EDGE_AI) in targets.daily.index:
                ref = targets.daily.loc[day,EDGE_AI]
                if not ref.eligible or ref.scope_name_at_source != "端侧AI芯片":
                    continue
                members = {m["stock_id"] for m in rosters[day,EDGE_AI]}
                mismatch = any(confirmed[n] not in members for n in ai_names if n in confirmed)
                status = ("review_R04_examples_outside_roster" if mismatch else
                          "review_R04_examples_incomplete" if not ai_names or incomplete_ai or ai_names-set(confirmed) else None)
                related = [o for o in entries if o["scope_id"]==EDGE_AI]
                if related:
                    for obs in related:
                        tested[obs["observation_id"]][did] = status
                else:
                    replay.add(day,"board",EDGE_AI,"review_R04_conditional_board",ai_proof["quote"],[ai_proof],
                               group="review_ai_board|"+did,relation="conditional_narrow_board_context",status=status)
    for oid, resolved in concept_decisions.items():
        old = replay.items[oid]
        for did in resolved:
            replay.decisions[did].discard(oid)
        old["spans"] = [s for s in old["spans"] if s["document_id"] not in resolved]
        if not old["spans"]:
            del replay.items[oid]
    for oid, results in tested.items():
        obs = replay.items[oid]
        expected = {s["document_id"] for s in obs["spans"]}
        if results.keys() != expected:
            continue
        statuses = set(results.values())
        obs.update(rule="review_R04_conditional_board",relation="conditional_narrow_board_context",
                   status=next((s for s in ("review_R04_examples_outside_roster","review_R04_examples_incomplete") if s in statuses),None))
    pd.DataFrame(audit).to_csv(stage/"板块报道点名股核验.csv",encoding="utf-8-sig",index=False)
    pd.DataFrame(concept_audit, columns=["交易日","原文ID","来源原句","采用规则","选定名单","同名备选"]).drop_duplicates().to_csv(
        stage/"同名主概念与细分判定.csv",encoding="utf-8-sig",index=False)
