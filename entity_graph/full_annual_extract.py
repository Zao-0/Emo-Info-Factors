"""Incremental extraction of retained full annuals, with per-engine caches.

Run as a file in the bundled PDF runtime. Existing pypdf caches remain intact;
new MuPDF extraction has a distinct path and an explicit engine/version receipt.
"""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime,timezone
import hashlib,json,sys,time
BASE=Path('data/entity_graph_history/2024q1_2026q2')
OUT=BASE/'full_annual_history'
sys.path.insert(0,str((BASE/'tool_runtime').resolve()))

def extract(row):
    key=row['source_key'];root=BASE/'source_cache';body=root/(key+'.body')
    result={'source_key':key,'entity_id':row['entity_id'],'report_year':row['report_year']}
    try:
        receipt=json.loads((root/(key+'.receipt.json')).read_text('utf8'))
        assert hashlib.sha256(body.read_bytes()).hexdigest()==receipt['sha256']==row['sha256']
        old=root/(key+'.pages.json')
        if old.exists():
            pages=json.loads(old.read_text('utf8'));engine='pypdf_existing_cache';version='unrecorded_original_extraction; reextraction_required';path=old
        else:
            import pymupdf
            engine='pymupdf';version=pymupdf.VersionBind;path=root/(key+'.mupdf.pages.json')
            if path.exists():pages=json.loads(path.read_text('utf8'))
            else:
                with pymupdf.open(str(body),filetype='pdf') as document:
                    pages=[page.get_text('text',sort=False) for page in document]
                path.write_text(json.dumps(pages,ensure_ascii=False),encoding='utf8')
        assert isinstance(pages,list) and all(isinstance(p,str) for p in pages)
        result.update(status='extracted',engine=engine,engine_version=version,pages=len(pages),cache_file=path.name,
            cache_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),source_sha256=receipt['sha256'],
            extracted_at=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'))
    except Exception as exc:result.update(status='unresolved',error=str(exc))
    destination=OUT/'extractions'/(key+'.json');destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return result

def main():
    done={p.stem for p in (OUT/'extractions').glob('*.json')};count=len(done)
    with ProcessPoolExecutor(max_workers=4) as pool:
        while True:
            rows=[]
            for p in (OUT/'downloads').glob('*.json'):
                if p.stem in done:continue
                try:row=json.loads(p.read_text('utf8'))
                except json.JSONDecodeError:continue # A concurrent checkpoint write is still in progress.
                if row['download_status']=='retained':rows.append(row)
                else:done.add(p.stem)
            for result in pool.map(extract,rows):
                done.add(result['source_key']);count+=1
                print(count,result['source_key'],result['status'],result.get('pages'),result.get('error',''),flush=True)
            if (OUT/'download_results.json').exists():
                expected={r['source_key'] for r in json.loads((OUT/'download_results.json').read_text('utf8')) if r['download_status']=='retained'}
                if expected<=done:break
            time.sleep(5)
    results=[json.loads(p.read_text('utf8')) for p in sorted((OUT/'extractions').glob('*.json'))]
    (OUT/'extraction_results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print({'extracted':sum(r['status']=='extracted' for r in results),'unresolved':sum(r['status']!='extracted' for r in results),
        'pages':sum(r.get('pages',0) for r in results)},flush=True)

if __name__=='__main__':main()
