"""Paper trading persistence layer.

Provides SQLite-backed persistence for paper trading sessions, positions,
orders, fills, trade ledger, portfolio snapshots, health events, and signals.
All state survives process restarts.

Security: No wallet, keys, signing, or exchange order submission.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_sessions (
    session_id TEXT PRIMARY KEY,
    started_at_ms INTEGER NOT NULL,
    stopped_at_ms INTEGER,
    status TEXT NOT NULL DEFAULT 'running',
    initial_capital REAL NOT NULL,
    current_equity REAL NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS paper_positions (
    session_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    entry_price REAL NOT NULL,
    entry_timestamp_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    PRIMARY KEY (session_id, symbol),
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS paper_orders (
    order_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    order_type TEXT NOT NULL,
    quantity REAL NOT NULL,
    price REAL,
    status TEXT NOT NULL DEFAULT 'pending',
    creation_timestamp_ms INTEGER NOT NULL,
    fill_timestamp_ms INTEGER,
    fill_price REAL,
    rejection_reason TEXT,
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS paper_fills (
    fill_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    fill_price REAL NOT NULL,
    commission REAL NOT NULL DEFAULT 0.0,
    slippage REAL NOT NULL DEFAULT 0.0,
    fill_timestamp_ms INTEGER NOT NULL,
    fill_reason TEXT NOT NULL DEFAULT 'unknown',
    FOREIGN KEY (order_id) REFERENCES paper_orders(order_id),
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS paper_trade_ledger (
    trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    entry_price REAL NOT NULL,
    fill_price REAL NOT NULL,
    pnl REAL NOT NULL,
    commission REAL NOT NULL DEFAULT 0.0,
    timestamp_ms INTEGER NOT NULL,
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS paper_portfolio_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    equity REAL NOT NULL,
    cash REAL NOT NULL,
    realized_pnl REAL NOT NULL,
    unrealized_pnl REAL NOT NULL,
    position_count INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS paper_health_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS paper_signals (
    signal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    strategy_name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    strength REAL NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    source_version TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);
"""


def _utc_now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


