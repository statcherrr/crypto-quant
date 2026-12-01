# Phase 4.4.3: Strategy-Regime Attribution Readiness

## Objective

Assess whether regime classifications can be attributed to strategy outcomes for performance analysis, without modifying strategies or enabling live execution.

## Attribution Framework

### Regime → Strategy Attribution Model

The attribution framework maps regime classifications to strategy performance metrics. This is **read-only analysis** on backtester output; it does not affect strategy execution.

| Regime Classification | Expected Strategy Behavior | Attribution Use |
|----------------------|---------------------------|-----------------|
| `strong_bullish` | Enhanced trend following (long-biased) | Attribution: outperformance in bullish regimes |
| `weak_bullish` | Standard trend following (long-biased) | Attribution: mild outperformance |
| `neutral` | Range-bound or mean-reversion | Attribution: neutral alpha generation |
| `weak_bearish` | Inverse trend following or hedged | Attribution: underperformance vs bullish regimes |
| `strong_bearish` | Trend following (short-biased) | Attribution: outperformance in bearish regimes |
| `UNKNOWN` | Default to neutral/standard | Attribution: unclear regime → exclude from analysis |

### Attribution-Ready Metrics

The backtester can surface the following attribution metrics, computed from regime-classified trade sequences:

| Metric | Description | Formula |
|--------|-------------|---------|
| `regime_return[regime]` | Average return when in `regime` | mean of returns where classification = regime |
| `regime_win_rate[regime]` | Win rate when in `regime` | mean(returns > 0 | classification = regime) |
| `regime_duration[regime]` | Average days persisted in `regime` | mean time between regime transitions |
| `transition_count[from → to]` | Count of regime transitions | Number of times classification changed from → to |
| `confidence_weighted_return` | Return weighted by classification confidence | Σ(confidence_i × return_i) / Σ confidence_i |

### Attribution Without Strategy Modification

The key principle: **attribution is computed from backtester output, not from strategy code changes.**

The existing strategies (`trend_following.py`, `cross_sectional_momentum.py`) are not modified to produce regime-aware outputs. Instead:

1. **Backtester layer**: The backtester calls `classify_regime()` at each timestamp
2. **Attribution layer**: The attribution module records the regime classification alongside trade outcomes
3. **Post-hoc analysis**: After the backtest run, attribution metrics are computed from the recorded data

This means:
- Strategies remain dumb (no regime awareness)
- Regime awareness is in the backtester/attribution layer
- No circular dependency between regimes/ and strategies/

### Attribution Analysis Workflow

```text
1. Backtester run with regime overlay:
   - At each timestamp T, call classify_regime()
   - Record (timestamp, classification, confidence, return) tuple
   - No strategy code changes required

2. Post-backtest attribution analysis:
   - Load recorded (timestamp, classification, confidence, return) data
   - Compute regime_return[regime] = mean(return | classification = regime)
   - Compute regime_win_rate[regime] = mean(return > 0 | classification = regime)
   - Compute transition_count[from → to] from sequential classifications
   - Compute confidence-weighted metrics

3. Reporting:
   - Regime performance table (return, win rate, duration per regime)
   - Transition heatmap
   - Confidence distribution by regime
   - UNKNOWN exclusion rate
```

### Unknown Regime Handling

When classification = `UNKNOWN`:
- Exclude from regime-specific return calculations
- Count as "unclassified" in transition analysis
- Do not attribute returns to any of the 5 named regimes
- Record UNKNOWN rate: fraction of timestamps with classification = UNKNOWN

This is the correct behavior per the spec: UNKNOWN means insufficient evidence, so returns during UNKNOWN periods should not be attributed to any regime.

### Attribution-Ready Verdict

| Criterion | Verdict | Rationale |
|-----------|---------|-----------|
| Regime classification producible | ✅ PASS | classify_regime() returns valid classification at each T |
| Attribution metrics computable | ✅ PASS | Returns can be grouped by classification |
| Unknown handling correct | ✅ PASS | UNKNOWN excluded from regime attribution |
| No strategy modification | ✅ PASS | Attribution is post-hoc, from backtester output |
| Transition analysis feasible | ✅ PASS | Sequential classifications enable transition counting |
| Confidence weighting supported | ✅ PASS | confidence ∈ [0, 1] usable as weight |
| PIT integrity in attribution | ✅ PASS | All classifications respect PIT; only PIT-clean data attributed |

**Overall Verdict: PASS** — The regime engine produces outputs that are suitable for strategy-regime attribution analysis. Attribution is computed post-hoc from backtester output; no strategy modifications are needed. UNKNOWN regimes are correctly excluded from regime-specific analysis.

**Documentation created**: `docs/PHASE_4_4_3_STRATEGY_REGIME_ATTRIBUTION_READINESS.md`