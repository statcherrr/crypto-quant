"""Minimal HTTP health check and status server using Python stdlib http.server.

Architecture: Single disk-backed Render Web Service (Option A).
- One paid Render Web Service owns the persistent disk.
- API, scheduler, and paper-trading processes run within this service.
- SQLite is accessed only by this service (no concurrent access).
- Background scheduler runs in-process (exactly one instance).

Phase 1 read-only guarantees:
- No order submission, no credential handling
- Reads from local SQLite database only
- No network calls beyond what the connector already makes
- All responses are static or derived from stored data only
- No sensitive internal information exposed in API responses

Usage in production (Render):
  python api/server.py           # serves on 0.0.0.0:$PORT
  The PORT env var is set by Render; default 8080 for local use.
"""

from __future__ import annotations

import json
import logging
import os
import os.path
import signal
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

# ---------------------------------------------------------------------------
# Path bootstrap
# ---------------------------------------------------------------------------

# When started as `python api/server.py`, Python puts the `api/` directory on
# sys.path — not the repository root. The package does not need to be installed
# as a distribution, so make the project root importable explicitly. This keeps
# `python api/server.py` working from a clean checkout with only
# `pip install -r requirements.txt`.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Backend detection: PostgreSQL (production) or SQLite (local dev)
from config import Settings  # noqa: E402
from data.lock import IngestionLock  # noqa: E402

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_PORT = int(os.getenv("PORT", "8080"))

# MIME types for static file serving
MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("api.server")


def _setup_logging() -> None:
    """Configure structured logging for the API server."""
    level_str = os.getenv("HLQ_LOGGING__LEVEL", "INFO").upper()
    level = getattr(logging, level_str, logging.INFO)
    json_logs = os.getenv("HLQ_LOGGING__JSON_LOGS", "false").lower() == "true"

    root = logging.getLogger()
    root.setLevel(level)

    # Remove existing handlers to avoid duplicates
    for handler in root.handlers[:]:
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)

    if json_logs:
        import json as _json

        class _JournalEntry:
            """Minimal JSON log entry to avoid format string issues."""

            __slots__ = ("timestamp", "level", "logger", "message", "exception")

            def __init__(self, record: logging.LogRecord) -> None:
                self.timestamp = self.formatTime(record)
                self.level = record.levelname
                self.logger = record.name
                self.message = record.getMessage()
                if record.exc_info:
                    self.exception = self.formatException(record.exc_info)
                else:
                    self.exception = None

            def __str__(self) -> str:
                entry = {
                    "timestamp": self.timestamp,
                    "level": self.level,
                    "logger": self.logger,
                    "message": self.message,
                }
                if self.exception:
                    entry["exception"] = self.exception
                return _json.dumps(entry)

        class _JsonFormatter(logging.Formatter):
            def format(self, record: logging.LogRecord) -> str:
                entry = _JournalEntry(record)
                return str(entry)

        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
        )

    root.addHandler(handler)


_setup_logging()

# ---------------------------------------------------------------------------
# Database path resolution and validation
# ---------------------------------------------------------------------------
# Database path resolution and validation (backend-aware)
# ---------------------------------------------------------------------------

DB_PATH = os.getenv("HLQ_STORAGE__DATABASE_PATH", "var/market_data.db")


def _detect_backend(settings: Settings | None = None) -> str:
    """Return 'postgres' or 'sqlite' based on configuration."""
    from config import _detect_backend as _db_detect
    if settings is None:
        from config import Settings
        settings = Settings()
    # Use result from config detection first
    result = _db_detect(settings)
    # Also check raw env vars for DATABASE_URL (Render sets this directly)
    import os
    raw_db_url = os.environ.get("DATABASE_URL")
    hlq_db_url = os.environ.get("HLQ_STORAGE__DATABASE_URL")
    if raw_db_url and raw_db_url != settings.storage.database_url:
        return "postgres"
    if hlq_db_url and hlq_db_url != settings.storage.database_url:
        return "postgres"
    return result


def _resolve_db_path() -> str:
    """Return the database path or DSN based on current backend."""
    backend = _detect_backend()
    if backend == "postgres":
        from config import get_store
        store = get_store()  # type: ignore
        return store.dsn  # type: ignore
    # SQLite fallback
    return DB_PATH


