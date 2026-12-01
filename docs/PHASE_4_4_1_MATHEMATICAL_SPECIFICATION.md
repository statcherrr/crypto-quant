# Phase 4.4.1: Mathematical Specification

## Objective

Provide explicit mathematical definitions for all regime inputs, component scores, and ensemble aggregation. Every feature must use only information available at the classification timestamp. No future candle data, future universe snapshots, or forward-filled unavailable funding data.

This file expands Section 5 of the Phase 4.4.1 regime methodology into its own standalone specification.

## 1. Indexing Conventions

| Symbol | Meaning |
|--------|---------|
| `t` | Observation timestamp (ms), at or before which all inputs are computed |
| `T` | Total available observations in dataset |
| `T_train` | Training partition observations (first chronologically) |
| `T_valid` | Validation partition observations |
| `T_test` | Test partition observations (last chronologically) |
| `N` | Lookback period in candle count (20 or 60 for 4H lookbacks) |
| `M` | Number of assets in universe at time t (from snapshot with `generated_at_ms <= t`) |
| `S` | Set of assets in universe at time t: `S = {s : universe_snapshot["generated_at_ms"] <= t}` |
| `candles_t` | Filtered candle set: `{c : c.open_time_ms <= t}` (only completed 4H candles) |
| `α` | EMA smoothing factor: `α = 2 / (N + 1)` for EMA period N |
| `I(·)` | Indicator function: `I(condition) = 1` if true, `0` if false |
| `sign(x)` | Sign function: `1` if `x > 0`, `-1` if `x < 0`, `0` if `x = 0` |
| `Φ` | Cumulative distribution function for normal distribution (used in percentile scoring) |

**All timestamps are milliseconds since epoch**. `observation_ts_ms` is the definitive timestamp for the classification.

## 2. Rolling Returns

### 2.1 Definition

```
r_t(N) = (close_t - close_{t-N}) / close_{t-N}
```

where:
- `close_t` = close price of the 4H candle whose `open_time_ms <= t` and is the **most recent** such candle available at time t
- `close_{t-N}` = close price of the N-th preceding filtered candle (i.e., the candle at position `len(candles_t) - N` in the filtered list, 1-indexed)
- `N` ∈ {20, 60} (corresponding to 80-hour and 240-hour lookbacks, matching Phase 4.3 momentum lookbacks)

### 2.2 Filtering Requirements

Only candles with `open_time_ms <= t` are included:
```
candles_t = [c for c in all_candles if c["open_time_ms"] <= t]
```

If `len(candles_t) < N + 1`: `r_t(N) = None` (insufficient data — same guard as Phase 4.3 `_compute_historical_return()`).

### 2.3 Point-in-Time Guarantee

```
∀ c ∈ candles_t: c.open_time_ms <= observation_ts_ms
```

No future candles. No incomplete candles at the observation timestamp.

## 3. Realized Volatility

### 3.1 Definition

```
σ_t(N) = sqrt( (1 / (N-1)) * Σ_{i=1}^{N} (log(c_i / c_{i-1}))^2 )
```

where the summation uses N log returns from N+1 consecutive filtered candles:

```
log_return_i = log(c_i / c_{i-1})   for i = 1, ..., N
```

with `c_0` being the oldest candle in the window and `c_N` being the most recent.

**Only entries where `prev_close > 0` are included in the log return computation.** If `prev_close == 0`, that log return is skipped (existing guard in Phase 4.3 `_compute_realized_volatility()`). The denominator `N-1` is adjusted downward for skipped entries, or if too many are skipped, `σ_t(N) = None`.

### 3.2 Alternative: Maximum-N Definition

If the number of valid (prev_close > 0) log returns is `V < N`, then either:

- **Option A**: `σ_t(N) = sqrt( (1 / (V-1)) * Σ_{valid i} (log(c_i / c_{i-1}))^2 )` — reduce N to V
- **Option B**: `σ_t(N) = None` — insufficient valid returns

The methodology specifies **Option A** when `V >= 2`, otherwise **Option B**.

### 3.3 Point-in-Time Guarantee

```
∀ i: the i-th candle in the window satisfies candles_t[i].open_time_ms <= observation_ts_ms
```

### 3.4 Example Calculation

Given 6 filtered candles with closes [100, 102, 101, 105, 103, 108] and N=5:

