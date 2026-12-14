"""Read-only adapter over CNEquity's public query API (no internal imports).

An upstream date filter is not a promise of intraday/PIT correctness.  That
selection belongs to the reference layer.  Acquisition uses the upstream CLI.
"""
from __future__ import annotations

import inspect
import importlib.metadata
import dataclasses
from datetime import date, datetime, timezone
from pathlib import Path


def json_value(value):
    if dataclasses.is_dataclass(value):
        return json_value(dataclasses.asdict(value))
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


class CNEquityAdapter:
    """Explicit lake location; reads never trigger fetching or repairs."""

    def __init__(self, data_root, *, revision_map=None):
        self.data_root = Path(data_root).resolve()
        self.revision_map = revision_map

    def load_rows(self, dataset, *, start=None, end=None, symbols=None):
        from cnequity.query import load

        kwargs = {"data_root": self.data_root}
        for key, value in {"start": start, "end": end, "symbols": symbols,
                           "revision_map": self.revision_map}.items():
            if value is not None:
                kwargs[key] = value
        return json_value(load(dataset, **kwargs).to_dicts())

    def audit(self, datasets=("instruments", "industry_members", "trading_calendar", "trading_status", "daily_bars")):
        from cnequity.query import load, dataset_state

        result = {"adapter_version": "0.1.0", "cnequity_version": importlib.metadata.version("cnequity"),
                  "data_root": str(self.data_root), "load_signature": str(inspect.signature(load)),
                  "datasets": {}}
        for name in datasets:
            item = {}
            try:
                item["state"] = json_value(dataset_state(name, data_root=self.data_root))
            except Exception as exc:
                item["state_error"] = f"{type(exc).__name__}: {exc}"
            try:
                frame = load(name, data_root=self.data_root)
                item.update(rows=frame.height, schema={k: str(v) for k, v in frame.schema.items()})
                date_col = next((col for col in ("as_of_date", "trade_date", "list_date") if col in frame.columns), None)
                if date_col:
                    item["date_column"] = date_col
                    item["min_date"] = json_value(frame[date_col].min())
                    item["max_date"] = json_value(frame[date_col].max())
                item["status"] = "available" if frame.height else "empty"
            except Exception as exc:
                item.update(status="unavailable", error=f"{type(exc).__name__}: {exc}")
            result["datasets"][name] = item
        return result

    def identifier_links(self, *, observed_at):
        # Explicitly documented public contract despite its domain namespace:
        # https://rootsunc.github.io/CNEquity/reference/python-api/#_9
        from cnequity.domain.security_identifiers import identifier_changes

        links = []
        for change in identifier_changes():
            evidence = json_value({"announcement_url": change.announcement_url,
                                   "document_sha256": change.document_sha256,
                                   "source_published_at": change.source_published_at,
                                   "announcement_id": change.announcement_id})
            links.append({"old_symbol": change.predecessor, "new_symbol": change.successor,
                          "effective_date": change.effective_date.isoformat(),
                          "share_ratio": change.share_ratio, "source": "cnequity_public_identifier_registry",
                          "evidence": evidence, "source_ref": change.announcement_url,
                          "source_published_at": evidence["source_published_at"],
                          "observed_at": observed_at, "verification_status": "verified"})
        return links
