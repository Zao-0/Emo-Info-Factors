import json
from unittest.mock import patch

from finml_market.sw_history import load_2022_history


def test_sw_reconstruction_uses_lifetimes_and_closes_unknown_spells(tmp_path):
    release = tmp_path / "data/reference"
    table = release / "releases/test/tables"
    table.mkdir(parents=True)
    (release / "CURRENT.json").write_text('{"data_revision":"test"}', encoding="utf8")
    stock = dict(stock_id="s", symbol="000001.SZ", list_date="2022-02-01", delist_date="2022-10-01",
                 is_demo=False, available_at="2026-11-06T09:00:00+00:00")
    (table / "stocks.jsonl").write_text(json.dumps(stock), encoding="utf8")
    changes = [dict(symbol=stock["symbol"], classification_valid_from=day, industry_code=code,
                    source_row=i, source_row_updated_at="2025-10-01T10:00:00+08:00")
               for i, (day, code) in enumerate([("2018-01-01", "010101"), ("2022-04-01", "unknown"),
                                                ("2022-07-01", "010101"), ("2024-01-01", "020202")])]
    receipt = dict(sha256="abc", observed_at=stock["available_at"])
    nodes = [dict(industry_id="sw:2021:"+code, parent_id="sw:2021:"+parent, level=level,
                  source_ref="SwClassCode_2021.xls#row=3", available_at=stock["available_at"])
             for code, parent, level in [("010101", "010100", "T"), ("010100", "010000", "S"),
                                         ("010000", "MARKET", "F")]]
    with patch("finml_market.sw_history.official_sw_intervals", return_value=(changes, receipt)), \
         patch("finml_market.sw_history.official_sw_nodes", return_value=nodes):
        first = load_2022_history(tmp_path)
        assert load_2022_history(tmp_path) == first
    assert [(r["valid_from"], r["valid_to"]) for r in first] == [
        ("2022-02-01", "2022-04-01"), ("2022-07-01", "2022-10-02")]
    assert all(r["available_at"][:4] == "2026" and r["assignment_quality"] == "source_reconstructed"
               for r in first)
