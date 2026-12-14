"""Archive and validate the dated, named public constituent reports of SZSE and BSE."""
import argparse
import hashlib
import html
import io
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from zipfile import ZipFile

import openpyxl
import pandas as pd
import requests

from tools.info_scope_audit.provider_index import stock_symbol


DEFAULT_OUT = Path("data/info_scope_audit/20261125_exchange")
STOCK_DAYS = Path("data/info_factors/demo_20261026_20261125_boards_indices_v3/stock_days.parquet")
DAY = "2026-11-25"
CORE = ["899050", "899601", "399001", "399006", "399300", "399905", "399852", "399303", "399005",
        "399106", "399107", "399108", "399102", "399330", "399673", "399850", "399007",
        "399011", "399101", "399100"]
BSE_NAMES = {"899050": "北证50", "899601": "北证专精特新"}
SZSE = "https://www.szse.cn/api/report/ShowReport"
BSE = "https://www.bse.cn/neeqstock/list.do"
HK_VENUE_DOCUMENTS = {
    "980001": ("FORWARD_bay_method.pdf", "https://www.cnindex.com.cn/docs/gz_980001.pdf",
               "617264ee69a45c0334c2022a057ccaba1ba24eeb833417ad8fe7ad3bdcca4815"),
    "980023": ("VENUE_980023.html", "https://www.cnindex.com.cn/zh_information/notices_news/2019/201912/t20191231_15854.html?act_menu=2",
               "8215583c87b0ba9d327b759e76e29aab978df1c0a70abeb839d014b35c8e57a5"),
    "980068": ("VENUE_980068.pdf", "https://www.cnindex.com.cn/docs/gz_980068.pdf",
               "66c42e2b347c83546db21e01feb65a76a097320d2d98c5aa12222bd6a960ff12"),
}


def now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")


def digest(body):
    return hashlib.sha256(body).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


class Archive:
    def __init__(self, out, offline):
        self.out = out
        self.offline = offline
        self.raw = out / "official_raw"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "Mozilla/5.0"
        self.denied_hosts = set()

    def fetch(self, key, url, referer, params=None, data=None):
        file = self.raw / key
        sidecar = self.raw / (key + ".receipt.json")
        if sidecar.exists():
            receipt = json.loads(sidecar.read_text(encoding="utf-8"))
            body = file.read_bytes()
            if digest(body) != receipt["sha256"]:
                raise ValueError(f"Archived bytes do not match digest for {key}")
            return body, receipt
        if self.offline:
            raise ValueError(f"Missing frozen response {key}")
        host = url.split("/")[2]
        if host in self.denied_hosts:
            raise ValueError(f"Provider temporarily unavailable: {host}")
        method = "POST" if data else "GET"
        response = self.session.request(method, url, params=params, data=data,
                                        headers={"Referer": referer}, timeout=(12, 30))
        observed = now()
        if response.status_code in (403, 429, 503):
            self.denied_hosts.add(host)
        response.raise_for_status()
        body = response.content
        receipt = dict(method=method, url=response.url, form=data, observed_at=observed,
                       http_date=response.headers.get("Date"), sha256=digest(body),
                       raw_path=file.relative_to(self.out).as_posix(), size_bytes=len(body))
        file.write_bytes(body)
        write_json(sidecar, receipt)
        time.sleep(0.15)
        return body, receipt


