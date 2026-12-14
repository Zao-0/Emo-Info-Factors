"""Replay a small, evidence-checked sample of A-share market policy decisions."""
import argparse
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from workspace_paths import PROJECT_ROOT


ARCHIVE = "data/reference_sources/policy_documents/market_policy_review_20261130.json"
CALENDAR = PROJECT_ROOT / "config/calendars/xshg-2019-2026.json"
NEW = "NEWS_MARKET_POLICY_NEW_SCORE"
ACTIVE = "NEWS_MARKET_POLICY_ACTIVE_SCORE"
WEIGHTS = (0.0, 1.0, 2.0)
HUJIN = "council_huijin_20261127"
MARGIN = "margin_minimum_20261122"
REVIEW_SCOPE = "selected_reviewed_policy_events_only"


@dataclass(frozen=True)
class Decision:
    event_id: str
    grade: int
    direction: int
    title: str
    published_change: str
    instrument_status: str
    current: tuple
    prior: tuple = ()
    duplicates: tuple = ()
    effective_date: str | None = None


OLD_HUIJIN = ("doc_cls_detail_2525944", "支持中央汇金公司发挥类平准基金作用，拓宽中长期资金来源、渠道和入市方式，巩固完善资本市场稳市机制。")
STABILITY = "完善资本市场稳市机制，增强股市内在稳定性，促进资本市场平稳健康发展。"
FAMILY = "优化面向家庭的财税、社保、住房等支持举措"
MARGIN_CHANGE = "将投资者融资买入证券的最低保证金比例由100%调低至80%，相关规则调整自2026年11月30日起施行。"
HUIJIN_TEXT = "加力发挥“国家队”稳市作用，进一步优化中央汇金公司的类“平准基金”功能，提供充足流动性保障。"
DECISIONS = (
    Decision("council_family_20261023",0,0,"国常会部署生育支持",
             "政策面向家庭；此条未提出面向 A 股整体的政策传导工具。0 档仅评价全市场通道。","family_policy",
             ("doc_cls_detail_2513819",FAMILY),duplicates=(("doc_cls_detail_2513857",FAMILY),)),
    Decision("council_stability_20261106",1,1,"国常会部署完善资本市场稳市机制",
             "国常会将稳定股市列入本轮经济工作部署，承接前一日公开报告；这次部署仅明确方向。",
             "policy_direction",("doc_cls_detail_2527712",STABILITY),prior=(OLD_HUIJIN,),
             duplicates=(("doc_cls_detail_2527772",STABILITY),)),
    Decision(MARGIN,2,1,"三所公布降低融资保证金比例",
             "经批准将融资买入最低比例由100%调至80%，指明执行者、旧值、新值和实施日。",
             "approved_future_effect",("doc_jin10_20261122183230619800",MARGIN_CHANGE),
             prior=(("sse_margin_prior_20260114","将投资者融资买入证券时的融资保证金最低比例从80%提高至100%。"),),
             duplicates=(("doc_cls_detail_2540992",MARGIN_CHANGE),("doc_cls_detail_2540996",MARGIN_CHANGE)),
             effective_date="2026-11-30"),
    Decision(HUJIN,2,1,"国常会强化中央汇金稳市与流动性保障",
             "在已公开的汇金职能和稳市方向上，国常会要求加力稳市、优化工具并保障流动性。资金规模及实际买入日期待披露。",
             "strengthened_commitment",("xinhuanet_huijin_20261127",HUIJIN_TEXT),
             prior=(OLD_HUIJIN,("doc_cls_detail_2527712",STABILITY))),
)


def at(day, time):
    return pd.Timestamp(f"{day}T{time}+08:00")


class TradingClock:
    def __init__(self, sessions):
        self.sessions = sorted(sessions)

    def intervals(self, day):
        return ((at(day,"09:30"),at(day,"11:30")), (at(day,"13:00"),at(day,"15:00")))

    def trading_minute(self, stamp):
        day = stamp.strftime("%Y-%m-%d")
        if day < self.sessions[0] or day > self.sessions[-1]:
            raise ValueError("Outside archived trading calendar")
        i = bisect_left(self.sessions,day)
        elapsed = 0.0
        if self.sessions[i]==day:
            for start,end in self.intervals(day):
                elapsed += max(0.0,(min(stamp,end)-start).total_seconds()/60)
        return 240*i+elapsed

    def next_continuous(self, stamp):
        i = bisect_left(self.sessions,stamp.strftime("%Y-%m-%d"))
        for day in self.sessions[i:i+2]:
            for start,end in self.intervals(day):
                if stamp < end:
                    return max(stamp,start).isoformat()
        raise ValueError("No subsequent archived trading session")


@lru_cache(maxsize=8)
def archive_rows(path):
    return json.loads((PROJECT_ROOT / path).read_bytes())


