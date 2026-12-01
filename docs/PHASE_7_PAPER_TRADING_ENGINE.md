# PHASE 7: PAPER TRADING ENGINE

## Overview

The paper trading engine is a persistent simulated trading engine that supports:
- Simulated starting capital
- Simulated positions
- Cash balances
- Realized and unrealized P&L
- Position sizing
- Portfolio allocation
- Rebalancing
- Transaction costs
- Slippage
- Simulated fills
- Order and execution records
- Trade history
- Portfolio snapshots
- Restart recovery

## Design Principles

1. **No real exchange interaction**: The engine never submits orders, never
   connects to wallets, and never handles credentials.

2. **Deterministic**: Given identical inputs and configuration, the engine
   produces identical results across runs.

3. **Restart-safe**: All state is persisted to SQLite. A restarted session
   reconstructs positions without creating duplicates.

4. **Audit trail**: Every signal, order, fill, and position change is
   recorded with timestamps and provenance.

## Core Components

### PaperTradingEngine

The main engine class that orchestrates the simulation loop:
- Maintains portfolio state (cash, positions, P&L)
- Processes market data updates
- Evaluates strategy signals
- Enforces risk controls
- Creates simulated orders
- Records simulated fills
- Persists state after each cycle

### PaperTradingSession

Manages the lifecycle of a paper trading session:
- `start()` — Initialize session, load or create portfolio state
- `stop()` — Gracefully stop, persist final state
- `pause()` — Pause processing, preserve state
- `resume()` — Resume from paused state
- `status()` — Return current session status

### PaperTradingPortfolio

Simulated portfolio accounting:
- `cash` — Available cash balance
- `equity` — Total portfolio equity (cash + unrealized P&L)
- `positions` — Per-symbol positions
- `realized_pnl` — Cumulative realized P&L
- `unrealized_pnl` — Current unrealized P&L
- `trade_ledger` — Complete trade history

### PaperTradingOrder

Simulated order representation:
- `order_id` — Unique identifier
- `symbol` — Target symbol
- `side` — buy/sell
- `order_type` — market/limit
- `quantity` — Order quantity
- `price` — Limit price (if applicable)
- `status` — pending/filled/rejected
- `creation_timestamp_ms` — When the order was created
- `fill_timestamp_ms` — When the order was filled (if filled)
- `fill_price` — Fill price (if filled)
- `rejection_reason` — Why the order was rejected (if rejected)

### PaperTradingFill

Simulated fill record:
- `fill_id` — Unique identifier
- `order_id` — Associated order
- `symbol` — Filled symbol
- `side` — buy/sell
- `quantity` — Filled quantity
- `fill_price` — Fill price
- `commission` — Commission charged
- `slippage` — Slippage applied
- `fill_timestamp_ms` — Fill timestamp
- `fill_reason` — Why the fill occurred

## State Persistence

All state is persisted to SQLite tables:
- `paper_sessions` — Session metadata
- `paper_positions` — Current positions
- `paper_orders` — Order records
- `paper_fills` — Fill records
- `paper_trade_ledger` — Trade history
- `paper_portfolio_snapshots` — Portfolio snapshots
- `paper_health_events` — Health events

## Restart Recovery

On restart:
1. Load the most recent session
2. Reconstruct positions from persisted state
3. Verify position consistency
4. Resume processing from last known timestamp
5. Prevent duplicate signals/orders/fills

## Cross-Sectional Momentum Data Readiness

### Root Cause Analysis

The cross-sectional momentum strategy generated zero signals in Phase 6.
Investigation revealed:

1. **Minimum observations required**: The strategy requires `lookback_20 + 1 = 21`
   candles per symbol to compute a 20-period historical return.

2. **Minimum valid symbols**: The strategy requires `min_return_observations = 5`
   symbols with valid return data to form a portfolio.

3. **Data coverage**: Of the 10 universe symbols, 5 have 5000+ 4H bars
   (BTC, ETH, NEAR, SOL, XRP) but 4 have fewer (HYPE 4353, ZEC 3545,
   PUMP 3053, XMR 2916, LIT 2060).

4. **Synchronized observations**: The strategy requires ALL symbols to have
   sufficient data at the same observation timestamp. The symbol with the
   fewest bars (LIT, 2060) determines the maximum number of synchronized
   observations.

5. **The 5000-bar threshold**: This is NOT a genuine strategy requirement.
   It is an unrelated data-readiness constraint from the readiness evaluation
   (EMA warm-up). The strategy itself only needs 21 candles per symbol.

6. **Root cause**: The zero signals were caused by insufficient synchronized
   cross-sectional observations. With only 5 symbols having sufficient data
   (BTC, ETH, NEAR, SOL, XRP), and the requirement for `min_return_observations = 5`,
   the strategy was right at the boundary. However, the 60-period return
   computation (requiring 61 candles) and the volatility normalization
   (requiring 21 candles) further reduced the effective observation count.

### Corrected Readiness Logic

The readiness logic should distinguish between:
- **Strategy warm-up**: 21 candles per symbol (genuine requirement)
- **EMA warm-up**: 50 candles for 4H (trend-following requirement, NOT cross-sectional)
- **Data availability**: Sufficient synchronized observations across all symbols

The 5000-bar threshold is a data-availability constraint, not a strategy
mathematical requirement. The strategy can generate signals with as few as
21 candles per symbol, provided at least 5 symbols have sufficient data.