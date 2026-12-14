# Jin10 incremental collection with full record validation

Use GPT-5.6 Luna / medium. Only Jin10 MCP is authorized in this round. Read
config/jin10_incremental_round.json for the fixed inclusive start and exclusive end.
It overrides old historical-round intervals, source lists and deleted worker references.
Do not spawn agents. Do not change schemas or registries to pass validation.

Discover tools using ALL_TOOLS inside functions.exec; call tools.mcp__jin10__list_flash,
list_news and get_news there. Read structuredContent.data (or parse the actual text
response wrapper if structuredContent is absent); do not mistake the MCP envelope
for an empty dataset. Follow ONLY returned next_cursor values; a numeric-looking
cursor is opaque, not permission to manufacture timestamps. Save qualified records
even when earlier history is unavailable. Search tools are optional for specific gaps:
search_flash has a 150-result cap and no pagination, search_news supports pagination;
keyword results cannot establish exhaustive coverage.

Store JSON arrays in data/raw_news/jin10/flash_yyyymmdd.json and news_yyyymmdd.json,
using Beijing publication dates. Fetch article details with get_news; preserve returned
content without summaries or invented text. Merge with existing valid records, deduplicate
by stable source identity and revision/content hash, and preserve existing revisions.
Do not overwrite unrelated daily files or recollect the January historical range.

Directory layout: the Jin10 root contains ONLY these daily flash/news JSON arrays
and the source_data/ subdirectory. Save raw MCP pages, article-detail responses,
pending material, checkpoints, coverage/results, audit reports and backups under
data/raw_news/jin10/source_data/. Existing auxiliary files have been moved there
without changing their names; the repair backup remains a subdirectory inside it.
Resolve report_prefix and all checkpoint/coverage/result filenames relative to
report_dir (source_data), not output_dir. Read previous reports from source_data.

Read schemas/raw_news.schema.json, common.schema.json, source and vocabulary registries.
Use tools/jin10_record_checks.py normalize/check helpers. Use deterministic code for
UTC -> ZoneInfo('America/New_York') and ZoneInfo('Asia/Shanghai'); never merely append
-04:00 to UTC clock digits. Compute SHA-256 from the exact final UTF-8 field named in basis.
Validate every record with BOTH SchemaSuite.validate and SchemaSuite.semantic.
JSON parsing alone is not validation. Only mark validation passed after actual execution.

Use market='cn'. market_day_labels describes publication date, not investment window.
Verify a real calendar for the relevant dates; do not label every date trading_day or
use collection-rule version as calendar version. If required provenance/calendar data
cannot be established, retain MCP observations in a separately marked pending artifact
and report the precise blocker, without inventing schema values. Access does not itself
establish a full-text retention license; use truthful full_text_status/retention_basis.

Publication timestamps come from the source. Record actual retrieval/receipt/write times
during this run, never fabricated constants. For source-version provenance that establishes
public availability, known_from may be publication time; otherwise explicitly record uncertainty
outside raw records. available_at must be >= retrieved_at_utc and <= recorded_at.
Do not backdate retrieval to publication. Keep original source timestamp string.

After each random batch of 7–10 saved items actually wait random 5–10 seconds to rate limit.
Persist checkpoints each batch. Stop on access challenges; no concealment or bypass.

Gap handling (2026-10-26 audit): do not treat a prior status='complete' or the
maximum saved publication timestamp as proof that the full interval was captured.
Compare the requested start, actual oldest observation, returned has_more and
persisted formal records. Keep historical gaps outstanding across later rounds;
reaching today's head does not repair an earlier interval. If history terminates
before the start, report partial_to_requested_start even if all accessible items
have been saved. An observed head earlier than the cutoff is a source boundary,
not by itself proof that news is missing.

An empty get_news content is not proof of deletion or unavailability. First check
archived detail responses in source_data; successful bodies may already exist.
Verify source ID, title and original publication timestamp before local recovery.
If still empty, inspect the public original webpage when browser access is
available. Some articles consist entirely of an infographic: preserve its original
image and provenance under source_data, and clearly distinguish image text
transcription from source plain text and from any inferred chart data. Do not
bypass login, membership or other access restrictions. If a webpage cannot be
read, retain the item in the unresolved ledger with the actual reason.

The 2026-10-26 recovery appended new records with supersedes_record_id while
preserving earlier metadata-only observations. For pending counts and current
views, exclude superseded records; do not downgrade a recovered current version
because an older observation still lacks a body. Preserve publication timestamps
and record actual new retrieval/availability times rather than backdating a
recovered body. Source identity deduplication must recognize full URL and bare ID
representations of the same source item.

Chrome pilot on 2026-10-26: the user's ordinary account has no VIP access to the
date picker. Do not use or attempt to bypass that control. Ordinary load-more
worked for several recent pages, but its historical limit was not established.
The site's ordinary search UI successfully found and opened public article
231619, published 2026-10-05 07:00:00, far beyond the MCP recent window. A targeted
keyword/date-string search is a valid discovery fallback; publication must be
verified on the returned result and detail page. Keyword search is not an
exhaustive day listing. Creating a day file containing one recovered article must
not mark the whole day or historical interval complete. Keep the remaining
temporal gap in the ledger.

Write separate _incremental_checkpoint.json, _incremental_coverage.json and
_incremental_result.json, with actual counts, verified saved time ranges, gaps, errors,
last successful cursor and validation results. Preserve prior historical reports.
Use each stream_start_inclusive from the current round configuration; if it is
absent, use that configuration's start_inclusive. Do not substitute a previous
process finish time for a publication boundary. Keep any earlier unresolved gaps
in a separate ledger even when this round starts later. If a stream cannot reach
its requested start, preserve all available valid records and report partial.
Distinguish complete_to_source_head from verified complete coverage of the fixed
interval, and require all accepted records to pass validation.

First report a brief start acknowledgment, then execute autonomously until complete,
partial with a concrete blocker, or blocked. Do not pause for the controller.
