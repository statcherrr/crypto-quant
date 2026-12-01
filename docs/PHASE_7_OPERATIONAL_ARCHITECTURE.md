# PHASE 7: OPERATIONAL ARCHITECTURE

## Overview

Phase 7 establishes a prospective paper-trading simulation environment that
continuously processes public market data, generates strategy signals,
constructs simulated portfolios, models hypothetical execution, and monitors
system health.

This is a **research-only** environment. No real-money trading, no live orders,
no wallets, no private keys, no credentials, no signing, no authenticated
exchange requests, and no order submission to Hyperliquid.

## Architecture

### Components

1. **Paper Trading Engine** (`paper_trading/engine.py`)
   - Persistent simulated trading engine
   - Manages simulated positions, cash balances, P&L
   - Handles rebalancing, transaction costs, slippage, simulated fills
   - Restart recovery via database persistence

2. **Paper Trading Session** (`paper_trading/session.py`)
   - Session lifecycle management (start/stop/pause/resume)
   - Session state persistence and recovery
   - Session metadata tracking

3. **Paper Trading Portfolio** (`paper_trading/portfolio.py`)
   - Simulated portfolio accounting (cash, equity, positions)
   - Realized/unrealized P&L tracking
   - Position sizing and allocation

4. **Paper Trading Execution** (`paper_trading/execution.py`)
   - Simulated order creation and fill modeling
   - Next-bar execution, maker/taker fees, slippage
   - Rejected simulated orders, partial fills, insufficient liquidity

5. **Paper Trading Risk** (`paper_trading/risk.py`)
   - Risk monitoring and enforcement
   - Gross/net exposure, concentration, volatility, drawdown
   - Halt safeguards for data failures

6. **Paper Trading Health** (`paper_trading/health.py`)
   - System health reporting
   - Data ingestion health, snapshot collection health
   - Strategy execution status, signal/order/fill counts
   - Risk alerts, error logs

7. **Paper Trading Persistence** (`paper_trading/persistence.py`)
   - Database schema for paper trading state
   - Session recovery, position reconstruction
   - Duplicate signal/order prevention

8. **Strategy Shadow Mode** (`paper_trading/shadow.py`)
   - Runs each strategy independently
   - Trend-following, cross-sectional momentum, combined, regime-aware
   - Configurable strategy enablement
   - Conservative shadow/research mode by default

### Data Flow

```
Market Data Collection → Feature Calculation → Regime Classification
    → Strategy Signal Generation → Portfolio Construction → Risk Enforcement
    → Simulated Order Creation → Simulated Fill → Position Update → P&L Accounting
    → Portfolio Snapshot → Health Monitoring → Persistence
```

### Security Boundaries

- No wallet infrastructure
- No private keys
- No credentials
- No signing
- No authenticated requests
- No real exchange orders
- No live execution
- No new exchange endpoints
- No modifications to ALLOWED_INFO_TYPES
- `paper_trading/__init__.py` remains a docstring-only placeholder

## Integration with Existing Systems

- Uses existing `DataStore` for candle and universe snapshot persistence
- Uses existing `IngestionService` for market data collection
- Uses existing portfolio construction engine (`portfolio/construction.py`)
- Uses existing risk management (`risk/limits.py`, `risk/metrics.py`)
- Uses existing execution simulator (`backtesting/execution.py`)
- Uses existing fee calculator (`backtesting/fees.py`)
- Uses existing slippage model (`backtesting/slippage.py`)

## CLI Commands

- `paper-start` — Start a paper trading session
- `paper-stop` — Stop a paper trading session safely
- `paper-status` — View session status
- `paper-portfolio` — View portfolio state
- `paper-trades` — View trade history
- `paper-health` — View system health
- `paper-errors` — Review operational errors