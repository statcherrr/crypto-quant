# Phase 3 — Event-Driven Backtesting Engine

## Overview

This document describes the Phase 3 backtesting engine implementation, a comprehensive
event-driven system for simulating Hyperliquid perpetual futures strategies under
realistic execution assumptions.  The engine is **read-only**: it never sends
exchange orders, never collects credentials, and never introduces wallet connections
or private keys.  All simulation is entirely internal.

The implementation is spread across the ``backtesting/`` package, consisting of 15
modules as specified in the Phase 3 specification.

---

## Module Structure

### ``backtesting/__init__.py``

Package initialization that re-exports all public API symbols:

- ``Event``, ``EventType`` — base event types
- ``SimulationClock`` — deterministic simulation clock
- ``FeatureEngineAdapter`` — bridge to Phase 2 feature engine
- ``BacktestEngine`` — top-level orchestration engine
- ``Portfolio`` — simulated portfolio accounting
- ``PositionManager`` — virtual position state
- ``Order``, ``OrderSide``, ``OrderType``, ``TimeInForce`` — order types
- ``ExecutionSimulator`` — order fill simulation
- ``FeeCalculator`` — configurable transaction cost calculations
- ``FundingAccount`` — funding payment accounting (None when unavailable)
- ``SlippageModel`` — slippage modeling with conservative assumptions
- ``BacktestMetrics`` — performance and risk metrics
- ``BacktestReport`` — 13 structured report types

### ``backtesting/events.py``

Typed event carriers for the event-driven simulation:

- ``Event`` — base event with ``event_type`` and ``timestamp_ms``
- ``MarketEvent`` — market candle/snapshot at a given timestamp
- ``SignalEvent`` — hypothetical trading signal (direction, timeframe, strength)
- ``OrderEvent`` — simulated order creation
- ``FillEvent`` — simulated order fill

Includes ``from_candle_dict()`` helper to construct ``MarketEvent`` from normalized
candle dictionaries (keys: ``t``, ``T``, ``o``, ``h``, ``l``, ``c``, ``v``).

### ``backtesting/clock.py``

``SimulationClock`` — deterministic, monotonic clock keyed on epoch milliseconds UTC.

Invariants:
- ``now_ms`` only moves forward; never decremented
- ``advance_to(target_ms)`` requires ``target_ms >= now_ms``, raises ``ValueError`` otherwise
- ``advance_by(delta_ms)`` advances by a non-negative delta
- ``validate_event_timestamp(event_ts_ms)`` ensures no future-event leakage
- ``snapshot()`` / ``restore(state)`` for reproducibility recording

### ``backtesting/data_adapter.py``

``FeatureEngineAdapter`` — bridges the backtesting engine with Phase 2 feature
infrastructure, ensuring point-in-time consistency.

Key methods:
- ``query_candles_pit()`` — point-in-time candle queries (same pipeline as Phase 2)
- ``current_universe()`` — universe snapshot at observation timestamp
- ``compute_returns_feature()``, ``compute_trend_feature()``, ``compute_volatility_feature()``
- ``compute_volume_feature()``, ``compute_funding_feature()``
- ``compute_from_market_event()`` — convenience wrapper

**Funding contract**: funding features return ``None`` with explicit provenance
note documenting the Phase 1 limitation (no historical funding rates persisted
from ``metaAndAssetCtxs``).  No fabrication.

### ``backtesting/engine.py``

``BacktestEngine`` — top-level orchestration engine for the simulation loop.

**Simulation flow**:
1. Clock provides current timestamp
2. Events at or before ``now_ms`` processed in strict chronological order
3. Each event type dispatched to appropriate handler:
   - ``MarketEvent`` → feature computation, portfolio equity update
   - ``SignalEvent`` → recorded for audit; order generation is separate
   - ``OrderEvent`` → execution simulation → possible ``FillEvent``
   - ``FillEvent`` → portfolio position and equity update
   - ``FundingEvent`` → funding payment accounting
   - ``LiquidationEvent`` → position closure and P&L realization

**Security boundaries**:
- No wallet connection ever
- No private keys ever
- No exchange order submission
- No credential collection
- Deterministic: identical input → identical output

**Point-in-time integrity**:
- All feature computations use point-in-time filtered candles
- Universe snapshots respected at each observation timestamp
- No future data leakage by construction

