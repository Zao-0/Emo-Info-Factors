"""Focused semantic correction pass for Jin10 00015-00022 v2 candidates."""
import json
from pathlib import Path

from _author_jin10_00013_00022 import WORK, MAPS, SUB


def decisions(subtype, emits=None):
    emits = emits or {}
    out = []
    for row in MAPS:
        if row["event_type"] != SUB[subtype] or subtype not in row["event_subtypes"]:
            continue
        channel = row["channel_id"]
        if channel in emits:
            direction, entity, state, reason = emits[channel]
            out.append({"channel_id": channel, "decision": "emit", "direction": direction,
                        "entity": entity, "state": state, "reason": reason})
        else:
            out.append({"channel_id": channel, "decision": "reject",
                        "reason": "原文未提供该通道可独立判定的方向证据。"})
    return out


def resolved(event, role=None, reverse=False):
    parts = list(event["participants"])
    if reverse:
        parts.reverse()
    for part in parts:
        if role and part.get("role") != role:
            continue
        if part.get("entity_type"):
            return part["mention"]
    for part in parts:
        if part.get("entity_type"):
            return part["mention"]
    return None


def state(event):
    return "conditional" if event.get("conditions") else ("planned" if event.get("status") == "planned" else "actual")


def change(event, subtype, emits=None):
    event["subtype"] = subtype
    event["channel_decisions"] = decisions(subtype, emits)


def audit_event(event):
    sub = event["subtype"]
    subject = resolved(event, "subject")
    obj = resolved(event, "object", reverse=True)
    st = state(event)

    if sub == "target_price_revision" and obj:
        # Pence values are not silently treated as whole GBP.  Existing
        # measurements are retained categorically with their exact raw unit.
        for item in event.get("measurements", []):
            if "便士" in item.get("raw", ""):
                item.update(value=item["raw"], value_type="categorical", unit={"code": "category"})
        event["channel_decisions"] = decisions(sub, {"valuation": (
            "increase", obj, "actual", "分析机构明确上调目标价，方向归属于被覆盖公司。")})
    elif sub == "product_launch":
        entity = obj or subject
        if entity:
            event["channel_decisions"] = decisions(sub, {"product_portfolio": (
                "not_applicable", entity, st, "产品发布属于产品组合动作，RC1不赋经济增减方向。")})
    elif sub in {"executive_appointment", "executive_replacement", "executive_departure"} and subject:
        event["channel_decisions"] = decisions(sub, {"governance_structure": (
            "not_applicable", subject, st, "人事变动属于治理结构动作，不赋经济增减方向。")})
    elif sub == "partnership_agreement" and subject and event.get("certainty") == "confirmed":
        event["channel_decisions"] = decisions(sub, {"strategic_relationship": (
            "not_applicable", subject, st, "明确达成或调整合作关系，RC1不赋经济增减方向。")})
    elif sub in {"technology_milestone", "performance_demonstration"}:
        entity = subject or obj
        if entity:
            event["channel_decisions"] = decisions(sub, {"technology_capability": (
                "increase", entity, st, "原文明示完成技术验证、取得里程碑或展示新增能力。")})
    elif sub == "unit_reorganization" and subject:
        event["channel_decisions"] = decisions(sub, {"organizational_structure": (
            "not_applicable", subject, st, "内部重组属于组织结构动作，不赋经济增减方向。")})


# Source/event-specific corrections found by reading the complete sources.
CHANGES = {
    (15, 7, 0): "coverage_update", (15, 8, 0): "coverage_update", (15, 10, 0): "coverage_update",
    (16, 21, 0): "coverage_update",
    (17, 10, 0): "coverage_update", (17, 15, 4): "policy_assessment",
    (17, 15, 5): "policy_assessment", (17, 24, 0): "coverage_update",
    (18, 1, 0): "coverage_update", (18, 4, 0): "coverage_update",
    (19, 7, 0): "coverage_update",
    (22, 11, 0): "coverage_update", (22, 11, 1): "coverage_update",
    (22, 11, 3): "coverage_update", (22, 11, 5): "coverage_update",
    (22, 11, 7): "coverage_update",
}


def revise(number):
    path = WORK / "candidates" / f"jin10_20260917_{number:05d}.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for source_index, row in enumerate(rows):
        for event_index, event in enumerate(row["events"]):
            target = CHANGES.get((number, source_index, event_index))
            if target:
                change(event, target)
                row.setdefault("taxonomy_fit_gap", [])
                note = "完整原文复核后改用coverage_update，避免把观点、拟议安排、市场收益率或住房治理误作不相符的经济动作。"
                if note not in row["taxonomy_fit_gap"]:
                    row["taxonomy_fit_gap"].append(note)
            audit_event(event)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                            for row in rows), encoding="utf-8")


if __name__ == "__main__":
    for number in range(15, 23):
        revise(number)
