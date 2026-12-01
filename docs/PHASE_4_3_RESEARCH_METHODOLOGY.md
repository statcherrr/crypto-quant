# Phase 4.3: Research Methodology

## 1. Research Objective

The objective of Phase 4.3 is to implement and initialise research validation
of a cross-sectional momentum strategy for the existing Hyperliquid quantitative
research platform. This represents a distinct research hypothesis from the
Phase 4.1 trend-following strategy.

**Important**: This is implementation and initial research validation, not
profitability claims. The strategy generates SignalEvent objects only; no
wallet connectivity, no private keys, no signed exchange requests, no live order
submission, no real-money execution.

## 2. Strategy Hypothesis

**Cross-sectional momentum ranks eligible assets against one another**.

The strategy should identify:
- **Relative winners**: assets with the strongest 20-period and 60-period
  historical returns within the point-in-time eligible universe
- **Relative losers**: assets with the weakest historical returns within the
  same universe
- **Assets with insufficient history**: symbols with fewer than 21 completed
  4H candles (for 20-period return) or 61 candles (for 60-period return) are
  excluded from momentum ranking
- **Assets with invalid or unreliable observations**: excluded by the
  UniverseSelector eligibility criteria (missing volume, missing OI, mark price
  deviation, etc.)

The initial strategy uses a **fixed, documented methodology** rather than
parameter optimization. All strategy parameters are configured via
`CrossSectionalMomentumConfig` with fixed default values; no optimization
during this phase.

## 3. Initial Strategy Specification

### 3.1 Universe Selection

- Use the point-in-time eligible universe at each observation timestamp
- Never use future universe snapshots
- Require sufficient historical observations for every candidate
- Exclude assets with invalid prices, incomplete candles, or insufficient
  history
- Explicitly handle universes that are too small to form diversified portfolios

### 3.2 Momentum Calculation

- Use completed 4H candles only
- Calculate 20-period historical return (primary momentum score)
- Calculate 60-period historical return when sufficient data exists (secondary)
- Document exact timestamp alignment and return formulas
- Do not use the current incomplete candle

### 3.3 Volatility Normalization

- Calculate historical realized volatility using completed observations
- Implement risk-adjusted momentum (return / volatility) when
  `use_volatility_normalization=True`
- Implement volatility percentile ranking when `use_volatility_percentile=True`
- Avoid division by zero and insufficient-history errors
- Record raw momentum and normalized scores separately

### 3.4 Ranking

- Rank eligible assets by normalized momentum (or raw return)
- Identify the strongest and weakest groups
- Use a deterministic tie-breaking rule (`symbol_alpha` default,
  `symbol_desc` alternative)
- Configure long and short portfolio sizes (`long_count`, `short_count`)
- Default to a small, symmetric number of long and short positions (3/3)
- Do not force trades when the universe does not meet minimum requirements

### 3.5 Portfolio Construction

- Use equal-weight positions as the initial baseline
- Apply a documented gross exposure limit (`gross_exposure_pct`, default: 30%)
- Enforce configurable per-asset exposure limits (`per_asset_exposure_pct`,
  default: 10%)
- Record target weights and actual weights separately
- Do not introduce leverage assumptions that the backtester cannot accurately
  model

### 3.6 Rebalancing

- Evaluate signals on completed 4H candles
- Use the existing next-bar-open execution convention
- Prevent repeated duplicate orders from identical signal evaluations
- Preserve deterministic event ordering

## 4. Point-in-Time Integrity

This is mandatory.

Every signal must use only information available at its observation timestamp.

Verify:
- **No future candles**: only candles with `open_time_ms <= observation_timestamp_ms`
- **No future universe snapshots**: the universe snapshot current at
  `observation_timestamp_ms` is the authoritative set
- **No future feature values**: all features (returns, volatility) computed from
  candles at or before the observation timestamp
- **No future ranking information**: ranking computed from data at observation
  timestamp, not today's universe applied retroactively
- **No incomplete candles**: current forming candle excluded; only completed
  4H candles used
- **No forward-filled missing momentum observations**: `None` returned when
  insufficient data; never forward-filled
- **No look-ahead in portfolio construction**: universe snapshot at `T` used
  only for assets in force at `T`

