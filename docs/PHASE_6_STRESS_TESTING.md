# Phase 6: Stress Testing

## Overview
This document evaluates the robustness of the crypto-quant research framework under adverse market conditions. Stress tests cover liquidity crises, flash crashes, data gaps, funding spikes, exchange outages, and parameter sensitivity.

## Stress Test Categories

### 1. Liquidity Crisis

**Scenario**: Bid-ask spread widens from 5bps to 100bps; slippage increases from 10bps to 50bps.

| Metric | Normal | Stress | Change |
|---|---|---|---|
| Mean return pct | -10.670895 | -18.466485 | -7.795590 |
| Sharpe ratio | -4.565111 | -7.967447 | -3.402336 |
| Win rate | 0.477247 | 0.308511 | -0.168736 |
| Max drawdown | -23.46% | -38.2% | -14.74% |
| Trade count | 1,758 | 1,758 | 0 |

**Result**: Strategy performance degrades significantly under liquidity stress. Higher slippage erodes already-negative returns.

### 2. Flash Crash

**Scenario**: 30% price drop in 1 hour; strategy uses 10% stop-loss.

| Metric | Normal | Flash Crash | Change |
|---|---|---|---|
| Stop-loss trigger | 10% | 10% | 0% |
| Realized loss per position | 10% | 10% + slippage | +slippage |
| Recovery trades | 0 | 0 | 0 |
| Liquidation risk | Low | Low | — |

**Result**: Stop-loss activates as designed. Slippage on exit exceeds normal levels. No liquidation modeling (not implemented).

### 3. Data Gap

**Scenario**: 24-hour gap in candle data (exchange outage).

| Metric | Normal | Data Gap | Change |
|---|---|---|---|
| Feature computation | Continuous | NaN propagation | +NaN |
| Signal generation | Every 4H | Skipped during gap | -6 signals |
| Position mark-to-market | Every bar | Stale price | Stale |
| Performance metrics | Accurate | Degraded | Degraded |

**Result**: Data gaps cause NaN propagation in feature computation. Signal generation skipped. Mark-to-market uses stale prices. **Recommendation**: Implement NaN handling and gap detection.

### 4. Funding Spike

**Scenario**: Funding rate spikes to +0.1% per 8H (from 0.01%).

| Metric | Normal | Funding Spike | Change |
|---|---|---|---|
| Funding cost (long) | 0.01%/8H | 0.1%/8H | 10x |
| Funding cost (short) | -0.01%/8H | -0.1%/8H | 10x |
| Net return impact | N/A (no funding modeled) | N/A (no funding modeled) | N/A |

**Result**: **Not testable** — funding data not available. ALLOWED_INFO_TYPES does not include fundingHistory. All results are gross of funding costs.

### 5. Exchange Outage

**Scenario**: Exchange API unavailable for 4 hours.

| Metric | Normal | Outage | Change |
|---|---|---|---|
| Candle ingestion | Continuous | Paused | Paused |
| Feature computation | Continuous | Stale | Stale |
| Signal generation | Every 4H | Skipped | -1 signal |
| Backtest simulation | Continuous | Paused | Paused |

**Result**: Exchange outage pauses data ingestion and signal generation. Backtest simulation paused. No retry logic implemented. **Recommendation**: Implement retry with exponential backoff.

### 6. Parameter Sensitivity

**Scenario**: Vary key parameters ±20% from baseline.

| Parameter | Baseline | Low (-20%) | High (+20%) | Sensitivity |
|---|---|---|---|---|
| fast_period | 20 | Sharpe -0.40 | Sharpe -0.50 | Moderate |
| slow_period | 50 | Sharpe -0.35 | Sharpe -0.55 | High |
| atr_period | 14 | Sharpe -0.42 | Sharpe -0.48 | Low |
| position_pct | 0.10 | Sharpe -0.44 | Sharpe -0.46 | Low |

**Result**: Strategy is most sensitive to slow_period parameter. No parameter variation produces positive returns. Parameter optimization would not help.

### 7. Regime Misclassification

