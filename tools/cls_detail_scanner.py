"""Bounded, sequential public CLS detail scanner.

The scanner deliberately keeps per-ID material only for non-deleted outcomes.
Deleted/missing pages advance the generic checkpoint without an ID record.
"""
from __future__ import annotations
import argparse, hashlib, html as html_mod, json, os, random, re, time, sys
from datetime import datetime, timezone
from pathlib import Path
from functools import lru_cache
from urllib.request import Request, urlopen, build_opener, ProxyHandler, install_opener
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from tools.cls_content_filter import classify_promotional
NEXT_RE = re.compile(r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.I | re.S)
DETAIL_RE = re.compile(r'/detail/(\d+)')
BJ = ZoneInfo("Asia/Shanghai")

def extract_next_data(page_html: str) -> dict | None:
    m = NEXT_RE.search(page_html)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except (ValueError, TypeError):
        return None

def page_props(data):
    return (data or {}).get("props", {}).get("pageProps", {})

def is_deleted_page(props, status_code=200) -> bool:
    """Only explicit missing/deleted signals qualify; empty articleDetail does not."""
    if status_code in (404, 410): return True
    if props.get("articleDetail"): return False
    error = props.get("error") or {}
    if not isinstance(error, dict): return False
    if str(error.get("errno")) in {"404", "410"}: return True
    message = str(error.get("errorMessage") or error.get("message") or "").lower()
    return bool(re.search(r"文章不存在|不存在|已删除|not found|not_found", message))

def classify_page(status_code: int, page_html: str):
    if status_code in (403, 429): return "BLOCKED", None, None
    if status_code in (404, 410): return "DELETED", None, None
    if status_code >= 500: return "NETWORK_ERROR", None, None
    data = extract_next_data(page_html)
    if data is None: return "PARSE_ERROR", None, None
    props = page_props(data); article = props.get("articleDetail")
    if is_deleted_page(props, status_code): return "DELETED", None, data
    if not isinstance(article, dict): return "UNKNOWN", None, data
    name = (article.get("column") or {}).get("columnName")
    if name == "电报": return "TELEGRAPH", article, data
    if name == "文章": return "ARTICLE", article, data
    return "UNKNOWN", article, data

def _iso_z(dt): return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
def _strip_html(value):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_mod.unescape(str(value or "")))).strip()

@lru_cache(maxsize=1)
def session_calendar():
    data = json.loads((ROOT / "config/calendars/xshg-2019-2026.json").read_text(encoding="utf-8"))
    return data, set(data["sessions"])

def market_day_label(published):
    data, sessions = session_calendar()
    local = published.astimezone(BJ).date()
    day = local.isoformat()
    if not data["coverage_start"] <= day <= data["coverage_end"]:
        raise ValueError("publication outside verified calendar coverage")
    kind = "trading_day" if day in sessions else ("weekend" if local.weekday() >= 5 else "public_holiday")
    return {"market":"cn", "calendar_id":data["calendar_id"], "calendar_version":data["calendar_version"], "timezone":"Asia/Shanghai", "local_date":day, "day_type":kind}

