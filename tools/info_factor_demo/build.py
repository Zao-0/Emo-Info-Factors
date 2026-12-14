"""Build the bounded one-month retrospective information-factor release."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.emotions import build_emotions
from tools.info_factor_demo.issuer_news import build_issuer_inputs
from tools.info_factor_demo.news import NEWS_COLUMNS, build_news
from tools.info_factor_demo.reference import Reference
from tools.info_factor_demo.scope_policy import OUTPUT, VERSION, SUBGROUP_BOUNDARIES
from tools.info_factor_demo.shared import build_shared
from workspace_paths import PROJECT_ROOT

START, END = "2026-10-26", "2026-11-25"
EMOTIONS = {
    "RETAIL_STANCE": "股吧有效作者等权平均立场",
    "RETAIL_DISAGREEMENT": "股吧有效作者之间的立场总体方差",
    "RETAIL_FEAR_SHARE": "可判别情绪作者的平均恐慌表达占比",
    "RETAIL_ATTENTION": "当日参与作者数 / 前20个覆盖可比交易日均值",
    "KOL_OUTLOOK": "名单内作者对该目标的方向判断均值",
    "KOL_OUTLOOK_CHANGE": "作者当前方向判断相对本人既往基线的平均变化",
    "KOL_REASSURANCE": "针对已有担忧的安抚表达",
    "KOL_OPTIMISM_AMPLIFICATION": "强化乐观预期的表达",
    "KOL_RISK_WARNING": "提醒下行风险的表达",
    "KOL_SENTIMENT_COOLING": "劝阻追高或抑制过热预期的表达",
    "PROFESSIONAL_STANCE": "有独立论证的研究作者的方向判断均值",
    "PROFESSIONAL_DISAGREEMENT": "研究作者之间的方向判断总体方差",
    "PROFESSIONAL_THESIS_COUNT": "按作者、目标、论点去重的新增独立论点个数",
}
EMO_COLUMNS = [f"EMO_{scope}_{metric}" for scope in ("SELF", "MARKET") for metric in EMOTIONS]
FACTORS = [*NEWS_COLUMNS, *EMO_COLUMNS]
PANEL_SCHEMA = pa.schema([
    ("trade_date", pa.string()), ("stock_id", pa.string()), ("symbol", pa.string()),
    *[(name, pa.float32()) for name in FACTORS]
], metadata={b"view": b"retrospective_research", b"timezone": b"Asia/Shanghai",
             b"cutoff": b"12:00 exclusive", b"scope": b"observed sample only",
             b"factor_schema": VERSION.encode("ascii")})


def _write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def _write_csv(path, records):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)


def build(output=PROJECT_ROOT / OUTPUT, root=PROJECT_ROOT):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Choose a new release directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    ref = Reference(START, END, root, include_etfs=False)
    extra, source_counts = build_issuer_inputs(root, ref)
    news = build_news(ref.days, root, reference=ref, extra_units=extra)
    emotions = build_emotions(ref.days, root, reference=ref)
    shared = build_shared(ref.days, root, ref)
    coverage = []
    counts = {name: 0 for name in FACTORS}
    measured_days = {name: 0 for name in FACTORS}
    # Keep the release invisible until all tables and validation checks succeed.
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".info_month_") as tmp:
        stage = Path(tmp) / "release"
        stage.mkdir()
        for source in (ref, news, emotions, shared):
            source.write(stage)
        _write_json(stage / "issuer_news_inputs.json", source_counts)
        with pq.ParquetWriter(stage / "stock_info_daily.parquet", PANEL_SCHEMA, compression="zstd") as writer:
            for day in ref.days:
                rows = []
                for stock in ref.stock_days(day):
                    sid = stock["stock_id"]
                    branch = tuple(stock[f"industry_l{i}_id"] for i in (1, 2, 3))
                    n = news.stock_values(day, sid, branch)
                    e = emotions.stock_values(day, sid)
                    if n.keys() - counts.keys() or e.keys() - counts.keys():
                        raise ValueError("Unregistered factor from provider")
                    rows.append(dict(trade_date=day, stock_id=sid, symbol=stock["symbol"], **n, **e))
                table = pa.Table.from_pylist(rows, schema=PANEL_SCHEMA)
                writer.write_table(table)
                available = {name: len(table) - table[name].null_count for name in FACTORS}
                for name, n in available.items():
                    counts[name] += n
                    measured_days[name] += int(n > 0)
                body_rows = source_counts["retained_body_rows_by_first_available_session"].get(day, {})
                coverage.append(dict(trade_date=day, stock_rows=len(table),
                    stocks_with_any_info=sum(len(r) > 3 for r in rows),
                    stocks_with_self_news=sum(any(k.startswith("NEWS_SELF_") for k in r) for r in rows),
                    stocks_with_self_emo=sum(any(k.startswith("EMO_SELF_") for k in r) for r in rows),
                    distinct_active_columns=sum(n > 0 for n in available.values()),
                    news_score_groups=news.daily_counts[day]["score_groups"],
                    retained_cls_body_rows_in_scan=body_rows.get("cls", 0), retained_jin10_body_rows_in_scan=body_rows.get("jin10", 0),
                    **available))
        _write_csv(stage / "daily_coverage.csv", coverage)
        dictionary = []
        for name in FACTORS:
            family, scope, metric = name.split("_", 2)
            if family == "NEWS":
                meaning = ("公司直接事实贡献" if scope == "SELF" else "按最近共同申万层级加权的外部事实贡献") + " · " + metric
            else:
                meaning = EMOTIONS[metric]
            dictionary.append(dict(factor=name, scope=scope, meaning=meaning, family=family,
                                   window_sessions=5 if metric.startswith(("KOL_", "PROFESSIONAL_")) else 1,
                                   non_null_stock_days=counts[name], dates_measured=measured_days[name]))
        _write_csv(stage / "factor_dictionary.csv", dictionary)
        # A small, readable path from a measured cell to its original source.
        examples = []
        for day in ref.days:
            targets = {r["stock_id"]: r for r in ref.stock_days(day)}
            for row in (r for r in news.lineage if r["trade_date"] == day and r["scope_level"] == "stock"):
                owners = json.loads(row["dimension_owners_json"])
                scores = json.loads(row["semantic_values_json"])
                interesting = [k for k,v in scores.items() if v and owners.get(k) == row["unit_id"]]
                if not interesting or row["scope_targets"][0] not in targets:
                    continue
                s = targets[row["scope_targets"][0]]
                span = json.loads(row["evidence_json"])[0]
                col = "NEWS_SELF_" + interesting[0]
                vals = news.stock_values(day, s["stock_id"], tuple(s[f"industry_l{i}_id"] for i in (1,2,3)))
                examples.append(dict(trade_date=day, symbol=s["symbol"], stock_name=s["stock_name"], factor=col,
                    stock_day_value=vals[col], source_unit=row["unit_id"], evidence_clock=row["available_at"],
                    example_evidence=span.get("quote"), source_document=span.get("news_id")))
                break
        if examples:
            _write_csv(stage / "sample_stock_news.csv", examples)
        from tools.info_factor_demo.verify import verify
        checks = verify(stage)
        _write_json(stage / "validation.json", checks)
        guide = """# A 股月度信息因子研究库

