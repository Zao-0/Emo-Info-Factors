"""Incremental original PDF extraction, run as a file with bundled pypdf."""
from pathlib import Path
import json,time
from concurrent.futures import ProcessPoolExecutor
from pdf_batch import extract

BASE=Path('data/entity_graph_history/2024q1_2026q2')

def main():
    done=set()
    with ProcessPoolExecutor(max_workers=4) as pool:
        while True:
            catalogs=list((BASE/'canonical_v9/full_catalogs').glob('*.json'))
            keys={r['source_key'] for p in catalogs for r in json.loads(p.read_text(encoding='utf8'))['rows']}
            paths=[BASE/'source_cache'/(k+'.body') for k in keys if k not in done and not (BASE/'source_cache'/(k+'.pages.json')).exists()]
            for key,status in pool.map(extract,paths):
                done.add(key);print(key,status,flush=True)
            if len(catalogs)==286:break
            time.sleep(8)

if __name__=='__main__':main()
