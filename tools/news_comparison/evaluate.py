"""Stateless adjudication and explicit, auditable counts. Never pass comparison text to extraction."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from .extract import call
from .inputs import read, write

JUDGE = """作为独立事实复核员，仅用本题文本，不调用工具。每个模式的事实只能按该模式输入核对。不要把完整原文的事实补给短文本。给每个提取单位判断 supported (布尔，事实中的主体、数字、限定、否定、计划/意向和来源得到本模式文本支持才为true)，并说明 false 原因。对短文本单位匹配同一核心经济事实的全文单位（可以遗漏附加细节；不要仅按相同主体或事件匹配）。去掉同一事实重复匹配。对于独立审阅的 gold 清单，若本单位的事实描述保留了该金标核心事实及关键限定，列入 gold；仅笼统提及不足以覆盖带数字/条件的金标。返回单一JSON对象，键与输入 modes 完全一致，值是按提取单位原顺序排列的数组。元素必须为 {"supported":true,"full":0,"gold":[0],"reason":""}；full为同一经济事实在全文单位数组中的零起索引，无法匹配时为null，全文模式自身填本单位索引。gold 为零起索引数组，没有时填[]。对缺少实质信息的压缩，不要将单纯的方向一致算作对详细独立金标的召回。只输出JSON。"""


def audit_sample(doc, inputs, outputs, labels, out, infer):
    modes = {
        m: {"text": rows[doc], "units": [u["fact"] for u in outputs[m][doc]]}
        for m, rows in inputs.items()
        if doc in rows and doc in outputs.get(m, {})
    }
    facts = labels.get(doc, {}).get("facts", [])
    payload = {"gold": [g["description"] for g in facts], "modes": modes}
    result = call(
        ("judge_" + doc, JUDGE + "\n" + json.dumps(payload, ensure_ascii=False)),
        out,
        infer,
    )
    if set(result) != set(modes):
        raise ValueError("Judge omitted mode in " + doc)
    for mode, entries in result.items():
        if len(entries) != len(modes[mode]["units"]):
            raise ValueError("Judge unit count mismatch " + doc + " " + mode)
        for e in entries:
            if (
                type(e["supported"]) != bool
                or (
                    e["full"] is not None
                    and e["full"] not in range(len(modes["full_text"]["units"]))
                )
                or not set(e["gold"]) <= set(range(len(facts)))
            ):
                raise ValueError("Invalid judge reference " + doc)
    return doc, result


def pack(out, reference, workers, infer=False):
    inputs = read(out / "inputs.json")
    outputs = read(out / "extracted.json")
    samples = read(out / "sample_selection.json")
    labels = {
        r["news_id"]: r
        for line in reference.read_text("utf-8-sig").splitlines()
        if (r := json.loads(line))
    }
    judges = {}

    def one(sample):
        return audit_sample(sample["news_id"], inputs, outputs, labels, out, infer)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for doc, result in pool.map(one, samples):
            judges[doc] = result
    write(out / "judgments.json", judges)
    counts = defaultdict(Counter)
    mapping = []
    differences = []
    missing = []
    for sample in samples:
        doc = sample["news_id"]
        gold = labels.get(doc, {}).get("facts", [])
        verified_full = {
            i for i, x in enumerate(judges[doc]["full_text"]) if x["supported"]
        }
        for mode, judged in judges[doc].items():
            run = mode + (":" + sample["relation"] if mode.startswith("real_") else "")
            counter = counts[run]
            counter["samples"] += 1
            matched = set()
            gold_seen = set()
            for i, j in enumerate(judged):
                unit = outputs[mode][doc][i]
                exact = unit["evidence"] in inputs[mode][doc] and bool(unit["evidence"])
                supported = j["supported"]
                counter["extracted"] += 1
                counter["supported"] += supported
                counter["verbatim_evidence"] += exact
                partner = j["full"]
                paired = (
                    supported and partner in verified_full and partner not in matched
                )
                mapping.append(
                    dict(
                        news_id=doc,
                        mode=mode,
                        unit_index=i,
                        full_index=partner,
                        unique_pair=paired,
                        matched_reviewed_ids=j["gold"] if supported else [],
                        supported=supported,
                        quote_exact=exact,
                        reason=j.get("reason", ""),
                    )
                )
                if supported:
                    gold_seen.update(j["gold"])
                if paired:
                    matched.add(partner)
                    base = outputs["full_text"][doc][partner]
                    dim = set(base["dims"]) == set(unit["dims"])
                    score = base["dims"] == unit["dims"]
                    scope = base["level"] == unit["level"]
                    counter.update(
                        {
                            "pairs": 1,
                            "scope_agree": scope,
                            "dimension_set_agree": dim,
                            "dimension_score_agree": score,
                        }
                    )
                    differences.append(
                        dict(
                            news_id=doc,
                            mode=mode,
                            unit_index=i,
                            full_index=partner,
                            full_scope=[base["level"], base["scope"]],
                            input_scope=[unit["level"], unit["scope"]],
                            full_dimensions=base["dims"],
                            input_dimensions=unit["dims"],
                            scope_level_equal=scope,
                            dimension_set_equal=dim,
                            dimension_scores_equal=score,
                        )
                    )
            counter.update(
                {
                    "supported_full_reference": len(verified_full),
                    "recalled_full": len(matched),
                }
            )
            if gold:
                counter.update(
                    {
                        "reviewed_samples": 1,
                        "gold_reference": len(gold),
                        "recalled_gold": len(gold_seen),
                    }
                )
                for g, fact in enumerate(gold):
                    if fact["critical"]:
                        counter["critical_gold"] += 1
                        if g not in gold_seen:
                            counter["missing_critical"] += 1
                            missing.append(
                                dict(
                                    news_id=doc,
                                    mode=mode,
                                    reference_id=g,
                                    description=fact["description"],
                                    anchors=fact["anchors"],
                                    input_text=inputs[mode][doc],
                                )
                            )
    matrix = []
    for sample in samples:
        doc = sample["news_id"]
        modes = {}
        for mode in (
            "full_text",
            "real_summary",
            "headline",
            "real_headline",
            "synthetic_summary_control",
        ):
            present = doc in outputs.get(mode, {})
            modes[mode] = {
                "status": "extracted" if present else "input_unavailable",
                "text": inputs.get(mode, {}).get(doc),
                "units": outputs.get(mode, {}).get(doc),
            }
        matrix.append(
            {"news_id": doc, "cnequity_match": sample["relation"], "modes": modes}
        )
    write(out / "sample_mode_results.json", matrix)
    for name, obj in [
        ("unit_matching", mapping),
        ("dimension_scope_differences", differences),
        ("missing_critical_facts", missing),
        ("metric_counts", counts),
        ("reviewed_reference", labels),
    ]:
        write(out / (name + ".json"), obj)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--reviews", type=Path, default=Path("config/news_comparison_review_v1.jsonl")
    )
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--infer", action="store_true")
    a = ap.parse_args()
    pack(a.out, a.reviews, a.workers, a.infer)