def evidence_row(event_id, role, spec, index, external):
    document_id, quote = spec
    if document_id in external:
        d = external[document_id]
        if d["verified_excerpt"]!=quote:
            raise ValueError("External archived excerpt differs: "+document_id)
        source_file,source_row,headline,url = ARCHIVE,None,d["headline"],d["source_url"]
        published_at,precision,receipt = d["published_at"],d["time_precision"],None
        source_hash = d["source_sha256"]
    else:
        d = index.loc[document_id]
        source_file,source_row = d.file,int(d.source_row)
        raw = archive_rows(source_file)[source_row]
        body = raw.get("body") or ""
        if (raw["document_id"]!=document_id or quote not in body or
                sha256(body.encode()).hexdigest()!=d.body_sha256):
            raise ValueError("Selected source version differs: "+document_id)
        headline,url = raw["headline"],raw["source_url"]
        published_at,precision,receipt = d.published_at,"second",d.first_received_at
        source_hash = d.body_sha256
    eid = sha256((document_id+"\n"+quote).encode()).hexdigest()[:24]
    return dict(event_id=event_id,role=role,evidence_id=eid,document_id=document_id,headline=headline,
                published_at=published_at,time_precision=precision,quote=quote,source_url=url,
                source_file=source_file,source_row=source_row,source_sha256=source_hash,
                historical_first_received_at=receipt)


def previous_upper_bound(row):
    if row["time_precision"]=="day":
        return at(row["published_at"],"00:00") + pd.Timedelta(days=1)
    return pd.Timestamp(row["published_at"])


def event_rows(index, clock):
    external = json.loads((PROJECT_ROOT/ARCHIVE).read_bytes())
    events, evidence = [], []
    for d in DECISIONS:
        refs = [evidence_row(d.event_id,"current",d.current,index,external)]
        refs.extend(evidence_row(d.event_id,"prior",p,index,external) for p in d.prior)
        refs.extend(evidence_row(d.event_id,"duplicate",p,index,external) for p in d.duplicates)
        primary = refs[0]
        t = pd.Timestamp(primary["published_at"])
        if primary["time_precision"]!="second" or any(previous_upper_bound(r)>=t for r in refs if r["role"]=="prior"):
            raise ValueError("Incomplete publication clock or contemporaneous baseline")
        if any(pd.Timestamp(r["published_at"])<t for r in refs if r["role"]=="duplicate"):
            raise ValueError("Earlier duplicate must be used as the primary identified source")
        events.append(dict(event_id=d.event_id,title=d.title,scope_id="CN_A",grade=d.grade,direction=d.direction,
             demo_weight=WEIGHTS[d.grade],published_change=d.published_change,instrument_status=d.instrument_status,
             policy_effective_date=d.effective_date,published_at=t.isoformat(),
             historical_first_received_at=primary["historical_first_received_at"],historical_model_ready_at=None,
             actual_tradable_at=None,publication_clock_next_continuous_at=clock.next_continuous(t),
             evidence_ids=[primary["evidence_id"]],prior_evidence_ids=[r["evidence_id"] for r in refs if r["role"]=="prior"],
             duplicate_evidence_ids=[r["evidence_id"] for r in refs if r["role"]=="duplicate"],
             review_method="evidence_reviewed_sample",coverage=REVIEW_SCOPE))
        evidence.extend(refs)
    return events,evidence


def contributions(events, clock, since, cut, half_life, horizon, exclusive=True):
    rows = []
    for event in events:
        t = pd.Timestamp(event["published_at"])
        known = t < cut if exclusive else t <= cut
        new = known and (since<=t if exclusive else since<t)
        age = clock.trading_minute(cut)-clock.trading_minute(t) if known else None
        active = known and event["grade"]>0 and age < horizon
        base = event["demo_weight"]*event["direction"]
        rows.append(dict(event_id=event["event_id"],known=known,is_new=new,is_active=active,
                         active_trading_minutes=age,
                         new_score=base if new else 0.0,
                         active_score=base*2**(-age/half_life) if active else 0.0,
                         announced_effective_today=bool(known and event["policy_effective_date"]==cut.strftime("%Y-%m-%d"))))
    return rows


