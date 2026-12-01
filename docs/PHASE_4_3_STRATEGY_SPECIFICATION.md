# Phase 4.3: Cross-Sectional Momentum Strategy Specification

## 1. Strategy Overview

The cross-sectional momentum strategy ranks eligible assets against one another
to identify relative winners and losers within the point-in-time eligible
universe. This is distinct from the Phase 4.1 trend-following strategy, which
uses multi-timeframe EMAs to determine directional bias.

**Hypothesis**: Assets with strong recent performance (relative winners) will
continue to outperform, while assets with weak recent performance (relative
losers) will underperform, within the same universe cohort.

**Key distinctions from Phase 4.1**:
- Phase 4.1: Multi-timeframe EMA crossover (1D/4H/1H), trend filter + signal
- Phase 4.3: Cross-sectional ranking within universe, momentum returns,
  volatility normalization, long/short portfolio construction
- Phase 4.1: Trend-following, single-symbol directional signals
- Phase 4.3: Relative strength within universe, symmetric long/short positions

## 2. Universe

### 2.1 Point-in-Time Eligible Universe

- **Use the point-in-time eligible universe** at each observation timestamp
- **Never use future universe snapshots**: the universe snapshot current at
  `observation_timestamp_ms` is the authoritative set of eligible assets
- **Require sufficient historical observations** for every candidate:
  - Minimum 60 periods of 4H candle data (240 hours = 10 days) for 60-period
    momentum lookback
  - Minimum 20 periods of 4H candle data (80 hours = ~3.3 days) for 20-period
    momentum lookback
- **Exclude assets with invalid prices**, incomplete candles, or insufficient
  history: mark price deviation > tolerance, missing dayNtlVlm, missing
  openInterest, non-positive markPx
- **Explicitly handle universes that are too small** to form diversified
  portfolios: if `len(selected_symbols) < min_universe_size` (default: 3),
  no signal is generated (return `None`)

### 2.2 Universe Snapshot Origin

The universe snapshot originates from `UniverseSelector.evaluate()` and is
persisted by `SnapshotStore.save()`. The snapshot carries:

- `selected_symbols`: assets that survived all eligibility filters
- `excluded`: assets that failed eligibility and their rejection reasons
- `selector_config`: the `SelectorConfig` used for selection
- `generated_at_ms`: observation timestamp
- `snapshot_id`: content hash (full-payload contract, Phase 4.2.3)
- `hash_contract_version: "1.0"`: marks new-format snapshot

The cross-sectional momentum strategy uses `selected_symbols` from the
universe snapshot as its universe. It does **not** re-compute eligibility;
it assumes the snapshot has already been filtered by the `UniverseSelector`
with all criteria applied.

## 3. Momentum

### 3.1 Historical Return Calculation

**Only completed 4H candles** are used. The current incomplete candle is
excluded.

**20-period historical return** (primary momentum score):

```
return_20 = (close_t - close_t-20) / close_t-20
```

where `close_t-20` is the close price 20 completed 4H candles ago, and
`close_t` is the close price at the current observation candle close.

**60-period historical return** (secondary momentum score), when sufficient
data exists (at least 61 completed 4H candles):

```
return_60 = (close_t - close_t-60) / close_t-60
```

### 3.2 Timestamp Alignment

- All candles used have `open_time_ms <= observation_timestamp_ms`
- No future candles: candles with `open_time_ms > observation_timestamp_ms`
  are excluded
- No current incomplete candle: the candle being formed at the observation
  timestamp is excluded
- The observation timestamp `ms` corresponds to the close of the most recent
  completed 4H candle

### 3.3 Return Formula

For a lookback period `N` (20 or 60) of completed 4H candles:

```
returns = [ln(close_i / close_{i-1}) for i in window_of_N+1_candles]
historical_return = sum of period returns OR
(close_{start} - close_{end}) / close_{end}
```

The strategy uses the simplified price-return formula:

```
historical_return = (close_at_end_of_lookback - close_at_start_of_lookback) / close_at_start_of_lookback
```

This is equivalent to the cumulative return over the lookback window.

### 3.4 Return Lookback Details

| Lookback | Periods of 4H candles | Wall clock time | Minimum candles needed |
|----------|----------------------|-----------------|----------------------|
| 20-period | 20 | ~33.3 hours (80 hours) | 21 candles (20 returns) |
| 60-period | 60 | ~100 hours (240 hours = 10 days) | 61 candles (60 returns) |

### 3.5 Insufficient History Handling

- If fewer than 21 candles are available for 20-period return → return `None`
- If fewer than 61 candles are available for 60-period return → secondary
  lookback is not computed; only 20-period return is used
- Symbols with `None` return are excluded from momentum ranking (assigned
  `None` score; they do not participate in long/short selection)
- The strategy does **not** forward-fill or substitute returns