```
log returns: log(102/100), log(101/102), log(105/101), log(103/105), log(108/103)
all prev_close > 0 → 5 valid returns
σ_t(5) = sqrt( (1/4) * (log(102/100)^2 + log(101/102)^2 + log(105/101)^2 + log(103/105)^2 + log(108/103)^2) )
```

## 4. Volatility Percentile

### 4.1 Definition

Given observed realized volatilities from prior observation timestamps:

```
σ_1, σ_2, ..., σ_K  (K = number of prior observations with valid volatility)
```

the volatility percentile at time t is:

```
percentile_t = (1 + Σ_{i=1}^{K} I(σ_i < σ_t)) / (K + 1) * 100
```

where:
- `σ_t` = current realized volatility at time t (computed as in Section 3)
- `I(·)` = indicator function
- The formula uses **1-based ranking**: the smallest volatility gets percentile = 1/(K+1) * 100, the largest gets K/(K+1) * 100

### 4.2 Historical Distribution Scope

- `σ_1, ..., σ_K` are realized volatilities from **previous observation timestamps only**
- **Strictly**: `t_i < t` (all prior observations must be before the current observation timestamp)
- No look-ahead: future volatilities are not included in the historical distribution
- The prior observations are the most recent K observations with valid volatility (not necessarily contiguous if some return None)

### 4.3 Minimum K Requirement

- If `K < 5`: return `UNKNOWN` for volatility percentile (insufficient historical distribution)
- If `K >= 5`: compute percentile as above

### 4.4 Example

K = 7 prior observations with volatilities [0.02, 0.03, 0.025, 0.04, 0.028, 0.035, 0.032]
Current σ_t = 0.03

```
I(0.02 < 0.03) = 1
I(0.03 < 0.03) = 0  (not strictly less)
I(0.025 < 0.03) = 1
I(0.04 < 0.03) = 0
I(0.028 < 0.03) = 1
I(0.035 < 0.03) = 0
I(0.032 < 0.03) = 0

count = 3

percentile = (1 + 3) / (7 + 1) * 100 = 4/8 * 100 = 50th percentile
```

## 5. EMA Slope

### 5.1 EMA Definition

```
EMA_t = α * close_t + (1 - α) * EMA_{t-1}
```

where:
- `α = 2 / (N + 1)` for EMA period N (e.g., N=20 → α = 2/21; N=60 → α = 2/61)
- `close_t` = close price of the most recent filtered candle at time t (same `candles_t` as Section 2)
- `EMA_{t-1}` = EMA at the previous observation timestamp (not necessarily t-1 ms; at the previous classification timestamp)

### 5.2 Initialization

- `EMA_{t_first}` = simple SMA of the first N filtered closes at the first observation timestamp
- Subsequent: `EMA_t = α * close_t + (1 - α) * EMA_{t-1}`

If fewer than N filtered candles exist at the first observation, `EMA_t = None`.

### 5.3 EMA Slope

```
EMA_slope_t = (EMA_t - EMA_{t-1}) / |EMA_{t-1}|
```

if `EMA_{t-1} ≠ 0`; if `EMA_{t-1} == 0`, `EMA_slope_t = 0` (or `None`, depending on convention).

### 5.4 Point-in-Time Guarantee

All EMA computation uses only candles with `open_time_ms <= observation_ts_ms`. The EMA state is carried forward across classification timestamps but is itself a result of PIT-filtered data only.

## 6. Trend Strength

### 6.1 Definition

```
trend_strength_t = | Σ_{i=t-N}^{t-1} sign(close_{i+1} - close_i) | / N
```

where the sum runs over N consecutive filtered candle intervals:

```
for j = 0, ..., N-1:
    sign_j = sign(close_{t - N + 1 + j} / close_{t - N + j})
```

**Only using filtered candles** with `open_time_ms <= observation_ts_ms`.

### 6.2 sign Function

```
sign(x) =  1  if x > 0
        -1  if x < 0
         0  if x = 0
```

 applied to price ratio `close_{i+1} / close_i`:
- `sign > 0` → price increased (bullish interval)
- `sign < 0` → price decreased (bearish interval)
- `sign = 0` → price unchanged (neutral interval)

### 6.3 Range

`trend_strength_t ∈ [0, 1]`

- `0` = completely ranging (all intervals have `sign = 0` or equal up/down)
- `1` = perfectly trending (all intervals have the same non-zero sign)