def build(stage, prior, *, half_life=480.0, horizon=1200.0):
    """Use observed publisher clocks. Scoring/ingestion times for historical trading remain optional."""
    stage,prior = Path(stage),Path(prior)
    if not 0 < half_life <= horizon:
        raise ValueError("Invalid decay schedule")
    stage.mkdir(exist_ok=True,parents=True)
    docs = pd.read_parquet(prior/"monthly_news_documents.parquet").set_index("document_id")
    if not docs.index.is_unique:
        raise ValueError("Release contains duplicate original document IDs")
    sessions = json.loads(CALENDAR.read_bytes())["sessions"]
    clock = TradingClock(sessions)
    days = sorted(docs.trade_date.unique())
    events, evidence = event_rows(docs,clock)
    # The confirmation case after the monthly release has no historical local receipt.
    admitted = {r["evidence_id"] for r in evidence if r["role"]=="current" and r["document_id"] in docs.index}
    in_month = [e for e in events if e["evidence_ids"][0] in admitted]
    daily = []
    for day in days:
        opening = at(sessions[sessions.index(day)-1],"12:00")
        closing = at(day,"12:00")
        c = contributions(in_month,clock,opening,closing,half_life,horizon)
        new = [r for r in c if r["is_new"]]
        active = [r for r in c if r["is_active"]]
        daily.append(dict(trade_date=day,window_start=opening.isoformat(),cutoff=closing.isoformat(),
                          reviewed_new_events=len(new),active_events=len(active),coverage=REVIEW_SCOPE,
                          new_event_ids=[r["event_id"] for r in new],active_event_ids=[r["event_id"] for r in active],
                          **{NEW:sum(r["new_score"] for r in new) if new else None,
                             ACTIVE:sum(r["active_score"] for r in active) if (active or new) else None}))
    intraday = []
    checkpoints = [
        ("daily_noon","2026-11-26 12:00","2026-11-27 12:00",True),
        ("intraday_publication","2026-11-27 12:00","2026-11-27 12:24:37",False),
        ("intraday_reopen","2026-11-27 12:24:37","2026-11-27 13:00",False),
        ("intraday_close","2026-11-27 13:00","2026-11-27 15:00",False),
        ("intraday_open","2026-11-27 15:00","2026-11-30 09:30",False),
        ("daily_noon","2026-11-27 12:00","2026-11-30 12:00",True),
    ]
    for kind,start,stop,exclusive in checkpoints:
        opening,closing = (pd.Timestamp(t,tz="Asia/Shanghai") for t in (start,stop))
        for r in contributions(events,clock,opening,closing,half_life,horizon,exclusive):
            if not r["known"]:
                continue
            intraday.append(dict(snapshot=kind,as_of=closing.isoformat(),window_start=opening.isoformat(),
                clock="publisher_research",historical_execution_confirmed=False,**r))
    day_frame = pd.DataFrame(daily)
    ticks = pd.DataFrame(intraday)
    huijin = ticks[ticks.event_id.eq(HUJIN)]
    if (list(huijin.new_score)!=[2,0,0,0,2] or not huijin.active_score.iloc[3]>0 or
            huijin.as_of.min()!="2026-11-27T12:24:37+08:00"):
        raise ValueError("Friday/Monday first publication or carry differs")
    if day_frame.reviewed_new_events.sum()!=len(in_month) or HUJIN in set(day_frame.new_event_ids.explode()):
        raise ValueError("Monthly population disagrees with reviewed provenance")
    if list(day_frame.loc[day_frame.reviewed_new_events.gt(0), NEW])!=[0,1,2]:
        raise ValueError("Grade sample or deduplication differs")
    if len({e["event_id"] for e in events}) != len(events):
        raise ValueError("Duplicate policy decision")
    for name, frame in (("market_policy_daily",day_frame),("market_policy_events",pd.DataFrame(events)),
                        ("market_policy_evidence",pd.DataFrame(evidence)),("market_policy_intraday",ticks)):
        frame.to_parquet(stage/(name+".parquet"),index=False,compression="zstd")
    manifest = dict(mode=REVIEW_SCOPE,news_documents_in_month=len(docs),reviewed_monthly_events=len(in_month),
        reviewed_monthly_current_or_duplicate_documents=len({r["document_id"] for r in evidence
                if r["role"] in ("current","duplicate") and r["document_id"] in docs.index}),
        reviewed_monthly_grades=[e["grade"] for e in in_month],outside_month_events=[HUJIN],
        decision_clock="source publication; regular continuous A-share sessions 09:30–11:30 / 13:00–15:00",
        grade_weights=list(WEIGHTS),half_life_trading_minutes=half_life,expiry_trading_minutes=horizon,
        coverage_note="人工核验的小样本。没有已核的新事件时，月度新增分留空；有明确0档时为0。延续分仅针对样本中的事件。盘中表逐事件列数，已知旧事件新增分为0。",
        latency_note="原归档有实际收件时刻时予以保留。未留存当时的模型就绪日志。11月27日为事后抓取的公开源，盘中快照均为发布时间回放。",
        snapshot_note="每日区间为左闭右开。盘中两次读取间为左开右闭，恰好公开时可显示研究状态。周末、午休及夜间不累计交易分钟。")
    (stage/"market_policy_review.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
    return manifest


if __name__=="__main__":
    from tools.info_factor_demo.monthly_reviewed import FINAL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",required=True,type=Path)
    parser.add_argument("--prior",default=FINAL,type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.stage,args.prior),ensure_ascii=False,indent=2))
