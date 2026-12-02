"""File-based advisory lock for CLI ingestion commands.

Prevents concurrent or duplicate ingestion when multiple CLI processes
(or a CLI process and the in-process scheduler) attempt to modify the
SQLite database simultaneously.

Usage:
    from data.lock import IngestionLock

    with IngestionLock(db_path) as lock:
        # perform ingestion
        pass

The lock file is stored next to the database file. It uses fcntl on
Unix-like systems (macOS, Linux) for atomic locking.

Safety:
- The lock is advisory, not mandatory. It only works if all processes
  use this module. The scheduler (api/server.py) does NOT acquire this
  lock for backups (backups use SQLite's online backup API, which is safe).
- CLI ingestion commands should acquire the lock before starting work.
- If the lock cannot be acquired, the CLI command exits with an error.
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


class IngestionLock:
    """Advisory file-based lock for ingestion operations.

    Parameters
    ----------
    db_path : str
        Path to the SQLite database. The lock file is created in the
        same directory.
    timeout : float
        Maximum seconds to wait for the lock. Default 5.
    """

    def __init__(self, db_path: str, timeout: float = LOCK_TIMEOUT_SECONDS) -> None:
        self.db_path = db_path
        self.timeout = timeout
        self.lock_file_path = os.path.join(
            os.path.dirname(os.path.abspath(db_path)), ".ingest.lock"
        )
        self._fd: int | None = None

    def __enter__(self) -> IngestionLock:
        self.acquire()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.release()

    def acquire(self) -> None:
        """Acquire the advisory lock, waiting up to `timeout` seconds."""
        start = time.monotonic()
        while True:
            try:
                self._fd = os.open(self.lock_file_path, os.O_CREAT | os.O_RDWR)
                # Try to acquire an exclusive lock (non-blocking)
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # Write PID for debugging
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

    def release(self) -> None:
        """Release the advisory lock."""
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
            # Remove the lock file (best effort)
            try:
                os.remove(self.lock_file_path)
            except OSError:
                pass
            logger.debug("Released ingestion lock: %s", self.lock_file_path)


__all__ = ["IngestionLock", "LOCK_TIMEOUT_SECONDS"]
