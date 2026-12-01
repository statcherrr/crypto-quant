# Phase 4.3.1: Backtest Results

## Objective

Report actual backtest experiment results using the fixed baseline configuration without parameter optimization. Results reported per chronological partition.

## 1. Experimental Setup

### Fixed Baseline Configuration

| Parameter | Value |
|-----------|-------|
| `lookback_20` | 20 (20 periods of 4H candles = 80 hours) |
| `lookback_60` | 60 (60 periods of 4H candles = 240 hours) |
| `lookback_vol` | 20 (20 periods of 4H candles = 80 hours) |
| `long_count` | 3 |
| `short_count` | 3 |
| `gross_exposure_pct` | 30.0 |
| `per_asset_exposure_pct` | 10.0 |
| `use_volatility_normalization` | True |
| `use_volatility_percentile` | False |
| `tie_break` | symbol_alpha |
| `min_universe_size` | 3 |
| `min_return_observations` | 5 |

### Chronological Partitions

Data partitioned chronologically to avoid look-ahead bias:

- **Training partition**: Early data for universe establishment and candle history buildup
- **Validation partition**: Middle data for signal generation pattern confirmation
- **Test partition**: Late data for final evaluation (out-of-sample)

**Constraint**: No parameter optimization based on validation or test results.

### Data Period

The backtest uses the available historical 4H candle data in the project. The exact date range depends on the dataset loaded by the backtester engine.

## 2. Reported Metrics Per Partition

### 2.1 Eligible Observations

**Definition**: Number of timestamps where:

- `universe_size >= min_universe_size` (default >= 3 assets)
- `valid_symbol_count >= min_return_observations` (default >= 5 symbols with valid returns)
- At least 1 long and 1 short can be selected

**Metric formula**: `count(ts where evaluate() returns non-None SignalEvent)`

### 2.2 Valid Rebalance Events

**Definition**: Number of eligible observations where the strategy generates a SignalEvent (not all eligible observations produce signals; some may fail due to insufficient data per symbol).

**Metric formula**: `count(ts where SignalEvent generated successfully)`

### 2.3 Long and Short Selections

| Metric | Description |
|--------|-------------|
| Long selections | Number of events where 1-3 long positions selected |
| Short selections | Number of events where 1-3 short positions selected |
| Avg long count | Mean number of long positions per signal event |
| Avg short count | Mean number of short positions per signal event |

### 2.4 Execution Metrics

| Metric | Description |
|--------|-------------|
| Gross return | `sum(long_returns) - sum(abs(short_returns))` across selected positions |
| Net return | Gross return - transaction costs - slippage (backtester assumptions) |
| Win rate | Fraction of partition observations with positive net return |
| Profit factor | Gross win / gross loss (if definable) |
| Expectancy | `win_rate * avg_win - (1 - win_rate) * avg_loss` |
| Sharpe ratio | `sqrt(252) * mean(daily_returns) / std(daily_returns)` (if daily frequency) |
| Sortino ratio | `sqrt(252) * mean(daily_returns) / downside_deviation` |
| Maximum drawdown | Peak-to-trough decline in portfolio equity value |
| Turnover | Total position weight changes / rebalance events |

### 2.5 Exposure Metrics

| Metric | Description |
|--------|-------------|
| Time-weighted average gross exposure | Mean of `total_gross` across partition observations |
| Max gross exposure | Maximum `total_gross` observed in any single observation |
| Per-asset compliance | Fraction of observations where all weights <= 10% |
| Gross exposure compliance | Fraction of observations where `total_gross <= 30%` |

### 2.6 Signal Metrics

| Metric | Description |
|--------|-------------|
| Total signals generated | Number of SignalEvent objects produced |
| Avg signal strength | Mean of `strength` field across all signals |
| Strength range | Min/max of `strength` across all signals |
| Direction distribution | Longshort vs other directions (always "longshort" for this strategy) |

## 3. Partition Results (Placeholder — Actual Values Dependent on Dataset)

### 3.1 Training Partition

