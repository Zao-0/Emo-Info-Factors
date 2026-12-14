"""Recover original THS acquisition times from its download ledger and numbered backups."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile
import zlib

from tools.info_factor_demo.client_rosters import _ini
from tools.info_scope_audit.client_catalog import industry_rosters, SECTIONS, token_info
from tools.info_scope_audit.client_index_links import explicit_paths
from workspace_paths import PROJECT_ROOT

ARCHIVE = PROJECT_ROOT / "reports/新闻作用范围与板块复核_20261123.zip"
LINKS = PROJECT_ROOT / "data/reference_sources/ths_client/20261028_stocklink_backup.zip"
PREFIX = "依据/同花顺客户端/BlockUpdate/"
CN = timezone(timedelta(hours=8))


@lru_cache(None)
def backup_links():
    with ZipFile(LINKS) as z:
        index, raw = z.read("index.ini"), z.read("stocklink_1.ini")
        receipt = json.loads(z.read("receipt.json"))
    if (hashlib.sha256(raw).hexdigest() != receipt["sha256"] or receipt["corroborating_sha256"] != receipt["sha256"]
            or hashlib.sha256(index).hexdigest() != receipt["index_sha256"]):
        raise ValueError("THS numbered backup checksum mismatch")
    saved = _ini(index)["index"][receipt["historical_backup_slot"]]
    ts = datetime.strptime(saved, "%Y%m%d-%H:%M:%S").replace(tzinfo=CN).isoformat()
    ini = _ini(raw)
    if ini["ConfigInfo"]["ConfigVer"] != "202610281027" or ini["LinkType"]["K"] != "板块" or ini["LinkType"]["X"] != "指数":
        raise ValueError("unrecognized historical StockLink format")
    source = LINKS.relative_to(PROJECT_ROOT).as_posix() + "#stocklink_1.ini@" + receipt["sha256"]
    return ini, explicit_paths(ini), ts, source


@lru_cache(None)
def historical_nodes():
    with ZipFile(ARCHIVE) as z:
        ledger = _ini(z.read(PREFIX + "__base_/_entries"))
        known = datetime.fromtimestamp(int(ledger["system"]["last_download"]), CN).isoformat()
        crcs = {name.lower(): int(value.split(",")[0]) for name, value in ledger["download_file_list"].items()}
        files, hashes = {}, {}
        for path in z.namelist():
            if not path.startswith(PREFIX) or not path.endswith(".ini"):
                continue
            raw = z.read(path)
            file = Path(path).name.lower()
            if zlib.crc32(raw) != crcs.get(file):
                raise ValueError("THS vendor receipt CRC mismatch for " + path)
            files[file] = _ini(raw)
            hashes[file] = hashlib.sha256(raw).hexdigest()
    derived = industry_rosters(files)
    names, stock_evidence = defaultdict(list), {}
    for file, cfg in files.items():
        for labels, baskets in SECTIONS:
            for node, name in cfg.get(labels, {}).items():
                encoded = cfg.get(baskets, {}).get(node)
                tokens = [t for t in encoded.split(",") if t] if encoded else []
                if file == "block_dff8.ini" and not tokens:
                    tokens = derived.get(node, [])
                if not tokens:
                    continue
                source = f"{ARCHIVE.name}#{PREFIX}{file}:{node}#sha256={hashes[file]}"
                raw_symbols = {}
                for token in tokens:
                    market, code, _, _, hint = token_info(token)
                    raw_symbols[hint or token] = token
                    if not re.fullmatch(r"-?\d+", market):
                        continue
                    segment = int(market) % 256
                    suffix = None
                    if segment in {17, 22} and re.fullmatch(r"(?:60\d|688)\d{3}", code):
                        suffix = "SH"
                    if segment == 33 and re.fullmatch(r"(?:00\d|30\d)\d{3}", code):
                        suffix = "SZ"
                    if segment == 151 and re.fullmatch(r"92\d{4}", code):
                        suffix = "BJ"
                    if suffix:
                        stock_evidence.setdefault(code + "." + suffix, (known, token, source))
                names[file, name.strip()].append((node, frozenset(raw_symbols), source))
    return known, names, stock_evidence


def node_evidence(row, symbols):
    known, names, _ = historical_nodes()
    links, _, _, link_source = backup_links()
    files = list(row.client_member_files)
    if len(files) != 1:
        return None
    candidates = [n for n in names.get((files[0], row.scope_name.strip()), ())
                  if n[1] == symbols and (not row.client_internal_key or row.client_internal_key == n[0])]
    if len(candidates) != 1:
        return None
    key, _, source = candidates[0]
    if row.scope_type == "index":
        return key, known, source
    public = row.scope_id.split("/", 1)[1]
    if public == "ths-local:" + key:
        return key, known, source
    if links.get("stock_48_X_K", {}).get(public) == "248:" + key:
        return key, known, source + " | " + link_source + f"#stock_48_X_K:{public}=248:{key}"
    return None


def receipt_report():
    archive_rel = ARCHIVE.relative_to(PROJECT_ROOT).as_posix()
    with ZipFile(ARCHIVE) as z:
        ledger_path = PREFIX + "__base_/_entries"
        ledger_bytes = z.read(ledger_path)
        ledger = _ini(ledger_bytes)
        epoch = int(ledger["system"]["last_download"])
        files = []
        for name in sorted(z.namelist()):
            if not name.startswith(PREFIX) or not name.endswith(".ini"):
                continue
            raw = z.read(name)
            recorded, version = ledger["download_file_list"][Path(name).name].split(",")
            crc = zlib.crc32(raw)
            if crc != int(recorded):
                raise ValueError("vendor receipt differs from archived bytes: " + name)
            files.append(dict(archive_member=name, source_file=Path(name).name.lower(),
                              config_version=_ini(raw)["ConfigInfo"]["ConfigVer"], vendor_file_version=version,
                              recorded_crc32=int(recorded), recomputed_crc32=crc, sha256=hashlib.sha256(raw).hexdigest()))
    with ZipFile(LINKS) as z:
        link_receipt = json.loads(z.read("receipt.json"))
    return dict(archive=archive_rel, ledger_member=ledger_path, ledger_sha256=hashlib.sha256(ledger_bytes).hexdigest(),
                last_download_epoch=epoch, last_download_utc=datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
                last_download_shanghai=datetime.fromtimestamp(epoch, CN).isoformat(),
                ledger_listed_files=len(ledger["download_file_list"]), verified_archive_files=files,
                stocklink_archive=LINKS.relative_to(PROJECT_ROOT).as_posix(),
                stocklink_archive_sha256=hashlib.sha256(LINKS.read_bytes()).hexdigest(),
                stocklink_backup_at=backup_links()[2], stocklink_receipt=link_receipt)
