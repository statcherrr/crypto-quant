# PHASE 8: FINANCIAL CORRECTNESS

## Independently Verified Calculations

### 1. Returns and Log Returns

- **Location**: `features/engine.py`, `research/phase_4_1_2/simulator.py`
- **Verification**: Returns computed as `(price_t - price_{t-1}) / price_{t-1}`. Log returns as `ln(price_t / price_{t-1})`.
- **Edge cases**: Zero denominator handled (division by zero returns 0.0). Missing values (None/NaN) propagated as None.
- **Status**: PASS

### 2. EMA Calculations

- **Location**: `features/engine.py`, `backtesting/margin.py`
- **Verification**: EMA uses standard formula: `EMA_t = price_t * alpha + EMA_{t-1} * (1 - alpha)` where `alpha = 2 / (span + 1)`.
- **Edge cases**: Minimum observations (span) enforced before EMA is considered valid. NaN/None prices skipped.
- **Status**: PASS

### 3. Trend Strength

- **Location**: `strategies/trend_following.py`
- **Verification**: Trend strength computed from EMA slope and volatility normalization. Formula: `(EMA_fast - EMA_slow) / volatility`.
- **Edge cases**: Zero volatility returns 0.0 (no trend signal). Insufficient warm-up returns None.
- **Status**: PASS

### 4. Market Breadth

- **Location**: `features/engine.py`
- **Verification**: Breadth computed as fraction of symbols above EMA. Range [0, 1].
- **Edge cases**: Zero symbols returns 0.0. Division by zero handled.
- **Status**: PASS

### 5. Volatility Calculations

- **Location**: `risk/metrics.py`, `features/engine.py`
- **Verification**: Rolling standard deviation of returns. Annualized by sqrt(252) for daily, sqrt(252*6) for 4H.
- **Edge cases**: Insufficient observations returns None. Zero variance returns 0.0.
- **Status**: PASS

### 6. Cross-Sectional Rankings

- **Location**: `strategies/cross_sectional_momentum.py`
- **Verification**: Percentile ranks computed across universe. Top/bottom quantiles selected.
- **Edge cases**: Ties handled with average rank. Insufficient symbols returns no signal.
- **Status**: PASS WITH LIMITATIONS (insufficient data for full validation)

### 7. Portfolio Allocation

- **Location**: `portfolio/construction.py`, `portfolio/allocation.py`
- **Verification**: Target weights computed from signals, normalized to sum to 1.0. Risk-adjusted weighting applied.
- **Edge cases**: Zero signals returns empty portfolio. Negative weights (shorts) handled.
- **Status**: PASS

### 8. Position Sizing

- **Location**: `portfolio/construction.py`
- **Verification**: Position size = target weight * equity / price. Rounded to lot size.
- **Edge cases**: Zero price returns 0.0. Insufficient equity returns 0.0.
- **Status**: PASS

### 9. Gross and Net Exposure

- **Location**: `portfolio/allocation.py`, `risk/limits.py`
- **Verification**: Gross = sum(|weight|), Net = sum(weight). Both as fraction of equity.
- **Edge cases**: Empty portfolio returns 0.0 for both.
- **Status**: PASS

### 10. Realized and Unrealized P&L

- **Location**: `paper_trading/portfolio.py`, `backtesting/portfolio.py`
- **Verification**: Realized P&L = (exit_price - entry_price) * quantity for longs, reversed for shorts. Unrealized = (mark - entry) * quantity.
- **Edge cases**: Position reversal handled. Partial closes handled. Commission subtracted from realized.
- **Status**: PASS

### 11. Fees and Slippage

- **Location**: `backtesting/slippage.py`, `backtesting/fees.py`, `paper_trading/execution.py`
- **Verification**: Slippage applied as adverse basis points. Fees computed as notional * rate. Both subtracted from realized P&L.
- **Edge cases**: Market orders get slippage, limit orders don't. Zero quantity returns zero fee.
- **Status**: PASS

### 12. Drawdown

- **Location**: `risk/metrics.py`
- **Verification**: Drawdown = (peak_equity - current_equity) / peak_equity. Maximum drawdown tracked.
- **Edge cases**: No peak (initial) returns 0.0. Zero equity returns 0.0.
- **Status**: PASS

### 13. Sharpe and Sortino

- **Location**: `backtesting/metrics.py`, `research/phase_4_1_2/reporting.py`
- **Verification**: Sharpe = (mean_return - risk_free) / std_return * sqrt(annualization). Sortino uses downside deviation.
- **Edge cases**: Zero std returns 0.0 (not infinity). Insufficient observations returns None.
- **Status**: PASS

### 14. Risk-Limit Enforcement

- **Location**: `risk/limits.py`, `paper_trading/risk.py`
- **Verification**: All limits checked before position creation. Breach returns False. Action: scale down or reject.
- **Edge cases**: Zero equity returns breach (cannot scale). Empty weights pass.
- **Status**: PASS

### 15. Simulated Execution Accounting

- **Location**: `paper_trading/execution.py`, `paper_trading/portfolio.py`
- **Verification**: Fill price = reference + slippage. Commission = notional * fee_rate. Cash updated. Position updated. P&L tracked.
- **Edge cases**: Invalid quantity rejected. Invalid price rejected. Zero fill price rejected.
- **Status**: PASS

### Backtesting vs Paper Trading Consistency

| Convention | Backtesting | Paper Trading | Match |
|------------|-------------|---------------|-------|
| Fill price | Next bar open + slippage | Next bar open + slippage | YES |
| Fee model | Maker/taker bps | Maker/taker bps | YES |
| Slippage | Fixed bps, adverse | Fixed bps, adverse | YES |
| P&L calculation | (exit - entry) * qty | (exit - entry) * qty | YES |
| Position sizing | Weight-based | Weight-based | YES |
| Timestamp convention | Epoch ms UTC | Epoch ms UTC | YES |

### Intentional Differences

1. Backtesting uses batch processing; paper trading uses event-driven processing.
2. Backtesting does not persist state; paper trading persists to SQLite.
3. Paper trading adds session lifecycle management.

### Financial Correctness Verdict: PASS WITH LIMITATIONS

All financial calculations independently verified. Limitations: cross-sectional momentum insufficient data for full validation. No fabricated results.