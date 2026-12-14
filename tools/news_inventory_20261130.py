"""Count the FinML canonical news archive by publisher, preserving distinctions among IDs, versions and source receipts."""
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import re

from workspace_paths import PROJECT_ROOT


DATA = PROJECT_ROOT/"data"
OUT = DATA/"info_scope_audit/raw_inventory_20261130"
FILE = re.compile(r"(article|tele|flash|news)_\d{8}\.json")
TZ = timezone(timedelta(hours=8))
WINDOWS = {d:(datetime.fromisoformat(a).replace(tzinfo=TZ),datetime.fromisoformat(b).replace(tzinfo=TZ))
           for d,a,b in [("2026-11-26","2026-11-25T12:00","2026-11-26T12:00"),
                         ("2026-11-27","2026-11-26T12:00","2026-11-27T12:00")]}


def write(name, obj):
    path=OUT/("news_inventory"+name+".json")
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True),encoding="utf8")
    tmp.replace(path)


def key_from_url(url):
    if not isinstance(url,str):
        return None
    match=re.fullmatch(r"https?://(flash|xnews)\.jin10\.com/(?:detail|details)/(\d+)/?(?:[?#].*)?",url.strip(),re.I)
    return ":".join(match.groups()).lower() if match else None


def canonical():
    canonical_ids={}
    canonical_provider={}
    file_hashes={}
    result={}
    for source in ("cls","jin10"):
        ids=set()
        nonempty=set()
        text_versions=set()
        provider_keys=set()
        publisher_pairs=set()
        numeric_cls={}
        dated=Counter()
        content=Counter()
        stats=Counter()
        windows={day:defaultdict(list) for day in WINDOWS}
        start,end=None,None
        for path in sorted((DATA/"raw_news"/source).glob("*.json")):
            if not FILE.fullmatch(path.name):
                continue
            payload=path.read_bytes()
            rel=path.relative_to(PROJECT_ROOT).as_posix()
            file_hashes[rel]=sha256(payload).hexdigest()
            stats["files"]+=1
            for row in json.loads(payload):
                did=row["document_id"]
                title=(row.get("headline") or "")
                body=(row.get("body") or "")
                version=sha256((title+"\0"+body).encode()).digest()
                key=key_from_url(row.get("source_url")) if source=="jin10" else row.get("source_reference")
                stats["rows"]+=1
                ids.add(did); text_versions.add((did,version))
                if key:
                    provider_keys.add(key);publisher_pairs.add((did,key))
                    if source=="cls" and key.startswith("detail:"):
                        numeric_cls[key[7:]]=did
                else:
                    stats["rows_without_publisher_key"]+=1
                if body.strip():
                    nonempty.add(did);stats["nonempty_body_rows"]+=1
                if not body.strip() and not title.strip():
                    stats["neither_body_nor_headline_rows"]+=1
                content[row.get("full_text_status","missing")]+=1
                value=row.get("published_at_bjt") or row.get("published_at_utc")
                if not value:
                    stats["no_timestamp"]+=1;continue
                pub=datetime.fromisoformat(value.replace("Z","+00:00")).astimezone(TZ)
                dated[str(pub.date())]+=1
                start=min(start,pub) if start else pub;end=max(end,pub) if end else pub
                for day,(lo,hi) in WINDOWS.items():
                    if lo<=pub<hi:
                        orig=row.get("published_at_original")
                        try:
                            pub_orig=datetime.fromisoformat(orig.replace("Z","+00:00").replace(" +0800","+08:00"))
                            if pub_orig.tzinfo is None and row.get("original_timezone")=="Asia/Shanghai":
                                pub_orig=pub_orig.replace(tzinfo=TZ)
                        except (ValueError,AttributeError):
                            pub_orig=None
                        if pub!=pub_orig:
                            stats[f"{day}_unverified_source_clock"]+=1;continue
                        windows[day][did].append((version,pub,bool(row.get("supersedes_record_id")),bool(body.strip())))
        per_window={}
        for day,items in windows.items():
            n=Counter(physical_rows=sum(map(len,items.values())),unique_candidate_documents=len(items))
            for versions in items.values():
                roots={(v,p) for v,p,s,_ in versions if not s}
                if len(roots)==1:
                    n["admitted_originals"]+=1
                    n["admitted_originals_with_body"]+=any(body for _,_,s,body in versions if not s)
                else:
                    n["rejected_revision_or_conflict_documents"]+=1
            per_window[day]=dict(n)
        result[source]=dict(**stats,unique_document_ids=len(ids),ids_with_body=len(nonempty),
                            ids_without_body=len(ids-nonempty),distinct_document_text_versions=len(text_versions),
                            unique_publisher_keys=len(provider_keys),document_to_publisher_pairs=len(publisher_pairs),
                            first_publication=start.isoformat(),last_publication=end.isoformat(),
                            observed_calendar_dates=len(dated),by_year={
                                y:sum(n for d,n in dated.items() if d.startswith(y)) for y in {d[:4] for d in dated}},
                            first_and_last_observed_day=[min(dated),max(dated)],full_text_status=dict(content),
                            publication_windows=per_window)
        canonical_ids[source]=set(numeric_cls) if source=="cls" else ids
        canonical_provider[source]=provider_keys
    return result,file_hashes,canonical_ids,canonical_provider