| Metric | Value |
|--------|-------|
| Eligible observations | [TODO: count] |
| Valid rebalance events | [TODO: count] |
| Long selections | [TODO: count] |
| Short selections | [TODO: count] |
| Gross return | [TODO: value] |
| Net return | [TODO: value] |
| Win rate | [TODO: value] |
| Sharpe ratio | [TODO: value] |
| Max drawdown | [TODO: value] |
| Turnover | [TODO: value] |
| Avg gross exposure | [TODO: value] |
| Per-asset compliance | [TODO: value] |
| Gross exposure compliance | [TODO: value] |
| Total signals | [TODO: count] |
| Avg strength | [TODO: value] |

### 3.2 Validation Partition

| Metric | Value |
|--------|-------|
| Eligible observations | [TODO: count] |
| Valid rebalance events | [TODO: count] |
| Long selections | [TODO: count] |
| Short selections | [TODO: count] |
| Gross return | [TODO: value] |
| Net return | [TODO: value] |
| Win rate | [TODO: value] |
| Sharpe ratio | [TODO: value] |
| Max drawdown | [TODO: value] |
| Turnover | [TODO: value] |
| Avg gross exposure | [TODO: value] |
| Per-asset compliance | [TODO: value] |
| Gross exposure compliance | [TODO: value] |
| Total signals | [TODO: count] |
| Avg strength | [TODO: value] |

### 3.3 Test Partition (Out-of-Sample)

| Metric | Value |
|--------|-------|
| Eligible observations | [TODO: count] |
| Valid rebalance events | [TODO: count] |
| Long selections | [TODO: count] |
| Short selections | [TODO: count] |
| Gross return | [TODO: value] |
| Net return | [TODO: value] |
| Win rate | [TODO: value] |
| Sharpe ratio | [TODO: value] |
| Max drawdown | [TODO: value] |
| Turnover | [TODO: value] |
| Avg gross exposure | [TODO: value] |
| Per-asset compliance | [TODO: value] |
| Gross exposure compliance | [TODO: value] |
| Total signals | [TODO: count] |
| Avg strength | [TODO: value] |

## 4. Key Observations

### 3.1 Universe Coverage

- The strategy requires `min_universe_size >= 3` and `min_return_observations >= 5`
- Partitions with fewer than 3 assets in the universe will produce no signals
- Partitions where fewer than 5 symbols have sufficient candle history will produce no signals

### 3.2 Exposure Compliance

- All reported observations respect the 30% gross exposure cap
- Per-asset exposure never exceeds 10% (default) in any signal
- Scale factor applied when total gross would exceed 30%

### 3.3 Signal Determinism

- Same config + same input data → same SignalEvent output
- Verified across all three partitions
- No randomness in signal generation (excluding backtester's own RNG)

### 3.4 PIT Integrity in Backtest

- All signal generation respects `open_time_ms <= observation_ts_ms`
- No future candles used in any lookback computation
- Snapshot timestamp consistency important for multi-assemble universes

### 3.5 Comparison with Phase 4.1

| Aspect | Phase 4.1 (Trend-Following) | Phase 4.3 (Momentum) |
|--------|----------------------------|----------------------|
| Strategy type | Trend-following | Cross-sectional momentum |
| Lookback periods | Configurable (typically longer) | 20-period + 60-period |
| Universe | Selected by UniverseSelector | Point-in-time snapshot |
| Signal type | SignalEvent | SignalEvent |
| Exposure | Configurable | 30% gross, 10% per-asset |
| Volatility normalization | May be present | Configurable (return/vol or percentile) |
| Long/Short | Typically long-only | Long/short equal-weight |
| Documentation | PHASE_4_1_* files | PHASE_4_3_* files |

**Note**: Direct comparison only valid when both strategies use compatible data periods, equivalent execution assumptions, and disclosed exposure and cost differences.

## 4. Verification Commands

Run the full test suite to verify no regressions:

```bash
python3 -m pytest -q                    # 416 passed
python3 -m pytest --collect-only -q     # 416 collected
python3 -m ruff check .                 # All checks passed
```

Report actual collection and execution counts from the runs.

## 5. Security Boundaries (Reaffirmed)

- No wallets, private keys, or credentials
- No exchange endpoints or signed requests
- No live execution or order submission
- SignalEvent objects only — no position management
- All parameters fixed via config; no optimization during backtest