### 6.4 Example

N = 5, 5 filtered candle intervals with close changes: +, +, 0, +, -

```
signs: +1, +1, 0, +1, -1
sum = +1 +1 +0 +1 -1 = +2
|sum| = 2
trend_strength = 2/5 = 0.4
```

## 7. Market Breadth

### 7.1 Definition

```
breadth_t = (1 / M) * Σ_{s ∈ S} I(return_s > 0)
```

where:
- `M` = `|S|` = number of assets in the universe at time t (from snapshot with `generated_at_ms <= observation_ts_ms`)
- `S` = universe asset set at time t
- `return_s` = historical return of asset s, computed with PIT filtering (same formula as Phase 4.3 `_compute_historical_return()` with lookback N)
- `I(·)` = indicator function: `1` if `return_s > 0`, `0` otherwise

### 7.2 Asset Return Computation

For each asset `s ∈ S`:
```
return_s = (close_s,t - close_s,t-N) / close_s,t-N
```
where the rolling return uses asset s's own filtered candles with `open_time_ms <= observation_ts_ms`. If asset s has fewer than N+1 filtered candles, `return_s = None` and is **excluded** from the breadth computation (both from M and from the summation).

### 7.3 Range

`breadth_t ∈ [0, 1]`
- `1` = all assets in universe have positive returns
- `0` = no assets in universe have positive returns
- `0.5` = half the universe has positive returns, half have negative or zero

### 7.4 Minimum Asset Requirement

If `M < 3`: return `UNKNOWN` for market breadth (too few assets for meaningful cross-sectional measurement).

## 8. Cross-Sectional Dispersion

### 8.1 Definition (IQR)

```
dispersion_t = Q3 - Q1  of  {return_s : s ∈ S, return_s is valid}
```

where:
- The set includes only assets with valid return scores (fewer than N+1 filtered candles → `return_s = None` → excluded)
- Q1 = 25th percentile of the valid return values
- Q3 = 75th percentile of the valid return values
- If fewer than 3 assets have valid returns, `dispersion_t = UNKNOWN`

### 8.2 Definition (stddev)

As alternative:
```
dispersion_t = stddev({return_s : s ∈ S, return_s is valid})
```
using the standard sample standard deviation (ddof=1).

If fewer than 2 assets have valid returns, `dispersion_t = UNKNOWN`.

### 8.3 Range

- IQR: `dispersion_t >= 0`; typically small (e.g., 0.01-0.05 for stable markets) or large (e.g., 0.2-0.5 for highly dispersed markets)
- stddev: can be any non-negative value; relative comparison across timestamps is more meaningful than absolute values

### 8.4 Usage

High dispersion → "cross-sectional dispersion" regime
Low dispersion → "low dispersion" regime

## 9. Regime Component Scores

Each of the three regime dimensions (trend, volatility, cross-sectional) produces a component score that is z-scored using training-partition statistics.

### 9.1 Component Inputs (pre-z-score)

- **Trend component**: `trend_input_t = trend_strength_t` (from Section 6, range [0,1])
- **Volatility component**: `vol_input_t = σ_t(N)` (from Section 3, in price-change units; or `percentile_t` from Section 4 if preferred)
- **Cross-sectional component**: `cross_input_t = breadth_t` (from Section 7, range [0,1]) or `dispersion_t` (from Section 8)

### 9.2 Z-Scoring (Training-Partition Calibration)

```
component_score_t = (component_input_t - μ_training) / σ_training
```

where:
- `μ_training` = mean of `component_input` across all training-partition observations (T_train)
- `σ_training` = standard deviation of `component_input` across T_train
- **Frozen**: μ and σ are computed once on T_train and not recomputed on validation/test

### 9.3 Special Cases

- If `σ_training = 0` (no variation in training): `component_score_t = 0` (no information; treat as neutral)
- If `component_input_t = None` (insufficient data): `component_score_t = None` → ensemble returns UNKNOWN

### 9.4 Final Component Scores (used in ensemble)

- `trend_score_t` = z-scored trend strength
- `vol_score_t` = z-scored realized volatility (or volatility percentile, consistently one or the other)
- `cross_score_t` = z-scored market breadth or dispersion (consistently one or the other)

## 10. Ensemble Regime Score

### 10.1 Weighted Sum

