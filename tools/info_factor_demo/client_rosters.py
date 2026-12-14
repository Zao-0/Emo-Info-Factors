"""Reconcile already identified public THS projects against the frozen launch pair."""
from collections import Counter, defaultdict
import hashlib
import re
from zipfile import ZipFile


INDUSTRY = "block_dff8.ini"
STYLE_NAV = "block_bc0f.ini"
STYLE_MEMBERS = "block_c0c5.ini"
FILES = {INDUSTRY, STYLE_NAV, STYLE_MEMBERS, "block_2b.ini", "block_47.ini", "block_c6.ini",
         "block_d18f.ini", "block_bf4d.ini", "block_tree.ini"}
# Venue tags for the frozen public files, as recorded in the THS market dictionary.
# Beijing A shares in these files have 92-prefixed codes. Other -105 products
# require an explicit venue binding and are not guessed from their digits.
VENUE = {"17": "SH", "18": "SH", "19": "SH", "22": "SH", "33": "SZ", "37": "SZ"}


def _ini(raw):
    sections = {}
    section = None
    for line in raw.decode("gb18030").splitlines():
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            if name in sections:
                raise ValueError(f"Repeated THS section {name}")
            section = sections[name] = {}
        elif "=" in line and section is not None:
            key, value = line.split("=", 1)
            if key in section:
                raise ValueError(f"Repeated THS key {key}")
            section[key] = value
    return sections


def _stock_tokens(encoded):
    symbols = set()
    for token in encoded.rstrip(",").split(","):
        market, sep, code = token.partition(":")
        if not sep or not re.fullmatch("[0-9]{6}", code):
            return None
        venue = "BJ" if market == "-105" and code.startswith("92") else VENUE.get(market)
        if venue is None:
            return None
        symbols.add(f"{code}.{venue}")
    return frozenset(symbols)


class PublicArchive:
    def __init__(self, folder, snapshot, manifest):
        self.manifest = manifest
        self.files = {}
        with ZipFile(folder / f"{snapshot}.zip") as source:
            for name in sorted(FILES):
                row = manifest[name]
                raw = source.read(row["file"])
                if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                    raise ValueError(f"THS digest mismatch for {snapshot}/{name}")
                ini = _ini(raw)
                if ini["ConfigInfo"]["ConfigVer"] != row["version"]:
                    raise ValueError(f"THS ConfigVer mismatch for {snapshot}/{name}")
                self.files[name] = ini
        self.by_name = {}
        for name, ini in self.files.items():
            labels = defaultdict(list)
            for key, label in ini.get("BLOCK_NAME_MAP_TABLE", {}).items():
                labels[label.strip()].append(key)
            self.by_name[name] = labels
        self.children = self._industry_tree()

    def _industry_tree(self):
        tree = self.files["block_tree.ini"]
        root = [section["DFF8"] for section in tree.values()
                if section.get("DFF8", "").startswith("@")]
        if len(root) != 1:
            return {}
        children = {}

        def descend(parent, section, lineage):
            if section in lineage or section not in tree:
                raise ValueError("Invalid client industry tree")
            nodes = tree[section]
            child_keys = tuple(nodes)
            if parent in children and children[parent] != child_keys:
                raise ValueError(f"Ambiguous industry parent {parent}")
            children[parent] = child_keys
            for key, target in nodes.items():
                if target.startswith("@"):
                    descend(key, target, lineage | {section})

        descend("DFF8", root[0], set())
        return children

    def roster(self, file, key):
        context = self.files[file].get("BLOCK_STOCK_CONTEXT", {})
        if key in context:
            return _stock_tokens(context[key])
        if file == INDUSTRY and key in self.children:
            leaves = [self.roster(file, child) for child in self.children[key]]
            if leaves and all(x is not None for x in leaves):
                return frozenset().union(*leaves)
        return None

    def nav_code_listed(self, code, category):
        # The named parent pins the category. Its market-48 quote code differs from the
        # internal key of the equity roster in C0C5.
        nav = self.files[STYLE_NAV]["BLOCK_STOCK_CONTEXT"].get(category, "")
        return f"48:{code}" in nav.rstrip(",").split(",")


