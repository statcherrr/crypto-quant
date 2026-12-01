# PHASE 7: OPERATIONAL VALIDATION

## Overview

Operational validation establishes prospective readiness criteria for assessing
operational reliability of the paper-trading environment.

## Readiness Criteria

### Data Collection Readiness

- [ ] Daily universe snapshots collected for 7+ consecutive days
- [ ] Candle data updated for all universe symbols
- [ ] No critical data gaps (> 5% missing bars)
- [ ] Staleness detection working
- [ ] Quality reports generated without errors

### Strategy Observation Readiness

- [ ] Trend-following signals generated and recorded
- [ ] Cross-sectional momentum reports data readiness (insufficient data is
      an acceptable finding)
- [ ] Combined portfolio signals generated from available strategy signals
- [ ] Regime classification running (UNKNOWN is acceptable)
- [ ] Signal counts tracked by strategy

### Simulated Execution Readiness

- [ ] Simulated orders created from signals
- [ ] Simulated fills recorded with costs
- [ ] Transaction costs correctly applied
- [ ] Slippage model functioning
- [ ] Rejected orders tracked with reasons

### Risk Monitoring Readiness

- [ ] Risk limits enforced before position creation
- [ ] Breach detection working
- [ ] Data staleness safeguards active
- [ ] Critical data failure handling tested
- [ ] Existing positions preserved during halt

### Persistence Recovery Readiness

- [ ] State survives process restart
- [ ] Positions reconstructed correctly
- [ ] No duplicate signals/orders/fills after restart
- [ ] Deterministic replay verified
- [ ] Audit-log integrity maintained

## Observation Protocol

### Daily Tracking

- Market data availability (bars collected per symbol/interval)
- Universe snapshots accumulated (count and coverage)
- Valid strategy observations (signals by strategy)
- Simulated executions (orders, fills, rejections)
- Costs (commissions, slippage)
- Portfolio metrics (equity, P&L, exposure, drawdown)
- Regime distribution (including UNKNOWN frequency)
- Operational uptime (hours of continuous operation)
- Errors and recovery events

### Reporting Frequency

- Daily: Health report, portfolio snapshot, signal summary
- Weekly: Performance summary, risk report, data quality report
- On-demand: Full operational report

## Validation Timeline

- **Week 1**: Infrastructure validation (data collection, persistence, recovery)
- **Week 2**: Strategy shadow mode validation (signals, execution, costs)
- **Week 3**: Risk monitoring validation (breach detection, halt safeguards)
- **Week 4**: Operational reliability validation (uptime, error handling)
- **Week 5+**: Prospective observation (ongoing, no fixed end date)

## Success Criteria

Phase 7 operational validation is successful when:
1. All readiness criteria are met
2. Paper trading engine operates without exchange order execution
3. Simulated portfolio accounting is verified
4. Simulated execution costs are correctly applied
5. Risk controls are enforced
6. Strategies run independently in shadow mode
7. Cross-sectional data readiness is correctly diagnosed
8. Market data collection is operationally monitored
9. State survives restart and recovery
10. Operational failures are handled safely
11. Tests pass
12. Ruff reports zero errors
13. Security boundaries remain intact

## Important Limitations

- Paper trading does not prove profitability
- Simulated fills do not represent actual exchange execution
- No claim of production readiness
- No claim of order-book or exchange execution parity
- A few hours or days of paper trading do not establish strategy validity