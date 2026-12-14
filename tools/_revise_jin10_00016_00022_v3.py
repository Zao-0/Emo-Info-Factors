"""Second source-level semantic audit for Jin10 00016-00022."""
import json
from _author_jin10_00013_00022 import WORK
from _revise_jin10_00015_00022_v2 import decisions, change


def rows(number):
    path = WORK / "candidates" / f"jin10_20260917_{number:05d}.jsonl"
    data = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return path, data


def save(path, data):
    path.write_text("".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in data), encoding="utf-8")


# 16: a bare long-bond yield move is a market observation, not commodity pricing.
p16, a16 = rows(16)
e = a16[21]["events"][0]
change(e, "coverage_update")
a16[21].setdefault("taxonomy_fit_gap", []).append("国债收益率市场变动不属于商品价格动作。")
save(p16, a16)

# 17: external views/support are assessments, not central-bank forward guidance;
# a long-bond yield is likewise not a commodity.
p17, a17 = rows(17)
for si, ei in [(10, 0), (15, 4), (15, 5)]:
    e = a17[si]["events"][ei]
    change(e, "coverage_update" if si == 10 else "policy_assessment")
    a17[si].setdefault("taxonomy_fit_gap", []).append("完整原文复核后避免把收益率或外部政策主张编码成商品价格或央行前瞻指引。")
save(p17, a17)

# 18: preserve the explicit 4m-barrel tender total in addition to four 1m lots;
# standards consultation is not monetary forward guidance.
p18, a18 = rows(18)
first = a18[9]["events"][0]
if not any(x.get("raw") == "400万桶" for x in first.get("measurements", [])):
    first["measurements"].insert(0, {"metric": "total_tender_purchase", "raw": "400万桶",
        "value": "400万桶", "unit": {"code": "category"}, "value_type": "categorical",
        "label": "招标采购总量"})
e = a18[24]["events"][4]
change(e, "coverage_update")
a18[24].setdefault("taxonomy_fit_gap", []).append("产业标准体系征求意见不属于货币政策前瞻指引。")
save(p18, a18)

# 19: a bond yield move is not commodity pricing.
p19, a19 = rows(19)
e = a19[7]["events"][0]
change(e, "coverage_update")
a19[7].setdefault("taxonomy_fit_gap", []).append("国债收益率市场变动不属于商品价格动作。")
save(p19, a19)

# 20: export restrictions affect diesel market access, not the government as an
# affected economic entity. Temporary refinery outages show lower production,
# not destroyed permanent capacity.
p20, a20 = rows(20)
ban = a20[8]["events"][0]
for d in ban["channel_decisions"]:
    if d["channel_id"] == "trade_barriers" and d["decision"] == "emit":
        d["entity"] = "柴油"
        d["reason"] = "柴油出口禁令延长，贸易壁垒方向归属于受限商品。"
outage = a20[8]["events"][1]
outage["channel_decisions"] = decisions("facility_suspension", {"production": (
    "decrease", "柴油生产炼油厂", "actual", "三家炼厂大幅减产或停产，原文证明产出下降但未证明永久产能被拆除。"),
    "operational_risk": ("increase", "柴油生产炼油厂", "actual", "无人机破坏导致减产或停产。")})
save(p20, a20)

# 21: a one-period adoption share has no comparable sentiment direction.
p21, a21 = rows(21)
a21[13]["events"][0]["channel_decisions"] = decisions("sentiment_report")
save(p21, a21)

# 22: floor-area/transaction volumes evidence demand, not booked revenue. A
# level-only developer sales amount has no comparison direction.
p22, a22 = rows(22)
sales_area = a22[11]["events"][2]
sales_area["channel_decisions"] = decisions("sales_measurement", {"demand": (
    "increase", "北京", "actual", "新建商品房销售面积同比增长1.6%，方向来自同口径同比。")})
forecast = a22[11]["events"][8]
forecast["channel_decisions"] = decisions("sales_measurement", {"demand": (
    "increase", "香港", "expected", "预计成交宗数达到五年新高，方向属于未来需求/成交量。")})
a22[11]["events"][9]["channel_decisions"] = decisions("sales_measurement")
save(p22, a22)