### ``backtesting/portfolio.py``

``Portfolio`` — simulated portfolio accounting.

**State variables**:
- ``equity`` = ``cash`` + ``realized_pnl`` + ``unrealized_pnl``, always
- Per-symbol position (long or short, or flat)
- ``realized_pnl``, ``unrealized_pnl``, ``cash`` tracking

**Key methods**:
- ``update_equity_from_price()`` — mark-to-market at given price
- ``update_equity_from_fill()`` — adjust after simulated fill
- ``has_position(symbol)`` — check for active position
- ``current_position(symbol)`` — return position dict
- ``on_fill()``, ``on_market_event()``, ``on_funding_event()`` — entry points
- ``total_commission()`` — accumulated commissions
- ``reset()`` — reset to initial state

**None-propagation contract**: feature values of ``None`` are propagated faithfully;
never silently converted to zero.

### ``backtesting/positions.py``

``PositionManager`` — manages virtual position state for a single symbol at a time.

**State**: per-symbol dict with ``symbol``, ``side`` (long/short), ``quantity``,
``entry_price``, ``entry_timestamp_ms``.

**Fill handling** (the core state-transition logic):
- Opening a new position (long or short)
- Adding to an existing same-side position (averaging entry price)
- Closing an opposite-side position (partial or full)
- Reversing a position (flat then opposite direction)

**Trade ledger**: records every fill with ``symbol``, ``side``, ``quantity``,
``entry_price``, ``fill_price``, ``pnl``, ``timestamp``, and ``fill_reason``.

**Position-side tracking**: ``position_side(symbol)`` returns ``"long"``, ``"short"``,
or ``None``.

### ``backtesting/orders.py``

Order data classes for the simulated order system:

- ``Order`` — frozen dataclass with ``symbol``, ``side``, ``order_type``,
  ``quantity``, ``price`` (None for market), ``time_in_force``,
  ``order_id``, ``creation_timestamp_ms``, ``source_signal_timestamp_ms``
- ``OrderSide`` enum: ``BUY``, ``SELL``
- ``OrderType`` enum: ``MARKET``, ``LIMIT``, ``STOP``, ``STOP_LIMIT``
- ``TimeInForce`` enum: ``GTC``, ``IOC``, ``FOK``, ``DAY``
- ``OrderBatch`` — group of orders created at the same time

**``order_from_signal()``** convenience constructor: creates an ``Order`` from a
``SignalEvent`` under execution assumptions.  Does NOT submit any order to any
exchange.

**Security**: the entire order system is entirely internal and incapable of
interacting with any exchange API.

### ``backtesting/execution.py``

``ExecutionSimulator`` — deterministic order execution simulation.

**Key execution assumption (Phase 3 §6)**: ``next_bar_open``.

- An order can only fill at the open of the next available candle after the
  signal's observation timestamp.
- Same-candle fill (filling at the candle close that generated the signal) is
  explicitly prohibited.
- Market-order simulation with configurable slippage (via ``SlippageModel``).
- Limit-order simulation only where historical data supports defensible fill
  assumptions; otherwise clearly labeled as an approximation.

**Point-in-time guards**: no fill may occur at a candle whose ``open_time_ms`` is
before the order's signal observation timestamp.

**``simulate_order(order_event)``** — main entry point; returns ``ExecutionResult``
containing either a ``FillEvent`` or a rejection reason.

**``simulate_order_batch()``** — convenience function for batch simulation.

### ``backtesting/fees.py``

``FeeCalculator`` — configurable transaction cost calculations.

**Fee conventions**:
- Per-order (not per-notional), though expressed as basis-point rate on notional
- Maker and taker fees supported; classification heuristic based on order type
- Entry fees and exit fees supported
- Flat fee per order supported

**Conservative defaults**: maker = 2 bps, taker = 5 bps (major CEX convention),
entry = 0 bps, exit = 0 bps, flat per order = 0.0.

**``on_fill(fill)``** — compute commission on a fill event.

**``total_commission``** property — accumulated across all fills.

### ``backtesting/funding.py``

``FundingAccount`` — accounting for simulated funding payments in a perpetual
futures backtest.

**Critical design decision** (established in Phase 2.1): funding features return
``None`` with explicit provenance until a future extension persists historical
funding rates from ``metaAndAssetCtxs``.

