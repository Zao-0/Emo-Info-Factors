"""Build an additive official-source compatibility contract without changing RC1.

Authorized by the user on 2026-09-22. Only version identifiers and permitted
official sources change. Semantic channels, entities, relationship definitions,
temporal semantics and all pre-existing record files remain unchanged.
"""
from workspace_paths import workspace_path
import hashlib
import json
from pathlib import Path

from schema_validation.validate import ROOT, canonical_hash

VERSION = "1.0.0-rc1-official.2"
CONTRACT_ROOT = ROOT / "contracts" / VERSION
SOURCE_FILE = "sources_official_2.json"
PRIOR_VERSION = "1.0.0-rc1-official.1"
SOURCES = {
    "sec_edgar": "US Securities and Exchange Commission EDGAR",
    "sse_disclosure": "Shanghai Stock Exchange official disclosures",
    "szse_disclosure": "Shenzhen Stock Exchange official disclosures",
    "cninfo_disclosure": "CNINFO issuer disclosure platform",
    "hkex_disclosure": "Hong Kong Exchanges and Clearing disclosures",
    "asx_disclosure": "Australian Securities Exchange disclosures",
    "gleif": "Global Legal Entity Identifier Foundation",
    "issuer_disclosure": "Dated issuer-hosted official disclosures; publisher identifies issuer",
    "fund_disclosure": "Dated fund-manager official reports; publisher identifies manager",
    "csi_index": "China Securities Index official publications",
    "hsi_index": "Hang Seng Indexes official publications",
    "sp_index": "S&P Dow Jones Indices official publications",
    "nasdaq_official": "Nasdaq official listing and index publications",
    "fec": "US Federal Election Commission",
    "lda": "US Lobbying Disclosure Act public filings",
    "imf": "International Monetary Fund",
    "un_comtrade": "United Nations Comtrade",
    "wto": "World Trade Organization",
    "bis_export_control": "US Bureau of Industry and Security",
    "ofac": "US Treasury Office of Foreign Assets Control",
    "eu_official": "European Union official institutions and legal publications",
    "government_official": "Official government/central-bank publications; publisher identifies institution",
    "acfic_official": "All-China Federation of Industry and Commerce official publications; federation/chamber, not a government-ownership assertion"
}


def build_contract():
    originals = {}
    for folder in ("schemas", "registries", "ontology/v1/schemas"):
        for path in workspace_path(folder, root=ROOT).glob("*.json"):
            originals[folder + '/' + path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            data = json.loads(path.read_text(encoding="utf-8"))
            if folder == "schemas":
                data["$id"] = data["$id"].replace("/1.0.0-rc1/", "/" + VERSION + "/")
                if "schema_version" in data.get("properties", {}):
                    data["properties"]["schema_version"] = {"enum": ["1.0.0-rc1", PRIOR_VERSION, VERSION]}
                if path.name == "common.schema.json":
                    data["$defs"]["registry_versions"]["properties"]["sources"] = {"enum": ["1.0.0-rc1", PRIOR_VERSION, VERSION]}
            target = CONTRACT_ROOT / folder / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            if target.exists() and target.read_text(encoding="utf-8") != content:
                raise ValueError("Refusing to mutate published contract: " + str(target))
            target.write_text(content, encoding="utf-8", newline="\n")
    base = json.loads((workspace_path('registries/sources_v1.json', root=ROOT)).read_text(encoding="utf-8"))
    base["registry_version"] = VERSION
    base["sources"].update({k: {"name": v, "production": True} for k, v in SOURCES.items()})
    target = CONTRACT_ROOT / "registries" / SOURCE_FILE
    content = json.dumps(base, ensure_ascii=False, indent=2) + "\n"
    if target.exists() and target.read_text(encoding="utf-8") != content:
        raise ValueError("Refusing to mutate official sources")
    target.write_text(content, encoding="utf-8", newline="\n")
    prior = ROOT / 'contracts' / PRIOR_VERSION / 'registries/sources_official_1.json'
    inherited = CONTRACT_ROOT / 'registries/sources_official_1.json'
    if inherited.exists() and inherited.read_bytes()!=prior.read_bytes():
        raise ValueError('Refusing to alter prior compatible registry')
    inherited.write_bytes(prior.read_bytes())
    files = {p.relative_to(CONTRACT_ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in CONTRACT_ROOT.rglob("*.json") if p.name != "contract_manifest.json"}
    manifest = {"contract_version": VERSION, "base_version": "1.0.0-rc1", "user_authorized_on": "2026-09-22",
                "change_scope": "official source registry plus compatible version identifiers only",
                "base_files_sha256": originals, "files_sha256": files,
                "contract_sha256": canonical_hash(files)}
    (CONTRACT_ROOT / "contract_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(json.dumps(build_contract(), indent=2))
