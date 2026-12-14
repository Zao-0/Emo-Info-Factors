"""Project explicit affiliate fundraising and domestic computing coverage to dated A-share targets."""
from collections import defaultdict
import json
from pathlib import Path
import re

import pandas as pd

from tools.info_factor_demo import monthly_news as news
from workspace_paths import PROJECT_ROOT


COMPUTE = "概念/885957"
AUDIT = "人工规则_关联融资与国产算力明细.csv"
PREFIX = r"(?:^|[\s，,。；;：:【】！？])"
NAME = r"[\u4e00-\u9fffA-Za-z0-9·]{2,26}?"
RECENT = r"(?:(?:近期|近日|日前|已于近日|宣布|正式|成功|已经|已|今年|本月))*"
CAPITAL = r"(?:完成|获得|获)(?:了)?[\dA-Za-z一二两三四五六七八九十百千万亿数近超逾约余点.人民币美元港元战略天使种子轮股权投资级别及+\-]{1,36}融资"
FUND = re.compile(PREFIX + rf"(?P<recipient>{NAME}){RECENT}{CAPITAL}")
FOUNDERS = re.compile(r"(?:是|系)?由(?P<parents>[^。，；！？\n]{2,120}?)(?:共同|联合|合资)(?:发起)?(?:成立|设立|组建)")
PARENT_TYPE = r"(?:控股子公司|全资子公司|参股公司|合资公司|子公司)"
CHILD_CASH = re.compile(
    rf"(?P<relation>{PARENT_TYPE})(?P<recipient>{NAME}){RECENT}(?P<action>"
    rf"{CAPITAL}|(?:收到|获得)本轮投资者[^。，；！？\n]{{1,25}}增资款)")

# Match an actual opinion, sector move, or broad supply/demand statement. A narrower
# noun immediately following 算力 (e.g. 租赁 or 芯片) does not satisfy the broad subject.
DOMESTIC = r"(?:(?:国产|国内|中国|A股)\s*(?:AI\s*)?算力|东数西算(?:[（(]算力[)）])?)"
BROAD = DOMESTIC + r"(?:产业链|产业|板块|概念|行业|领域|链)?"
NARROW = r"(?!产业链|产业|行业|板块|概念|领域|链|租赁|调度|服务|芯片|硬件|厂商|系统|集群|核心|中心|企业|技术|设备|基础设施|网络|平台)"
SCOPE = BROAD + NARROW
PREDICATE = r"(?:看好|看多|看空|看淡|看衰|乐观|悲观)"
BEFORE = re.compile(
    rf"(?:(?:不再|仍然|仍|并不|并非|不|继续|持续|长期|坚定)?{PREDICATE}|建议(?:关注|配置))"
    rf"(?:对|包括|的是)?(?:北美(?:AI)?(?:算力(?:产业链)?)?(?:和|及|与|、))?"
    rf"(?P<scope>{SCOPE})(?=的|等|方[向面]|[。；，、！？：: 【】]|$)", re.I)
AFTER = re.compile(
    rf"(?P<scope>{SCOPE})(?:的)?(?:发展前景|后市|中长期|长期|前景|中期|短期)?"
    rf"(?:保持|依然|仍然|仍|继续)?(?:{PREDICATE}|有望同步受益)", re.I)
FUNDAMENTAL = re.compile(
    rf"(?P<scope>{SCOPE})(?:的)?(?:领域)?(?:市场)?(?:需求|供给|景气度)"
    r"(?:整体|持续|边际|明显|稳步|显著|依然|仍然|正在)?(?:改善|上升|提升|向好|向上|增长|扩张|下降|收缩|走弱|放缓)", re.I)
PRICE = (r"(?:持续|集体|逆势|继续|今日|盘中|早盘|午后|震荡|整体|再度|大幅|明显)*"
         r"(?:走强|走弱|领涨|领跌|拉升|回落|反弹|上涨|下跌|下挫|上扬|走高|走低|保持强势|活跃|分化|发酵|调整)")
MOVE = re.compile(rf"(?P<scope>{SCOPE}){PRICE}", re.I)
UNQUALIFIED = re.compile(rf"(?P<scope>(?:AI\s*)?算力(?:板块|概念|产业链|行业|链)){PRICE}", re.I)
A_MARKET = re.compile(r"A股|沪深两市|沪深股市|沪指|深成指|科创50|创业板(?:指|市场|[\u4e00-\u9fff]{2,8}指数)")
OTHER_MARKET = re.compile(r"北美|美国|欧洲|全球|海外|美股|港股|英股|日股|日韩|恒生|纳斯达克")
OWN_REQUIREMENT = re.compile(r"(?:公司|我司|企业|集团|自身|本地|当地|客户|部门|本厂|其)(?:的|自有|自身)?$")
UNCERTAIN = re.compile(r"(?:能否|是否|一旦|如果|假如|倘若|若是)(?:预计|将会|出现|看到|能够|进一步|继续|仍然|持续)?$")
COMPUTE_RULES = [(BEFORE, "domestic_compute_outlook"), (AFTER, "domestic_compute_outlook"),
                 (FUNDAMENTAL, "domestic_compute_fundamentals"), (MOVE, "domestic_compute_basket_move")]
BOUNDARY = re.compile(r"[。！？?!；;\n【】]")