def _resolve(old, before, after):
    file = old["source_file"]
    style = old["scope_type"] == "style"
    if style and file != STYLE_NAV:
        return None, "unrecognized_style_navigation"
    if file not in FILES or file == "block_tree.ini":
        return None, "no_admitted_equity_roster_decoder"
    old_file = before.manifest[file]
    if old["source_version"] != old_file["version"] + "#" + old_file["sha256"]:
        return None, "baseline_file_fingerprint_mismatch"
    member_files = set(old.get("client_member_files", ()))
    if len(member_files) != 1:
        return None, "ambiguous_or_missing_member_file"
    roster_file = member_files.pop()
    if roster_file not in FILES or roster_file != file and file != STYLE_NAV:
        return None, "unverified_cross_file_path"
    if file == STYLE_NAV:
        if old["scope_type"] not in {"index", "style"}:
            return None, "unrecognized_navigation_category"
        category = "BC12" if style else "BC11"
        code = old["catalogue_key"].split("/", 1)[1]
        if not all(archive.nav_code_listed(code, category) for archive in (before, after)):
            return None, "navigation_code_link_unverified"
    name = old["scope_name"].strip()
    keys = before.by_name[roster_file].get(name, ())
    pinned = old.get("client_internal_key")
    if pinned:
        keys = [key for key in keys if key == pinned]
    matches = [key for key in keys if before.roster(roster_file, key) == old["symbols"]]
    if len(matches) != 1:
        return None, "baseline_key_name_roster_not_unique"
    key = matches[0]
    new_label = after.files[roster_file]["BLOCK_NAME_MAP_TABLE"].get(key)
    if new_label is None or new_label.strip() != name:
        return None, "updated_key_absent_or_renamed"
    roster = after.roster(roster_file, key)
    if roster is None:
        return None, "updated_roster_not_fully_decoded"
    return (roster_file, key, set(roster)), None


def load_additional_client_snapshots(ref, existing_snapshots):
    """Return replacements and retain scope-by-scope exclusions in the reference audit."""
    launch = ref.client_launch
    first = launch["first_session"]
    if ref.end < first:
        return {}
    folder = ref.root / launch["path"]
    before = PublicArchive(folder, "before", launch["versions"]["before"])
    after = PublicArchive(folder, "after", launch["versions"]["after"])
    observed = launch["receipt"]["after"]
    updated, pending = {}, []
    changes = Counter()
    for old in existing_snapshots.values():
        if (old["basis"] != "client_complete_until_replaced" or old["valid_from"] >= first
                or old["scope_type"] == "board"):
            continue
        resolved, reason = _resolve(old, before, after)
        if reason:
            pending.append(dict(scope_id=old["scope_id"], scope_name=old["scope_name"],
                                source_file=old["source_file"], reason=reason))
            continue
        file, key, roster = resolved
        raw = after.manifest[file]
        version_day = raw["version"].split("|")[1]
        day = f"{version_day[:4]}-{version_day[4:6]}-{version_day[6:8]}"
        used = [file]
        if old["source_file"] == STYLE_NAV:
            used.append(STYLE_NAV)
        if file == INDUSTRY and key not in after.files[file]["BLOCK_STOCK_CONTEXT"]:
            used.append("block_tree.ini")
        evidence = [f"{launch['path']}/after.zip#{after.manifest[f]['file']}:{key if f == file else 'structure'}"
                    for f in used]
        version = raw["version"] + "#" + raw["sha256"]
        row = dict(old, symbols=roster, valid_from=first, source_effective_day=day, snapshot_date=day,
                   valid_to=None, valid_to_known_at=None, observed_at=observed, available_at=observed,
                   source=" | ".join(evidence), source_version=version,
                   source_file=file, client_internal_key=key, coverage="客户端版本内成员已取齐",
                   source_family="ths_client", basis="client_complete_until_replaced")
        target = (row["scope_id"], day)
        if target in updated:
            raise ValueError(f"Conflicting verified THS identities {target}")
        updated[target] = row
        changes[old["scope_type"]] += 1
    ref.additional_client_roster_audit = dict(first_admissible_session=first, renewed_by_type=dict(changes),
        unresolved=pending, archive=launch["path"], source_observed_at=observed)
    return updated
