"""Development replay: assign news to trading noons by the timestamp printed by the publisher."""
import argparse
from bisect import bisect_left
import json
from pathlib import Path
from shutil import copyfile

import pandas as pd
import pyarrow.parquet as pq

from tools.info_factor_demo.monthly_carry import FINAL as RECEIPT_RELEASE
from tools.info_factor_demo.monthly_replay import BASE, digest, publish
from workspace_paths import PROJECT_ROOT


FINAL = BASE.parent / "demo_20261026_20261125_news_publication_v6"


def window_bounds(days):
    calendar = json.loads((PROJECT_ROOT/"config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
    rows = []
    for day in sorted(days):
        i = bisect_left(calendar, day)
        if i==0 or i==len(calendar) or calendar[i]!=day:
            raise ValueError(f"Missing trading session {day}")
        rows.append((day,pd.Timestamp(calendar[i-1]+"T12:00:00+08:00"),pd.Timestamp(day+"T12:00:00+08:00")))
    return pd.DataFrame(rows,columns=["trade_date","start_at","cutoff"])


def reference_files(source):
    return sorted([*source.glob("noon_*.parquet"), *source.glob("monthly_emotion_*.parquet"),
                   source/"noon_roster_receipts.json"])


def verify_reference(stage):
    source = RECEIPT_RELEASE
    for original in reference_files(source):
        if digest(stage/original.name)!=digest(original):
            raise ValueError(f"Changed reference or emotion source {original.name}")
    panel = "stock_info_daily.parquet"
    columns = [n for n in pq.read_schema(source/panel).names if n.startswith("EMO_") or n in ("trade_date","stock_id")]
    old = pd.read_parquet(source/panel,columns=columns).set_index(["trade_date","stock_id"]).sort_index()
    new = pd.read_parquet(stage/panel,columns=columns).set_index(["trade_date","stock_id"]).sort_index()
    pd.testing.assert_frame_equal(new,old,check_exact=True)
    return dict(membership_and_emotion_inputs_match_v5=True,all_emotion_panel_cells_match_v5=True)


def compare(stage, prior, manifest):
    docs = pd.read_parquet(stage/"monthly_news_documents.parquet")
    prev = pd.read_parquet(prior/"monthly_news_documents.parquet")
    obs = pd.read_parquet(stage/"monthly_news_observations.parquet")
    daily = window_bounds(manifest["sessions"]).set_index("trade_date")
    docs = docs.join(daily,on="trade_date",validate="m:1")
    received = pd.to_datetime(docs.content_available_at,utc=True,format="mixed")
    docs["late"] = received.ge(docs.cutoff)
    docs["same_morning"] = pd.to_datetime(docs.published_at,utc=True,format="mixed").dt.tz_convert(
        "Asia/Shanghai").dt.strftime("%Y-%m-%d").eq(docs.trade_date)
    data = pd.DataFrame(index=daily.index)
    data["本窗口按发布时间归入的原文数"] = docs.groupby("trade_date").document_id.nunique()
    data["其中当日零时起至午前发布"] = docs.groupby("trade_date").same_morning.sum()
    data["其中对应版本在截止后才收到"] = docs.groupby("trade_date").late.sum()
    data["原收件版在本窗口新入库原文数"] = prev.groupby("trade_date").document_id.nunique()
    mapped = obs[obs.status.eq("mapped")].explode("document_ids")
    data["有个股接收的原文数"] = mapped.groupby("trade_date").document_ids.nunique()
    links = pd.read_parquet(stage/"monthly_news_links.parquet",columns=["trade_date","stock_id","scope_type"])
    data["直接映射不同股票数"] = links[links.scope_type.isin(["stock","self"])].groupby("trade_date").stock_id.nunique()
    data.fillna(0).astype(int).to_csv(stage/"新闻发布时间逐日对照.csv",encoding="utf-8-sig",index_label="交易日")
    manifest.update(news_clock="publisher_timestamp",emotion_clock="historical_availability",
                    reference_policy="last_known_at_noon",reference_release=prior.name,
                    reference_manifest_sha256=digest(prior/"manifest.json"),
                    news_documents_received_after_window=int(docs.late.sum()))


def build(stage, output, prepared=False):
    stage, output = Path(stage), Path(output)
    if output.exists():
        raise FileExistsError(output)
    stage.mkdir(parents=True,exist_ok=True)
    if not prepared:
        from tools.info_factor_demo import news_publication
        for original in reference_files(RECEIPT_RELEASE):
            copyfile(original,stage/original.name)
        news_publication.build(stage,BASE)
    from tools.info_factor_demo.publication_review import build as build_review
    build_review(stage)
    return publish(stage,output,publication_from=RECEIPT_RELEASE)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=FINAL)
    parser.add_argument("--assemble-existing-inputs",action="store_true")
    args = parser.parse_args()
    result = build(args.stage,args.output,args.assemble_existing_inputs)
    print(f"{args.output} | {result['stock_rows']} stock-days")
