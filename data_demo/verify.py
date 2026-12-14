"""Validate the public sample without the private data lake or third-party packages."""
import csv
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def csv_rows(name, integer_fields):
    with (HERE / name).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for key in integer_fields:
            row[key] = int(row[key])
    return rows


def verify():
    html = (HERE / "index.html").read_text(encoding="utf-8")
    data = json.loads(html.split('<script type="application/json" id="snapshot">', 1)[1]
                      .split("</script>", 1)[0])
    news = json.loads((HERE / "news.json").read_text(encoding="utf-8"))
    industries = csv_rows("industries.csv", ["已匹配股票数", "二级行业数", "三级行业数"])
    ranges = {"近期多空": (-5, 5), "已有交易体验": (-5, 5), "风险提示": (0, 3),
              "判断把握": (0, 3), "情绪激烈度": (0, 5)}
    sentiment = csv_rows("sentiment.csv", ranges)
    assert data == {"news": news, "industries": industries, "sentiment": sentiment}, "离线页面与数据不同步"

    names = {r["一级行业"] for r in industries}
    assert len(industries) == len(names) == len({r["一级ID"] for r in industries}) == 31
    assert {r["快照日期"] for r in industries} == {"2026-11-06"}
    assert [sum(r[k] for r in industries) for k in ("已匹配股票数", "二级行业数", "三级行业数")] == [5577, 134, 346]
    ids = {r[k] for r in industries for k in ("一级ID", "二级ID", "三级ID")}
    assert len(ids) == 93 and all(re.fullmatch(r"sw:2021:\d{6}", i) for i in ids)

    cases = news["cases"]
    assert len(cases) == len({n["unit_id"] for n in cases}) == 6
    for n in cases:
        spans = n["evidence"]
        assert spans and all(0 <= s["start"] < s["end"] and
                             s["end"] - s["start"] == len(s["excerpt"]) for s in spans)
        assert min(s["published_at"] for s in spans) == n["published_at"]
        assert min(s["first_seen_at"] for s in spans) == n["first_seen_at"]
        assert datetime.fromisoformat(n["published_at"]) <= datetime.fromisoformat(n["first_seen_at"])
        assert n["first_seen_at"][:10] <= n["effective_trade_date"] <= n["derived_effective_trade_date"]
        assert n["derived_available_at"][:10] <= n["derived_effective_trade_date"]
        if n["route_status"] == "NEEDS_REVIEW":
            assert n["needs_review"] and not n["scope_targets"] and not n["scoring_eligible"]
        else:
            assert n["route_status"] == "MAPPED" and n["scope_targets"]
        if n["industry_path"]:
            assert n["industry_path"][0] in names and n["scope_targets"][0] in ids

    assert len(sentiment) == len({s["编号"] for s in sentiment}) == 10
    assert Counter(s["来源"] for s in sentiment) == {"股吧主帖": 4, "股吧回帖": 4, "雪球": 2}
    assert Counter((s["近期多空"] > 0) - (s["近期多空"] < 0) for s in sentiment) == {1: 4, -1: 4, 0: 2}
    for s in sentiment:
        assert s["评阅来源"] == "人工原评" and s["一级行业"] in names and s["人工解读"]
        assert all(lo <= s[k] <= hi for k, (lo, hi) in ranges.items())
    print("OK  |  6 news cases  ·  31 industries  ·  10 human reviews  ·  offline data in sync")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable validation.")
    verify()
