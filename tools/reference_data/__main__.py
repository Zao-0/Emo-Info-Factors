"""Bounded, explicit commands for Stage A reference data."""
from __future__ import annotations

import argparse
import html
import json
from datetime import datetime, timezone
from pathlib import Path

from .core import build_reference_tables, coverage_report
from .api import stock_reference, release_visible
from .storage import DEFAULT_STORE, atomic_json, canonical_bytes, read_release, sha256_bytes, write_release


def export_rows(rows, output, metadata):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix == ".json":
        atomic_json(output, {"metadata": metadata, "rows": rows})
    elif output.suffix == ".jsonl":
        output.write_bytes(b"".join(canonical_bytes(row) for row in rows))
        atomic_json(output.with_suffix(".manifest.json"), metadata)
    elif output.suffix == ".parquet":
        import pyarrow as pa
        import pyarrow.parquet as pq
        table = pa.Table.from_pylist(rows)
        table = table.replace_schema_metadata({b"reference_metadata": canonical_bytes(metadata)})
        pq.write_table(table, output)
    elif output.suffix == ".html":
        keys = ["row_id", "symbol", "stock_name", "company_legal_name", "other_names", "f_id", "f_name",
                "s_id", "s_name", "t_id", "t_name", "mapping_date", "mapping_quality", "mapping_missing_reason"]
        labels = ["行号", "证券代码", "证券简称", "公司法定名称", "其他名称", "一级ID", "一级名称", "二级ID", "二级名称",
                  "三级ID", "三级名称", "分类日期", "分类质量", "缺失原因"]
        def cell(value):
            if value is None:
                return '<span class="missing">缺失</span>'
            if isinstance(value, (list, dict)):
                value = json.dumps(value, ensure_ascii=False)
            return html.escape(str(value))
        body = "".join("<tr>" + "".join("<td>" + cell(row.get(k)) + "</td>" for k in keys) + "</tr>" for row in rows)
        page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>A股证券与行业参考表</title>