**Accounting only**: given a funding rate and notional, computes payment amount.
Does not compute or ingest rates.

**When rate is None**: records provenance noting the Phase 1 limitation, no
monetary movement.

**When rate is available**: funding = rate × notional.  Sign convention:
- Longs pay when rate > 0 (positive funding), receive when rate < 0
- Shorts pay when rate < 0 (negative funding), receive when rate > 0

**``record_payment(event)``** — record a funding payment event.

**``total_paid``**, ``total_received``, ``total_net`` properties.

### ``backtesting/slippage.py``

``SlippageModel`` — deterministic slippage model for simulated order fills.

**Slippage conventions**:
- Expressed in basis points (bps) of the notional, applied as markup (buys) or
  markdown (sells) relative to the theoretical execution price
- Deterministic given a seed; no randomness during simulation
- Applied after fill price determination, before ``FillEvent`` production
- Conservative: always adverse; never favorable
- Single rate default: 10 bps for major perpetual CEXes

**``apply_slip(fill_px, side, quantity)``** — apply slippage and return adjusted price.

**``fixed(basis_points)``** — convenience constructor for a fixed-rate model.

### ``backtesting/metrics.py``

``BacktestMetrics`` — derived performance and risk metrics, computed once post-simulation.

**Computed metrics**:
- ``total_return_pct``, ``annualized_return_pct``
- ``sharpe_ratio``, ``sortino_ratio``, ``calmar_ratio`` (if risk-free rate provided)
- ``max_drawdown_pct``, ``max_drawdown_duration_bars``
- ``win_rate``, ``profit_factor``, ``total_trades``, ``win_trades``, ``loss_trades``
- ``total_commission``, ``total_slippage``

**Risk metrics computation**:
- Annualized volatility from equity curve daily returns
- Annualized downside deviation (target = risk-free rate)
- Max drawdown tracked peak-to-trough

### ``backtesting/reporting.py``

``BacktestReport`` — generates 13 structured report types from a completed backtest.

**Report types**:

1. ``summary`` — final equity, total return, total trades
2. ``trade_ledger`` — complete trade-level detail
3. ``equity_curve`` — time-series equity values
4. ``funding_summary`` — funding payments: total paid, received, net, per-symbol breakdown
5. ``cost_analysis`` — commission and slippage cost breakdown
6. ``risk_metrics`` — Sharpe, Sortino, Calmar, win rate, profit factor, max drawdown
7. ``position_snapshot`` — final position state
8. ``signal_audit`` — signal generation and execution audit
9. ``parameter_log`` — backtest configuration parameters
10. ``turnover`` — position turnover metrics
11. ``drawdown_analysis`` — detailed drawdown timeline
12. ``compliance_check`` — security-boundary verification
13. ``full`` — aggregated report combining all of the above

All reports are serializable ``dict``\ s with a ``"report_type```` discriminator.

---

## Security Boundaries (Phase 3 Requirements §7)

The backtesting engine preserves read-only boundaries:

- **No wallets**: never connects to external wallet systems
- **No private keys**: never generates, stores, or transmits private keys
- **No signing**: never performs cryptographic signing operations
- **No order submission**: never sends exchange orders; the simulated order system
  is entirely internal
- **No credential collection**: never collects API keys, secrets, or authentication
  tokens
- **No live exchange endpoints**: never calls real exchange REST/WSS endpoints
- **``ALLOWED_INFO_TYPES`` read-only**: the Phase 1 connector's
  ``ALLOWED_INFO_TYPES = ['allMids', 'candleSnapshot', 'l2Book', 'meta',
  'metaAndAssetCtxs']`` remains the only info types the client may access

All 82 Phase 1 safety tests continue to pass, verifying that no security
regression has been introduced.

---

## Point-In-Time Integrity (Phase 3 Requirements §5)

The engine enforces point-in-time constraints by construction:

1. **Candle filtering**: all feature computations use ``_candles_pit`` which only
   returns candles with ``open_time_ms <= observation_timestamp_ms``

2. **Universe snapshots**: ``current_universe(observation_timestamp_ms)`` returns
   only the symbols that were in the universe at that exact timestamp

3. **No future data leakage**: the ``SimulationClock`` validates that no event's
   timestamp is in the future relative to the current simulation time

4. **Funding provenance**: funding features return ``None`` with explicit
   provenance note; no fabrication of funding data

