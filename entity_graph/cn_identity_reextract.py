"""Re-extract every admitted proof page from original PDF bytes.

Run as a file with the bundled pypdf runtime; no production dependencies.
"""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import hashlib,json,sys

BASE=Path('data/entity_graph_history/2024q1_2026q2')

def check(anchor):
    from pypdf import PdfReader
    proof=anchor['proof'];key=proof['source_key'];path=BASE/'source_cache'/(key+'.body')
    receipt=json.loads(path.with_suffix('.receipt.json').read_text(encoding='utf8'))
    digest=hashlib.sha256(path.read_bytes()).hexdigest();assert digest==receipt['sha256']
    cached=json.loads(path.with_suffix('.pages.json').read_text(encoding='utf8'));reader=PdfReader(path)
    page_numbers=sorted({p for w in proof['witnesses'] for p in range(w['start_page'],w['page']+1)})
    hashes={}
    for page in page_numbers:
        original=reader.pages[page-1].extract_text() or ''
        assert original==cached[page-1],f'Cached extraction differs from original PDF: {key} page {page}'
        hashes[str(page)]=hashlib.sha256(original.encode('utf8')).hexdigest()
    return {'record_id':anchor['record_id'],'entity_id':anchor['entity_id'],'source_key':key,
            'source_sha256':digest,'original_page_text_hashes':hashes,'status':'passed'}

def main():
    work=BASE/(sys.argv[1] if len(sys.argv)>1 else 'production_work_v14')
    destination=work/'cn_identity_page_validation.json'
    if destination.exists():raise RuntimeError('Never overwrite completed raw-page validation')
    anchors=json.loads((work/'registered_identity_anchors.json').read_text(encoding='utf8'))
    with ProcessPoolExecutor(max_workers=4) as pool:
        results=[]
        for result in pool.map(check,anchors):results.append(result);print(len(results),result['source_key'],'passed',flush=True)
    report={'status':'passed','proof_records':len(results),'original_pdf_pages':sum(len(r['original_page_text_hashes']) for r in results),'results':results}
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print({k:v for k,v in report.items() if k!='results'},flush=True)

if __name__=='__main__':main()