## 4. Volatility Normalization

### 4.1 Historical Realized Volatility

**Calculation**: sample standard deviation of log returns over the lookback
period.

```
log_returns = [ln(close_t / close_{t-1}) for t in window]
realized_vol = stddev(log_returns, ddof=1)  # sample stddev
```

**Lookback**: `lookback_vol` periods of 4H candles (default: 20 periods = ~33.3 hours).

Only candles with `open_time_ms <= observation_timestamp_ms` are used.

### 4.2 Volatility Normalization Methods

Two methods are available, selectable via configuration:

**Method A: Risk-Adjusted Momentum (return / volatility)**

```
normalized_momentum = historical_return / realized_vol
```

Used when `use_volatility_normalization=True` and `use_volatility_percentile=False`.

- If `realized_vol == 0` or is `None`: use raw historical_return instead
- If `historical_return is None`: return `None`
- Result: higher values = stronger risk-adjusted momentum

**Method B: Volatility Percentile Ranking**

```
percentile = (number of universe members with lower realized_vol) / (universe_size - 1)
```

Used when `use_volatility_percentile=True`.

- Computed within the current universe snapshot
- Range: 0 (lowest volatility in universe) to 1 (highest volatility in universe)
- Higher percentile = higher volatility relative to universe peers
- Used for ranking; not a direct score division

### 4.3 Division-by-Zero and Insufficiency Handling

- `realized_vol == 0`: normalized momentum is undefined; fall back to raw
  historical return
- `realized_vol is None` (insufficient history): fall back to raw historical
  return
- Fewer than 2 return observations for volatility computation: `volatility =
  None`; fall back to raw historical return
- The strategy **never** fabricates or forward-fills volatility values

## 5. Ranking

### 5.1 Ranking by Historical Return

All symbols in the universe are ranked by their 20-period historical return:

- Higher return → stronger momentum → long candidate
- Lower return → weaker momentum → short candidate
- Ties (same return value) are broken by the tie-breaking rule

### 5.2 Tie-Breaking Rule

Configurable via `tie_break` parameter:

| Rule | Behavior |
|------|----------|
| `"symbol_alpha"` (default) | Alphabetical ascending (A → Z) within same return value |
| `"symbol_desc"` | Alphabetical descending (Z → A) within same return value |

**Implementation**: symbols are sorted primarily by return (descending for
long candidates), secondarily by name per the tie-breaking rule.

### 5.3 Long/Short Selection

- **Long candidates**: top `long_count` symbols by return (highest returns)
- **Short candidates**: bottom `short_count` symbols by return (lowest returns)
- **Default**: `long_count=3`, `short_count=3`
- **No overlap**: if a symbol appears in both long and short sets, it is
  removed from the short set (the symbol stays long-only). If removing the
  overlap reduces the short count below 1, the signal is `None` (do not
  force trades when universe requirements are not met).

### 5.4 Minimum Universe Size

If `len(selected_symbols) < min_universe_size` (default: 3), no signal is
generated. The strategy explicitly reports this condition and returns `None`.

### 5.5 Portfolio Construction

**Equal-weight positions**:

- Each long position: equal weight of total gross exposure divided by
  `len(long_symbols)`
- Each short position: equal weight of total gross exposure divided by
  `len(short_symbols)`
- **Per-asset exposure limit**: `per_asset_exposure_pct` (default: 10.0% of
  portfolio equity). If equal weight exceeds this cap, it is capped.
- **Gross exposure limit**: `gross_exposure_pct` (default: 30.0% of portfolio
  equity). Total gross exposure = sum of absolute long weights + sum of
  absolute short weights. If total gross exceeds the cap, weights are
  proportionally scaled down.

**Target weights vs actual weights**:

- **Target weights**: computed as described above; recorded in the
  `provenance` of the `SignalEvent`
- **Actual weights**: determined by the backtester's execution model; not
  computed by the strategy (the strategy records targets only)

**Do not introduce leverage assumptions** that the backtester cannot accurately
model. The strategy records target gross exposure as a percentage of equity;
the backtester's execution simulator determines whether this is feasible.

### 5.6 Rebalancing

- Signals are evaluated on **completed 4H candles only**
- Use the **existing next-bar-open execution convention**: signals generated
  at timestamp `T` are executed at the open of the next 4H bar after `T`
- **Prevent repeated duplicate orders** from identical signal evaluations:
  the duplicate detection in `SnapshotStore.save()` (content-addressed
  immutability) extends to signal evaluation; if the same universe snapshot
  and candle data produce the same signal, the write is a no-op
- **Preserve deterministic event ordering**: the sort criteria (return
  descending, symbol tie-breaking) ensure the same inputs always produce
  the same signal

## 6. Signal and Audit Output

Each strategy evaluation should record the following in the `SignalEvent`:

| Field | Description |
|-------|-------------|
| `observation_timestamp_ms` | `timestamp_ms` of the `MarketEvent` |
| `universe_snapshot_id` | `snapshot_id` from the universe snapshot |
| `universe_methodology_version` | `"1.0"` (hash_contract_version from snapshot) |
| `candidate_symbols` | All `selected_symbols` from the universe snapshot |
| `excluded_symbols` | `selected_symbols` excluded by UniverseSelector |
| `raw_momentum_20` | 20-period historical return per selected symbol |
| `raw_momentum_60` | 60-period historical return per selected symbol (when available) |
| `volatility_20h` | Realized volatility (20-period, 4H) per selected symbol |
| `normalized_score` | Risk-adjusted momentum or percentile per selected symbol |
| `cross_sectional_rank` | Final rank within universe (1 = strongest momentum) |
| `long_positions` | Symbols selected for long positions |
| `short_positions` | Symbols selected for short positions |
| `target_long_weights` | Equal-weight target per long position |
| `target_short_weights` | Equal-weight target per short position |
| `feature_provenance` | Strategy config, lookback periods, tie-breaking rule |
| `strategy_configuration_version` | `"cross_sectional_momentum_4.3"` |

**Reproducibility**: Signals must be reproducible from the same input dataset.
Given the same universe snapshot, candle histories, and configuration, the
strategy produces the same `SignalEvent` (deterministic ranking, tie-breaking,
weight computation).

## 7. Backtesting Integration

### 7.1 Event Models

The strategy generates `SignalEvent` objects, which the backtester engine
processes without automatically generating orders. Signal events are recorded
for audit purposes; order generation is a separate strategy layer.

### 7.2 Portfolio Accounting

- **SignalEvent** → recorded in engine state history
- **Order generation**: separate layer; the strategy does not submit orders
- **Portfolio equity update**: handled by the backtester's `Portfolio` class
- **Position management**: handled by the backtester's `PositionManager`

### 7.3 Fee Model

- The strategy does not assume any specific fee rate
- Fee treatment is configured through the backtester's `FeeCalculator`
- Funding treatment is configured through the backtester's `FundingAccount`
- If historical funding is unavailable, retain explicit missing-data provenance:
  do not fabricate or forward-fill funding

### 7.4 Reporting Infrastructure

The backtester reports the following metrics (via `BacktestEngine.final_report()`):

- **Gross and net returns**: total portfolio return before and after fees
- **Trade count**: number of executed fills
- **Long and short performance**: P&L separated by direction
- **Turnover**: total weight rebalancing per rebalance event
- **Exposure**: average long/short exposure across the observation period
- **Win rate**: fraction of trades with positive P&L
- **Profit factor**: gross profit / gross loss
- **Expectancy**: expected value per trade = (win_rate * avg_win) - (loss_rate * avg_loss)
- **Sharpe ratio**: `(mean_daily_return / std_daily_return) * sqrt(252)` (if daily
  data available)
- **Sortino ratio**: `(mean_return / downside_deviation) * sqrt(252)`
- **Maximum drawdown**: peak-to-trough decline in portfolio equity
- **Transaction costs**: total fees + slippage per the configured models
- **Funding treatment and provenance**: total funding paid/received, with explicit
  missing-data markers where historical funding is unavailable

### 7.5 Historical Funding

- If historical funding is unavailable, retain explicit missing-data provenance:
  do not fabricate or forward-fill funding
- Funding provenance is recorded in the `SignalEvent.provenance` and the
  backtester's `funding_paid`/`funding_received` fields
- The strategy does not compute or signal funding rates; this is handled by
  the backtester's funding account

## 8. Research Validation

### 8.1 Chronological Partitions

Use chronological train/validation/test partitions:

- **Train**: earliest observations (used for any parameter-free setup)
- **Validation**: intermediate observations (used for methodology checks,
  not parameter optimization)
- **Test**: latest observations (used for final validation)

**Do not randomly shuffle observations**: temporal order must be preserved.

### 8.2 Reporting Requirements

Explicitly report:

- **Available universe snapshot coverage**: number of snapshots in the history,
  date range, snapshot frequency
- **Survivorship-bias limitations**: the universe snapshot at each timestamp is
  the authoritative set; retroactively applying later winners is prohibited
- **Candle coverage**: number of 4H candles available per symbol per observation
  period
- **Warm-up requirements**: minimum 61 completed 4H candles (60 returns + 1)
  for 60-period momentum; minimum 21 candles for 20-period momentum
- **Number of eligible assets per observation**: `len(selected_symbols)` at each
  observation timestamp
- **Number of valid rebalance events**: count of signal evaluations that
  produced a non-`None` SignalEvent
- **Number of signals and executed trades**: total SignalEvents generated vs
  fills realized
- **Whether each partition has sufficient observations**: minimum 61 candles
  for 60-period lookback, minimum 21 for 20-period lookback

