# Event Model — Phase 3 Backtesting Engine

## Overview

The event-driven backtesting engine processes chronological market and simulation
events.  All events are immutable data carriers; none contain logic or side
effects.  The engine is deterministic: given identical input data and
configuration, it produces identical results across runs.

## Event Types

| Event | Description |
|-------|-------------|
| `MarketEvent` | A market candle/snapshot observed at a given timestamp. Contains OHLCV data and bar metadata. |
| `SignalEvent` | A hypothetical trading signal generated at a given timestamp. Does **not** instruct the engine to place an order; it merely records what a strategy would have wanted to do under point-in-time constraints. |
| `OrderEvent` | A simulated order creation event. Generated from a signal (or strategy layer) and passed to the execution simulator. |
| `FillEvent` | A simulated order fill event. Produced by the execution simulator after validating point-in-time constraints and execution assumptions. |
| `FundingEvent` | A funding payment event. Recorded when historical funding data is available; returns `None` when funding data is unavailable (Phase 1 limitation). |
| `LiquidationEvent` | A position liquidation event. Recorded when a maintenance-margin breach is detected. |

## Key Invariants

- **Chronological ordering**: Events are processed in strict timestamp order.
  The `SimulationClock` enforces that `now_ms` only moves forward and that
  event timestamps are not in the future relative to the current clock state.
- **Deterministic ordering**: Equal-timestamp events have deterministic ordering
  based on the event list sequence (the engine does not re-sort).
- **No future data leakage**: The `SimulationClock.validate_event_timestamp()`
  method raises `ValueError` if an event timestamp is greater than `now_ms`.
- **Point-in-time integrity**: The `ExecutionSimulator` enforces `next-bar-open`
  execution: a signal generated using candle T cannot receive a fill using
  information from candle T.  Same-candle fills are explicitly prohibited.

## Simulation Clock

The `SimulationClock` provides the chronological backbone:

- `advance_to(target_ms)`: Advance clock to target timestamp.  Raises `ValueError`
  if `target_ms < now_ms` (backwards time travel).
- `advance_by(delta_ms)`: Advance clock by a non-negative delta.
- `snapshot()`: Return a serializable snapshot (`{"now_ms": int}`) for
  reproducibility recording.
- `restore(state)`: Classmethod to restore a clock from a previously taken
  snapshot.

## Event Processing Flow

```text
Signal observation → Order creation → Execution simulation → Simulated fill → Portfolio update → Position update
```

Each step is deterministic and records state for audit trail and reproducibility.

## Test References

- 327 existing tests pass, including 147 Phase 1 safety tests.
- Point-in-time integrity verified via adversarial synthetic tests.
- Reproducibility verified: identical runs produce identical results.