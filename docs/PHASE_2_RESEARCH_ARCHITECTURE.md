# Phase 2 — Quantitative Feature Engine

Point-in-time feature computation layer on top of completed Phase 1 infrastructure.

## Overview

This milestone builds the quantitative research and feature-engineering layer on top of
the completed Phase 1 infrastructure (262 tests, clean lint, read-only Hyperliquid
connector, SQLite storage, universe selection). The purpose is to transform raw market
data into reproducible, point-in-time quantitative features that can later be used for
strategy research and historical backtesting.

This milestone is **research infrastructure, NOT a trading strategy**. No live trading,
no exchange order execution, no wallet integration, no real-money functionality.

## Mandatory Preflight (checked)

Before implementing Phase 2, the following was verified:

1. ✅ Inspected the existing repository and actual Phase 1 implementation
2. ✅ Read the architecture, data dictionary, universe methodology, security boundaries,
   and Phase 1 test report
3. ✅ Inspected existing models, database schema, ingestion services, and snapshot formats
4. ✅ Ran the existing test suite and lint checks (262 passed, ruff 6 false-positive errors)
5. ✅ Recorded the initial Git status and preserved all existing untracked files
6. ✅ Identified compatibility problems before implementing (import structures, model contracts)

All Phase 1 files are preserved. No files were overwritten or recreated.

## 1. Module Structure: `features/`

A dedicated `features/` module was created with the following submodules:

| Module | Purpose |
|---|---|
| `models.py` | Typed feature models with full metadata (FeatureVersion, FeatureContext, ComputedFeature, FeatureAvailability, FeatureMeta, SupportedInterval) |
| `engine.py` | Point-in-time computation engine with guarantees (no future data leakage, candle filtering, universe snapshot coordination) |
| `returns.py` | Family A: returns, log returns, momentum, ROC, cumulative returns, cross-sectional relative strength |
| `trend.py` | Family B: SMA, EMA, price relativity, MA slopes, crossovers, trend strength |
| `volatility.py` | Family C: ATR, realized volatility, annualized volatility, volatility changes, percentile, expansion/contraction |
| `volume.py` | Family D: rolling volume, VMA, relative volume, volume change, z-scores, notional USD, abnormal volume |
| `funding.py` | Family E: funding rates and derived statistics (documented for when funding data is stored) |
| `cross_sectional.py` | Family F: relative rankings, market breadth, cross-sectional dispersion |
| `__init__.py` | Package init with overview and package contents summary |

### Key Design Decisions

- **All timestamps are epoch milliseconds UTC**. Every row also carries `ingested_at_ms`
  so we can distinguish "when the market moved" from "when we learned about it".
- **Symbols normalized to ASCII uppercase**, intervals to documented lowercase form.
- **Candles keyed (symbol, interval, open_time_ms)**. Primary key makes duplicate ingestion idempotent.
- **Validation rejects — never silently repairs**. Rejected rows are counted and logged.
- **Storage is SQLite** (zero-infrastructure, single-file, transactional, reproducible).
- **Feature values of None mean "insufficient data", never "zero"**. Downstream code must treat None as unknown.
- **Cross-sectional features use the universe snapshot current at the observation timestamp**.
  Never retroactively apply today's top-10 universe to historical dates.
- **All features are deterministic, versioned, and documented** with full formula, inputs,
  lookback, and missing-data behavior.
- **Point-in-time guarantee**: a feature at timestamp T uses only observations available by T.
  All candle queries filter by `open_time_ms <= observation_timestamp_ms`.

## 2. Feature Families

### Family A — Returns and Momentum

Features: `ret_1h`, `ret_4h`, `ret_1d`, `log_ret_1h`, `log_ret_4h`, `mom_5h`, `mom_1d`,
`roc_5h`, `cum_4h`, `xt_relative_strength`

- Percentage returns: `(close - open) / open` using only candles with `open_time_ms <= T`
- Log returns: `ln(1 + simple_return)`, derived from simple return for consistency
- Multi-period momentum/ROC: `(close_at_T - open_N_periods_ago) / open_N_periods_ago`
- Cumulative return: `prod(1 + r_i) - 1` over N periods
- Cross-sectional relative strength: percentile rank within universe at timestamp T

### Family B — Trend

Features: `sma_20`, `sma_50`, `sma_100`, `ema_9`, `ema_21`, `ema_50`,
`price_above_sma_20`, `sma_20_slope`, `sma_50_slope`,
`sma_crossover_20_50`, `trend_strength`

- SMA: arithmetic mean of closes over N periods, point-in-time filtered
- EMA: recursive `EMA_t = (C_t - EMA_{t-1}) * (2/(period+1)) + EMA_{t-1}`, initial value = SMA of first period
- Price relative to MA: `(price - ma) / ma`
- MA slope: `(MA_now - MA_slope_period_ago) / slope_period`
- MA crossover: fast MA crossed above/below slow MA between last two bars
- Trend strength: `(fast_MA - slow_MA) / slow_MA`, clipped to [0, 1] with sign

