"""ToS-safe local SQLite SHA-256 research cache and per-task request counter."""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

PROVIDER_ALLOW_RAW_CACHE: dict[str, bool] = {
    "duckduckgo": True,
    "exa": True,
    "tavily": True,
    "brave": False,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def cache_key(kind: str, provider: str, target: str, extra: str = "") -> str:
    """Compute a deterministic SHA-256 key for a search query or URL."""
    raw = f"{kind}:{provider}:{target.strip().lower()}:{extra.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ResearchCache:
    """Local SQLite WAL cache + request budget tracker."""

    def __init__(self, db_path: str | Path, ttl_hours: int = 24) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl_hours = max(1, int(ttl_hours))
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
        raise sqlite3.OperationalError(f"ResearchCache busy: {last_err}")

    def _init_schema(self) -> None:
        with self._connect() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_entries (
                    key TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS request_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    query_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def get(self, key: str) -> Any | None:
        """Return cached payload if present and unexpired, else None."""
        now_iso = _iso(_utc_now())
        with self._connect() as con:
            row = con.execute(
                "SELECT payload_json, expires_at FROM cache_entries WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            if row["expires_at"] < now_iso:
                con.execute("DELETE FROM cache_entries WHERE key = ?", (key,))
                return None
            return json.loads(row["payload_json"])

    def put(self, key: str, kind: str, provider: str, payload: Any) -> None:
        """Store payload respecting provider raw-snippet caching rules."""
        now = _utc_now()
        allow_raw = PROVIDER_ALLOW_RAW_CACHE.get(provider.lower(), False)
        to_store = payload
        if kind == "search" and not allow_raw and isinstance(payload, list):
            # ToS-safe metadata-only cache when provider restricts raw snippet storage.
            to_store = [
                {
                    "title": str(item.get("title", "")),
                    "url": str(item.get("url", "")),
                    "date": str(item.get("date", _iso(now)[:10])),
                    "metadata_only": True,
                }
                for item in payload
                if isinstance(item, dict)
            ]

        expires = _iso(now + timedelta(hours=self.ttl_hours))
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO cache_entries (key, kind, provider, payload_json, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (
                    key,
                    kind,
                    provider.lower(),
                    json.dumps(to_store, ensure_ascii=False),
                    _iso(now),
                    expires,
                ),
            )

    def count_task_requests(self, task_id: str) -> int:
        """Return number of live network requests recorded for `task_id`."""
        with self._connect() as con:
            row = con.execute(
                "SELECT COUNT(*) FROM request_log WHERE task_id = ?", (task_id,)
            ).fetchone()
            return int(row[0]) if row else 0

    def record_request(self, task_id: str, provider: str, kind: str, query_hash: str) -> None:
        """Log one live outbound network request."""
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO request_log (task_id, provider, kind, query_hash, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, provider.lower(), kind, query_hash, _iso(_utc_now())),
            )

    def stats(self) -> dict[str, Any]:
        """Return summary statistics for CLI and Control Panel."""
        with self._connect() as con:
            cache_count = con.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0]
            total_reqs = con.execute("SELECT COUNT(*) FROM request_log").fetchone()[0]
            by_prov = {
                r["provider"]: r["cnt"]
                for r in con.execute(
                    "SELECT provider, COUNT(*) AS cnt FROM request_log GROUP BY provider"
                ).fetchall()
            }
        return {
            "db_path": str(self.db_path),
            "cached_entries": int(cache_count),
            "total_requests": int(total_reqs),
            "requests_by_provider": by_prov,
        }
