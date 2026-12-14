"""Replay the user's four social-text decisions against the month's archived utterances."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

from tools.info_factor_demo import monthly_emotion as emo
from tools.info_factor_demo.emotions import AUTHOR, ID, PLATFORM, SCORE, STAMP, clean_text, stamp
from tools.info_factor_demo.monthly_publication import FINAL as PUBLICATION


COPPER = {"铜", "商品铜", "期铜", "沪铜", "铜价", "铜期货", "沪铜期货", "伦铜"}
SEA_NAMES = {"亨通": "亨通光电", "亨通光电": "亨通光电", "中天": "中天科技", "中天科技": "中天科技"}
BUSINESS = re.compile(r"(?P<owner>[\u4e00-\u9fffA-Za-z0-9＊*]{2,9})的"
                      r"(?P<business>[\u4e00-\u9fffA-Za-z0-9]{1,14})(?:业务|板块|业务线)")
SURVIVAL = re.compile(r"(?:所有|这些|这批|这轮)?(?:被|进|进入|纳入)?监管的(?:票|股票|股)[，,、：:\s]+"
                      r"只有\s*(?P<company>[\u4e00-\u9fffA-Za-z0-9＊*]{2,10}?)\s*(?:还|仍然|仍)?活着"
                      r"(?=$|[。！!，,；;\s])")
PENDING = re.compile(r"低开(?:就)?(?:是|等于)?送钱")
SUFFIX = re.compile(r"(概念板块|行业板块|概念|板块|行业)$")
RULES = {"R01": "同名行业和概念按原文用词区分",
         "R07": "待更多上下文", "R08": "铜商品原生情绪", "R09": "分句归属公司业务",
         "R10主题": "物理AI主题情绪", "R10个股": "监管同组中唯一存续的个股正向情绪",
         "裸名双域": "裸名行业与概念分别接收", "股吧同名股": "股吧明确态度优先给唯一同名个股"}


@lru_cache(maxsize=2)
def original_page(source):
    return json.loads((emo.ROOT / source).read_bytes())["payload"]["data"]


def missed_comparisons(page):
    # The v6 lexical cache covered direct stance words. The newly admitted
    # comparative can stand alone, so inspect the actual source pages as well.
    raw = (emo.ROOT / page.source_path).read_bytes()
    if not all(word in raw for word in ("活着".encode(), "监管".encode(), "只有".encode())):
        return []
    if sha256(raw).hexdigest() != page.file_sha256:
        raise ValueError(f"Archived emotion response changed: {page.source_path}")
    envelope = json.loads(raw)
    ep = page.endpoint
    found = []
    for i, r in enumerate(envelope["payload"]["data"]):
        if r.get("retweet_from") or not all(r.get(k) for k in (AUTHOR[ep], ID[ep], STAMP[ep])):
            continue
        title, body = (str(r.get(k) or "") for k in ("title","content"))
        if emo.TOKEN.search(title) or emo.TOKEN.search(body) or "模拟组合" in title+body:
            continue
        title, body = clean_text(title), clean_text(body)
        text = body if not title or title in body else (title+"。"+body).strip("。")
        if not SURVIVAL.search(text):
            continue
        pub, rec = stamp(r[STAMP[ep]]), stamp(page.raw_available_at)
        if emo.START <= pub < emo.STOP:
            found.append((page.run, ep, f"{PLATFORM[ep]}:{ep}:{r[ID[ep]]}", str(r[AUTHOR[ep]]),
                          pub.isoformat(), rec.isoformat(), max(pub,rec).isoformat(), text, page.source_path, i))
    return found


class Review:
    def __init__(self,rosters, *, single_scope=False):
        self.single_scope = single_scope
        self.audit = {}
        self.accepted = {}
        self.shared_names = defaultdict(lambda:defaultdict(lambda:defaultdict(set)))
        daily=pd.read_parquet(rosters/"noon_roster_daily.parquet",columns=[
            "trade_date","scope_id","scope_name_at_source","eligible","available_at"])
        catalog=pd.read_parquet(rosters/"noon_roster_catalog.parquet",columns=["scope_id","category","scope_name"])
        current=daily[daily.eligible].merge(catalog[catalog.category.isin(["行业","概念"])],on="scope_id",validate="m:1")
        cutoffs={day:stamp(day+"T12:00:00+08:00") for day in current.trade_date.unique()}
        for r in current.itertuples():
            if pd.notna(r.scope_name_at_source) and stamp(r.available_at)<cutoffs[r.trade_date]:
                stem=SUFFIX.sub("",emo.norm(r.scope_name_at_source))
                self.shared_names[r.trade_date][stem][r.category].add(r.scope_id)
        if single_scope:
            # Keep both potential paths visible during an incomplete roster day. An
            # unavailable scope can only yield an audited gap in the downstream join.
            missing=daily[~daily.eligible].merge(catalog[catalog.category.isin(["行业","概念"])],
                                                on="scope_id",validate="m:1")
            for r in missing.itertuples():
                if pd.notna(r.scope_name):
                    stem=SUFFIX.sub("",emo.norm(r.scope_name))
                    self.shared_names[r.trade_date][stem][r.category].add(r.scope_id)

    def method(self,doc,kind,key,quote):
        rule = self.accepted.get((doc,kind,key,quote))
        return f"人工规则{rule}·{RULES[rule]}" if rule else "明确对象及本人表达"

    def resolve(self, existing, text, targets, doc, source, row, day):
        if not existing and not any(word in text for word in ("铜", "物理", "亨通", "中天", "的", "送钱")):
            return existing
        results = list(existing)

        def decision(rule, quote, target, method, clause_scores=None):
            self.audit.setdefault((doc,rule,quote,target),
                dict(规则=rule,归属交易日=day,原文ID=doc,判读原句=quote,目标=target,处理=method,原件路径=source,行号=row))
            if clause_scores is not None:
                metric, value, kind, basis, label = clause_scores
                self.accepted[doc,kind,target,quote] = rule
                results.append((metric,value,quote,(kind,target,basis,label)))

        if PENDING.search(text) and "机器人" in text:
            for entry in existing:
                metric,_,quote,(kind,key,_,label) = entry
                if kind=="unqualified_theme" and label=="机器人" and metric=="STANCE":
                    if self.single_scope:
                        decision("R07",PENDING.search(text).group(),"","未给出方向，仅留待判原句")
                    else:
                        decision("R07",text,"","方向和对象均待判断")
                    results.remove(entry)
        if emo.OTHER_SPEAKER.search(text) or emo.UNCERTAIN.search(text):
            return results

        changed_quotes = set()
        for raw in emo.SPLIT.split(text):
            clause = raw.strip(" \t…~～：:")
            if len(clause)>110 or not emo.TOKEN.search(clause):
                continue
            match = emo.POST_BOUND.fullmatch(clause) or emo.PRE_BOUND.fullmatch(clause)
            if match is None or match["p"] not in SCORE:
                continue
            label = emo.PREFIX_NAME.sub("", match["target"].strip(" 。$#【】")).strip()
            metric, value = "STANCE", SCORE[match["p"]]
            if label in COPPER:
                decision("R08",clause,"commodity:CU","仅商品原生情绪",
                         (metric,value,"commodity","原文明确评价铜或铜价","铜"))
            elif emo.norm(label)=="物理ai":
                boards = {k for kind,k in targets.topic_names.get(emo.norm(label),()) if kind=="board"}
                if len(boards)!=1:
                    continue
                decision("R10主题",clause,next(iter(boards)),"按当日概念名单投射",
                         (metric,value,"board","作用域名称","物理AI"))
            elif (baskets:=self.shared_names[day].get(SUFFIX.sub("",emo.norm(label)))) and (
                    len(baskets)==2 or (self.single_scope and ("行业" in baskets or doc.startswith("eastmoney_guba:")) and
                                         targets.stock_labels.get(emo.norm(label)))):
                token=emo.norm(label)
                suffix=SUFFIX.search(token)
                if self.single_scope:
                    stocks=targets.stock_labels.get(token,set())
                    if not suffix and stocks and doc.startswith("eastmoney_guba:"):
                        if len(stocks)!=1:
                            continue
                        decision("股吧同名股",clause,next(iter(stocks)),"股吧原句明确评价唯一同名股票",
                                 (metric,value,"self","当日简称",label))
                    else:
                        categories=(["概念"] if suffix and "概念" in suffix.group() else
                                    ["行业"] if suffix else ["行业","概念"])
                        for category in categories:
                            keys=baskets.get(category,set())
                            if len(keys)!=1:
                                continue
                            decision("R01" if suffix else "裸名双域",clause,next(iter(keys)),
                                     "按当日同花顺"+category+"名单归属",
                                     (metric,value,"board","作用域名称",label))
                    changed_quotes.add(clause)
                    continue
                if not suffix and (token=="机器人" or targets.stock_labels.get(token)):
                    continue
                category="概念" if suffix and "概念" in suffix.group() else "行业"
                if len(baskets[category])!=1:
                    continue
                key=next(iter(baskets[category]))
                if any(v[2]==clause and v[3][:2]==("board",key) for v in existing):
                    continue
                decision("R01",clause,key,"按当日同花顺"+category+"名单归属",
                         (metric,value,"board","作用域名称",label))
            else:
                business = BUSINESS.fullmatch(label)
                owner = business["owner"] if business else label
                if owner in SEA_NAMES:
                    full_name = SEA_NAMES[owner]
                    if owner!=full_name and not (business and "海缆" in business["business"]):
                        # A short colloquial name alone needs a company identity
                        # in that utterance or in the platform's own security tag.
                        if full_name not in text and not self.platform_names_stock(targets,full_name,source,row):
                            continue
                elif business:
                    full_name = owner
                else:
                    continue
                skeys = targets.stock_labels.get(emo.norm(full_name),set())
                if len(skeys)!=1:
                    continue
                symbol = next(iter(skeys))
                # Preserve an explicit full issuer name already covered by the baseline.
                if not business and owner==full_name and any(v[2]==clause and v[3][:2]==("self",symbol) for v in existing):
                    continue
                decision("R09",clause,symbol,"作者评价的公司",
                         (metric,value,"self","当日简称",full_name))
            changed_quotes.add(clause)

        if "活着" in text:
            for match in SURVIVAL.finditer(text):
                name,quote = match["company"],match.group()
                symbols = targets.stock_labels.get(emo.norm(name),set())
                if len(symbols)!=1:
                    continue
                decision("R10个股",quote,next(iter(symbols)),"比较中唯一被肯定的公司",
                         ("STANCE",1.0,"self","当日简称",name))
        return [value for value in results if value not in existing or value[2] not in changed_quotes
                or self.accepted.get((doc,value[3][0],value[3][1],value[2]))]

    @staticmethod
    def platform_names_stock(targets,name,path,row):
        if row is None:
            return False
        symbols = targets.stock_labels.get(emo.norm(name),set())
        if len(symbols)!=1:
            return False
        code,market = next(iter(symbols)).split(".")
        original = original_page(path)[int(row)]
        return (str(original.get("bar_code") or "")==code or
                str(original.get("stock_code") or "").upper()==market+code)


def build(stage,prior=PUBLICATION, *, single_scope=False):
    stage,prior = Path(stage),Path(prior)
    pages = pd.read_parquet(prior/"monthly_emotion_pages.parquet")
    active = pages[~pages.excluded_late & pages.raw_available_at.map(lambda v: stamp(v)>=emo.START)]
    with ThreadPoolExecutor(6) as pool:
        extra = [row for batch in pool.map(missed_comparisons,active.itertuples(),chunksize=8) for row in batch]
    review = Review(stage, single_scope=single_scope)
    summary=emo.build(stage,emo.BASE,review=review,extra_candidates=pd.DataFrame(extra,columns=emo.TEXT_FIELDS),
                      identity_bindings=prior/"news_name_ticker_bindings.parquet")
    pd.DataFrame(review.audit.values()).to_csv(stage/"情绪人工规则逐句结果.csv",index=False,encoding="utf-8-sig")
    return {**summary,"extra_comparative_candidates":len(extra),**verify(stage,single_scope=single_scope)}


def verify(stage, *, single_scope=False):
    stage=Path(stage)
    evidence=pd.read_parquet(stage/"monthly_emotion_evidence.parquet")
    obs=pd.read_parquet(stage/"monthly_emotion_observations.parquet")
    links=pd.read_parquet(stage/"monthly_emotion_links.parquet")
    native=obs[obs.scope_type.eq("commodity")]
    if native.recipient_count.ne(0).any() or native.status.ne("native_commodity").any():
        raise ValueError("Copper must remain a native commodity observation")
    native.to_parquet(stage/"monthly_emotion_native_commodities.parquet",index=False,compression="zstd")
    scored=evidence[evidence.method.str.startswith("人工规则")].copy()
    scored["规则"]=scored.method.str.removeprefix("人工规则").str.partition("·")[0]
    exploded=obs.explode("evidence_ids")
    source=exploded.merge(scored,left_on="evidence_ids",right_on="evidence_id",validate="m:1")
    edges=source.merge(links[["observation_id","stock_id","symbol"]],on="observation_id",how="left")
    review_file=stage/"情绪人工规则逐句结果.csv"
    audit=pd.read_csv(review_file,encoding="utf-8-sig",keep_default_na=False)
    groups=edges.groupby(["规则","document_id","excerpt","target_key"])
    for i,row in audit.iterrows():
        k=tuple(row[col] for col in ("规则","原文ID","判读原句","目标"))
        found=groups.get_group(k) if k in groups.groups else edges.iloc[:0]
        audit.loc[i,"已保留证据ID"]="|".join(sorted(set(found.evidence_id)))
        audit.loc[i,"作用域观测ID"]="|".join(sorted(set(found.observation_id)))
        audit.loc[i,"实际接收股票数"]=found.stock_id.nunique()
    audit["实际接收股票数"]=audit["实际接收股票数"].astype(int)
    audit.to_csv(review_file,index=False,encoding="utf-8-sig")

    from tools.info_factor_demo.publication_review import CASES
    case={rule:doc for rule,doc,*_ in CASES}
    pending=audit[(audit.规则=="R07") & (audit.原文ID==case["R07"])]
    if single_scope:
        robot=edges[edges.document_id.eq(case["R07"])]
        if (len(pending)!=1 or set(robot.excerpt)!={"看好机器人"} or set(robot.symbol)!={"300024.SZ"}
                or set(robot.score)!={1.} or set(robot.scope_type_x)!={"self"}):
            raise ValueError("R07 must reach exactly the named robot issuer with only the explicit positive clause")
    elif len(pending)!=1 or evidence.document_id.eq(case["R07"]).any():
        raise ValueError("R07 still has an inferred direction or security")
    copper=source[source.document_id==case["R08"]]
    if copper.empty or set(copper.status)!={"native_commodity"} or set(copper.score)!={1.}:
        raise ValueError("R08 did not reach the native copper series")
    for key,symbol in [("R09","600487.SH"),("R10个股","301313.SZ")]:
        part=edges[(edges.document_id==case[key[:3]]) & (edges.规则==key)]
        if set(part.symbol)!={symbol} or set(part.score)!={1.}:
            raise ValueError(f"{key} attributed to unintended security or direction")
    topic=edges[(edges.document_id==case["R10"]) & (edges.规则=="R10主题")]
    expected=pd.read_parquet(stage/"noon_roster_members.parquet",columns=["symbol"],
        filters=[("trade_date","=",topic.trade_date.iloc[0]),("scope_id","=",topic.scope_id.iloc[0])]) if len(topic) else None
    if expected is None or set(topic.symbol)!=set(expected.symbol) or set(topic.score)!={1.}:
        raise ValueError("R10 reporting-window physical AI roster and polarity disagree")
    return {"reviewed_documents":scored.groupby("规则").document_id.nunique().to_dict()}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",required=True,type=Path)
    parser.add_argument("--prior",type=Path,default=PUBLICATION)
    args=parser.parse_args()
    print(build(args.stage,args.prior))