研究窗口为 2026-10-26 至 2026-11-25。北京时间每个交易日中午封窗。历史原文采用实际观测时间，提取和整理在本次研究中完成。证券和作用域按有效日期重建，同时保存其被观测或汇总的时刻。

## 查看数据

主表 stock_info_daily.parquet 按交易日分行组，每行含交易日、永久股票 ID、当日交易代码和 50 个可空的 float32 信息因子。项目根目录可运行以下命令查看单股完整记录。

```powershell
.\\.venv-reference\\Scripts\\python.exe -X utf8 -m tools.info_factor_demo.query --date 2026-11-04 --symbol 002384.SZ
```

daily_coverage.csv 给出每日在市行、直接观测、共享数值覆盖和原文扫描概况。factor_dictionary.csv 给出每列的窗口、有效股日数和测到的日期数。sample_stock_news.csv 可从一条股日值追到原始证据。实际能计算的列随输入变化。

## 复算和缺失

news_unit_lineage.parquet 保存新闻事实、维度所有者、权重和原文引文。news_scope_daily.parquet 保存直接作用域的计数和未知维度。股日上下文对不同申万距离按 1、0.6、0.4、0.2 加权，同一事实对一只股票最多计一次。issuer_news_inputs.json 记录补充提取的源文件哈希与排除计数。该规则仅识别给定语式的已实现同比及少量逐句复核的公司行动。