If a valid point-in-time universe snapshot does not exist, explicitly report
missing history. Do not substitute today's universe.

## 5. Signal and Audit Output

Each evaluation should record:

- **Observation timestamp**: `market_event.timestamp_ms`
- **Universe snapshot ID**: `snapshot_id` from the universe snapshot
- **Universe methodology version**: `hash_contract_version` from snapshot
- **Candidate symbols**: `selected_symbols` from the universe snapshot
- **Excluded symbols and reasons**: `excluded` from the universe snapshot
- **Raw momentum values**: 20-period and 60-period historical returns per
  symbol
- **Volatility values**: realized volatility per symbol (when computed)
- **Normalized scores**: risk-adjusted momentum or percentile per symbol
- **Cross-sectional ranks**: final rank within universe (1 = strongest)
- **Selected long positions**: symbols selected for long positions
- **Selected short positions**: symbols selected for short positions
- **Target portfolio weights**: equal-weight targets with exposure limits
- **Feature provenance**: strategy config, lookback periods, tie-breaking rule
- **Strategy configuration version**: `"cross_sectional_momentum_4.3"`

**Signals must be reproducible** from the same input dataset. Given the same
universe snapshot, candle histories, and configuration, the strategy produces
the same `SignalEvent` (deterministic ranking, tie-breaking, weight computation).

## 6. Backtesting Integration

### 6.1 Existing Infrastructure

Integrate the strategy with the existing event-driven backtester using:

- **Event models**: `SignalEvent` from `backtesting.events`
- **Portfolio accounting**: `Portfolio` class from `backtesting.portfolio`
- **Execution assumptions**: `ExecutionSimulator` from `backtesting.execution`
- **Fee model**: `FeeCalculator` from `backtesting.fees`
- **Slippage model**: `SlippageModel` from `backtesting.slippage`
- **Reporting infrastructure**: `BacktestEngine.final_report()` and
  `reporting.generate_report()`

### 6.2 What Not to Silently Introduce

- Do not silently introduce new execution assumptions
- Do not assume specific fee rates; use the configured fee calculator
- Do not assume specific slippage; use the configured slippage model
- Do not assume funding rates are available; retain explicit missing-data
  provenance

### 6.3 Required Reporting

Report the following:

- **Gross and net returns**: total portfolio return before and after fees
- **Trade count**: number of executed fills
- **Long and short performance**: P&L separated by direction
- **Turnover**: total weight rebalancing per rebalance event
- **Exposure**: average long/short exposure across the observation period
- **Win rate**: fraction of trades with positive P&L
- **Profit factor**: gross profit / gross loss
- **Expectancy**: expected value per trade
- **Sharpe and Sortino ratios**: risk-adjusted return metrics
- **Maximum drawdown**: peak-to-trough decline in portfolio equity
- **Transaction costs**: total fees + slippage per configured models
- **Funding treatment and provenance**: total funding paid/received, with
  explicit missing-data markers where historical funding is unavailable

### 6.4 Funding Treatment

- If historical funding is unavailable, retain explicit missing-data provenance:
  do not fabricate or forward-fill funding
- Funding is recorded in the backtester's `FundingAccount`
- The strategy does not compute or signal funding rates; this is handled by
  the backtester's funding account

## 7. Research Validation

### 7.1 Chronological Partitions

Use chronological train, validation, and test partitions:

- **Train**: earliest observations in the available dataset
- **Validation**: intermediate observations
- **Test**: latest observations in the available dataset

**Do not randomly shuffle observations**: temporal order must be preserved
to avoid look-ahead bias and survivorship bias.

### 7.2 Explicit Reporting

Report:

- **Available universe snapshot coverage**: number of snapshots in the
  history, date range, snapshot frequency (e.g., "63 snapshots from
  2023-01-01 to 2023-12-31, approximately weekly frequency")
- **Survivorship-bias limitations**: the universe snapshot at each timestamp is
  the authoritative set; retroactively applying later winners is explicitly
  prohibited; this is the primary mechanism for avoiding survivorship bias
- **Candle coverage**: number of 4H candles available per symbol per observation
  period; note periods where fewer than 61 candles are available (60-period
  momentum not computable)
- **Warm-up requirements**: minimum 61 completed 4H candles (60 returns + 1)
  for 60-period momentum; minimum 21 candles for 20-period momentum; the
  first signal occurs after the warm-up window
- **Number of eligible assets per observation**: `len(selected_symbols)` at
  each observation timestamp; document the range (min, max, median)
- **Number of valid rebalance events**: count of signal evaluations that
  produced a non-`None` SignalEvent; document how many observations had
  insufficient data
- **Number of signals and executed trades**: total SignalEvents generated vs
  fills realized; the ratio signals/fills depends on the execution model
- **Whether each partition has sufficient observations**: 
  - Train: sufficient for methodology validation (document candle coverage)
  - Validation: sufficient for methodology checks (no parameter optimization)
  - Test: sufficient for final validation or explicitly labeled as insufficient

### 7.3 Insufficient Coverage Labeling

If historical universe coverage is insufficient for unbiased testing:

- Document the date range and snapshot frequency
- Note the periods where `len(selected_symbols) < min_universe_size` (default: 3)
- Flag observations where candle coverage is insufficient for the lookback
  (fewer than 21 candles for 20-period return, fewer than 61 for 60-period)
- Explicitly label results as "insufficient coverage" when applicable
- Do **not** claim an edge from insufficient or survivorship-biased data

### 7.4 Comparative Analysis with Phase 4.1

Compare the new strategy with the existing Phase 4.1 trend-following baseline
where the comparison is methodologically valid:

| Comparison Axis | Phase 4.1 (Trend-Following) | Phase 4.3 (Cross-Sectional Momentum) |
|----------------|----------------------------|--------------------------------------|
| Strategy hypothesis | Trend identification via EMA crossover | Relative strength ranking within universe |
| Portfolio construction | Single-position directional (long/short/flat) | Symmetric long/short equal-weight |
| Universe | Single symbol (configurable via `universe_symbol`) | Full point-in-time eligible universe from `UniverseSelector` |
| Return formula | EMA relationship (fast vs slow) | Historical price return: (close_t - close_t-N) / close_t-N |
| Momentum lookback | Multi-timeframe (1D EMA 50/200, 4H EMA 20/50) | 20-period and 60-period of 4H completed candles only |
| Volatility normalization | Not included in base spec | Explicit: risk-adjusted (return/vol) or percentile rank |
| Exposure control | `max_exposure_pct` (default 50%) | `gross_exposure_pct` (default 30%) + `per_asset_exposure_pct` (default 10%) |
| Signal type | `long`/`short`/`flat` | `longshort` (symmetric long+short) |
| Candle timeframe | 1D, 4H, 1H (multi-timeframe) | 4H only; completed candles only; no current incomplete candle |
| Point-in-time guard | EMA computed from PIT-filtered candles | Return/volatility from PIT-filtered completed 4H candles only |
| Minimum data warm-up | Varies by EMA period (e.g., 200 for EMA 200) | 61 completed 4H candles for 60-period; 21 for 20-period |
| Comparative purpose | Baseline for trend identification | Distinct hypothesis: relative strength within universe |

**Do not modify the existing Phase 4.1 strategy**.

**Clearly distinguish**:
- Different strategy hypotheses (trend vs. relative strength)
- Different portfolio construction (single vs. long/short)
- Different exposure (50% max vs. 30% gross + 10% per-asset)
- Different data limitations (different candle timeframes, warm-up requirements)

**Avoid presenting incomparable results** as a direct performance contest.
Present results with explicit methodological distinctions.

## 8. Testing

### 8.1 Test Coverage

Add tests covering:

- **Momentum calculations**: `_compute_historical_return` with sufficient/
  insufficient candles; `_compute_realized_volatility` with various candle
  counts
- **Volatility normalization**: risk-adjusted return/volatility when vol != 0;
  fallback to raw return when vol is None or 0; volatility percentile ranking
- **Ranking determinism**: same inputs → same ranking; tie-breaking rules
  (`symbol_alpha` vs `symbol_desc`) produce different but deterministic
  outcomes
- **Long and short selection**: correct number of symbols selected per
  `long_count`/`short_count`; no overlap between long and short sets
- **Insufficient history**: `None` returned when candle data too sparse;
  symbols with `None` return excluded from ranking
- **Invalid prices**: markets with missing/non-positive markPx excluded by
  UniverseSelector; strategy handles `None` returns gracefully
- **Missing observations**: `None` returned when universe too small
  (`len(selected_symbols) < min_universe_size`); do not force trades
- **Ties and ranking stability**: same return values → same tie-breaking
  outcome; deterministic across runs
- **Portfolio weights**: equal weights computed correctly; per-asset cap
  applied; gross exposure cap applied; weights sum to gross exposure
- **Rebalancing**: deterministic signal generation from same inputs; same
  universe snapshot + same candle histories → same SignalEvent
- **Future candle rejection**: only candles with `open_time_ms <= Ts` used;
  current incomplete candle excluded
- **Future universe snapshot rejection**: only snapshots at or before
  observation timestamp used; no retroactive application of later universes
- **Missing snapshot behavior**: `None` returned when no universe snapshot
  available; do not substitute today's universe
- **Deterministic reproducibility**: same inputs → same SignalEvent (same
  ranking, same weights, same provenance)
- **Backtesting integration**: `SignalEvent` format completeness (all required
  fields present); provenance metadata includes config, lookbacks, tie-break
- **Cost accounting**: fee and slippage treatment recorded correctly in the
  backtester's final report; funding provenance explicit where missing

### 8.2 Test Commands

```bash
# Run dedicated strategy tests (when test file exists)
python3 -m pytest tests/test_cross_sectional_momentum.py -q

# Run full suite
python3 -m pytest -q

# Verify ruff clean
python3 -m ruff check .

# Collect tests
python3 -m pytest --collect-only -q
```

### 8.2 Phase 4.3 Verification Commands

```bash
# Run all tests
python3 -m pytest -q

# Verify ruff is clean
python3 -m ruff check .

# Collect test count
python3 -m pytest --collect-only -q
```

## 9. Documentation

Create the following 6 documentation files:

1. `docs/PHASE_4_3_STRATEGY_SPECIFICATION.md` — **Already created** above:
   detailed strategy specification (sections 1-11)

2. `docs/PHASE_4_3_RESEARCH_METHODOLOGY.md` — **This file**:
   research objective, hypothesis, methodology, validation approach

3. `docs/PHASE_4_3_POINT_IN_TIME_AUDIT.md` — **Coming next**:
   point-in-time integrity verification, candle filtering audit, universe
   snapshot audit, feature provenance audit, violation detection and handling

4. `docs/PHASE_4_3_BACKTEST_RESULTS.md` — **Coming next**:
   backtest execution results, partition performance, metric tables,
   comparative analysis with Phase 4.1, limitation summaries

5. `docs/PHASE_4_3_LIMITATIONS.md` — **Coming next**:
   explicit limitation catalog (data, methodological, computational)

6. `docs/PHASE_4_3_FINAL_REPORT.md` — **Coming next**:
   overall certification (PASS / PASS WITH LIMITATIONS / FAIL), summary of
   all work completed, boundaries respected, next steps

## 10. Strict Boundaries (Reiteration)

- Research and simulation only
- No live trading
- No real-money orders
- No wallets or private keys
- No credential storage
- No signed exchange requests
- No new exchange endpoints
- Do not change ALLOWED_INFO_TYPES
- Do not modify Phase 4.1 strategy logic
- Do not optimize parameters
- Do not fabricate historical data
- Do not claim profitability without valid evidence

Stop after implementation, validation, documentation, and certification.
Classify the result honestly as PASS, PASS WITH LIMITATIONS, or FAIL.

## 11. Summary

This research methodology document covers:

1. **Research objective**: cross-sectional momentum strategy validation
2. **Strategy hypothesis**: relative winners/losers within universe
3. **Initial specification**: universe, momentum, volatility, ranking, portfolio
4. **Point-in-time integrity**: mandatory guards (no future data, no look-ahead)
5. **Signal and audit output**: reproducible SignalEvent with full provenance
6. **Backtesting integration**: existing event-driven framework integration
7. **Research validation**: chronological partitions, explicit reporting,
   comparative analysis with Phase 4.1
8. **Testing**: comprehensive test coverage list and commands
9. **Documentation**: 6 required files with content summaries
10. **Strict boundaries**: research-only, no live trading, no real-money

**Overall approach**: implementation → validation → documentation → certification.
Honest classification after all work is complete.
