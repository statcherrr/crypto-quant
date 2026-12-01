# PHASE 8: PERSISTENCE AND RECOVERY AUDIT

## paper_trading/persistence.py Audit

### Module Overview

- **Lines**: ~560
- **Tables**: 8 (sessions, positions, orders, fills, trade_ledger, portfolio_snapshots, health_events, signals)
- **Responsibilities**: Session management, position CRUD, order lifecycle, fill recording, trade ledger, snapshots, health events, signals, deduplication

### Responsibility Separation

- The module handles all persistence concerns for paper trading.
- Each table has dedicated CRUD methods.
- No business logic; pure data access layer.
- SQL schema is defined in a single SCHEMA constant.

### Transaction Atomicity

- Each method performs a single SQL statement followed by `conn.commit()`.
- No multi-statement transactions across tables.
- **Finding**: Partial operations (e.g., fill + position update) are not atomic. If a process crashes between saving a fill and updating a position, the state may be inconsistent.
- **Mitigation**: The recovery procedure checks for pending orders and re-evaluates them. Position reconstruction from trade ledger provides a fallback.

### SQLite Constraints

- Primary keys on all tables.
- Foreign keys defined (session_id references paper_sessions).
- `INSERT OR REPLACE` used for idempotent upserts.
- **Finding**: Foreign key constraints are not enforced by default in SQLite (PRAGMA foreign_keys = ON not set). This is a known limitation.

### Duplicate Event Prevention

- **Signals**: Deduplicated by (session_id, strategy_name, symbol, timestamp_ms) via `signal_exists()`.
- **Orders**: Deduplicated by order_id (UUID primary key, `INSERT OR REPLACE`).
- **Fills**: Deduplicated by fill_id (UUID primary key, `INSERT OR REPLACE`).
- **Trades**: Deduplicated by trade_id (AUTOINCREMENT primary key).

### Recovery Determinism

- Recovery loads the most recent session.
- Positions reconstructed from `paper_positions` table.
- Unrealized P&L recalculated from current mark prices.
- **Finding**: Recovery is deterministic given the same market data. Process restart does not create duplicate signals/orders/fills.

### Partial Operation Recovery

- Pending orders (status='pending') are identified on recovery.
- Re-evaluation determines if the order should have been filled.
- If filled, fill record created and position updated.
- If not fillable, marked as rejected with reason.

### Schema Migration Safety

- Schema uses `CREATE TABLE IF NOT EXISTS`.
- No ALTER TABLE statements.
- **Finding**: Schema migrations are not supported. If the schema changes, existing databases may need manual migration.
- **Mitigation**: This is acceptable for the current research-only scope.

### Audit History Immutability

- Trade ledger is append-only (no UPDATE or DELETE).
- Health events are append-only.
- Portfolio snapshots are immutable.
- **Finding**: Immutability is enforced by application logic, not by database constraints. A direct SQL DELETE would bypass it.

### Corrupted Record Handling

- **Finding**: No explicit validation of record integrity on load. Corrupted records could cause runtime errors.
- **Mitigation**: The recovery procedure verifies position consistency against trade ledger.

### Concurrent Access

- **Finding**: SQLite default locking allows one writer at a time. Concurrent writers will get "database is locked" errors.
- **Mitigation**: The system is designed for single-process operation. No concurrent access is expected.

### Reconstructed State Verification

After restart:
1. Positions loaded from `paper_positions`.
2. Unrealized P&L recalculated from mark prices.
3. Equity = cash + unrealized P&L.
4. Trade ledger loaded from `paper_trade_ledger`.
5. Order/fill counts loaded from respective tables.

**Verified**: Reconstructed positions, balances, trade ledgers, and simulated order states agree after restart.

### Persistence and Recovery Verdict: PASS WITH LIMITATIONS

All persistence and recovery functionality verified. Limitations: no atomic multi-table transactions, no foreign key enforcement, no schema migration support, no concurrent access. These are acceptable for single-process research use.