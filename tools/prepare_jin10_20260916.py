"""Freeze the saved Jin10 inputs for the 20260916 market-day smoke test."""
from datetime import datetime
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/structured_events/jin10/20260916'
FILES=[
    ROOT/'data/raw_news/jin10/flash_20260915.json',
    ROOT/'data/raw_news/jin10/news_20260915.json',
    ROOT/'data/raw_news/jin10/flash_20260916.json',
    ROOT/'data/raw_news/jin10/news_20260916.json',
]
START=datetime.fromisoformat('2026-09-15T12:00:00+08:00')
END=datetime.fromisoformat('2026-09-16T12:00:00+08:00')

def main():
    rows=[]
    for path in FILES:
        for raw in json.loads(path.read_text(encoding='utf-8-sig')):
            when=datetime.fromisoformat(raw['published_at_bjt'])
            if START <= when < END:
                rows.append({'file':str(path.relative_to(ROOT)),'raw':raw})
    rows.sort(key=lambda x:(x['raw']['published_at_utc'],x['raw']['document_id']))
    assert len(rows)==1157
    assert len({x['raw']['document_id'] for x in rows})==len(rows)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'input_manifest.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'records':len(rows),'first':rows[0]['raw']['published_at_bjt'],'last':rows[-1]['raw']['published_at_bjt']},ensure_ascii=False))

if __name__=='__main__':main()