def report_meta(code, name, rows, receipts):
    if not rows or len({r["security_code"] for r in rows}) != len(rows):
        raise ValueError("Expected positive count and unique security codes")
    if not all(r["security_name"] and re.fullmatch(r"\d{5,6}", r["security_code"]) for r in rows):
        raise ValueError("Invalid or missing security code/name")
    bse = code in BSE_NAMES
    # All responses are necessary for identity, timestamp and full named membership.
    bundle = {r["raw_path"]: r["sha256"] for r in receipts}
    hash_input = json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode()
    meta = dict(code=code, name=name, quote_market="144" if bse else "32",
                scope_type="official_index", effective_date=DAY, basis="exchange_report_exact_date",
                available_at=max(r["observed_at"] for r in receipts), record_count=len(rows),
                source="BSE" if bse else "SZSE", source_url=receipts[0]["url"],
                raw_path=json.dumps(list(bundle)), sha256=digest(hash_input),
                raw_hashes=json.dumps(bundle, sort_keys=True),
                index_level_count=sum(r["index_level_member"] is True for r in rows),
                unflagged_rows=sum(r["index_level_member"] is None for r in rows),
                stock_symbol_count=sum(bool(r["symbol"]) for r in rows))
    for row in rows:
        for field in ("code", "quote_market", "effective_date", "available_at", "source", "basis"):
            row[field] = meta[field]
    return meta, rows


def member(code, name, flag, level, venue=""):
    code = str(code).strip()
    symbol = stock_symbol(code, venue)
    return dict(security_code=code, security_name=str(name or "").strip(), symbol=symbol,
                calculation_flag=flag, index_level_member=level,
                security_market=symbol.split(".")[-1] if symbol else None)


def szse(archive, code, *, identity_name=None, expected_count=None):
    """An untitled report needs an independently identified name and full point-count control."""
    referer = "https://www.szse.cn/market/exponent/pandect/stock/"
    common = dict(CATALOGID="1747_zs", TABKEY="tab1", ZSDM=code)
    body, head = archive.fetch(f"SZSE_{code}.json", SZSE + "/data", referer,
                               params=dict(SHOWTYPE="JSON", **common))
    table = json.loads(body)[0]
    meta = table["metadata"]
    match = re.fullmatch(r"(\d+)\s+(?:(.+?)\s+)?(\d{4}-\d{2}-\d{2})", meta.get("subname", "").strip())
    if not match or match[1] != code or match[3] != DAY:
        raise ValueError(f"Unverified report identity or business date: {meta.get('subname')!r}")
    name = (match[2] or "").strip()
    if not name:
        if not identity_name or not expected_count or expected_count < 1:
            raise ValueError(f"Untitled SZSE report {code} needs an issuer identity and independent sample count")
        name = identity_name
    count = int(meta.get("recordcount", 0))
    if not count or not table["data"]:
        raise ValueError("No named constituents in this report")
    body, full = archive.fetch(f"SZSE_{code}.xlsx", SZSE, referer,
                               params=dict(SHOWTYPE="xlsx", **common))
    wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    sheet = wb.active
    sheet.reset_dimensions()
    values = iter(sheet.values)
    labels = [str(s or "").strip() for s in next(values)]
    idx, name, flag = [labels.index(meta["cols"][s]) for s in ("zqdm", "zqjc", "nrzsjs")]
    rows = []
    for row in values:
        if not row[idx]:
            continue
        raw_flag = str(row[flag]).strip()
        if raw_flag not in ("0", "1"):
            raise ValueError(f"Unknown calculation flag {raw_flag!r}")
        rows.append(member(row[idx], row[name], raw_flag, raw_flag == "1"))
    wb.close()
    def name_key(value):
        return "".join(html.unescape(str(value)).split())

    first = [(str(d["zqdm"]).strip(), name_key(d["zqjc"]), str(d["nrzsjs"])) for d in table["data"]]
    if len(rows) != count or first != [(r["security_code"], name_key(r["security_name"]),
                                        r["calculation_flag"]) for r in rows[:len(first)]]:
        raise ValueError("Named spreadsheet differs from dated JSON report metadata or first page")
    fixed_size = {"399300": 300, "399905": 500, "399852": 1000,
                  "399001": 500, "399006": 100, "399673": 50, "399330": 100, "399303": 2000}
    for control in (fixed_size.get(code), expected_count):
        if control is not None and sum(r["index_level_member"] for r in rows) != control:
            raise ValueError(f"Report has {count} rows without the full {control} point-calculation sample")
    return report_meta(code, name, rows, [head, full])