<style>body{font:14px system-ui;margin:24px;color:#172536;background:#f7f9fb}h1{font-size:24px}table{border-collapse:collapse;background:white;width:100%}th,td{padding:8px;border:1px solid #dce2e8;text-align:left;white-space:nowrap}th{position:sticky;top:0;background:#e7eef5}input{padding:10px;width:420px;margin:12px 0}.missing{color:#9a6200}pre{white-space:pre-wrap;font-size:12px}.scroll{max-height:75vh;overflow:auto}</style>
<h1>A股证券与行业参考表</h1><p>空字段表示缺失，不等于无行业。分类来源、日期及质量请结合审计报告使用。</p>
<input id="search" placeholder="搜索代码、名称、行业或缺失原因"><span id="count"></span><details><summary>产物与时间口径</summary><pre>'''
        page += html.escape(json.dumps(metadata, ensure_ascii=False, indent=2)) + "</pre></details><div class='scroll'><table><thead><tr>"
        page += "".join("<th>" + x + "</th>" for x in labels) + "</tr></thead><tbody>" + body + "</tbody></table></div>"
        page += '''<script>const rows=[...document.querySelectorAll('tbody tr')];function filter(){const q=document.querySelector('#search').value.toLowerCase();let n=0;for(const r of rows){const ok=r.textContent.toLowerCase().includes(q);r.hidden=!ok;if(ok)n++}document.querySelector('#count').textContent=` ${n} / ${rows.length} 条`}document.querySelector('#search').addEventListener('input',filter);filter();</script></html>'''
        output.write_text(page, encoding="utf-8")
    else:
        raise ValueError("Output must be .json, .jsonl, .parquet, or .html")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Stage A reference data: explicit inputs, immutable outputs, no scheduled collection")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "update"):
        p = sub.add_parser(name, help="Build/append from a collected input manifest, without network")
        p.add_argument("--input", required=True, type=Path)
        p.add_argument("--store", default=DEFAULT_STORE, type=Path)
        p.add_argument("--dry-run", action="store_true")
    for name in ("query", "coverage"):
        p = sub.add_parser(name)
        p.add_argument("--store", default=DEFAULT_STORE, type=Path)
        p.add_argument("--revision")
        p.add_argument("--date", required=True)
        p.add_argument("--mode", choices=["strict", "reconstructed", "latest_verified"], default="strict")
        p.add_argument("--known-at")
        p.add_argument("--output", type=Path)
        if name == "query":
            p.add_argument("--stock-id", action="append")
            p.add_argument("--include-inactive", action="store_true")
    p = sub.add_parser("audit-store", help="Verify all table hashes and structural constraints")
    p.add_argument("--store", default=DEFAULT_STORE, type=Path)
    p.add_argument("--revision")
    args = parser.parse_args(argv)
    if args.command in ("build", "update"):
        payload = args.input.read_bytes()
        obj = json.loads(payload.decode("utf-8-sig"))
        observed_at = obj["observed_at"]
        existing = None
        source_files = sorted(Path(__file__).parent.glob("*.py"))
        implementation_hash = sha256_bytes(b"".join(p.name.encode() + p.read_bytes() for p in source_files))
        if (args.store / "CURRENT.json").exists():
            existing, previous_manifest = read_release(args.store)
            previous_source = previous_manifest.get("provenance", {})
            if previous_source.get("input_sha256") == sha256_bytes(payload) and previous_source.get("implementation_hash") == implementation_hash:
                print(json.dumps({"unchanged": True, "dry_run": args.dry_run,
                                  "data_revision": previous_manifest["data_revision"]}, ensure_ascii=False))
                return 0
        processing_time = observed_at if obj.get("is_demo") else datetime.now(timezone.utc).isoformat()
        tables = build_reference_tables(obj["instruments"], obj["industry_members"], observed_at=processing_time,
                                        existing_tables=existing, industry_nodes=obj.get("industry_nodes"),
                                        identifier_links=obj.get("identifier_links"))
        if args.dry_run:
            print(json.dumps({"dry_run": True, "tables": {k: len(v) for k, v in tables.items()}}, ensure_ascii=False))
            return 0
        path = write_release(tables, root=args.store, is_demo=obj.get("is_demo", False), provenance={
            "input_path": str(args.input.resolve()), "input_sha256": sha256_bytes(payload), "implementation_hash": implementation_hash,
            "source_manifest": obj.get("source_manifest"), "history_start": "2023-01-01"})
        print(json.dumps({"release": str(path.resolve())}, ensure_ascii=False))
    else:
        tables, manifest = read_release(args.store, revision=args.revision)
        if args.command == "audit-store":
            from .core import validate_tables
            from .storage import validate_machine_contract
            validate_machine_contract(tables)
            errors = validate_tables(tables)
            print(json.dumps({"data_revision": manifest["data_revision"], "errors": errors,
                              "tables": {k: len(v) for k, v in tables.items()}}, ensure_ascii=False))
            return int(bool(errors))
        metadata = {"data_revision": manifest["data_revision"], "stock_order": manifest["stock_order"],
                    "as_of_date": args.date, "mode": args.mode, "known_at": args.known_at,
                    "is_demo": manifest["is_demo"], "release_available_at": manifest["built_at"],
                    "release_visible_at_cutoff": release_visible(manifest, args.date, args.mode, args.known_at)}
        if args.command == "coverage":
            report = (coverage_report(tables, args.date, mode=args.mode, known_at=args.known_at)
                      if metadata["release_visible_at_cutoff"] else
                      {"status": "unavailable", "missing_reason": "release_not_published_by_cutoff", "overall": None})
            result = {"metadata": metadata, "coverage": report}
            if args.output:
                atomic_json(args.output, result)
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            rows = stock_reference(args.date, store=args.store, revision=manifest["data_revision"], mode=args.mode, known_at=args.known_at,
                                   stock_ids=args.stock_id, include_inactive=args.include_inactive)
            if args.output:
                export_rows(rows, args.output, metadata)
                print(json.dumps({"rows": len(rows), "output": str(args.output.resolve())}, ensure_ascii=False))
            else:
                print(json.dumps({"metadata": metadata, "rows": rows}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
