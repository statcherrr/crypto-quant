"""SQLite online backup utilities.

Provides consistent online backups using SQLite's backup API, integrity
verification, and retention management.

These utilities are used by:
- The in-process scheduler in api/server.py (automated daily backups)
- The CLI `backup` command (manual on-demand backups)

Safety:
- Uses sqlite3.Connection.backup() for page-by-page consistent copies.
- The source database remains open and usable during backup.
- Backup files are NOT stored on the same disk as the live database
  unless explicitly configured to do so (see HLQ_BACKUP_DIR).
- Backup files include a timestamp for rotation and audit.

Limitations:
- Backups stored on the same persistent disk are NOT disaster recovery.
- True off-site backup requires external storage (S3, etc.) and credentials.
- Off-site backup is NOT operational until configured and tested.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from typing import Any

logger = logging.getLogger("data.backup")

DEFAULT_BACKUP_DIR = "/var/data/backups"
DEFAULT_RETENTION = 7


def backup_database(
    db_path: str,
    backup_dir: str | None = None,
    retention_count: int = DEFAULT_RETENTION,
) -> str:
    """Create an online backup of the SQLite database at db_path.

    Uses SQLite's online backup API (Connection.backup()) to produce a
    consistent copy without locking the source database. The source database
    remains open and usable during the backup.

    Args:
        db_path: Path to the source SQLite database.
        backup_dir: Directory to store backup files. Defaults to HLQ_BACKUP_DIR
            env var, then /var/data/backups.
        retention_count: Number of recent backups to keep. Older backups are
            deleted. Set to 0 to disable rotation.

    Returns:
        Path to the created backup file.

    Raises:
        RuntimeError: If the backup directory is not writable, the source
            database does not exist, or the backup fails.
    """
    backup_dir = backup_dir or os.getenv("HLQ_BACKUP_DIR", DEFAULT_BACKUP_DIR)
    parent = os.path.dirname(os.path.abspath(backup_dir))

    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Cannot create backup directory {parent}: {exc}") from exc

    if not os.access(parent, os.W_OK):
        raise RuntimeError(f"Backup directory {parent} is not writable.")

    if not os.path.exists(db_path):
        raise RuntimeError(f"Source database {db_path} does not exist.")

    os.makedirs(backup_dir, exist_ok=True)

    timestamp = time.strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(backup_dir, f"market_data_{timestamp}.db")

    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(db_path, timeout=10)
        dst_conn = sqlite3.connect(backup_path, timeout=10)
        src_conn.backup(dst_conn)
    except Exception as exc:
        # Clean up partially created backup file
        if os.path.exists(backup_path):
            try:
                os.remove(backup_path)
            except OSError:
                pass
        raise RuntimeError(f"Online backup failed: {exc}") from exc
    finally:
        if dst_conn:
            dst_conn.close()
        if src_conn:
            src_conn.close()

    logger.info("Online backup created: %s", backup_path)

    # Verify backup integrity
    verify_backup(backup_path)

    # Rotate old backups
    if retention_count > 0:
        _rotate_backups(backup_dir, retention_count)

    return backup_path


def verify_backup(backup_path: str) -> bool:
    """Verify the integrity of a backup file using PRAGMA integrity_check.

    Args:
        backup_path: Path to the backup SQLite database.

    Returns:
        True if the backup passes integrity check.

    Raises:
        RuntimeError: If the integrity check fails or the file is not a
            valid SQLite database.
    """
    if not os.path.exists(backup_path):
        raise RuntimeError(f"Backup file not found: {backup_path}")

    try:
        conn = sqlite3.connect(backup_path, timeout=5)
        cursor = conn.execute("PRAGMA integrity_check;")
        result = cursor.fetchone()
        conn.close()

        if result and result[0] == "ok":
            logger.info("Backup integrity check passed: %s", backup_path)
            return True
        else:
            raise RuntimeError(
                f"Backup integrity check failed: {result[0] if result else 'unknown'}"
            )
    except Exception as exc:
        raise RuntimeError(f"Backup verification failed: {exc}") from exc


def _rotate_backups(backup_dir: str, retention_count: int) -> None:
    """Remove old backup files, keeping only the most recent `retention_count`.

    Keeps files matching market_data_*.db under backup_dir.
    """
    if not os.path.isdir(backup_dir):
        return

    files = [
        f
        for f in os.listdir(backup_dir)
        if f.startswith("market_data_") and f.endswith(".db")
    ]
    files.sort(reverse=True)

    for old_file in files[retention_count:]:
        old_path = os.path.join(backup_dir, old_file)
        try:
            os.remove(old_path)
            logger.info("Rotated old backup: %s", old_path)
        except OSError as exc:
            logger.warning("Failed to rotate old backup %s: %s", old_path, exc)


def list_backups(backup_dir: str | None = None) -> list[dict[str, Any]]:
    """List available backup files with metadata.

    Returns a list of dicts with 'filename', 'path', 'size_bytes', 'created_at'.
    """
    backup_dir = backup_dir or os.getenv("HLQ_BACKUP_DIR", DEFAULT_BACKUP_DIR)
    if not os.path.isdir(backup_dir):
        return []

    backups = []
    for f in os.listdir(backup_dir):
        if f.startswith("market_data_") and f.endswith(".db"):
            path = os.path.join(backup_dir, f)
            try:
                stat = os.stat(path)
                backups.append(
                    {
                        "filename": f,
                        "path": path,
                        "size_bytes": stat.st_size,
                        "created_at": time.strftime(
                            "%Y-%m-%dT%H:%M:%SZ", time.localtime(stat.st_mtime)
                        ),
                    }
                )
            except OSError:
                continue

    backups.sort(key=lambda b: b["created_at"], reverse=True)
    return backups


__all__ = [
    "backup_database",
    "verify_backup",
    "list_backups",
    "DEFAULT_BACKUP_DIR",
    "DEFAULT_RETENTION",
]