def bse(archive, code):
    referer = ("https://www.bse.cn/market_data/bse_indices/bse_bz50/detail.html?flag=bse_bz50_company_list"
               if code == "899050" else "https://www.bse.cn/market_data/bse_indices/bse_zjtx.html")
    rows, receipts = [], []
    page, pages, total = 0, 1, None
    while page < pages:
        body, receipt = archive.fetch(f"BSE_{code}_page{page}.jsonp", BSE, referer,
                                     data=dict(page=page, pageSize=30, typeCode=code))
        env = re.fullmatch(r"\s*[\w.$]+\((.*)\);?\s*", body.decode("utf-8-sig"), re.S)
        if not env:
            raise ValueError("Invalid BSE report envelope")
        table = json.loads(env[1])[0]
        expected_tail = f"/{code}_{DAY.replace('-', '')}_cn.xlsx"
        if not (table.get("result") and table.get("updateDate") == DAY
                and table.get("downloadUrlCn", "").endswith(expected_tail)):
            raise ValueError("BSE report lacks matching business date or code in published file")
        data = table["data"]
        count, number = int(data["totalElements"]), int(data["totalPages"])
        if (data["number"] != page or not count or not (1 <= number <= 100)
                or len(data["content"]) != data["numberOfElements"]
                or (page and (total != count or pages != number))):
            raise ValueError("Inconsistent BSE pagination or counts")
        total, pages = count, number
        rows.extend(member(r["stockCode"], r["stockNameCn"], None, True, "北京证券交易所")
                    for r in data["content"])
        receipts.append(receipt)
        page += 1
    if len(rows) != total:
        raise ValueError("Incomplete BSE result")
    return report_meta(code, BSE_NAMES[code], rows, receipts)


def publish(out, catalogs, members, prefix="official"):
    for filename, rows in ((prefix + "_members.parquet", members), (prefix + "_catalog.parquet", catalogs)):
        tmp = out / (filename + ".part")
        pd.DataFrame(rows).to_parquet(tmp, index=False)
        os.replace(tmp, out / filename)


def exchange_codes(out):
    catalog = pd.read_parquet(out / "universe_catalog.parquet")
    # Raw reports may include B shares or other classes. The A-stock projection is separate.
    sz = catalog[catalog.quote_market.eq("32") & catalog.external_code.str.fullmatch(r"399\d{3}")]
    return list(dict.fromkeys(CORE + sorted(sz.external_code)))


