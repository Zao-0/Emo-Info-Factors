import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
exec(_BootstrapPath(__file__).with_name('build_jin10_pm.py').read_text(encoding='utf-8').replace('20261023_pm','20261025_am').replace('jin10_incremental_20261023_pm.json','jin10_incremental_20261025_am.json'))
