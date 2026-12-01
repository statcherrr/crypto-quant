# Phase 4.4.1: Validation Protocol

## Objective

Define baseline classifiers against which the ensemble will be evaluated, specify chronological train/validation/test splits, walk-forward evaluation, minimum sample requirements, regime stability metrics, and sensitivity analysis. Do not optimize thresholds to maximize trading returns. The regime classifier must first be evaluated as a market-state measurement system, independently of strategy profitability.

This file expands Section 7 of the Phase 4.4.1 regime methodology into its own standalone specification.

## 1. Baseline Classifiers

At minimum, the following baseline classifiers will be specified and evaluated against the proposed ensemble:

### 1.1 Simple EMA Trend Classifier

**Inputs**: EMA slope (Section 5 of Mathematical Specification)

**Classification rule**:
```
if EMA_slope_t > 0:        classification = "bullish"
elif EMA_slope_t < 0:      classification = "bearish"  
else:                      classification = "neutral"
```

**Variants**:
- EMA periods: 20 and 60 (4H) — same lookbacks as Phase 4.3 momentum strategy
- Output: 3-class classification (bullish/neutral/bearish)

**Baseline identifier**: `baseline_ema_trend`

### 1.2 Rolling Volatility Percentile Classifier

**Inputs**: Volatility percentile (Section 4 of Mathematical Specification)

**Classification rule**:
```
if percentile_t >= 80:     classification = "high_vol"
elif percentile_t <= 20:   classification = "low_vol"
else:                      classification = "normal_vol"
```

**Input requirement**: K >= 5 prior observations with valid volatility (per Section 4)

**Baseline identifier**: `baseline_vol_percentile`

### 1.3 Rule-Based Trend-Volatility Combination

**Inputs**: EMA slope (trend) + realized vol percentile (vol)

**Classification rule** (2D grid):
```
trend \ volat         low_vol   normal_vol  high_vol
bullish               A         B          C
neutral               D         E          C
bearish               F         G          C
```

where each letter (A-G) represents a distinct regime classification. The exact mapping is configurable but must be specified before evaluation.

**Example mapping** (one possible specification):
- A: "strong_bullish_high_vol"
- B: "weak_bullish_normal_vol"
- C: "strong_bullish_high_vol" (same as A if overlap, or different)
- D: "neutral_normal_vol"
- E: "mixed_normal_vol"
- F: "weak_bearish_normal_vol"
- G: "strong_bearish_high_vol"

**Baseline identifier**: `baseline_rule_trend_vol`

**Important**: The rule-based combination must not be optimized during evaluation. The threshold mappings are calibrated on training data and frozen.

### 1.4 Proposed Ensemble Classifier

The 3-component ensemble described in the Mathematical Specification (trend score + vol score + cross-sectional score, weighted sum, thresholds calibrated on training data only).

**Baseline identifier**: `ensemble_proposed`

## 2. Chronological Splits

### 2.1 Partition Structure

The available dataset is partitioned strictly chronologically (no random shuffling):

| Partition | Fraction of Dataset | Position in Dataset | Purpose |
|-----------|--------------------|----------------------|---------|
| **Training** | 60% | First 60% chronologically | Calibration of all parameters, thresholds, weights |
| **Validation** | 20% | Next 20% chronologically | Hyperparameter/threshold verification (still not test) |
| **Test** | 20% | Last 20% chronologically | Final evaluation; out-of-sample in temporal sense |

**Key constraint**: Partitions are strictly chronological. Observation t in the training partition always has `t <` any observation in the validation or test partitions.

### 2.2 Temporal Ordering Guarantee

- `∀ t_train ∈ T_train, ∀ t_valid ∈ T_valid, ∀ t_test ∈ T_test: t_train < t_valid < t_test`
- This guarantee is essential for PIT integrity and for preventing look-ahead bias
- If the dataset has fewer than 3 observations, the split cannot be performed; report "insufficient data for partitioning"

### 2.3 Split Sizes