def finance_facts(text, listed):
    """Require the named borrower and its founder or owner to be connected in the original."""
    if not any(w in text for w in ("融资", "增资款")):
        return
    for funding in FUND.finditer(text):
        recipient = funding["recipient"]
        if recipient in ("公司", "该公司", "企业") or re.search("计划|拟|预计|未来|未能", recipient):
            continue
        for founder in FOUNDERS.finditer(text):
            context = text[max(0, founder.start()-90):founder.start()]
            if not re.search(re.escape(recipient) +
                             r"(?:成立于[^。！？；，]{1,45})?[，,\s]*$", context):
                continue
            names = founder["parents"]
            for name in listed.finditer(names):
                tail = names[name.end():]
                if re.match(r"^(?:[（(][^（）()。；]{1,16}[）)])?(?:等|及|和|与|、|$)", tail):
                    rel_start = founder.start()-len(context)+context.rfind(recipient)
                    yield name[0], recipient, (funding.start("recipient"), funding.end()), (rel_start, founder.end())
    for child in CHILD_CASH.finditer(text):
        lead = text[max(0, child.start()-65):child.start()]
        for name in listed.finditer(lead):
            # A named issuer either describes its own subsidiary, or is followed
            # immediately by the relationship term.
            if re.fullmatch(r"(?:的|旗下|(?:近日|日前)?(?:公告|披露|宣布|表示)[称，,：:\s]*(?:其|公司(?:的)?))?", lead[name.end():]):
                yield name[0], child["recipient"], (child.start("recipient"), child.end()), (
                    child.start()-len(lead)+name.start(), child.end("recipient"))


def compute_fact(text):
    if "算力" not in text and "东数西算" not in text:
        return None
    # Text often repeats the headline inside 【】. Prefer the actual report and use
    # headline evidence only if no separate report passage expresses the relation.
    end = text.find("】")+1 if text.startswith("【") else 0
    for start, stop in [(end, len(text)), (0, end)]:
        for pattern, relation in [*COMPUTE_RULES, (UNQUALIFIED, "domestic_compute_basket_move")]:
            for match in pattern.finditer(text, start, stop):
                # Keep the published statement including its speaker and any coordinated
                # foreign clause as proof. Only the domestic matched subject is assigned.
                left = max((s.end() for s in BOUNDARY.finditer(text, max(start,match.start()-200), match.start())),
                           default=max(start, match.start()-200))
                right = BOUNDARY.search(text, match.end(), min(stop,match.end()+220))
                end_at = right.start() if right else min(stop,match.end()+220)
                prefix = text[left:match.start()]
                if UNCERTAIN.search(prefix) or text[end_at:end_at+1] in ("？", "?"):
                    continue
                if relation == "domestic_compute_fundamentals" and OWN_REQUIREMENT.search(prefix):
                    continue
                if pattern == UNQUALIFIED:
                    context = text[left:end_at]
                    if not (A_MARKET.search(context) and not OTHER_MARKET.search(context)
                            and news.local_subject(prefix)):
                        continue
                return relation, match["scope"], match.span(), (left, end_at)
    return None


def apply(replay, stage):
    targets = replay.targets
    listed = re.compile("|".join(re.escape(n) for n in sorted(targets.names, key=lambda n: (-len(n), n))))
    by_file = defaultdict(list)
    for d in replay.docs:
        by_file[d["file"]].append(d)
    audit = []
    for file, docs in sorted(by_file.items()):
        raw_rows = json.loads((PROJECT_ROOT/file).read_bytes())
        for d in docs:
            raw = raw_rows[d["row"]]
            if raw["document_id"] != d["document_id"] or news.token(raw.get("body") or "") != d["body_sha256"]:
                raise ValueError("Incorrect original for reviewed relation: " + d["document_id"])
            field = "body" if raw.get("body") else "headline"
            text = raw.get(field) or ""
            doc = {**d, field: text}
            day, did = d["trade_date"], d["document_id"]
            def span(pair):
                a, b = pair
                return news.evidence(doc, field, text[a:b], a)
            seen_parents = set()
            for name, recipient, funding, relationship in finance_facts(text, listed):
                if (name, recipient) in seen_parents:
                    continue
                targets_for_name = targets.names[name] & set(targets.stocks[day].index)
                if len(targets_for_name) != 1:
                    continue
                sid, = targets_for_name
                proof = [span(funding), span(relationship)]
                replay.add(day, "stock", sid, "review_R05", proof[0]["quote"], proof,
                           group="review_R05|"+did+"|"+sid+"|"+recipient,
                           relation="affiliate_fundraising", identity=targets.binding(doc, sid, name))
                audit.append(("R05", day, did, sid, name, recipient, "affiliate_fundraising",
                              proof[0]["quote"], proof[1]["quote"], file, d["row"]))
                seen_parents.add((name, recipient))
            found = compute_fact(text)
            if found:
                relation, target, matched, context = found
                proof = [span(matched), span(context)] if matched!=context else [span(matched)]
                status = None
                if (day,COMPUTE) in targets.daily.index:
                    entry = targets.daily.loc[(day,COMPUTE)]
                    if entry.eligible and news.key(entry.scope_name_at_source) != news.key("东数西算(算力)"):
                        status = "board_name_unverified_at_noon"
                replay.add(day, "board", COMPUTE, "review_R06", proof[0]["quote"], proof,
                           status=status, group="review_R06|"+did, relation=relation)
                audit.append(("R06", day, did, COMPUTE, "东数西算(算力)", target, relation,
                              proof[0]["quote"], proof[-1]["quote"], file, d["row"]))
    pd.DataFrame(audit,columns=["规则","交易日","原文ID","接收对象ID","名称","原文中的融资方或算力对象",
                                "关系","原文陈述","原文关系证据或观点上下文","原件路径","原件行号"]).to_csv(
        Path(stage)/AUDIT, index=False, encoding="utf-8-sig")
