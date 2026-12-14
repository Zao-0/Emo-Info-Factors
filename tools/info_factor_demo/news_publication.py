"""Development news replay using the source's publication timestamp and a noon decision window."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from tools.info_factor_demo import carry_news, monthly_news as news
from workspace_paths import PROJECT_ROOT


PREVIOUS = PROJECT_ROOT / "data/info_factors/demo_20261026_20261125_noon_carry_v5"


def historical_bindings():
    """Publication dating applies to the observation; preserve time-stamped identity evidence."""
    frame = pd.read_parquet(PREVIOUS / "news_name_ticker_bindings.parquet")
    bindings = {}
    for raw in frame.to_dict("records"):
        raw["file"] = raw.pop("source_file")
        raw["row"] = raw.pop("source_row")
        raw.pop("stock_id")
        bindings[news.key(raw["stock_name"]), raw["symbol"]] = (news.stamp(raw["available_at"]), raw)
    return bindings


@lru_cache(maxsize=2)
def source_rows(file):
    return json.loads((PROJECT_ROOT / file).read_bytes())


class PublicationTargets(news.Targets):
    def binding(self, doc, sid, label=None):
        identity = super().binding(doc, sid, label)
        if identity[0] or not doc.get("document_id") or sid not in self.stocks[doc["trade_date"]].index:
            return identity
        stock = self.stocks[doc["trade_date"]].loc[sid]
        name = label or stock.stock_name
        if news.key(name) != news.key(stock.stock_name):
            return identity
        raw = source_rows(doc["file"])[doc["row"]]
        for field in ("headline", "body"):
            text = raw.get(field) or ""
            for match in news.TICKER.finditer(text):
                if ".".join(match.groups()).upper() != stock.symbol:
                    continue
                start = match.start() - len(name)
                if start < 0 or news.key(text[start:match.start()]) != news.key(name):
                    continue
                proof = news.evidence(doc, field, text[start:match.end()], start)
                proof.update(stock_name=name, symbol=stock.symbol, first_received_at=doc["first_received_at"],
                             content_available_at=doc["available_at"], available_at=doc["published_at"],
                             clock_basis="publication_of_name_and_exchange_qualified_ticker_in_same_original")
                return "name_and_ticker_printed_in_published_original", proof
        return identity


def inventory(stage, days, *, frozen_files=None):
    sessions = json.loads((PROJECT_ROOT / "config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
    noons = [news.stamp(d+"T12:00:00+08:00") for d in sessions]
    lower, upper = noons[sessions.index(days[0])-1], noons[sessions.index(days[-1])]
    grouped, files, counts = defaultdict(list), {}, Counter()
    issues = []
    paths = ((PROJECT_ROOT / "data/raw_news").glob("*/*.json") if frozen_files is None
             else (PROJECT_ROOT / name for name in frozen_files))
    for path in sorted(paths):
        m = news.SOURCE_FILE.fullmatch(path.name)
        if not m:
            continue
        rel = path.relative_to(PROJECT_ROOT).as_posix()
        blob = path.read_bytes()
        if frozen_files is not None and sha256(blob).hexdigest() != frozen_files[rel]:
            raise ValueError("Frozen news archive hash mismatch: "+rel)
        relevant = False
        for idx, r in enumerate(json.loads(blob)):
            original = r.get("published_at_original")
            normalized = r.get("published_at_utc")
            if not original:
                if lower.strftime("%Y%m%d") <= m[2] <= upper.strftime("%Y%m%d"):
                    issues.append((r.get("document_id"),rel,idx,"missing_source_publication",None))
                    relevant = True
                continue
            # The normalized field makes scanning the full archive cheap. The original
            # publisher label itself must certify every selected time.
            normalized_time = news.stamp(normalized) if normalized else None
            if normalized_time is not None and not lower <= normalized_time < upper:
                continue
            try:
                raw_time = pd.Timestamp(original)
                if raw_time.tz is None:
                    raw_time = raw_time.tz_localize(r["original_timezone"])
                pub = raw_time.to_pydatetime().astimezone(news.TZ)
            except (KeyError, TypeError, ValueError, OverflowError):
                if normalized_time or lower.strftime("%Y%m%d") <= m[2] <= upper.strftime("%Y%m%d"):
                    issues.append((r.get("document_id"),rel,idx,"invalid_source_publication",original))
                    relevant = True
                continue
            if normalized_time is not None and normalized_time != pub:
                issues.append((r.get("document_id"),rel,idx,"conflicting_source_publication_clocks",original))
                relevant = True
                continue
            if not lower <= pub < upper:
                continue
            relevant = True
            counts["physical_records_in_publication_window"] += 1
            did = r["document_id"]
            revised = bool(r.get("supersedes_record_id"))
            first = r.get("first_received_at")
            recorded = r.get("recorded_at")
            received = news.stamp(first) if first else None
            actual = news.stamp(recorded) if revised and recorded else received
            title, body = r.get("headline") or "", r.get("body") or ""
            grouped[did].append(dict(document_id=did,file=rel,row=idx,source=path.parent.name,
                url=r.get("source_url"),headline=title,body=body[:news.LEAD_CHARS],body_sha256=news.token(body),
                revision=news.token(title+"\0"+body),revised=revised,time=pub,published_at=pub.isoformat(),
                source_publication_label=original,source_publication_timezone=r.get("original_timezone"),
                first_received_at=received.isoformat() if received else None,recorded_at=recorded,
                available_at=actual.isoformat() if actual else None,
                trade_date=sessions[bisect_right(noons,pub)],from_earlier_publication=False))
        if relevant:
            files[rel] = sha256(blob).hexdigest()
    docs, versions = [], []
    for did, group in grouped.items():
        group.sort(key=lambda d:(d["revised"],d["available_at"] is None,
                                  news.stamp(d["available_at"]) if d["available_at"] else d["time"],d["file"],d["row"]))
        selected = group[0]
        roots = {(r["revision"],r["published_at"]) for r in group if not r["revised"]}
        if len(roots)!=1:
            reason = "no_original_record_for_revision" if not roots else "conflicting_originals"
            issues.extend((did,r["file"],r["row"],reason,r["published_at"]) for r in group)
            continue
        selected["version_count"] = len({r["revision"] for r in group})
        docs.append(selected)
        for r in group:
            status = ("used_original" if r is selected else "same_document_duplicate" if
                      r["revision"]==selected["revision"] else "revision_without_own_publication_clock")
            counts[status] += 1
            if len(group)>1:
                versions.append({k:r[k] for k in ("document_id","file","row","published_at","first_received_at",
                                                   "available_at","recorded_at","revision","trade_date")} | {"decision":status})
    pd.DataFrame(issues,columns=["document_id","file","row","reason","published_at"]).to_parquet(
        stage/"news_publication_exclusions.parquet",index=False)
    pd.DataFrame(versions).to_parquet(stage/"news_publication_versions.parquet",index=False)
    counts["undated_or_conflicting_excluded_records"] = len(issues)
    return sorted(docs,key=lambda d:(d["time"],d["document_id"])), historical_bindings(), counts, files


def dated_legacy(stage, base, docs):
    """Re-date only evidence present verbatim in the selected source version."""
    from tools.info_factor_demo.publication_economics import add_issuer_units
    lookup = {d["document_id"]:d for d in docs}
    inputs = pd.read_parquet(base/"news_unit_lineage.parquet")
    shared = pd.read_parquet(base/"shared_scope_observations.parquet")
    excluded = []
    def rebase(frame, id_field):
        retained = []
        for r in frame.to_dict("records"):
            sources = []
            for span in json.loads(r["evidence_json"]):
                d = lookup.get(span[id_field])
                if d and (not span.get("body_sha256") or d["body_sha256"]==span["body_sha256"]):
                    field = {"full_text":"body"}.get(span["field"], span["field"])
                    text = d[field]
                    if span["end"]>len(text):
                        raw = source_rows(d["file"])[d["row"]]
                        text = raw.get(field) or ""
                    if text[span["start"]:span["end"]]!=span["quote"]:
                        raise ValueError("Legacy evidence span disagrees with "+d["document_id"])
                    sources.append(d)
            if not sources:
                excluded.append(dict(unit_id=r.get("unit_id") or r.get("observation_id"),
                    old_trade_date=r["trade_date"],reason="source_outside_publication_window_or_different_version"))
                continue
            active_days = {s["trade_date"] for s in sources}
            if len(active_days)!=1:
                raise ValueError("Composite fact spans multiple publication windows; requires a split")
            r["prior_receipt_trade_date"] = r["trade_date"]
            r["trade_date"] = active_days.pop()
            r["factor_event_at"] = max(s["time"] for s in sources).isoformat()
            retained.append(r)
        return pd.DataFrame(retained,columns=[*frame.columns,"prior_receipt_trade_date","factor_event_at"])
    units = add_issuer_units(stage, base, docs, rebase(inputs,"news_id"))
    native = rebase(shared,"document_id")
    units.to_parquet(stage/"publication_economic_inputs.parquet",index=False,compression="zstd")
    pd.DataFrame(excluded).to_parquet(stage/"news_publication_legacy_exclusions.parquet",index=False)
    return units,native


def annotate_clocks(docs, observations, documents):
    by_id = {d["document_id"]:d for d in docs}
    for r in documents:
        d = by_id[r["document_id"]]
        r.update(first_received_at=d["first_received_at"],content_available_at=d["available_at"],recorded_at=d["recorded_at"],
                 source_publication_label=d["source_publication_label"],source_publication_timezone=d["source_publication_timezone"],
                 factor_event_at=d["published_at"],source_revision_count=d["version_count"])
    for r in observations:
        if any(by_id[did]["trade_date"] != r["trade_date"] for did in r["document_ids"]):
            raise ValueError("Observation includes evidence from different noon windows: "+r["observation_id"])
        clocks = sorted(by_id[d]["time"] for d in r["document_ids"])
        r.update(published_at=clocks[0].isoformat(),latest_published_at=clocks[-1].isoformat(),
                 factor_event_at=clocks[-1].isoformat())


def write_coverage(stage, coverage, counters, observations, documents):
    received = pd.to_datetime(documents.raw_available_at,utc=True,format="mixed")
    cutoff = pd.to_datetime(documents.trade_date+"T12:00:00+08:00",utc=True,format="mixed")
    monthly = documents.assign(late=received.ge(cutoff),unknown_receipt=received.isna())
    monthly["same_morning"] = monthly["published_at"].str[:10].eq(monthly["trade_date"])
    scoped = observations[observations.status.eq("mapped")]
    mapped_docs = set(scoped.document_ids.explode())
    monthly["mapped"] = monthly.document_id.isin(mapped_docs)
    summary = monthly.groupby(["trade_date","source"]).agg(
        独立新闻=("document_id","nunique"),其中本交易日零点至午前发布=("same_morning","sum"),
        有映射原文=("mapped","sum"),实际收件晚于或等于截点=("late","sum"),
        收件时钟缺失=("unknown_receipt","sum")).reset_index()
    summary.to_csv(stage/"按发布时间的每日新闻覆盖.csv",index=False,encoding="utf-8-sig")
    coverage.pop("physical_rows_in_receipt_window",None)
    coverage["zero_new_publication_days"] = coverage.pop("zero_new_receipt_days")
    coverage.update(assignment="source_publication",archive_version_counts=dict(counters),
                    late_receipt_documents=int(monthly.late.sum()),unknown_receipt_documents=int(monthly.unknown_receipt.sum()),
                    rules="北京时间原文发布时间归入首个严格晚于发布的交易日12:00；保留最初内容版本、真实收件及修订时钟。")
    (stage/"monthly_news_coverage.json").write_text(json.dumps(coverage,ensure_ascii=False,indent=2),encoding="utf8")


def build(stage,base=carry_news.ORIGINAL):
    stage = Path(stage)
    stage.mkdir(exist_ok=True,parents=True)
    return news.build(stage,base,issuer_review=carry_news.review_issuers,publication_clock=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",required=True,type=Path)
    print(build(parser.parse_args().stage)["unique_documents"])
