"""Advisory lock for CLI ingestion commands.

Backend-aware locking:
- PostgreSQL: uses pg_advisory_xact_lock (transaction-scoped, works across processes)
- SQLite: uses fcntl.flock (file-based, works across processes on same FS)
"""

from __future__ import annotations

import fcntl
import logging
import os
import time
from typing import Any

logger = logging.getLogger("data.lock")

LOCK_TIMEOUT_SECONDS = 5
LOCK_RETRY_INTERVAL = 0.5

# Lock ID for PostgreSQL advisory locks (arbitrary but unique)
PG_LOCK_ID = 987654321


class IngestionLock:
    """Advisory lock for ingestion operations.

    Backend-aware:
    - If DATABASE_URL is set (PostgreSQL): uses pg_advisory_xact_lock
    - Otherwise (SQLite): uses fcntl.flock file-based lock

    Parameters
    ----------
    db_path : str
        Path to the SQLite database (used for SQLite backend).
        Ignored for PostgreSQL backend.
    timeout : float
        Maximum seconds to wait for the lock. Default 5.
    """

    def __init__(self, db_path: str, timeout: float = LOCK_TIMEOUT_SECONDS) -> None:
        self.db_path = db_path
        self.timeout = timeout
        self._backend = self._detect_backend()
        self.lock_file_path = os.path.join(
            os.path.dirname(os.path.abspath(db_path)), ".ingest.lock"
        ) if self._backend == "sqlite" else None
        self._fd: int | None = None
        self._conn = None

    def _detect_backend(self) -> str:
        import os
        if os.environ.get("DATABASE_URL") or os.environ.get("HLQ_STORAGE__DATABASE_URL"):
            return "postgres"
        return "sqlite"

    def __enter__(self) -> IngestionLock:
        self.acquire()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.release()

    def acquire(self) -> None:
        """Acquire the advisory lock, waiting up to `timeout` seconds."""
        if self._backend == "postgres":
            self._acquire_pg()
        else:
            self._acquire_sqlite()

    def release(self) -> None:
        """Release the advisory lock."""
        if self._backend == "postgres":
            self._release_pg()
        else:
            self._release_sqlite()

    def _acquire_pg(self) -> None:
        """Acquire a PostgreSQL advisory lock."""
        import os

        import psycopg

        dsn = os.environ.get("DATABASE_URL") or os.environ.get("HLQ_STORAGE__DATABASE_URL")
        if not dsn:
            raise RuntimeError("DATABASE_URL required for PostgreSQL lock")

        start = time.monotonic()
        while True:
            try:
                self._conn = psycopg.connect(dsn, connect_timeout=5)
                with self._conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_xact_lock(%s)", (PG_LOCK_ID,))
                # Lock is transaction-scoped; keep connection open until release
                logger.debug("Acquired PostgreSQL advisory lock: %s", PG_LOCK_ID)
                return
            except Exception:
                if self._conn:
                    self._conn.close()
                    self._conn = None
                if time.monotonic() - start >= self.timeout:
                    raise RuntimeError(
                        f"Could not acquire advisory lock after {self.timeout}s. "
                        "Another ingestion process may be running."
                    ) from None
                time.sleep(LOCK_RETRY_INTERVAL)

    def _release_pg(self) -> None:
        """Release a PostgreSQL advisory lock (connection close releases xact lock)."""
        if self._conn and not self._conn.closed:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
            logger.debug("Released PostgreSQL advisory lock: %s", PG_LOCK_ID)

    def _acquire_sqlite(self) -> None:
        """Acquire a file-based advisory lock (SQLite backend)."""
        start = time.monotonic()
        while True:
            try:
                self._fd = os.open(self.lock_file_path, os.O_CREAT | os.O_RDWR)
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.ftruncate(self._fd, 0)
                os.write(self._fd, str(os.getpid()).encode())
                os.fsync(self._fd)
                logger.debug("Acquired ingestion lock: %s", self.lock_file_path)
                return
            except (BlockingIOError, OSError):
                if self._fd is not None:
                    os.close(self._fd)
                    self._fd = None
                if time.monotonic() - start >= self.timeout:
                    raise RuntimeError(
                        f"Could not acquire ingestion lock after {self.timeout}s. "
                        "Another ingestion process may be running. "
                        f"Lock file: {self.lock_file_path}"
                    ) from None
                time.sleep(LOCK_RETRY_INTERVAL)

    def _release_sqlite(self) -> None:
        """Release a file-based advisory lock (SQLite backend)."""
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
            try:
                os.remove(self.lock_file_path)
            except OSError:
                pass
            logger.debug("Released ingestion lock: %s", self.lock_file_path)


__all__ = ["IngestionLock", "LOCK_TIMEOUT_SECONDS", "PG_LOCK_ID"]
