# Phase 4.1 Multi-Timeframe Trend-Following Strategy Specification

## Overview

This specification defines a multi-timeframe trend-following strategy implemented within the event-driven backtesting framework. The strategy is **read-only research**: it generates `SignalEvent` objects only. No wallet connectivity, no private keys, no signed exchange requests, no live order submission, and no real-money execution are involved.

The strategy operates on three timeframes (1D, 4H, 1H) using EMA (Exponential Moving Average) indicators to determine trend direction and entry signals, with point-in-time guarantees to prevent look-ahead bias.

## Strategy Architecture

### Timeframe Configuration

| Timeframe | EMA Fast | EMA Slow | Purpose |
|-----------|----------|----------|---------|
| 1D (daily) | 50 | 200 | Primary trend filter |
| 4H (4-hour) | 20 | 50 | Main signal generation |
| 1H (1-hour) | 20 | N/A | Entry refinement (optional) |

### Signal Generation Logic

1. **1D Trend Filter**: 
   - EMA 50 > EMA 200 → uptrend
   - EMA 50 < EMA 200 → downtrend
   - Insufficient history → no signal

2. **4H Signal**:
   - EMA 20 crosses above EMA 50 → bullish (long) crossover
   - EMA 20 crosses below EMA 50 → bearish (short) crossover
   - Crossover must be consistent with 1D trend direction

3. **1H Entry Refinement** (configurable):
   - For long signals: 1H EMA 20 must be above the 1H close price
   - For short signals: 1H EMA 20 must be below the 1H close price
   - Disabled when `use_1h_entry=False`

4. **Direction Determination**:
   - Long: bullish crossover + uptrend
   - Short: bearish crossover + downtrend
   - Conflicting conditions → no signal (stay flat)

## Configuration

### `TrendFollowingConfig`

All parameters are configurable via `TrendFollowingConfig`:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `ema_fast_1d` | 50 | Fast EMA period for 1D trend filter |
| `ema_slow_1d` | 200 | Slow EMA period for 1D trend filter |
| `ema_fast_4h` | 20 | Fast EMA period for 4H signal |
| `ema_slow_4h` | 50 | Slow EMA period for 4H signal |
| `use_1h_entry` | True | Whether to apply 1H entry refinement |
| `ema_1h_period` | 20 | EMA period for 1H entry check |
| `max_position_pct` | 20.0 | Max portfolio equity per position (as %) |
| `max_exposure_pct` | 50.0 | Max total exposure across positions (as %) |
| `stop_loss_bps` | 200 | Stop-loss in basis points; `None` = disabled |
| `use_slippage` | True | Whether slippage is modeled |
| `use_fees` | True | Whether fees are modeled |
| `use_funding` | True | Whether funding payments are modeled |
| `universe_symbol` | "BTC" | Single-symbol research default |

## Point-in-Time Guarantee

All EMA calculations guarantee point-in-time computation:

- Only candles with `open_time_ms <= observation_timestamp_ms` are used
- Candles are sorted by `open_time_ms` before EMA computation
- Initial EMA value = SMA of the first `period` candles
- Recursive EMA formula: `EMA_t = (price_t - EMA_{t-1}) * (2 / (period + 1)) + EMA_{t-1}`
- Returns `None` when fewer than `period` candles are available

The `evaluate_signal()` function and `TrendFollowingStrategy.on_market_event()` both enforce PIT guarantees.

## Event Model

### SignalEvent Output

When a signal is generated, a `SignalEvent` is produced with:

| Field | Description |
|-------|-------------|
| `direction` | `"long"`, `"short"`, or `"flat"` |
| `timeframe` | `"4h"` (primary signal timeframe) |
| `strength` | float in [0, 1], based on EMA separation magnitude |
| `reference_px` | The 4H candle close price at signal time |
| `source_feature_version` | Format: `trend_following_4.1_{fast_1d}_{slow_1d}_{fast_4h}_{slow_4h}` |
| `provenance` | Dict with strategy name, config, and candle counts |

### `TrendFollowingStrategy` Class

Processes `MarketEvent` objects sequentially and optionally returns `SignalEvent`:

- `on_market_event(market_event: MarketEvent) -> SignalEvent | None`
- Maintains per-symbol candle histories for 1D, 4H, and 1H timeframes
- Enforces monotonic timestamp ordering
- Warm-up check: requires minimum candles per timeframe before signaling
- `reset()` method for new backtest runs

### `build_signal_event()` Convenience Wrapper

```python
signal = build_signal_event(strategy, market_event)
```

Returns the `SignalEvent` if one was generated, following the pattern:
`strategy -> SignalEvent -> engine processes it`.

## Risk Controls

- `max_position_pct`: Maximum portfolio equity allocated to any single position
- `max_exposure_pct`: Maximum total exposure across all positions
- `stop_loss_bps`: Optional stop-loss in basis points (100 bps = 1%)
- When `stop_loss_bps` is set, the backtest engine should reduce position size or close positions when adverse movement reaches the threshold

## Execution Assumptions

- `use_slippage`: When True, adverse 10 bps slippage is applied to buys/sells
- `use_fees`: When True, execution commissions are modeled
- `use_funding`: When True, funding payment events are generated
- All execution is simulated within the event-driven backtest engine

## Compatibility Concerns

- Strategy is fully contained within the `strategies/` module
- No imports or dependencies outside the existing backtesting framework
- All existing 332 Phase 1+Phase 2+Phase 3 tests continue to pass
- Ruff zero errors across all module files
- Package imports cleanly: `from backtesting import *` works with all 22 symbols
- Strategy can be used with any symbol; `universe_symbol` defaults to "BTC" for research

## Research Constraints

- **No live trading**: Strategy operates on historical event data only
- **No wallet connectivity**: No blockchain, private keys, or wallet operations
- **No signed exchange requests**: No HTTP signatures or auth tokens
- **No real-money execution**: All signals are purely hypothetical
- **Point-in-time guaranteed**: No look-ahead bias in any computation
- **Single-symbol default**: Research default is "BTC"; multi-symbol backtest possible by configuring `universe_symbol`

## Next Steps

1. Implement strategy in `strategies/trend_following.py` ✓
2. Verify all 337 tests pass ✓
3. Run Ruff and confirm zero errors ✓
4. Create backtest results documentation
5. Document limitations and research boundaries
6. Produce final report with in-sample/out-of-sample analysis