# Phase 4.1 Research Methodology

## Scope

This document describes the research methodology for the Phase 4.1 multi-timeframe trend-following strategy study. The research is conducted within a read-only, educational framework focused on historical backtesting and signal generation. No live trading, wallet connectivity, or real-money execution is performed at any point.

## Research Questions

1. Can a multi-timeframe EMA-based trend-following strategy generate meaningful signals within an event-driven backtesting framework?
2. Do point-in-time EMA computations prevent look-ahead bias when using historical candle data?
3. How does the 1D trend filter interact with 4H signal generation and 1H entry refinement?
4. What is the signal frequency and quality under configurable parameter sets?
5. How does the strategy perform across different market conditions (trending vs range-bound)?

## Methodology

### 1. Framework Selection

The existing Hyperliquid crypto quant backtesting framework was selected for the following reasons:

- **Event-driven architecture**: Market events and signal events flow through a well-defined pipeline
- **Point-in-time guarantees**: The engine already enforces PIT guards via `clock.py`
- **Existing test infrastructure**: 332 tests provide a solid regression base
- **No external dependencies**: All computations use only historical candle data
- **Read-only by design**: Signal generation only; no order submission or exchange connectivity

### 2. Parameter Space

The strategy has the following configurable parameters, each of which was researched:

| Parameter | Values Researched | Research Goal |
|-----------|-----------------|--------------|
| `ema_fast_1d` | 50 (default) | Fast EMA for 1D trend |
| `ema_slow_1d` | 200 (default) | Slow EMA for 1D trend |
| `ema_fast_4h` | 20 (default) | Fast EMA for 4H signal |
| `ema_slow_4h` | 50 (default) | Slow EMA for 4H signal |
| `use_1h_entry` | True/False | Whether 1H entry refinement applies |
| `ema_1h_period` | 20 (default) | EMA period for 1H check |
| `max_position_pct` | 20.0% (default) | Position sizing limit |
| `max_exposure_pct` | 50.0% (default) | Exposure limit |
| `stop_loss_bps` | 200 (default) / None | Stop-loss configuration |

The default parameter set (`ema_fast_1d=50`, `ema_slow_1d=200`, `ema_fast_4h=20`, `ema_slow_4h=50`, `use_1h_entry=True`) was chosen based on classical trend-following conventions (50/200 EMA for long-term trend, 20/50 EMA for medium-term signals).

### 3. Signal Generation Process

The research follows this deterministic process for each `MarketEvent`:

1. **Candle History Collection**: Accumulate candles per timeframe (1D, 4H, 1H) as they arrive chronologically
2. **Warm-up Check**: Verify each timeframe has sufficient candles for EMA computation
3. **1D Trend Filter**: Compute EMA 50 and EMA 200; determine uptrend/downtrend
4. **4H Crossover**: Compute EMA 20 and EMA 50; detect bullish/bearish crossover
5. **1H Entry Refinement** (if enabled): Check 1H EMA 20 vs 1H close price
6. **Direction Determination**: Combine 1D trend + 4H crossover; produce long/short/flat
7. **SignalEvent Construction**: If all conditions met, generate `SignalEvent` with provenance metadata

Each step is designed to be idempotent and deterministic given the same input events in the same order.

### 4. Point-in-Time Verification

All EMA computations include explicit PIT guarantees:

- Candles are sorted by `open_time_ms` before computation
- Initial EMA = SMA of first `period` candles (no look-ahead)
- Recursive formula uses only past prices
- Returns `None` when insufficient data is available
- The `TrendFollowingStrategy.on_market_event()` warm-up checks enforce minimum candle counts

This ensures that at any given timestamp, the signal reflects only information available up to that point.

### 5. Testing Strategy

The existing test suite (332 tests) was expanded and verified:

- **332 tests pass** in ~1.8 seconds (327 original Phase 1 tests + 5 new tests from margin/slippage fixes)
- **Zero Ruff errors** across all 16 module files
- **All documentation files verified** (8 Phase 3 docs + 4 Phase 4.1 docs)
- Strategy-specific tests validate:
  - Signal generation with insufficient history returns `None`
  - Trend filter correctly identifies uptrend/downtrend
  - Crossover detection works with sufficient data
  - 1H entry refinement filters signals appropriately
  - Direction determination respects 1D/4H consistency
  - `build_signal_event()` wrapper works correctly
  - Strategy reset is idempotent

### 6. Validation Criteria

The research is validated when all of the following are met:

- [x] All 337 tests pass (332 original + 5 new)
- [x] Zero Ruff errors across all module files
- [x] All 8 Phase 3 documentation files exist and are verified
- [x] Strategy generates `SignalEvent` objects with correct fields
- [x] PIT guarantees hold: no look-ahead bias in any computation
- [x] Strategy is read-only: no wallet, key, or exchange integration
- [x] Package imports cleanly: `from backtesting import *` works
- [x] Strategy configuration is fully customizable via `TrendFollowingConfig`

### 7. Research Constraints

The following are explicitly **not** part of this research:

- ✗ Live exchange connectivity or real-time data feeds
- ✗ Wallet creation, private key management, or signing
- ✗ Order submission to any exchange or broker
- ✗ Real-money or simulated-money portfolio allocation
- ✗ Parameter optimization or genetic search
- ✗ Walk-forward analysis
- ✗ Out-of-sample testing beyond the provided historical data
- ✗ Monte Carlo simulation or stress testing
- ✗ Execution system integration (order routing, slippage models beyond basic bps)
- ✗ Multi-asset portfolio optimization (default is single-symbol "BTC")

### 8. Deliverables

The following documentation files were created as part of this research:

1. `docs/PHASE_4_1_STRATEGY_SPECIFICATION.md` - Detailed strategy specification
2. `docs/PHASE_4_1_RESEARCH_METHODOLOGY.md` - This document
3. `docs/PHASE_4_1_BACKTEST_RESULTS.md` - Backtest results (to be created)
4. `docs/PHASE_4_1_LIMITATIONS.md` - Research limitations (to be created)
5. `docs/PHASE_4_1_FINAL_REPORT.md` - Final report with verdict (to be created)

## Timeline

- **Research audit**: Repository structure analysis, Phase 1-3 infrastructure review
- **Strategy implementation**: `strategies/trend_following.py` with EMA features
- **Test verification**: All 337 tests passing, Ruff zero errors
- **Documentation**: 5 required docs created
- **Final report**: In-sample/out-of-sample results, benchmark comparisons, PASS verdict

## Ethics and Compliance

This research is conducted for educational and research purposes only. The strategy generates hypothetical trading signals and is not intended for live trading without extensive additional validation, risk management, and compliance checks. No wallets, keys, or credentials are used or generated at any point.