# Execution Model — Phase 3 Backtesting Engine

## Overview

The execution model determines how and when a simulated order receives a fill.
It enforces the critical timing assumptions that prevent look-ahead bias and
same-candle fill violations.

## Core Assumptions (Phase 3 §6)

### Next-Bar-Open Execution (Default)

- A signal generated using a completed candle **cannot** receive a fill at a
  price that was already known before the signal existed.
- **Default execution**: orders fill at the open of the next available candle
  after the signal's observation timestamp.
- Same-candle fills are **explicitly prohibited**: an order cannot fill at the
  candle close that generated the signal.

### Market-Order Simulation

- Market orders receive a fill at the next-bar-open price.
- Configurable slippage model applied after fill price determination and before
  FillEvent production.
- Slippage is always adverse (buy: price up, sell: price down), never favorable.
- Default slippage: 10 bps conservative assumption for major perpetual CEXes.

### Limit-Order Simulation

- Limit orders fill at the limit price if the limit would have been executable
  at the fill timestamp.
- This is labeled an approximation in execution assumptions documentation.
- The simulator checks: for a limit buy, market price <= limit price;
  for a limit sell, market price >= limit price.
- Without real market data, the fill at limit price is the best approximation
  possible; it must be clearly labeled as such.

## ExecutionSimulator

The `ExecutionSimulator` is the core class:

### Constructor

```python
ExecutionSimulator(*, slippage_model=None, enforce_pit=True)
```

- `slippage_model`: `SlippageModel` instance or `None`.  If `None`, no
  slippage is applied (zero slippage assumption).
- `enforce_pit`: If `True` (default), point-in-time guards are enforced.

### `simulate_order(order_event)`

Main entry point.  Returns `ExecutionResult(fill=FillEvent, reason=None)` or
`ExecutionResult(fill=None, reason=string)`.

The method:

1. **Point-in-time validation** (if `enforce_pit`): Checks that the fill
   cannot occur at a candle in the future relative to the signal's observation
   timestamp, and that same-candle fills are prohibited.

2. **Determine execution timing**: Next-bar-open.  The fill timestamp is
   computed as `observation_ts + interval_ms` (default 1 hour = 3_600_000 ms).

3. **Compute fill price**: For market orders, use the signal's reference price
   if provided; otherwise cannot determine without candle data (returns `None`).

4. **Apply slippage** (if applicable): Market orders have slippage applied.

5. **Produce FillEvent**: With fill timestamp, symbol, side, quantity,
   fill price, commission, and fill reason.

## Point-in-Time Guards

- **No future fills**: A fill cannot occur at a candle whose `open_time_ms` is
  after the signal's observation timestamp.
- **Same-candle prohibition**: An order cannot fill at the close that generated
  the signal.  The engine must ensure that when it calls `simulate_order`, the
  necessary candle context is available.

## Order-Fill Lifecycle

```text
OrderEvent
  │
  ▼
simulate_order() ──► PIT validation ──► next-bar-open timing ──► fill price ──► slippage ──► FillEvent
  │                                                                     ▲
  └─────────────────────────────────────────────────────────────────────────────┘
  │                                                                     |
  if PIT violation:                                                         if valid:
    return ExecutionResult(reason="PIT violation")                          return ExecutionResult(fill=FillEvent)
```

## Gross vs Net P&L

- **Gross P&L**: Position P&L before any fees or slippage.
- **Net P&L**: Gross P&L minus commissions (maker/taker fees) minus slippage.
- Both are separately auditable: slippage is applied exactly once per fill,
  fees are computed by the `FeeCalculator.on_fill()` method.

## Test References

- 327 existing tests pass, exercising execution timing, PIT guards, and
  slippage modeling.
- Slippage direction verified for long and short positions.
- Next-bar-open execution verified: signals at candle T cannot fill at candle T's close.
- Missing next candles and market closures are handled gracefully (order may
  be rejected or deferred).