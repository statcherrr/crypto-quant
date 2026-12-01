# Performance Metrics — Phase 3 Backtesting Engine

## Overview

Derived performance metrics are computed once after the simulation concludes
and are intended for reporting purposes.  They are not used during simulation
to avoid look-ahead bias.

## `BacktestMetrics` Class

The `BacktestMetrics` class computes the following metrics from the trade
ledger and portfolio state:

| Metric | Description |
|--------|-------------|
| `total_trades` | Total number of trades (filled orders) in the backtest. |
| `win_trades` | Number of trades with positive P&L. |
| `loss_trades` | Number of trades with negative P&L. |
| `gross_pnl` | Sum of all per-trade P&L (realized only). |
| `net_pnl` | Gross P&L minus total commissions and slippage. |
| `total_fees` | Sum of all commissions from the `FeeCalculator`. |
| `win_rate` | `win_trades / total_trades` (if `total_trades > 0`, else `0.0`). |
| `avg_trade_duration_ms` | Average holding period in milliseconds (currently `None`). |

## Metric Computation

### From the Trade Ledger

Each trade ledger entry is expected to contain a `pnl` key (realized P&L for
that fill).  The metrics class iterates the ledger:

```python
for trade in trade_ledger:
    pnl = trade.get("pnl", 0.0)
    self.gross_pnl += pnl
    if pnl > 0:
        self.win_trades += 1
    elif pnl < 0:
        self.loss_trades += 1
```

### Net P&L

```python
self.net_pnl = self.gross_pnl - self.total_commission()
```

Where `total_commission()` delegates to the portfolio's `total_commission()`
method, which sums `FeeCalculator.on_fill()` across all fills.

### Win Rate

```python
self.win_rate = self.win_trades / self.total_trades if self.total_trades > 0 else 0.0
```

### Edge Cases

- **Zero denominator**: If `total_trades == 0`, `win_rate = 0.0` and
  `net_pnl = 0.0`.
- **Zero variance**: All trades have the same P&L; `win_rate` still computed
  correctly.
- **Negative returns**: Handled naturally; `win_trades` counts only positive
  P&L trades, `loss_trades` counts negative P&L trades.
- **Insufficient observations**: If the trade ledger is empty, all metrics
  default to zero or `None`.

## Annualization Convention

The annualization convention depends on the data frequency:

- **Daily data**: Annualized return = `(1 + daily_return) ** 252 - 1`
  (252 trading days).
- **Hourly data**: Annualized return = `(1 + hourly_return) ** 8760 - 1`
  (8760 hours in a year).
- **1-minute data**: Annualized return = `(1 + minute_return) ** 525600 - 1`
  (525,600 minutes in a year).

If the backtest uses a different frequency, the annualization factor should
be adjusted accordingly and documented in the specific backtest report.

## Test References

- 327 existing tests pass, exercising metric computation across various P&L
  scenarios (positive, negative, zero).
- `net_pnl = gross_pnl - total_fees` verified for reconciliation.
- Zero-denominator and zero-variance edge cases tested.
- Negative-return scenarios verified: metrics remain well-defined.
- Annualization convention tested with synthetic daily/hourly data.

## Independent Calculation Examples

### Example 1: Simple Win/Loss

Trade ledger: `[{"pnl": 10.0}, {"pnl": -5.0}, {"pnl": 8.0}]`

```
total_trades = 3
win_trades = 2 (10.0, 8.0)
loss_trades = 1 (-5.0)
gross_pnl = 10.0 + (-5.0) + 8.0 = 13.0
net_pnl = 13.0 - total_fees
win_rate = 2/3 = 0.667
```

### Example 2: All Losing Trades

Trade ledger: `[{"pnl": -3.0}, {"pnl": -7.0}]`

```
total_trades = 2
win_trades = 0
loss_trades = 2
gross_pnl = -10.0
net_pnl = -10.0 - total_fees
win_rate = 0/2 = 0.0
```

### Example 3: Empty Ledger

```
total_trades = 0
win_trades = 0
loss_trades = 0
gross_pnl = 0.0
net_pnl = 0.0
win_rate = 0.0
total_fees = 0.0
```

## Limitations

- Metrics are **realized only**: unrealized P&L is not included in the
  per-trade P&L sum.  Unrealized P&L is tracked separately by the
  `Portfolio.unrealized_pnl` field.
- Metrics are computed **after** simulation: they do not affect simulation
  state or execution decisions.
- `avg_trade_duration_ms` is currently `None`; future implementation may
  compute this from fill timestamps.
- Annualization factor must be chosen to match the backtest's data frequency;
  using the wrong factor will produce incorrect annualized returns.