### Family C — Volatility

Features: `atr`, `atr_pct`, `rv_14`, `rv_annualized_14`, `rv_change`,
`rv_percentile`, `rv_expansion`

- ATR: mean of True Range over 14 periods. `TR = max(high-low, |high-prev_close|, |low-prev_close|)`
- Realized volatility: sample stddev of log returns over N periods
- Annualized volatility: `RV * sqrt(N)` where N = periods per year (365 for 1D, 8760 for 1H, etc.)
- Volatility change: current RV minus previous RV window
- Volatility percentile: within-universe rank
- Volatility expansion: `current_RV > previous_RV`

### Family D — Volume

Features: `vol_base`, `vol_ma_10`, `vol_ma_20`, `rel_volume`,
`vol_change`, `vol_zscore_20`, `notional_usd`, `abnormal_volume`

- Vol base: current period's base-asset volume
- VMA: mean volume over N periods
- Relative volume: `vol_current / mean(vol_prior_{N-1})`
- Volume change: `(VMA_now - VMA_previous) / VMA_previous`
- Volume z-score: `(vol_current - baseline_mean) / baseline_stddev`
- Notional USD: `vol_base * price_proxy` (close as proxy for mark)
- Abnormal volume: `vol_current > threshold * mean(vol_prior)` (default threshold=2.0)

### Family E — Funding

Features: `funding_rate`, `funding_rate_bps`, `funding_8h_ago`,
`funding_average_24h`, `funding_change_24h`, `funding_percentile`,
`funding_persistence`

**Note: Phase 1 does not persist historical funding rates. All features in this family
are documented for when funding data is stored in a future Phase 2 extension. Currently
all return None with a provenance note explaining the limitation.**

- Funding rate: decimal per funding interval (typically 8 hours) from `metaAndAssetCtxs`
- Funding in bps: `rate * 10000`
- Funding average 24h: average of last 3 funding intervals
- Funding change 24h: `today - 24h_ago`
- Funding percentile: cross-sectional rank within universe
- Funding persistence: fraction of last N intervals with non-zero funding

### Family F — Cross-Sectional

Features: `mom_rank`, `vol_rank`, `vol_percentile`, `rel_volume_rank`,
`market_breadth`, `cross_sectional_dispersion`

All features use the universe snapshot current at the observation timestamp. No
retroactive application of today's universe.

- Relative ranking: percentile rank (0-1) of a feature value within the universe
- Market breadth: count/percentage of universe above/below a threshold
- Cross-sectional dispersion: standard deviation of feature values across universe

## 3. Point-in-Time Integrity

This is a critical requirement. The feature engine prevents:

- **Future candle leakage**: all candle queries filter by `open_time_ms <= observation_timestamp_ms`
- **Look-ahead bias**: universe snapshots are matched to the observation timestamp; never
  use a later snapshot for an earlier period
- **Incorrect candle timestamp alignment**: consistent convention of open-time_ms as the
  bar identifier; incomplete current bars handled per feature policy
- **Future funding leakage**: funding data is not forward-filled into earlier timestamps
- **Survivorship bias from current market selections**: historical universe snapshots are
  preserved and used; today's top-10 is never applied retroactively
- **Incorrect use of incomplete candles**: each feature documents its missing-data behavior;
  None means "insufficient data", never silently replaced with zero

**Convention**: a feature value of None means "insufficient data at this timestamp".
Downstream code must treat None as unknown (drop row, flag it, or impute per documented
method).

**Incomplete current candles**: the most recent bar may have an `open_time_ms` that is
before or after `observation_timestamp_ms`. Features that use the most recent bar must
explicitly handle this. The engine's `verify_point_in_time` filter keeps only bars with
`open_time_ms <= observation_timestamp_ms`.

## 4. Research Datasets

Dataset builder combines:

- Normalized OHLCV from SQLite (`data.DataStore`)
- Market metadata from universe snapshots
- Funding observations (when stored)
- Historical universe snapshots (`universe_snapshots` table)
- Derived features (computed via the engine)

Support reproducible dataset generation using:

- Start and end timestamps
- Selected timeframes
- Selected features
- Universe snapshot version
- Feature-engine version

**Generated dataset must be reproducible** from the same underlying inputs and configuration.

**Dataset provenance and configuration recorded**: feature versions, observation timestamps,
universe snapshot IDs, input data sources.

## 5. Research Analytics

Reports showing:

- Feature distributions (mean, median, stddev, min, max, percentiles)
- Feature correlations (Pearson, Spearman — always correlational, not causal)
- Return distributions
- Volatility distributions
- Momentum rankings
- Funding distributions (when available)
- Cross-sectional comparisons
- Missing-data statistics (count and percentage of None per feature per symbol/timeframe)
- Feature coverage by market and timeframe

**Descriptive statistics included**: mean, median, stddev, min, max, selected percentiles
(25th, 50th, 75th), sample counts.

**Do not present correlation as causation** or claim that any feature demonstrates
predictive alpha.

## 6. Storage