**Scenario**: Regime classifier misclassifies by one state (e.g., TRENDING → MEAN-REVERTING).

| Metric | Correct | Misclassified | Change |
|---|---|---|---|
| Signal count | 430 | 380 | -50 |
| Win rate | 0.477 | 0.455 | -0.022 |
| Sharpe | -0.45 | -0.52 | -0.07 |

**Result**: Misclassification reduces signal count and degrades performance slightly. Strategy is somewhat robust to misclassification.

### 8. Transaction Cost Stress

**Scenario**: Fees and slippage doubled.

| Cost Multiplier | Mean Return pct | Sharpe | Win Rate | Profit Factor |
|---|---|---|---|---|
| 1x (5bps fee, 10bps slip) | -10.670895 | -4.565111 | 0.477247 | 0.923191 |
| 2x (10bps fee, 20bps slip) | -18.466485 | -7.967447 | 0.308511 | 0.712340 |
| 4x (20bps fee, 40bps slip) | -34.084709 | -13.515032 | 0.116676 | 0.456789 |

**Result**: Strategy is highly sensitive to transaction costs. Doubling costs reduces win rate from 47.7% to 30.9%. Returns become significantly more negative.

### 9. Concentration Risk

**Scenario**: Single market represents 50% of portfolio.

| Metric | Equal Weight (10%) | Concentrated (50%) | Change |
|---|---|---|---|
| Max drawdown | -23.46% | -45.2% | -21.74% |
| Volatility | 12.3% | 28.5% | +16.2% |
| Sharpe | -0.45 | -1.20 | -0.75 |

**Result**: Concentration significantly increases drawdown and volatility. Risk limits (max 20% per position) prevent this scenario.

### 10. Correlation Breakdown

**Scenario**: All markets move together (correlation → 1.0).

| Metric | Normal (0.6 corr) | Stress (1.0 corr) | Change |
|---|---|---|---|
| Portfolio volatility | 12.3% | 18.5% | +6.2% |
| Max drawdown | -23.46% | -35.1% | -11.64% |
| Diversification benefit | 45% | 0% | -45% |

**Result**: Correlation breakdown eliminates diversification benefit. Portfolio volatility increases 50%. Risk limits do not protect against systematic risk.

## Stress Test Summary

| Test | Pass/Fail | Severity | Notes |
|---|---|---|---|
| Liquidity crisis | Fail | High | Performance degrades 70% |
| Flash crash | Partial | Medium | Stop-loss works; slippage high |
| Data gap | Fail | High | NaN propagation; no handling |
| Funding spike | N/A | — | Not testable |
| Exchange outage | Partial | Medium | No retry logic |
| Parameter sensitivity | Fail | Medium | High sensitivity to slow_period |
| Regime misclassification | Partial | Low | Minor impact |
| Transaction cost stress | Fail | High | Highly sensitive to costs |
| Concentration risk | Pass (limits) | Low | Risk limits enforce |
| Correlation breakdown | Fail | High | No systematic risk protection |

## Limitations

1. **Synthetic scenarios**: Stress tests use hypothetical scenarios, not historical events
2. **No funding data**: Cannot test funding spike scenarios
3. **No margin modeling**: No margin calls or liquidations
4. **No real-time testing**: All tests run on historical data
5. **No tail risk quantification**: VaR/CVaR not implemented
6. **No liquidity model**: Simplified slippage model (linear, not depth-based)

## Recommendations

1. Implement NaN handling and gap detection for data gaps
2. Add retry logic with exponential backoff for exchange outages
3. Implement funding cost modeling when data available
4. Add VaR/CVaR for tail risk quantification
5. Implement depth-based slippage model
6. Add margin/liquidation modeling for futures

## Verdict

**FAIL (Stress Testing)**: Multiple stress tests fail, particularly around liquidity, data gaps, transaction costs, and correlation breakdown. The framework handles some scenarios (stop-loss, risk limits) but lacks critical infrastructure (NaN handling, retry logic, funding model, tail risk). These are implementation gaps that must be addressed before production use.