"""One SQLite connection helper for the memory store and the research cache."""

from __future__ import annotations

import contextlib
import sqlite3
import time
from pathlib import Path
from typing import Callable, Iterator


@contextlib.contextmanager
def open_db(
    db_path: Path, setup: Callable[[sqlite3.Connection], None] | None = None
) -> Iterator[sqlite3.Connection]:
    """WAL connection that commits on success and rolls back on any error.

    `busy_timeout` makes SQLite wait for locks itself, so only opening the connection is retried:
    a @contextmanager generator cannot re-run the caller's `with` body after an error.
    """
    con: sqlite3.Connection | None = None
    last_err: Exception | None = None
    for attempt in range(5):
        try:
            con = sqlite3.connect(db_path, timeout=5.0)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA journal_mode=WAL;")
            con.execute("PRAGMA synchronous=NORMAL;")
            con.execute("PRAGMA busy_timeout=5000;")
            if setup is not None:
                setup(con)
            break
        except sqlite3.OperationalError as exc:
            last_err = exc
            if con is not None:
                con.close()
                con = None
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
    if con is None:
        raise sqlite3.OperationalError(f"SQLite busy after retries: {last_err}")
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