def source_checks(out):
    """Describe business dates and empty reports that cannot prove membership on DAY."""
    raw = out / "official_raw"
    checks = []
    for path in sorted(raw.glob("*.receipt.json")):
        receipt = json.loads(path.read_bytes())
        source_file = out / receipt["raw_path"]
        if source_file.name.startswith("CNI_"):
            content = source_file.read_bytes()
            if digest(content) != receipt["sha256"]:
                raise ValueError(f"Changed archived source {source_file}")
            if "_adjustment." in source_file.name:
                if not content.startswith(b"PK"):
                    checks.append(dict(raw_path=receipt["raw_path"], source_url=receipt["url"],
                                       available_at=receipt["observed_at"], sha256=receipt["sha256"],
                                       issue="adjustment_workbook_unavailable"))
                continue
            table = pd.read_excel(io.BytesIO(content), dtype=str)
            dates = table["日期"].value_counts(dropna=False).to_dict()
            checks.append(dict(raw_path=receipt["raw_path"], source_url=receipt["url"],
                               available_at=receipt["observed_at"], sha256=receipt["sha256"],
                               date_counts=dates, rows=len(table),
                               issue="empty_report" if not len(table) else "source_dates_precede_target"
                               if all(str(d) < DAY for d in dates) else "inspect_dates"))
        elif source_file.name.startswith("SZSE_") and source_file.suffix == ".json":
            report = json.loads(source_file.read_bytes())[0]
            if report["metadata"]["recordcount"] == 0 or not report["data"]:
                checks.append(dict(raw_path=receipt["raw_path"], source_url=receipt["url"],
                                   available_at=receipt["observed_at"], sha256=receipt["sha256"],
                                   rows=0, issue="no_named_rows", report_title=report["metadata"]["subname"]))
        elif source_file.name.startswith("CNIPage_"):
            content = json.loads(source_file.read_bytes()).get("data") or {}
            dates = sorted({r.get("dateStr") for r in content.get("rows") or []})
            checks.append(dict(raw_path=receipt["raw_path"], source_url=receipt["url"],
                               available_at=receipt["observed_at"], sha256=receipt["sha256"],
                               issue="published_page_returned_prior_date" if dates else "empty_page",
                               page_dates=dates))
        elif source_file.name == "BSE_index_menu.html":
            content = source_file.read_bytes()
            links = re.findall(r'<li\s+dnode="\d+">\s*<span><a href="(/market_data/bse_indices/[^"]+)" title="([^"]+)"',
                               content.decode("utf-8"))
            checks.append(dict(raw_path=receipt["raw_path"], source_url=receipt["url"],
                               available_at=receipt["observed_at"], sha256=digest(content),
                               issue="no_identified_beijing_composite_in_observed_index_menu",
                               menu=[{"path": url, "name": name} for url, name in dict.fromkeys(links)]))
    write_json(out / "official_source_checks.json", checks)


def current_cni_period(body, code):
    """Select the latest *whole* revision whose declared closed interval includes DAY."""
    if not body.startswith(b"PK"):
        raise ValueError("No adjustment workbook")
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    header = ["开始日期", "结束日期", "样本代码", "样本简称", "所属行业", "调整类型"]
    latest, end_day, rows, excluded = "", "", [], []
    with ZipFile(io.BytesIO(body)) as book:
        sheets = ET.fromstring(book.read("xl/workbook.xml")).findall(f".//{ns}sheet")
        if len(sheets) != 1 or sheets[0].get("name") != code + "_sym":
            raise ValueError("Adjustment sheet identifier differs from requested index")
        with book.open("xl/worksheets/sheet1.xml") as stream:
            for _, node in ET.iterparse(stream, events=("end",)):
                if node.tag != ns + "row":
                    continue
                # The official export uses inline strings. Validate actual field order and schema.
                fields = {re.match(r"[A-Z]+", cell.attrib["r"])[0]: "".join(cell.itertext()).strip()
                          for cell in node if cell.attrib.get("t") == "inlineStr"}
                if node.attrib["r"] == "1":
                    if [fields.get(c) for c in "ABCDEF"] != header:
                        raise ValueError("Unexpected CNI adjustment header")
                else:
                    start, end = fields.get("A", ""), fields.get("B", "")
                    if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", start) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", end)):
                        raise ValueError("Missing CNI effective period")
                    if start <= DAY <= end and start >= latest:
                        if start > latest:
                            latest, end_day, rows, excluded = start, end, [], []
                        if end_day != end:
                            raise ValueError("Competing period ends for same revision")
                        typ = fields.get("F")
                        if typ in {"OLD", "+"}:
                            r = member(fields["C"], fields["D"], None, True)
                            r.update(effective_from=start, effective_through=end, adjustment_type=typ)
                            rows.append(r)
                        elif typ in {"-", "备选"}:
                            excluded.append(typ)
                        else:
                            raise ValueError(f"Unknown adjustment marker {typ!r}")
                node.clear()
    if not rows:
        raise ValueError("No complete declared period covering target date")
    return latest, end_day, rows, excluded


