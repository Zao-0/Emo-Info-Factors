import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from schema_validation.validate import SchemaSuite
s=SchemaSuite(Path('.'))
for fn in ['data/raw_news/jin10/news_20260920.json','data/raw_news/jin10/news_20260921.json']:
 for r in json.loads(Path(fn).read_text(encoding='utf-8')):
  try:s.validate('raw_news',r);s.semantic('raw_news',r)
  except Exception as e:print(fn,r.get('source_reference'),str(e))
