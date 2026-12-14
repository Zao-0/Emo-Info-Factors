"""Resolve 21 relayed, initially unidentified or conflicting THS rosters from frozen receipts."""
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

from tools.info_scope_audit.exchange_provider import DAY, current_cni_period, szse
from tools.info_scope_audit.provider_index import stock_symbol
from workspace_paths import PROJECT_ROOT


OUT = PROJECT_ROOT / "data/info_scope_audit/20261125_gap_review"
PREVIOUS = OUT.parent / "20261125_exchange"
RAW = OUT / "misc_raw"
EXCHANGE_RAW = PREVIOUS / "official_raw"
CSI_ALIAS = {
    "000170": "950090", "000823": "H30031", "000847": "H30263", "000849": "H30035",
    "000851": "H30373", "000853": "930620", "000854": "H30251", "000855": "000855",
    "000856": "H30252", "000857": "H30255", "000858": "H30257", "000863": "930719",
    "000865": "950096", "000974": "H30086", "399901": "000901",
}


def short(path):
    return str(path.relative_to(PROJECT_ROOT)).replace("\\", "/")


def receipt(path):
    suffix = ".json" if path.parent.name == "sse_baifa_raw" else ".receipt.json"
    item = json.loads(path.with_name(path.name + suffix).read_bytes())
    if item["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError(f"Hash mismatch for {path}")
    return {**item, "raw_path": short(path)}


def compact(value):
    return "".join(str(value).split()).casefold()


class FrozenSZSE:
    def fetch(self, key, url, referer, params):
        code = params["ZSDM"]
        path = EXCHANGE_RAW / key if key.endswith(".json") else RAW / f"{code}_szse.xlsx"
        rec = receipt(path)
        if f"ZSDM={code}" not in rec["url"] or "1747_zs" not in rec["url"]:
            raise ValueError(f"Bad source for {key}")
        return path.read_bytes(), rec


def csi(scope, quote):
    code = scope.external_code
    issuer = CSI_ALIAS[code]
    daily = RAW / f"{issuer}_daily.json"
    workbook = RAW / f"{issuer}_cons.xls"
    vendor = RAW / "rq_50AH.html"
    evidence = [daily, workbook, vendor]
    timeline = json.loads(daily.read_bytes())["data"]
    prior, today = timeline
    if [prior["tradeDate"], today["tradeDate"]] != ["20261124", "20261125"] or today["indexCode"] != issuer:
        raise ValueError(f"Time series identity mismatch for {issuer}")
    venue = "XSHG" if scope.quote_market == "16" else "XSHE"
    match = re.search(r"<tr><td>" + code + r"\." + venue + r"</td><td>([^<]*)</td><td>([^<]*)</td>",
                      vendor.read_text(encoding="utf8"))
    if not match or compact(match[2]) != compact(today["indexNameCnAll"]):
        raise ValueError(f"Full index name does not agree for {code}/{issuer}")
    if {compact(match[1]), compact(scope.name), compact(today["indexNameCn"])} != {compact(scope.name)}:
        raise ValueError(f"Short name mismatch for {code}")
    def d(x):
        return Decimal(str(x))
    confirmed = [field for field, key in (("开盘", "open"), ("最高", "high"), ("最低", "low"), ("现价", "close"))
                 if d(quote[field]) == d(today[key])]
    if (d(quote["现价"]) - d(quote["涨跌"]) != d(prior["close"])
            or not {"开盘", "最高", "最低"} <= set(confirmed) or ("现价" not in confirmed and code != "000170")):
        raise ValueError(f"Daily prices do not identify {issuer} as the relayed quote for {code}")
    n = int(today["consNumber"])
    reason = "两日独立行情、显示代码对应的指数全称匹配，编制方当日逐券名单与当日样本总数相符。"
    details = dict(issuer_code=issuer, official_full_name=today["indexNameCnAll"], quote_match=confirmed,
                   quote_close=quote["现价"], official_close=today["close"], expected_count=n)
    if code == "000170":
        reason += "跨市场行情昨收及今开、高、低匹配，当日客户端与编制方收盘点位相差0.99。"
    # The client export and its local receipt identify the displayed venue and code.
    if receipt(workbook)["status"] != 200:
        if issuer == "H30373":
            public = OUT / "sse_baifa_raw"
            feature = json.loads((public/"issuer_feature.json").read_bytes())["data"]
            materials = json.loads((public/"materials_H30373.json").read_bytes())["data"]
            if ((feature["indexCode"], feature["tradeDate"], feature["consNum"]) != (issuer, "20261125", n)
                    or materials["样本列表"] is not None or materials["样本权重"] is not None):
                raise ValueError("Inspect updated BaiFa constituent coverage")
            method = compact("".join(page.extract_text() for page in PdfReader(public/"issuer_method.pdf").pages))
            if any(compact(key) not in method for key in ("指数代码：H30373", "上交所转播代码：000851", "同中证全指指数的样本空间")):
                raise ValueError("Issuer methodology does not confirm market, code and equity selection space")
            evidence.extend([public/"issuer_feature.json", public/"materials_H30373.json", public/"issuer_method.pdf"])
            details.update(asset_class="股票指数", selection_universe="中证全指指数样本空间", relay_confirmed_in_issuer_method=True)
            return [], "编制方案明确H30373及沪市转播码000851，选样空间同中证全指。当日官方记录确认100只样本，样本列表和权重下载链接均为空，逐券文件返回404。", evidence, details
        return [], "原码、全称及当日行情已核实，编制方逐券文件返回404。", evidence, details
    t = pd.read_excel(workbook, dtype=str)
    if (set(t["日期Date"]) != {"20261125"} or set(t["指数代码 Index Code"]) != {issuer}
            or set(map(compact, t["指数名称 Index Name"])) != {compact(today["indexNameCn"])} or len(t) != n):
        raise ValueError(f"Inconsistent constituent report for {issuer}")
    rows = []
    for raw, name, exchange in t[["成份券代码Constituent Code", "成份券名称Constituent Name", "交易所Exchange"]].itertuples(index=False, name=None):
        if exchange in {"香港联合交易所", "香港证券交易所", "香港交易所"}:
            match = re.fullmatch(r"(\d{1,5})(?:\.HK)?", raw)
            symbol = match[1].zfill(5)+".HK" if match else None
        else:
            symbol = stock_symbol(raw, exchange)
        if not symbol or pd.isna(name):
            raise ValueError(f"Unknown security identity: {raw} {exchange}")
        rows.append({"symbol": symbol, "security_name": name})
    return rows, reason, evidence, details


def cash_sz(scope, cni_menu):
    c = scope.external_code
    config, menu = RAW / (c+"_config.json"), RAW / "cni_menu.json"
    cfg = json.loads(config.read_bytes())["data"]
    listed = cni_menu[c]
    if cfg["indexcode"] != c or listed["indexfullcname"] != cfg["indexfullcname"]:
        raise ValueError(f"Unverified CNI identity for {c}")
    meta, members = szse(FrozenSZSE(), c, identity_name=cfg["indexfullcname"], expected_count=int(listed["samplesize"]))
    rows = [{"symbol": r["symbol"], "security_name": r["security_name"]} for r in members if r["index_level_member"]]
    evidence = [menu, config, EXCHANGE_RAW / ("SZSE_"+c+".json"), RAW / (c+"_szse.xlsx")]
    details = dict(issuer_code=c, official_full_name=cfg["indexfullcname"], expected_count=int(listed["samplesize"]))
    reason = "深交所原报表标题缺简称。报告代码及业务日、国证目录身份、正式计点标志、下载全表与公布总数均核实。"
    if c == "399428":
        spot, page = RAW / (c+"_spot.xls"), RAW / (c+"_samples.json")
        period, rules = RAW / (c+"_period.xls"), RAW / "cni_399428_method.pdf"
        pub = json.loads(page.read_bytes())["data"]
        active = {r["security_code"] for r in members if r["index_level_member"]}
        tl = pd.read_excel(spot, dtype=str)
        if not (len(active) == len(tl) == pub["total"] == len(pub["rows"])
                and {r["seccode"] for r in pub["rows"]} == set(tl["样本代码"]) == active
                and set(tl["日期"]) == {DAY} == {r["dateStr"] for r in pub["rows"]}):
            raise ValueError("Dated SZSE and CNI reports have different baskets")
        start, end, past, _ = current_cni_period(period.read_bytes(), c)
        halfyear = {r["security_code"] for r in past}
        details.update(stale_from=start, stale_to=end, only_in_period=sorted(halfyear-active),
                       only_in_current=sorted(active-halfyear))
        reason = "正式方案按月调样。11月25日深交所计点全表与国证当日具名全表100只一致，半年区间清单各侧差53只。"
        evidence.extend([spot, page, rules, period])
    if len(rows) != meta["index_level_count"] or not all(r["symbol"] for r in rows):
        raise ValueError(f"Invalid index-level projection for {c}")
    return rows, reason, evidence, details


def usd(scope, cni_menu):
    issuer = {"988007": "970007", "988107": "470007"}[scope.external_code]
    period = EXCHANGE_RAW / ("FORWARD_history_"+issuer+".xlsx")
    spot = EXCHANGE_RAW / ("FORWARD_"+issuer+".xls")
    detail = RAW / (issuer+"_samples.json")
    alias = EXCHANGE_RAW / "FORWARD_20210719.html"
    start, end, chosen, _ = current_cni_period(period.read_bytes(), issuer)
    rev = pd.read_excel(period, dtype=str)
    c = rev[(rev["开始日期"] == start) & (rev["结束日期"] == end) & (rev["样本代码"] == "300012")]
    table = pd.read_excel(spot, dtype=str)
    detail_data = json.loads(detail.read_bytes())["data"]
    codes = {r["security_code"] for r in chosen}
    if (c["调整类型"].tolist() != ["-"] or len(codes) != len(chosen) or "300012" in codes or
            len(codes) != len(table) or len(codes) != detail_data["total"] or len(codes) != len(detail_data["rows"])
            or codes != set(table["样本代码"]) or codes != {r["seccode"] for r in detail_data["rows"]}):
        raise ValueError(f"Explicit deletion or exact index-specific sets not verified for {issuer}")
    dates = set(table["日期"])
    if len(dates) != 1 or not start <= next(iter(dates)) <= DAY <= end:
        raise ValueError("Reference roster falls outside the effective revision")
    forwarded = pd.read_parquet(PREVIOUS / "forwarded_catalog.parquet").set_index("quote_id").loc[scope.quote_id]
    if forwarded.issuer_code != issuer or forwarded.identity_sha256 != receipt(alias)["sha256"]:
        raise ValueError("Forwarding notice checksum mismatch")
    details = dict(issuer_code=issuer, expected_count=detail_data["total"], summary_directory_count=cni_menu[issuer]["samplesize"],
                   explicit_deletion="300012.SZ", effective_from=start, effective_through=end, cash_report_as_of=next(iter(dates)))
    return ([dict(symbol=r["symbol"], security_name=r["security_name"]) for r in chosen],
            "两种美元序列的各自生效调样表明确调出300012；明细总数、全表与区间逐券相同，共99只。无名单业务日的汇总目录仍列100，保留差异。",
            [period, spot, detail, alias, RAW/"cni_menu.json"], details)


def build():
    data = pd.read_parquet(PREVIOUS / "index_catalog.parquet")
    target = data[data.status.isin(["no_roster", "parent_check_failed", "interval_check_failed"])]
    export = PREVIOUS / "同花顺沪深京指数_客户端全量导出.tsv"
    quotes = pd.read_csv(export, dtype=str, sep="\t", encoding="gb18030").set_index("代码")
    native = pd.read_parquet(PREVIOUS/"universe_catalog.parquet").set_index("quote_id")
    catalog = json.loads((RAW/"cni_menu.json").read_bytes())["data"]
    if len(catalog["rows"]) != catalog["total"]:
        raise ValueError("Incomplete CNI directory")
    cni_menu = {r["indexcode"]:r for r in catalog["rows"]}
    decisions, edges = [], []
    for scope in target.itertuples():
        if scope.external_code in CSI_ALIAS:
            rows, reason, files, details = csi(scope, quotes.loc[scope.display_code])
        elif scope.external_code.startswith("988"):
            rows, reason, files, details = usd(scope, cni_menu)
        else:
            rows, reason, files, details = cash_sz(scope, cni_menu)
        recs = [receipt(f) for f in files]
        hashes = {r["raw_path"]: r["sha256"] for r in recs}
        hashes[short(export)] = hashlib.sha256(export.read_bytes()).hexdigest()
        ts = max([r["observed_at"] for r in recs]+[native.loc[scope.quote_id,"display_recorded_at"]])
        if ts[:10] != DAY or len({r["symbol"] for r in rows}) != len(rows):
            raise ValueError(f"Scope failed temporal or unique-member check: {scope.quote_id}")
        payload = json.dumps(hashes, ensure_ascii=False, sort_keys=True)
        decisions.append(dict(quote_id=scope.quote_id, decision="verified" if rows else "unresolved",
             asset_status="equity_index_currency_variant" if scope.external_code.startswith("988") else "equity_index",
             reason=reason, as_of=DAY if rows else None, observed_at=ts, source=" | ".join(r["url"] for r in recs),
             sha256=hashlib.sha256(payload.encode()).hexdigest(), evidence=payload, native_count=len(rows) if rows else None,
             verification=json.dumps(details, ensure_ascii=False, sort_keys=True)))
        edges.extend(dict(quote_id=scope.quote_id, **r) for r in rows)
    if len(decisions) != 21:
        raise ValueError("Unexpected original set")
    pd.DataFrame(decisions).to_parquet(OUT/"misc_decisions.parquet", index=False)
    pd.DataFrame(edges).to_parquet(OUT/"misc_members.parquet", index=False)
    print(pd.DataFrame(decisions)[["quote_id", "decision", "native_count"]].to_string(index=False))


if __name__ == "__main__":
    build()
