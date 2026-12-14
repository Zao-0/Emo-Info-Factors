"""Append-only ticker rows, with immutable versions in one transactional registry."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class StockIndex:
    stock_ids: tuple[str, ...]
    version: str
    created_at: str
    checksum: str

    @property
    def row_indices(self):
        return range(len(self.stock_ids))

    @property
    def row_by_id(self):
        return dict(zip(self.stock_ids, self.row_indices))

    @staticmethod
    def _digest(ids):
        return hashlib.sha256("\n".join(ids).encode("ascii")).hexdigest()

    @classmethod
    def update(cls, directory, symbols):
        symbols = set(symbols)
        if any(not isinstance(s, str) or not re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", s) for s in symbols):
            raise ValueError("Expected exchange-qualified six-digit stock IDs")
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(directory / "stock_index.sqlite")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS rows (row_index INTEGER PRIMARY KEY, stock_id TEXT UNIQUE NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS versions (version TEXT PRIMARY KEY, created_at TEXT NOT NULL, checksum TEXT NOT NULL, size INTEGER UNIQUE NOT NULL)")
            existing = [r[0] for r in db.execute("SELECT stock_id FROM rows ORDER BY row_index")]
            old_version = db.execute("SELECT checksum FROM versions ORDER BY size DESC LIMIT 1").fetchone()
            if old_version and old_version[0] != cls._digest(existing):
                raise ValueError("StockIndex checksum mismatch")
            additions = sorted(symbols.difference(existing))
            db.executemany("INSERT INTO rows VALUES (?,?)", enumerate(additions, start=len(existing)))
            ids = tuple(existing + additions)
            digest = cls._digest(ids)
            version = "stock-index-" + digest
            db.execute("INSERT OR IGNORE INTO versions VALUES (?,?,?,?)",
                       (version, datetime.now(timezone.utc).isoformat(), digest, len(ids)))
            created = db.execute("SELECT created_at FROM versions WHERE version=?", (version,)).fetchone()[0]
        return cls(ids, version, created, digest)

    @classmethod
    def load(cls, directory, version=None):
        uri = (Path(directory) / "stock_index.sqlite").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if version is None:
                row = db.execute("SELECT * FROM versions ORDER BY size DESC LIMIT 1").fetchone()
            else:
                row = db.execute("SELECT * FROM versions WHERE version=?", (version,)).fetchone()
            if row is None:
                raise KeyError(version)
            version, created, digest, size = row
            pairs = db.execute("SELECT row_index, stock_id FROM rows WHERE row_index < ? ORDER BY row_index", (size,)).fetchall()
        ids = tuple(s for _, s in pairs)
        if ([i for i, _ in pairs] != list(range(size)) or cls._digest(ids) != digest
                or version != "stock-index-" + digest):
            raise ValueError("StockIndex rows do not match stored version")
        return cls(ids, version, created, digest)
