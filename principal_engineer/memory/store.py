"""SQLite WAL + FTS5 persistent memory store with LIKE fallback."""

from __future__ import annotations

import contextlib
import re
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from principal_engineer.memory.secrets import SecretRefusedError, detect_secret

VALID_CATEGORIES = (
    "setup_fact",
    "decision",
    "lesson",
    "fact",
    "research",
    "auto_capture",
)

AUTO_CAPTURE_TTL_DAYS = 30
AUTO_CAPTURE_MAX_ROWS = 500
SNIPPET_MAX_CHARS = 120
SEARCH_HARD_CAP = 5

_SPACE_RE = re.compile(r"\s+")
_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


_URL_RE = re.compile(r"https?://([^/\s)>\]\"']+)[^\s)>\]\"']*", re.IGNORECASE)


def _require_research_sources(text: str) -> None:
    """Research notes must cite a URL; one source is only allowed when marked `unverified`."""
    hosts = {m.group(1).lower().removeprefix("www.") for m in _URL_RE.finditer(text)}
    if not hosts:
        raise ValueError(
            "Refused research note: cite a source URL (https://...) in the body or `source`."
        )
    if len(hosts) < 2 and "unverified" not in text.lower():
        raise ValueError(
            "Refused research note: one source only. Add a second independent source URL "
            "or mark the claim `unverified`."
        )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _normalize_key(value: str) -> str:
    return _SPACE_RE.sub(" ", (value or "").strip().lower())


def _truncate_snippet(text: str, limit: int = SNIPPET_MAX_CHARS) -> str:
    compact = _SPACE_RE.sub(" ", (text or "").strip())
    if len(compact) <= limit:
        return compact
    return compact[: max(0, limit - 3)].rstrip() + "..."


def _build_fts_query(query: str) -> str:
    tokens = _FTS_TOKEN_RE.findall(query or "")
    if not tokens:
        return ""
    return " ".join(f'"{t}"' for t in tokens[:8])