| Minimum dataset size | Training | Validation | Test |
|---------------------|----------|------------|------|
| 3 observations      | 2        | 1          | 0 (cannot split 3 ways with ≥1 each) |
| 10 observations     | 6        | 2          | 2    |
| 20 observations     | 12       | 4          | 4    |
| 100 observations    | 60       | 20         | 20   |
| 1000+ observations  | 600+     | 200+       | 200+ |

If the available dataset does not meet the minimum for the chosen split ratios, report the actual sizes and adjust proportionally (maintaining the 60/20/20 ratio as closely as possible with integer observations).

## 3. Walk-Forward Evaluation

### 3.1 Walk-Forward Procedure

The walk-forward evaluation simulates an expanding window approach:

**Fold 1**:
- Train on T_train_1 (first 60% of data)
- Validate on T_valid_1 (next 20%)
- Test on T_test_1 (last 20%)
- Record regime classifications and metrics

**Fold 2** (if enough data):
- Train on T_train_2 (first 60% + first 20% = 80% of data, i.e., observations 1 through 80%)
- Validate on T_valid_2 (observations 80% through 90%)
- Test on T_test_2 (observations 90% through 100%)

**Fold 3** (if enough data):
- Continue expanding

**General Fold k**:
- Training: observations 1 through (60% + 20%*(k-1)) of the dataset
- Validation: observations (60% + 20%*(k-1)) through (80% + 20%*(k-1))
- Test: observations (80% + 20%*(k-1)) through (100% + 20%*(k-2))

**If insufficient data for multiple folds**: Report results from a single chronological split (training/validation/test as defined in Section 2.1).

### 3.2 Metrics Recorded Per Fold

For each fold, record:

| Metric | Description |
|--------|-------------|
| **Regime distribution** | Fraction of observations in each regime class (e.g., % bullish, % bearish, % neutral, % UNKNOWN) |
| **Transition frequency** | Number of regime transitions per observation window |
| **Regime duration** | Mean and median number of consecutive observations per regime |
| **Classification accuracy vs. baseline** | Fraction of observations where ensemble agrees with each baseline (EMA trend, vol percentile, rule-based) |
| **Confidence statistics** | Mean confidence, fraction of observations with confidence > 0.5, fraction returning UNKNOWN |
| **PIT integrity rate** | Fraction of observations where PIT validation passed (should be 100% if validation step is enforced) |
| **Sample sizes per regime** | Number of observations in each regime class |

### 3.3 Walk-Forward Report Format

Report results across all folds in a table:

| Fold | Training Range | Validation Range | Test Range | Regime Dist. | Transitions | Mean Dur. | Agree_EMA | Agree_Vol | Agree_Rule | Mean Conf. | UNKNOWN % | PIT Pass % |
|------|----------------|------------------|------------|--------------|-------------|-----------|-----------|-----------|------------|------------|-----------|------------|
| 1    | 1-60%          | 61-80%           | 81-100%    | ...          | ...         | ...       | ...       | ...       | ...        | ...        | ...       | ...        |
| 2    | 1-80%          | 81-90%           | 91-100%    | ...          | ...         | ...       | ...       | ...       | ...        | ...        | ...       | ...        |
| ...  | ...            | ...              | ...        | ...          | ...         | ...       | ...       | ...       | ...        | ...        | ...       | ...        |

If only one fold is possible (dataset too small for multiple walk-forward folds), report "single split" and provide the classification table for that split.

## 4. Minimum Sample Requirements

### 4.1 Partition-Level Minimums

| Requirement | Minimum Observations | Rationale |
|-------------|---------------------|-----------|
| **Training partition** | 100 observations with valid inputs | Enough for reliable calibration of μ, σ, thresholds, weights |
| **Validation partition** | 50 observations | Enough for threshold verification without overfitting |
| **Test partition** | 50 observations | Enough for out-of-sample evaluation |
| **Per-regime minimum** | 10 observations | If a regime has fewer than 10 observations, its metrics are reported as "insufficient sample" |