def _validate_db_path() -> None:
    """Validate that the configured database is usable for persistence.

    Strict production enforcement: requires DATABASE_URL when in production
    (PORT env var set by Render, or HLQ_MODE set to research/paper).
    SQLite is only available for local development (no PORT, no DATABASE_URL).
    Raises RuntimeError with a clear message if configuration is invalid.
    """
    import os

    from config import Settings

    # Production signal: Render always sets PORT env var.
    # When PORT is set (Render) or HLQ_PRODUCTION=true, DATABASE_URL is required.
    # When neither is set (local dev), SQLite fallback is allowed.
    is_render = os.environ.get("PORT") is not None
    is_production = is_render or os.environ.get("HLQ_PRODUCTION", "").lower() == "true"
    settings = Settings()  # create settings for backend detection
    backend = _detect_backend(settings)

    if is_production and backend == "sqlite":
        raise RuntimeError(
            "Production mode detected but no DATABASE_URL is set. "
            "Set DATABASE_URL (or HLQ_STORAGE__DATABASE_URL) to your Supabase "
            "PostgreSQL connection string. SQLite fallback is only for local "
            "development (no PORT, HLQ_PRODUCTION not set)."
        )

    if backend == "postgres":
        # Production: DATABASE_URL must be set and valid.
        # settings.storage.database_url may be None because DATABASE_URL env var
        # (without HLQ_ prefix) is not auto-loaded by pydantic_settings.
        # Use it directly if present.
        dsn = settings.storage.database_url or os.environ.get("DATABASE_URL")
        if not dsn:
            raise RuntimeError(
                "DATABASE_URL is required for PostgreSQL backend. "
                "Set DATABASE_URL or HLQ_STORAGE__DATABASE_URL."
            )
        try:
            from data.postgres import PostgresStore
            store = PostgresStore(dsn)
            with store._cursor() as cur:
                cur.execute("SELECT 1")
            logger.info("PostgreSQL backend validated: DSN configured and reachable")
        except Exception as exc:
            raise RuntimeError(
                f"PostgreSQL backend validation failed: {exc}. "
                "Ensure DATABASE_URL or HLQ_STORAGE__DATABASE_URL is set."
            ) from exc
        return

    # SQLite backend - local development only
    # When not in production and no DATABASE_URL, SQLite is allowed for local dev.
    db_path = _resolve_db_path()
    parent = os.path.dirname(os.path.abspath(db_path))

    # Create parent directory if it doesn't exist
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(
            f"Cannot create database directory {parent}: {exc}"
        ) from exc

    # Check writability
    if not os.access(parent, os.W_OK):
        raise RuntimeError(
            f"Database directory {parent} is not writable. "
            "Persistent storage may be unavailable."
        )

    # Refuse to run if the path is in ephemeral storage (/tmp or similar).
    # In production (Render), the database MUST be on persistent storage.
    # Do not silently fall back to ephemeral storage.
    ephemeral_prefixes = ("/tmp", "/var/tmp", "/dev/shm")
    if any(parent.startswith(p) for p in ephemeral_prefixes):
        raise RuntimeError(
            f"Database path {db_path} is in ephemeral storage ({parent}). "
            "Persistent storage is required. Configure "
            "HLQ_STORAGE__DATABASE_PATH to a persistent disk path "
            "(e.g., /var/data/market_data.db)."
        )

    logger.info("Database path validated: %s", db_path)


def _check_db_health() -> dict[str, Any]:
    """Check database connectivity and return health status.

    Backend-aware: returns status for both SQLite and PostgreSQL.
    Does not expose internal file paths or sensitive data.
    """
    backend = _detect_backend()
    if backend == "postgres":
        from config import get_store
        try:
            with get_store()._cursor() as cur:
                cur.execute("SELECT 1")
            return {"status": "ok", "detail": "Database accessible."}
        except Exception as exc:
            logger.error("PostgreSQL health check failed: %s", exc)
            return {
                "status": "error",
                "detail": "Database connection failed."
            }
    # SQLite path
    db_path = _resolve_db_path()
    if not os.path.exists(db_path):
        return {
            "status": "error",
            "detail": "Database file not found. Run data collection to initialise.",
        }
    try:
        conn = sqlite3.connect(db_path, timeout=5)
        conn.execute("SELECT 1")
        conn.close()
        return {"status": "ok", "detail": "Database accessible."}
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        return {
            "status": "error",
            "detail": "Database connection failed."
        }