class MemoryStore:
    """Thread/process-safe local SQLite store shared across all coding agents."""

    def __init__(self, db_path: str | Path, force_no_fts5: bool = False) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.force_no_fts5 = force_no_fts5
        self.fts5_enabled = False
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        last_err: Exception | None = None
        for attempt in range(5):
            con: sqlite3.Connection | None = None
            try:
                con = sqlite3.connect(self.db_path, timeout=5.0)
                con.row_factory = sqlite3.Row
                con.execute("PRAGMA journal_mode=WAL;")
                con.execute("PRAGMA synchronous=NORMAL;")
                con.execute("PRAGMA busy_timeout=5000;")
                yield con
                con.commit()
                return
            except sqlite3.OperationalError as exc:
                last_err = exc
                if con is not None:
                    con.rollback()
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise
            finally:
                if con is not None:
                    con.close()
        raise sqlite3.OperationalError(f"SQLite busy after retries: {last_err}")

    def _init_schema(self) -> None:
        with self._connect() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    project TEXT NOT NULL DEFAULT '_global',
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    title_norm TEXT NOT NULL,
                    body TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    retrieval_count INTEGER NOT NULL DEFAULT 0,
                    superseded_by TEXT REFERENCES items(id)
                )
                """
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_scope ON items (project, category, superseded_by)"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_autocap ON items (category, created_at)"
            )
            if not self.force_no_fts5:
                try:
                    con.execute(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
                            item_id UNINDEXED,
                            title,
                            body,
                            tags
                        )
                        """
                    )
                    self.fts5_enabled = True
                except sqlite3.OperationalError:
                    self.fts5_enabled = False

    def _sync_fts(
        self, con: sqlite3.Connection, item_id: str, title: str, body: str, tags: str
    ) -> None:
        if not self.fts5_enabled:
            return
        con.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
        con.execute(
            "INSERT INTO items_fts (item_id, title, body, tags) VALUES (?, ?, ?, ?)",
            (item_id, title, body, tags),
        )

    def _prune_auto_capture(self, con: sqlite3.Connection, now: datetime) -> None:
        cutoff = _iso(now - timedelta(days=AUTO_CAPTURE_TTL_DAYS))
        expired = [
            row["id"]
            for row in con.execute(
                "SELECT id FROM items WHERE category = 'auto_capture' AND created_at < ?",
                (cutoff,),
            ).fetchall()
        ]
        if expired:
            placeholders = ",".join("?" for _ in expired)
            con.execute(f"DELETE FROM items WHERE id IN ({placeholders})", expired)
            if self.fts5_enabled:
                con.execute(
                    f"DELETE FROM items_fts WHERE item_id IN ({placeholders})", expired
                )

        overflow = [
            row["id"]
            for row in con.execute(
                """
                SELECT id FROM items
                WHERE category = 'auto_capture'
                ORDER BY created_at DESC
                LIMIT -1 OFFSET ?
                """,
                (AUTO_CAPTURE_MAX_ROWS,),
            ).fetchall()
        ]
        if overflow:
            placeholders = ",".join("?" for _ in overflow)
            con.execute(f"DELETE FROM items WHERE id IN ({placeholders})", overflow)
            if self.fts5_enabled:
                con.execute(
                    f"DELETE FROM items_fts WHERE item_id IN ({placeholders})", overflow
                )

    def add(
        self,
        title: str,
        body: str,
        category: str = "fact",
        project: str = "_global",
        tags: str = "",
        source: str = "",
    ) -> dict[str, Any]:
        """Insert or deduplicate-update a memory item after secret checks."""
        if category not in VALID_CATEGORIES:
            raise ValueError(f"Invalid category '{category}'. Expected one of {VALID_CATEGORIES}.")

        clean_title = (title or "").strip()
        clean_body = (body or "").strip()
        clean_project = (project or "_global").strip() or "_global"
        clean_tags = (tags or "").strip()
        clean_source = (source or "").strip()

        if not clean_title or not clean_body:
            raise ValueError("Both title and body are required.")

        for field_val in (clean_title, clean_body, clean_tags):
            secret_reason = detect_secret(field_val)
            if secret_reason:
                raise SecretRefusedError(
                    f"Refused to store memory: detected {secret_reason}."
                )

        if category == "research":
            _require_research_sources(f"{clean_body}\n{clean_source}\n{clean_tags}")

        title_norm = _normalize_key(clean_title)
        now = _utc_now()
        now_iso = _iso(now)

        with self._connect() as con:
            existing = con.execute(
                """
                SELECT * FROM items
                WHERE project = ? AND category = ? AND title_norm = ? AND superseded_by IS NULL
                LIMIT 1
                """,
                (clean_project, category, title_norm),
            ).fetchone()

            if existing is not None:
                item_id = existing["id"]
                con.execute(
                    """
                    UPDATE items
                    SET title = ?, body = ?, tags = ?, source = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_title, clean_body, clean_tags, clean_source, now_iso, item_id),
                )
                self._sync_fts(con, item_id, clean_title, clean_body, clean_tags)
                action = "updated"
            else:
                item_id = uuid.uuid4().hex[:12]
                con.execute(
                    """
                    INSERT INTO items (
                        id, project, category, title, title_norm, body, tags, source,
                        created_at, updated_at, retrieval_count, superseded_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL)
                    """,
                    (
                        item_id,
                        clean_project,
                        category,
                        clean_title,
                        title_norm,
                        clean_body,
                        clean_tags,
                        clean_source,
                        now_iso,
                        now_iso,
                    ),
                )
                self._sync_fts(con, item_id, clean_title, clean_body, clean_tags)
                action = "created"

            if category == "auto_capture":
                self._prune_auto_capture(con, now)

        return {
            "id": item_id,
            "action": action,
            "project": clean_project,
            "category": category,
            "title": clean_title,
        }

    def supersede(
        self,
        old_id: str,
        title: str,
        body: str,
        reason: str = "",
        tags: str = "",
    ) -> dict[str, Any]:
        """Create a replacement item and link the old item's `superseded_by`."""
        clean_title = (title or "").strip()
        clean_body = (body or "").strip()
        if not clean_title or not clean_body:
            raise ValueError("Both title and body are required to supersede.")

        for field_val in (clean_title, clean_body, tags, reason):
            secret_reason = detect_secret(field_val)
            if secret_reason:
                raise SecretRefusedError(
                    f"Refused to supersede memory: detected {secret_reason}."
                )

        now_iso = _iso(_utc_now())
        new_id = uuid.uuid4().hex[:12]

        with self._connect() as con:
            old_row = con.execute(
                "SELECT * FROM items WHERE id = ?", (old_id,)
            ).fetchone()
            if old_row is None:
                raise KeyError(f"Memory item '{old_id}' not found.")

            merged_tags = tags.strip() or old_row["tags"]
            source_note = reason.strip() or f"supersedes:{old_id}"
            con.execute(
                """
                INSERT INTO items (
                    id, project, category, title, title_norm, body, tags, source,
                    created_at, updated_at, retrieval_count, superseded_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL)
                """,
                (
                    new_id,
                    old_row["project"],
                    old_row["category"],
                    clean_title,
                    _normalize_key(clean_title),
                    clean_body,
                    merged_tags,
                    source_note,
                    now_iso,
                    now_iso,
                ),
            )
            con.execute(
                "UPDATE items SET superseded_by = ?, updated_at = ? WHERE id = ?",
                (new_id, now_iso, old_id),
            )
            self._sync_fts(con, new_id, clean_title, clean_body, merged_tags)

        return {
            "id": new_id,
            "supersedes": old_id,
            "project": old_row["project"],
            "category": old_row["category"],
            "title": clean_title,
        }

    def search(
        self,
        query: str = "",
        project: str | None = None,
        category: str | None = None,
        limit: int = SEARCH_HARD_CAP,
        include_superseded: bool = False,
    ) -> list[dict[str, Any]]:
        """Search active memory items, prioritizing setup_fact and capping snippets."""
        capped_limit = max(1, min(int(limit), SEARCH_HARD_CAP))
        where_clauses = []
        params: list[Any] = []

        if not include_superseded:
            where_clauses.append("i.superseded_by IS NULL")
        if project:
            where_clauses.append("i.project IN (?, '_global')")
            params.append(project)
        if category:
            if category not in VALID_CATEGORIES:
                raise ValueError(f"Invalid category '{category}'.")
            where_clauses.append("i.category = ?")
            params.append(category)

        priority_expr = (
            "CASE i.category "
            "WHEN 'setup_fact' THEN 0 "
            "WHEN 'decision' THEN 1 "
            "WHEN 'lesson' THEN 2 "
            "WHEN 'fact' THEN 3 "
            "WHEN 'research' THEN 4 "
            "WHEN 'auto_capture' THEN 9 "
            "ELSE 5 END"
        )

        clean_query = (query or "").strip()
        rows: list[sqlite3.Row] = []

        with self._connect() as con:
            if clean_query and self.fts5_enabled:
                fts_q = _build_fts_query(clean_query)
                if fts_q:
                    fts_where = list(where_clauses) + ["items_fts MATCH ?"]
                    sql = (
                        f"SELECT i.* FROM items_fts "
                        f"JOIN items i ON i.id = items_fts.item_id "
                        f"WHERE {' AND '.join(fts_where)} "
                        f"ORDER BY {priority_expr} ASC, bm25(items_fts) ASC, i.updated_at DESC "
                        f"LIMIT ?"
                    )
                    rows = con.execute(sql, [*params, fts_q, capped_limit]).fetchall()
                    if not rows and " " in fts_q:
                        # An agent query with one extra word ("deploy script") matches nothing under AND;
                        # fall back to OR so bm25 still ranks the items that share most terms.
                        rows = con.execute(sql, [*params, fts_q.replace('" "', '" OR "'), capped_limit]).fetchall()

            if clean_query and not rows:
                like_val = f"%{clean_query.lower()}%"
                like_where = list(where_clauses) + [
                    "(LOWER(i.title) LIKE ? OR LOWER(i.body) LIKE ? OR LOWER(i.tags) LIKE ?)"
                ]
                sql = (
                    f"SELECT i.* FROM items i "
                    f"WHERE {' AND '.join(like_where)} "
                    f"ORDER BY {priority_expr} ASC, i.updated_at DESC "
                    f"LIMIT ?"
                )
                rows = con.execute(
                    sql, [*params, like_val, like_val, like_val, capped_limit]
                ).fetchall()

            if not clean_query:
                where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
                sql = (
                    f"SELECT i.* FROM items i {where_sql} "
                    f"ORDER BY {priority_expr} ASC, i.updated_at DESC "
                    f"LIMIT ?"
                )
                rows = con.execute(sql, [*params, capped_limit]).fetchall()

            if rows:
                ids = [r["id"] for r in rows]
                placeholders = ",".join("?" for _ in ids)
                con.execute(
                    f"UPDATE items SET retrieval_count = retrieval_count + 1 WHERE id IN ({placeholders})",
                    ids,
                )

        return [
            {
                "id": r["id"],
                "project": r["project"],
                "category": r["category"],
                "title": r["title"],
                "snippet": _truncate_snippet(r["body"]),
                **({"tags": r["tags"]} if r["tags"] else {}),
            }
            for r in rows
        ]

    def recent(self, project: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
        """Return most recently updated active items (without incrementing retrieval_count)."""
        capped = max(1, min(int(limit), 20))
        with self._connect() as con:
            if project:
                rows = con.execute(
                    """
                    SELECT * FROM items
                    WHERE superseded_by IS NULL AND project IN (?, '_global')
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (project, capped),
                ).fetchall()
            else:
                rows = con.execute(
                    """
                    SELECT * FROM items
                    WHERE superseded_by IS NULL
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (capped,),
                ).fetchall()
        return [
            {
                "id": r["id"],
                "project": r["project"],
                "category": r["category"],
                "title": r["title"],
                "snippet": _truncate_snippet(r["body"]),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def delete(self, item_id: str) -> bool:
        """Delete an item permanently by id."""
        with self._connect() as con:
            cur = con.execute("DELETE FROM items WHERE id = ?", (item_id,))
            if self.fts5_enabled:
                con.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
            return cur.rowcount > 0

    def stats(self) -> dict[str, Any]:
        """Return store statistics for status and diagnostics."""
        with self._connect() as con:
            total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            active = con.execute(
                "SELECT COUNT(*) FROM items WHERE superseded_by IS NULL"
            ).fetchone()[0]
            by_cat = {
                row["category"]: row["cnt"]
                for row in con.execute(
                    "SELECT category, COUNT(*) AS cnt FROM items WHERE superseded_by IS NULL GROUP BY category"
                ).fetchall()
            }
            promo = [
                {"id": r["id"], "title": r["title"], "retrieval_count": r["retrieval_count"]}
                for r in con.execute(
                    """
                    SELECT id, title, retrieval_count FROM items
                    WHERE superseded_by IS NULL AND category != 'auto_capture' AND retrieval_count >= 3
                    ORDER BY retrieval_count DESC LIMIT 5
                    """
                ).fetchall()
            ]
        return {
            "db_path": str(self.db_path),
            "fts5_enabled": self.fts5_enabled,
            "total_items": total,
            "active_items": active,
            "by_category": by_cat,
            "promotion_candidates": promo,
        }
