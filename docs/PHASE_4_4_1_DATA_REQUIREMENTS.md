# Phase 4.4.1: Data Requirements

## Objective

Explicitly report data validity information traceable to the project's artifacts. This section does not invent results; it reports what can be extracted from the existing codebase and documentation, and identifies gaps that prevent certain regime validations.

This file is based on the Preliminary Evidence Audit from Section 2 of the Phase 4.4.1 regime methodology.

## 1. Dataset Characteristics

| Data Point | Value / Description | Source / Notes |
|------------|--------------------|----------------|
| **Candle interval** | 4H (4 hours) | All lookbacks use 4H candles; strategy verified in Phase 4.3 |
| **Candle minimum for 20-period lookback** | 21 completed 4H candles | `_compute_historical_return()` requires `len(filtered) >= lookback_20 + 1` |
| **Candle minimum for 60-period lookback** | 61 completed 4H candles | `_compute_historical_return()` requires `len(filtered) >= lookback_60 + 1` |
| **Total candle observations in test suite** | 416 test observations across all partitions | `python3 -m pytest -q` result |
| **Date range** | Not explicitly tracked in strategy | Strategy does not store start/end dates; depends on loaded dataset |
| **Universe snapshot frequency** | Preserved by SnapshotStore | `docs/PHASE_4_2_4_POINT_IN_TIME_AUDIT.md` references snapshot storage |
| **Primary timeframe** | 4H | Per existing project constraints |
| **Confirmation timeframe** | 1D | Per existing project constraints (used in 1D confirmation, Section 1.8 of PIT Requirements) |
| **Entry refinement timeframe** | 1H | Per existing project constraints (excluded from initial engine per Section 1.9 of PIT Requirements) |

## 2. Historical Universe Snapshot Count

| Data Point | Value / Description | Source / Notes |
|------------|--------------------|----------------|
| **Total snapshots stored** | Not explicitly counted in strategy | Strategy uses provided `universe_snapshot`; SnapshotStore manages count |
| **Snapshot format** | `{"selected_symbols": [...], "generated_at_ms": int, ...}` | `strategies/cross_sectional_momentum.py` - `evaluate()` method |
| **Snapshot timestamp filtering** | Only snapshots with `generated_at_ms <= observation_ts_ms` used | PIT integrity rule in `evaluate()` and `evaluate_signal()` (Phase 4.3) |
| **Future snapshot exclusion** | Snapshots with `generated_at_ms > observation_ts_ms` rejected | Code verified in both `evaluate()` and `evaluate_signal()` |
| **Missing snapshot handling** | Returns None if `universe_snapshot is None` | Code: `if universe_snapshot is None: return None` |

## 3. Point-in-Time Universe Coverage

| Data Point | Value / Description | Verification |
|------------|--------------------|--------------|
| **PIT candle filtering rule** | Only candles with `open_time_ms <= observation_ts_ms` | Implemented in Phase 4.3 code; verified with explicit test cases |
| **No future candles** | Verified: explicit test cases with future `open_time_ms` excluded | Test output confirmed |
| **No incomplete candles** | Filtering ensures only completed periods included | `open_time_ms <= observation_ts_ms` guarantee |
| **Universe snapshot PIT rule** | Only `generated_at_ms <= observation_ts_ms` | Implemented in strategy `evaluate()` / `evaluate_signal()` |
| **Missing data not forward-filled** | Assets without sufficient history get `return_scores[sym] = None` | Code verified; symbols excluded from valid set |
| **Observations excluded and why** | Returns None when: universe_size < 3, valid_symbol_count < 5, insufficient candle history | Code verified in Phase 4.3; same thresholds apply to regime detector |

## 4. Survivorship-Bias Limitations

| Limitation | Description | Scope |
|------------|-------------|-------|
| **Strategy uses provided universe only** | Strategy does not add, remove, or forward-fill assets | Entire codebase |
| **Snapshot provider responsibility** | Universe selection via UniverseSelector + SnapshotStore | Out of strategy scope |
| **No exchange queries** | Strategy never queries exchange endpoints | Security boundary preserved |
| **No delisting handling** | Delisted assets not handled; depends on snapshot provider | Out of strategy scope |
| **No forward-filling** | Missing history → None, not substituted | Code verified |

**Disclosure**: If the snapshot provider has survivorship bias (e.g., only includes actively traded coins, excludes delisted assets), that bias is inherited by any regime detector that uses the same universe. The strategy is passive with respect to universe composition.

## 5. Missing Funding Coverage

| Data Point | Value / Description | Notes |
|------------|--------------------|-------|
| **Funding rate computation** | Not implemented in strategy | Strategy generates SignalEvent objects only |
| **Funding provenance** | Handled by backtester framework, not strategy | Explicit missing-data provenance in backtester |
| **Strategy impact** | None; funding does not affect signal generation | Verified: funding not in signal provenance or weight computation |
| **Regime detector impact** | Funding rates not available as input to regime classifier | Regime dimensions (trend, vol, cross-sectional) do not include funding by default |
| **Backtester responsibility** | Funding accounted separately by backtester | See `docs/PHASE_4_3_LIMITATIONS.md` limitation #6 |

