import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import json
from pathlib import Path
root=Path('C:/works/FinML/data/raw_news/jin10')
for p in root.glob('flash_*.json'):
 rows=json.loads(p.read_text(encoding='utf-8')); ch=False
 for r in rows:
  if r.get('collection_metadata',{}).get('collection_rule_version')=='jin10-incremental-20261023-pm-v1': r['collection_metadata']['collection_rule_version']='jin10-incremental-20261025-am-v1'; r['collection_metadata']['dataset_version']='jin10-incremental-20261025-am-v1'; ch=True
 if ch:p.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
for p in root.glob('news_*.json'):
 rows=json.loads(p.read_text(encoding='utf-8')); ch=False
 for r in rows:
  if r.get('collection_metadata',{}).get('collection_rule_version')=='jin10-incremental-20261023-pm-v1': r['collection_metadata']['collection_rule_version']='jin10-incremental-20261025-am-v1'; r['collection_metadata']['dataset_version']='jin10-incremental-20261025-am-v1'; ch=True
 if ch:p.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