def qualify_hk_venues(archive, meta, rows):
    """Qualify original five-digit security codes for the three documented HK universes."""
    code = meta["code"]
    if code not in HK_VENUE_DOCUMENTS:
        return
    key, url, pinned = HK_VENUE_DOCUMENTS[code]
    _, receipt = archive.fetch(key, url, "https://www.cnindex.com.cn/")
    if receipt["sha256"] != pinned or receipt["url"] != url:
        raise ValueError(f"Venue document identity or contents changed for {code}")
    hashes = json.loads(meta["raw_hashes"])
    hashes[receipt["raw_path"]] = pinned
    available_at = max(meta["available_at"], receipt["observed_at"])
    for row in rows:
        row["available_at"] = available_at
        raw = row["security_code"]
        if not re.fullmatch(r"\d{5}", raw):
            continue
        symbol = raw + ".HK"
        if pd.notna(row["symbol"]) and row["symbol"] != symbol:
            raise ValueError(f"Conflicting security venue for {code} constituent {raw}")
        if row["active_A_point_member"] or pd.notna(row["active_A_stock_id"]):
            raise ValueError(f"Foreign security marked as domestic in {code}")
        row.update(symbol=symbol, security_market="HK", venue_evidence_raw=receipt["raw_path"])
    meta.update(available_at=available_at, raw_path=json.dumps(list(hashes)),
                raw_hashes=json.dumps(hashes, sort_keys=True),
                sha256=digest(json.dumps(hashes, sort_keys=True, ensure_ascii=False).encode()),
                stock_symbol_count=sum(pd.notna(r["symbol"]) for r in rows),
                venue_evidence_url=url, venue_evidence_raw=receipt["raw_path"],
                venue_evidence_sha256=pinned, venue_observed_at=receipt["observed_at"])


def project_cached_hk(out):
    """Reproject the frozen interval tables without reacquiring or recompiling other indices."""
    cat = pd.read_parquet(out / "official_interval_catalog.parquet").to_dict("records")
    members = pd.read_parquet(out / "official_interval_members.parquet").to_dict("records")
    archive = Archive(out, True)
    groups = {code: [r for r in members if r["code"] == code] for code in HK_VENUE_DOCUMENTS}

    def a_edges():
        return sorted((r["code"], r["symbol"], r["active_A_stock_id"]) for r in members if r["eligible_A_point_member"])

    original = a_edges()
    controls = {}
    for meta in cat:
        code = meta["code"]
        if code not in groups:
            continue
        rows = groups[code]
        if not rows:
            raise ValueError("Missing frozen constituent file for " + code)
        qualify_hk_venues(archive, meta, rows)
        controls[code] = dict(qualified=sum(r["security_market"] == "HK" for r in rows),
                              active_A_points=meta["active_A_point_count"],
                              available_at=meta["available_at"], venue_document=meta["venue_evidence_raw"])
    expected = {"980001": 17, "980023": 16, "980068": 23}
    if original != a_edges() or {k: r["qualified"] for k, r in controls.items()} != expected:
        raise ValueError("Frozen HK projection differs from audited counts or alters A-share membership")
    publish(out, cat, members, "official_interval")
    write_json(out / "official_hk_venue_check.json",
               dict(indices=controls, eligible_A_edges=len(original),
                    eligible_A_edges_sha256=digest(json.dumps(original).encode()), eligible_A_edges_unchanged=True))


