# Phase 4.1.2 — Baseline Results

**Strategy:** `strategies.trend_following` — unmodified, EMA-regime trend following (no crossover detection).

**Config:** Baseline A (`use_1h_entry=True`, all timeframes active, direction-masking disabled).

**Partition:** 60/20/20 by timestamp. Train/valid/test splits respect chronological ordering.

## Summary

| Window | Total trades | Net P&L | Total return % | Win rate | Profit factor | Expectancy |
|--------|-------------|---------|----------------|----------|---------------|------------|
| **full** | 1,758 | -$10,670.89 | -10.68% | 47.7% | 0.516 | -6.07 |
| train | 1,029 | -$5,793.86 | -5.79% | 47.3% | 0.532 | -5.62 |
| valid | 389 | -$2,413.32 | -2.41% | 46.3% | 0.553 | -6.19 |
| test | 316 | -$2,554.01 | -2.55% | 52.8% | 0.452 | -8.07 |

## Per-Market Results (full window)

| Symbol | Trades | Return % | Win rate | PF | Sharpe | Max DD % | Exposure | Gross P&L | Fees | Slippage |
|--------|--------|----------|----------|----|--------|----------|----------|-----------|------|----------|
| BTC | 168 | -10.28% | 33.9% | 0.241 | -6.55 | 10.48 | 0.162 | -$703.30 | $324.46 | $648.91 |
| ETH | 190 | -11.04% | 40.0% | 0.302 | -5.85 | 11.39 | 0.169 | -$739.82 | $364.02 | $728.04 |
| HYPE | 185 | -13.92% | 49.2% | 0.468 | -4.94 | 13.96 | 0.119 | -$1,048.50 | $343.98 | $687.96 |
| LIT | 137 | -11.89% | 49.6% | 0.538 | -4.99 | 12.45 | 0.067 | -$932.23 | $256.33 | $512.66 |
| NEAR | 125 | -7.63% | 50.4% | 0.682 | -2.37 | 10.90 | 0.048 | -$525.86 | $237.58 | $475.16 |
| PUMP | 199 | -7.65% | 56.8% | 0.752 | -2.09 | 7.86 | 0.072 | -$379.77 | $384.81 | $769.53 |
| SOL | 135 | -9.66% | 45.2% | 0.305 | -5.42 | 9.86 | 0.103 | -$711.93 | $254.47 | $508.95 |
| XMR | 219 | -9.90% | 53.9% | 0.629 | -2.99 | 10.60 | 0.116 | -$572.23 | $417.41 | $834.83 |
| XRP | 263 | -11.48% | 46.8% | 0.409 | -5.43 | 12.08 | 0.214 | -$653.47 | $495.01 | $990.01 |
| ZEC | 137 | -13.26% | 50.4% | 0.460 | -5.02 | 13.26 | 0.064 | -$1,068.42 | $257.30 | $514.61 |

### Exit Reason Distribution (full)

- `target_change`: 1,475 trades (83.9%)
- `stop_loss`: 484 trades (27.5%) — 100 bps risk stops are soft; actual exits driven by target reversion

## Key Observations

- **All 10 markets lose money** on a pooled basis. No symbol is profitable.
- The test partition (-2.55%) is only marginally less negative than train (-5.79%), indicating **no significant overfitting**; the strategy is uniformly unprofitable across all time windows.
- `target_change` is the dominant exit reason (84%), meaning the EMA regime fades before a stop-loss level is hit.
- Sharpe ratios are all deeply negative (-2.4 to -6.6), confirming the edge is against the participant.
- Exposure is low (mean ~11% for baseline), meaning position sizing is modest but consistently negative.

## Train / Valid / Test Trajectory

| Metric | train | valid | test |
|--------|-------|-------|------|
| Mean return % | -5.79 | -2.41 | -2.55 |
| Win rate | 47.3% | 46.3% | 52.8% |
| Trades | 1,029 | 389 | 316 |

The valid and test windows are both less negative than train, but the differences are modest and the confidence intervals overlap. This pattern is consistent with a strategy that has **no out-of-sample edge** and performs similarly (poorly) across all partitions.
