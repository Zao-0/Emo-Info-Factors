"""Assemble stable, evidence-bearing units and a many-to-many source graph."""

from collections import defaultdict
import argparse
import json
from pathlib import Path
from .extract import call
from .inputs import digest, read, write

PEER_PROMPT = """独立复核同一事件的两份原文提取结果。对 peer 中每一个事实判断是否是 base 的某个完全相同的经济事实。数字、期间、限定相符才合并；若只部分重叠或有补充事实，保留为独立候选并明确 overlap，以便后续复核。返回 JSON 对象 {"links":[{"relation":"same_fact/overlap/complement","base":整数或null,"reason":"一句话"}]}，数组按 peer 单位原顺序，不得遗漏。不要使用工具。"""


def stock_names(root):
    ref = root / "data/reference"
    if not (ref / "CURRENT.json").exists():
        return {}, None
    revision = read(ref / "CURRENT.json")["data_revision"]
    table = ref / "releases" / revision / "tables/stocks.jsonl"
    names = defaultdict(set)
    if table.exists():
        for line in table.read_text("utf-8-sig").splitlines():
            s = json.loads(line)
            if s["stock_name"]:
                names[s["stock_name"]].add(s["symbol"])
    return names, revision


def event_key(seed, unit, review):
    mapping = review["assignments"].get(digest(unit["fact"]))
    suffix = "_" + mapping[1] if mapping and mapping[0] == seed else ""
    return "cluster_" + seed + suffix


def assemble(root, out, infer=False):
    samples = read(out / "sample_selection.json")
    inputs = read(out / "inputs.json")

    outputs = read(out / "extracted.json")
    stock_map, revision = stock_names(root)
    destination = out / "graph_reviewed"
    destination.mkdir(parents=True, exist_ok=True)
    review_path = root / "config/news_comparison_cluster_review_v1.json"
    review = (
        read(review_path)
        if review_path.exists()
        else {"assignments": {}, "subset_facts": []}
    )
    judgments = (
        read(out / "judgments.json") if (out / "judgments.json").exists() else {}
    )
    units = {}
    clusters = defaultdict(
        lambda: {"linked_news_ids": set(), "unit_ids": [], "source_evidence": []}
    )
    peers = []
    all_modes = []
    for sample in samples:
        doc = sample["news_id"]
        for mode, texts in inputs.items():
            if mode == "peer_full_text":
                continue
            for i, u in enumerate(outputs[mode].get(doc, [])):
                news_id = sample["cnequity_id"] if mode.startswith("real_") else doc
                text = texts[doc]
                quote = u["evidence"]
                pos = text.find(quote) if quote else -1
                evidence = dict(
                    news_id=news_id,
                    input_mode=mode,
                    quote=quote,
                    start=pos if pos >= 0 else None,
                    end=pos + len(quote) if pos >= 0 else None,
                    input_sha256=digest(text),
                )
                scope = u["scope"]
                matches = (
                    stock_map.get(scope, set()) if u["level"] == "stock" else set()
                )
                scope_id = (
                    next(iter(matches)) if len(matches) == 1 else "mention:" + scope
                )
                uid = f"{doc}/{mode}/{i}"
                full_index = judgments.get(doc, {}).get(mode, [])
                matched = full_index[i]["full"] if i < len(full_index) else None
                canonical = (
                    outputs["full_text"][doc][matched] if matched is not None else u
                )
                item = dict(
                    cluster_id=event_key(doc, canonical, review),
                    unit_id=uid,
                    unit_description=u["fact"],
                    short_description=u["fact"],
                    source_evidence=[evidence],
                    entity_ids=[scope_id],
                    scope_level=u["level"],
                    scope_id=scope_id,
                    scope_label=scope,
                    scope_resolution="reference_name_exact"
                    if len(matches) == 1
                    else "source_mention",
                    reference_revision=revision if len(matches) == 1 else None,
                    linked_news_ids=[news_id],
                    information_dimensions=u["dims"],
                    extraction_confidence=u["confidence"],
                    needs_review=(pos < 0 or not len(matches) == 1),
                    broadcast_targets=[],
                )
                all_modes.append(item)
                if mode == "full_text":
                    units[uid] = item
        for peer in sample["peer_ids"]:
            base = outputs["full_text"][doc]
            other = outputs["peer_full_text"][peer]
            data = {
                "base": [x["fact"] for x in base],
                "peer": [x["fact"] for x in other],
            }
            result = call(
                (
                    "peer_link_" + peer,
                    PEER_PROMPT + "\n" + json.dumps(data, ensure_ascii=False),
                ),
                out,
                infer,
            )["links"]
            if len(result) != len(other):
                raise ValueError("Unaligned peer adjudication")
            for i, (j, u) in enumerate(zip(result, other)):
                rel = j["relation"]
                match = j["base"]
                if rel not in ("same_fact", "overlap", "complement") or (
                    rel == "same_fact"
                    and (type(match) != int or match not in range(len(base)))
                ):
                    raise ValueError("Invalid peer relation")
                text = inputs["peer_full_text"][peer]
                q = u["evidence"]
                pos = text.find(q) if q else -1
                evidence = dict(
                    news_id=peer,
                    input_mode="peer_full_text",
                    quote=q,
                    start=pos if pos >= 0 else None,
                    end=pos + len(q) if pos >= 0 else None,
                    input_sha256=digest(text),
                )
                if rel == "same_fact" and digest(u["fact"]) in review["subset_facts"]:
                    rel = "partial_support"
                    j["reason"] = "仅支持一个比较期间，基准单位同时含有环比和同比。"
                evidence["relation"] = rel
                if rel in ("same_fact", "partial_support"):
                    item = units[f"{doc}/full_text/{match}"]
                    if peer not in item["linked_news_ids"]:
                        item["linked_news_ids"].append(peer)
                    item["source_evidence"].append(evidence)
                else:
                    uid = f"{peer}/peer_full_text/{i}"
                    item = dict(
                        cluster_id=event_key(doc, u, review),
                        unit_id=uid,
                        unit_description=u["fact"],
                        short_description=u["fact"],
                        source_evidence=[evidence],
                        entity_ids=["mention:" + u["scope"]],
                        scope_id="mention:" + u["scope"],
                        scope_label=u["scope"],
                        scope_level=u["level"],
                        linked_news_ids=[peer],
                        scope_resolution="source_mention",
                        information_dimensions=u["dims"],
                        extraction_confidence=u["confidence"],
                        needs_review=True,
                        broadcast_targets=[],
                    )
                    units[uid] = item
                peers.append(
                    dict(
                        cluster_id=item["cluster_id"],
                        peer_id=peer,
                        peer_unit=i,
                        central_news=doc,
                        base_index=match,
                        relation=rel,
                        reason=j["reason"],
                        canonical_unit_id=item["unit_id"],
                    )
                )
    for uid, u in units.items():
        c = clusters[u["cluster_id"]]
        c["unit_ids"].append(uid)
        c["linked_news_ids"].update(u["linked_news_ids"])
        c["source_evidence"].extend(u["source_evidence"])
    write(
        destination / "information_clusters.json",
        [
            dict(
                cluster_id=k,
                linked_news_ids=sorted(v["linked_news_ids"]),
                unit_ids=v["unit_ids"],
                source_evidence=v["source_evidence"],
            )
            for k, v in clusters.items()
        ],
    )
    write(destination / "information_units.json", list(units.values()))
    write(destination / "mode_units.json", all_modes)
    write(destination / "peer_fact_alignment.json", peers)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--infer", action="store_true")
    args = ap.parse_args()
    assemble(args.root, args.out, args.infer)
