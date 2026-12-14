"""Run with the bundled pypdf runtime; extraction cache, not admission."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import json,sys,time
BASE=Path('data/entity_graph_history/2024q1_2026q2')
def extract(path):
    from pypdf import PdfReader
    path=Path(path);out=path.with_suffix('.pages.json')
    if out.exists():return path.stem,'cached'
    try:
        reader=PdfReader(path);pages=[p.extract_text() or '' for p in reader.pages]
        out.write_text(json.dumps(pages,ensure_ascii=False),encoding='utf8')
        return path.stem,len(pages)
    except Exception as e:return path.stem,{'error':str(e)}
def main():
    done=set();watch='--watch' in sys.argv
    while True:
        paths=[p for p in (BASE/'source_cache').glob('cninfo_pdf_*.body') if p not in done and not p.with_suffix('.pages.json').exists()]
        with ProcessPoolExecutor(max_workers=4) as pool:
            for key,status in pool.map(extract,paths):print(key,status,flush=True)
        done.update(paths)
        if not watch or (BASE/'expansion_20260923/cninfo_downloads.json').exists():break
        time.sleep(8)
if __name__=='__main__':main()
