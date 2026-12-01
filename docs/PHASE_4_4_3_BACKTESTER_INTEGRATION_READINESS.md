# Phase 4.4.3: Backtester Integration Readiness

## Objective

Assess whether the regime detection engine can be integrated with a backtesting system for regime-based strategy evaluation, without modifying existing strategies or introducing live execution.

## Integration Architecture

### Regime Output as Backtester Input

The regime engine produces `RegimeOutput` at each observation timestamp. The backtester consumes this output to make regime-aware decisions.

| Regime Output Field | Backtester Use | Description |
|--------------------|----------------|-------------|
| `classification` | Strategy selection | `strong_bullish`, `weak_bullish`, `neutral`, `weak_bearish`, `strong_bearish`, or `UNKNOWN` |
| `confidence` | Position sizing multiplier | `float ∈ [0, 1]`; 0 when classification = UNKNOWN |
| `status` | Confirmation state | `"provisional"` (single observation) or `"confirmed"` (1D confirmation) |
| `provenance` | Audit trail | PIT verification, feature sources, calibration version |

### Backtester Integration Points

The backtester integrates with the regime engine at these points:

1. **Pre-strategy execution**: At each rebalancing timestamp T, call `classify_regime()` to get the current regime classification.

2. **Strategy selection**: Based on the classification, select or adjust the active strategy:
   - `strong_bullish` → trend_following strategy (enhanced positioning)
   - `weak_bullish` → trend_following strategy (standard positioning)
   - `neutral` → range-bound or mean-reversion strategy
   - `weak_bearish` → inverse trend_following or hedged position
   - `strong_bearish` → trend_following strategy (short-biased)
   - `UNKNOWN` → default to neutral/standard strategy with reduced confidence

3. **Position sizing adjustment**: Use `confidence` as a multiplier on position size:
   - confidence = 1.0 → full position size
   - confidence = 0.5 → half position size
   - confidence = 0.0 → no new position (maintain or reduce existing)

4. **Regime transition handling**: Track regime changes and trigger transition logic:
   - Regime change detected → rebalance positions
   - Same regime as previous → maintain current positioning
   - UNKNOWN → conservatively reduce position size

### Existing Strategies: UNMODIFIED

The two existing strategies remain completely unchanged:

| Strategy | File | Regime-Aware? |
|----------|------|---------------|
| `trend_following.py` | strategies/trend_following.py | ❌ No — unchanged |
| `cross_sectional_momentum.py` | strategies/cross_sectional_momentum.py | ❌ No — unchanged |

The strategies do not import from `regimes/`, do not call `classify_regime()`, and do not use any regime-based logic. Regime integration would be an **external overlay** on top of the strategies, not a modification of the strategies themselves.

### Integration Pattern

```text
Backtester Loop:
  1. At each observation timestamp T:
  2.   regime_output = classify_regime(T, candles, universe, config)
  3.   if regime_output.classification != UNKNOWN:
  4.     strategy_mode = MAP[regime_output.classification]
  5.   else:
  6.     strategy_mode = "neutral"
  7.   confidence = regime_output.confidence
  8.   position_size = base_size * confidence
  9.   execute strategy with (strategy_mode, position_size)
  10.  No order submission from regime engine itself
  11.  No exchange endpoints called from regime engine
```

### Security Boundaries

The regime engine preserves full security boundaries:

| Boundary | Status | Detail |
|----------|--------|--------|
| No wallets/keys | ✅ Preserved | regimes/ has no crypto wallet or key material |
| No exchange endpoints | ✅ Preserved | regimes/ makes no HTTP calls, no API requests |
| No order submission | ✅ Preserved | regimes/ never submits orders to any exchange |
| ALLOWED_INFO_TYPES unchanged | ✅ Preserved | config info types not modified |
| Read-only computations | ✅ Preserved | All feature computations are read-only |
| PIT integrity | ✅ Preserved | All computations respect point-in-time filtering |

### Walk-Forward / Rolling Window Mode

In walk-forward mode, the regime engine is re-calibrated for each window:

1. **Window start**: Compute μ/σ from the training partition of the current window
2. **Window evaluation**: Classify regimes using frozen μ/σ from step 1
3. **Window end**: Move to next window; recompute μ/σ from new training partition
4. **No cross-window leakage**: μ/σ from window N never used in window N+1

This enables the backtester to evaluate regime-based strategies across multiple windows without look-ahead bias.

### Verdict

| Criterion | Verdict | Rationale |
|-----------|---------|-----------|
| Engine produces usable outputs | ✅ PASS | RegimeOutput with classification, confidence, provenance |
| No strategy modification | ✅ PASS | Existing strategies unchanged; integration is external overlay |
| No order submission | ✅ PASS | Regime engine never submits orders |
| No exchange endpoints | ✅ PASS | Regime engine makes no HTTP/API calls |
| PIT integrity preserved | ✅ PASS | All computations filtered by observation timestamp |
| Walk-forward compatible | ✅ PASS | Rolling-window calibration supported |
| Confidence-based sizing | ✅ PASS | confidence ∈ [0, 1] usable as position sizing multiplier |
| 1D confirmation status | ✅ PASS | status = "provisional" or "confirmed" available |

**Overall Verdict: PASS** — The regime engine is ready for backtester integration as an external overlay. All security boundaries are preserved. Existing strategies remain unmodified. The integration pattern is well-defined and documented.

**Documentation created**: `docs/PHASE_4_4_3_BACKTESTER_INTEGRATION_READINESS.md`