"""SQLite-backed storage for generated app records (single `apps` table).

Design ref: openspec/changes/ai-app-generator-demo/design.md D2.
Standard-library sqlite3, no ORM. Thread-safety via a module-level lock
(uvicorn runs the event loop on one thread but sync endpoints may run in
a threadpool, so a lock is cheap insurance for a single-user demo).
"""
import json
import sqlite3
import threading
import time
import uuid as uuidlib
from pathlib import Path

_COLS = ("uuid", "title", "prompt", "analysis", "plan", "html", "parent_id", "created_at")


class Storage:
    def __init__(self, db_path: Path | str):
        self._db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self):
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS apps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uuid TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    analysis TEXT NOT NULL,
                    plan TEXT NOT NULL,
                    html TEXT NOT NULL,
                    parent_id TEXT,
                    created_at REAL NOT NULL
                )
                """
            )

    # -- internal helpers -------------------------------------------------

    def _row_to_record(self, row: sqlite3.Row) -> dict:
        rec = {k: row[k] for k in _COLS}
        rec["analysis"] = json.loads(rec["analysis"]) if rec["analysis"] else None
        rec["plan"] = json.loads(rec["plan"]) if rec["plan"] else None
        return rec

    # -- public API --------------------------------------------------------

    def create(self, prompt: str, analysis, plan, html: str, title: str = "",
               parent_id: str | None = None, uuid: str | None = None) -> dict:
        """Insert a record; returns the full stored record dict.

        `uuid` is optional: pass the chain-root uuid when the record must own
        its store prefix (fresh apps); omit for a random one.
        """
        rec_uuid = uuid or uuidlib.uuid4().hex
        title = title or "未命名应用"
        created = time.time()
        analysis_json = json.dumps(analysis, ensure_ascii=False) if analysis is not None else "{}"
        plan_json = json.dumps(plan, ensure_ascii=False) if plan is not None else "{}"
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO apps (uuid, title, prompt, analysis, plan, html, parent_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (rec_uuid, title, prompt, analysis_json, plan_json, html, parent_id, created),
            )
        return self.get(rec_uuid)

    def get(self, rec_uuid: str) -> dict | None:
        row = self._conn.execute("SELECT * FROM apps WHERE uuid = ?", (rec_uuid,)).fetchone()
        return self._row_to_record(row) if row else None

    def list_all(self) -> list[dict]:
        """All records, newest first, without heavy fields (html/analysis/plan)."""
        rows = self._conn.execute(
            "SELECT uuid, title, prompt, parent_id, created_at FROM apps ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def list_page(self, page: int, page_size: int) -> tuple[list[dict], int]:
        """One page of records (newest first) plus the total record count.

        Out-of-range pages return an empty list, not an error.
        """
        if page < 1:
            page = 1
        offset = (page - 1) * page_size
        rows = self._conn.execute(
            "SELECT uuid, title, prompt, parent_id, created_at FROM apps"
            " ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (page_size, offset),
        ).fetchall()
        total = self._conn.execute("SELECT COUNT(*) FROM apps").fetchone()[0]
        return [dict(r) for r in rows], total

    def remove(self, rec_uuid: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM apps WHERE uuid = ?", (rec_uuid,))
        return cur.rowcount > 0

    def children_of(self, rec_uuid: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT uuid FROM apps WHERE parent_id = ? ORDER BY created_at", (rec_uuid,)
        ).fetchall()
        return [dict(r) for r in rows]