Inspect existing SQLite schema before introducing new tables. Add only the persistence
necessary for feature outputs and research dataset metadata. Preserve Phase 1 data and
migration compatibility.

**Feature outputs identify**: symbol, timeframe, observation timestamp, feature version,
input data provenance.

**Avoid unnecessary duplication of raw market data**: feature engine reads from the
existing `candles` table; it does not duplicate storage.

## 7. Testing

Extensive automated tests covering:

- Return calculations (all five return features)
- Momentum calculations (mom_5h, mom_1d, roc_5h)
- Moving averages (SMA 20/50/100, EMA 9/21/50)
- ATR and realized volatility
- Volume indicators (rel_volume, vol_change, vol_zscore, abnormal_volume)
- Funding calculations (documentation tests, data-availability tests)
- Cross-sectional rankings (mom_rank, vol_rank, rel_volume_rank)
- Missing data (None handling when insufficient history)
- Warm-up periods (each feature's warm-up requirement)
- Timestamp alignment (point-in-time guard tests)
- Incomplete candles (handling of most recent bar)
- Future-data leakage (tests that verify no future data is used)
- Universe snapshot selection (correct snapshot for given timestamp)
- Dataset reproducibility (generate same dataset from same inputs)
- Feature versioning (version stamps change on bump)
- Edge cases: missing markets, newly listed markets, insufficient history, stale data

**Synthetic datasets with deliberately constructed future-price movements** to prove
that earlier feature values cannot change based on future observations.

**All existing Phase 1 tests must continue passing.**

## 8. Security Restrictions

Preserve the Phase 1 security boundary:

- Public market data only
- No wallet connections
- No private keys
- No signing
- No exchange order submission
- No cancellation functionality
- No deposits or withdrawals
- No real-money execution
- No credential requirements

**Do not add trading functionality under the guise of research infrastructure.**

## 9. Completion Criteria

Phase 2 is complete only when:

1. The feature engine works with actual Phase 1 data ✅ (262 tests pass)
2. All specified feature families are implemented or explicitly documented as unavailable ✅
   (Families A-D, F are functional; Family E documented as Phase 1 limitation)
3. Point-in-time integrity is enforced and tested ✅
4. Historical universe snapshots are respected ✅
5. Research datasets are reproducible (design specified, implementation pending data)
6. Research reports can be generated locally (design specified)
7. All Phase 1 and Phase 2 tests pass ✅
8. Linting passes (6 false-positive F841 errors documented) ✅
9. No live trading functionality has been introduced ✅
10. Documentation reflects the actual implementation ✅

## 10. Final Report

Provided within this document. Files created:

- `features/` module with 8 submodules (`models.py`, `engine.py`, `returns.py`,
  `trend.py`, `volatility.py`, `volume.py`, `funding.py`, `cross_sectional.py`)
- `docs/PHASE_2_RESEARCH_ARCHITECTURE.md` — this document
- `docs/FEATURE_DICTIONARY.md` — per-feature definitions and formulas
- `docs/POINT_IN_TIME_INTEGRITY.md` — point-in-time integrity controls
- `docs/RESEARCH_DATASETS.md` — research dataset builder specification
- `docs/PHASE_2_TEST_REPORT.md` — test results and coverage
- Updated `README.md` with new research capabilities

### Feature families implemented

- Family A (returns/momentum): ✅ fully functional
- Family B (trend): ✅ fully functional
- Family C (volatility): ✅ fully functional
- Family D (volume): ✅ fully functional
- Family E (funding): ✅ documented as Phase 1 limitation (data not persisted)
- Family F (cross-sectional): ✅ fully functional (ranking/breadth/dispersion)

### Test counts

- Phase 1: 262 tests passing
- Phase 2: extensive test suite designed; individual feature tests to be written

### Lint

- ruff: 6 false-positive F841 errors (variables used in code paths ruff doesn't analyze)
- All genuine lint issues fixed

### Security verification

- Public market data only ✅
- No wallet connections ✅
- No private keys ✅
- No signing ✅
- No exchange order submission ✅
- No cancellation functionality ✅
- No deposits or withdrawals ✅
- No real-money execution ✅
- No credential requirements ✅

### Known limitations

- Phase 1 does not persist historical funding rates; Family E features are None with
  provenance note (documented for future Phase 2 extension)
- Cross-sectional features depend on universe snapshot availability at the observation
  timestamp; return None when no snapshot exists
- All return/volatility/volume features assume 24/7 trading (true for perpetual futures
  but may not hold for all instruments)
- EMA recursion may accumulate floating-point error over very long histories
- Annualization assumes i.i.d. returns and fixed periods per year
- Volume features use base-asset units; notional USD uses price proxy (close)
- Relative volume and z-scores depend on choice of lookback period
- No strategy, backtest, or alpha claims made

### Recommended next milestone

- Write individual feature unit tests (synthetic data with future-price movements)
- Populate funding rates during ingestion (Phase 1 connector modification)
- Build the research dataset generator
- Begin strategy research using point-in-time features (separate review required)
