# PHASE 7: PERSISTENCE AND RECOVERY

## Overview

All simulated state survives process restarts. The paper trading engine
uses SQLite for persistence, ensuring consistency and recovery.

## Database Schema

### Paper Trading Tables

```sql
CREATE TABLE IF NOT EXISTS paper_sessions (
    session_id TEXT PRIMARY KEY,
    started_at_ms INTEGER NOT NULL,
    stopped_at_ms INTEGER,
    status TEXT NOT NULL,  -- running, paused, stopped, crashed
    initial_capital REAL NOT NULL,
    current_equity REAL NOT NULL,
    config_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_positions (
    session_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,  -- long, short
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
    status TEXT NOT NULL,  -- pending, filled, rejected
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
    commission REAL NOT NULL,
    slippage REAL NOT NULL,
    fill_timestamp_ms INTEGER NOT NULL,
    fill_reason TEXT NOT NULL,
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
    commission REAL NOT NULL,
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
    severity TEXT NOT NULL,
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
    source_version TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES paper_sessions(session_id)
);
```

## Recovery Procedures

### Session Recovery

1. **Load session**: Query `paper_sessions` for the most recent session
2. **Verify status**: Check if session was cleanly stopped or crashed
3. **Reconstruct positions**: Load from `paper_positions`
4. **Verify consistency**: Check position state matches trade ledger
5. **Resume processing**: Continue from last known timestamp
6. **Prevent duplicates**: Use signal/order IDs to prevent re-processing

### Position Reconstruction

1. Load positions from `paper_positions` for the session
2. Verify each position's entry price and quantity
3. Recalculate unrealized P&L from current market data
4. Update equity and cash balances

### Duplicate Prevention

- **Signals**: Deduplicate by (session_id, strategy, symbol, timestamp_ms)
- **Orders**: Deduplicate by order_id (UUID)
- **Fills**: Deduplicate by fill_id (UUID)
- **Trades**: Deduplicate by (session_id, symbol, timestamp_ms, side)

### Interrupted Execution Recovery

1. Check for orders with status='pending' and no fill
2. Re-evaluate whether the order should have been filled
3. If filled, create fill record and update position
4. If not fillable, mark as rejected with reason

### Deterministic Replay

1. Load all market data for the session period
2. Replay signals in chronological order
3. Re-execute orders with same execution assumptions
4. Verify final state matches persisted state

### Timestamp Ordering

- All timestamps are epoch milliseconds UTC
- Events are processed in strict chronological order
- Clock only advances forward
- No out-of-order processing

### Audit-Log Integrity

- Every state change is recorded with timestamp
- Trade ledger is append-only (no updates/deletes)
- Health events are append-only
- Portfolio snapshots are immutable records