def cni_intervals(out, offline, requested):
    base = out.parent / "20261125"
    prev = pd.read_parquet(base / "provider_index_catalog.parquet")
    prev = prev[prev.provider_status.eq("complete") & prev.provider_url.str.startswith("https://www.cnindex.com.cn/", na=False)]
    lookup = {r.code: r for r in prev.itertuples()}
    scope = pd.read_parquet(out / "universe_catalog.parquet")
    scope = {r.external_code: r for r in scope[scope.quote_market.eq("32")].itertuples()}
    receipts = {}
    for path in (base / "provider_raw").glob("*.json"):
        stamp = json.loads(path.read_bytes())
        if stamp.get("provider_url", "").startswith("https://www.cnindex.com.cn/") and stamp["status"] == "downloaded":
            receipts[stamp["provider_url"]] = stamp
    stocks = pd.read_parquet(STOCK_DAYS, columns=["day", "symbol", "stock_id"], filters=[("day", "=", DAY)])
    ids = dict(zip(stocks.symbol, stocks.stock_id))
    archive = Archive(out, offline)
    metas, members, issues = [], [], []
    for code in requested:
        try:
            prior = lookup[code]
            source = receipts[prior.provider_url]
            file = base / "provider_raw" / source["path"]
            if digest(file.read_bytes()) != source["sha256"]:
                raise ValueError("Independent comparison file digest changed")
            url = "https://www.cnindex.com.cn/sample-detail/download-adjustment"
            body, receipt = archive.fetch(f"CNI_{code}_adjustment.xls", url, "https://www.cnindex.com.cn/",
                                          params={"indexcode": code})
            start, end, rows, excluded = current_cni_period(body, code)
            weight_book = pd.ExcelFile(file, engine="xlrd")
            if len(weight_book.sheet_names) != 1 or not weight_book.sheet_names[0].startswith(code + "_cons_"):
                raise ValueError("Comparison workbook belongs to a different index")
            prior_rows = pd.read_excel(weight_book, dtype=str)
            dates = set(prior_rows["日期"].astype(str))
            keys = set(prior_rows["样本代码"].astype(str))
            if (len(dates) != 1 or not start <= next(iter(dates)) <= DAY
                    or len(keys) != len(prior_rows) or keys != {r["security_code"] for r in rows}):
                raise ValueError("Official period differs from the full independent constituent list within the same period")
            control = dict(raw_path=Path(os.path.relpath(file, out)).as_posix(), observed_at=source["observed_at"],
                           sha256=source["sha256"], url=source["provider_url"])
            meta, rows = report_meta(code, scope[code].name, rows, [receipt, control])
            meta.update(source="CNI", basis="publisher_effective_membership_interval", date_evidence="declared_start_end",
                        effective_from=start, effective_through=end, control_observation_date=next(iter(dates)),
                        excluded_removed=excluded.count("-"), excluded_reserves=excluded.count("备选"),
                        native_asset_status=scope[code].asset_status,
                        eligible_for_A_scope=not scope[code].exclude_from_a_share_fanout)
            for r in rows:
                r.update(source=meta["source"], basis=meta["basis"], active_A_stock_id=ids.get(r["symbol"]))
                r["active_A_point_member"] = r["active_A_stock_id"] is not None
                r["eligible_A_point_member"] = meta["eligible_for_A_scope"] and r["active_A_point_member"]
            meta["active_A_count"] = meta["active_A_point_count"] = sum(r["active_A_point_member"] for r in rows)
            qualify_hk_venues(archive, meta, rows)
        except (KeyError, ValueError, IndexError, OSError, requests.RequestException) as exc:
            issues.append(dict(code=code, issue=str(exc)))
            print("CNI unresolved", code, str(exc), flush=True)
            continue
        metas.append(meta)
        members.extend(rows)
        print("CNI", code, len(rows), start, end, flush=True)
        if len(metas) == 1 or len(metas) % 20 == 0:
            publish(out, metas, members, "official_interval")
    if metas:
        publish(out, metas, members, "official_interval")
    write_json(out / "official_interval_summary.json",
               dict(requested=requested, business_date=DAY, indices=len(metas), rows=len(members),
                    completed_at=now(), issues=issues,
                    rule="Latest complete effective revision covering date; OLD and + retained; - and reserves excluded. Independent complete official workbook must agree on every security code within the same period."))


