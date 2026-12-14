"""Append-only RC1 storage; knowledge and economic time are independent axes.

A successor replaces a predecessor only once it is available in the selected
replay mode. Economic filtering happens AFTER revision selection, so an expired
successor never resurrects an obsolete predecessor. A separately announced
future state is not a correction of the current interval: producers must retain
the current interval in an explicit replacement until that transition occurs.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from schema_validation.validate import (
    SchemaSuite, canonical_hash, instant, known, available, point_start,
)

IDENTITY = {"entity": "entity_id", "relationship": "relationship_id",
            "exposure": "exposure_id", "security_mapping": "mapping_id",
            "raw_news": "document_id", "snapshot": "snapshot_id"}
CORE_KINDS = ("entity", "relationship", "exposure", "security_mapping")


class GraphError(ValueError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def stable_id(prefix, namespace, identity):
    """Identity comes from a persisted legal-entity/security authority, not ticker."""
    return prefix + "_" + canonical_hash([namespace, identity])[:32]


def record_id(kind, payload):
    return "rec_" + canonical_hash([kind, {k: v for k, v in payload.items() if k != "record_id"}])[:40]


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def economic_active(record, valid_at):
    t = record.get("temporal")
    if not t:
        return True
    when = instant(valid_at)
    return ((t["valid_from"] is None or point_start(t["valid_from"]) <= when)
            and (t["valid_to"] is None or when < point_start(t["valid_to"])))


class GraphStore:
    def __init__(self, path, contract_root=None, readonly=False):
        self.path = Path(path)
        if not readonly:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            self.path.resolve().as_uri() + "?mode=ro", uri=True
        ) if readonly else sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.suite = SchemaSuite(contract_root) if contract_root else SchemaSuite()
        if not readonly:
            self.db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS records (
                  record_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                  stable_id TEXT NOT NULL, known_from TEXT NOT NULL,
                  available_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
                  supersedes TEXT, payload TEXT NOT NULL, sha256 TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS rec_kind_id ON records(kind,stable_id);
                CREATE INDEX IF NOT EXISTS rec_successor ON records(supersedes);
                CREATE TRIGGER IF NOT EXISTS records_no_update BEFORE UPDATE ON records
                  BEGIN SELECT RAISE(ABORT,'immutable records'); END;
                CREATE TRIGGER IF NOT EXISTS records_no_delete BEFORE DELETE ON records
                  BEGIN SELECT RAISE(ABORT,'immutable records'); END;
                CREATE TABLE IF NOT EXISTS annotations (
                  annotation_id TEXT PRIMARY KEY, record_id TEXT,
                  authored_at TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS annotations_no_update BEFORE UPDATE ON annotations
                  BEGIN SELECT RAISE(ABORT,'immutable annotations'); END;
                CREATE TRIGGER IF NOT EXISTS annotations_no_delete BEFORE DELETE ON annotations
                  BEGIN SELECT RAISE(ABORT,'immutable annotations'); END;
            """)

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        with self.db:
            yield self

    def append(self, kind, record):
        if kind not in IDENTITY:
            raise GraphError("Unsupported 02A record kind: " + kind)
        self.suite.validate(kind, record)
        self.suite.semantic(kind, record)
        payload = encoded(record)
        old = self.db.execute("SELECT payload FROM records WHERE record_id=?", (record["record_id"],)).fetchone()
        if old:
            if old[0] != payload:
                raise GraphError("Attempted destructive rewrite: " + record["record_id"])
            return False
        predecessor = record.get("supersedes_record_id")
        if predecessor:
            old = self.get_record(predecessor)
            if old is None or old[0] != kind:
                raise GraphError("Missing or wrong-kind predecessor")
            previous = old[1]
            if previous[IDENTITY[kind]] != record[IDENTITY[kind]]:
                raise GraphError("Revision changes stable identity")
            if instant(previous["recorded_at"]) >= instant(record["recorded_at"]):
                raise GraphError("Revision is not an append")
            if instant(known(previous)) > instant(known(record)):
                raise GraphError("Revision moves public knowledge backward")
            if instant(available(previous)) > instant(available(record)):
                raise GraphError("Revision moves operational availability backward")
            if self.db.execute("SELECT 1 FROM records WHERE supersedes=?", (predecessor,)).fetchone():
                raise GraphError("Forked revision lineage; reconcile before admission")
        elif kind in CORE_KINDS:
            if self.db.execute("SELECT 1 FROM records WHERE kind=? AND stable_id=?", (kind, record[IDENTITY[kind]])).fetchone():
                raise GraphError("Existing identity requires explicit supersession")
        self.db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?)", (
            record["record_id"], kind, record[IDENTITY[kind]], known(record),
            available(record), record["recorded_at"], predecessor, payload,
            hashlib.sha256(payload.encode("utf-8")).hexdigest()))
        return True

    def annotate(self, annotation):
        payload = encoded(annotation)
        aid = "ann_" + hashlib.sha256(payload.encode()).hexdigest()[:32]
        self.db.execute("INSERT OR IGNORE INTO annotations VALUES(?,?,?,?)", (
            aid, annotation.get("record_id"), annotation["authored_at"], payload))
        return aid

    def get_record(self, rid):
        row = self.db.execute("SELECT kind,payload,sha256 FROM records WHERE record_id=?", (rid,)).fetchone()
        if not row:
            return None
        if hashlib.sha256(row[1].encode()).hexdigest() != row[2]:
            raise GraphError("Stored record hash mismatch")
        return row[0], json.loads(row[1])

    def records(self, kind=None):
        query = "SELECT kind,payload,sha256 FROM records"
        params = ()
        if kind:
            query += " WHERE kind=?"; params = (kind,)
        for row in self.db.execute(query + " ORDER BY kind,stable_id,known_from,recorded_at,record_id", params):
            if hashlib.sha256(row[1].encode()).hexdigest() != row[2]:
                raise GraphError("Stored record hash mismatch")
            yield row[0], json.loads(row[1])

    def select(self, kind, *, known_at, valid_at=None, mode="public_information_replay", include_inactive=False):
        if kind not in CORE_KINDS:
            raise GraphError("PIT selection requires a core kind")
        if mode not in ("public_information_replay", "operational_replay"):
            raise GraphError("Invalid availability mode")
        cutoff = instant(known_at); valid_at = valid_at or known_at
        grouped = defaultdict(list)
        for _, r in self.records(kind):
            t = known(r) if mode == "public_information_replay" else available(r)
            if instant(t) <= cutoff:
                grouped[r[IDENTITY[kind]]].append(r)
        selected = []
        for stable, versions in sorted(grouped.items()):
            replaced = {r.get("supersedes_record_id") for r in versions}
            leaves = [r for r in versions if r["record_id"] not in replaced]
            if len(leaves) != 1:
                raise GraphError("Ambiguous PIT state: " + stable)
            r = leaves[0]
            if include_inactive or (economic_active(r, valid_at) and r.get("status", "active") == "active"):
                selected.append(r)
        return selected

    def state(self, *, known_at, valid_at=None, mode="public_information_replay"):
        result = {kind: self.select(kind, known_at=known_at, valid_at=valid_at, mode=mode)
                  for kind in CORE_KINDS}
        entities = {r["entity_id"] for r in result["entity"]}
        for kind in CORE_KINDS[1:]:
            for r in result[kind]:
                endpoints = ({r["source_entity_id"], r["target_entity_id"]} if kind == "relationship" else {r["entity_id"]})
                if not endpoints <= entities:
                    raise GraphError("PIT orphan record: " + r["record_id"])
        for r in result["entity"]:
            if not set(r["parent_entity_ids"]) <= entities:
                raise GraphError("PIT parent is missing: " + r["entity_id"])
        return result

    def get_entity(self, entity_id, *, valid_at, known_at, mode="public_information_replay"):
        return next((r for r in self.select("entity", known_at=known_at, valid_at=valid_at, mode=mode)
                     if r["entity_id"] == entity_id), None)

    def neighbors(self, entity_id, *, known_at, valid_at=None, relation_types=None,
                  mode="public_information_replay", scope=None, max_hops=1):
        return self.neighbors_many([entity_id], known_at=known_at, valid_at=valid_at,
                                   relation_types=relation_types, mode=mode,
                                   scope=scope, max_hops=max_hops)[entity_id]

    def neighbors_many(self, entity_ids, *, known_at, valid_at=None, relation_types=None,
                       mode="public_information_replay", scope=None, max_hops=1):
        """Evaluate one closed PIT state for a batch of 03 entity lookups."""
        if max_hops not in (1, 2):
            raise GraphError("Supply-chain query max_hops must be 1 or explicitly 2")
        state = self.state(known_at=known_at, valid_at=valid_at, mode=mode)
        index = {r["relationship_type"]: r for r in json.loads(
            (self.suite.root / "registries/relationship_types_v1.json").read_text(encoding="utf-8"))["entries"]}
        return {eid:self._traverse(state, index, eid, relation_types, scope, max_hops)
                for eid in dict.fromkeys(entity_ids)}

    @staticmethod
    def _traverse(state, index, entity_id, relation_types, scope, max_hops):
        relationships = state["relationship"]
        output, frontier, seen_paths = [], [(entity_id, [])], set()
        for _ in range(max_hops):
            new = []
            for current, path in frontier:
                for r in relationships:
                    if current not in (r["source_entity_id"], r["target_entity_id"]):
                        continue
                    reverse = current == r["target_entity_id"]
                    typ = index[r["relationship_type"]]["inverse"] if reverse else r["relationship_type"]
                    if relation_types and typ not in relation_types:
                        continue
                    if scope and any(r["scope"].get(k) and not set(v) & set(r["scope"][k])
                                     for k, v in scope.items() if isinstance(v, list)):
                        continue
                    target = r["source_entity_id"] if reverse else r["target_entity_id"]
                    if target == entity_id or any(e["from_entity_id"] == target for e in path):
                        continue
                    edge = {"relationship": {"relationship_id": r["relationship_id"], "record_id": r["record_id"]},
                            "from_entity_id": current, "to_entity_id": target,
                            "traversal": "reverse" if reverse else "forward"}
                    candidate = path + [edge]
                    key = encoded(candidate)
                    if key not in seen_paths:
                        seen_paths.add(key)
                        output.append({"target_entity_id": target, "relationship_type": typ, "path": candidate})
                        new.append((target, candidate))
            frontier = new
        return output

    def freeze(self, *, quarter, knowledge_cutoff, first_decision_cutoff,
               release_id, recorded_at, registry_versions, mode="public_information_replay",
               snapshot_mode="quarterly_historical"):
        if instant(knowledge_cutoff) >= instant(first_decision_cutoff):
            raise GraphError("Baseline must precede first decision")
        # Baseline describes the state at cutoff; intraperiod state is queried independently.
        state = self.state(known_at=knowledge_cutoff, valid_at=knowledge_cutoff, mode=mode)
        manifests = []
        with self.transaction():
            for kind in CORE_KINDS:
                members = sorted(r["record_id"] for r in state[kind])
                sid = stable_id("snp", release_id, [quarter, kind, mode, snapshot_mode])
                existing = self.db.execute("SELECT payload FROM records WHERE kind='snapshot' AND stable_id=?", (sid,)).fetchone()
                if existing:
                    r = json.loads(existing[0])
                    if r["members"] != members or r["knowledge_cutoff"] != knowledge_cutoff or r["first_decision_cutoff"] != first_decision_cutoff:
                        raise GraphError("Frozen snapshot differs: build a new release")
                else:
                    r = {"schema_version": registry_versions['sources'], "recorded_at": recorded_at,
                         "snapshot_id": sid, "snapshot_version": release_id + "-" + quarter,
                         "kind": kind, "quarter": quarter, "mode": snapshot_mode, "status": "frozen",
                         "knowledge_cutoff": knowledge_cutoff, "availability_mode": mode,
                         "first_decision_cutoff": first_decision_cutoff, "members": members,
                         "members_sha256": canonical_hash(members), "registry_versions": deepcopy(registry_versions)}
                    r["record_id"] = record_id("snapshot", r)
                    self.append("snapshot", r)
                manifests.append(r)
        return manifests

    def export_bundle(self, path):
        path = Path(path)
        content = "".join(encoded({"kind": k, "record": r}) + "\n" for k, r in self.records())
        if path.exists() and path.read_text(encoding="utf-8") != content:
            raise GraphError("Refusing to overwrite frozen export")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


def load_bundle(path):
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            yield row["kind"], row["record"]
