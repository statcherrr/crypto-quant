"""Market-data normalization, validation, quality checks, and persistence.

Design decisions:

* All timestamps are stored as **epoch milliseconds UTC**. Every row also
  carries ``ingested_at_ms`` so we can distinguish "when the market moved"
  from "when we learned about it" — required for honest backtests.
* Symbols are normalized to ASCII uppercase (``BTC``) and intervals to the
  documented lowercase form (``4h``). One spelling per thing, everywhere.
* Candles are keyed ``(symbol, interval, open_time_ms)``. The primary key
  makes duplicate ingestion idempotent instead of silently double-counting
  volume in later research.
* Validation rejects — never silently repairs — candles whose OHLC
  relationships are impossible or whose prices are non-positive. Rejected
  rows are counted and logged.
* Storage is SQLite: zero-infrastructure, single-file, transactional, and
  reproducible. The ``json`` backend exists for export/inspection only.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("data")

#: Milliseconds per interval, used for gap detection.
INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}

SUPPORTED_INTERVALS = tuple(INTERVAL_MS)


# ---------------------------------------------------------------- helpers


def utc_now_ms() -> int:
    """Current UTC time as epoch milliseconds."""
    return int(datetime.now(UTC).timestamp() * 1000)


def normalize_symbol(symbol: str) -> str:
    """Normalize a market symbol: strip separators, uppercase, ASCII-safe.

    "btc/usdt" -> "BTCUSDT", " eth " -> "ETH".
    Raises ValueError on empty input so bad symbols never reach storage.
    """
    if not symbol or not isinstance(symbol, str):
        raise ValueError("symbol must be a non-empty string")

    cleaned = "".join(
        ch for ch in symbol.strip() if ch.isalnum() or ch in "-_"
    ).replace("-", "").replace("_", "")

    if not cleaned:
        raise ValueError(f"symbol {symbol!r} has no alphanumeric characters")
    return cleaned.upper()


def normalize_interval(interval: str) -> str:
    """Normalize a timeframe to the documented lowercase interval form."""
    if not interval or not isinstance(interval, str):
        raise ValueError("interval must be a non-empty string")

    key = interval.strip().lower()
    aliases = {
        "1min": "1m",
        "5min": "5m",
        "15min": "15m",
        "60min": "1h",
        "240min": "4h",
        "1hour": "1h",
        "4hour": "4h",
        "1day": "1d",
        "d": "1d",
        "h": "1h",
    }
    key = aliases.get(key, key)
    if key not in SUPPORTED_INTERVALS:
        raise ValueError(
            f"unsupported interval {interval!r}; supported: {list(SUPPORTED_INTERVALS)}"
        )
    return key


def interval_ms(interval: str) -> int:
    """Milliseconds per bar for a normalized interval."""
    return INTERVAL_MS[normalize_interval(interval)]


def to_ms(value: Any) -> int | None:
    """Coerce a timestamp (ms, s, float, ISO string) into epoch milliseconds.

    Heuristic: values below 10^11 are treated as seconds. Dates before 1973
    are impossible for this dataset, so this is unambiguous in practice.
    """
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if number <= 0:
            return None
        return int(number) if number >= 1e11 else int(number * 1000)
    if isinstance(value, str):
        text = value.strip()
        try:
            return to_ms(float(text))
        except ValueError:
            pass
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return int(parsed.timestamp() * 1000)
    return None


def iso_from_ms(timestamp_ms: int) -> str:
    """ISO-8601 UTC rendering of epoch milliseconds."""
    return (
        datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


# ---------------------------------------------------------------- validation


@dataclass(frozen=True)
class CandleIssue:
    """A single rejected candle with the reason it was rejected."""

    index: int
    reason: str
    raw: Any


def validate_candle(candle: Mapping[str, Any]) -> str | None:
    """Validate one normalized candle dict.

    Returns None when valid, otherwise a human-readable rejection reason.
    """
    for field_name in ("timestamp", "open", "high", "low", "close", "volume"):
        if field_name not in candle:
            return f"missing field '{field_name}'"

    try:
        timestamp = int(candle["timestamp"])
        open_px = float(candle["open"])
        high_px = float(candle["high"])
        low_px = float(candle["low"])
        close_px = float(candle["close"])
        volume = float(candle["volume"])
    except (TypeError, ValueError):
        return "non-numeric OHLCV value"

    if timestamp <= 0:
        return "timestamp must be positive"
    if min(open_px, high_px, low_px, close_px) <= 0:
        return "prices must be positive"
    if volume < 0:
        return "volume must be non-negative"
    if high_px < max(open_px, close_px):
        return "high below open/close"
    if low_px > min(open_px, close_px):
        return "low above open/close"
    if high_px < low_px:
        return "high below low"
    return None


def normalize_candles(
    raw_candles: Iterable[Any],
    symbol: str,
    interval: str,
    *,
    ingested_at_ms: int | None = None,
    source: str = "hyperliquid",
) -> tuple[list[dict[str, Any]], list[CandleIssue]]:
    """Normalize raw candle rows, drop invalid ones, and tag provenance.

    Accepts the documented dict form (``t/o/h/l/c/v``) or positional lists
    ``[timestamp, open, high, low, close, volume]``.

    Returns:
        (valid_candles, issues) — ``valid_candles`` sorted ascending by time
        with duplicates collapsed (last occurrence wins).
    """
    symbol_norm = normalize_symbol(symbol)
    interval_norm = normalize_interval(interval)
    ingested_at_ms = ingested_at_ms or utc_now_ms()

    valid: list[dict[str, Any]] = []
    issues: list[CandleIssue] = []

    for index, row in enumerate(raw_candles):
        parsed = _parse_candle_row(row, symbol_norm, interval_norm)
        if parsed is None:
            issues.append(CandleIssue(index, "unparseable candle row", row))
            continue

        reason = validate_candle(parsed)
        if reason is not None:
            issues.append(CandleIssue(index, reason, row))
            continue

        parsed["ingested_at_ms"] = ingested_at_ms
        parsed["source"] = source
        valid.append(parsed)

    deduped: dict[int, dict[str, Any]] = {}
    for candle in valid:
        deduped[candle["timestamp"]] = candle

    ordered = [deduped[ts] for ts in sorted(deduped)]
    if issues:
        logger.warning(
            "%s %s: rejected %d invalid candles", symbol_norm, interval_norm, len(issues)
        )
    return ordered, issues


def _parse_candle_row(
    row: Any, symbol: str, interval: str
) -> dict[str, Any] | None:
    """Convert one exchange candle row into the internal candle shape."""
    if isinstance(row, Mapping):
        timestamp = to_ms(row.get("t", row.get("timestamp", row.get("time"))))
        opened = row.get("o", row.get("open"))
        high = row.get("h", row.get("high"))
        low = row.get("l", row.get("low"))
        close = row.get("c", row.get("close"))
        volume = row.get("v", row.get("volume"))
        trades = row.get("n", row.get("trades"))
    elif isinstance(row, (list, tuple)) and len(row) >= 6:
        timestamp = to_ms(row[0])
        opened, high, low, close, volume = row[1:6]
        trades = None
    else:
        return None

    if timestamp is None:
        return None

    try:
        candle = {
            "symbol": symbol,
            "interval": interval,
            "timestamp": timestamp,
            "open": float(opened),
            "high": float(high),
            "low": float(low),
            "close": float(close),
            "volume": float(volume),
            "trades": int(trades) if trades is not None else None,
        }
    except (TypeError, ValueError):
        return None

    return candle


# ---------------------------------------------------------------- quality


def find_duplicates(candles: Sequence[Mapping[str, Any]]) -> list[int]:
    """Return timestamps that appear more than once in a candle sequence."""
    seen: set = set()
    duplicates: list[int] = []
    for candle in candles:
        ts = int(candle["timestamp"])
        if ts in seen:
            duplicates.append(ts)
        else:
            seen.add(ts)
    return duplicates


def find_gaps(
    candles: Sequence[Mapping[str, Any]], interval: str
) -> list[dict[str, Any]]:
    """Find missing bars between the first and last candle.

    Assumes 24/7 trading, which holds for perpetual futures.
    """
    step = interval_ms(interval)
    if len(candles) < 2:
        return []

    ordered = sorted(candles, key=lambda c: int(c["timestamp"]))
    gaps: list[dict[str, Any]] = []

    for prev, curr in zip(ordered, ordered[1:], strict=False):
        delta = int(curr["timestamp"]) - int(prev["timestamp"])
        if delta > step * 1.5:  # tolerate minor exchange jitter
            missing = int(round(delta / step)) - 1
            if missing > 0:
                gaps.append(
                    {
                        "gap_start_ms": int(prev["timestamp"]) + step,
                        "gap_end_ms": int(curr["timestamp"]) - step,
                        "missing_bars": missing,
                    }
                )
    return gaps


def find_stale(
    candles: Sequence[Mapping[str, Any]],
    interval: str,
    *,
    max_age_ms: int | None = None,
    now_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Flag candles whose newest bar is too old to trade on.

    Returns a list with a single entry per stale sequence (empty when fresh).
    """
    if not candles:
        return []
    max_age = max_age_ms if max_age_ms is not None else interval_ms(interval) * 2
    now = now_ms or utc_now_ms()
    newest = max(int(c["timestamp"]) for c in candles)
    age = now - newest
    if age > max_age:
        return [
            {
                "newest_bar_ms": newest,
                "age_ms": age,
                "max_age_ms": max_age,
                "reason": "newest candle older than the staleness threshold",
            }
        ]
    return []


