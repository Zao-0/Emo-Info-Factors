"""Narrow, evidence-bound measurements from retained CLS issuer disclosures."""
from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import pyarrow.parquet as pq


PERIODS = {"第三季度": "Q3", "三季度": "Q3", "Q3": "Q3", "前三季度": "9M",
           "10月": "M10", "10月份": "M10", "前10月": "10M"}
REPORT = re.compile(
    r"^(?:2026年)?(前三季度|第三季度|Q3|三季度|前10月|10月份?)(?:实现|合并)?"
    r"(归母净利润|净利润|营业收入|营收)(?:为)?(?:[\d,.]+亿?万元?|[\d,.]+亿元)?"
    r"[，,\s]*同比(增长|增加|上升|下降|减少|下滑|增|降)(\d+(?:\.\d+)?)%"
)
TICKER = re.compile(r"[（(](\d{6})\.(SH|SZ|BJ)[）)]")
# These exact passages refer to a new order or an approval. The signed measure
# concerns the order book or product milestone, not realized revenue or profit.
CASES = {
    "2522647": ("BUSINESS_GROWTH", "公司中标淮安第四园区纯废水HD1.1期安装工程"),
    "2529073": ("BUSINESS_GROWTH", "公司收到万盛经开区2026年城镇配套基础设施项目EPC总承包中标通知书"),
    "2531710": ("BUSINESS_GROWTH", "签订总计20艘30.7万吨级VLCC型原油轮建造合同"),
    "2533835": ("BUSINESS_GROWTH", "确定为乌鲁木齐市2026年供热计量节能改造项目有线平衡阀管段采购及服务的中标人"),
    "2537874": ("INNOVATION_PRODUCT", "盐酸恩沙替尼胶囊上市许可申请获欧盟委员会批准"),
    "2540057": ("BUSINESS_GROWTH", "公司近日与卡塔尔能源公司正式签署MM-EPIC2总包项目合同"),
}


def _time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def scored_disclosure(doc, pub, name, title, body, counts):
    """Return the frozen action or realized YoY fact in a named issuer disclosure."""
    prose = body.split("】", 1)[-1]
    if not re.search(re.escape(name) + r"(?:[（(]\d{6}\.[A-Z]{2}[）)])?(?:公告|披露|发布)", prose):
        return None
    case = CASES.get(doc.rsplit("_", 1)[-1])
    if case:
        dim, quote = case
        if quote not in prose:
            raise ValueError(f"Frozen issuer evidence changed: {doc}")
        return dim, quote, doc, 1, None
    report = REPORT.match(title)
    if not report:
        return None
    if any(w in title + prose for w in ("业绩预告", "业绩快报", "业绩预测", "未经审计的初步", "更正", "修正", "预增", "预计前三季度")):
        counts["provisional_or_revision_excluded"] += 1
        return None
    period, metric, direction, number = report.groups()
    dim = "PROFITABILITY" if "利润" in metric else "BUSINESS_GROWTH"
    sign = 1 if direction in {"增长", "增加", "上升", "增"} else -1
    value = float(number) * sign
    quote = name + "：" + report[0]
    # Without 第, 三季度 may describe either Q3 or the first nine months.
    if value == 0 or re.search(r"[%％][—~至-]\d", title) or quote not in body or period == "三季度":
        return None
    return dim, quote, f"{pub.year}-{PERIODS[period]}-{dim}-yoy", sign, value


