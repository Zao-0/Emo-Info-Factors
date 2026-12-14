import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import json,hashlib,sys
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path('C:/works/FinML'))); from schema_validation.validate import SchemaSuite
root=Path('C:/works/FinML'); sd=root/'data/raw_news/jin10/source_data'; suite=SchemaSuite(root); now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
ids={'233299','233303','233200','233196','233181'}; touched=[]
for path in (root/'data/raw_news/jin10').glob('news_*.json'):
 rows=json.loads(path.read_text(encoding='utf-8')); changed=False
 for r in rows:
  if r.get('source_reference') not in ids: continue
  d=json.loads((sd/f'_incremental_20261025_am_retry_detail_{r["source_reference"]}.json').read_text(encoding='utf-8')); d=d.get('structuredContent',{}).get('data') or d.get('data')
  if not d or not d.get('content'): continue
  r['body']=d['content']; r['full_text_status']='retained'; r['retention_basis']='MCP response content'; r['content_hash']={'algorithm':'sha256','value':hashlib.sha256(d['content'].encode('utf-8')).hexdigest(),'basis':'body_utf8'}; r['recorded_at']=now; r['retrieved_at_utc']=now; r['first_received_at']=now; r['availability']={'known_from':now,'available_at':now}; suite.validate('raw_news',r); suite.semantic('raw_news',r); changed=True; touched.append(r['source_reference'])
 if changed:path.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'repaired':sorted(set(touched))}))