def cni_gap_codes(out):
    prior = pd.read_parquet(out.parent / "20261125" / "provider_index_catalog.parquet")
    eligible_codes = set(prior.loc[prior.provider_status.eq("complete")
                                   & prior.provider_url.str.startswith("https://www.cnindex.com.cn/", na=False), "code"])
    scopes = pd.read_parquet(out / "universe_catalog.parquet")
    scopes = scopes.loc[scopes.quote_market.eq("32") & ~scopes.exclude_from_a_share_fanout]
    evidenced = set(pd.read_parquet(out / "official_catalog.parquet", columns=["code"]).code)
    remaining = (set(scopes.external_code) & eligible_codes) - evidenced
    extended = sorted(c for c in remaining if not c.startswith("399"))
    return list(dict.fromkeys(["399303", "399001"] + extended + sorted(remaining)))


def verify(out):
    summaries = {}
    security_sets = {}
    for prefix in ("official", "official_interval"):
        scopes = pd.read_parquet(out / (prefix + "_catalog.parquet"))
        members = pd.read_parquet(out / (prefix + "_members.parquet"))
        if scopes.duplicated(["quote_market", "code"]).any() or members.duplicated(["quote_market", "code", "security_code"]).any():
            raise ValueError(f"Duplicate published identity in {prefix}")
        if not scopes.effective_date.eq(DAY).all() or not members.effective_date.eq(DAY).all():
            raise ValueError("Unexpected effective day")
        sets = {}
        for record in scopes.itertuples():
            rows = members[members.code.eq(record.code)]
            if (len(rows) != record.record_count or not rows.available_at.eq(record.available_at).all()
                    or record.active_A_count != rows.active_A_stock_id.notna().sum()
                    or record.active_A_point_count != rows.active_A_point_member.sum()
                    or rows.eligible_A_point_member.sum() != (record.active_A_point_count if record.eligible_for_A_scope else 0)):
                raise ValueError("Published membership rows differ from summary " + record.code)
            hashes = json.loads(record.raw_hashes)
            if (digest(json.dumps(hashes, sort_keys=True, ensure_ascii=False).encode()) != record.sha256
                    or any(digest((out / file).read_bytes()) != sha for file, sha in hashes.items())):
                raise ValueError("Publication source digest mismatch for " + record.code)
            if prefix == "official_interval":
                if not record.effective_from <= DAY <= record.effective_through or set(rows.adjustment_type) - {"OLD", "+"}:
                    raise ValueError("Invalid interval or reserve admission " + record.code)
                if record.code in HK_VENUE_DOCUMENTS:
                    hk = rows[rows.security_code.str.fullmatch(r"\d{5}")]
                    file, url, sha = HK_VENUE_DOCUMENTS[record.code]
                    if (not hk.symbol.eq(hk.security_code + ".HK").all() or not hk.security_market.eq("HK").all()
                            or hk.eligible_A_point_member.any() or hk.active_A_stock_id.notna().any()
                            or not hk.venue_evidence_raw.eq("official_raw/" + file).all()
                            or record.venue_evidence_url != url or hashes.get(record.venue_evidence_raw) != sha
                            or record.venue_observed_at > record.available_at):
                        raise ValueError("Unverified HK identity or timing " + record.code)
            sets[record.code] = set(rows.security_code)
        security_sets[prefix] = sets
        summaries[prefix] = dict(scopes=len(scopes), named_rows=len(members), eligible_A_edges=int(members.eligible_A_point_member.sum()),
                                 available_from=min(scopes.available_at), available_through=max(scopes.available_at))
    cross = set.intersection(*(set(s) for s in security_sets.values()))
    for code in cross:
        if security_sets["official"][code] != security_sets["official_interval"][code]:
            raise ValueError("Direct-report and interval sets disagree for " + code)
    output = dict(valid=True, business_date=DAY, verified_at=now(), method_counts=summaries,
                  independently_matching_codes=sorted(cross),
                  unique_scopes=len(set.union(*(set(s) for s in security_sets.values()))))
    write_json(out / "official_validation.json", output)
    print(json.dumps(output, ensure_ascii=False), flush=True)


