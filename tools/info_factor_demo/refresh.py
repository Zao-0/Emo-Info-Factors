"""Replay the frozen daily arrivals and reconcile missing names in subsequent snapshots."""
from bisect import bisect_right
from collections import Counter, defaultdict

import pyarrow as pa
import pyarrow.parquet as pq

from .reference import CN, CUIHUA_NOTICE, LAST_TRADE_NOTICE, _time, latest_client

COMPLETE = {"源快照完整", "客户端版本内成员已取齐", "客户端快照逐项核对", "官网单页已核全",
            "官网单页核全", "官网成分榜单页完整（访问观测）", "官网分页连续且代码无重复",
            "官网目录家数与具名名单相符", "编制方文件核全", "complete"}
CHECK_SCHEMA = pa.schema([(name, pa.string()) for name in (
    "scope_type scope_id scope_name symbol stock_id previous_batch current_batch previous_effective_date "
    "current_effective_date current_coverage previous_source current_source alert_available_at "
    "board_membership_review market_listing_review review_available_at market_evidence last_trade_date "
    "previous_source_effective_day current_source_effective_day previous_source_version current_source_version"
).split()])


def _project_groups(ref):
    groups = defaultdict(list)
    for s in ref.snapshots.values():
        groups[s["scope_type"], s["scope_id"]].append(s)
    # Include direct index/ETF lists and SW assignments as dated positive observations.
    more = {}
    for r in ref.index_and_etf:
        kind = r["scope_type"]
        key = ("指数/" + r["scope_id"]) if kind == "index" else r["scope_id"]
        k = (kind, key, r["snapshot_date"], r["available_at"])
        if k not in more:
            more[k] = dict(r, scope_id=key, symbols=set())
        more[k]["symbols"].add(r["symbol"])
    for (kind,key,_,_),s in more.items():
        groups[kind,key].append(s)
    sw = {}
    def sw_member(day, known, source, iid, symbol):
        key = (day, known, source, iid)
        if key not in sw:
            sw[key] = dict(scope_type="sw_industry", scope_id=iid, scope_name=ref.names.get(iid),
                           valid_from=day, available_at=known, snapshot_date=day, source=source,
                           coverage="provider_snapshot_partial_universe", symbols=set())
        sw[key]["symbols"].add(symbol)
    for r in ref.history:
        if r["assignment_quality"] == "current_snapshot" and ref.start <= r["snapshot_date"] <= ref.end:
            sw_member(r["snapshot_date"], r["available_at"], r["source"], r["industry_id"], r["symbol"])
    file = ref.calendar.with_name("industry_members.parquet")
    for r in pq.read_table(file).to_pylist():
        day = r["as_of_date"].isoformat()
        if ref.start <= day <= ref.end:
            for level in ("l1","l2","l3"):
                if r[level+"_code"]:
                    sw_member(day, r["available_at"].isoformat(), str(file.relative_to(ref.root)),
                              "sw:2021:"+r[level+"_code"], r["symbol"])
    for s in sw.values():
        groups["sw_industry",s["scope_id"]].append(s)
    return groups


def comparable_version(row, kind):
    """A missing name can be tested only between comparable complete versions."""
    if row.get("basis") == "client_complete_until_replaced":
        return ("ths_client", row["source_version"])
    if kind == "sw_industry" and row["valid_from"]:
        return ("sw_assignment", row["valid_from"])
    if not row["valid_from"] or row["coverage"] not in COMPLETE:
        return None
    if kind == "index" and (row.get("source_family") == "index_publisher" or
                            row.get("basis") == "publisher_index_weight"):
        return ("index_publisher", row["valid_from"])
    if kind == "etf" and row.get("basis") == "tracked_index_constituent":
        return ("tracked_index", row["valid_from"])
    return None