def build_issuer_inputs(root, reference):
    """Require an exact cited ticker or a dated, unambiguous short-name binding."""
    first, last = reference.days[0], reference.days[-1]
    # Warm up the identity index and same-period deduplication before the first window.
    warmup = (date.fromisoformat(first) - timedelta(days=35)).isoformat()
    items, files, aliases = [], [], defaultdict(list)
    calendar = json.loads((root / "config/calendars/xshg-2019-2026.json").read_text())["sessions"]
    cutoffs = [_time(day + "T12:00:00+08:00") for day in calendar]
    observed = defaultdict(Counter)
    by_ticker = {r["symbol"]: r for r in reference.stocks}
    by_name = defaultdict(list)
    for row in reference.stocks:
        by_name[row["stock_name"]].append(row)
    formal_dir = root / "data/scope_mapping/news"
    revision = json.loads((formal_dir / "CURRENT.json").read_text())["revision"]
    formal = pq.read_table(formal_dir / "releases" / revision / "news_records.parquet",
                           columns=["news_id"]).column(0).to_pylist()
    formal_ids = set(formal)
    for path in sorted((root / "data/raw_news").glob("*/*_20*.json")):
        m = re.fullmatch(r"(article|tele|news|flash)_(\d{4})(\d\d)(\d\d)", path.stem)
        if not m or not warmup <= "-".join(m.groups()[1:]) <= last:
            continue
        raw = path.read_bytes()
        rows = json.loads(raw)
        rel = path.relative_to(root).as_posix()
        files.append({"file": rel, "rows": len(rows), "sha256": hashlib.sha256(raw).hexdigest()})
        for index, r in enumerate(rows):
            text = r.get("body") or ""
            if not text or not r.get("first_received_at"):
                continue
            pub = _time(r["published_at_bjt"])
            seen = max(pub, _time(r["first_received_at"]))
            if seen >= _time(last + "T12:00:00+08:00"):
                continue
            session = calendar[bisect_right(cutoffs, seen)]
            if session >= first:
                observed[session][path.parent.name] += 1
            for code in TICKER.finditer(text):
                symbol = ".".join(code.groups())
                stock = by_ticker.get(symbol)
                if stock and text[:code.start()].endswith(stock["stock_name"]):
                    name = stock["stock_name"]
                    aliases[name, symbol].append((pub, seen, {"source": rel, "news_id": r["document_id"],
                        "quote": name + code[0], "available_at": seen.isoformat()}))
            if m[1] in ("tele", "flash") and r["document_id"] not in formal_ids:
                items.append((seen, pub, r["document_id"], r, rel, index))
    for matches in aliases.values():
        matches.sort(key=lambda a: a[1])
    facts, counts, known = [], Counter(), {}
    for seen, pub, doc, r, rel, index in sorted(items, key=lambda x: (x[0], x[2])):
        headline = r["headline"] or ""
        if headline.startswith("【") and "】" in headline:
            headline = headline[1:headline.index("】")]
        name, sep, title = headline.partition("：")
        if not sep or name not in by_name:
            continue
        body = r["body"]
        fact = scored_disclosure(doc, pub, name, title, body, counts)
        if fact is None:
            continue
        dim, quote, measure, sign, score = fact
        targets = []
        for stock in by_name[name]:
            if not stock["list_date"] <= pub.date().isoformat() <= (stock["delist_date"] or "9999"):
                continue
            citations = aliases.get((name, stock["symbol"]), ())
            binding = next((c[2] for c in citations if c[0] <= pub and c[1] <= seen), None)
            if not binding and stock["name_valid_from"] <= pub.date().isoformat() < (stock["name_valid_to"] or "9999") and _time(stock["available_at"]) <= seen:
                binding = {"source": f"{reference.revision}/stocks.parquet", "symbol": stock["symbol"],
                           "name": name, "available_at": stock["available_at"]}
            if binding:
                targets.append((stock["stock_id"], binding))
        if len(targets) != 1:
            counts["unresolved_issuer"] += 1
            continue
        sid, binding = targets[0]
        group = "issuer_" + _digest(sid + "|" + measure)[:24]
        if group in known:
            counts["repeated_fact" if known[group] == score else "changed_value_requires_review"] += 1
            continue
        known[group] = score
        pos = body.index(quote)
        facts.append(dict(unit_id=group, score_group_id=group, available_at=seen.isoformat(),
                          published_at=pub.isoformat(), scope_level="stock", scope_targets=[sid],
                          dimension_values={dim: sign}, extraction_confidence=1.0, novelty=1.0,
                          evidence_spans=[dict(news_id=doc, source=rel, row=index,
                              field="body", start=pos, end=pos+len(quote), quote=quote,
                              body_sha256=_digest(body), canonical_measure=measure, reported_yoy_pct=score,
                              identity=binding, rule="frozen_action_v1" if score is None else "realized_yoy_v1")]))
    return facts, dict(files=files, exclusions=dict(counts), warmup_start=warmup,
                       retained_body_rows_by_first_available_session=dict(observed),
                       score_anchor="realized YoY direction or explicitly reviewed action; strength 1, unmeasured dimensions null")