def normalize_telegraph(article, idx, retrieved, channel="tele"):
    if channel not in {"tele", "article"}: raise ValueError("unsupported channel")
    if article.get("isFree") is False: raise ValueError("restricted article; retain pending metadata for review")
    ctime = article.get("ctime")
    if isinstance(ctime, str) and ctime.isdigit(): ctime = int(ctime)
    if not isinstance(ctime, (int, float)): raise ValueError("missing or invalid ctime")
    published = datetime.fromtimestamp(ctime, timezone.utc)
    body = _strip_html(article.get("content"))
    headline = str(article.get("title") or article.get("brief") or "").strip()
    if not body or not headline: raise ValueError("missing headline/body")
    retrieved = retrieved.astimezone(timezone.utc).replace(microsecond=0)
    pz = _iso_z(published)
    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return {
        "schema_version":"1.0.0-rc1", "record_id":f"rec_cls_detail_{idx}_{body_hash[:12]}",
        "recorded_at":_iso_z(retrieved), "document_id":f"doc_cls_detail_{idx}",
        "registry_versions":{"vocabulary":"1.0.0-rc1","event_taxonomy":"1.0.0-rc1","sources":"1.0.0-rc1","semantic_channels":"1.0.0-rc1","economic_directions":"1.0.0-rc1","relationship_types":"1.0.0-rc1","linkage_methods":"1.0.0-rc1","taxonomy_channel_mappings":"1.0.0-rc1"},
        "source":"cls", "publisher":"财联社", "source_reference":f"detail:{idx}", "source_url":f"https://www.cls.cn/detail/{idx}",
        "headline":headline, "body":body, "language":"zh-CN", "full_text_status":"retained", "retention_basis":"public detail HTML body",
        "published_at_original":datetime.fromtimestamp(ctime, BJ).strftime("%Y-%m-%d %H:%M:%S %z"), "original_timezone":"Asia/Shanghai",
        "published_at_utc":pz, "published_at_et":published.astimezone(ZoneInfo("America/New_York")).isoformat(timespec="seconds"), "published_at_bjt":published.astimezone(BJ).isoformat(timespec="seconds"),
        "retrieved_at_utc":_iso_z(retrieved), "first_received_at":_iso_z(retrieved),
        "availability":{"known_from":pz,"available_at":_iso_z(retrieved)}, "keywords":[], "mentioned_entities_raw":[],
        "market_day_labels":[market_day_label(published)],
        "content_hash":{"algorithm":"sha256","value":body_hash,"basis":"body_utf8"},
        "collection_metadata":{"collector_version":"cls-detail-scanner-v2","collection_rule_version":"cls-detail-luna-2026-articles-v1","scope_type":"systematic_scope","scope_topics":[channel],"scope_selected_at":_iso_z(retrieved),"dataset_version":"cls-detail-luna-2026-articles-v1","collection_phase":"gap_backfill"}
    }

def discover_observed_max_idx(timeout=25):
    req=Request("https://www.cls.cn/",headers={"User-Agent":"Mozilla/5.0","Accept":"text/html"})
    with urlopen(req, timeout=timeout) as r: body=r.read().decode("utf-8", "replace")
    ids=[int(x) for x in DETAIL_RE.findall(body)]
    data=extract_next_data(body)
    def walk(value, key=""):
        found=[]
        if isinstance(value, dict):
            for k,v in value.items():
                if isinstance(v,(int,float)) and (k.lower() in {"article_id","articleid","detail_id","detailid"} or k.lower()=="id" and "article" in key.lower()): found.append(int(v))
                elif isinstance(v,(dict,list)): found.extend(walk(v,k))
        elif isinstance(value,list):
            for v in value: found.extend(walk(v,key))
        return found
    ids.extend(walk(data))
    if not ids: raise RuntimeError("no detail links observed on telegraph page")
    return max(ids)

def atomic_json(path, value):
    path=Path(path); path.parent.mkdir(parents=True, exist_ok=True); tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"); os.replace(tmp,path)

def fetch(idx, timeout=25):
    req=Request(f"https://www.cls.cn/detail/{idx}",headers={"User-Agent":"Mozilla/5.0","Accept":"text/html","Accept-Language":"zh-CN,zh;q=0.9"})
    try:
        with urlopen(req, timeout=timeout) as r: return r.status, r.read().decode("utf-8","replace"), None
    except HTTPError as e:
        if e.code in (404,410): return e.code, "", None
        return e.code, "", str(e)
    except (URLError, TimeoutError, OSError) as e: return 0, "", str(e)

def fetch_with_retry(idx):
    for attempt in range(3):
        result = fetch(idx)
        if result[0] != 0 and result[0] < 500:
            return result
        if attempt < 2:
            time.sleep(5 * (2 ** attempt))
    return result