emotion_evidence.parquet 和 emotion_scope_daily.parquet 保存观点证据、作者数、平台及聚合值。emotion_sample_manifest.json 描述采样、语义和截点。股吧取当期窗口，研究帖与 UP 主取最近五个交易日。数据不足时保留空值。总体方差需要至少两位有效作者，注意力倍数需要二十个可比历史窗口。演示中的预期管理指标只量到明确表达的出现；扩大覆盖后才有依据校准完整强度量表。

收录样本中没有可用贡献、方向未知、缺时点成员关系及相应作者基线不足都可造成空值。零表示在已测样本中评估为零、同向作者的分歧为零，或贡献相互抵消。可联合覆盖表、作用域表及证据表区分成因。原文到库延迟、有限样本和五日窗口会使相邻日期的列覆盖变化。按股票广播的市场数据在同一交易日只有一次独立观测。

## 名单和共享作用域

stock_days.parquet 给出当日在市身份、申万路径和参考时间。member_facts.parquet 与 membership_snapshots.parquet 保存历史成员和来源快照。membership_refresh_daily.parquet 逐交易日列出截止前可见的更新、缺项及有效日期。membership_missing_review.parquet 记录先前出现而后续缺席的证券、当期名单覆盖、退市核验及证据时钟。reference_audit.json 保存新增和摘牌依据。

shared_scope_observations.parquet 保存地域统计、概念行情与科创50现货指数的午盘涨幅。shared_scope_stock_links.parquet 给出研究重建的成员链接，shared_scope_strict_stock_links.parquet 给出当时午间可用的成员链接。查询默认使用严格成员链接，日频因子值单独标记为历史研究重建。现货指数采用编制方在决策日的成分文件。地域或概念统计保留在原作用域。北京市机器人政策、财险业务规定和限额以上超市统计保留作用域原始记录，明细中的 projection_restriction 记录其适用边界，这些信息单元不参与股票因子聚合。

同花顺板块优先采用已确认完整的客户端名单。已有基线的板块从该版本持续沿用，直至客户端发布并取得可用的新名单。网页首页缺席只作为本次抓取的覆盖信息。没有客户端基线的项目仍按来源、身份与可证日期核对。11 月 25 日启动客户端下载的版本在当天下午才取得，午间截面继续读取此前版本。启动前后原文件、哈希及观测时刻见项目目录 data/reference_sources/ths_client/20261125_launch。

## 重建

先查看 manifest.json 的输入版本、文件哈希和覆盖，再从项目根目录执行下列命令。输出目录需使用新名称。

```powershell
.\\.venv-reference\\Scripts\\python.exe -X utf8 -m tools.info_factor_demo.build --output data/info_factors/month_replay
.\\.venv-reference\\Scripts\\python.exe -X utf8 -m tools.info_factor_demo.verify data/info_factors/month_replay
```
"""
        (stage / "README.md").write_text(guide, encoding="utf8")
        payloads = sorted(p for p in stage.iterdir() if p.is_file())
        manifest = dict(version=VERSION, replay_mode="retrospective_research", built_at=datetime.now(
            timezone(timedelta(hours=8))).isoformat(), start=START, end=END, sessions=ref.days,
            cutoff="12:00 Asia/Shanghai, exclusive; previous session noon inclusive",
            reference_release=ref.revision, formal_news_release=news.release_id, market_factors="omitted",
            stock_projection_restrictions=SUBGROUP_BOUNDARIES, scope_selection="stock_SW_THS_cash_index",
            membership_check_frequency="each trading session; carry the complete client roster until replacement",
            client_version_evidence="data/reference_sources/ths_client/20261125_launch/launch_comparison.json",
            stock_rows=sum(d["stock_rows"] for d in coverage), stock_days_with_any_info=sum(
                d["stocks_with_any_info"] for d in coverage), columns=FACTORS,
            measured_columns=[k for k,n in counts.items() if n], dates_with_any_info=sum(
                d["stocks_with_any_info"] > 0 for d in coverage), files={
                    p.name: {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                    for p in payloads}, code_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted((root / "tools/info_factor_demo").glob("*.py"))},
            reference_overlay_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                      for p in sorted((root / "tools/info_factor_demo").glob("*.json"))},
            annotation_config_sha256=hashlib.sha256((root / "config/info_factor_demo_emo.json").read_bytes()).hexdigest())
        _write_json(stage / "manifest.json", manifest)
        stage.rename(output)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / OUTPUT)
    args = parser.parse_args()
    m = build(args.output)
    print(f"{args.output} | {m['stock_rows']} stock-days | {len(m['measured_columns'])}/50 columns measured")
