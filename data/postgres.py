"""PostgreSQL-backed store for candles, universe snapshots, and run provenance.

Uses psycopg3 for connection management. Implements the same interface as
DataStore (SQLite) so the application can switch backends based on
configuration (DATABASE_URL env var).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger("data.postgres")

# PostgreSQL schema (equivalent to SQLite SCHEMA)
PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    symbol          TEXT    NOT NULL,
    interval        TEXT    NOT NULL,
    open_time_ms    BIGINT  NOT NULL,
    open            DOUBLE PRECISION NOT NULL,
    high            DOUBLE PRECISION NOT NULL,
    low             DOUBLE PRECISION NOT NULL,
    close           DOUBLE PRECISION NOT NULL,
    volume          DOUBLE PRECISION NOT NULL,
    trades          INTEGER,
    source          TEXT    NOT NULL DEFAULT 'hyperliquid',
    ingested_at_ms  BIGINT  NOT NULL,
    PRIMARY KEY (symbol, interval, open_time_ms)
);

CREATE INDEX IF NOT EXISTS idx_candles_lookup
    ON candles (symbol, interval, open_time_ms DESC);

CREATE TABLE IF NOT EXISTS universe_snapshots (
    snapshot_id     TEXT PRIMARY KEY,
    generated_at_ms BIGINT NOT NULL,
    generated_at_utc TEXT   NOT NULL,
    payload         TEXT   NOT NULL
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id          SERIAL PRIMARY KEY,
    started_at_ms   BIGINT NOT NULL,
    finished_at_ms  BIGINT,
    endpoint        TEXT    NOT NULL,
    symbol          TEXT    NOT NULL,
    interval        TEXT    NOT NULL,
    requested       INTEGER NOT NULL DEFAULT 0,
    stored          INTEGER NOT NULL DEFAULT 0,
    rejected        INTEGER NOT NULL DEFAULT 0,
    status          TEXT    NOT NULL DEFAULT 'running',
    detail          TEXT
);
"""


