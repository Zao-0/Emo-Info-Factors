# CLS historical API feasibility — 2026-09-15

## Result

The document proposes a plausible diagnostic sequence, but the live endpoint and
signature have NOT been verified in this environment. No historical CLS records were
downloaded by this probe. Browser transport failure and asset download timeout prevented
obtaining an actual Load more request. These failures do not establish a server history limit.

Observed HTML: https://www.cls.cn/telegraph returned 200. Its script references include:

- https://wwwjs.cls.cn/_next/static/chunks/pages/telegraph-d2744d3564341846.js
- https://wwwjs.cls.cn/_next/static/chunks/pages/_app-f9e2dc83ea0bd65b.js

The first script request timed out; the second was not reached. No JavaScript was
executed or signature inferred from these filenames. `/v1/roll/get_roll_list` and the
SHA1/MD5 combination remain candidates supplied by the guide, not captured requests.

## Implemented

`tools/cls_probe.py` supports a real observed GET URL supplied as a JSON sample:

1. Check exact CLS endpoint and query parameter shape; reject unreviewed parameters.
2. Compare the observed sign against sorted plain/URL-encoded query and SHA1 hex/raw
   digest variants followed by MD5. Multiple matching modes are reported, not hidden.
3. After matching, optionally request one page or up to 20 pages; use only numeric
   last_time derived from actually returned ctime after observing a Load more sample.
4. Preserve raw response pages under `data/cls_probe/<run>/`, update checkpoints only
   after saving, deduplicate observed IDs, check monotonic pagination, and report errors.
5. Wait 5–10 seconds between pages; stop on non-200 responses and business/schema errors.
   No cookies or authorization headers are imported, no browser impersonation, no retries
   against access challenges. Default request count is one page.

Commands after providing a sanitized real request sample:

```powershell
python tools/cls_probe.py --sample cls_request_sample.json --verify-only
python tools/cls_probe.py --sample cls_request_sample.json --pages 1
python tools/cls_probe.py --sample cls_request_sample.json --pages 10
```

Sample format is `{ "method": "GET", "url": "<actual complete request URL>" }`.
Do not include Cookie or Authorization headers. Do not invent sample sign/params.
Four offline unit tests passed. Synthetic-signature tests verify local code behavior
only; they do not prove compatibility with CLS.

## Guide adjustments

- Existing `data/raw_news/cls/tele_yyyymmdd.json` and frozen raw-news schema remain the
  accepted output contract. Source response pages belong in a separate diagnostic/raw
  layer; the guide's alternative normalized field list is not a schema replacement.
- Unix ctime represents an instant; convert from UTC to Asia/Shanghai for display and
  daily partitioning. Do not reinterpret the epoch as a local naive timestamp.
- Do not assume last_time=oldest-1: it could skip items sharing the boundary second.
  Repeated boundaries should be diagnosed, not silently jumped over.
- Do not infer total historical coverage from a few pages or replace missing timestamps
  with guessed values. Source rights, publication-version provenance and a verified
  trading calendar are needed before accepting normalized records.
- The document's one-year range and background scheduled archiver have not been launched.
  Full backfill and normalized conversion are deferred until real-request/signature and
  bounded-pagination validation succeed.

## Next required evidence

On a working browser open CLS telegraph, DevTools Network -> Fetch/XHR, click Load more,
and provide the complete request URL (including sign and paging parameters) and a
sanitized response sample. This will allow the implemented verifier to run without
guessing parameters. Current blocker: obtaining this live request, not Python dependencies.
