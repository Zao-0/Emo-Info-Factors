"""Public fund terms and dated CSI closing-weight files for the bounded demo."""
import hashlib
import json
from datetime import datetime, timedelta, date
from pathlib import Path

import xlrd


def load_index_evidence(root):
    root = Path(root)
    config = json.loads((root / "config/etf_index_evidence.json").read_text("utf8"))
    csi_category = json.loads((root / "data/reference_sources/etf_catalog_lake/csi_directory_receipt.json").read_text("utf8"))
    observed = config["observed_on"]
    end = (date.fromisoformat(observed) + timedelta(days=1)).isoformat()
    registry, relations = [], []
    for symbol, name, code, listed, published, url in config["products"]:
        index, category, industries, methodology, description = config["indexes"][code]
        entry = dict(etf_id=symbol, etf_name=name, exchange=symbol.split(".")[1],
                     tracking_index_id=code, tracking_index_name=index, etf_type=category,
                     fund_category="股票型", investment_category="被动指数型",
                     listed_at=listed, delisted_at=None, asset_scope="A股",
                     eligibility_status="verified", valid_from=published, valid_to=end,
                     as_of_date=published, source="issuer_product_terms",
                     source_version=published, first_seen_at="2026-11-16T09:30:27+00:00",
                     evidence_level="verified", classification_method="disclosed_benchmark",
                     evidence=url + " | " + methodology)
        registry.append(entry)
        if code == "H30184":
            entry["classification_seen_at"] = csi_category["first_seen_at"]
            entry["evidence"] += " | CSI directory sha256=" + csi_category["sha256"]
        for industry in industries:
            # The product mandate is explicit. CSI ↔ SW is a semantic crosswalk,
            # even where both classifications have precisely the same label.
            relations.append(dict(etf_id=symbol, industry_id="sw:2021:" + industry,
                                  tracking_index_id=code,
                                  relation_type="tracks_industry_index" if category == "industry" else "thematic_overlap",
                                  exposure_weight=None, classification_method="reviewed_index_mandate",
                                  evidence_level="derived", valid_from=published, valid_to=end,
                                  source=entry["source"], first_seen_at=entry["first_seen_at"],
                                  evidence=f"{description} | {url} | {methodology}"))
    directory = root / "data/reference_sources/etf_index_sample"
    constituents = []
    for receipt in json.loads((directory / "receipts.json").read_text("utf8")):
        raw = (directory / receipt["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
            raise ValueError(f"CSI input changed: {receipt['file']}")
        sheet = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
        columns = sheet.row_values(0)
        if (len(columns) != 10 or "Constituent Code" not in columns[4]
                or "Constituent Name" not in columns[5] or "Name(Eng)" not in columns[6]
                or "(%)" not in columns[9]):
            raise ValueError(f"Unexpected CSI sheet: {columns}")
        rows = list(sheet.get_rows())[1:]
        code = receipt["file"].removesuffix("closeweight.xls")
        if {row[1].value for row in rows} != {code} or len({r[0].value for r in rows}) != 1:
            raise ValueError("Expected one index and one observation date per CSI file")
        members = set()
        total = 0
        for row in rows:
            day = datetime.strptime(row[0].value, "%Y%m%d").date().isoformat()
            exchange = {"Shanghai Stock Exchange": "SH", "Shenzhen Stock Exchange": "SZ",
                        "Beijing Stock Exchange": "BJ"}[row[8].value]
            symbol = row[4].value + "." + exchange
            weight = row[9].value / 100
            if symbol in members or not 0 < weight <= 1:
                raise ValueError(f"Invalid membership: {code}, {day}, {symbol}")
            members.add(symbol)
            total += weight
            constituents.append(dict(tracking_index_id=code, symbol=symbol, as_of_date=day,
                                     security_name_zh=row[5].value, security_name_en=row[6].value,
                                     constituent_weight=weight, complete=True,
                                     first_seen_at=receipt["observed_at"], source="csindex_closing_weights",
                                     evidence=receipt["url"] + "#sha256=" + receipt["sha256"]))
        # CSI publishes these as full closing baskets. Check mass allowing for
        # the source's rounding, and reject malformed/incomplete downloads.
        if abs(total - 1) > 0.0005:
            raise ValueError(f"Incomplete CSI closing weights: {code}, sum={total}")
    return registry, relations, constituents