class PostgresStore:
    """PostgreSQL-backed store for candles, universe snapshots, and run provenance.

    Uses psycopg3 for connection management. SSL is enforced by default
    (Supabase requires encrypted connections).
    """

    def __init__(self, dsn: str | None = None) -> None:
        if not dsn:
            raise RuntimeError(
                "DATABASE_URL is required for PostgreSQL backend. "
                "Set DATABASE_URL or HLQ_STORAGE__DATABASE_URL."
            )
        self.dsn = dsn
        self._conn: psycopg.Connection | None = None
        # Ensure SSL is required for Supabase
        if "sslmode" not in self.dsn:
            self.dsn = self.dsn + "?sslmode=require"

    def _connect(self) -> psycopg.Connection:
        """Open or reuse a connection."""
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(
                self.dsn,
                row_factory=dict_row,
                connect_timeout=10,
            )
        return self._conn

    def _close(self) -> None:
        if self._conn and not self._conn.closed:
            self._conn.close()
            self._conn = None

    @contextmanager
    def _cursor(self):
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def initialize(self) -> None:
        """Create the schema if it does not exist."""
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(PG_SCHEMA)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def _row_to_candle(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "symbol": row["symbol"],
            "interval": row["interval"],
            "timestamp": row["open_time_ms"],
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "volume": row["volume"],
            "trades": row["trades"],
            "source": row["source"],
            "ingested_at_ms": row["ingested_at_ms"],
        }

    # -- candles -----------------------------------------------------------

    def upsert_candles(
        self,
        symbol: str,
        interval: str,
        candles: Sequence[Mapping[str, Any]],
    ) -> int:
        """Insert candles idempotently. Returns the number of rows written."""
        from data import normalize_interval, normalize_symbol, utc_now_ms, validate_candle

        symbol_norm = normalize_symbol(symbol)
        interval_norm = normalize_interval(interval)
        if not candles:
            return 0

        rows = [
            (
                symbol_norm,
                interval_norm,
                int(c["timestamp"]),
                float(c["open"]),
                float(c["high"]),
                float(c["low"]),
                float(c["close"]),
                float(c["volume"]),
                int(c["trades"]) if c.get("trades") is not None else None,
                c.get("source", "hyperliquid"),
                int(c.get("ingested_at_ms") or utc_now_ms()),
            )
            for c in candles
            if validate_candle(c) is None
        ]
        if not rows:
            return 0

        with self._cursor() as cur:
            cur.executemany(
                """
                INSERT INTO candles
                    (symbol, interval, open_time_ms, open, high, low, close,
                     volume, trades, source, ingested_at_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (symbol, interval, open_time_ms) DO UPDATE SET
                    open = EXCLUDED.open,
                    high = EXCLUDED.high,
                    low = EXCLUDED.low,
                    close = EXCLUDED.close,
                    volume = EXCLUDED.volume,
                    trades = EXCLUDED.trades,
                    source = EXCLUDED.source,
                    ingested_at_ms = EXCLUDED.ingested_at_ms
                """,
                rows,
            )
        return len(rows)

    def load_candles(
        self,
        symbol: str,
        interval: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Load candles ascending by open time."""
        from data import normalize_interval, normalize_symbol

        symbol_norm = normalize_symbol(symbol)
        interval_norm = normalize_interval(interval)

        clauses = ["symbol = %s", "interval = %s"]
        params: list[Any] = [symbol_norm, interval_norm]
        if start_ms is not None:
            clauses.append("open_time_ms >= %s")
            params.append(int(start_ms))
        if end_ms is not None:
            clauses.append("open_time_ms <= %s")
            params.append(int(end_ms))

        sql = (
            "SELECT * FROM candles WHERE " + " AND ".join(clauses)
            + " ORDER BY open_time_ms ASC"
        )
        if limit:
            sql = (
                "SELECT * FROM ("
                + sql.replace(" ASC", " DESC")
                + " LIMIT %s) ORDER BY open_time_ms ASC"
            )
            params.append(int(limit))

        with self._cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

        return [self._row_to_candle(row) for row in rows]

    def candle_count(self, symbol: str, interval: str) -> int:
        """Number of stored candles for a symbol/interval."""
        from data import normalize_interval, normalize_symbol

        with self._cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS n FROM candles WHERE symbol = %s AND interval = %s",
                (normalize_symbol(symbol), normalize_interval(interval)),
            )
            row = cur.fetchone()
        return int(row["n"])

    def oldest_timestamp(self, symbol: str, interval: str) -> int | None:
        """Earliest stored open_time_ms, or None when the series is empty."""
        from data import normalize_interval, normalize_symbol

        with self._cursor() as cur:
            cur.execute(
                "SELECT MIN(open_time_ms) AS v FROM candles "
                "WHERE symbol = %s AND interval = %s",
                (normalize_symbol(symbol), normalize_interval(interval)),
            )
            row = cur.fetchone()
        return int(row["v"]) if row["v"] is not None else None

    def newest_timestamp(self, symbol: str, interval: str) -> int | None:
        """Latest stored open_time_ms, or None when the series is empty."""
        from data import normalize_interval, normalize_symbol

        with self._cursor() as cur:
            cur.execute(
                "SELECT MAX(open_time_ms) AS v FROM candles "
                "WHERE symbol = %s AND interval = %s",
                (normalize_symbol(symbol), normalize_interval(interval)),
            )
            row = cur.fetchone()
        return int(row["v"]) if row["v"] is not None else None

    def stored_series(self) -> list[dict[str, Any]]:
        """List every stored (symbol, interval) with bar counts and ranges."""
        from data import iso_from_ms

        with self._cursor() as cur:
            cur.execute(
                """
                SELECT symbol, interval, COUNT(*) AS bars,
                       MIN(open_time_ms) AS first_ms, MAX(open_time_ms) AS last_ms
                FROM candles GROUP BY symbol, interval
                ORDER BY symbol, interval
                """
            )
            rows = cur.fetchall()
        return [
            {
                "symbol": r["symbol"],
                "interval": r["interval"],
                "bars": r["bars"],
                "first_bar_utc": iso_from_ms(r["first_ms"]),
                "last_bar_utc": iso_from_ms(r["last_ms"]),
            }
            for r in rows
        ]

    # -- universe snapshots ------------------------------------------------

    def save_universe_snapshot(self, snapshot: Mapping[str, Any]) -> str:
        """Persist a universe snapshot by content-addressed id."""
        from data import iso_from_ms, utc_now_ms

        snapshot_id = str(snapshot.get("snapshot_id", "unknown"))
        generated_at_ms = int(snapshot.get("generated_at_ms") or utc_now_ms())
        generated_at_utc = snapshot.get("generated_at_utc") or iso_from_ms(
            generated_at_ms
        )
        with self._cursor() as cur:
            cur.execute(
                """
                INSERT INTO universe_snapshots
                    (snapshot_id, generated_at_ms, generated_at_utc, payload)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (snapshot_id) DO UPDATE SET
                    generated_at_ms = EXCLUDED.generated_at_ms,
                    generated_at_utc = EXCLUDED.generated_at_utc,
                    payload = EXCLUDED.payload
                """,
                (
                    snapshot_id,
                    generated_at_ms,
                    generated_at_utc,
                    json.dumps(snapshot, sort_keys=True),
                ),
            )
        return snapshot_id

    def load_universe_snapshot(
        self, snapshot_id: str | None = None
    ) -> dict[str, Any] | None:
        """Load one snapshot (latest when id is None)."""
        import json as _json

        with self._cursor() as cur:
            if snapshot_id is None:
                cur.execute(
                    "SELECT payload FROM universe_snapshots "
                    "ORDER BY generated_at_ms DESC LIMIT 1"
                )
            else:
                cur.execute(
                    "SELECT payload FROM universe_snapshots WHERE snapshot_id = %s",
                    (snapshot_id,),
                )
            row = cur.fetchone()
        if not row:
            return None
        return _json.loads(row["payload"])

    def universe_history(self) -> list[dict[str, Any]]:
        """List snapshot metadata oldest-first (for survivorship-bias audits)."""
        import json as _json

        with self._cursor() as cur:
            cur.execute(
                "SELECT snapshot_id, generated_at_ms, generated_at_utc, payload "
                "FROM universe_snapshots ORDER BY generated_at_ms ASC"
            )
            rows = cur.fetchall()
        history = []
        for row in rows:
            payload = _json.loads(row["payload"])
            history.append(
                {
                    "snapshot_id": row["snapshot_id"],
                    "generated_at_ms": int(row["generated_at_ms"]),
                    "generated_at_utc": row["generated_at_utc"],
                    "symbols": payload.get("selected_symbols", []),
                }
            )
        return history

    # -- run provenance ----------------------------------------------------

    def start_run(self, endpoint: str, symbol: str, interval: str) -> int:
        """Record the start of an ingestion run; returns its id."""
        from data import normalize_interval, normalize_symbol, utc_now_ms

        with self._cursor() as cur:
            cur.execute(
                """
                INSERT INTO ingestion_runs
                    (started_at_ms, endpoint, symbol, interval, status)
                VALUES (%s, %s, %s, %s, 'running')
                RETURNING run_id
                """,
                (utc_now_ms(), endpoint, normalize_symbol(symbol),
                 normalize_interval(interval)),
            )
            row = cur.fetchone()
        return int(row["run_id"])

    def finish_run(
        self,
        run_id: int,
        *,
        requested: int,
        stored: int,
        rejected: int,
        status: str = "ok",
        detail: str | None = None,
    ) -> None:
        """Record the outcome of an ingestion run."""
        from data import utc_now_ms

        with self._cursor() as cur:
            cur.execute(
                """
                UPDATE ingestion_runs
                   SET finished_at_ms = %s, requested = %s, stored = %s,
                       rejected = %s, status = %s, detail = %s
                 WHERE run_id = %s
                """,
                (
                    utc_now_ms(),
                    requested,
                    stored,
                    rejected,
                    status,
                    detail,
                    run_id,
                ),
            )

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Most recent ingestion runs, newest first."""
        with self._cursor() as cur:
            cur.execute(
                "SELECT * FROM ingestion_runs ORDER BY run_id DESC LIMIT %s",
                (int(limit),),
            )
            rows = cur.fetchall()
        return [dict(row) for row in rows]

    # -- diagnostics -------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        """Storage contents summary, safe to print (no secrets involved)."""
        with self._cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM candles")
            candles_count = cur.fetchone()["n"]
            cur.execute("SELECT COUNT(*) AS n FROM universe_snapshots")
            snapshots_count = cur.fetchone()["n"]
            cur.execute("SELECT COUNT(*) AS n FROM ingestion_runs")
            runs_count = cur.fetchone()["n"]
            counts = {
                "candles": candles_count,
                "universe_snapshots": snapshots_count,
                "ingestion_runs": runs_count,
            }
        return {
            "backend": "postgres",
            "path": self.dsn.split("@")[-1] if "@" in self.dsn else "postgres",
            "counts": counts,
            "series": self.stored_series(),
        }

    def close(self) -> None:
        """Close the connection."""
        self._close()

    # -- context manager support for lock compatibility --------------------

    @property
    def path(self) -> str:
        """Compatibility property for code that reads store.path."""
        return self.dsn.split("@")[-1] if "@" in self.dsn else "postgres"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


__all__ = ["PostgresStore"]
