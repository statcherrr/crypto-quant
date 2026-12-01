# PHASE 7: SIMULATED EXECUTION

## Overview

The simulated execution system models hypothetical order fills without
submitting any orders to any exchange. All execution is internal and
deterministic.

## Execution Model

### Next-Bar Execution

Orders are filled at the open of the next available candle after the
signal's observation timestamp. Same-candle fills (filling at the close
that generated the signal) are explicitly prohibited.

### Fee Model

- Maker fee: 2 bps (0.0002)
- Taker fee: 5 bps (0.0005)
- Flat fee per order: configurable
- Fees are applied to the notional value of the fill

### Slippage Model

- Fixed slippage: configurable basis points
- Slippage is applied to market orders only
- Limit orders fill at the limit price (no slippage)
- Slippage direction: buy orders fill higher, sell orders fill lower

### Fill Types

1. **Market Order Fill**: Fills at next bar open + slippage
2. **Limit Order Fill**: Fills at limit price (if hit)
3. **Partial Fill**: Fills partial quantity if liquidity is insufficient
4. **Rejected Order**: Order rejected due to insufficient margin, invalid state,
   or risk limit breach

### Rejection Reasons

- `insufficient_margin` — Not enough cash to cover the position
- `risk_limit_breach` — Risk limits would be violated
- `stale_data` — Market data is too old to trade on
- `data_failure` — Required market data is missing
- `invalid_quantity` — Order quantity is zero or negative
- `invalid_price` — Fill price is invalid or non-positive

### Execution Realism Limitations

The simulation cannot reliably model:
- Order book depth and queue position
- Market impact of large orders
- Real-time order book dynamics
- Exchange-specific execution rules
- Partial fills based on actual liquidity
- Market gaps between bars

These limitations are documented and the simulation does not claim
order-book or exchange execution parity.