"""Public date-to-reference API; no network or collection side effects."""
from datetime import date, datetime, time, timedelta, timezone
from .core import stock_reference as query_reference
from .storage import DEFAULT_STORE, read_release


def release_visible(manifest, as_of_date, mode="strict", known_at=None):
    if mode != "strict":
        return True
    cutoff = (datetime.fromisoformat(known_at.replace("Z", "+00:00")) if isinstance(known_at, str)
              else known_at) if known_at else datetime.combine(date.fromisoformat(str(as_of_date)), time(12),
                                                              tzinfo=timezone(timedelta(hours=8)))
    if cutoff.tzinfo is None:
        raise ValueError("known_at must have an explicit timezone")
    return datetime.fromisoformat(manifest["built_at"]) < cutoff


def stock_reference(as_of_date, *, store=DEFAULT_STORE, revision=None, mode="strict",
                    known_at=None, taxonomy_id="sw:2021", stock_ids=None, include_inactive=False):
    tables, manifest = read_release(store, revision=revision)
    # A newly materialised release was not available at an earlier decision time.
    # Historical reconstruction is explicit; callers can pin an earlier release.
    rows = query_reference(tables, as_of_date, mode=mode, known_at=known_at,
                           taxonomy_id=taxonomy_id, stock_ids=stock_ids, include_inactive=include_inactive)
    if not release_visible(manifest, as_of_date, mode, known_at):
        return []
    for row in rows:
        row["data_revision"] = manifest["data_revision"]
        row["release_available_at"] = manifest["built_at"]
    return rows


def latest_reference(*, store=DEFAULT_STORE, revision=None, include_inactive=False):
    """Current verified snapshot, explicitly not a noon historical replay."""
    tables, manifest = read_release(store, revision=revision)
    day = tables["metadata"][0]["latest_snapshot_date"]
    if day is None:
        raise ValueError("No industry snapshot is available")
    cutoff = (datetime.fromisoformat(manifest["built_at"]) + timedelta(microseconds=1)).isoformat()
    return stock_reference(day, store=store, revision=manifest["data_revision"], mode="latest_verified",
                           known_at=cutoff, include_inactive=include_inactive)