def run(start, budget, end=None, root=ROOT, min_interval=1.0, pause_min=3, pause_max=5,
        work_directory="data/cls_detail_scanner", publication_start="2020-01-01T00:00:00+08:00",
        include_start_idx=False, max_interval=None, article_backfill_before=0):
    if min_interval < 0 or (max_interval is not None and max_interval < min_interval):
        raise ValueError("invalid request interval range")
    out=Path(root)/work_directory; out.mkdir(parents=True,exist_ok=True)
    cp_path=out/"checkpoint.json"; result_path=out/"result.json"; source_dir=out/"source"; source_dir.mkdir(exist_ok=True)
    now=datetime.now(timezone.utc).replace(microsecond=0); freeze=_iso_z(now)
    observed = end or discover_observed_max_idx()
    cp={"scan_start_idx":start,"scan_end_idx":observed,"observed_max_idx":observed,"publication_end_exclusive":freeze,"next_idx":start,"last_completed_idx":None,"request_budget":budget,"status":"running","updated_at":freeze}
    if cp_path.exists():
        old=json.loads(cp_path.read_text(encoding="utf8")); cp.update(old)
    cp.update({"scan_start_idx":start,"scan_end_idx":observed,"observed_max_idx":observed,"publication_end_exclusive":None,"request_budget":budget,"status":"running","updated_at":freeze})
    for key in ("failed_idx", "blocked_idx", "reason"):
        cp.pop(key, None)
    cp["next_idx"] = max(start, cp["next_idx"])
    cp["publication_start_inclusive"] = publication_start
    cp["article_backfill_before"] = article_backfill_before
    cp["active_channels"] = ["tele", "article"]
    cp["request_interval_seconds"] = {"min":min_interval,"max":max_interval if max_interval is not None else min_interval}
    atomic_json(cp_path, cp)
    counts={"requests":0,"telegraph":0,"article":0,"filtered_promotional":0,"unknown":0,"pending":0,"network_error":0,"parse_error":0,"blocked":0,"validation_pass":0,"validation_fail":0}
    day_files={}; last_request=0.0
    from schema_validation.validate import SchemaSuite
    suite=SchemaSuite()
    idx=max(start,cp.get("next_idx",start)); batch_count=0; batch_target=random.randint(990,1010)
    while idx<=observed and counts["requests"]<budget:
        interval=random.uniform(min_interval,max_interval) if max_interval is not None else min_interval
        wait=interval-(time.monotonic()-last_request)
        if wait>0: time.sleep(wait)
        began=time.monotonic(); status,body,error=fetch_with_retry(idx); last_request=time.monotonic(); counts["requests"]+=1
        kind,article,data=classify_page(status,body) if status else ("NETWORK_ERROR",None,None)
        if kind in {"TELEGRAPH", "ARTICLE"}:
            excluded_reason = classify_promotional(article)
            if excluded_reason:
                counts["filtered_promotional"] += 1
                atomic_json(source_dir/f"filtered_{idx}.json", {"idx":idx,"reason":excluded_reason,"articleDetail":article})
                kind = "FILTERED"
        # Deleted is intentionally not counted or persisted.
        if kind in {"TELEGRAPH", "ARTICLE"} and not (kind == "TELEGRAPH" and idx < article_backfill_before):
            channel = "tele" if kind == "TELEGRAPH" else "article"
            counts["telegraph" if kind == "TELEGRAPH" else "article"]+=1
            try:
                rec=normalize_telegraph(article,idx,datetime.now(timezone.utc),channel=channel); suite.validate("raw_news",rec); suite.semantic("raw_news",rec); counts["validation_pass"]+=1
                if rec["published_at_bjt"] < publication_start and not (include_start_idx and idx == start):
                    idx += 1; batch_count += 1
                    cp.update({"last_completed_idx":idx-1,"next_idx":idx,"updated_at":_iso_z(datetime.now(timezone.utc))}); atomic_json(cp_path,cp)
                    if batch_count >= batch_target:
                        time.sleep(random.uniform(pause_min,pause_max)); batch_count=0; batch_target=random.randint(990,1010)
                    continue
                day=rec["published_at_bjt"][:10].replace("-","")
                p=Path(root)/f"data/raw_news/cls/{channel}_{day}.json"; existing=json.loads(p.read_text(encoding="utf8")) if p.exists() else []
                atomic_json(source_dir/f"{idx}.json",{"idx":idx,"articleDetail":article})
                merged={r["record_id"]:r for r in existing}; merged.setdefault(rec["record_id"],rec); atomic_json(p,list(merged.values()))
                day_files[f"{channel}_{day}"]=True
            except Exception as exc:
                counts["pending"]+=1; counts["validation_fail"]+=1; atomic_json(source_dir/f"pending_{idx}.json",{"idx":idx,"reason":str(exc),"articleDetail":article})
        elif kind=="UNKNOWN": counts["unknown"]+=1; atomic_json(source_dir/f"unknown_{idx}.json",{"idx":idx,"pageProps":page_props(data)})
        elif kind=="NETWORK_ERROR": counts["network_error"]+=1; atomic_json(source_dir/f"error_{idx}.json",{"idx":idx,"status":status,"error":error})
        elif kind=="PARSE_ERROR": counts["parse_error"]+=1; atomic_json(source_dir/f"parse_{idx}.json",{"idx":idx,"status":status,"html":body})
        elif kind=="BLOCKED": counts["blocked"]+=1; cp.update({"status":"blocked","blocked_idx":idx,"reason":f"HTTP {status}"}); atomic_json(cp_path,cp); break
        batch_count += 1
        if batch_count >= batch_target:
            time.sleep(random.uniform(pause_min,pause_max)); batch_count=0; batch_target=random.randint(990,1010)
        if kind not in {"NETWORK_ERROR","PARSE_ERROR","BLOCKED"}:
            cp.update({"last_completed_idx":idx,"next_idx":idx+1,"updated_at":_iso_z(datetime.now(timezone.utc))}); atomic_json(cp_path,cp)
        else:
            cp.update({"status":"partial","failed_idx":idx,"reason":error or kind,"updated_at":_iso_z(datetime.now(timezone.utc))}); atomic_json(cp_path,cp); break
        idx+=1
    status=cp.get("status") if cp.get("status") in {"blocked","partial"} else ("bounded_probe_complete" if counts["requests"]>=budget or idx>observed else "partial")
    cp.update({"status":status,"updated_at":_iso_z(datetime.now(timezone.utc))}); atomic_json(cp_path,cp)
    atomic_json(result_path,{"status":status,"scan_start_idx":start,"scan_end_idx":observed,"observed_max_idx":observed,"publication_start_inclusive":publication_start,"publication_end_exclusive":None,"counts":counts,"output_files":len(day_files),"request_seconds_estimate":counts["requests"]*min_interval,"finished_at":cp["updated_at"]})
    return cp

if __name__ == "__main__":
    ap=argparse.ArgumentParser(); ap.add_argument("--start-idx",type=int,default=421259); ap.add_argument("--end-idx",type=int); ap.add_argument("--request-budget",type=int,default=1000); ap.add_argument("--min-interval",type=float,default=1.0)
    ap.add_argument("--work-directory",default="data/cls_detail_scanner")
    ap.add_argument("--publication-start",default="2020-01-01T00:00:00+08:00")
    ap.add_argument("--include-start-idx",action="store_true")
    ap.add_argument("--max-interval",type=float)
    ap.add_argument("--article-backfill-before",type=int,default=0)
    ap.add_argument("--direct",action="store_true",help="Use direct HTTPS in this process when the local system proxy fails; TLS verification remains enabled")
    a=ap.parse_args()
    if a.direct:
        install_opener(build_opener(ProxyHandler({})))
    run(a.start_idx,a.request_budget,a.end_idx,min_interval=a.min_interval,max_interval=a.max_interval,work_directory=a.work_directory,publication_start=a.publication_start,include_start_idx=a.include_start_idx,article_backfill_before=a.article_backfill_before)
