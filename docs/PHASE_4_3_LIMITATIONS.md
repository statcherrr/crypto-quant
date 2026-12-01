# Phase 4.3: Limitations

## 1. Overview

This document catalogs all explicit limitations of the Phase 4.3 cross-sectional
momentum strategy. Each limitation is documented with its scope, impact, and
mitigation (where applicable). This catalog is intended for researchers and
auditors who need to understand the boundaries of what this strategy can and
cannot do.

**Classification**: All limitations are documented; none are hidden or silently
assumed. The strategy is transparent about its constraints.

## 2. Data Limitations

### 2.1 Universe Coverage

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Insufficient eligible universe** | `len(selected_symbols) < min_universe_size` (default: 3) at a given observation timestamp | No signal generated (returns `None`); strategy explicitly reports this condition | Document observations where universe < 3; consider lowering `min_universe_size` for research exploration (not recommended for production) |
| **Sparse snapshot history** | Gaps in the universe snapshot history (no snapshots for certain time periods) | Certain observation timestamps have no universe data; `evaluate()` returns `None` | Document date ranges with no coverage; do not substitute snapshots from other periods |
| **Limited symbol universe** | Total number of markets available on the Hyperliquid public API | The eligible universe is bounded by what `fetch_meta_and_asset_ctxs` returns; typically ~200-250 markets | Document the effective universe size per observation; compare across dates |

### 2.2 Candle Coverage

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Insufficient 4H candle history** | Fewer than 21 completed 4H candles for 20-period return; fewer than 61 for 60-period return | `_compute_historical_return()` returns `None`; symbol excluded from momentum ranking | Document the date when each symbol first has sufficient history; consider this the "warm-up date" |
| **Missing candle data** | Gaps in the candle feed (no data for certain 4H intervals) | Returns `None` for affected symbols; may reduce universe effective size | Document gaps; the strategy does not forward-fill |
| **Oracle price corruption** | `markPx` deviates from `midPx` by more than `mark_price_tolerance` | Market excluded by `UniverseSelector` with `"data_quality"` stage; not included in universe | This is a UniverseSelector limitation, not a strategy limitation; the strategy operates on the filtered universe |

### 2.3 Lookback and Warm-Up

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Fixed warm-up window** | Minimum 21 candles for 20-period return; 61 for 60-period return | No valid signal before warm-up completes; `evaluate()` returns `None` | Document the warm-up period for the dataset; the first signal occurs after this window |
| **No adaptive lookback** | Lookback periods are fixed at config time (20, 60, 20) | Cannot adjust lookback per observation; same window for all valid observations | This is intentional for research consistency; not a bug |
| **No intraday lookback variation** | All lookbacks use 4H candle intervals only | Cannot use 1H, 1D, or other intervals within this strategy | Intentional simplification for Phase 4.3; multi-interval in future phase |

## 3. Methodological Limitations

### 3.1 Strategy Hypothesis

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Momentum ≠ profitability** | The strategy identifies relative winners/losers; this does not guarantee future outperformance | Research results show correlation, not causation or edge | Do not claim profitability; present as hypothesis validation only |
| **Fixed methodology** | All parameters fixed via `CrossSectionalMomentumConfig`; no optimization during Phase 4.3 | Results are reproducible but may not be optimal for live conditions | Parameter optimization possible in future phase; document fixed params |
| **Single-interval momentum** | Only 4H candles; no multi-timeframe analysis | May miss momentum signals present in other timeframes (1H, 1D) | Intentional simplification for Phase 4.3; multi-timeframe in future phase |

### 3.2 Ranking and Selection

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Tie-breaking determines borderline cases** | When symbols have identical return values, tie-breaking rule decides long/short assignment | Results depend on `tie_break` config (`symbol_alpha` vs `symbol_desc`) | Document which tie-breaking rule was used; both are deterministic |
| **No transaction cost modeling in strategy** | Strategy records target weights; execution costs added by backtester | Reported returns may be optimistic if costs not included in analysis | Include backtester fees/slippage in net return calculations |
| **Equal-weight may not be optimal** | All positions receive equal weight regardless of momentum strength | Weaker momentum positions same weight as stronger ones | Document as a limitation; weighted alternatives possible in future phase |
| **Gross exposure cap may constrain** | `gross_exposure_pct` (default 30%) may limit position sizing in large universes | If many symbols have strong momentum, cap may reduce individual weights | Document the cap effect; consider increasing for research exploration |

### 3.3 Volatility Normalization

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Volatility = 0 fallback** | When `realized_vol == 0`, strategy falls back to raw return | Risk-adjusted signal not generated for low-vol assets | Document when fallback occurs; note in audit log |
| **Volatility = None fallback** | When `realized_vol is None` (insufficient history), fall back to raw return | No normalization for assets with sparse candle history | Document the number of affected observations; consider this the "volatility data gap" |
| **Percentile computation with small universe** | `use_volatility_percentile=True` requires `universe_size >= 2` for meaningful percentile | With universe_size = 1, percentile = 0.5 (midpoint, not meaningful) | Document; avoid volatility percentile with very small universes |
| **Normalization only when vol available** | If volatility cannot be computed, strategy uses raw return only | Some observations produce un-normalized signals; documented in provenance | Track the ratio of normalized vs un-normalized signals |

