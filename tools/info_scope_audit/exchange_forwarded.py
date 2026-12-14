"""Verify issuer identities and dated constituents for Shenzhen-forwarded CNI quotes."""
import argparse
import hashlib
import html
import io
import json
import re
from pathlib import Path

import pandas as pd

from tools.info_scope_audit.exchange_provider import Archive, DAY, DEFAULT_OUT, current_cni_period
from tools.info_scope_audit.provider_index import stock_symbol


NOTICE = "https://www.cnindex.com.cn/zh_information/notices_news/2021/202107/t20210719_17406.html?act_menu=2"
CURRENCY = "https://www.cnindex.com.cn/zh_information/notices_news/2021/202104/t20210426_17296.html?act_menu=2"
DOWNLOAD = "https://www.cnindex.com.cn/sample-detail/download"
ADJUSTMENTS = "https://www.cnindex.com.cn/sample-detail/download-adjustment"
BAY_RULES = "https://www.cnindex.com.cn/docs/gz_980001.pdf"


def cells(notice):
    rows = re.findall(r"<tr\b[^>]*>(.*?)</tr>", notice.decode("utf8"), re.I | re.S)
    for row in rows:
        content = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)
        yield [re.sub(r"\s+", "", html.unescape(re.sub("<[^>]+>", "", s))) for s in content]


def build(out, offline=False):
    archive = Archive(out, offline)
    notice, alias_receipt = archive.fetch("FORWARD_20210719.html", NOTICE, NOTICE)
    currency, currency_receipt = archive.fetch("FORWARD_20210426.html", CURRENCY, CURRENCY)
    names = {r[1]: r[2] for r in cells(currency) if len(r) >= 4 and re.fullmatch(r"\d{6}", r[1])}
    aliases = [r[:4] for r in cells(notice) if len(r) >= 4 and re.fullmatch(r"988\d{3}", r[0])]
    if len(aliases) != 5 or len(names) != 4:
        raise ValueError("Official forwarding or denomination table has changed")
    parent = pd.read_parquet(out / "official_members.parquet",
                             filters=[("code", "=", "399006"), ("effective_date", "=", DAY)])
    expected = set(parent.loc[parent.index_level_member, "security_code"])
    if len(expected) != 100:
        raise ValueError("Missing dated SZSE ChiNext base index")
    parent_receipt = pd.read_parquet(out / "official_catalog.parquet", filters=[("code", "=", "399006")]).iloc[0]
    _, bay_receipt = archive.fetch("FORWARD_bay_method.pdf", BAY_RULES, BAY_RULES)
    catalog, members = [], []
    universe = pd.read_parquet(out / "universe_catalog.parquet").set_index("quote_id")
    for forwarded, short_name, original, name in aliases:
        quote_id = "32:" + forwarded
        if universe.loc[quote_id, "name"] != short_name:
            raise ValueError(f"Forwarded name mismatch for {quote_id}")
        denomination = original in names
        if denomination and names[original] != name:
            raise ValueError(f"Currency notice disagrees with the forwarding notice for {original}")
        body, receipt = archive.fetch(f"FORWARD_{original}.xls", DOWNLOAD, NOTICE,
                                      params={"indexcode": original})
        with pd.ExcelFile(io.BytesIO(body)) as book:
            sheet, = book.sheet_names
            if not re.fullmatch(original+r"_cons_\d{4}-\d{2}-\d{2}", sheet):
                raise ValueError(f"Wrong sample workbook for {original}")
            df = book.parse(sheet, dtype=str)
        changes, adjustments = archive.fetch(f"FORWARD_history_{original}.xlsx", ADJUSTMENTS, NOTICE,
                                             params={"indexcode": original})
        start, end, period_rows, _ = current_cni_period(changes, original)
        period_codes = {r["security_code"] for r in period_rows}
        if len(period_codes) != len(period_rows) or any(not r["security_name"] for r in period_rows):
            raise ValueError(f"Incomplete or duplicate interval records for {original}")
        dates = df["日期"].drop_duplicates().tolist()
        as_of = dates[0] if len(dates) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(dates[0])) else None
        raw = set(df["样本代码"])
        named_unique = (len(df) > 0 and len(raw) == len(df) and df["样本简称"].notna().all()
                        and df["样本代码"].str.fullmatch(r"\d{5,6}", na=False).all())
        full_size = len(df) == 100 and bool(named_unique)
        agrees = (raw == expected) if denomination and named_unique else None
        same_period = raw == period_codes
        verified = bool(as_of and start <= as_of <= DAY and full_size and same_period
                        and (not denomination or agrees is True))
        semantic_status = ("verified_effective_interval" if verified
                           else "dated_prior_full" if full_size and as_of and as_of < DAY
                           else "verify_roster")
        receipts = [receipt, adjustments, alias_receipt, currency_receipt if denomination else bay_receipt]
        hashes = {r["raw_path"]: r["sha256"] for r in receipts}
        observed = max(r["observed_at"] for r in receipts)
        if denomination:
            hashes.update(json.loads(parent_receipt.raw_hashes))
            observed = max(observed, parent_receipt.available_at)
        bundle = json.dumps(hashes, sort_keys=True)
        catalog.append(dict(quote_id=quote_id, issuer_code=original, issuer_name=name,
                            currency_variant=denomination, status=semantic_status, source_as_of=as_of,
                            effective_date=DAY if verified else None, period_start=start, period_end=end,
                            interval_member_count=len(period_rows), same_as_interval=same_period,
                            observed_at=observed, native_count=len(df), sha256=hashlib.sha256(bundle.encode()).hexdigest(),
                            raw_hashes=bundle, adjustment_source=adjustments["url"],
                            adjustment_evidence=adjustments["raw_path"], spot_sha256=receipt["sha256"],
                            source=receipt["url"], evidence=receipt["raw_path"],
                            identity_source=alias_receipt["raw_path"], identity_sha256=alias_receipt["sha256"],
                            currency_source=currency_receipt["raw_path"] if denomination else None,
                            same_as_dated_parent=agrees, parent_business_date=DAY if denomination else None,
                            missing_vs_parent=",".join(sorted(expected - raw)) if denomination and named_unique else None,
                            extra_vs_parent=",".join(sorted(raw - expected)) if denomination and named_unique else None))
        if named_unique:
            for code, label in df[["样本代码", "样本简称"]].itertuples(index=False, name=None):
                symbol = stock_symbol(code, "")
                if not denomination and re.fullmatch(r"\d{5}", code):
                    symbol = code + ".HK"
                if not symbol or (denomination and not re.fullmatch(r"30\d{4}", code)):
                    raise ValueError(f"Unexpected equity for {original}: {code}")
                members.append(dict(quote_id=quote_id, symbol=symbol, member_name=label))
    pd.DataFrame(catalog).to_parquet(out / "forwarded_catalog.parquet", index=False)
    pd.DataFrame(members).to_parquet(out / "forwarded_members.parquet", index=False)
    print(pd.DataFrame(catalog)[["quote_id", "issuer_code", "source_as_of", "native_count", "status",
                                  "same_as_dated_parent"]].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    build(args.out, args.offline)