If any partition does not meet its minimum, the classification protocol for that partition must report: "insufficient data for reliable [metric] — N observations (minimum: M)".

### 4.2 Walk-Forward Fold Minimums

| Fold | Training min | Validation min | Test min |
|------|-------------|---------------|---------|
| Single split | 100 | 50 | 50 |
| Fold 2 | 150 (cumulative) | 75 (cumulative) | 75 (cumulative) — but test is new 20% |
| Fold 3 | 200 (cumulative) | 100 (cumulative) | 100 (cumulative) |

**Important**: Cumulative training size means the training set grows each fold; the test set is always the latest 20%.

### 4.3 Minimum Sample for Regime-Specific Analysis

If a specific regime class has fewer than 10 observations in the test partition, its associated metrics (mean confidence, transition frequency, etc.) must be labeled "insufficient sample size" rather than producing potentially misleading numerical results.

**Reporting format**: `"regime_X: Y observations (min: 10) — insufficient sample for analysis"`

## 4.4 Sensitivity Analysis

### 4.4.1 Threshold Perturbation

- Vary each ensemble threshold by ±10% and ±20% from the calibrated values
- Report how the regime distribution changes (e.g., "increasing threshold_high by 10% reduces 'strong bullish' from 15% to 12% of observations")
- Do not adjust thresholds to achieve a desired distribution; report the perturbation results as-is

### 4.4.2 Weight Perturbation

- Vary ensemble component weights (w_trend, w_vol, w_cross) by ±10% from calibrated values
- Renormalize weights to sum to 1 after perturbation
- Report regime distribution changes
- Example: "increasing w_trend from 1/3 to 0.40 and decreasing w_vol from 1/3 to 0.30 shifts regime distribution toward trend-driven classifications"

### 4.4.3 Input Exclusion

- Omit one component at a time from the ensemble
- If trend component omitted: ensemble uses only vol + cross-sectional scores (renormalized weights)
- If vol component omitted: ensemble uses only trend + cross-sectional scores
- If cross-sectional component omitted: ensemble uses only trend + vol scores
- Report how the regime distribution changes when each component is excluded

**Key question**: "Is the ensemble greater than the sum of its parts? Do all three components contribute uniquely to regime classification?"

### 4.4.4 Missing-Data Robustness

- Test with various missing-data scenarios: missing snapshot, insufficient candle history, zero prev_close, K < 5 for volatility percentile
- Report fraction of observations returning UNKNOWN across each partition
- If >30% of observations return UNKNOWN across any partition, document as a significant limitation

### 4.4.5 EMA Period Sensitivity

- Test with EMA periods N = 10, 20, 60 (4H) instead of the calibrated N=20
- Report how regime distribution changes with different EMA lookbacks
- Document which EMA period produces the most stable/consistent classifications

## 5. Threshold Robustness

### 5.1 Calibration-Freeze Protocol

1. **Calibration**: On T_train only, find thresholds (threshold_very_low, threshold_low, threshold_mid, threshold_high) that best separate regimes some objective measure (e.g., maximize silhouette-like separation, or produce a roughly even distribution)
2. **Freeze**: Record the calibrated threshold values; do not adjust them during validation or test
3. **Report**: The exact calibrated threshold values and the calibration method used

### 5.2 Threshold Stability

- Report classification rates under the calibrated thresholds on T_valid and T_test
- If thresholds produce very imbalanced regimes (e.g., 90%+ of observations in "neutral"), document as a limitation
- Do not re-calibrate thresholds to fix imbalance

### 5.3 Threshold Sensitivity (per Section 4.4.1)

- Perturb each threshold by ±10%, ±20%
- Report the range of regime distributions across perturbations
- Example: `"threshold_high perturbation ±10%: strong_bullish ranges from 12% to 18% of observations"`

**Do not select a "best" threshold based on perturbation results.** Report all results.

## 6. Missing-Data Robustness

### 6.1 Missing Scenarios Tested

