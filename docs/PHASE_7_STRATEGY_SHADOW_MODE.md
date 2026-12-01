# PHASE 7: STRATEGY SHADOW MODE

## Overview

Each strategy runs independently in shadow mode. All strategies remain
experimental. No strategy is automatically promoted based on simulated
results.

## Strategies

### 1. Trend-Following

- **Status**: Experimental (negative Phase 6 results preserved)
- **Phase 6 Results**: -10.67% mean return, -4.57 Sharpe, 47.7% win rate
- **Shadow Mode**: Runs independently, generates signals, records performance
- **Reporting**: Negative results remain visible in all reports

### 2. Cross-Sectional Momentum

- **Status**: Experimental (insufficient data)
- **Phase 6 Results**: 0 signals generated (data coverage insufficient)
- **Shadow Mode**: Runs independently, reports insufficient data rather than
  inventing signals
- **Reporting**: Reports "insufficient data" status explicitly

### 3. Combined Portfolio

- **Status**: Experimental
- **Shadow Mode**: Aggregates signals from both strategies using portfolio
  construction engine
- **Reporting**: Combined performance with full attribution

### 4. Regime-Aware Portfolio Metadata

- **Status**: Experimental (limited by single universe snapshot)
- **Shadow Mode**: Regime classification runs but returns UNKNOWN due to
  insufficient data
- **Reporting**: UNKNOWN frequency tracked and reported

## Strategy Enablement

Strategies are configurable via `StrategyAllocation`:
- `enabled=True` — Strategy is active and contributes signals
- `enabled=False` — Strategy is disabled, contributes no signals

Default: Conservative shadow/research mode with all strategies enabled
but no automatic promotion.

## Shadow Mode Rules

1. **Do not optimize strategy parameters** — Use fixed Phase 4.1 parameters
2. **Do not remove losing observations** — All observations are recorded
3. **Do not hide negative performance** — Negative results are reported
4. **Do not automatically promote** — Manual review required for promotion
5. **Do not claim profitability** — Paper trading does not prove profitability
6. **Handle Regime UNKNOWN explicitly** — UNKNOWN is a valid regime state

## Signal Tracking

Each strategy generates `SignalEvent` objects that are:
- Recorded with timestamp, symbol, direction, strength, reference price
- Tagged with strategy name and configuration version
- Persisted to the audit trail
- Never executed as real orders