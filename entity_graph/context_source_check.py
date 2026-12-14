"""Run with bundled PDF/spreadsheet Python; read-only original-source checks."""
import hashlib,io,json,sys,os
from pathlib import Path
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/entity_graph_history/2024q1_2026q2'
OUT=BASE/os.environ.get('FINLM_02A_CONTEXT','gap_fill_20261026_v2')
sys.path.insert(0,str(BASE/'tool_runtime'))
import pymupdf
import openpyxl

def read(p):return json.loads(p.read_text(encoding='utf8'))

def main():
    d=read(OUT/'hkex_current_directory.json');raw=(BASE/'source_cache/hkex_full_securities_20261026.body').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==d['source_sha256']
    w=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    declared_rows=w.active.max_row
    # This official file's dimension is A1:R8, despite 16,887 physical rows.
    # Streaming with the declared dimension silently loses almost all records.
    w.active.reset_dimensions();rows=list(w.active.values);head=rows[2]
    assert head[0]=='Stock Code' and head[16]=='Trading Currency' and rows[1][0]==d['as_of_text']
    securities=[dict(zip(head,r)) for r in rows[3:] if r[0] and str(r[0]).isdigit()]
    equities=[r for r in securities if r['Category']=='Equity']
    assert equities==d['rows'] and len(securities)==d['all_security_rows'] and len(equities)==d['equity_rows']
    assert len({r['Stock Code'] for r in securities})==len(securities)
    checked=0
    for key in ['cninfo_pdf_1217714357','oregon_intel_20240320']:
        body=BASE/'source_cache'/(key+'.body');receipt=read(BASE/'source_cache'/(key+'.receipt.json'))
        assert hashlib.sha256(body.read_bytes()).hexdigest()==receipt['sha256']
        doc=pymupdf.open(body);assert [p.get_text() for p in doc]==read(OUT/(key+'.pages.json'));checked+=len(doc)
    report={'status':'passed','checked_at':datetime.now(timezone.utc).isoformat(),
        'hkex_declared_rows':declared_rows,'hkex_physical_rows':len(rows),'security_rows':len(securities),
        'equity_rows':len(equities),'original_pdf_pages_reextracted':checked,
        'pymupdf_version':pymupdf.VersionBind,'current_directory_not_historical_membership':True}
    (OUT/'original_source_validation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8');print(report)

if __name__=='__main__':main()
