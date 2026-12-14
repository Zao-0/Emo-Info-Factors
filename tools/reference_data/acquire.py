"""Bounded acquisition helpers and loss-aware CNEquity input conversion.

No function silently starts a whole-lake init or any daily price collection.
The public CNEquity CLI owns its lake; supplementary official files remain
separate raw artifacts with receipts, rather than impersonating lake results.
"""
from __future__ import annotations

import hashlib
import argparse
import json
import re
import ssl
import subprocess
import sys
import urllib.request
from email.utils import parsedate_to_datetime
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .cnequity_adapter import CNEquityAdapter, json_value


def fetch_public_file(url, directory, filename, *, certificate_file=None, timeout=60):
    """Save an immutable public payload and receipt. HTTPS verification stays on."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    destination = target / filename
    if destination.exists():
        raise FileExistsError(destination)
    context = ssl.create_default_context()
    if certificate_file:
        context.load_verify_locations(str(certificate_file))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 FinML-reference/0.1"})
    with urllib.request.urlopen(req, context=context, timeout=timeout) as response:
        payload = response.read()
        headers = dict(response.headers)
        final_url = response.url
    receipt = {"requested_url": url, "url": final_url, "observed_at": datetime.now(timezone.utc).isoformat(),
               "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload), "headers": headers}
    destination.write_bytes(payload)
    destination.with_suffix(destination.suffix + ".receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


def equity_symbol(code):
    code = str(code).strip().zfill(6)
    if re.fullmatch(r"(?:60\d{4}|688\d{3})", code):
        return code + ".SH"
    if re.fullmatch(r"(?:00|30)\d{4}", code):
        return code + ".SZ"
    if re.fullmatch(r"(?:[48]\d{5}|92\d{4})", code):
        return code + ".BJ"
    return None


def official_sw_intervals(xls_path, receipt_path):
    """Parse the official raw file, retaining update_time discarded upstream."""
    import xlrd

    raw = Path(xls_path).read_bytes()
    receipt = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    if hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
        raise ValueError("Official source receipt hash mismatch")
    book = xlrd.open_workbook(file_contents=raw)
    sheet = book.sheet_by_index(0)
    headers = sheet.row_values(0)
    expected = ["股票代码", "计入日期", "行业代码", "更新日期"]
    if headers != expected:
        raise ValueError(f"Unexpected SW columns: {headers}")
    rows = []
    for i in range(1, sheet.nrows):
        code, starts, industry, updated = sheet.row_values(i)
        symbol = equity_symbol(code)
        if not symbol:
            continue
        starts = xlrd.xldate_as_datetime(starts, book.datemode).date().isoformat()
        updated = xlrd.xldate_as_datetime(updated, book.datemode).isoformat() + "+08:00"
        rows.append({"symbol": symbol, "classification_valid_from": starts,
                     "industry_code": str(industry), "source_row_updated_at": updated,
                     "source_row": i + 1})
    return rows, receipt


def official_sw_nodes(xls_path, receipt_path, as_of_date):
    """Use explicit classification code/name rows, not index-code guesses."""
    import xlrd

    raw = Path(xls_path).read_bytes()
    receipt = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    if hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
        raise ValueError("SW names receipt hash mismatch")
    sheet = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
    if sheet.row_values(0) != ["行业代码", "一级行业名称", "二级行业名称", "三级行业名称"]:
        raise ValueError("Unexpected SW name table")
    nodes = []
    for row_index in range(1, sheet.nrows):
        code, first, second, third = sheet.row_values(row_index)
        code = str(code).strip()
        if not re.fullmatch(r"\d{6}", code):
            raise ValueError("Unexpected SW classification code")
        level = "T" if third else "S" if second else "F"
        parent = "sw:2021:" + code[:4] + "00" if level == "T" else "sw:2021:" + code[:2] + "0000" if level == "S" else "sw:2021:MARKET"
        nodes.append({"taxonomy_id": "sw:2021", "taxonomy_version": "2021",
                      "level": level, "industry_id": "sw:2021:" + code,
                      "industry_name": third or second or first, "parent_id": parent,
                      "valid_from": as_of_date, "valid_to": None,
                      "observed_at": receipt["observed_at"], "available_at": receipt["observed_at"],
                      "source": "swsresearch_official_classification_dictionary",
                      "source_ref": f"{Path(xls_path).resolve()}#row={row_index+1};sha256={receipt['sha256']}"})
    return nodes


def export_reference_inputs(lake_root, *, sw_xls, sw_receipt, as_of_date, history_start="2023-01-01", names_xls=None, names_receipt=None):
    """Combine public lake reads with explicitly identified official raw rows.

    Latest membership is the last entry <= requested day in the freshly
    downloaded official historical classification file. Its quality remains
    source_current_file, not a certification that every source fact is correct.
    """
    adapter = CNEquityAdapter(lake_root)
    exported_at = datetime.now(timezone.utc).isoformat()
    instruments = adapter.load_rows("instruments")
    included, excluded = [], []
    for row in instruments:
        symbol = row.get("symbol", "")
        if row.get("asset_type") == "stock" and equity_symbol(symbol.split(".")[0]) == symbol:
            row = dict(row, observed_at=exported_at, available_at=exported_at,
                       source_ref=f"cnequity:{Path(lake_root).resolve()}:instruments")
            included.append(row)
        else:
            excluded.append({"symbol": symbol, "asset_type": row.get("asset_type"), "reason": "not_in_plain_a_share_scope"})
    sw_rows, receipt = official_sw_intervals(sw_xls, sw_receipt)
    source_last_modified = next((v for k, v in receipt.get("headers", {}).items() if k.lower() == "last-modified"), None)
    current_snapshot_eligible = bool(source_last_modified and parsedate_to_datetime(source_last_modified).astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat() == as_of_date)
    grouped = {}
    for row in sw_rows:
        grouped.setdefault(row["symbol"], []).append(row)
    members = []
    observed = receipt["observed_at"]
    for symbol, rows in sorted(grouped.items()):
        rows.sort(key=lambda r: (r["classification_valid_from"], r["source_row_updated_at"]))
        by_start = {}
        for row in rows:
            by_start[row["classification_valid_from"]] = row
        rows = list(by_start.values())
        current = None
        for index, row in enumerate(rows):
            starts = row["classification_valid_from"]
            ends = rows[index + 1]["classification_valid_from"] if index + 1 < len(rows) else None
            if starts > as_of_date or (ends and ends <= history_start):
                continue
            # This source file contains older taxonomy spells as well; only
            # spells valid after the 2021 taxonomy launch enter sw:2021.
            code = row["industry_code"]
            if not re.fullmatch(r"\d{6}", code):
                continue
            base = dict(row, classification_system="sw", taxonomy_id="sw:2021",
                        l1_code=code[:2] + "0000", l2_code=code[:4] + "00", l3_code=code,
                        l1_name=None, l2_name=None, l3_name=None,
                        classification_valid_from=max(starts, history_start), classification_valid_to=ends,
                        source="swsresearch_official_classification_file", fetched_at=observed,
                        observed_at=observed, available_at=exported_at,
                        source_ref=f"{Path(sw_xls).resolve()}#row={row['source_row']};sha256={receipt['sha256']}",
                        assignment_quality="source_reconstructed", as_of_date=max(starts, history_start))
            members.append(base)
            if starts <= as_of_date and (ends is None or as_of_date < ends):
                current = base
        if current and current_snapshot_eligible:
            # The caller must confirm freshness from source response metadata;
            # downloading a stale file on a new day must not produce this row.
            members.append(dict(current, assignment_quality="current_snapshot", as_of_date=as_of_date,
                                classification_valid_from=as_of_date, classification_valid_to=None))
    calendar = adapter.load_rows("trading_calendar", start=history_start, end=as_of_date)
    return {"observed_at": exported_at, "as_of_date": as_of_date, "history_start": history_start,
            "is_demo": False, "instruments": included, "industry_members": members,
            "industry_nodes": official_sw_nodes(names_xls, names_receipt, as_of_date) if names_xls and names_receipt else [],
            "identifier_links": adapter.identifier_links(observed_at=exported_at), "calendar": calendar,
            "exclusions": excluded, "audit": adapter.audit(),
            "source_notes": ["Industry intervals parsed from archived official file; public CNEquity lake reads supply instruments/calendar.",
                             "Monthly CNEquity industry data is audited separately. Current membership freshness must be reviewed against source receipt.",
                             "Listing/name metadata first observed now is not proof it was locally available in 2023."],
            "source_current_snapshot_eligible": current_snapshot_eligible,
            "source_last_modified": source_last_modified}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Acquire only reference datasets; no whole-lake init or prices.")
    parser.add_argument("--config", required=True, help="Independent CNEquity TOML with explicit data root")
    parser.add_argument("--lake-root", required=True)
    parser.add_argument("--output", required=True, help="New run directory; never overwrite an old source run")
    parser.add_argument("--as-of-date", required=True)
    parser.add_argument("--history-start", default="2023-01-01")
    parser.add_argument("--certificate-file", help="Optional trusted intermediate CA PEM for SW's incomplete TLS chain")
    parser.add_argument("--skip-lake-update", action="store_true", help="Read the existing lake; still fetch fresh official classification files")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    date.fromisoformat(args.as_of_date)
    date.fromisoformat(args.history_start)
    if args.history_start < "2023-01-01" or args.history_start > args.as_of_date:
        parser.error("History must start no earlier than 2023-01-01 and not after as-of date")
    cli = Path(sys.executable).with_name("cne.exe" if sys.platform == "win32" else "cne")
    commands = [[str(cli), "backfill", dataset, "--config", str(Path(args.config).resolve())]
                + (["--start", args.history_start, "--end", args.as_of_date] if dataset != "instruments" else [])
                for dataset in ("instruments", "trading_calendar", "industry_members")]
    urls = {"StockClassifyUse_stock.xls": "https://www.swsresearch.com/swindex/pdf/SwClass2021/StockClassifyUse_stock.xls",
            "SwClassCode_2021.xls": "https://www.swsresearch.com/swindex/pdf/SwClass2021/SwClassCode_2021.xls"}
    plan = {"commands": [] if args.skip_lake_update else commands, "official_files": urls,
            "output": str(Path(args.output).resolve()), "lake_root": str(Path(args.lake_root).resolve()),
            "note": "Directory, calendar and small monthly industry expansion only; third-party data remains local."}
    if args.dry_run:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    # Validate that CLI writes and public query reads refer to the same lake.
    from cnequity.config import load_config
    config = load_config(args.config)
    if Path(config.data_root).resolve() != Path(args.lake_root).resolve():
        raise ValueError("--config data root differs from --lake-root")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    (output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    if not args.skip_lake_update:
        for command in commands:
            with (output / (command[2] + ".log")).open("w", encoding="utf-8") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1200, check=False)
            if result.returncode:
                raise RuntimeError(f"CNEquity {command[2]} failed ({result.returncode}); inspect saved log")
    for name, url in urls.items():
        fetch_public_file(url, output, name, certificate_file=args.certificate_file)
    inputs = export_reference_inputs(args.lake_root,
        sw_xls=output / "StockClassifyUse_stock.xls", sw_receipt=output / "StockClassifyUse_stock.xls.receipt.json",
        names_xls=output / "SwClassCode_2021.xls", names_receipt=output / "SwClassCode_2021.xls.receipt.json",
        as_of_date=args.as_of_date, history_start=args.history_start)
    (output / "inputs.json").write_text(json.dumps(inputs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "complete", "input": str(output / "inputs.json"),
                      "instruments": len(inputs["instruments"]),
                      "industry_members": len(inputs["industry_members"]),
                      "current_snapshot_eligible": inputs["source_current_snapshot_eligible"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
