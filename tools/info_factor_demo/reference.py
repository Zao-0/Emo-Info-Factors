"""Frozen reference inputs for the stock-day demo. Interval ends are exclusive."""
from __future__ import annotations

import importlib.util
import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import cached_property, lru_cache
from pathlib import Path
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from workspace_paths import PROJECT_ROOT
from tools.reference_data.core import build_reference_tables

CN = timezone(timedelta(hours=8))
LEVELS = ("industry_l1", "industry_l2", "industry_l3")
BOARD_TYPES = {"概念": "board", "地域": "region", "行业": "ths_industry", "风格": "style", "指数": "index"}
LAST_TRADE_NOTICE = "https://static.cninfo.com.cn/finalpage/2026-10-28/1225629444.PDF"
DECISION_NOTICE = "https://www.szse.cn/disclosure/notice/t20260922_622981.html"
CUIHUA_NOTICE = "https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-11-13/f0878011-459d-4e1b-88c4-4f50876ae48f.PDF"
BROKER_ETF_TERMS = "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-18/512570_20261118_X107.pdf"
BROKER_ETF_OBSERVED = "2026-11-25T14:31:26+08:00"
FIELDS = ("scope_type scope_id scope_name stock_id symbol valid_from valid_to observed_at "
          "available_at snapshot_date source basis coverage source_family source_version catalogue_key valid_to_known_at source_effective_day").split()
MEMBER_SCHEMA = pa.schema([(key, pa.string()) for key in FIELDS] + [("weight", pa.float64())])
CLIENT_COMPLETE = {"源快照完整", "客户端版本内成员已取齐", "客户端快照逐项核对"}


def _next(day):
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


@lru_cache(maxsize=8192)
def _time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _in(row, day):
    return row["valid_from"] <= day and (not row["valid_to"] or day < row["valid_to"])


def _client_identity(item, filename):
    key = item["项目键"]
    if item["类别"] == "指数":
        internal = re.search(r"内部键\s+([0-9a-fA-F]+)", item["说明"])
        code = internal.group(1) if internal else key.split("/",1)[1]
        return f"指数/THS_CLIENT:{filename}:{code}"
    return key


def latest_client(rows, day, cutoff=None):
    candidates = [r for r in rows if r["basis"] == "client_complete_until_replaced" and
                  r["valid_from"] <= day and (cutoff is None or _time(r["available_at"]) < cutoff)]
    return max(candidates, key=lambda r:(r["valid_from"], _time(r["available_at"])), default=None)