def write_refresh(ref, out):
    groups = _project_groups(ref)
    catalogue = {r["symbol"]:r for r in ref.stocks}
    counters = defaultdict(Counter)
    arrivals = defaultdict(set)
    effective_dates = defaultdict(set)
    all_days = sorted(r["trade_date"].isoformat() for r in pq.read_table(ref.calendar).to_pylist() if r["is_trading"])
    cutoffs = [_time(day + "T12:00:00+08:00") for day in all_days]
    starts = {day:all_days[i-1] + "T12:00:00+08:00" if i else None for i,day in enumerate(all_days)}
    def session(stamp):
        index = bisect_right(cutoffs, _time(stamp))
        return all_days[index] if index < len(all_days) else None
    def count(family, day, known, state, key):
        if day:
            counters[family,day]["effective_scope_snapshots"] += 1
        if not known:
            return
        local = _time(known).astimezone(CN).date().isoformat()
        counters[family,local]["arrivals_on_calendar_date"] += 1
        pool_day = session(known)
        item = counters[family,pool_day]
        item[state] += 1
        arrivals[family,pool_day].add(key)
        effective_dates[family,pool_day].add(day or "unknown")

    client_groups = defaultdict(lambda:defaultdict(list))
    buffered = []
    with pq.ParquetWriter(out / "membership_missing_review.parquet", CHECK_SCHEMA, compression="zstd") as writer:
        for (kind, key), versions in sorted(groups.items()):
            family = kind if kind in {"index","etf","sw_industry"} else "ths_board"
            last_verified = {}
            revisions = sorted(versions, key=lambda s:(s["snapshot_date"], s["available_at"] or ""))
            for s in revisions:
                state = "complete" if s["coverage"] in COMPLETE else ("partial" if s["symbols"] else "no_named_members")
                count(family, s.get("source_effective_day") or s["valid_from"], s["available_at"], state, key)
                version = comparable_version(s,kind)
                if not version:
                    continue
                series, version_id = version
                if series == "ths_client":
                    client_groups[family][key].append(s)
                previous = last_verified.get(series)
                if previous and previous[0] == version_id:
                    continue
                last_verified[series] = (version_id,s)
                if not previous:
                    continue
                prev = previous[1]
                for symbol in sorted(prev["symbols"] - s["symbols"]):
                    prior_day = prev["valid_from"] or prev["snapshot_date"]
                    current_day = s["valid_from"] or s["snapshot_date"]
                    if current_day < prior_day:
                        continue
                    status = ("pending_partial_or_empty" if series=="sw_assignment" and state!="complete" else
                              "absent_from_replacement_client_version" if series=="ths_client" else
                              "absent_from_complete_dated_list")
                    stock = catalogue.get(symbol) or {}
                    last_trade = stock.get("delist_date")
                    delisted = bool(last_trade and prior_day <= last_trade < current_day)
                    alert_at = max(prev["available_at"], s["available_at"], key=_time)
                    market_source, checked = None, alert_at
                    if delisted:
                        market_source = stock.get("delist_source") or stock["source_ref"]
                        notice = {"002731.SZ":CUIHUA_NOTICE, "301139.SZ":LAST_TRADE_NOTICE}.get(symbol)
                        if notice:
                            market_source += " | " + notice
                        clocks = [v for v in (alert_at, stock.get("delist_available_at") or stock["available_at"],
                                              ref.listing_overlay["observed_at"] if notice else None) if v]
                        checked = max(clocks,key=_time)
                    buffered.append(dict(scope_type=kind, scope_id=key, scope_name=s["scope_name"], symbol=symbol,
                        stock_id=stock.get("stock_id"), previous_batch=prev["snapshot_date"], current_batch=s["snapshot_date"],
                        previous_effective_date=prev["valid_from"], current_effective_date=s["valid_from"],
                        previous_source_effective_day=prev.get("source_effective_day") or prev["valid_from"],
                        current_source_effective_day=s.get("source_effective_day") or s["valid_from"],
                        previous_source_version=prev.get("source_version"), current_source_version=s.get("source_version"),
                        previous_source=prev["source"], current_source=s["source"], current_coverage=s["coverage"],
                        alert_available_at=alert_at, board_membership_review=status,
                        market_listing_review=("delisting_verified" if delisted else "no_delisting_evidence_in_interval"),
                        market_evidence=market_source, last_trade_date=last_trade if delisted else None,
                        review_available_at=checked))
                    accum = counters[family, session(alert_at)]
                    accum["absence_alerts"] += 1
                    accum["pending_membership"] += int(status=="pending_partial_or_empty")
                    if delisted:
                        counters[family, session(checked)]["verified_market_delistings"] += 1
                if len(buffered) >= 5000:
                    writer.write_table(pa.Table.from_pylist(buffered,schema=CHECK_SCHEMA))
                    buffered.clear()
        if buffered:
            writer.write_table(pa.Table.from_pylist(buffered,schema=CHECK_SCHEMA))
    rows = []
    col = ("effective_scope_snapshots complete partial no_named_members arrivals_on_calendar_date absence_alerts "
           "pending_membership verified_market_delistings").split()
    for day in ref.days:
        families = ("sw_industry","ths_board","index","etf") if ref.include_etfs else ("sw_industry","ths_board","index")
        for family in families:
            k = family,day
            c = counters[k]
            total = c["complete"] + c["partial"] + c["no_named_members"]
            status = ("no_new_observation" if not total else
                      "complete" if c["complete"] == total else "partial_or_mixed")
            records = list(client_groups[family].values())
            cutoff = _time(day+"T12:00:00+08:00")
            strict_baselines = [r for items in records if (r:=latest_client(items,day,cutoff)) and
                                (not r["valid_to"] or r["valid_to"]>day or _time(r["valid_to_known_at"])>=cutoff)]
            research_baselines = [r for items in records if (r:=latest_client(items,day)) and
                                  (not r["valid_to"] or r["valid_to"]>day)]
            receipt = ref.client_sources[1]
            unchanged_files = {f["file"].split("/")[-1].lower() for f in receipt["files"] if f["comparison"]=="IDENTICAL"}
            checks = sum(r["source_file"] in unchanged_files for r in strict_baselines) if session(receipt["observed_at"]) == day else 0
            newly_available = sum(session(r["available_at"]) == day for r in strict_baselines)
            client_status = ("no_client_series" if not records else "no_admitted_client_version" if not strict_baselines else
                             "baseline_available" if newly_available else "version_rechecked_unchanged" if checks else
                             "carried_last_complete_version")
            rows.append(dict(trade_date=day, window_start_inclusive=starts[day],
                             window_end_exclusive=day+"T12:00:00+08:00", family=family, status=status, new_snapshot_count=total,
                             client_status=client_status, client_baselines_known_by_cutoff=len(strict_baselines),
                             client_baselines_in_reconstruction=len(research_baselines),
                             client_newly_available_project_versions=newly_available, client_rechecked_unchanged_projects=checks,
                             distinct_new_sources_or_projects=len(arrivals[k]),
                             effective_dates_of_arrivals=sorted(effective_dates[k]), **{n:c[n] for n in col}))
    pq.write_table(pa.Table.from_pylist(rows), out / "membership_refresh_daily.parquet",compression="zstd")
