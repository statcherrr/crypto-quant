# PHASE 7: RISK MONITORING

## Overview

Risk controls are integrated into the running paper trading simulation.
Monitoring and enforcement occur before simulated positions are created or
increased.

## Monitoring Dimensions

### Gross Exposure

- **Definition**: Total absolute exposure across all positions
- **Limit**: Configurable as percentage of portfolio equity
- **Breach**: Exposure exceeds limit → scale down new positions
- **Enforcement**: New orders rejected or reduced to maintain compliance

### Net Exposure

- **Definition**: Long exposure minus short exposure
- **Limit**: Configurable as percentage of portfolio equity
- **Breach**: Net exposure exceeds limit → position size adjustment
- **Enforcement**: Position size reduced; direction may be flattened

### Asset Concentration

- **Definition**: Maximum single-asset exposure as % of portfolio
- **Limit**: Configurable maximum per-asset concentration
- **Breach**: Single position exceeds limit → reduce position size
- **Enforcement**: Position size reduced; new entries blocked if breach

### Strategy Concentration

- **Definition**: Maximum exposure from a single strategy
- **Limit**: Configurable max strategy concentration
- **Breach**: Strategy exposure exceeds limit → reduce contribution
- **Enforcement**: Strategy weight scaled down

### Portfolio Volatility

- **Definition**: Rolling volatility of portfolio equity
- **Limit**: Configurable max volatility threshold
- **Breach**: Volatility exceeds threshold → reduce new entries
- **Enforcement**: New signal processing paused until volatility decreases

### Drawdown

- **Definition**: Peak-to-trough decline in portfolio equity
- **Limit**: Configurable max drawdown percentage
- **Breach**: Drawdown exceeds limit → halt new entries
- **Enforcement**: Existing positions preserved; no new entries

### Position Limits

- **Definition**: Maximum position size per symbol
- **Limit**: Configurable per-symbol max quantity
- **Breach**: Position size exceeds limit → reduce new entries
- **Enforcement**: New order size reduced or rejected

## Data Failure Monitoring

### Data Staleness

- Monitor last successful update timestamps per symbol/interval
- Flag when data exceeds configurable staleness threshold
- Halt new simulated entries on critical data failure
- Preserve existing positions and audit history during a halt

### Missing Data

- Detect missing candles, gaps, and duplicates
- Report quality diagnostics via existing quality module
- Handle gracefully: continue with available data, mark gaps

## Risk Enforcement Rules

1. **Before position creation**: Verify risk limits will not be breached
2. **Before position increase**: Verify new size keeps portfolio compliant
3. **On risk breach**: 
   - Scale down new order quantity
   - Log the breach with details
   - Do NOT silently liquidate existing positions
4. **On critical data failure**:
   - Halt new simulated entries
   - Preserve existing positions and audit history
   - Resume when data is available
5. **On data staleness**:
   - Flag stale data
   - Continue with available data, mark the staleness
   - Do not halt unless critical

## Risk Limit Configuration

```python
RiskLimits(
    max_gross_exposure_pct=50.0,    # max 50% of equity gross
    max_net_exposure_pct=20.0,      # max 20% of equity net
    max_position_exposure_pct=10.0, # max 10% per position
    max_asset_concentration_pct=40.0,  # max 40% in any single asset
    max_strategy_concentration_pct=50.0,  # max 50% from one strategy
    max_drawdown_pct=10.0,          # max 10% peak-to-trough
)
```

## Audit Trail

All risk events are logged:
- Breach type and severity
- Timestamp and symbol
- Portfolio state at time of breach
- Action taken (scale down, reject, halt)
- Recovery event (when breach is resolved)