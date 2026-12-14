"""Bootstrap shared path resolution when a tool is invoked as a script."""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from workspace_paths import workspace_path, resolve_contract_root, PROJECT_ROOT