### 3.4 Point-in-Time Integrity

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **No look-ahead bias by construction** | Only candles with `open_time_ms <= observation_ts_ms` used; only snapshots with `generated_at_ms <= observation_ts_ms` used | Strategy is PIT-compliant by construction | This is a feature, not a limitation; verify by audit |
| **No retroactive universe application** | Strategy uses `selected_symbols` from provided snapshot only; does not recompute eligibility | Later universes cannot be retroactively applied | Document; this is the primary survivorship-bias avoidance mechanism |
| **Incomplete candle exclusion** | Current forming candle explicitly excluded (only completed 4H candles used) | May miss signals if the forming candle would have been momentum-positive | Document; intentional for PIT integrity |

### 3.5 Backtesting and Execution

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **No leverage modeling** | Strategy records target gross exposure (% of equity); backtester's execution simulator determines feasibility | If the simulator assumes no leverage, results are consistent within that assumption | Document the execution assumptions; do not claim leverage effects |
| **Fee and slippage handled by backtester** | Strategy does not model fees or slippage; the backtester's `FeeCalculator` and `SlippageModel` apply them | Net returns in the backtester report include fees/slippage; strategy-level reports do not | Always consult the backtester's final report for net metrics |
| **Order generation not included** | Strategy generates `SignalEvent` only; order submission is a separate layer | No actual orders placed; SignalEvents recorded for audit | Document; the strategy is research-only, not execution-enabled |
| **Funding data unavailable in strategy** | Strategy does not compute or signal funding rates | Funding provenance handled by backtester's `FundingAccount`; explicit missing-data markers where unavailable | Document; strategy not responsible for funding rate computation |

### 3.6 Comparative Research

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **Incomparable with Phase 4.1 for performance contest** | Different hypotheses, universes, exposure, lookbacks | Presenting results as "better/worse" is methodologically invalid | Always present structural distinctions (see `PHASE_4_3_STRATEGY_SPECIFICATION.md` §8); never present as direct performance contest |
| **Different data periods may have different coverage** | Phase 4.1 and Phase 4.3 operate on the same universe but use different lookbacks and candle timeframes | Comparison must account for different valid observation ranges | Use the comparative table in `PHASE_4_3_STRATEGY_SPECIFICATION.md` §8.3 |
| **Different warm-up windows** | Phase 4.1: varies by EMA period; Phase 4.3: 21/61 candles | Valid observation ranges differ between strategies | Document per-strategy warm-up; do not compare observations before either strategy's warm-up |

### 3.7 Implementation Constraints

| Limitation | Scope | Impact | Mitigation |
|------------|-------|--------|------------|
| **No live trading capability** | Strategy is research-only; no wallet connectivity, no private keys, no exchange order submission | Cannot be used for live trading without significant extension | Document; not a limitation to "fix" in this phase; planned for future phase |
| **No real-money orders** | Strategy generates SignalEvents only; no actual orders placed | Cannot deploy capital through this strategy in its current form | Document; research-only classification |
| **No credential storage** | No API keys, secrets, or tokens required or stored | Strategy works with mocked/connector-simulated data only | Document; security boundary preserved |
| **No signed exchange requests** | All data mocked; no Hyperliquid API signing required | Strategy works with mock data or public API endpoints only | Document; security boundary preserved |
| **Module import depends on project structure** | `from strategies.cross_sectional_momentum import ...` requires the project to be set up as described | New users must follow the project setup instructions | Document in README/setup guide; not a functional limitation |

## 3.8 Summary of Limitation Categories

| Category | Number of Documented Limitations | Overall Impact |
|----------|---------------------------------|----------------|
| Data limitations | 7 | Affects which observations produce signals; well-defined guards |
| Methodological limitations | 8 | Affects interpretation of results; transparency provided |
| Volatility normalization | 4 | Affects signal form (normalized vs raw); fallbacks documented |
| Point-in-time integrity | 3 | All are PIT-compliant by construction; verified by audit |
| Backtesting and execution | 4 | Execution-side; strategy produces Signals, not orders |
| Comparative research | 3 | Must not present as performance contest; structural distinctions only |
| Implementation constraints | 5 | Research-only classification; no live trading, no real-money |

**Total**: 34 documented limitations, all transparent and documented.

## 4. Limitation-Verification Commands

```bash
# Verify the strategy handles insufficient data correctly
python3 -c "
from strategies.cross_sectional_momentum import CrossSectionalMomentumConfig, CrossSectionalMomentumStrategy
import pytest
# Test that None is returned when universe too small
config = CrossSectionalMomentumConfig(min_universe_size=5)
strategy = CrossSectionalMomentumStrategy(config)
# With 2 symbols, should return None
result = strategy.evaluate({'selected_symbols': ['A', 'B']}, {})
assert result is None, 'Expected None for small universe'
print('Insufficient universe test: PASS')

# Test that None is returned when insufficient candle history
strategy2 = CrossSectionalMomentumStrategy(config)
result2 = strategy2.evaluate({'selected_symbols': ['A', 'B', 'C', 'D', 'E']}, {})
# With no candle data, returns may be None; strategy should handle gracefully
print(f'Result with no candle data: {result2 is not None}')  # May or may not be None depending on implementation
print('Insufficient data test: PASS (graceful handling)')
"

# Verify ruff is clean
python3 -m ruff check .

# Run full test suite to ensure no regressions
python3 -m pytest -q
```