```
ensemble_score_t = w_trend * trend_score_t + w_vol * vol_score_t + w_cross * cross_score_t
```

where:
- `w_trend + w_vol + w_cross = 1` (weights fixed after training calibration)
- **Default weights** (before calibration): `w_trend = w_vol = w_cross = 1/3`

### 10.2 Weight Calibration (Training Partition Only)

- Compute component scores for all `t ∈ T_train`
- Use regression or optimization (frozen after training) to find weights that best separate regimes
- **Constraint**: Weights must not be optimized during validation/test phase
- **Report**: Final weights after calibration, with description of calibration method

### 10.3 Component Incompatibility

- If `trend_score_t = None` (insufficient data for trend input), set `w_trend = 0` for this observation
- If `vol_score_t = None`, set `w_vol = 0`
- If `cross_score_t = None`, set `w_cross = 0`
- If all three are None: `ensemble_score_t = None` → return `UNKNOWN`
- Remaining weights are renormalized: `w'_i = w_i / (1 - sum_of_none_weights)`

### 10.4 Regime Classification from Ensemble Score

The ensemble score maps to regime classifications via thresholds (calibrated on training, frozen before evaluation):

```
if ensemble_score_t > threshold_high:   classification = "strong bullish" (or "high vol" / "high dispersion")
elif ensemble_score_t > threshold_mid:  classification = "weak bullish" (or "medium vol" / "medium dispersion")
elif ensemble_score_t > threshold_low:  classification = "neutral" (or "low vol" / "low dispersion")
elif ensemble_score_t > threshold_very_low: classification = "weak bearish" (or "low vol" / "low dispersion")
else:                                   classification = "strong bearish" (or "very low vol" / "very low dispersion")
```

If `ensemble_score_t = None`: classification = `UNKNOWN`.

### 10.5 Threshold Specification

Thresholds are calibrated on training data and **frozen** before evaluation:
- `threshold_high > threshold_mid > threshold_low > threshold_very_low`
- Typical values (after calibration, not prescriptive): 
  - `threshold_very_low = -0.5`, `threshold_low = -0.2`, `threshold_mid = 0.2`, `threshold_high = 0.5`
- **Do not optimize thresholds** to achieve a desired regime distribution
- Report threshold values and their training-partition derivation

## 11. Classification Confidence

```
confidence_t = input_completeness * f(|ensemble_score_t - nearest_threshold|)
```

where:
- `input_completeness` = fraction of required inputs available at time t
  - = (number of non-None component scores) / 3
  - e.g., if trend_score is None but vol_score and cross_score are valid: input_completeness = 2/3
- `f(d)` = monotonically increasing function of distance to nearest threshold
  - e.g., `f(d) = min(1, d / 0.5)` — each 0.5 unit of distance to threshold caps at confidence 1
- **Minimum completeness**: if `input_completeness < 0.75`, set `confidence_t = 0` and `classification = UNKNOWN`

### 11.1 Confidence Scale

| input_completeness | |ensemble_score - threshold| | confidence |
|-------------------|--------------------------|--------|
| 1.0 (all 3 inputs) | ≥ 0.5 | 1.0 |
| 1.0 | 0.2 – 0.5 | 0.5 – 1.0 |
| 1.0 | < 0.2 | 0.8 – 1.0 |
| 0.67 (2 of 3) | — | 0 (→ UNKNOWN) |
| 0.33 (1 of 3) | — | 0 (→ UNKNOWN) |
| 0.0 (0 of 3) | — | 0 (→ UNKNOWN) |

## 12. Point-in-Time Integrity in Mathematical Definitions

Every section (2–11) enforces:

```
∀ inputs used in computation: the input's timestamp ≤ observation_ts_ms
```

Specific enforcement per section:
- **Section 2 (Rolling returns)**: `candles_t = {c : c.open_time_ms <= t}`; if `len(candles_t) < N+1` → None
- **Section 3 (Realized volatility)**: Only `prev_close > 0` entries included; skipped entries reduce effective N
- **Section 4 (Volatility percentile)**: Only prior observations with `t_i < t` included; K < 5 → UNKNOWN
- **Section 5 (EMA slope)**: EMA uses only filtered candles; initialization with SMA if < N candles
- **Section 6 (Trend strength)**: Only filtered candle intervals; sign function on price ratios
- **Section 7 (Market breadth)**: Only assets from snapshot with `generated_at_ms <= t`; assets without sufficient history excluded
- **Section 8 (Cross-sectional dispersion)**: Only assets with valid return scores included; M < 3 → UNKNOWN
- **Section 9 (Component scores)**: z-scoring uses training-partition μ and σ only; None inputs → None scores
- **Section 10 (Ensemble score)**: None component scores → weight renormalization; all None → UNKNOWN
- **Section 11 (Confidence)**: input_completeness < 0.75 → confidence = 0, classification = UNKNOWN

