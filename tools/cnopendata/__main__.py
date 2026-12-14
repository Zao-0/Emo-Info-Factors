"""CLI: python -m tools.cnopendata --help."""

from __future__ import annotations

import argparse
import json
import math
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .client import APIError, AUTH_MODES, MAX_RESPONSE_BYTES, CnOpenDataClient, load_token, workspace_root
from .store import run_plan, validate_plan


def parser() -> argparse.ArgumentParser:
    root = workspace_root()
    p = argparse.ArgumentParser(description="Bounded CnOpenData requests; no inferred pagination or historical coverage.")
    p.add_argument("command", choices=("probe", "collect"))
    p.add_argument("--endpoint", choices=("posts", "replies"), default="posts", help="probe endpoint; collect uses its plan")
    p.add_argument("--params-file", type=Path, help="probe only: UTF-8 JSON public query parameters")
    p.add_argument("--plan", type=Path, help="collect only: explicit bounded request plan")
    p.add_argument("--start", help="posts/replies: ISO datetime with explicit UTC offset")
    p.add_argument("--end", help="posts/replies: ISO datetime with explicit UTC offset; later than start")
    p.add_argument("--timestamp-unit", choices=("milliseconds", "seconds"), default="milliseconds",
                   help="timestamp encoding; Bearer + milliseconds returned bounded successful responses for posts/replies")
    p.add_argument("--token-file", type=Path, default=root / "cnOpenDataAPI.txt")
    p.add_argument("--auth-mode", choices=AUTH_MODES, default="bearer", help="Bearer returned bounded success for posts/replies; other modes remain unverified")
    p.add_argument("--output", type=Path, default=root / "data" / "raw_retail" / "cnopendata")
    p.add_argument("--run-id", help="reuse the same run ID to resume; use a new ID for a fresh observation")
    p.add_argument("--max-requests", type=int, default=1, help="maximum listed HTTP queries, excluding bounded retries")
    p.add_argument("--max-retries", type=int, default=2)
    p.add_argument("--timeout", type=float, default=20)
    p.add_argument("--max-response-bytes", type=int, default=MAX_RESPONSE_BYTES, help="hard per-response body limit; default 10 MiB")
    p.add_argument("--records-path", help="probe only: verified dotted path to response records, e.g. data; omitted means unknown")
    p.add_argument("--dry-run", action="store_true", help="validate plan without reading credentials, writing data or accessing network")
    return p


def window_plan(endpoint: str, start: str, end: str, unit: str, records_path: str | None = None) -> dict:
    if endpoint not in ("posts", "replies"):
        raise ValueError("Only posts/replies have observed start/end parameter evidence")
    if unit not in ("milliseconds", "seconds"):
        raise ValueError("Unsupported timestamp unit")
    start_dt, end_dt = datetime.fromisoformat(start), datetime.fromisoformat(end)
    if start_dt.utcoffset() is None or end_dt.utcoffset() is None or start_dt >= end_dt:
        raise ValueError("start/end require explicit offsets and start must precede end")
    scale = 1000 if unit == "milliseconds" else 1
    prefix = "post_time" if endpoint == "posts" else "reply_time"
    params = {prefix + "_start": int(start_dt.timestamp() * scale), prefix + "_end": int(end_dt.timestamp() * scale)}
    return {"endpoint": endpoint, "requests": [{"params": params}], "records_path": records_path or "data",
            "scope": {"start_date": start_dt.date().isoformat(), "end_date": end_dt.date().isoformat(),
                      "start_iso": start_dt.isoformat(), "end_iso": end_dt.isoformat(),
                      "timezone": str(start_dt.tzinfo), "timestamp_unit": unit,
                      "parameter_evidence": ("bounded_success_response_2026-10-29" if unit == "milliseconds" else "unverified_timestamp_unit"),
                      "response_sample": "nonempty_posts" if endpoint == "posts" else "empty_replies_no_row_schema_validation",
                      "filter_boundaries": ("both_endpoints_observed_in_posts_sample; do_not_assume_half_open"
                                            if endpoint == "posts" and unit == "milliseconds" else "unverified")}}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if not 0 <= args.max_retries <= 5 or not math.isfinite(args.timeout) or not 0 < args.timeout <= 60:
            raise ValueError("Invalid retry or timeout limit")
        if not 1 <= args.max_response_bytes <= 50 * 1024 * 1024:
            raise ValueError("Invalid response byte limit")
        if args.start or args.end:
            if not args.start or not args.end or args.plan or args.params_file:
                raise ValueError("Provide start and end together, without plan/params-file")
            plan = window_plan(args.endpoint, args.start, args.end, args.timestamp_unit, args.records_path)
        elif args.command == "probe":
            if args.plan:
                raise ValueError("probe accepts --params-file, not --plan")
            params = json.loads(args.params_file.read_text(encoding="utf-8-sig")) if args.params_file else {}
            plan = {"endpoint": args.endpoint, "requests": [{"params": params}],
                    "scope": {"kind": "single_request_probe"}, "records_path": args.records_path}
        else:
            if not args.plan or args.params_file or args.records_path:
                raise ValueError("collect requires --plan and does not accept --params-file/--records-path")
            plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        if args.command == "collect" and not args.run_id:
            raise ValueError("collect requires an explicit --run-id for resume")
        checked = validate_plan(plan, max_requests=args.max_requests, probe=args.command == "probe")
        if args.dry_run:
            print(json.dumps({"status": "dry_run", "endpoint": checked["endpoint"],
                              "unique_request_count": checked["unique_request_count"],
                              "max_http_attempts": checked["unique_request_count"] * (args.max_retries + 1),
                              "auth_mode": args.auth_mode, "credentials_read": False,
                              "pagination_completeness": "unknown"}, ensure_ascii=False))
            return 0
        client = CnOpenDataClient(load_token(args.token_file), auth_mode=args.auth_mode,
                                 timeout=args.timeout, max_retries=args.max_retries,
                                 max_response_bytes=args.max_response_bytes)
        run_id = args.run_id or ("probe-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8])
        result = run_plan(client, plan, args.output, run_id,
                          max_requests=args.max_requests, probe=args.command == "probe")
        print(json.dumps({"status": result["status"], "run_id": run_id,
                          "responses_saved": len(result["requests"]), "source_coverage": "unknown",
                          "manifest": str(args.output.resolve() / run_id / "manifest.json")}, ensure_ascii=False))
        return 0 if result["status"] == "bounded_requests_complete" else 2
    except APIError as error:
        print(json.dumps({"status": "failed", "error": error.as_dict()}, ensure_ascii=False), file=sys.stderr)
        return 1
    except (ValueError, OSError, UnicodeError):
        # Input files, provider error pages and transport messages can contain
        # credentials. Never echo arbitrary exception text into the terminal.
        print(json.dumps({"status": "failed", "error": "invalid_input_or_local_storage"}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
