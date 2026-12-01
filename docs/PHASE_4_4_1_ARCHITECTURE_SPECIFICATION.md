# Phase 4.4.1: Architecture Specification

## Objective

Specify the proposed future module structure for the regime detection system. These are proposals, not authorization to create files. The regime detector must not modify existing features, strategies, or infrastructure during this milestone.

## 1. Proposed Module Structure (Proposals Only)

The following directory structure is proposed for the regime detection system:

```
regimes/
├── config.py          # Regime configuration (proposed)
├── features.py        # Feature computation functions (proposed)
├── classifier.py      # Ensemble classification logic (proposed)
├── models.py          # Calibration and parameter fitting (proposed)
├── validation.py      # Validation protocol execution (proposed)
└── output.py          # Output format and provenance (proposed)
```

**Important**: Creating these files or directories is NOT authorized in Phase 4.4.1. This section specifies interfaces and data contracts only. No code implementation follows.

## 2. config.py — Proposed Configuration Interface

**Proposed interface** (specifications only, no implementation):

```python
class RegimeConfig:
    """Configuration for regime detection engine."""
    
    # Lookback periods (4H candle counts)
    lookback_trend: int        # EMA trend lookback (e.g., 20)
    lookback_volatility: int   # Realized vol lookback (e.g., 20)
    lookback_cross_sectional: int  # Breadth/dispersion lookback (e.g., 20)
    
    # EMA parameters
    ema_period: int            # EMA period N (α = 2/(N+1))
    
    # Classification thresholds (calibrated on training data, frozen after)
    threshold_very_low: float
    threshold_low: float
    threshold_mid: float
    threshold_high: float
    
    # Component weights (calibrated on training data, frozen after)
    weight_trend: float
    weight_vol: float
    weight_cross: float
    
    # Minimum sample requirements
    min_training_obs: int
    min_validation_obs: int
    min_test_obs: int
    min_per_regime: int
    
    # UNKNOWN return threshold
    min_input_completeness: float  # e.g., 0.75; below this → UNKNOWN
    
    # 1D confirmation window (in ms)
    confirmation_window_1d: int  # 86400000 (24 hours in ms)
    
    # Whether 1H data is excluded (Phase 4.4.1: True; Phase 4.4.2: configurable)
    exclude_1h: bool
```

**Constraints** (must hold after calibration):
- `weight_trend + weight_vol + weight_cross = 1.0`
- `threshold_very_low < threshold_low < threshold_mid < threshold_high`
- `min_input_completeness ∈ (0, 1]`
- `min_training_obs >= 100` (recommended)
- `exclude_1h = True` for Phase 4.4.1

## 3. features.py — Proposed Feature Computation Interface

**Proposed function signature** (specifications only):

```python
def compute_feature(
    feature_name: str,
    observation_ts_ms: int,
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    universe_snapshot: dict[str, Any] | None,
    config: RegimeConfig
) -> float | None:
    """
    Compute a single regime feature.
    
    Parameters
    ----------
    feature_name : str
        Name of the feature to compute (e.g., "trend_strength", "realized_volatility",
        "market_breadth", "cross_sectional_dispersion", "ema_slope")
    observation_ts_ms : int
        Observation timestamp; all PIT filtering uses <= this timestamp
    candles_by_symbol : dict[str, list[dict[str, Any]]]
        Candles per symbol; each candle dict must have "close" and "open_time_ms" keys
    universe_snapshot : dict[str, Any] | None
        Snapshot with "selected_symbols" and "generated_at_ms"; PIT filtering:
        generated_at_ms <= observation_ts_ms
    config : RegimeConfig
        Configuration object; lookbacks, thresholds, weights
    
    Returns
    -------
    float | None
        Feature value, or None if insufficient data (PIT violation or too few candles)
        None must be handled by the caller (ensemble renormalization or UNKNOWN)
    """
```

**Required features** (must be implemented if used, but implementation not authorized in 4.4.1):

1. **trend_strength** — `trend_strength_t` (Mathematical Specification Section 6)
2. **realized_volatility** — `σ_t(N)` (Mathematical Specification Section 3)
3. **market_breadth** — `breadth_t` (Mathematical Specification Section 7)
4. **cross_sectional_dispersion** — IQR or stddev (Mathematical Specification Section 8)
5. **ema_slope** — `EMA_slope_t` (Mathematical Specification Section 5)

**PIT requirements** (each feature must enforce internally):
- All candles used have `open_time_ms <= observation_ts_ms`
- Universe snapshot has `generated_at_ms <= observation_ts_ms`
- If insufficient data: return `None` (not error or forward-filled)

## 4. classifier.py — Proposed Ensemble Classification Interface

**Proposed function signature** (specifications only):