def _query(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    """Execute a read-only SQL query."""
    from config import _detect_backend
    _detect_backend()
    store = _get_store()
    try:
        with store._cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            if hasattr(rows[0], "keys"):  # psycopg dict_row
                return [dict(r) for r in rows]
            # sqlite3.Row
            return [dict(r) for r in rows]
    except Exception as exc:
        logger.error("DB query failed: %s", exc)
        raise


def _get_store():
    """Return the global store instance, initializing if needed."""
    global _store
    if _store is None:
        from config import get_store as _get_store_func
        _store = _get_store_func()
    return _store


# ---------------------------------------------------------------------------
# Background scheduler (in-process, single instance, backup + heartbeat)
# ---------------------------------------------------------------------------

_scheduler_thread: threading.Thread | None = None
_scheduler_running = threading.Event()
_scheduler_lock = threading.Lock()
_last_backup_run: float = 0.0
BACKUP_INTERVAL_SECONDS = 24 * 3600  # daily backup
_last_health_heartbeat: float = 0.0


def _scheduler_loop() -> None:
    """Background scheduler loop running within the web service process.

    Responsibilities:
    - Log a heartbeat every HEARTBEAT_INTERVAL seconds.
    - Perform an online SQLite backup every BACKUP_INTERVAL_SECONDS.
    - Catch all exceptions so one failure does not kill future scheduling.
    - Be idempotent: safe to re-run after restart; no duplicate execution.

    The scheduler runs as a daemon thread, so it does not prevent process exit.
    SIGTERM clears _scheduler_running and waits for the thread to join (timeout).
    """
    global _last_backup_run, _last_health_heartbeat

    scheduler_name = threading.current_thread().name
    logger.info("Scheduler thread %s started.", scheduler_name)

    _scheduler_running.set()
    _last_health_heartbeat = time.monotonic()

    heartbeat_interval = 30  # seconds
    next_heartbeat = _last_health_heartbeat
    next_backup = _last_backup_run + BACKUP_INTERVAL_SECONDS

    while _scheduler_running.is_set():
        try:
            now = time.monotonic()

            # Heartbeat: log every heartbeat_interval seconds
            if now >= next_heartbeat:
                logger.info("Scheduler heartbeat (still running).")
                next_heartbeat = now + heartbeat_interval

            # Online backup: only for SQLite backend (local dev).
            # PostgreSQL (Supabase) backups must be done manually via pg_dump/pg_restore.
            # Skipping automated backup in PG mode to avoid incompatible SQLite API calls.
            from config import Settings, _detect_backend
            _settings = Settings()
            _backend = _detect_backend(_settings)
            is_sqlite_backend = _backend == "sqlite"
            if now >= next_backup and is_sqlite_backend:
                try:
                    # Acquire IngestionLock to prevent overlap with CLI ingestion
                    # commands (cmd_universe, cmd_ingest, cmd_backfill).
                    # The lock is file-based and works across processes.
                    with IngestionLock(_resolve_db_path()):
                        _perform_online_backup()
                    _last_backup_run = now
                    logger.info("Online backup completed successfully.")
                    next_backup = now + BACKUP_INTERVAL_SECONDS
                except Exception as exc:
                    logger.error("Online backup failed: %s", exc)
                    # Retry in 60 seconds instead of waiting the full interval
                    next_backup = now + 60
            elif now >= next_backup:
                # PostgreSQL mode: log and skip SQLite backup; advise manual pg_dump
                logger.info("Skipping SQLite online backup — PostgreSQL mode. "
                            "Perform manual pg_dump/pg_restore for backups.")
                next_backup = now + BACKUP_INTERVAL_SECONDS

            # Sleep until the next interval
            # Use a short wait with check so we exit promptly on SIGTERM
            sleep_time = min(next_heartbeat - now, next_backup - now, 60)
            if sleep_time > 0:
                time.sleep(sleep_time)
        except Exception as exc:
            # Critical: never let an unexpected exception kill the scheduler loop.
            # Log and continue so future heartbeats/backups still fire.
            logger.error("Unexpected scheduler error: %s", exc, exc_info=True)
            # Sleep briefly so we don't spin on a tight-error loop
            time.sleep(5)

    logger.info("Scheduler thread %s stopping.", scheduler_name)


def _perform_online_backup() -> str:
    """Perform an online SQLite backup using the sqlite3 backup API.

    Only call when the SQLite backend is active (local development).
    In PostgreSQL mode, automated backups are disabled — use manual
    pg_dump/pg_restore instead. This function will raise an error or
    return a path that does not represent a valid backup when PG mode
    is active.
    """
    from data.backup import backup_database

    db_path = _resolve_db_path()
    # In PG mode, resolve_db_path returns the DSN; backup API expects a path.
    # SQLite backup should not run in PG mode; the scheduler guard above prevents it,
    # but we guard here too for safety.
    from config import Settings, _detect_backend
    if _detect_backend(Settings()) == "postgres":
        logger.warning("Backup requested but PostgreSQL mode is active; "
                       "skipping SQLite backup API. Use pg_dump manually.")
        return ""
    backup_dir = os.getenv("HLQ_BACKUP_DIR", "/var/data/backups")
    return backup_database(db_path, backup_dir=backup_dir, retention_count=7)


def _rotate_backups(retention_count: int = 7) -> None:
    """Remove old backup files, keeping only the most recent `retention_count` files.

    Keeps files matching the pattern market_data_*.db under the backup directory.
    Does not delete the live database.
    """
    backup_dir = os.getenv("HLQ_BACKUP_DIR", "/var/data/backups")
    if not os.path.isdir(backup_dir):
        return

    files = [
        f
        for f in os.listdir(backup_dir)
        if f.startswith("market_data_") and f.endswith(".db")
    ]
    # Sort by timestamp embedded in filename (newest first)
    files.sort(reverse=True)

    # Keep only the most recent `retention_count` files
    for old_file in files[retention_count:]:
        old_path = os.path.join(backup_dir, old_file)
        try:
            os.remove(old_path)
            logger.info("Rotated old backup: %s", old_path)
        except OSError as exc:
            logger.warning("Failed to rotate old backup %s: %s", old_path, exc)


def start_scheduler() -> None:
    """Start the background scheduler thread.

    Idempotent: safe to call if a scheduler is already running.
    """
    global _scheduler_thread
    with _scheduler_lock:
        if _scheduler_thread is not None and _scheduler_thread.is_alive():
            logger.info("Scheduler already running.")
            return
        _scheduler_running.set()
        _scheduler_thread = threading.Thread(
            target=_scheduler_loop,
            daemon=True,
            name="scheduler",
        )
        _scheduler_thread.start()
        logger.info("Scheduler thread started.")


def stop_scheduler() -> None:
    """Stop the background scheduler thread.

    Sends the stop signal and waits up to 5 seconds for the thread to join.
    After this call, the scheduler will no longer produce heartbeats or backups.
    """
    _scheduler_running.clear()
    if _scheduler_thread is not None:
        _scheduler_thread.join(timeout=5)
    logger.info("Scheduler stopped.")


# ---------------------------------------------------------------------------
# SIGTERM / SIGINT handling
# ---------------------------------------------------------------------------

_server_instance: HTTPServer | None = None


def _signal_handler(signum: int, _frame: Any) -> None:
    """Handle SIGTERM/SIGINT for graceful shutdown.

    Order of operations:
    1. Stop the scheduler (no new heartbeats/backups).
    2. Shutdown the HTTP server (no new requests processed).
    3. Exit the process.
    Does NOT attempt in-flight database writes — SQLite ACID ensures on-disk
    consistency; any pending writes in the WAL will be checkpointed on close.
    """
    sig_name = signal.Signals(signum).name
    logger.info("Received %s, initiating graceful shutdown.", sig_name)
    stop_scheduler()
    if _server_instance is not None:
        _server_instance.shutdown()
    # Small delay to let scheduler log its shutdown, then exit
    sys.exit(0)


signal.signal(signal.SIGTERM, _signal_handler)
signal.signal(signal.SIGINT, _signal_handler)


# ---------------------------------------------------------------------------
# Request handler
# ---------------------------------------------------------------------------


class ApiHandler(BaseHTTPRequestHandler):
    """Minimal request handler — GET /health, GET /status, GET /."""

    # Silence default stderr access-log noise; we use our own logger.
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Delegate to logger's built-in formatting which handles args correctly
        # (fixes TypeError from manual % formatting mismatch).
        logger.info(format, *args)

    def do_GET(self) -> None:  # noqa: N802
        # Strip query string for routing
        raw_path = self.path
        path = raw_path.split("?")[0].rstrip("/")

        # API routes (same origin, /api/ prefix)
        if path == "/api/health" or path == "/health":
            self._health()
        elif path == "/api/ready" or path == "/ready":
            self._ready()
        elif path == "/api/status" or path == "/status":
            self._status()
        # Static file serving
        elif path in ("", "/"):
            self._serve_static("index.html")
        else:
            # Try to serve as a static file
            rel = path.lstrip("/")
            if self._serve_static(rel):
                return
            self._respond(404, {"error": "not found"})

    def _serve_static(self, rel_path: str) -> bool:
        """Serve a static file from PROJECT_ROOT. Returns True if served."""
        # Prevent path traversal
        if ".." in rel_path or rel_path.startswith("/"):
            return False

        full_path = os.path.join(PROJECT_ROOT, rel_path)
        if not os.path.isfile(full_path):
            return False

        # Determine MIME type
        ext = os.path.splitext(full_path)[1].lower()
        content_type = MIME_TYPES.get(ext, "application/octet-stream")

        try:
            with open(full_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return True
        except OSError:
            return False

    # -- response helpers ----------------------------------------------------

    def _respond(self, status: int, body: dict[str, Any]) -> None:  # noqa: N802
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    # -- /health -------------------------------------------------------------

    def _health(self) -> None:
        """Process liveness check only — always returns 200.

        Does NOT check database connectivity. Use /ready for readiness.
        """
        self._respond(
            200,
            {
                "status": "ok",
                "process": "ok",
            },
        )

    def _ready(self) -> None:
        """Readiness check — returns 503 when DB is unavailable.

        Tests database connectivity and schema initialization.
        Returns 200 only when the database is reachable and schema exists.
        """
        db_health = _check_db_health()
        if db_health["status"] == "ok":
            # Also verify schema is initialized (check for a known table)
            schema_ok = False
            try:
                backend = _detect_backend()
                if backend == "postgres":
                    from config import get_store
                    store = get_store()
                    with store._cursor() as cur:
                        cur.execute("SELECT 1 FROM candles LIMIT 1")
                    schema_ok = True
                else:
                    # SQLite: check table exists
                    import sqlite3
                    db_path = _resolve_db_path()
                    conn = sqlite3.connect(db_path, timeout=5)
                    conn.execute("SELECT 1 FROM candles LIMIT 1")
                    conn.close()
                    schema_ok = True
            except Exception as exc:
                logger.warning("Schema check failed: %s", exc)
                schema_ok = False

            if schema_ok:
                self._respond(
                    200,
                    {
                        "status": "ok",
                        "process": "ok",
                        "database": "ok",
                        "detail": "Database and schema ready.",
                    },
                )
            else:
                self._respond(
                    503,
                    {
                        "status": "unavailable",
                        "process": "ok",
                        "database": "error",
                        "detail": "Schema not initialized.",
                    },
                )
        else:
            self._respond(
                503,
                {
                    "status": "unavailable",
                    "process": "ok",
                    "database": "error",
                    "detail": db_health["detail"],
                },
            )

    # -- /status -------------------------------------------------------------

    def _status(self) -> None:
        """Return an inventory summary derived from the local SQLite store.

        Does not expose internal file paths or sensitive data.
        """
        try:
            rows = _query("SELECT COUNT(*) AS total_runs FROM ingestion_runs;")
            total = rows[0]["total_runs"] if rows else 0

            recent = _query(
                "SELECT symbol, interval, status, stored, rejected "
                "FROM ingestion_runs ORDER BY run_id DESC LIMIT 5;"
            )

            candles = _query(
                "SELECT symbol, interval, COUNT(*) AS cnt "
                "FROM candles GROUP BY symbol, interval ORDER BY cnt DESC LIMIT 5;"
            )

            summary = {
                "total_ingestion_runs": total,
                "recent_runs": recent or [],
                "top_candles": candles or [],
                "mode": "research",
            }
            self._respond(200, summary)
        except RuntimeError as exc:
            self._respond(
                200,
                {
                    "status": "initialising",
                    "message": str(exc),
                    "mode": "research",
                },
            )


# ---------------------------------------------------------------------------
# Server bootstrap
# ---------------------------------------------------------------------------

def run(server_port: int = DEFAULT_PORT) -> None:
    """Start the HTTP server on the given port (0.0.0.0).

    Validates the database path at startup (fails clearly if persistence
    unavailable). Starts the in-process scheduler. Handles SIGTERM/SIGINT.

    Render sets ``PORT`` in the environment; this function honours it and
    falls back to ``DEFAULT_PORT`` for local development.
    """
    global _server_instance

    # Validate database path before starting. Refuses to run in stateful
    # production mode if the path is not backed by persistent storage.
    try:
        _validate_db_path()
    except RuntimeError as exc:
        logger.error("Startup aborted: %s", exc)
        sys.exit(1)

    host = "0.0.0.0"
    port = server_port
    _server_instance = HTTPServer((host, port), ApiHandler)
    logger.info("API server listening on %s:%s", host, port)

    # Start background scheduler (idempotent)
    start_scheduler()

    try:
        _server_instance.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down.")
    finally:
        stop_scheduler()
        _server_instance.server_close()
        logger.info("Server closed.")


if __name__ == "__main__":
    run()
