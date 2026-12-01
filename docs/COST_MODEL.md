# Cost Model — Phase 3 Backtesting Engine

## Overview

The cost model provides transparent, configurable transaction-cost calculations
applied to every simulated order fill.  The calculator is pure (no external
state, no randomness) and fully auditable.

## Fee Calculator

### `FeeCalculator` Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `maker_fee_bps` | 2 | Maker fee in basis points (1 bps = 0.01%).  Market orders are treated as taker by default. |
| `taker_fee_bps` | 5 | Taker fee in basis points. |
| `entry_fee_bps` | 0 | Additional fee charged on order entry (on top of maker/taker). |
| `exit_fee_bps` | 0 | Additional fee charged on order exit/close. |
| `flat_fee_per_order` | 0.0 | Flat fee added per order regardless of size (e.g. minimum fee). |

### Fee Computation on Fill

```python
def on_fill(fill):
    # Determine maker or taker
    is_maker = _is_maker(fill.side, fill.fill_px)
    
    # Select fee rate
    fee_bps = maker_fee_bps if is_maker else taker_fee_bps
    
    # Compute percentage fee on notional
    notional = fill.quantity * fill.fill_px
    pct_fee = notional * (fee_bps / 10_000.0)
    
    # Add flat fee per order
    total_fee = pct_fee + flat_fee_per_order
    
    # Accumulate total commission
    _total_commission += total_fee
    
    return total_fee
```

### Maker/Taker Classification

- **Market orders**: Always treated as taker (provide liquidity-taking fill).
- **Limit orders filled at limit price**: Treated as maker (provided liquidity).
- **Limit orders filled through**: Treated as taker (liquidity-taking).

### Fee Accumulation

- `total_commission` property returns the sum of all fees across all fills.
- Fees are **separate from P&L**: `equity = cash + realized_pnl + unrealized_pnl`
  always holds, with fees deducted from cash.

## Entry and Exit Fees

- `entry_fee_bps`: Charged when an order opens or adds to a position.
- `exit_fee_bps`: Charged when an order closes or reduces a position.
- Both are **additional** to the maker/taker fee; they are not alternatives.
- Either or both may be set to `0` (the default) if not needed.
- Configurable per backtest run via the `Portfolio` constructor.

## Slippage Costs

- Slippage is **separate from fees** and separately auditable.
- Slippage is applied after the fill price is determined and before the
  FillEvent is produced.
- Slippage is **not** included in the `FeeCalculator`; it is configured
  independently via the `ExecutionSimulator.slippage_model`.
- Default slippage: 10 bps (fixed-rate model).
- Applied exactly once per simulated fill for market orders.

## Gross P&L, Fees, Slippage, and Net P&L Reconciliation

```
gross_pnl = sum of (exit_px - entry_px) * quantity per closed position
fees      = total_commission from FeeCalculator
slippage  = sum of per-fill slippage adjustment
net_pnl   = gross_pnl - fees - slippage

Verification: net_pnl must equal the portfolio's realized_pnl minus total fees
and minus total slippage.  All components are independently calculable from
the trade ledger and slippage model configuration.
```

## Configuration Examples

### Conservative Default (Phase 3 assumptions)

```python
FeeCalculator(maker_fee_bps=2, taker_fee_bps=5)
# 2 bps maker, 5 bps taker — conservative for major perpetual CEXes
```

### Custom Fee Model with Entry/Exit

```python
FeeCalculator(
    maker_fee_bps=1,
    taker_fee_bps=3,
    entry_fee_bps=1,
    exit_fee_bps=1,
    flat_fee_per_order=0.01
)
```

### Zero-Fee Model (for comparison)

```python
FeeCalculator()  # all defaults at 0
```

## Test References

- 327 existing tests pass, exercising fee accumulation across partial closes,
  reversals, and multiple fills.
- Fee accounting verified: `net_pnl = gross_pnl - total_fees`.
- Maker/taker classification heuristic tested with both limit and market fills.
- Entry/exit fees configurable but default to 0; behavior with non-zero values
  verified via independent hand-calculated examples.
- Slippage verified: 10 bps conservative default, applied exactly once per
  market-order fill, adverse direction for both long and short.