| Scenario | Description | Expected Action |
|----------|-------------|-----------------|
| Missing universe snapshot | `universe_snapshot is None` | Return `UNKNOWN`; report fraction of such observations |
| Insufficient candle history | `len(filtered_candles) < N+1` for trend/vol inputs | Return `UNKNOWN` for that component; renormalize weights |
| Zero prev_close in volatility | `prev_close == 0` in `_compute_realized_volatility` | Skip that log return; if V < 2, return `UNKNOWN` for vol input |
| K < 5 for volatility percentile | Fewer than 5 prior observations with valid vol | Return `UNKNOWN` for volatility percentile component |
| EMA initialization failure | Fewer than N filtered candles at first observation | `EMA = None` → trend_score = None → weight renormalization |

### 6.2 UNKNOWN Fraction Reporting

For each partition (train, validation, test):

```
UNKNOWN_fraction = number_of_observations_returning_UNKNOWN / total_observations_in_partition
```

Report this fraction for each partition. If `UNKNOWN_fraction > 0.3` in any partition, document as a significant limitation:

> "In the test partition, 37% of observations returned UNKNOWN, primarily due to insufficient candle history. This limits the interpretability of regime classifications for this dataset."

### 6.3 Missing-Data Summary Table

| Partition | Total Observations | UNKNOWN Count | UNKNOWN Fraction | Primary Reason |
|-----------|-------------------|---------------|-----------------|----------------|
| Train     | ...               | ...           | ...             | ...            |
| Validation| ...               | ...           | ...             | ...            |
| Test      | ...               | ...           | ...             | ...            |

## 7. Validation Protocol Summary Table

| Component | Specification |
|-----------|--------------|
| **Baselines** | EMA trend, vol percentile, rule-based trend+vol, proposed ensemble |
| **Chronological splits** | 60% train / 20% validation / 20% test (strictly chronological) |
| **Walk-forward** | Expanding window; report per-fold results; single split if data too small |
| **Minimum samples** | Train: 100; Valid: 50; Test: 50; Per-regime: 10 |
| **Threshold robustness** | Calibrated on T_train; frozen; perturb ±10%/±20%; report distribution changes |
| **Missing-data robustness** | Test K < 5, missing snapshot, zero prev_close, insufficient candles; report UNKNOWN fractions |
| **Sensitivity analysis** | Threshold perturbation, weight perturbation, input exclusion, EMA period sensitivity |
| **PIT integrity** | Pre-classification validation step; 100% pass rate expected; failures → UNKNOWN |
| **Output format** | classification, confidence, status (provisional/confirmed), observation_ts_ms, input_completeness, provenance |

## 7. Validation Protocol — Final Checklist

Before any regime classification results are considered valid, all of the following must be satisfied:

- [ ] Chronological splits are strictly enforced (no shuffling, no look-ahead)
- [ ] Training partition used only for calibration (μ, σ, thresholds, weights)
- [ ] Validation partition used for threshold verification (not optimization)
- [ ] Test partition is truly out-of-sample (latest chronologically)
- [ ] Walk-forward folds (if multiple) have expanding training sets and latest test sets
- [ ] Minimum sample sizes met per partition and per regime
- [ ] Thresholds calibrated on T_train only; frozen for T_valid and T_test
- [ ] Threshold perturbation results reported (no re-calibration based on perturbations)
- [ ] Missing-data robustness tested; UNKNOWN fractions reported per partition
- [ ] PIT validation step passed for 100% of classification observations (or failure rate documented)
- [ ] Baseline classifiers specified and their agreement with ensemble reported
- [ ] Sensitivity analysis results (threshold, weight, input exclusion, EMA period) reported
- [ ] No strategy optimization or profitability claims made
- [ ] Regime classifier evaluated as market-state measurement system, not profitability model

---
*The regime classifier must first be validated as a market-state measurement system, independently of strategy profitability. All threshold, weight, and parameter calibration uses training-partition data only and is frozen before out-of-sample evaluation.*