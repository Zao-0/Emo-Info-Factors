"""Build the archived Guba publication-time research pool, with original row locators."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from tools.emotion_inventory import has_text
from workspace_paths import PROJECT_ROOT


ROOT = PROJECT_ROOT
BASE = ROOT / "data/raw_retail/cnopendata"
INVENTORY = ROOT / "data/info_scope_audit/raw_inventory_20261130"
OUT = ROOT / "data/info_scope_audit/guba_publication_pool_20261130"
CALENDAR = ROOT / "config/calendars/xshg-2019-2026.json"
ENDPOINTS = {"posts": ("post_id", "post_time"), "replies": ("reply_id", "reply_time")}
CN = timezone(timedelta(hours=8))
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
RAW_SCHEMA = pa.schema([
    ("endpoint", pa.string()), ("native_id", pa.int64()), ("published_us", pa.int64()),
    ("received_us", pa.int64()), ("page_id", pa.int32()), ("row_index", pa.int32()),
    ("has_text", pa.bool_()), ("text_revision", pa.binary(32))
])


def micros(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.utcoffset() is None:
            return None
        diff = parsed - EPOCH
        return (diff.days * 86400 + diff.seconds) * 1000000 + diff.microseconds
    except (OverflowError, ValueError):
        return None


def parse_chunk(job):
    index, paths, work = job
    records = {column: [] for column in RAW_SCHEMA.names}
    pages = []
    for page_id, relative in paths:
        # Frozen path is stable even while other collections run.
        path = BASE / relative
        blob = path.read_bytes()
        env = json.loads(blob)
        ep = env.get("endpoint")
        if ep not in ENDPOINTS or env.get("application_status") != "api_success":
            continue
        id_field, time_field = ENDPOINTS[ep]
        received = micros(env.get("available_at"))
        if received is None:
            raise ValueError(f"Missing collection clock in {relative}")
        rows = env["payload"]["data"]
        if not isinstance(rows, list) or env.get("record_count") not in (None, len(rows)):
            raise ValueError(f"Invalid response in {relative}")
        missing = Counter()
        for i, row in enumerate(rows):
            native = row.get(id_field)
            if not native or not str(native).isdigit():
                missing["bad_id"] += 1
                continue
            published = micros(row.get(time_field))
            if published is None:
                missing["bad_publication_time"] += 1
            title = row.get("title") or ""
            body = row.get("content") or ""
            readable = has_text(title) or has_text(body)
            if not readable:
                missing["blank_text"] += 1
            title_bytes = title.encode("utf8")
            digest = sha256(len(title_bytes).to_bytes(8, "big") + title_bytes + body.encode("utf8")).digest()
            for key, value in zip(RAW_SCHEMA.names,
                                  (ep, int(native), published, received, page_id, i, readable, digest)):
                records[key].append(value)
        pages.append(dict(page_id=page_id, endpoint=ep, source_path=path.relative_to(ROOT).as_posix(),
                          file_sha256=sha256(blob).hexdigest(), rows=len(rows), **missing))
    table = pa.Table.from_pydict(records, schema=RAW_SCHEMA)
    pq.write_table(table, Path(work) / f"chunk{index:04d}.parquet", compression="snappy")
    return pages


def sql_path(path):
    return "'" + path.as_posix().replace("'", "''") + "'"


def build_tables(db, work, stage):
    db.execute("SET threads=4")
    db.execute("SET memory_limit='3GB'")
    db.execute("SET TimeZone='UTC'")
    db.execute("SET preserve_insertion_order=false")
    db.execute("CREATE VIEW raw_rows AS SELECT * FROM read_parquet(" + sql_path(work / "chunk*.parquet") + ")")
    db.execute("""CREATE TABLE repeats AS
        SELECT endpoint,native_id,count(*) AS receipt_rows,count(DISTINCT text_revision) AS text_versions,
               count(DISTINCT published_us) AS distinct_pub_times, count(published_us) AS dated_rows
        FROM raw_rows GROUP BY endpoint,native_id HAVING count(*) > 1""")
    db.execute("""CREATE VIEW repeated_rows AS
        SELECT r.*, d.receipt_rows,d.text_versions,d.distinct_pub_times,d.dated_rows
        FROM raw_rows r JOIN repeats d USING(endpoint,native_id)""")
    db.execute("""CREATE VIEW earliest AS
        SELECT r.*, 1 AS receipt_rows,1 AS text_versions,cast(published_us IS NOT NULL AS INTEGER) AS distinct_pub_times,
               cast(published_us IS NOT NULL AS INTEGER) AS dated_rows
        FROM raw_rows r ANTI JOIN repeats USING(endpoint,native_id)
        UNION ALL
        SELECT * FROM repeated_rows QUALIFY row_number() OVER (
                PARTITION BY endpoint,native_id ORDER BY received_us,page_id,row_index)=1""")
    sessions = json.loads(CALENDAR.read_bytes())["sessions"]
    cuts = [micros(day + "T12:00:00+08:00") for day in sessions]
    noon_table = pa.table({"cut_us": cuts, "pool_date": sessions})
    db.register("noons", noon_table)
    # Strict '<' assigns exact noon to the next exchange session.
    db.execute("""CREATE VIEW dated AS
        SELECT e.*,n.pool_date,n.cut_us FROM earliest e ASOF LEFT JOIN noons n ON e.published_us < n.cut_us""")
    db.execute("""CREATE VIEW classified AS
        SELECT *, CASE WHEN published_us IS NULL OR pool_date IS NULL THEN 'unusable_publication_time'
          WHEN distinct_pub_times != 1 OR dated_rows != receipt_rows THEN 'conflicting_or_missing_publication_time'
          WHEN text_versions > 1 THEN 'observed_text_changed'
          WHEN NOT has_text THEN 'empty_text'
          WHEN received_us < published_us THEN 'receipt_before_publication'
          ELSE 'research_text_available' END AS content_status FROM dated""")
    db.execute("""COPY (
        SELECT 'eastmoney_guba:' || endpoint || ':' || native_id AS document_id,
               endpoint,native_id,CAST(pool_date AS DATE) AS publication_pool_date,
               make_timestamptz(published_us) AS published_at_utc,
               make_timestamptz(received_us) AS first_received_at_utc,
               make_timestamptz(cut_us) AS cutoff_at_utc,
               received_us >= cut_us AS received_after_cutoff, page_id,row_index,has_text,
               text_revision AS title_body_sha256,receipt_rows,text_versions,content_status,
               content_status='research_text_available' AS eligible_for_research_text
        FROM classified ORDER BY pool_date,endpoint,published_us,native_id)
        TO """ + sql_path(stage / "publication_pool.parquet") + " (FORMAT PARQUET, COMPRESSION ZSTD)")
    db.execute("""COPY (
        SELECT endpoint,native_id,make_timestamptz(published_us) AS published_at_utc,
               make_timestamptz(received_us) AS this_revision_first_received_at_utc,
               page_id,row_index,has_text,text_revision AS title_body_sha256
        FROM repeated_rows WHERE text_versions>1 OR distinct_pub_times!=1 OR dated_rows!=receipt_rows
        QUALIFY row_number() OVER (PARTITION BY endpoint,native_id,text_revision,published_us ORDER BY received_us,page_id,row_index)=1)
        TO """ + sql_path(stage / "conflicting_revisions.parquet") + " (FORMAT PARQUET, COMPRESSION ZSTD)")
    db.execute("CREATE VIEW pool AS SELECT * FROM read_parquet(" + sql_path(stage/"publication_pool.parquet") + ")")
    db.execute("""COPY (
        SELECT publication_pool_date,endpoint,count(*) AS ids,count(*) FILTER (WHERE has_text) AS first_version_readable,
          count(*) FILTER (WHERE eligible_for_research_text) AS eligible_for_research_text,
          count(*) FILTER (WHERE eligible_for_research_text AND received_after_cutoff) AS late_research_text,
          count(*) FILTER (WHERE eligible_for_research_text AND NOT received_after_cutoff) AS on_time_research_text
        FROM pool GROUP BY publication_pool_date,endpoint ORDER BY publication_pool_date,endpoint)
        TO """ + sql_path(stage/"daily_coverage.parquet") + " (FORMAT PARQUET, COMPRESSION ZSTD)")
    # Cross-check independently against the earlier source inventory using its any-readable-observation definition.
    baseline = json.loads((INVENTORY / "emotion_inventory.json").read_bytes())
    window_counts = []
    for day in ("2026-11-26", "2026-11-27"):
        i = sessions.index(day)
        rows = db.execute("""SELECT endpoint,count(distinct native_id),count(distinct native_id) FILTER (WHERE received_us<?)
            FROM raw_rows WHERE has_text AND published_us>=? AND published_us<? GROUP BY endpoint ORDER BY endpoint""",
            [cuts[i],cuts[i-1],cuts[i]]).fetchall()
        for ep,total,on_time in rows:
            ref = baseline["raw_retail"][ep]["windows"][day]
            assert (total,on_time) == (ref["text_ids_published_in_window"],ref["those_received_by_cutoff"])
            window_counts.append(dict(day=day,endpoint=ep,readable_ids=total,on_time_ids=on_time))
    duplicate_check = db.execute("SELECT count(*),count(DISTINCT document_id) FROM pool").fetchone()
    assert duplicate_check[0] == duplicate_check[1] == sum(baseline["raw_retail"][ep]["unique_ids"] for ep in ENDPOINTS)
    status_counts = dict(db.execute("SELECT content_status,count(*) FROM pool GROUP BY content_status").fetchall())
    days = db.execute("SELECT min(publication_pool_date),max(publication_pool_date),count(distinct publication_pool_date) FROM pool").fetchone()
    samples = db.execute("""SELECT document_id,publication_pool_date,received_after_cutoff,
        first_received_at_utc AT TIME ZONE 'UTC',published_at_utc AT TIME ZONE 'UTC',page_id,row_index
        FROM pool WHERE (endpoint='posts' AND native_id=1799299836) OR (endpoint='replies' AND native_id=9981669414)
        ORDER BY published_at_utc""").fetchall()
    assert len(samples)==2 and all(str(s[1])=="2026-11-23" and s[2] for s in samples)
    return dict(unique_ids=duplicate_check[0],status_counts=status_counts,first_pool_date=str(days[0]),last_pool_date=str(days[1]),
                days_with_records=days[2],window_inventory_verification=window_counts,
                case_checks=[dict(document_id=s[0],day=str(s[1]),late=s[2],first_received=s[3].isoformat()+"Z",
                                  published=s[4].isoformat()+"Z",page_id=s[5],row_index=s[6]) for s in samples])


def main():
    snapshot = (INVENTORY / "emotion_page_snapshot.json").read_bytes()
    spec = json.loads(snapshot)
    expected = json.loads((INVENTORY/"emotion_inventory.json").read_bytes())["snapshot_sha256"]
    if sha256(snapshot).hexdigest()!=expected:
        raise ValueError("Frozen collection inventory changed")
    OUT.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=ROOT/"TEMP",prefix="guba_pub_") as tmp, TemporaryDirectory(dir=OUT.parent,prefix=".guba_pub_") as dest:
        work,stage = Path(tmp),Path(dest)
        # The query component names the endpoint. Standalone probes are inspected individually.
        paths = [(i,p) for i,p in enumerate(spec["pages"]) if "/queries/xueqiu_posts-" not in p]
        jobs = [(j//64,paths[j:j+64],tmp) for j in range(0,len(paths),64)]
        pages = []
        with ProcessPoolExecutor(max_workers=6) as pool:
            for i, result in enumerate(pool.map(parse_chunk,jobs),1):
                pages.extend(result)
                if i%50==0:
                    print(f"Read {i}/{len(jobs)} groups",flush=True)
        schema = pa.schema([("page_id",pa.int32()),("endpoint",pa.string()),("source_path",pa.string()),
                            ("file_sha256",pa.string()),("rows",pa.int32()),("bad_id",pa.int32()),
                            ("bad_publication_time",pa.int32()),("blank_text",pa.int32())])
        pq.write_table(pa.Table.from_pylist(pages,schema=schema),stage/"source_pages.parquet",compression="zstd")
        with duckdb.connect(str(work/"aggregation.duckdb")) as db:
            summary=build_tables(db,work,stage)
        summary.update(source_snapshot=spec["captured_at"],source_snapshot_sha256=expected,
            calendar_sha256=sha256(CALENDAR.read_bytes()).hexdigest(),source_pages=len(pages),
            raw_counts={k:sum(p.get(k,0) for p in pages) for k in ("rows","bad_id","bad_publication_time","blank_text")},
            publication_rule="China exchange sessions: previous noon inclusive, this noon exclusive. Times stored in UTC.",
            research_mode="Source-reported original publication; first observed text may be a late capture, with its historical content unverified. Excludes changed or conflicting IDs, blank text, invalid clocks from eligible_for_research_text.",
            locator="Join page_id to source_pages.parquet, verify file_sha256 and read payload.data[row_index] (zero-based). Raw text remains in the original collection.",
            revision_hash="SHA256(8-byte big-endian UTF-8 title byte length, UTF-8 title, UTF-8 body); changes to metrics do not create new text.",
            built_at=datetime.now(timezone.utc).isoformat())
        (stage/"manifest.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
        for p in sorted(stage.iterdir(),key=lambda f:f.name=="manifest.json"):
            os.replace(p,OUT/p.name)
    print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    main()
