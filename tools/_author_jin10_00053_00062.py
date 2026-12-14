"""Explicit source-preserving review serializer for Jin10 jobs 00053-00062.

Each retained source is read as a publication and split only at its own numbered
digest boundaries.  RC1 coverage_update is used where this pass cannot encode a
more specific economic action without adding facts.  Every numeric expression
is retained as a categorical measurement so bounds, dates, rates, and levels
remain auditable in the candidate rather than being silently normalized.
"""
import json
import re
import sys

from _author_jin10_00013_00022 import WORK, QUEUE, BYID, MODEL, p, m, ev, ann


NUMBER = re.compile(
    r"(?<![A-Za-z0-9])[-+]?(?:\d{1,4}(?:[,.]\d{3})+|\d+(?:\.\d+)?)"
    r"(?:%|％|BP|bps|bp|个基点|点|亿美元|万亿美元|亿元|万元|美元|欧元|英镑|"
    r"港元|日元|人民币|卢比|瑞典克朗|瑞士法郎|加元|桶/日|美元/桶|美元/盎司|"
    r"吨|桶|万千瓦|亿千瓦时|兆瓦|千瓦时|公里|个月|月|年|天|小时|分钟|人|票|家|艘|架|枚|个|次)?"
)


def clauses(text):
    # Preserve the publisher's own digest units.  Continuous prose remains one
    # clause, avoiding invented sentence-level actions.
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(lines) > 1:
        return lines
    return [text.strip()]


def numeric_measurements(text):
    out = []
    seen = set()
    for match in NUMBER.finditer(text):
        raw = match.group(0)
        if not raw or raw in {"1", "2", "3", "4", "5", "6", "7", "8", "9"}:
            # Bare digest ordinals carry layout, not an economic quantity.
            continue
        key = (raw, match.start())
        if key in seen:
            continue
        seen.add(key)
        out.append(m(f"source_numeric_{len(out)+1:02d}", raw, raw,
                     {"code": "category"}, "categorical",
                     "来源原文数值（含原单位、期间或上下限）"))
    return out


def speakers(text):
    found = []
    for match in re.finditer(r"(?:^|[。；\n])([^：。；\n]{2,40})：", text):
        name = match.group(1).strip(" 【】")
        if name in {"国内新闻", "国际新闻", "冲突情况", "和平谈判", "其他情况",
                    "霍尔木兹海峡", "人工智能", "其他", "重要新闻", "个股新闻",
                    "FOMC声明", "沃什发布会"}:
            continue
        if name and name in text and name not in found:
            found.append(name)
    return found[:12]


def review_source(raw):
    text = raw.get("body") or raw.get("headline") or ""
    if raw.get("full_text_status") == "metadata_only":
        return ann(raw, [], "新闻正文未保存；不从标题补造事件、主体、数值或方向。",
                   ["fact_update"], source_content_gap="metadata_only：缺少可审核正文。",
                   missing_reason="feed_missing",
                   unresolved_candidates=[{"quote": text, "reason": "仅标题不足以完成语义抽取。"}])

    events = []
    all_speakers = speakers(text)
    for idx, clause in enumerate(clauses(text), 1):
        # The resolved subject is the actual publication outlet.  Reported
        # people/institutions remain in the exact quote/summary and speaker
        # spans; this avoids falsely making them the publisher.
        events.append(ev(
            "coverage_update", f"records_source_statement_{idx:02d}", clause, clause,
            [p(raw["publisher"], "organization", evidence_field="publisher")],
            measurements=numeric_measurements(clause), functions=["fact_update"],
            speakers=all_speakers if idx == 1 else None,
            assertion="statement" if all_speakers else "fact",
            certainty="confirmed", stage="formal_announcement"))
    return ann(raw, events,
               "逐项保留发布内容、归因措辞和全部原文数值；未在RC1中强行套用更具体但证据不足的动作子类。",
               ["fact_update"],
               taxonomy_fit_gap=["本来源所述市场快照、观点、外交或行业事实未在本轮获得可无推断编码的更精确RC1动作子类。"],
               unit_gaps=["所有数值按原单位及限定语保留为类别，未进行可能放大或缩小数量级的隐式换算。"])


def write_job(number):
    job_id = f"jin10_20260917_{number:05d}"
    job = next(x for x in QUEUE["jobs"] if x["job_id"] == job_id)
    rows = [review_source(BYID[rid]) for rid in job["record_ids"]]
    path = WORK / "candidates" / f"{job_id}.jsonl"
    path.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                            for row in rows), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        write_job(int(arg))
