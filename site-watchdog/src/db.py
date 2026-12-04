"""Persistência SQLite da watchlist.

Schema:
    watches:
        id             INTEGER PK
        url            TEXT UNIQUE
        interval_sec   INTEGER
        mode           TEXT       -- 'text' (extrai texto visível) | 'raw' (HTML bruto)
        selector       TEXT       -- CSS selector opcional (só no modo text)
        etag           TEXT       -- último ETag recebido
        last_modified  TEXT       -- último Last-Modified
        content_hash   TEXT       -- SHA-256 do último snapshot (texto ou raw)
        assets_hash    TEXT       -- SHA-256 da lista de URLs de bundles JS/CSS
        last_snapshot  TEXT       -- último snapshot (texto ou raw) pra diff
        last_assets    TEXT       -- último set de assets (JSON) pra diff
        last_checked   INTEGER    -- unix timestamp do último check
        last_changed   INTEGER    -- unix timestamp da última mudança
        added_by       TEXT       -- discord user id
        added_at       INTEGER
        enabled        INTEGER    -- 0/1
        fail_count     INTEGER    -- backoff em erros consecutivos
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


SCHEMA = """
CREATE TABLE IF NOT EXISTS watches (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    url            TEXT NOT NULL UNIQUE,
    interval_sec   INTEGER NOT NULL,
    mode           TEXT NOT NULL DEFAULT 'text',
    selector       TEXT,
    etag           TEXT,
    last_modified  TEXT,
    content_hash   TEXT,
    assets_hash    TEXT,
    last_snapshot  TEXT,
    last_assets    TEXT,
    last_checked   INTEGER,
    last_changed   INTEGER,
    added_by       TEXT,
    added_at       INTEGER NOT NULL,
    enabled        INTEGER NOT NULL DEFAULT 1,
    fail_count     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_watches_enabled ON watches(enabled);
"""

# ALTERs pra bancos criados antes desses campos existirem
_MIGRATIONS: list[str] = [
    "ALTER TABLE watches ADD COLUMN mode TEXT NOT NULL DEFAULT 'text'",
    "ALTER TABLE watches ADD COLUMN selector TEXT",
    "ALTER TABLE watches ADD COLUMN assets_hash TEXT",
    "ALTER TABLE watches ADD COLUMN last_assets TEXT",
]


@dataclass
class Watch:
    id: int
    url: str
    interval_sec: int
    mode: str
    selector: str | None
    etag: str | None
    last_modified: str | None
    content_hash: str | None
    assets_hash: str | None
    last_snapshot: str | None
    last_assets: str | None
    last_checked: int | None
    last_changed: int | None
    added_by: str | None
    added_at: int
    enabled: bool
    fail_count: int

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Watch":
        return cls(
            id=row["id"],
            url=row["url"],
            interval_sec=row["interval_sec"],
            mode=row["mode"] or "text",
            selector=row["selector"],
            etag=row["etag"],
            last_modified=row["last_modified"],
            content_hash=row["content_hash"],
            assets_hash=row["assets_hash"],
            last_snapshot=row["last_snapshot"],
            last_assets=row["last_assets"],
            last_checked=row["last_checked"],
            last_changed=row["last_changed"],
            added_by=row["added_by"],
            added_at=row["added_at"],
            enabled=bool(row["enabled"]),
            fail_count=row["fail_count"],
        )


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            # aplica migrações idempotentes (ignora "duplicate column name")
            for stmt in _MIGRATIONS:
                try:
                    conn.execute(stmt)
                except sqlite3.OperationalError:
                    pass

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        try:
            yield conn
        finally:
            conn.close()

    # ---------- CRUD ----------

    def add_watch(
        self,
        url: str,
        interval_sec: int,
        added_by: str,
        *,
        mode: str = "text",
        selector: str | None = None,
    ) -> Watch:
        now = int(time.time())
        with self._conn() as conn:
            cur = conn.execute(
                """INSERT INTO watches
                   (url, interval_sec, mode, selector, added_by, added_at, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, 1)""",
                (url, interval_sec, mode, selector, added_by, now),
            )
            wid = cur.lastrowid
            row = conn.execute("SELECT * FROM watches WHERE id = ?", (wid,)).fetchone()
        return Watch.from_row(row)

    def remove_watch(self, url: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM watches WHERE url = ?", (url,))
            return cur.rowcount > 0

    def get_by_url(self, url: str) -> Watch | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM watches WHERE url = ?", (url,)).fetchone()
        return Watch.from_row(row) if row else None

    def list_enabled(self) -> list[Watch]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM watches WHERE enabled = 1 ORDER BY id"
            ).fetchall()
        return [Watch.from_row(r) for r in rows]

    def list_all(self) -> list[Watch]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM watches ORDER BY id").fetchall()
        return [Watch.from_row(r) for r in rows]

    def set_interval(self, url: str, interval_sec: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE watches SET interval_sec = ? WHERE url = ?",
                (interval_sec, url),
            )
            return cur.rowcount > 0

    def set_enabled(self, url: str, enabled: bool) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE watches SET enabled = ? WHERE url = ?",
                (1 if enabled else 0, url),
            )
            return cur.rowcount > 0

    def update_after_check(
        self,
        watch_id: int,
        *,
        etag: str | None,
        last_modified: str | None,
        content_hash: str | None,
        assets_hash: str | None,
        snapshot: str | None,
        assets: str | None,
        changed: bool,
    ) -> None:
        now = int(time.time())
        with self._conn() as conn:
            if changed:
                conn.execute(
                    """UPDATE watches
                       SET etag = ?, last_modified = ?, content_hash = ?,
                           assets_hash = ?, last_snapshot = ?, last_assets = ?,
                           last_checked = ?, last_changed = ?, fail_count = 0
                       WHERE id = ?""",
                    (
                        etag, last_modified, content_hash, assets_hash,
                        snapshot, assets, now, now, watch_id,
                    ),
                )
            else:
                # sempre atualiza etag/last_modified (podem mudar sem mudar body),
                # mas mantém snapshot antigo intacto
                conn.execute(
                    """UPDATE watches
                       SET etag = COALESCE(?, etag),
                           last_modified = COALESCE(?, last_modified),
                           last_checked = ?,
                           fail_count = 0
                       WHERE id = ?""",
                    (etag, last_modified, now, watch_id),
                )

    def record_failure(self, watch_id: int) -> int:
        with self._conn() as conn:
            conn.execute(
                "UPDATE watches SET fail_count = fail_count + 1, last_checked = ? WHERE id = ?",
                (int(time.time()), watch_id),
            )
            row = conn.execute(
                "SELECT fail_count FROM watches WHERE id = ?", (watch_id,)
            ).fetchone()
        return row["fail_count"] if row else 0