class PaperTradingStore:
    """SQLite-backed persistence for paper trading state."""

    def __init__(self, path: str = "data/paper_trading.db") -> None:
        self.path = path
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        self._memory = path == ":memory:"
        self._conn: sqlite3.Connection | None = None
        if self._memory:
            self._conn = sqlite3.connect(":memory:")
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def _connect(self) -> sqlite3.Connection:
        if self._memory:
            assert self._conn is not None
            return self._conn
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        conn.commit()
        return conn

    def initialize(self) -> None:
        conn = self._connect()
        if not self._memory:
            conn.close()

    # -- sessions ----------------------------------------------------------

    def create_session(
        self, session_id: str, initial_capital: float, config: dict[str, Any] | None = None
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO paper_sessions
                   (session_id, started_at_ms, status, initial_capital, current_equity, config_json)
                   VALUES (?, ?, 'running', ?, ?, ?)""",
                (session_id, _utc_now_ms(), initial_capital, initial_capital,
                 json.dumps(config or {})),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def get_session(self, session_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM paper_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            if not self._memory:
                conn.close()



    def get_latest_session(self) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM paper_sessions ORDER BY started_at_ms DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None
        finally:
            if not self._memory:
                conn.close()



    def update_session_status(
        self, session_id: str, status: str, current_equity: float | None = None
    ) -> None:
        conn = self._connect()
        try:
            if current_equity is not None:
                conn.execute(
                    "UPDATE paper_sessions SET status = ?, current_equity = ?, "
                    "stopped_at_ms = CASE WHEN ? IN ('stopped', 'crashed') THEN ? ELSE stopped_at_ms END "
                    "WHERE session_id = ?",
                    (status, current_equity, status, _utc_now_ms(), session_id),
                )
            else:
                conn.execute(
                    "UPDATE paper_sessions SET status = ? WHERE session_id = ?",
                    (status, session_id),
                )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    # -- positions ---------------------------------------------------------

    def save_position(
        self, session_id: str, symbol: str, side: str, quantity: float,
        entry_price: float, entry_timestamp_ms: int
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO paper_positions
                   (session_id, symbol, side, quantity, entry_price, entry_timestamp_ms, updated_at_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (session_id, symbol, side, quantity, entry_price, entry_timestamp_ms, _utc_now_ms()),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def remove_position(self, session_id: str, symbol: str) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "DELETE FROM paper_positions WHERE session_id = ? AND symbol = ?",
                (session_id, symbol),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def load_positions(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM paper_positions WHERE session_id = ?", (session_id,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    # -- orders ------------------------------------------------------------

    def save_order(self, order: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO paper_orders
                   (order_id, session_id, symbol, side, order_type, quantity, price,
                    status, creation_timestamp_ms, fill_timestamp_ms, fill_price, rejection_reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    order["order_id"], order["session_id"], order["symbol"], order["side"],
                    order["order_type"], order["quantity"], order.get("price"),
                    order.get("status", "pending"), order["creation_timestamp_ms"],
                    order.get("fill_timestamp_ms"), order.get("fill_price"),
                    order.get("rejection_reason"),
                ),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def update_order_status(
        self, order_id: str, status: str, fill_timestamp_ms: int | None = None,
        fill_price: float | None = None, rejection_reason: str | None = None
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """UPDATE paper_orders SET status = ?, fill_timestamp_ms = ?,
                   fill_price = ?, rejection_reason = ? WHERE order_id = ?""",
                (status, fill_timestamp_ms, fill_price, rejection_reason, order_id),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def get_order(self, order_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM paper_orders WHERE order_id = ?", (order_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            if not self._memory:
                conn.close()



    def list_orders(self, session_id: str, status: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if status:
                rows = conn.execute(
                    "SELECT * FROM paper_orders WHERE session_id = ? AND status = ?",
                    (session_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM paper_orders WHERE session_id = ?", (session_id,)
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    # -- fills -------------------------------------------------------------

    def save_fill(self, fill: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO paper_fills
                   (fill_id, order_id, session_id, symbol, side, quantity, fill_price,
                    commission, slippage, fill_timestamp_ms, fill_reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    fill["fill_id"], fill["order_id"], fill["session_id"], fill["symbol"],
                    fill["side"], fill["quantity"], fill["fill_price"], fill.get("commission", 0.0),
                    fill.get("slippage", 0.0), fill["fill_timestamp_ms"],
                    fill.get("fill_reason", "unknown"),
                ),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def list_fills(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM paper_fills WHERE session_id = ?", (session_id,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    # -- trade ledger ------------------------------------------------------

    def save_trade(self, session_id: str, trade: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO paper_trade_ledger
                   (session_id, symbol, side, quantity, entry_price, fill_price, pnl, commission, timestamp_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session_id, trade["symbol"], trade["side"], trade["quantity"],
                    trade["entry_price"], trade["fill_price"], trade.get("pnl", 0.0),
                    trade.get("commission", 0.0), trade["timestamp_ms"],
                ),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def list_trades(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM paper_trade_ledger WHERE session_id = ? ORDER BY trade_id ASC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    # -- portfolio snapshots -----------------------------------------------

    def save_portfolio_snapshot(self, session_id: str, snapshot: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO paper_portfolio_snapshots
                   (session_id, timestamp_ms, equity, cash, realized_pnl, unrealized_pnl,
                    position_count, snapshot_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session_id, snapshot["timestamp_ms"], snapshot["equity"], snapshot["cash"],
                    snapshot["realized_pnl"], snapshot["unrealized_pnl"],
                    snapshot["position_count"], json.dumps(snapshot, sort_keys=True),
                ),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def list_snapshots(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM paper_portfolio_snapshots WHERE session_id = ? ORDER BY snapshot_id ASC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    # -- health events -----------------------------------------------------

    def save_health_event(self, session_id: str, event_type: str, severity: str,
                          message: str, timestamp_ms: int) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO paper_health_events
                   (session_id, event_type, severity, message, timestamp_ms)
                   VALUES (?, ?, ?, ?, ?)""",
                (session_id, event_type, severity, message, timestamp_ms),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def list_health_events(self, session_id: str, severity: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if severity:
                rows = conn.execute(
                    "SELECT * FROM paper_health_events WHERE session_id = ? AND severity = ?",
                    (session_id, severity),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM paper_health_events WHERE session_id = ?", (session_id,)
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    # -- signals -----------------------------------------------------------

    def save_signal(self, session_id: str, strategy_name: str, symbol: str,
                    direction: str, strength: float, timestamp_ms: int,
                    source_version: str = "") -> None:
        conn = self._connect()
        try:
            conn.execute(
                """INSERT INTO paper_signals
                   (session_id, strategy_name, symbol, direction, strength, timestamp_ms, source_version)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (session_id, strategy_name, symbol, direction, strength, timestamp_ms, source_version),
            )
            conn.commit()
        finally:
            if not self._memory:
                conn.close()



    def list_signals(self, session_id: str, strategy_name: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if strategy_name:
                rows = conn.execute(
                    "SELECT * FROM paper_signals WHERE session_id = ? AND strategy_name = ?",
                    (session_id, strategy_name),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM paper_signals WHERE session_id = ?", (session_id,)
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            if not self._memory:
                conn.close()



    def count_signals(self, session_id: str) -> dict[str, int]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT strategy_name, COUNT(*) as cnt FROM paper_signals WHERE session_id = ? GROUP BY strategy_name",
                (session_id,),
            ).fetchall()
            return {r["strategy_name"]: r["cnt"] for r in rows}
        finally:
            if not self._memory:
                conn.close()



    # -- signal deduplication ----------------------------------------------

    def signal_exists(self, session_id: str, strategy_name: str, symbol: str,
                      timestamp_ms: int) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                """SELECT 1 FROM paper_signals WHERE session_id = ? AND strategy_name = ?
                   AND symbol = ? AND timestamp_ms = ?""",
                (session_id, strategy_name, symbol, timestamp_ms),
            ).fetchone()
            return row is not None
        finally:
            if not self._memory:
                conn.close()



    # -- order deduplication -----------------------------------------------

    def order_exists(self, order_id: str) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM paper_orders WHERE order_id = ?", (order_id,)
            ).fetchone()
            return row is not None
        finally:
            if not self._memory:
                conn.close()