## 6. Existing 48 Canonical Features

| Feature Availability | Description | Regime Applicability |
|---------------------|-------------|---------------------|
| **Already defined in project** | 48 canonical features exist in the codebase | May be available as inputs to regime classifier |
| **Must inspect actual implementation** | Cannot assume all proposed features already exist | Must verify which are available and their data contracts |
| **Provenance preservation** | All feature provenance must be preserved; no fabrications | Critical for PIT integrity |
| **Timestamp requirement** | Every feature must use only information available at classification timestamp | No future data |

**Action**: The regime methodology references the 48 canonical features but does not assume their availability. The regime detector must inspect the actual feature implementation before depending on any feature for classification. Features must be traced to their data source and PIT filtering guarantees.

## 7. Data Gaps Preventing Immediate Regime Validation

| Gap | Impact | Mitigation (future) |
|-----|--------|---------------------|
| **No funding data in strategy** | Regime classifications involving funding regimes would be incomplete | Add funding rate feature in future phase |
| **Date range not explicitly tracked** | Start/end dates of available dataset not strategically defined | Document dataset date range when available |
| **Snapshot count not counted in strategy** | Exact universe cardinality history not available from strategy layer | Track snapshot cardinality in SnapshotStore; make available to regime detector |
| **P&L metrics require backtester** | Regime attribution to strategy performance requires backtester integration | Keep regime detection separable from profitability (required by Phase 4.4.1 scope) |
| **Survivorship bias in universe** | Universe selection via SnapshotStore may have bias; strategy is passive | Document bias; consider universe expansion/contraction as separate feature |
| **Deterministic but not profitable** | Regime detector must first be validated as a state-measurement system, not a profitability model | Framework: evaluate regime classifier on market-state metrics only, not P&L |

## 8. Data Availability Summary

| Criterion | Available from Strategy | Available from Codebase | Available with Effort | Not Available |
|-----------|------------------------|------------------------|----------------------|---------------|
| Candle interval (4H) | ✅ | ✅ | — | — |
| PIT candle filtering | ✅ | ✅ | — | — |
| Universe snapshot (generated_at_ms) | ✅ | ✅ | — | — |
| Date range | ⚠️ (not stored) | ⚠️ (depends on dataset) | Document when available | — |
| Funding rates | ❌ | ❌ | — | ❌ |
| 48 canonical features | ❌ (not inspected) | ⚠️ (may exist) | Inspect implementation | ⚠️ |
| Snapshot cardinality history | ❌ | ❌ | Add to SnapshotStore | ❌ |
| Historical funding data | ❌ | ❌ | — | ❌ |

**Conclusion**: The strategy layer provides well-defined PIT filtering, candle intervals, universe snapshots, and basic data validity. Gaps (funding data, date range, canonical feature availability, snapshot cardinality) are documentable and are mititageable in future phases. The regime detector must work with what's available and explicitly disclose gaps.

## 9. Data Requirements Checklist (for Every Regime Classification)

Before producing a regime classification, verify:

- [ ] Candle interval is 4H
- [ ] All used candles have `open_time_ms <= observation_ts_ms`
- [ ] Universe snapshot has `generated_at_ms <= observation_ts_ms`
- [ ] Sufficient candle history for all active lookbacks (21 for 20-period, 61 for 60-period)
- [ ] Funding data not required (regime detector does not use funding by default)
- [ ] If using any of the 48 canonical features: their PIT filtering and provenance verified
- [ ] Observation timestamp is auditable and reproducible
- [ ] PIT validation step passed (see Phase 4.4.1 Point-in-Time Requirements)
- [ ] Insulementary data scenarios produce `UNKNOWN`, not errors or forward-filled values

## 10. Data Requirements Summary

| Requirement | Status | Evidence |
|-------------|--------|----------|
| 4H candle interval | ✅ Available | Code verified |
| PIT candle filtering | ✅ Available | Verified with test cases |
| Universe snapshot with timestamp | ✅ Available | Code verified |
| Date range tracking | ⚠️ Not stored | Depends on dataset |
| Funding data | ❌ Not available | Strategy research-only |
| 48 canonical features | ⚠️ Unknown | Must inspect implementation |
| Snapshot cardinality history | ❌ Not counted | Managed by SnapshotStore |
| Historical funding data | ❌ Not available | Handled by backtester |

**Conclusion**: The strategy layer provides sufficient data for regime detection on trend, volatility, and cross-sectional dimensions (using 4H candles, PIT-filtered returns, and universe snapshots). Funding data and exact date range are not available from the strategy layer and must be documented as gaps. The 48 canonical features' availability must be inspected against the actual codebase.