def cls_evidence(canonical):
    roles=defaultdict(set)
    receipts={}
    for root in sorted(DATA.glob("cls_detail_scanner*/source")):
        count=Counter()
        for file in root.glob("*.json"):
            match=re.fullmatch(r"(?:(\w+)_)?(\d+)",file.stem)
            if not match:
                count["other"]+=1
                continue
            role=match[1] or "accepted_page"
            roles[role].add(match[2])
            count[role]+=1
        receipts[str(root.parent.name)]=dict(count)
    quarantine=set()
    for path in (DATA/"raw_news/cls/quarantine").rglob("article_*.json"):
        for r in json.loads(path.read_bytes()):
            quarantine.add(r["source_reference"].split(":")[-1])
    return dict(files_by_scanner=receipts,unique_detail_ids_by_role={k:len(v) for k,v in roles.items()},
                overlapping_canonical_ids_by_role={k:len(v&canonical) for k,v in roles.items()},
                accepted_page_ids_outside_canonical_and_quarantine=len(roles["accepted_page"]-canonical-quarantine),
                unique_quarantined_ids=len(quarantine),canonical_quarantine_overlap=len(canonical&quarantine),
                note="Scanner totals come from retained response filenames keyed by source detail ID. A page, filtered result, validation hold or failed probe is not automatically an admitted text.")


def extract_source_items(obj, keys, body_keys):
    if isinstance(obj,list):
        for el in obj: extract_source_items(el,keys,body_keys)
    elif isinstance(obj,dict):
        key=key_from_url(obj.get("url") or obj.get("source_url"))
        if key:
            keys.add(key)
            if any(isinstance(obj.get(k),str) and obj[k].strip() for k in ("content","body")):
                body_keys.add(key)
        for k,v in obj.items():
            if isinstance(v,(list,dict)):
                extract_source_items(v,keys,body_keys)
            elif k=="text" and isinstance(v,str) and v.lstrip().startswith(("{","[")):
                try: nested=json.loads(v)
                except ValueError: continue
                extract_source_items(nested,keys,body_keys)


def jin10_evidence(canonical):
    root=DATA/"raw_news/jin10/source_data"
    keys,body=set(),set()
    files=Counter()
    issues=Counter()
    for path in root.rglob("*"):
        if not path.is_file(): continue
        files[path.suffix]+=1
        if path.suffix not in {".json",".jsonl"}: continue
        try:
            if path.suffix==".jsonl":
                for line in path.read_text(encoding="utf-8-sig").splitlines():
                    if line.strip(): extract_source_items(json.loads(line),keys,body)
            else:
                extract_source_items(json.loads(path.read_bytes()),keys,body)
        except (UnicodeError,ValueError):
            issues[path.suffix]+=1
    return dict(files_by_extension=dict(files),unparseable_files=dict(issues),recognized_publisher_keys=len(keys),
                overlapping_canonical_keys=len(keys&canonical),response_only_keys=len(keys-canonical),
                response_only_keys_with_text=len(body-canonical),
                note="Keyed by identifiable flash/xnews article URL in stored JSON. A response may contain multiple articles, pagination overlap, snippets, checkpoint URLs or repeated wrapped payloads. Response-only keys are not added to canonical raw counts.")


def historical_event_index():
    out={}
    for p in sorted((DATA/"structured_events").glob("*/CURRENT.json")):
        pointer=json.loads(p.read_bytes())
        delivery=p.parent/pointer["preferred_consumption_view"]
        manifest=json.loads((delivery/"manifest.json").read_bytes())
        outcomes=Counter()
        retained,source_ids=set(),set()
        with (delivery/"source_index.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                record=json.loads(line)
                outcomes[record["decision"]]+=1
                source_ids.add(record["document_id"])
                if record["decision"]=="retain": retained.add(record["document_id"])
        out[p.parent.name]=dict(pointer=p.relative_to(PROJECT_ROOT).as_posix(),delivery=pointer["preferred_consumption_view"],
                                source_index_rows=sum(outcomes.values()),indexed_document_ids=len(source_ids),
                                retained_source_document_ids=len(retained),indexed_decisions=dict(outcomes),
                                full_certification=manifest.get("full_semantic_certification",manifest.get("complete_factor_dataset_certified")))
    return out


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    started=datetime.now(TZ).isoformat()
    canonical_rows,files,ids,keys=canonical()
    result=dict(count_scope="canonical local daily JSON files matching the v8 source channels",started_at=started,
                canonical_scan_finished_at=datetime.now(TZ).isoformat(),canonical_by_source=canonical_rows)
    write("_files",files);write("",result)
    result["cls_scanner_and_quarantine"]=cls_evidence(ids["cls"])
    result["jin10_source_receipts"]=jin10_evidence(keys["jin10"])
    result["historical_event_source_indices"]=historical_event_index()
    result["jin10_1130_retrieval"]=json.loads((DATA/"raw_news/jin10/source_data/_incremental_20261130_coverage.json").read_bytes())["streams"]
    result["derivative_archives"]={"normalized_v1":json.loads((DATA/"news/normalized_v1/archive_manifest.json").read_bytes())["rows_by_source_and_level"],
            "note":"Normalized archive, model comparisons, dated factor releases and Structured Events deliveries derive from the news archive. They do not add original texts. Project backups and runtime logs are outside the canonical denominator."}
    result["finished_at"]=datetime.now(TZ).isoformat()
    write("",result)


if __name__=="__main__": main()
