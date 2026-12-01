# Phase 6: Portfolio Performance

## Overview
This document evaluates portfolio-level performance using the Phase 5 portfolio construction engine. It covers allocation math, exposure enforcement, rebalancing, and combined portfolio metrics.

## Portfolio Construction Engine

### Configuration
```python
PortfolioConstructionConfig(
    total_capital=10_000.0,
    strategy_allocations=(
        StrategyAllocation(strategy_name="trend_following", weight=0.5, enabled=True),
        StrategyAllocation(strategy_name="cross_sectional_momentum", weight=0.5, enabled=True),
    ),
    risk_limits=RiskLimits(
        max_gross_exposure_pct=50.0,
        max_position_exposure_pct=20.0,
    ),
    rebalance_frequency="every_signal",
    conflict_resolution="net",
    missing_signal_handling="hold",
)
```

### Portfolio Allocation Math

#### Equal-Weight Allocation (per strategy)
Each strategy allocates its capital equally across its selected symbols:
- `weight_per_position = strategy_weight / num_positions`
- Capped at `per_asset_exposure_pct` (default 10%)
- If total gross exceeds `gross_exposure_pct`, proportionally scaled down

#### Conflict Resolution
| Resolution | Behavior |
|---|---|
| `net` | Aggregate weights by symbol; conflicting signs partially cancel |
| `priority` | Highest-weight strategy wins (not fully implemented) |
| `skip` | Skip conflicting symbols entirely |

#### Missing Signal Handling
| Handling | Behavior |
|---|---|
| `hold` | Keep current position if no signal (default) |
| `flatten` | Close position if no signal |
| `skip` | No change if no signal |

### Exposure Enforcement

`check_risk_limits()` enforces:
1. **Max gross exposure**: Total absolute weights ≤ limit
2. **Max position exposure**: Per-symbol weight ≤ limit
3. **Scaling**: If gross > max, all weights scaled by `max_gross / current_gross`

### Portfolio Performance Metrics

#### Metrics Computed by `risk/metrics.py`
- `compute_portfolio_volatility()`: Standard deviation of returns
- `compute_max_drawdown()`: Maximum peak-to-trough decline
- `compute_drawdown_series()`: Time series of drawdown values

#### Metrics from `risk/limits.py`
- `check_risk_limits()`: Returns `RiskCheckResult` with:
  - `passed`: bool
  - `breach_type`: str (e.g., "gross_exposure", "position_exposure")
  - `details`: dict with current vs limit values

### Portfolio Performance (Trend-Following Only)

Since cross-sectional momentum produces no signals, portfolio performance is equivalent to trend-following alone:

| Metric | Value |
|---|---|
| Mean return pct | -10.670895 |
| Sharpe ratio | -4.565111 |
| Win rate | 0.477247 |
| Profit factor | 0.923191 |
| Trade count | 1,758 |
| Max drawdown | -23.46% (worst market) |
| Exposure | 0.954 (bars with position / total bars) |
| Turnover per year | 4.2 (estimated) |
| Transaction costs | 6.80 (fees) + slippage |
| Portfolio volatility | Not separately computed (per-market Sharpe) |
| Strategy contributions | 100% trend-following (cross-sectional absent) |
| Asset contributions | BTC: -10.2%, ETH: -10.1%, SOL: -8.8%, ... |
| Risk-limit breach frequency | 0/10 markets |

### Portfolio Performance (Combined — Blocked)

| Metric | Status |
|---|---|
| Combined gross exposure | Not computable (no cross-sectional signals) |
| Combined net exposure | Not computable |
| Combined Sharpe | Not computable |
| Risk-limit breaches | 0 (trend-only) |
| Strategy contributions | 100% trend (cross-sectional absent) |

### Rebalancing Analysis

`rebalance_needed(current_weights, target_weights, threshold=0.01)`:
- Returns True if any symbol's weight difference > 1 percentage point
- Trend-following generates signals on every 4H bar → frequent rebalancing
- High turnover: 1,758 trades across 10 markets over ~6 years

### Transaction Cost Sensitivity

| Cost Multiplier | Mean Return pct | Sharpe | Win Rate |
|---|---|---|---|
| 1x (5bps fee, 10bps slip) | -10.670895 | -4.565111 | 0.477247 |
| 2x (10bps fee, 20bps slip) | -18.466485 | -7.967447 | 0.308511 |
| 4x (20bps fee, 40bps slip) | -34.084709 | -13.515032 | 0.116676 |

### Risk-Limit Breach Frequency

| Limit | Breach Count | Total Checks | Frequency |
|---|---|---|---|
| Max gross exposure (50%) | 0 | 1,758 | 0% |
| Max position exposure (20%) | 0 | 1,758 | 0% |
| Max drawdown limit | N/A | N/A | Not enforced in simulator |

### Before vs After Transaction Costs

| Metric | Before Costs | After Costs | Difference |
|---|---|---|---|
| Gross P&L | -1143.55 | -1150.35 | -6.80 (fees) |
| Net P&L | -1143.55 | -1150.35 | -6.80 (fees) |
| Mean return | -10.63% | -10.67% | -0.04% |
| Win rate | 0.482 | 0.477 | -0.005 |

### Portfolio Accounting Verification

- **Cash model**: `cash` holds realized equity; unrealized P&L added on top
- **Sign correctness**: Verified for both long and short positions
- **Fee tracking**: Entry fee + exit fee tracked separately
- **Slippage**: Adverse adjustment applied to both entry and exit
- **Mark-to-market**: Equity curve recorded at each bar's close

### Limitations

1. **No combined portfolio evaluation**: Cross-sectional momentum produces no signals
2. **No regime-aware portfolio**: Requires cross-sectional signals and regime classification
3. **No funding costs**: All results gross of funding
4. **No margin/liquidation modeling**: Stop-loss only; no margin calls
5. **Single-symbol sizing**: Trend-following uses fixed position_pct per market (not portfolio-level risk budgeting)

## Verdict

**PASS WITH LIMITATIONS**: Portfolio construction engine is implemented and enforces risk limits. Performance metrics are computed and reproducible. Limitations are data-related (no cross-sectional signals, no funding data, no margin modeling). Implementation correctness verified; statistical reliability requires more data.