def build(out, codes, offline):
    archive = Archive(out, offline)
    universe = pd.read_parquet(STOCK_DAYS, columns=["day", "symbol", "stock_id"],
                               filters=[("day", "=", DAY)])
    if universe.empty or universe.symbol.duplicated().any():
        raise ValueError("Missing or ambiguous A-stock universe")
    active_ids = dict(zip(universe.symbol, universe.stock_id))
    scope_catalog = pd.read_parquet(out / "universe_catalog.parquet")
    scope_lookup = {(r.quote_market, r.external_code): r for r in scope_catalog.itertuples()}
    catalogs, members, issues = [], [], []
    for code in dict.fromkeys(codes):
        try:
            meta, rows = bse(archive, code) if code in BSE_NAMES else szse(archive, code)
        except (KeyError, ValueError, IndexError, OSError, requests.RequestException) as exc:
            issues.append({"code": code, "issue": f"{type(exc).__name__}: {exc}"})
            print("unresolved", code, str(exc), flush=True)
            continue
        scope = scope_lookup.get((meta["quote_market"], code))
        eligible = scope is not None and not scope.exclude_from_a_share_fanout
        meta["native_asset_status"] = scope.asset_status if scope is not None else None
        meta["eligible_for_A_scope"] = eligible
        for row in rows:
            row["active_A_stock_id"] = active_ids.get(row["symbol"])
            row["active_A_point_member"] = row["active_A_stock_id"] is not None and row["index_level_member"] is True
            row["eligible_A_point_member"] = eligible and row["active_A_point_member"]
        meta["active_A_count"] = sum(r["active_A_stock_id"] is not None for r in rows)
        meta["active_A_point_count"] = sum(r["active_A_point_member"] for r in rows)
        catalogs.append(meta)
        members.extend(rows)
        print(code, meta["name"], meta["record_count"], meta["available_at"], flush=True)
        if len(catalogs) % 25 == 0:
            publish(out, catalogs, members)
    if not members:
        raise ValueError(f"No verified reports: {issues}")
    publish(out, catalogs, members)
    summary = dict(business_date=DAY, completed_at=now(), requested=list(dict.fromkeys(codes)),
                   verified_indices=len(catalogs), named_membership_rows=len(members),
                   issues=issues, index_level_flag="SZSE 1 participates in index-level calculation; 0 is only included in trading statistics. BSE publishes a constituent list.",
                   available_at_rule="Latest local receipt required to validate the complete named report.",
                   hash_rule="SHA256 of UTF-8 JSON mapping raw file paths to SHA256, sorted keys, default separators.",
                   A_universe=dict(file=str(STOCK_DAYS), business_date=DAY, stocks=len(active_ids),
                                   sha256=digest(STOCK_DAYS.read_bytes())),
                   prior_day_policy="Only the specified exchange report business date is admissible.")
    write_json(out / "official_summary.json", summary)
    source_checks(out)
    return catalogs, members


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--codes", nargs="+", default=CORE)
    parser.add_argument("--all-szse", action="store_true", help="Check every 399 code in the frozen Shenzhen quote directory")
    parser.add_argument("--cni-intervals", action="store_true", help="Verify official dated membership periods for --codes")
    parser.add_argument("--all-cni-gaps", action="store_true", help="Verify periods for remaining Shenzhen scopes with an independent named CNI file")
    parser.add_argument("--verify", action="store_true", help="Validate both official exports and all source digests offline")
    parser.add_argument("--project-cached-hk", action="store_true", help="Qualify venues for the three frozen CNI mixed-market indices offline")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.project_cached_hk:
        project_cached_hk(args.out)
        verify(args.out)
    elif args.verify:
        verify(args.out)
    elif args.cni_intervals or args.all_cni_gaps:
        cni_intervals(args.out, args.offline, cni_gap_codes(args.out) if args.all_cni_gaps else args.codes)
    else:
        build(args.out, exchange_codes(args.out) if args.all_szse else args.codes, args.offline)