class Reference:
    def __init__(self, start, end, root, *, include_etfs=True):
        self.root = Path(root)
        self.include_etfs = include_etfs
        self.start, self.end = date.fromisoformat(start).isoformat(), date.fromisoformat(end).isoformat()
        if start > end:
            raise ValueError("start exceeds end")
        base = self.root / "data/scope_mapping/reference"
        self.revision = json.loads((base / "CURRENT.json").read_text())["revision"]
        self.tables = base / "releases" / self.revision
        self.calendar = self.root / "data/cnequity_refresh_20261116/usable/trading_calendar.parquet"
        calendar_rows = pq.read_table(self.calendar).to_pylist()
        calendar_dates = {r["trade_date"].isoformat() for r in calendar_rows}
        if start not in calendar_dates or end not in calendar_dates:
            raise ValueError("Requested dates fall outside the frozen calendar")
        self.days = [r["trade_date"].isoformat() for r in calendar_rows
                     if r["is_trading"] and start <= r["trade_date"].isoformat() <= end]
        self.days.sort()
        self.stocks = pq.read_table(self.tables / "stocks.parquet").to_pylist()
        frozen_ids = {r["symbol"] for r in self.stocks}
        self.listing_overlay = json.loads(Path(__file__).with_name("listings_20261125.json").read_text(encoding="utf-8"))
        additions = [dict(r, symbol_valid_from=r["list_date"], name_valid_from=r["list_date"])
                     for r in self.listing_overlay["listings"] if r["symbol"] not in frozen_ids and r["list_date"] <= end]
        added = build_reference_tables(additions, [], observed_at=self.listing_overlay["observed_at"])["stocks"]
        updates = {r["symbol"]:r for r in pq.read_table(self.calendar.with_name("instruments.parquet")).to_pylist()}
        for r in self.stocks:
            up = updates[r["symbol"]]
            if up["delist_date"] and str(up["delist_date"]) != r["delist_date"]:
                r.update(delist_date=str(up["delist_date"]), delist_source="data/cnequity_refresh_20261116/usable/instruments.parquet",
                         delist_available_at=up["available_at"].isoformat())
        self.stocks.extend(added)
        self.by_symbol = {r["symbol"]: r["stock_id"] for r in self.stocks}
        if len(self.by_symbol) != len(self.stocks):
            raise ValueError("Unresolved code reuse in this reference")
        order = pq.read_table(self.tables / "stock_index_crosswalk.parquet").to_pylist()
        self.order = {r["stock_id"]: r["permanent_row_index"] for r in order}
        next_order = max(self.order.values()) + 1
        for i, r in enumerate(sorted(added, key=lambda r:(r["list_date"], r["symbol"]))):
            if r["stock_id"] in self.order:
                raise ValueError("New listing collides with an existing stock identity")
            self.order[r["stock_id"]] = next_order + i
        self.stocks.sort(key=lambda r: self.order[r["stock_id"]])
        self.history = [r for r in pq.read_table(self.tables / "stock_industry_history.parquet").to_pylist()
                        if r["valid_from"] <= end and (not r["valid_to"] or r["valid_to"] > start)]
        self.names = {r["industry_id"]: r["industry_name"] for r in
                      pq.read_table(self.tables / "industry_hierarchy.parquet").to_pylist() if r["industry_name"]}

    @lru_cache(maxsize=32)
    def stock_days(self, day):
        if day not in self.days:
            return []
        cutoff = _time(day + "T12:00:00+08:00")
        groups = {}
        for r in self.history:
            if _in(r, day):
                k = (r["stock_id"], r["industry_level"])
                known = _time(r["available_at"]) < cutoff
                priority = (known, r["snapshot_date"] or "", r["assignment_quality"] == "current_snapshot",
                            _time(r["available_at"]))
                if k not in groups or priority > groups[k][0]:
                    groups[k] = priority, r
        result = []
        seen = set()
        for stock in self.stocks:
            if stock["list_date"] > day or (stock["delist_date"] and stock["delist_date"] < day):
                continue
            sid = stock["stock_id"]
            if sid in seen:
                raise ValueError(f"Duplicate active ticker for {sid} on {day}")
            seen.add(sid)
            row = {"day": day, "stock_id": sid, "symbol": stock["symbol"], "stock_name": stock["stock_name"],
                   "permanent_row_index": self.order[sid], "stock_available_at": stock["available_at"]}
            clocks = []
            for level in LEVELS:
                pair = groups.get((sid, level))
                row[level + "_id"] = pair[1]["industry_id"] if pair else None
                if pair:
                    clocks.append(pair[1]["available_at"])
            row["industry_available_at"] = max(clocks, key=_time) if clocks else None
            row["reference_mode"] = ("strict_input" if all(_time(s) < cutoff for s in
                                                          [*clocks, stock["available_at"]]) else "reconstructed")
            result.append(row)
        return result

    @cached_property
    def client_sources(self):
        path = self.root / "reports/新闻作用范围与板块复核_20261123.zip"
        versions = {}
        with ZipFile(path) as z:
            receipt = json.loads(z.read("11月23日取证/concepts_local_cache.json"))
            for name in z.namelist():
                if not name.startswith("依据/同花顺客户端/BlockUpdate/") or not name.endswith(".ini"):
                    continue
                raw = z.read(name)
                ver = re.search(rb"(?im)^ConfigVer=([^\r\n]+)", raw)
                file = Path(name).name.lower()
                if ver:
                    versions[file] = dict(version=ver.group(1).decode("ascii"),
                        sha256=hashlib.sha256(raw).hexdigest(), archive_member=name)
        return versions, receipt

    @cached_property
    def client_launch(self):
        folder = self.root / "data/reference_sources/ths_client/20261125_launch"
        receipt = json.loads((folder/"launch_comparison.json").read_text(encoding="utf-8"))
        versions = {}
        for name in ("before","after"):
            with ZipFile(folder/(name+".zip")) as archive:
                manifest = json.loads((folder/(name+".json")).read_text(encoding="utf-8"))
                for f in manifest["files"]:
                    if hashlib.sha256(archive.read(f["file"])).hexdigest() != f["sha256"]:
                        raise ValueError("Client receipt hash differs: " + f["file"])
                versions[name] = {r["file"].lower():r for r in manifest["files"]}
        market_days = sorted(r["trade_date"].isoformat() for r in pq.read_table(self.calendar).to_pylist() if r["is_trading"])
        next_session = next(d for d in market_days if _time(d+"T12:00:00+08:00") > _time(receipt["after"]))
        return dict(path=str(folder.relative_to(self.root)), receipt=receipt, versions=versions, first_session=next_session)

    def _new_concept_snapshots(self):
        launch = self.client_launch
        first = launch["first_session"]
        if self.end < first:
            return {}
        folder = self.root / launch["path"]
        cat = pq.read_table(folder/"client_concept_catalog.parquet", filters=[("snapshot","=","after")]).to_pylist()
        raw = launch["versions"]["after"]["block_2b.ini"]
        groups = {}
        expected = {}
        for r in cat:
            if r["role"] == "directory":
                continue
            if (r["version"] != raw["version"] or r["block_sha256"] != raw["sha256"] or
                    _time(r["observed_at"]) != _time(launch["receipt"]["after"])):
                raise ValueError("Normalized concept catalogue does not match the archived version/receipt")
            key = r["scope_id"] if r["quote_code"] else "概念/ths-local:" + r["client_block_id"]
            if r["client_block_id"] in groups:
                raise ValueError("Duplicate client project ID")
            expected[r["client_block_id"]] = r["member_count"]
            groups[r["client_block_id"]] = dict(scope_type="board", scope_id=key, catalogue_key=key,
                scope_name=r["concept_name"], valid_from=first, valid_to=None, valid_to_known_at=None,
                source_effective_day=str(r["effective_date"]), observed_at=r["observed_at"], available_at=r["observed_at"],
                snapshot_date=str(r["effective_date"]), source=str((folder/"after.zip").relative_to(self.root))+"#block_2B.ini",
                source_version=raw["version"]+"#"+raw["sha256"], source_file="block_2b.ini", source_family="ths_client",
                coverage="客户端版本内成员已取齐", basis="client_complete_until_replaced", symbols=set())
        members = pq.read_table(folder/"client_concept_members.parquet", filters=[("snapshot","=","after")],
                                columns=["client_block_id","raw_market","raw_code","symbol","market_type"])
        for batch in members.to_batches(max_chunksize=10000):
            for r in batch.to_pylist():
                symbol = r["symbol"]
                if not symbol:
                    symbol = (r["raw_code"] + ".NEEQ" if r["market_type"] == "三板Ａ股" else
                              f'{r["raw_market"]}:{r["raw_code"]}')
                groups[r["client_block_id"]]["symbols"].add(symbol)
        if any(len(r["symbols"]) != expected[k] for k,r in groups.items()):
            raise ValueError("Verified client concept and normalized roster counts differ")
        by_scope = {(r["scope_id"], r["snapshot_date"]):r for r in groups.values()}
        if len(groups)!=len(by_scope):
            raise ValueError("Ambiguous client concept scope key")
        return by_scope

    @cached_property
    def snapshots(self):
        """Stock-symbol sets keyed by source project and observation batch."""
        review = self.root / "reports/scope_board_review_20261123"
        helper = importlib.util.spec_from_file_location("ths_board_book", review / "查板块个股.py")
        reader = importlib.util.module_from_spec(helper)
        helper.loader.exec_module(reader)
        book = reader.Book(review / "同花顺板块参考表.xlsx")
        groups = {}
        try:
            for item in book.records("项目目录", "项目键"):
                if not self.include_etfs and "ETF" in item["板块项目"].upper():
                    continue
                batch = item["采集批次"]
                day = item["来源成分日"] or None
                file = Path(item["目录或成员来源"].split(" | ")[0]).name.lower()
                raw = self.client_sources[0].get(file) if day and "BlockUpdate/" in item["目录或成员来源"] else None
                if (day or batch) > self.end or ((day or batch) < self.start and not raw):
                    continue
                scope = BOARD_TYPES[item["类别"]]
                k = (item["项目键"], batch)
                baseline = bool(raw and item["覆盖说明"] in CLIENT_COMPLETE)
                internal = re.search(r"(?:内部键|成员键)\s*([A-Fa-f0-9]+)",item["说明"])
                source_family = ("ths_client" if raw else "index_publisher" if item["覆盖说明"] == "编制方文件核全"
                                 else "ths_web")
                groups[k] = dict(scope_type=scope, scope_id=_client_identity(item,file) if raw else k[0],
                                 catalogue_key=k[0], scope_name=item["板块项目"],
                                 client_internal_key=internal.group(1).upper() if internal and raw else None,
                                 client_member_files=set(),
                                 valid_from=day, valid_to=_next(day) if day and not baseline else None,
                                 source_effective_day=day,
                                 valid_to_known_at=None, source_family=source_family, source_file=file if raw else None,
                                 source_version=raw["version"]+"#"+raw["sha256"] if raw else None,
                                 observed_at=item["源版本可证时刻"] or None,
                                 available_at=item["汇总可用时刻"] or None, snapshot_date=batch,
                                 source=item["目录或成员来源"], basis="client_complete_until_replaced" if baseline else
                                 ("dated_list" if day else "observed_only"),
                                 coverage=item["覆盖说明"], symbols=set())
            for category in BOARD_TYPES:
                for r in book.records(category, "项目键"):
                    k = (r["项目键"], r["采集批次"])
                    if k in groups and r["股票代码"]:
                        groups[k]["symbols"].add(r["证券标识"] or r["股票代码"])
                        if groups[k]["source_family"] == "ths_client":
                            for path in r["证据网址"].split(" | "):
                                name = Path(path).name.lower()
                                if name.startswith("block_") and name.endswith(".ini"):
                                    groups[k]["client_member_files"].add(name)
        finally:
            book.close()
        for snap in groups.values():
            snap["client_member_files"] = sorted(snap["client_member_files"])
        groups.update(self._new_concept_snapshots())
        if self.end >= self.client_launch["first_session"]:
            from .client_rosters import load_additional_client_snapshots
            groups.update(load_additional_client_snapshots(self,groups))
        by_scope = defaultdict(list)
        for snap in groups.values():
            if snap["basis"] == "client_complete_until_replaced":
                by_scope[snap["scope_type"],snap["scope_id"]].append(snap)
        for versions in by_scope.values():
            versions.sort(key=lambda r:(r["valid_from"],_time(r["available_at"])))
            for i, snap in enumerate(versions):
                later = next((r for r in versions[i+1:] if r["source_version"] != snap["source_version"]), None)
                if later:
                    snap.update(valid_to=later["valid_from"], valid_to_known_at=later["available_at"])
                elif (snap["valid_from"] < self.client_launch["first_session"] and
                      snap["source_file"] in {f.lower() for f in self.client_launch["receipt"]["changed"]}):
                    snap.update(valid_to=self.client_launch["first_session"],
                                valid_to_known_at=self.client_launch["receipt"]["after"])
        return {k: r for k, r in groups.items() if self.include_etfs or "ETF" not in r["scope_name"].upper()}

    @cached_property
    def index_and_etf(self):
        members = pq.read_table(self.tables / "index_constituents.parquet").to_pylist()
        profiles = pq.read_table(self.tables / "etf_registry.parquet").to_pylist() if self.include_etfs else []
        products = defaultdict(list)
        for p in profiles:
            if p["eligibility_status"] in {"eligible", "verified"}:
                products[p["tracking_index_id"]].append(p)
        out = []
        for m in members:
            day = m["as_of_date"]
            if not self.start <= day <= self.end:
                continue
            symbol = m["symbol"]
            idx = m["tracking_index_id"]
            row = dict(scope_type="index", scope_id=idx, scope_name=None, stock_id=self.by_symbol.get(symbol),
                       symbol=symbol, valid_from=day, valid_to=_next(day), observed_at=m["first_seen_at"],
                       available_at=m["first_seen_at"], snapshot_date=day, source=m["evidence"],
                       basis="publisher_index_weight", coverage="complete" if m["complete"] else "partial",
                       weight=m["constituent_weight"])
            out.append(row)
            for p in products[idx]:
                if _in(p, day):
                    out.append(dict(row, scope_type="etf", scope_id=p["etf_id"], scope_name=p["etf_name"],
                                    source=m["evidence"]+" | "+p["evidence"],
                                    available_at=max(m["first_seen_at"], p["first_seen_at"], key=_time),
                                    basis="tracked_index_constituent"))
        # The Nov 18 fund summary restates the benchmark disclosed in the exchange registry.
        # Reconstruct the next two dated publisher lists only, retaining their separate availability.
        profile = next((p for p in profiles if p["etf_id"] == "512570.SH" and
                        p["as_of_date"] == "2026-11-16" and p["tracking_index_id"] == "399975"), None)
        if profile and self.start <= "2026-11-20" and self.end >= "2026-11-19":
            for s in self.snapshots.values():
                if (s["scope_id"] != "指数/399975" or s["valid_from"] not in ("2026-11-19", "2026-11-20")
                        or s["coverage"] != "编制方文件核全"):
                    continue
                for symbol in sorted(s["symbols"]):
                    out.append(dict(scope_type="etf", scope_id="512570.SH", scope_name=profile["etf_name"],
                                    symbol=symbol, stock_id=self.by_symbol.get(symbol), valid_from=s["valid_from"],
                                    valid_to=s["valid_to"], observed_at=s["observed_at"],
                                    available_at=max(BROKER_ETF_OBSERVED, s["available_at"], key=_time),
                                    snapshot_date=s["valid_from"], source=BROKER_ETF_TERMS + " | " + s["source"],
                                    basis="tracked_index_constituent", weight=None, coverage="complete"))
        return out

    @lru_cache(maxsize=2048)
    def _membership_selection(self, day, scope_type, scope_id, mode):
        if mode not in {"strict", "reconstructed"}:
            raise ValueError("mode must be strict or reconstructed")
        cutoff = _time(day + "T12:00:00+08:00")
        def admitted(r):
            return r["valid_from"] == day and (mode == "reconstructed" or
                                               (r["available_at"] and _time(r["available_at"]) < cutoff))
        scope_rows = [r for r in self.snapshots.values() if r["scope_type"] == scope_type and
                      scope_id in (r["scope_id"], r["scope_name"])]
        if len({r["scope_id"] for r in scope_rows}) > 1:
            raise ValueError(f"Ambiguous project name {scope_id}; supply the project key")
        client = latest_client(scope_rows, day, cutoff if mode == "strict" else None)
        basis = "no_admissible_membership"
        row = {}
        symbols = set()
        if client and client["valid_to"] and day >= client["valid_to"] and (
                mode == "reconstructed" or _time(client["valid_to_known_at"]) < cutoff):
            client = None
            basis = "client_replacement_requires_verified_roster"
        if client:
            row, symbols = client, client["symbols"]
            basis = "client_version_observed" if day == client["valid_from"] else "client_version_carried"
        elif scope_type in ("etf","index"):
            direct = [r for r in self.index_and_etf if r["scope_type"] == scope_type and
                      r["scope_id"] == scope_id.removeprefix("指数/") and admitted(r)]
            publisher = [r for r in scope_rows if r["source_family"] == "index_publisher" and admitted(r)]
            if direct:
                row, symbols = direct[0], {r["symbol"] for r in direct}
                basis = "tracked_index_constituent" if scope_type == "etf" else "publisher_dated_list"
            elif publisher:
                row = max(publisher,key=lambda r:_time(r["available_at"]))
                symbols, basis = row["symbols"], "publisher_dated_list"
        if not row and scope_rows and all(r["basis"] != "client_complete_until_replaced" for r in scope_rows):
            basis = "no_complete_client_baseline" if scope_type != "index" else "no_dated_index_list"
        evidence = dict(basis=basis, scope_id=row.get("scope_id",scope_id), source_version=row.get("source_version"),
                        effective_date=row.get("valid_from"), source_effective_day=row.get("source_effective_day") or row.get("valid_from"),
                        available_at=row.get("available_at"),
                        source=row.get("source"), coverage=row.get("coverage"), source_family=row.get("source_family")
                        or ("fund_terms_and_index_publisher" if row and scope_type=="etf" else
                            "index_publisher" if row else None))
        return evidence, frozenset(symbols)

    def membership_evidence(self, day, scope_type, scope_id, mode="reconstructed"):
        return dict(self._membership_selection(day,scope_type,scope_id,mode)[0])

    def members(self, day, scope_type, scope_id, mode="reconstructed"):
        _, symbols = self._membership_selection(day,scope_type,scope_id,mode)
        cutoff = _time(day + "T12:00:00+08:00")
        return {r["stock_id"] for r in self.stock_days(day) if r["symbol"] in symbols and
                (mode == "reconstructed" or _time(r["stock_available_at"]) < cutoff)}

    def write(self, out):
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        stock_rows = [dict(r, delist_source=r.get("delist_source") or r["source_ref"],
                           delist_available_at=r.get("delist_available_at") or r["available_at"],
                           permanent_row_index=self.order[r["stock_id"]]) for r in self.stocks]
        pq.write_table(pa.Table.from_pylist(stock_rows), out / "stock_master.parquet")
        pq.write_table(pa.Table.from_pylist([r for d in self.days for r in self.stock_days(d)]),
                       out / "stock_days.parquet", compression="zstd")
        with pq.ParquetWriter(out / "member_facts.parquet", MEMBER_SCHEMA, compression="zstd") as writer:
            buffer = list(self.index_and_etf)
            for r in self.history:
                buffer.append(dict(scope_type=r["industry_level"], scope_id=r["industry_id"],
                                   scope_name=self.names.get(r["industry_id"]), stock_id=r["stock_id"], symbol=r["symbol"],
                                   valid_from=r["valid_from"], valid_to=r["valid_to"], observed_at=None,
                                   available_at=r["available_at"], snapshot_date=r["snapshot_date"], source=r["evidence"],
                                   basis=r["assignment_quality"], coverage="source_interval", weight=None))
            for snap in self.snapshots.values():
                meta = {k:v for k,v in snap.items() if k != "symbols"}
                for symbol in sorted(snap["symbols"]):
                    buffer.append(dict(meta, weight=None, symbol=symbol, stock_id=self.by_symbol.get(symbol)))
                if len(buffer) >= 10000:
                    writer.write_table(pa.Table.from_pylist(buffer, schema=MEMBER_SCHEMA))
                    buffer.clear()
            if buffer:
                writer.write_table(pa.Table.from_pylist(buffer, schema=MEMBER_SCHEMA))
        self._write_audit(out)
        from .refresh import write_refresh
        write_refresh(self, out)

    def _write_audit(self, out):
        sessions = {day:len(self.stock_days(day)) for day in self.days}
        exits = [dict(stock_id=r["stock_id"], symbol=r["symbol"], last_trade_date=r["delist_date"],
                      source=r.get("delist_source") or r["source_ref"],
                      available_at=r.get("delist_available_at") or r["available_at"]) for r in self.stocks
                 if r["delist_date"] and self.start <= r["delist_date"] <= self.end]
        for item in exits:
            if item["symbol"] == "301139.SZ":
                item.update(removal_date="2026-10-28", issuer_notice=LAST_TRADE_NOTICE,
                            exchange_decision=DECISION_NOTICE, category="上市终止")
            if item["symbol"] == "002731.SZ":
                item.update(removal_date="2026-11-13", issuer_notice=CUIHUA_NOTICE, category="上市终止")
        projects = []
        for r in self.snapshots.values():
            projects.append(dict({k:v for k,v in r.items() if k != "symbols"}, listed_codes=len(r["symbols"]),
                                 unresolved_codes=sum(s not in self.by_symbol for s in r["symbols"])))
        pq.write_table(pa.Table.from_pylist(projects), out / "membership_snapshots.parquet", compression="zstd")
        comparable = defaultdict(list)
        for row in self.snapshots.values():
            if row["basis"] == "client_complete_until_replaced":
                comparable[(row["scope_type"], row["scope_id"])].append(row)
        observed_drops = []
        intervals_checked = 0
        for (kind, key), rows in comparable.items():
            rows.sort(key=lambda r:r["snapshot_date"])
            for before, after in zip(rows, rows[1:]):
                if before["source_version"] == after["source_version"]:
                    continue
                intervals_checked += 1
                for symbol in sorted(before["symbols"] - after["symbols"]):
                    observed_drops.append(dict(scope_type=kind, scope_id=key, scope_name=after["scope_name"],
                                               symbol=symbol, stock_id=self.by_symbol.get(symbol),
                                               before_snapshot=before["snapshot_date"], after_snapshot=after["snapshot_date"],
                                               before_effective_day=before["valid_from"], after_effective_day=after["valid_from"],
                                               before_source=before["source"], after_source=after["source"],
                                               known_at=after["available_at"], exact_exit_at=None))
        audit = dict(reference_revision=self.revision, start=self.start, end=self.end, session_counts=sessions,
                     catalogue_snapshot="2026-11-16", universe_scope="已有普通A股目录，加两只公告验证的北交所新股；未以11月25日三所全量快照验收。",
                     listing_overlay=self.listing_overlay,
                     calendar=str(self.calendar.relative_to(self.root)), stock_code_rows=len(self.stocks),
                     permanent_stock_ids=len(set(self.by_symbol.values())), listing_exits=exits,
                     complete_snapshot_comparisons=intervals_checked, observed_membership_disappearances=observed_drops,
                     board_scope="同花顺股票名单以核实的客户端版本为准，两个更新之间按上次完整名单推定沿用。网页仅作观测。严格模式另查原版入库时间。指数客户端内部项目与发布方代码分开。",
                     client_after_close=dict(source=self.client_launch["path"], seen_at=self.client_launch["receipt"]["after"],
                        first_eligible_session=self.client_launch["first_session"],
                        changed_files=self.client_launch["receipt"]["changed"],
                        after_concepts=self.client_launch["receipt"]["after_concepts"],
                        state="registered_for_next_noon_with_per_scope_roster_validation",
                        consumed_in_this_window=self.end>=self.client_launch["first_session"]),
                     additional_client_roster_review=getattr(self,"additional_client_roster_audit",None),
                     etf_scope="股票经有证据的产品条款连接跟踪指数。10月30日为编制方权重；512570另有11月19、20日各47只编制方样本，无权重。这些日期无法确认产品实际持仓调出。",
                     etf_product_terms_overlay={"fund":"512570.SH", "index":"399975", "terms_url":BROKER_ETF_TERMS,
                                                "observed_at":BROKER_ETF_OBSERVED, "membership_days":["2026-11-19","2026-11-20"]},
                     interval_rule="valid_to为开区间。按挂牌首日和最后交易日筛选在市股票；停牌资格另计。",
                     audit_sources=["reports/scope_board_review_20261123/同花顺板块参考表.xlsx", str(self.tables.relative_to(self.root))])
        if not self.include_etfs:
            audit.pop("etf_scope")
            audit.pop("etf_product_terms_overlay")
            audit["scope_selection"] = "上市股票、申万行业、同花顺板块、独立现货指数及编制方成分。"
        (out / "reference_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")


def build_reference(start: str, end: str, root: Path = PROJECT_ROOT) -> Reference:
    return Reference(start, end, root)