```python
def classify_regime(
    observation_ts_ms: int,
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    universe_snapshot: dict[str, Any] | None,
    config: RegimeConfig
) -> dict:
    """
    Classify the current market regime.
    
    Returns
    -------
    dict with the following keys:
    
    "classification": str
        One of: "strong_bullish", "weak_bullish", "neutral",
                  "weak_bearish", "strong_bearish", "UNKNOWN"
    
    "confidence": float
        In [0, 1]; 0 if input_completeness < min_input_completeness
        (per config) or if any required input is None
    
    "status": str
        "provisional" if 1D confirmation not met
        "confirmed" if 1D confirmation met
    
    "observation_ts_ms": int
        The timestamp at which classification was made
    
    "input_completeness": float
        Fraction of required inputs available (0 to 1)
        = (number of non-None component scores) / 3
    
    "provenance": dict
        - "pithostamp": observation_ts_ms
        - "snapshot_validity": "valid" or "missing" (generated_at_ms <= observation_ts_ms or None)
        - "feature_sources": list of feature names successfully computed
        - "calibration_version": identifier of which training partition produced frozen params
    
    "status_details": dict | None
        Additional detail about 1D confirmation, missing data, etc.
    """
```

**Classification logic** (proposed, not implemented in 4.4.1):

1. **PIT validation** (per Point-in-Time Requirements Section 2): if failed → return `UNKNOWN`
2. **Feature computation**: compute all 5 proposed features; any `None` → adjust input_completeness
3. **Component scoring**: z-score each non-None feature using training-partition μ and σ (frozen)
4. **Ensemble score**: weighted sum with frozen weights
5. **Threshold mapping**: apply calibrated thresholds → classification label
6. **1D confirmation**: check if majority of 4H within 1D window support same classification → status = "provisional" or "confirmed"
7. **Confidence**: `input_completeness * distance_to_nearest_threshold` (capped at 1); if `input_completeness < min_input_completeness` → confidence = 0, classification = UNKNOWN

**Conflict resolution** (proposed):
- If multiple components are None: renormalize weights (remove None-weighted components from sum)
- If all three are None: return `UNKNOWN`
- If disagreement among non-None components: the ensemble score incorporates all non-None inputs; if the score is near a threshold, classify as "mixed" or use the confidence logic

## 5. models.py — Proposed Calibration Interface

**Proposed calibration result interface** (specifications only):

```python
class CalibrationResult:
    """Frozen calibration parameters from training partition."""
    
    means: dict[str, float]          # feature means from T_train; frozen
    stddevs: dict[str, float]        # feature stddevs from T_train; frozen
    thresholds: dict[str, float]     # ensemble decision thresholds; frozen
    weights: dict[str, float]        # ensemble component weights; frozen; sums to 1
    calibration_version: str         # identifier (e.g., "train_partition_v1")
    training_observations: int       # number of observations used in calibration
    feature_availability: dict[str, bool]  # which features were successfully computable in T_train
```

**Calibration protocol** (proposed, not implemented in 4.4.1):

1. On T_train only, compute all feature values for every observation
2. Compute μ and σ for each feature (ignore None values; if a feature is None for >50% of T_train, mark as unavailable)
3. Calibrate thresholds to produce a reasonable regime distribution (not optimized for profitability)
4. Set component weights (default: 1/3 each; can be optimized on T_train only)
5. Freeze all parameters; do not recompute on validation/test
6. Record `calibration_version` and `training_observations`

**No optimization during validation/test**: All parameters are fixed after Step 5.

## 6. validation.py — Proposed Validation Interface

**Proposed validation function signature** (specifications only):

```python
def run_validation(
    config: RegimeConfig,
    candles_by_symbol_train: dict[str, list[dict[str, Any]]],
    candles_by_symbol_valid: dict[str, list[dict[str, Any]]],
    candles_by_symbol_test: dict[str, list[dict[str, Any]]],
    universe_snapshots_train: list[dict[str, Any]],
    universe_snapshots_valid: list[dict[str, Any]],
    universe_snapshots_test: list[dict[str, Any]],
) -> dict:
    """
    Run the full validation protocol.
    
    Returns dict with:
    - "fold_results": list of per-fold results (if walk-forward) or single split result
    - "baseline_agreements": dict mapping baseline name to agreement fraction per partition
    - "sensitivity_analysis": dict of perturbation results (threshold, weight, input exclusion)
    - "missing_data_summary": UNKNOWN fractions per partition
    - "pit_integrity_rate": fraction of observations where PIT validation passed
    - "minimum_sample_compliance": whether min sample sizes were met per partition
    - "recommendations": text summary of what works, what needs investigation
    """
```

**Validation protocol execution** (proposed, not implemented in 4.4.1):
- Chronological splits as per Validation Protocol Section 7
- Walk-forward if enough data; single split otherwise
- Baseline agreements vs. proposed ensemble
- Sensitivity analysis as specified
- PIT integrity reporting
- Minimum sample compliance check

## 7. output.py — Proposed Output Interface

**Proposed output dict format** (specifications only), consistent with `classify_regime()` return:

```python
{
    "classification": "strong_bullish|weak_bullish|neutral|weak_bearish|strong_bearish|UNKNOWN",
    "confidence": 0.0 to 1.0,
    "status": "provisional|confirmed",
    "observation_ts_ms": int,
    "input_completeness": 0.0 to 1.0,
    "provenance": {
        "pithostamp": int,
        "snapshot_validity": "valid"|"missing",
        "feature_sources": ["trend","volatility","cross-sectional"],  # or subset
        "calibration_version": "train_partition_v1"
    },
    "status_details": {
        "reason": "1D_confirmation_provisional" | "1D_confirmation_confirmed" |
                  "insufficient_data" | "pit_failure" |
                  "unknown_reason",
        "details": str | None  # optional human-readable explanation
    }
}
```

**Provenance requirements** (must be included in every output):
- `pithostamp`: the observation timestamp
- `snapshot_validity`: whether the universe snapshot passed PIT (`generated_at_ms <= observation_ts_ms` or `None`)
- `feature_sources`: which of the proposed features were successfully computed
- `calibration_version`: identifies which training partition produced the frozen parameters

**No strategy modification**: The output does not alter existing strategies, SignalEvent format, or backtester configuration.

## 8. Interfaces and Data Contracts Summary

| Component | Input | Output | PIT Requirement |
|-----------|-------|--------|-----------------|
| `compute_feature()` | observation_ts_ms, candles_by_symbol, universe_snapshot, config | float \| None | All candles `open_time_ms <= observation_ts_ms`; snapshot `generated_at_ms <= observation_ts_ms` |
| `classify_regime()` | same as compute_feature + config | dict (classification, confidence, status, provenance) | Same PIT + pre-classification validation step |
| `calibrate()` | T_train data only | CalibrationResult (frozen params) | Only T_train data; no validation/test data |
| `run_validation()` | train/valid/test data + configs | validation dict (fold results, baseline agreements, sensitivity) | PIT validated per observation; no look-ahead |

**Key constraint**: All PIT filtering must be enforced within each function; the functions must not assume PIT has already been checked externally (though a pre-classification PIT validation step exists per Point-in-Time Requirements Section 2).

## 9. Provenance Requirements (Cross-Cutting)

Every output from every proposed module must include provenance dict with:

- `pithostamp`: observation timestamp (int, ms)
- `snapshot_validity`: "valid" if `universe_snapshot.generated_at_ms <= observation_ts_ms`, "missing" if snapshot is None or fails PIT
- `feature_sources`: list of feature names successfully computed (subset of {"trend_strength", "realized_volatility", "market_breadth", "cross_sectional_dispersion", "ema_slope"})
- `calibration_version`: string identifier (e.g., "train_partition_v1") — ties the output to the specific training partition that produced the frozen parameters

**No fabrications**: Provenance must be truthful; if a feature could not be computed (returned None), it must not appear in `feature_sources`.

**No strategy modification**: Provenance does not alter existing strategies, SignalEvent format, or backtester configuration. It is purely a research/audit trail.

## 10. Integration with Existing Infrastructure (Constraints)

- **No wallets, keys, or credentials**: The regime detector never requires these
- **No exchange endpoints**: All data comes from existing project infrastructure (candle data, universe snapshots)
- **No new exchange endpoints**: The regime detector uses only existing `/info` API data and internal candle histories
- **ALLOWED_INFO_TYPES unchanged**: The regime detector does not modify or expand the allowed info types
- **Existing feature engine (48 canonical features)**: The regime detector may use some of these, but must inspect actual implementation; must not assume availability
- **Existing snapshot infrastructure**: The regime detector uses `universe_snapshot` with `generated_at_ms` PIT filtering, same as Phase 4.3 cross-sectional momentum
- **Existing backtesting framework**: The regime detector is research-only; it does not modify the backtester or introduce new signals for execution
- **Existing test baseline (416 passing tests)**: The regime detector must not reduce this count; any new tests must be added separately and must not break existing tests
- **Existing lint baseline (ruff clean)**: Any new files must pass ruff; but creating files is not authorized in 4.4.1 — this is speculative architecture only

## 10. Authorization Boundary

**This architecture specification does NOT authorize**:
- Creating the `regimes/` directory or any files within it
- Implementing any of the proposed functions or classes
- Modifying existing strategies (Phase 4.1 or 4.3)
- Changing `ALLOWED_INFO_TYPES`
- Introducing new exchange endpoints
- Live trading or order submission
- Modifying the backtester framework
- Reducing the 416 test pass count
- Ruff violations

**This architecture specification DOES authorize**:
- Creating the 7 required documentation files (already the task)
- Specifying interfaces, data contracts, and provenance requirements
- Documenting what would be needed for Phase 4.4.2
- Preserving all existing architecture and security boundaries
- Providing a clear go-argument for Phase 4.4.2

---
*This architecture specification is speculative — it defines interfaces and data contracts for a future regime detection module without implementing any code. The 7 required Phase 4.4.1 documentation files are the authorized deliverables for this milestone.*