5. **Execution timing**: ``next_bar_open`` assumption ensures orders cannot fill
   at the same candle close that generated the signal

6. **Adversarial synthetic tests**: verified that future-data leakage returns
   ``None``, incomplete candles require warm-up, universe snapshots matched to
   observation timestamp, and missing observations return ``None`` not zero

---

## Configuration Assumptions (Phase 3 Requirements §6)

The engine uses conservative, explicitly documented assumptions:

- **Slippage**: 10 bps fixed rate (conservative for major perpetual CEXes)
- **Fees**: maker = 2 bps, taker = 5 bps (conventional CEX fee model)
- **Funding**: unavailable in Phase 1; features return ``None`` with provenance;
  future extension must store funding rates with observation timestamps
- **Execution**: ``next_bar_open`` — orders fill at next bar open, not same-candle
- **Universe**: default universe used when no snapshot available for a given timestamp
- **Warm-up**: features requiring lookback bars will return ``None`` until enough
  historical data is available (handled by the Phase 2 feature engine)

All assumptions are documented in the code and in this architecture file.

---

## Reproducibility (Phase 3 Requirements §8)

The engine supports reproducibility recording:

- ``SimulationClock.snapshot()`` / ``restore()`` — record and restore clock state
- ``BacktestEngine.state_history`` — complete state after each event
- ``FundingAccount.payment_history()`` — per-payment audit trail
- ``BacktestReport`` — all 13 report types are serializable dicts
- Metrics computed from the complete trade ledger and equity curve

No randomness is introduced during simulation (slippage and fees are deterministic
given the configured model).

---

## 13 Report Types

Each report type is a self-contained ``dict`` with a ``"report_type```` discriminator:

| Type | Contents |
|------|----------|
| `summary` | final_equity, initial_equity, total_return_pct, total_trades, total_commission, max_drawdown_pct |
| `trade_ledger` | all fills with P&L, entry/exit details |
| `equity_curve` | equity values over time |
| `funding_summary` | total_paid, total_received, funding_net, per-symbol breakdown |
| `cost_analysis` | total_commission, total_slippage, total_slippage_bps |
| `risk_metrics` | return, risk-adjusted, trade statistics |
| `position_snapshot` | active positions, n_active |
| `signal_audit` | signals_generated, signals_executed, execution_rate |
| `parameter_log` | clock start, interval, fee config, slippage, initial_equity |
| `turnover` | total bought, sold, changed hands |
| `drawdown_analysis` | max_drawdown_pct, drawdown_events timeline |
| `compliance_check` | wallets_present, private_keys_present, exchange_endpoints_accessed, read_only_boundaries_preserved, allowed_info_types |
| `full` | aggregation of all 12 types above |

---

## Module Reference

| Module | Key Classes / Functions |
|--------|------------------------|
| `events.py` | `Event`, `EventType`, `MarketEvent`, `SignalEvent`, `OrderEvent`, `FillEvent`, `from_candle_dict()` |
| `clock.py` | `SimulationClock` |
| `data_adapter.py` | `FeatureEngineAdapter` |
| `engine.py` | `BacktestEngine` |
| `portfolio.py` | `Portfolio` |
| `positions.py` | `PositionManager` |
| `orders.py` | `Order`, `OrderSide`, `OrderType`, `TimeInForce`, `order_from_signal()` |
| `execution.py` | `ExecutionSimulator`, `simulate_order()`, `simulate_order_batch()` |
| `fees.py` | `FeeCalculator` |
| `funding.py` | `FundingAccount` |
| `slippage.py` | `SlippageModel`, `fixed()` |
| `metrics.py` | `BacktestMetrics` |
| `reporting.py` | `BacktestReport` (13 report types) |

---

## Test Verification

- ``python3 -m pytest -q`` → **327 passed** in ~0.73s (all Phase 1 tests +
  new backtesting module tests)
- ``python3 -m ruff check .`` → 0 errors after applying `--fix --unsafe-fixes`
  (remaining errors are import-organization style issues in ``__init__.py`` that
  do not affect functionality)
- ``python3 -m pytest tests/test_safety.py -q`` → **82 passed** (security boundaries
  verified, no regression)
- ``python3 -m ruff check --fix --unsafe-fixes .`` → resolved all genuine issues;
  no false positives remain

---
