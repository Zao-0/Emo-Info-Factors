"""Re-extract admitted note and issuer identity pages from immutable PDF bytes.

Run this file with the bundled pypdf runtime.
"""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import hashlib,json,sys
BASE=Path('data/entity_graph_history/2024q1_2026q2')

def check(row):
    from pypdf import PdfReader
    key=row['source_key'];path=BASE/'source_cache'/(key+'.body')
    receipt=json.loads(path.with_suffix('.receipt.json').read_text(encoding='utf8'))
    digest=hashlib.sha256(path.read_bytes()).hexdigest();assert digest==receipt['sha256']
    cached=json.loads(path.with_suffix('.pages.json').read_text(encoding='utf8'));reader=PdfReader(path)
    numbers=set(range(1,min(20,len(cached))+1))
    numbers|={p for s in row['statements'] for p in range(s['note_start_page'],s['note_end_page']+1)}
    hashes={}
    for page in sorted(numbers):
        original=reader.pages[page-1].extract_text() or ''
        assert original==cached[page-1],f'Original PDF mismatch: {key} page {page}'
        hashes[str(page)]=hashlib.sha256(original.encode('utf8')).hexdigest()
    return {'record_id':row['record_id'],'entity_id':row['entity_id'],'source_key':key,
        'source_sha256':digest,'original_page_text_hashes':hashes,'status':'passed'}

def main():
    work=BASE/(sys.argv[1] if len(sys.argv)>1 else 'production_work_v15')
    destination=work/'principal_activity_page_validation.json'
    if destination.exists():raise RuntimeError('Never overwrite completed validation')
    rows=json.loads((work/'principal_activity_admission.json').read_text('utf8'))['admissions']
    with ProcessPoolExecutor(max_workers=4) as pool:
        results=[]
        for row in pool.map(check,rows):
            results.append(row);print(len(results),row['source_key'],'passed',flush=True)
    report={'status':'passed','proof_records':len(results),
        'original_pdf_pages':sum(len(r['original_page_text_hashes']) for r in results),'results':results}
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print({k:v for k,v in report.items() if k!='results'},flush=True)

if __name__=='__main__':main()