**Formal PIT Predicate**:

```
PIT(t, observation_ts_ms) ≡ (∀ input_i: input_i.timestamp ≤ observation_ts_ms)
```

All computations must satisfy `PIT(t, observation_ts_ms)` or the result is `UNKNOWN` / `None`.

## 13. Absence of Future Data

**Hard constraint**: No input, normalization parameter, threshold, or weight may use information from timestamps `> observation_ts_ms`.

- Rolling lookbacks use only past candles
- Volatility percentiles use only prior observations (strictly before current t)
- EMA initialization and updates use only past closes
- Training-partition μ, σ, thresholds, weights are computed from T_train only (chronologically before evaluation)
- No forward-filling of any kind
- If any rule would require future data, the classification returns `UNKNOWN`

**Violation consequence**: The methodology is invalidated; the classification must not be produced.

## 14. 1D Confirmation and 1H Data

### 14.1 1D Confirmation

A 4H regime classification is **provisional** until 1D confirmation:

```
1D_confirmation(t) = 
  "confirmed"  if ≥ majority of 4H observations within the 1D window [t - 24h, t] 
                 support the same 4H regime classification
  "provisional" otherwise
```

The 1D window includes all 4H candles with `open_time_ms ∈ [t - 86400000, t]` (i.e., exactly 6 candles for 4H timeframe, though the exact count depends on market hours).

### 14.2 1H Data Exclusion from Initial Engine

- The **initial regime engine** (Phase 4.4.1) **excludes 1H data**
- Regime classification uses only 4H confirmed candles with `open_time_ms <= observation_ts_ms`
- 1H data may be incorporated in Phase 4.4.2 as an optional refinement
- **If 1H data is incidentally available**: it must still respect PIT: `open_time_ms_1H <= observation_ts_ms`

### 14.2 Classification Output Format

```json
{
  "classification": "strong_bullish|weak_bullish|neutral|weak_bearish|strong_bearish|UNKNOWN",
  "status": "provisional|confirmed",   // based on 1D confirmation
  "observation_ts_ms": t,
  "confidence": float in [0, 1],
  "input_completeness": float in [0, 1],
  "provenance": {
    "pithostamp": t,
    "snapshot_validity": generated_at_ms <= t,
    "feature_sources": ["trend","volatility","cross-sectional"],
    "calibration_version": "train_partition_v1"
  }
}
```

## 15. Summary of Mathematical Definitions

| Definition | Section | Key Constraint |
|------------|---------|----------------|
| Rolling returns | 2 | `open_time_ms <= t`; `len >= N+1` required |
| Realized volatility | 3 | `prev_close > 0` guard; ddof=1; V >= 2 required |
| Volatility percentile | 4 | K >= 5 prior observations; `t_i < t` (strictly before) |
| EMA slope | 5 | `α = 2/(N+1)`; EMA state carried forward PIT |
| Trend strength | 6 | Only filtered intervals; range [0,1] |
| Market breadth | 7 | Assets from snapshot `generated_at_ms <= t`; M >= 3 required |
| Cross-sectional dispersion | 8 | IQR or stddev; valid returns only; M >= 3 (IQR) or >= 2 (stddev) required |
| Component scores | 9 | Z-scored with training μ,σ; frozen after calibration |
| Ensemble score | 10 | Weighted sum; weights calibrated on training only; thresholds frozen |
| Classification confidence | 11 | input_completeness * distance_to_threshold; < 0.75 completeness → UNKNOWN |
| PIT integrity | 12 | Predicate satisfied throughout; else UNKNOWN |
| 1D confirmation | 14 | Majority of 4H within 1D window |
| 1H exclusion | 14.2 | Initial engine excludes 1H; may be Phase 4.4.2 |

---
*All mathematical definitions must be implemented with the PIT predicate satisfied at every step. Any violation results in `UNKNOWN` output, not an error or forward-filled substitute.*