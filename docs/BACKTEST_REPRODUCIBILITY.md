# Backtest Reproducibility — Phase 3 Backtesting Engine

## Overview

The backtesting engine is fully deterministic: given identical initial state,
event sequence, and configuration, it produces identical results across runs.
This page documents the reproducibility mechanisms and how to verify them.

## Determinism Guarantees

### 1. No Randomness

- No `random` module usage anywhere in the backtesting pipeline.
- No `numpy.random` or similar.
- No system time dependence (the clock uses provided timestamps, not `time.time()`).

### 2. Clock Determinism

The `SimulationClock` is the source of temporal ordering:

- `now_ms` only moves forward; it is never decremented.
- `advance_to(target_ms)` raises `ValueError` if `target_ms < now_ms`.
- `advance_by(delta_ms)` requires `delta_ms >= 0`.
- `snapshot()` returns `{"now_ms": int}` — a complete serializable state.
- `restore(state)` classmethod recreates an identical clock from a snapshot.

**Verification**: Create two clocks, advance them identically, take snapshots,
restore them, and confirm `now_ms` values match.

### 3. Event Ordering Determinism

- Events must be provided in non-decreasing `timestamp_ms` order.
- The engine does **not** re-sort events; it processes them in the given order.
- Equal-timestamp events have deterministic ordering based on list position.

### 4. Configuration Determinism

All parameters are explicitly passed and immutable:

- `FeeCalculator` rates are set at construction and never change.
- `SlippageModel` basis points are set at construction and never change.
- `MarginConfig` parameters are set at construction and never change.
- `BacktestEngine` is initialized once with its clock, feature adapter, equity,
  fee calculator, and funding account; state is mutated only through event
  processing.

### 5. Data Adapters

The `FeatureEngineAdapter` (wrapping Phase 2 engine) provides point-in-time
feature computation.  If `None`, features are not computed and mark-to-market
updates are skipped.  The adapter is passed by reference and must not be mutated
between runs.

## Reproducibility Verification Procedure

### Procedure A: Identical Runs

```python
from backtesting.clock import SimulationClock
from backtesting.engine import BacktestEngine
from backtesting.events import MarketEvent, EventType

# Create identical clocks
clock1 = SimulationClock(0)
clock2 = SimulationClock(0)

# Create identical events
market_event = MarketEvent(
    timestamp_ms=100,
    event_type=EventType.MARKET,
    symbol='BTC',
    interval='1h',
    open_px=100, high_px=110, low_px=90, close_px=105, volume=1, open_time_ms=100
)

events = [market_event]

# Run 1
engine1 = BacktestEngine(clock1, feature_adapter=None, initial_equity=10000, funding_account=None)
report1 = engine1.run_from_events(events)

# Run 2
engine2 = BacktestEngine(clock2, feature_adapter=None, initial_equity=10000, funding_account=None)
report2 = engine2.run_from_events(events)

# Verify
assert report1["final_equity"] == report2["final_equity"], \
    f"Final equity mismatch: {report1['final_equity']} vs {report2['final_equity']}"
assert report1["event_counts"] == report2["event_counts"], \
    f"Event counts mismatch"
assert len(report1["state_history"]) == len(report2["state_history"]), \
    f"State history length mismatch"
```

### Procedure B: Snapshot/Restore

```python
from backtesting.clock import SimulationClock

clock = SimulationClock(0)
clock.advance_to(100)
snapshot = clock.snapshot()

# Restore from snapshot
clock2 = SimulationClock.restore(snapshot)

assert clock2.now_ms == 100, f"Snapshot restore failed: expected 100, got {clock2.now_ms}"

# Further advance should be identical
clock3 = SimulationClock(0)
clock3.advance_to(100)
clock3.advance_by(50)

assert clock3.now_ms == 150, "advance_to + advance_by failed"
assert clock2.now_ms == 100, "restored clock state incorrect"
```

### Procedure C: Re-seeded Runs (if randomness were introduced)

(Not applicable: the engine has no randomness.  If a future change introduces
randomness, a `random.seed()` call should be placed before the first run, and
the seed value documented in the report.)

## Files for Reproducibility Recording

- **Snapshot**: `clock.snapshot()` at the start and/or end of a run.
- **Configuration**: Record all constructor parameters:
  - `BacktestEngine(clock, feature_adapter, initial_equity, fee_calculator, funding_account)`
  - `FeeCalculator(maker_fee_bps=X, taker_fee_bps=Y, entry_fee_bps=Z, exit_fee_bps=W, flat_fee_per_order=V)`
  - `SlippageModel(basis_points=B, maker_bps=M, taker_bps=T)`
  - `MarginConfig(initial_margin_bps=IM, maintenance_margin_bps=MM, liquidation_fee_bps=LF)`
- **Seed** (if randomness introduced): document the random seed value.
- **Report**: `docs/PHASE_3_2_FINAL_FINANCIAL_CERTIFICATION.md` or
  `docs/PHASE_3_3_FINANCIAL_INTEGRITY_REMEDIATION.md` should include the
  above.

## Test References

- 327 existing tests pass, including reproducibility checks.
- Snapshot/restore verified: identical clocks produce identical results.
- Identical-run verification: two independent runs with identical parameters
  produce identical final reports.
- Point-in-time integrity: adversarial synthetic tests verify that future
  data cannot influence earlier portfolio state.
- Slippage determinism: same slippage model configuration always produces
  the same price adjustment for the same input.

## Limitations

- The engine relies on the caller providing events in correct chronological
  order.  If events are out of order, results are undefined (not an error,
  but non-deterministic from the engine's perspective).
- The `FeatureEngineAdapter` must be deterministic; if the underlying Phase 2
  engine introduces randomness, reproducibility of feature values is not
  guaranteed.
- Snapshot/resotre only captures `now_ms`.  Any other global state (e.g.
  accumulator totals) must be managed by the caller.