"""Resolve the consolidated workspace without changing frozen contract payloads.

ROOT remains the project root. Contract consumers accept either a project root,
an explicit versioned contract directory, or an old unpacked RC1 release.
Only filesystem paths are translated; schema IDs and archive member names are not.
"""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent

_LEGACY_PREFIXES = {
    "schemas": "contracts/rc1/schemas",
    "registries": "contracts/rc1/registries",
    "ontology/v1": "contracts/rc1/ontology/v1",
    "examples": "contracts/rc1/examples",
    "releases": "archive/releases",
    "research": "archive/research",
    "scripts": "tools/scripts",
    "FinLM_00-07_prompts_RC1_aligned": "docs/prompts",
    "Web_GPT_REVIEW": "docs/reviews",
}
_LEGACY_DOCUMENTS = {
    "FINALIZATION.md", "SCHEMA_DESIGN_NOTES.md", "SCHEMA_FILES.md",
    "SCHEMA_VALIDATION_REPORT.md", "LUNA_NEWS_SETUP.md",
    "CLS_Historical_Telegraph_Backfill_Guide_v2_Detail_ID_Scanner.md",
    "cls_api_observation.md", "cls_environment_report.md",
}


def is_consolidated(root=PROJECT_ROOT):
    return (Path(root) / "contracts/rc1").is_dir()


def workspace_path(relative, root=PROJECT_ROOT):
    """Map a legacy project-relative filesystem path, preserving old releases.

    Passing an explicit old project or contract root never redirects to this
    checkout. Do not use this function for ZIP members or schema identifiers.
    """
    root = Path(root)
    relative = str(relative).replace("\\", "/")
    if is_consolidated(root):
        if relative in _LEGACY_DOCUMENTS:
            return root / "docs/legacy" / relative
        for old, new in _LEGACY_PREFIXES.items():
            if relative == old or relative.startswith(old + "/"):
                return root / (new + relative[len(old):])
    return root / relative


def resolve_contract_root(root=PROJECT_ROOT):
    """Return storage schemas/registries root; reject missing contract trees."""
    root = Path(root).resolve()
    candidate = root / "contracts/rc1" if is_consolidated(root) else root
    if not (candidate / "schemas").is_dir() or not (candidate / "registries").is_dir():
        raise FileNotFoundError("Contract schemas/registries not found under " + str(root))
    return candidate


CONTRACT_ROOT = PROJECT_ROOT / "contracts/rc1" if is_consolidated() else PROJECT_ROOT
ONTOLOGY_ROOT = CONTRACT_ROOT / "ontology/v1"
