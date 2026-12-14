"""Independently regenerate admitted original-page text with its recorded engine."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import hashlib,json,sys
BASE=Path('data/entity_graph_history/2024q1_2026q2')
sys.path.insert(0,str((BASE/'tool_runtime').resolve()))

def check(row):
    key=row['source_key'];root=BASE/'source_cache';body=root/(key+'.body');meta=row['extraction']
    receipt=json.loads((root/(key+'.receipt.json')).read_text('utf8'))
    assert hashlib.sha256(body.read_bytes()).hexdigest()==receipt['sha256']==meta['source_sha256']
    cache=root/meta['cache_file'];assert hashlib.sha256(cache.read_bytes()).hexdigest()==meta['cache_sha256']
    pages=json.loads(cache.read_text('utf8'))
    numbers=set(range(1,min(20,len(pages))+1))|{p for s in row['statements'] for p in range(s['note_start_page'],s['note_end_page']+1)}
    if meta['engine']=='pymupdf':
        import pymupdf
        assert pymupdf.VersionBind==meta['engine_version']
        document=pymupdf.open(str(body),filetype='pdf');extract=lambda p:document[p-1].get_text('text',sort=False)
    else:
        from pypdf import PdfReader
        document=PdfReader(body);extract=lambda p:document.pages[p-1].extract_text() or ''
    hashes={}
    for p in sorted(numbers):
        text=extract(p);assert text==pages[p-1],(key,p)
        hashes[str(p)]=hashlib.sha256(text.encode('utf8')).hexdigest()
    if meta['engine']=='pymupdf':document.close()
    return {'record_id':row['record_id'],'source_key':key,'entity_id':row['entity_id'],
        'source_sha256':receipt['sha256'],'engine':meta['engine'],'original_page_text_hashes':hashes,'status':'passed'}

def main():
    work=BASE/'production_work_v16';destination=work/'full_annual_page_validation.json'
    if destination.exists():raise RuntimeError('Completed validation is immutable')
    rows=json.loads((work/'full_annual_activity_admission.json').read_text('utf8'))['admissions']
    with ProcessPoolExecutor(max_workers=4) as pool:results=list(pool.map(check,rows))
    report={'status':'passed','proof_records':len(results),'original_pdf_pages':sum(len(r['original_page_text_hashes']) for r in results),'results':results}
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print({k:v for k,v in report.items() if k!='results'},flush=True)

if __name__=='__main__':main()