def quality_report(
    candles: Sequence[Mapping[str, Any]],
    symbol: str,
    interval: str,
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Summarize data quality for a candle batch."""
    interval_norm = normalize_interval(interval)
    duplicates = find_duplicates(candles)
    gaps = find_gaps(candles, interval_norm)
    stale = find_stale(candles, interval_norm, now_ms=now_ms)
    invalid = [c for c in candles if validate_candle(c) is not None]

    timestamps = [int(c["timestamp"]) for c in candles]
    return {
        "symbol": normalize_symbol(symbol),
        "interval": interval_norm,
        "candle_count": len(candles),
        "first_bar_utc": iso_from_ms(min(timestamps)) if timestamps else None,
        "last_bar_utc": iso_from_ms(max(timestamps)) if timestamps else None,
        "duplicate_count": len(duplicates),
        "duplicate_timestamps": duplicates[:20],
        "gap_count": len(gaps),
        "missing_bars": sum(g["missing_bars"] for g in gaps),
        "gaps": gaps[:20],
        "invalid_count": len(invalid),
        "is_stale": bool(stale),
        "stale_detail": stale[0] if stale else None,
    }


# ---------------------------------------------------------------- store


SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    symbol          TEXT    NOT NULL,
    interval        TEXT    NOT NULL,
    open_time_ms    INTEGER NOT NULL,
    open            REAL    NOT NULL,
    high            REAL    NOT NULL,
    low             REAL    NOT NULL,
    close           REAL    NOT NULL,
    volume          REAL    NOT NULL,
    trades          INTEGER,
    source          TEXT    NOT NULL DEFAULT 'hyperliquid',
    ingested_at_ms  INTEGER NOT NULL,
    PRIMARY KEY (symbol, interval, open_time_ms)
);

CREATE INDEX IF NOT EXISTS idx_candles_lookup
    ON candles (symbol, interval, open_time_ms DESC);

CREATE TABLE IF NOT EXISTS universe_snapshots (
    snapshot_id     TEXT PRIMARY KEY,
    generated_at_ms INTEGER NOT NULL,
    generated_at_utc TEXT   NOT NULL,
    payload         TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at_ms   INTEGER NOT NULL,
    finished_at_ms  INTEGER,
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


class DataStore:
    """SQLite-backed store for candles, universe snapshots, and run provenance."""

    def __init__(self, path: str = "data/market_data.db") -> None:
        self.path = path
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        self._memory = path == ":memory:"
        self._conn: sqlite3.Connection | None = None if not self._memory else None
        if self._memory:
            self._conn = sqlite3.connect(":memory:")
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # -- connections -------------------------------------------------------

    @contextmanager
    def _connect(self):
        """Open a short-lived connection (file backend) or reuse the in-memory one."""
        if self._memory:
            assert self._conn is not None
            yield self._conn
            return
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(SCHEMA)
            yield conn
            conn.commit()
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create the schema if it does not exist."""
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    # -- candles -----------------------------------------------------------

    def upsert_candles(
        self,
        symbol: str,
        interval: str,
        candles: Sequence[Mapping[str, Any]],
    ) -> int:
        """Insert candles idempotently. Returns the number of rows written.

        ``INSERT OR REPLACE`` on the (symbol, interval, open_time_ms) primary
        key means re-ingesting the same window is safe; the exchange's value
        for a given bar wins over a stale local copy.
        """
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

        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO candles
                    (symbol, interval, open_time_ms, open, high, low, close,
                     volume, trades, source, ingested_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        symbol_norm = normalize_symbol(symbol)
        interval_norm = normalize_interval(interval)

        clauses = ["symbol = ?", "interval = ?"]
        params: list[Any] = [symbol_norm, interval_norm]
        if start_ms is not None:
            clauses.append("open_time_ms >= ?")
            params.append(int(start_ms))
        if end_ms is not None:
            clauses.append("open_time_ms <= ?")
            params.append(int(end_ms))

        sql = (
            "SELECT * FROM candles WHERE " + " AND ".join(clauses)
            + " ORDER BY open_time_ms ASC"
        )
        if limit:
            sql = (
                "SELECT * FROM ("
                + sql.replace(" ASC", " DESC")
                + " LIMIT ?) ORDER BY open_time_ms ASC"
            )
            params.append(int(limit))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [self._row_to_candle(row) for row in rows]

    @staticmethod
    def _row_to_candle(row: sqlite3.Row) -> dict[str, Any]:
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

    def candle_count(self, symbol: str, interval: str) -> int:
        """Number of stored candles for a symbol/interval."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM candles WHERE symbol = ? AND interval = ?",
                (normalize_symbol(symbol), normalize_interval(interval)),
            ).fetchone()
        return int(row["n"])

    def oldest_timestamp(self, symbol: str, interval: str) -> int | None:
        """Earliest stored open_time_ms, or None when the series is empty."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT MIN(open_time_ms) AS v FROM candles "
                "WHERE symbol = ? AND interval = ?",
                (normalize_symbol(symbol), normalize_interval(interval)),
            ).fetchone()
        return int(row["v"]) if row["v"] is not None else None

    def newest_timestamp(self, symbol: str, interval: str) -> int | None:
        """Latest stored open_time_ms, or None when the series is empty."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT MAX(open_time_ms) AS v FROM candles "
                "WHERE symbol = ? AND interval = ?",
                (normalize_symbol(symbol), normalize_interval(interval)),
            ).fetchone()
        return int(row["v"]) if row["v"] is not None else None

    def stored_series(self) -> list[dict[str, Any]]:
        """List every stored (symbol, interval) with bar counts and ranges."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT symbol, interval, COUNT(*) AS bars,
                       MIN(open_time_ms) AS first_ms, MAX(open_time_ms) AS last_ms
                FROM candles GROUP BY symbol, interval
                ORDER BY symbol, interval
                """
            ).fetchall()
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
        snapshot_id = str(snapshot.get("snapshot_id", "unknown"))
        generated_at_ms = int(snapshot.get("generated_at_ms") or utc_now_ms())
        generated_at_utc = snapshot.get("generated_at_utc") or iso_from_ms(
            generated_at_ms
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO universe_snapshots
                    (snapshot_id, generated_at_ms, generated_at_utc, payload)
                VALUES (?, ?, ?, ?)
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
        with self._connect() as conn:
            if snapshot_id is None:
                row = conn.execute(
                    "SELECT payload FROM universe_snapshots "
                    "ORDER BY generated_at_ms DESC LIMIT 1"
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT payload FROM universe_snapshots WHERE snapshot_id = ?",
                    (snapshot_id,),
                ).fetchone()
        return json.loads(row["payload"]) if row else None

    def universe_history(self) -> list[dict[str, Any]]:
        """List snapshot metadata oldest-first (for survivorship-bias audits)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT snapshot_id, generated_at_ms, generated_at_utc, payload "
                "FROM universe_snapshots ORDER BY generated_at_ms ASC"
            ).fetchall()
        history = []
        for row in rows:
            payload = json.loads(row["payload"])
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
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO ingestion_runs
                    (started_at_ms, endpoint, symbol, interval, status)
                VALUES (?, ?, ?, ?, 'running')
                """,
                (utc_now_ms(), endpoint, normalize_symbol(symbol),
                 normalize_interval(interval)),
            )
            return int(cursor.lastrowid)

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
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE ingestion_runs
                   SET finished_at_ms = ?, requested = ?, stored = ?,
                       rejected = ?, status = ?, detail = ?
                 WHERE run_id = ?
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
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ingestion_runs ORDER BY run_id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(row) for row in rows]

    # -- diagnostics -------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        """Storage contents summary, safe to print (no secrets involved)."""
        with self._connect() as conn:
            counts = {
                "candles": conn.execute(
                    "SELECT COUNT(*) AS n FROM candles"
                ).fetchone()["n"],
                "universe_snapshots": conn.execute(
                    "SELECT COUNT(*) AS n FROM universe_snapshots"
                ).fetchone()["n"],
                "ingestion_runs": conn.execute(
                    "SELECT COUNT(*) AS n FROM ingestion_runs"
                ).fetchone()["n"],
            }
        return {
            "backend": "sqlite",
            "path": self.path,
            "counts": counts,
            "series": self.stored_series(),
        }


#: Backwards-compatible alias.
SqliteStore = DataStore


__all__ = [
    "DataStore",
    "SqliteStore",
    "CandleIssue",
    "normalize_symbol",
    "normalize_interval",
    "interval_ms",
    "to_ms",
    "iso_from_ms",
    "validate_candle",
    "normalize_candles",
    "find_duplicates",
    "find_gaps",
    "find_stale",
    "quality_report",
    "utc_now_ms",
    "INTERVAL_MS",
    "SUPPORTED_INTERVALS",
]
