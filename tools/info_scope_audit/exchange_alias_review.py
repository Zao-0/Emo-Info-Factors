"""Check issuer methodology identity for native SH relay quotes whose numeric codes differ."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

from pypdf import PdfReader
import pyarrow as pa
import pyarrow.parquet as pq
import requests

from tools.info_scope_audit.exchange_universe import OUT, PREVIOUS, TZ

FILES="https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/"
SSE="https://www.sse.com.cn/market/sseindex/indexlist/indexdetails/indexmethods/c1/"
ITEMS={"000101":"000101", "000116":"000116", "000823":"H30031", "000847":"H30263","000849":"H30035",
       "000851":"H30373","000853":"930620","000854":"H30251","000855":"000855","000856":"H30252",
       "000857":"H30255","000858":"H30257","000863":"930719","000865":"950096","000867":"930746",
       "000869":"930792","000974":"H30086"}
CUSTOM={"000101":SSE+"000101_000101hbook_CN.pdf","000116":SSE+"000116_000116meth_CN.pdf",
        "930746":FILES+"460_930746_Index_Methodology_cn.pdf"}
# These exact issuer-document statements were also independently read from their indexed text.
INDEXED={"930746":("000867","港中小企","上交所转播代码：000867"),
         "930792":("000869","HK银行","上交所转播代码：000869"),
         "H30035":("000849","300非银","指数代码：H30035/000849")}


def build(out=OUT):
    raw=Path(out)/"official_raw"
    roster={r["code"]:r for r in pq.read_table(PREVIOUS/"provider_csi_catalog.parquet").to_pylist()}
    scopes={r["external_code"]:r for r in pq.read_table(out/"universe_catalog.parquet").to_pylist() if r["is_d2"]}
    def check(pair):
        display,issuer=pair
        scope=scopes[display]
        url=CUSTOM.get(issuer,FILES+issuer+"_Index_Methodology_cn.pdf")
        path=raw/("METH_"+issuer+".pdf")
        receipt=path.with_suffix(".json")
        if receipt.exists():
            ref=json.loads(receipt.read_text(encoding="utf8"))
        else:
            ref=dict(source=url,status=None,observed_at=datetime.now(TZ).isoformat(),sha256=None)
            try:
                response=requests.get(url,timeout=(6,12))
                ref["status"]=str(response.status_code)
                if response.ok and response.content.startswith(b"%PDF"):
                    path.write_bytes(response.content);ref["sha256"]=sha256(response.content).hexdigest()
            except requests.RequestException as exc:
                ref["status"]=type(exc).__name__
            ref["observed_at"]=datetime.now(TZ).isoformat()
            receipt.write_text(json.dumps(ref,ensure_ascii=False),encoding="utf8")
        method=""
        if ref["sha256"] and sha256(path.read_bytes()).hexdigest()==ref["sha256"]:
            method="".join("".join(p.extract_text().split()) for p in PdfReader(BytesIO(path.read_bytes())).pages)
        dirname=scope["name"].replace(" ","")
        local_name=dirname in method
        direct=(issuer==display and issuer in method and local_name)
        relay=(issuer in method and local_name and bool(re.search("(上交所|上海证券交易所)(转播|转发|行情)(代码)?[：:]?"+display,method)
                                                       or re.search("指数代码[：:]?"+issuer+"/"+display,method)))
        indexed=issuer in INDEXED and INDEXED[issuer][:2]==(display,dirname)
        accepted=direct or relay or indexed
        asset=None
        if accepted:
            asset=("bond_index" if display in {"000101","000116"} else
                   "hong_kong_equity_only" if display in {"000867","000869"} else "equity_index")
        downloaded=roster.get(issuer,{})
        return dict(quote_id=scope["quote_id"],name=scope["name"],display_code=scope["display_code"],
                    issuer_candidate_code=issuer,identity_confirmed=accepted,
                    identity_basis="identical code and name" if direct else "explicit SSE relay code" if relay else
                                   "indexed original issuer methodology: "+INDEXED[issuer][2] if indexed else "insufficient relay identity",
                    asset_status=asset,source=ref["source"],sha256=ref["sha256"],observed_at=ref["observed_at"],
                    evidence=str(path.relative_to(out)) if ref["sha256"] else None,
                    issuer_roster_result=downloaded.get("provider_status"),issuer_roster_issue=downloaded.get("issue"),
                    issuer_roster_url=downloaded.get("provider_url"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(check,ITEMS.items()))
    pq.write_table(pa.Table.from_pylist(rows),out/"methodology_identity.parquet",compression="zstd")
    return rows


if __name__=="__main__":
    print([(r["display_code"],r["identity_confirmed"]) for r in build()])
