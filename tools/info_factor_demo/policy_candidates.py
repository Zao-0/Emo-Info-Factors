"""Screen frozen news versions for passages that merit an A-share policy review."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

from tools.info_factor_demo.single_policy import DECISIONS
from workspace_paths import PROJECT_ROOT


AUTHORITY = re.compile(
    r"中共中央(?:政治局|金融委员会)?|中央金融工作会议|中央经济工作会议|国务院(?:常务会议|金融委|办公厅)?|国常会|"
    r"中国人民银行|人民银行|中国央行|中国证监会|证监会|国家金融监督管理总局|(?:国家)?金融监管总局|"
    r"(?:中国)?财政部|国家发展改革委|国家发改委|中央汇金(?:公司)?|中国证券登记结算|中国结算|"
    r"(?:上海|深圳|北京)(?:证券交易所)|沪深(?:北|京)?(?:证券)?交易所|上交所|深交所|北交所"
)
FOREIGN_PREFIX = re.compile(r"(?:美国|美|英国|日本|韩国|法国|德国|俄罗斯|印度|香港|台湾|泰国|印尼|越南|巴西|澳大利亚|加拿大|新加坡|马来西亚)(?:政府|当地|地区)?(?:的)?$")
MARKET = re.compile(
    r"资本市场|[Aa]\s*股(?:市场)?|股票市场|证券市场|股市|股债市场|股票交易|上市公司|"
    r"稳市机制|平准基金|中长期资金.{0,5}入市|长期资金.{0,4}入市|国家队.{0,5}稳市|"
    r"股票回购增持再贷款|证券[、和]基金[、和]保险公司互换便利|融资(?:融券|保证金|买入)|融券(?:保证金|卖出)|转融通|"
    r"(?:股票|证券)交易印花税|交易经手费|存款准备金率|降准|降息|政策利率|公开市场操作|逆回购|"
    r"买断式逆回购|中期借贷便利|特别国债|赤字率"
)
ACTION = re.compile(r"决定|部署|要求|审议|批准|发布|印发|公布|宣布|实施|施行|调整|下调|提高|降低|调低|支持|推进|完善|加力|保障|开展")
OFFICIAL_SPEECH = re.compile(r"主持召开|召开|会议(?:指出|强调|要求|研究)|答记者问|新闻发布会|发布(?:通知|公告|报告)|公告称|印发|获批|经.{0,8}批准|负责人(?:介绍|表示)|决定|宣布")
OFFICIAL_ATTRIBUTION = re.compile(r"(?:"+AUTHORITY.pattern+r")(?:[：:]|.{0,18}(?:副主席|主席|行长|理事长|发言人|负责人).{0,35}(?:表示|指出|介绍|提到|致辞|强调))")
COMMENTARY = re.compile(r"解读|点评|有何意义|有何影响|如何影响|机构观点|分析师|券商首席|市场人士|受访专家|业内人士|机构(?:认为|表示|指出)|研报(?:称|认为|指出)|(?:证券|券商|基金经理).{0,8}(?:研报|认为|预测)")
SINGLE_ISSUER = re.compile(r"向特定对象发行|定增(?:获|募资)|发行股份购买资产|同意注册(?:批复|及核准)|财务造假案|证券市场禁入(?:措施|决定)|收到.{0,20}(?:立案告知书|警示函)")
DIGEST = re.compile(r"财经早餐|每日收评|早报|晚报|公告集锦|盘前.{0,5}(?:要闻|速递)|消息汇总|午间公告|市场要闻速递")
SENTENCE = re.compile(r"[^。！？；;\r\n]+[。！？；;]?")
REFERENCE = re.compile(r"(?:会议|该行|该所|该通知|通知|公告|该报告|该文件|上述会议)(?:还|同时)?(?:指出|强调|要求|提出|明确|显示|提及|决定|表示|称)")
MAX_GAP = 135
CONTEXT = 40
BRACKET_TITLE = re.compile(r"^\s*【([^】]+)】")


def fingerprint(value):
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", value).casefold()
    return sha256(text.encode()).hexdigest() if text else None


def near_authorities(text):
    for match in AUTHORITY.finditer(text):
        if match[0] in {"财政部", "证监会", "人民银行", "国务院"} and FOREIGN_PREFIX.search(text[max(0,match.start()-12):match.start()]):
            continue
        yield match


def passage_windows(text):
    """Require a named domestic actor and a market/tool in the same bounded context."""
    if not AUTHORITY.search(text) or not MARKET.search(text):
        return
    previous = None
    for sentence in SENTENCE.finditer(text):
        lo, hi = sentence.span()
        # An explicit anaphoric statement may inherit a nearby issuer across one sentence.
        if previous and REFERENCE.search(sentence[0][:25]) and not text[previous.end():lo].strip(" \t"):
            lo = previous.start()
        previous = sentence
        fragment = text[lo:hi]
        actors = list(near_authorities(fragment))
        if not actors:
            continue
        windows = []
        for topic in MARKET.finditer(fragment, sentence.start()-lo):
            actor = min(actors,key=lambda m:max(0,m.start()-topic.end(),topic.start()-m.end()))
            if max(0,actor.start()-topic.end(),topic.start()-actor.end()) > MAX_GAP:
                continue
            left = max(0,min(topic.start(),actor.start())-CONTEXT)
            right = min(len(fragment),max(topic.end(),actor.end())+CONTEXT)
            windows.append((lo+left,lo+right))
        merged = []
        for left,right in sorted(windows):
            if merged and left<=merged[-1][1]:
                merged[-1] = (merged[-1][0],max(right,merged[-1][1]))
            else:
                merged.append((left,right))
        yield from merged


def matched_passages(headline, body):
    matches = []
    for field,text in (("body",body),("headline",headline)):
        if field=="headline" and text and text in body:
            continue
        for start,end in passage_windows(text):
            quote = text[start:end]
            matches.append(dict(field=field,start=start,end=end,quote=quote,
                authority_terms=sorted({m[0] for m in near_authorities(quote)}),
                market_or_tool_terms=sorted(set(MARKET.findall(quote))),
                action_terms=sorted(set(ACTION.findall(quote))),passage_fingerprint=fingerprint(quote)))
    return matches


def attribution(headline, passages, url):
    text = "\n".join(p["quote"] for p in passages)
    commentary = bool(COMMENTARY.search(headline) or COMMENTARY.search(text))
    official = any(OFFICIAL_SPEECH.search(t) or OFFICIAL_ATTRIBUTION.search(t) for t in (headline,text))
    if commentary:
        return "commentary_with_official_cues" if official else "commentary_cues"
    if re.match(r"https?://(?:[^/]+\.)?(?:gov\.cn|sse\.com\.cn|szse\.cn|bse\.cn|pbc\.gov\.cn)(?:/|$)",url or ""):
        return "official_site_link"
    return "reported_official_action_cues" if official else "attribution_unconfirmed"


def reviewed_coverage(frame, all_ids):
    hits = frame.set_index("document_id").matched_passages.to_dict()
    review = []
    for decision in DECISIONS:
        if decision.current[0] not in all_ids:
            continue
        stories = (decision.current, *decision.duplicates)
        documents = [doc for doc,quote in stories if doc in hits]
        # Match the start of the reviewed factual passage; a multi-topic digest can match another item.
        support = [doc for doc,quote in stories if any(quote[:12] in m["quote"] for m in hits.get(doc,[]))]
        review.append(dict(event_id=decision.event_id,reviewed_grade=decision.grade,
            primary_document_id=decision.current[0],primary_is_candidate=decision.current[0] in hits,
            linked_documents=len(stories),candidate_documents=documents,reviewed_passage_lead_found_in=support,
            interpretation="matched_reviewed_passage" if support else
                "different_passage_or_boundary" if documents else "no_domestic_authority_and_market_or_tool_in_window"))
    return review


def build(stage, prior):
    stage,prior = Path(stage),Path(prior)
    stage.mkdir(exist_ok=True,parents=True)
    docs = pd.read_parquet(prior/"monthly_news_documents.parquet")
    if not docs.document_id.is_unique:
        raise ValueError("Duplicate document_id in frozen universe")
    rows = []
    scanned = 0
    for file, selected in docs.groupby("file",sort=True):
        originals = json.loads((PROJECT_ROOT/file).read_bytes())
        for d in selected.itertuples(index=False):
            raw = originals[d.source_row]
            body = raw.get("body") or ""
            if raw["document_id"]!=d.document_id or sha256(body.encode()).hexdigest()!=d.body_sha256:
                raise ValueError(f"Source version mismatch: {d.document_id}")
            headline = raw.get("headline") or ""
            if headline!=(d.headline or ""):
                raise ValueError(f"Headline version mismatch: {d.document_id}")
            scanned += 1
            matches = matched_passages(headline,body)
            if not matches:
                continue
            bracket = BRACKET_TITLE.match(headline)
            url = raw.get("source_url")
            rows.append(dict(document_id=d.document_id,trade_date=d.trade_date,published_at=d.published_at,
                first_received_at=d.first_received_at,source=d.source,source_file=file,source_row=d.source_row,
                source_url=url,headline=headline,body_sha256=d.body_sha256,
                headline_fingerprint=fingerprint(bracket[1] if bracket else headline),matched_passages=matches,
                headline_has_issuer_case_cue=bool(SINGLE_ISSUER.search(headline)),
                headline_has_digest_cue=bool(DIGEST.search(headline)),
                attribution_cue=attribution(headline,matches,url),status="lexical_candidate"))
    frame = pd.DataFrame(rows).sort_values(["trade_date","published_at","document_id"],ignore_index=True)
    if not frame.document_id.is_unique or scanned!=len(docs):
        raise ValueError("Candidate population mismatch")
    frame.to_parquet(stage/"market_policy_candidates.parquet",index=False,compression="zstd")
    summary = dict(scanned_documents=scanned,candidate_documents=len(frame),
        matched_passages=sum(len(x) for x in frame.matched_passages),scanned_publisher_files=docs.file.nunique(),
        scanned_per_source={str(k):int(v) for k,v in docs.source.value_counts().items()},
        candidates_per_attribution=dict(Counter(frame.attribution_cue)),
        candidate_headlines_with_issuer_case_cue=int(frame.headline_has_issuer_case_cue.sum()),
        candidate_headlines_with_digest_cue=int(frame.headline_has_digest_cue.sum()),
        distinct_candidate_body_hashes=frame.body_sha256.nunique(),
        distinct_candidate_headline_fingerprints=frame.headline_fingerprint.nunique(),
        reviewed_monthly_event_checks=reviewed_coverage(frame,set(docs.document_id)),
        scope_note="逐条校验 v7 原文正文哈希。候选仅供复核；未命中仍未评级。用原文主体与市场或工具词的相近命中筛选，可能漏掉隐含政策或跨长段归属。",
        attribution_note="语态由标题或证据段字面线索判断，出现官方动作和媒体解读时保留双重线索；此标记不能证明来源权威或存在政策增量。",
        matching_note="正文或标题同句匹配，明确回指会议或通知时最多回溯上一句，跨行禁连。主体和市场/工具间距最多135字。字符偏移左闭右开。",
        duplicate_note="正文哈希、标题和证据段指纹为重复报道线索。相似报道仍保留，事件合并须再核对。")
    (stage/"market_policy_candidate_scan.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding="utf8")
    return summary


if __name__=="__main__":
    from tools.info_factor_demo.monthly_reviewed import FINAL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",required=True,type=Path)
    parser.add_argument("--prior",default=FINAL,type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.stage,args.prior),indent=2,ensure_ascii=False))