### 8.3 Insufficient Coverage Labeling

If historical universe coverage is insufficient for unbiased testing, label
the results accordingly:

- Document the date range and snapshot frequency
- Note the periods where `len(selected_symbols) < min_universe_size`
- Flag observations where candle coverage is insufficient for the lookback
- Do **not** claim an edge from insufficient or survivorship-biased data

### 8.4 Comparative Research with Phase 4.1

Compare the new strategy with the existing Phase 4.1 trend-following baseline:

| Aspect | Phase 4.1 (Trend-Following) | Phase 4.3 (Cross-Sectional Momentum) |
|--------|----------------------------|--------------------------------------|
| Hypothesis | Trend identification (EMAs) | Relative strength within universe |
| Portfolio | Single-position directional | Symmetric long/short |
| Universe | Single symbol (configurable) | Full point-in-time eligible universe |
| Return formula | EMA crossover signals | Historical returns (20/60 period) |
| Volatility | Not normalized in base spec | Explicit volatility normalization |
| Exposure | `max_exposure_pct` (50%) | `gross_exposure_pct` (30%) + `per_asset_exposure_pct` (10%) |
| Signal type | `long`/`short`/flat | `longshort` (symmetric) |
| Lookback | Multi-timeframe (1D/4H/1H) | 20/60 period of 4H candles only |

**Do not modify the existing Phase 4.1 strategy**.

**Clearly distinguish** different strategy hypotheses, portfolio construction,
exposure, and data limitations. Avoid presenting incomparable results as a
direct performance contest.

## 9. Testing

### 9.1 Test Coverage Requirements

Add tests covering:

- Momentum calculations: `_compute_historical_return` with sufficient/
  insufficient candles
- Volatility normalization: `_compute_realized_volatility` with various
  candle counts and configurations
- Ranking determinism: same inputs → same ranking (tie-breaking rules)
- Long and short selection: correct number of symbols selected per
  `long_count`/`short_count`
- Insufficient history: `None` returned when candle data is too sparse
- Invalid prices: markets with missing/non-positive markPx excluded
- Missing observations: `None` returned when universe too small or data
  insufficient
- Ties and ranking stability: same return values → same tie-breaking outcome
- Portfolio weights: equal weights, per-asset caps, gross exposure caps
- Rebalancing: deterministic signal generation from same inputs
- Future candle rejection: only candles with `open_time_ms <= Ts` used
- Future universe snapshot rejection: only snapshots at or before observation
  timestamp used
- Missing snapshot behavior: `None` returned when no snapshot available
- Deterministic reproducibility: same inputs → same SignalEvent
- Backtesting integration: `SignalEvent` format, provenance, field completeness
- Cost accounting: fee and slippage treatment recorded correctly

### 9.2 Test Commands

```bash
# Run dedicated strategy tests
python3 -m pytest tests/test_cross_sectional_momentum.py -q

# Run full suite
python3 -m pytest -q

# Verify ruff clean
python3 -m ruff check .

# Collect tests
python3 -m pytest --collect-only -q
```

## 10. Strict Boundaries

- **Research and simulation only**: no live trading
- **No real-money orders**: SignalEvents only; no order submission
- **No wallets or private keys**: never handled anywhere in the strategy
- **No credential storage**: API keys, secrets not required
- **No signed exchange requests**: all data mocked/mockable
- **No new exchange endpoints**: reuses existing Hyperliquid public API
- **Do not change ALLOWED_INFO_TYPES**: existing allowlist preserved
- **Do not modify Phase 4.1 strategy logic**: existing trend following unchanged
- **Do not optimize parameters**: all strategy parameters are fixed, documented
- **Do not fabricate historical data**: all candle data sourced from mock or
  recorded API responses
- **Do not claim profitability without valid evidence**: research validation
  only; no profitability claims without valid point-in-time evidence

## 11. Summary

The cross-sectional momentum strategy (Phase 4.3) implements:

1. **Universe**: point-in-time eligible assets from `UniverseSelector.evaluate()`
2. **Momentum**: 20-period and 60-period historical returns from completed
   4H candles only
3. **Volatility normalization**: risk-adjusted return/volatility or volatility
   percentile ranking (configurable)
4. **Ranking**: by return, with deterministic tie-breaking (`symbol_alpha`
   default, `symbol_desc` alternative)
5. **Portfolio construction**: equal-weight long/short with per-asset and
   gross exposure limits
6. **Signal output**: `SignalEvent` with full provenance metadata
7. **Point-in-time integrity**: only completed candles, only snapshots at or
   before observation timestamp
8. **Research validation**: chronological partitions, explicit limitations,
   comparative analysis with Phase 4.1

**Overall**: research-grade, READ-ONLY, no live trading, no real-money
execution, deterministic, auditable, point-in-time guaranteed.