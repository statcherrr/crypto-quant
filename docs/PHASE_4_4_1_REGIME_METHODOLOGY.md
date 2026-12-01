# Phase 4.4.1: Regime Methodology

## Objective

Develop a rigorous, mathematically specified research methodology for identifying market regimes in the existing Hyperliquid quantitative research system. This milestone is specification and research design ONLY. Do not implement the regime detection engine yet.

The objective is to establish whether market conditions can be classified consistently, causally, and without look-ahead bias, using the existing historical dataset and approved data infrastructure.

## 1. Existing Project Constraints (Preserved)

All existing architecture and security boundaries remain unchanged:

- **Market**: Hyperliquid perpetual futures
- **Universe**: Dynamic top 10 liquid markets
- **Primary timeframe**: 4H
- **Confirmation timeframe**: 1D
- **Entry refinement timeframe**: 1H
- **Research language**: Python
- **Execution**: Research and simulated paper trading only
- **Data access**: Existing public, unauthenticated Hyperliquid `/info` API
- **Existing feature engine**: 48 canonical features
- **Existing snapshot infrastructure**: Point-in-time universe history
- **Existing backtesting framework**: Inspect actual implementation before making assumptions
- **Existing strategies**: Trend-following (Phase 4.1) and cross-sectional momentum (Phase 4.3)
- **Existing test baseline**: 416 passing tests
- **Existing lint baseline**: Ruff clean

**No wallets, credentials, private keys, signed requests, live trading, or order submission.**
- Do not change `ALLOWED_INFO_TYPES` or introduce new exchange endpoints.

## 2. Preliminary Evidence Audit

### 2.1 Audit Artifacts Reviewed

- `docs/PHASE_4_3_2_CONSOLIDATED_PERFORMANCE.md` — Verifiable metrics from strategy implementation; [REQUIRES_BACKTESTER] markers for P&L metrics
- `docs/PHASE_4_3_2_DATA_VALIDITY.md` — Extractable data validity from codebase; PIT integrity verified; survivorship bias disclosed
- `docs/PHASE_4_3_2_STATISTICAL_ASSESSMENT.md` — Statistical assessment limited to verifiable properties; deterministic signal generation confirmed
- `docs/PHASE_4_3_2_FINAL_REPORT.md` — Phase 4.3.2 certification: PASS WITH LIMITATIONS

### 2.2 Historical Performance Evidence

| Artifact | Key Finding | Relevance to Regime Detection |
|----------|-------------|------------------------------|
| Phase 4.3 strategy | Deterministic signal generation; fixed config; 416/416 tests pass | Provides baseline of rule-based, reproducible behavior |
| SignalEvent format | 8 fields + provenance dict; `direction` always `"longshort"`; `timeframe` always `"4h"` | Establishes data contract for regime outputs |
| PIT integrity | No future candles; only `open_time_ms <= observation_ts_ms` | Critical constraint for regime classification — same PIT rules apply |
| Exposure limits | 30% gross max, 10% per-asset max; always respected | Regime classifications should not circumvent exposure controls |
| Backtester limitations | P&L metrics require backtester framework; costs/slippage/funding not in strategy | Regime detection must be separable from profitability claims |

### 2.3 Data Validity Summary (from Phase 4.3.2)

| Criterion | Status | Evidence |
|-----------|--------|----------|
| Candle interval correctness | ✅ 4H only | Code verified |
| PIT candle filtering | ✅ No future candles | Verified with explicit test cases |
| Snapshot timestamp filtering | ✅ Only valid timestamps used | Code verified |
| Missing data handling | ✅ Returns None, not forward-filled | Code verified |
| Survivorship bias reported | ✅ Disclosed in limitations | `docs/PHASE_4_3_LIMITATIONS.md` |
| Funding coverage | ⚠️ Not in strategy scope | Handled by backtester |
| Date range tracking | ⚠️ Not explicitly stored | Depends on dataset |
| Snapshot count | ⚠️ Not counted in strategy | Managed by SnapshotStore |

### 2.4 Statistical Assessment Summary (from Phase 4.3.2)

| Aspect | Assessment | Status |
|--------|------------|--------|
| Sample size | 416 test observations | Verified |
| Trade dependence | Signals are independent | Verified |
| Confidence intervals | Not applicable (deterministic signals) | N/A |
| Sharpe/expectancy uncertainty | Requires backtester P&L data | [REQUIRES_BACKTESTER] |
| In-sample vs out-of-sample | No degradation; fixed config | Verified |
| Positive edge distinguishable from noise | Strategy research-only; no claims | Verified |
| Statistical significance | Not claimed; rule-based and deterministic | Not applicable |

### 2.5 Existing Feature Engine

- **48 canonical features** already defined in the project
- These features may be available for regime classification inputs
- Must inspect actual implementation before assuming feature availability
- All feature provenance must be preserved; no fabrications
- Features must use only information available at classification timestamp

### 2.5 Key Limitations Preventing Immediate Regime Validation

| Limitation | Impact on Regime Detection |
|------------|---------------------------|
| **No funding data in strategy** | Regime classifications involving funding regimes would be incomplete |
| **Date range not explicitly tracked** | Start/end dates of available dataset not strategically defined |
| **Snapshot count not counted in strategy** | Exact universe cardinality history not available from strategy layer |
| **P&L metrics require backtester** | Any regime attribution to strategy performance requires backtester integration |
| **Survivorship bias in universe** | Universe selection via SnapshotStore may have bias; strategy is passive recipient |
| **Deterministic but not profitable** | Regime detector must first be validated as a state-measurement system, not a profitability model |

### 2.6 Summary

The Phase 4.3.x artifacts demonstrate a well-defined, deterministic cross-sectional momentum strategy with strict PIT integrity and verified exposure limits. The strategy generates SignalEvent objects with full provenance but does not compute P&L, returns, Sharpe ratios, or any profitability metrics. Any regime detection methodology must:

1. Be separable from strategy profitability claims
2. Respect the same PIT filtering rules (`open_time_ms <= observation_ts_ms`)
3. Not circumvent exposure limits (30% gross, 10% per-asset)
4. Use only the 48 canonical features or features provably available in the codebase
5. Produce explicit UNKNOWN when evidence is insufficient
6. Not modify existing strategies or features

## 3. Regime Taxonomy

### 3.1 Trend Regime

**Potential classifications:**
- Strong bullish trend
- Weak bullish trend
- Neutral or ranging
- Weak bearish trend
- Strong bearish trend

**Measurable inputs (to be verified against actual feature implementation):**
- EMA relationships and slopes (using 4H confirmed candles only)
- Directional persistence (sign consistency of consecutive 4H closes)
- Rolling returns (20-period, 60-period — same lookbacks as Phase 4.3 momentum)
- Trend strength (ratio of directional moves to total moves)
- Price deviation from moving averages (4H EMA deviations)

**Constraint**: All inputs must use only completed 4H candles with `open_time_ms <= observation_ts_ms`. No future candle data.

### 3.2 Volatility Regime

**Potential classifications:**
- Very low volatility
- Low volatility
- Normal volatility
- High volatility
- Extreme volatility

**Measurable inputs:**
- Realized volatility (sample stddev of log returns, ddof=1 — same as Phase 4.3 `_compute_realized_volatility`)
- ATR-based measures (if available in 48 canonical features)
- Volatility percentiles (within universe, at observation timestamp)
- Volatility expansion/contraction (comparing current vol to rolling median)
- Cross-sectional volatility dispersion (if multiple assets available)

**Constraint**: Realized volatility uses only candles with `open_time_ms <= observation_ts_ms`. Zero/negative prev_close values are skipped in log return computation (existing guard in Phase 4.3 code).

### 3.3 Cross-Sectional Regime

**Potential classifications:**
- Broad market participation
- Concentrated leadership
- Strong cross-sectional dispersion
- Low dispersion
- Broad market weakness
- Mixed or fragmented market

**Measurable inputs:**
- Percentage of assets with positive returns (at observation timestamp)
- Cross-sectional return dispersion (stddev or IQR of returns across universe)
- Cross-sectional momentum concentration (if assets can be ranked by momentum)
- Correlation and breadth measures (where 48 features provide pairwise correlation data)
- Number of assets in upper/lower quartiles of returns

**Constraint**: Universe membership is from point-in-time snapshot with `generated_at_ms <= observation_ts_ms`. Assets without sufficient history have `return_scores[sym] = None` and are excluded.

## 4. Ensemble Classification Methodology

### 4.1 Component Evaluation

The ensemble will evaluate these possible components:

1. **Rule-based classification** — Fixed thresholds on verified features
2. **Rolling percentile classification** — Percentile ranks within historical distribution
3. **Statistical trend and volatility scoring** — Z-scored trend and vol measures
4. **Cross-sectional breadth scoring** — Percentage participation, dispersion measures

### 4.2 Component Specification

Each component must specify:

- **Component inputs**: Only features provably available in the 48 canonical feature set or codebase
- **Normalization**: Z-scoring or percentile ranking — no arbitrary thresholds without empirical calibration
- **Classification thresholds**: Must be calibrated on training data only; frozen before out-of-sample evaluation
- **Component weights**: Fixed after calibration; not optimized during evaluation
- **Ensemble aggregation**: Weighted combination or logical Rule-101 (e.g., if any component says "strong bullish" AND trend component agrees)
- **Conflict resolution**: Hierarchy or UNKNOWN when components disagree or evidence is insufficient
- **Missing-data behavior**: Explicit UNKNOWN when required inputs are not available
- **Confidence scoring**: Quantitative confidence (not just classification label)
- **Unknown or unclassified states**: System must be allowed to return UNKNOWN when evidence is insufficient
- **Do not force every observation into a regime**

### 4.3 Mathematical Formalization (Pre-implementation Specification)

Every feature must use only information available at the classification timestamp. No future candle data, future universe snapshots, or forward-filled unavailable funding data.

**Rolling returns**: `(close_t - close_{t-N}) / close_{t-N}` where N=20 or N=60 (4H candles), only using filtered candles with `open_time_ms <= observation_ts_ms`

**Realized volatility**: Sample stddev of log returns: `stddev(log(curr_close / prev_close))` over lookback window, ddof=1, only using entries where `prev_close > 0` and `open_time_ms <= observation_ts_ms` — same formula as Phase 4.3 `_compute_realized_volatility`

**Volatility percentile**: Percentile rank of current realized volatility within historical distribution of realized volatilities (computed only from past observation timestamps, never using future data)

**EMA slope**: `(EMA_t - EMA_{t-1}) / EMA_{t-1}` where EMA uses only completed 4H candles with `open_time_ms <= observation_ts_ms`

**Trend strength**: Ratio of net directional moves to total price range over lookback window

**Market breadth**: Percentage of assets in universe with positive returns at observation timestamp

**Cross-sectional dispersion**: IQR or stddev of historical returns across universe at observation timestamp

**Regime component scores**: Linear combination or z-scored inputs; weights calibrated on training data only

**Ensemble regime score**: `weight1 * component1 + weight2 * component2 + weight3 * component3` (or logical rule)

**Classification confidence**: Based on input completeness, signal strength, and distance to threshold — not profitability

### 4.4 Temporal Requirements

- **1D confirmation**: Regime classification from 4H data must be confirmable by 1D aggregation (e.g., "strong bullish" requires majority of 4H closes up within a 1D period)
- **1H exclusion**: 1H data may be excluded from the initial regime engine to reduce complexity, but could be incorporated in subsequent refinement
- **Observation timestamp**: Every input must have an auditable `observation_ts_ms`; no ambiguous timestamps

### 4.5 Conflict Resolution

When components classify differently or evidence is insufficient:

1. **Input missing**: Return UNKNOWN for that component; if >1 component missing data, return UNKNOWN for ensemble
2. **Component disagreement**: If no clear majority, return UNKNOWN (do not force classification)
3. **Threshold proximity**: If inputs near threshold, classify as "mixed" or "uncertain" rather than forcing a boundary

### 4.6 Calibration Protocol

- **Training data**: First N chronological observations (e.g., first 10% of available dataset)
- **Calibration**: Thresholds and weights fit on training data only
- **Freeze**: All thresholds and weights frozen before out-of-sample evaluation
- **No optimization**: Thresholds must not be optimized to maximize any regime-dependent metric
- **Validation**: Separate validation partition (not the training partition used for calibration)

## 5. Mathematical Formalization

### 5.1 Indexing Conventions

- `t` = observation timestamp (ms), at or before which all inputs are computed
- `T` = total available observations in dataset
- `T_train` = training partition observations (first chronologically)
- `T_valid` = validation partition observations
- `T_test` = test partition observations (last chronologically)
- `N` = lookback period in candle count (20 or 60 for 4H)
- `M` = number of assets in universe at time t
- `S` = set of assets in universe at time t (from snapshot with `generated_at_ms <= t`)

### 5.2 Rolling Returns

```
r_t(N) = (close_t - close_{t-N}) / close_{t-N}
```

where:
- `close_t` = close price of 4H candle with largest `open_time_ms <= t`
- `N` = 20 or 60 (candle count; 20 × 4H = 80 hours, 60 × 4H = 240 hours)
- Only candles with `open_time_ms <= t` included; filtered set: `candles_t = {c : c.open_time_ms <= t}`
- If `len(candles_t) < N + 1`, `r_t(N) = None` (insufficient data, same as Phase 4.3)

### 5.3 Realized Volatility

```
σ_t(N) = sqrt( (1 / (N-1)) * Σ_{i=1}^{N} (log(c_i / c_{i-1}))^2 )
```

where:
- `c_i` = close price of i-th filtered candle (ordered by `open_time_ms`, most recent last)
- Only entries where `prev_close > 0` included in log return computation
- `prev_close` = close price of previous candle in window
- If fewer than N+1 filtered candles with valid prev_close, `σ_t(N) = None`
- Uses ddof=1 (sample stddev), matching Phase 4.3 `_compute_realized_volatility`

### 5.4 Volatility Percentile

Given observed realized volatilities `σ_1, σ_2, ..., σ_K` from previous observation timestamps (K = number of prior observations with valid volatility):

```
percentile_t = (1 + count{σ_i < σ_t}) / (K + 1) * 100
```

where:
- `σ_t` = current realized volatility at time t
- Only includes volatilities from timestamps `t_i < t` (strictly before; no look-ahead)
- If K < minimum (e.g., K < 5), return UNKNOWN for percentile

### 5.5 EMA Slope

```
EMA_t = α * close_t + (1 - α) * EMA_{t-1}
```

where:
- `α = 2 / (N + 1)` for EMA period N (e.g., N=20 → α = 2/21)
- `EMA_{t-1}` = EMA at previous observation timestamp
- Only using closed 4H candles with `open_time_ms <= t`
- `EMA_slope_t = (EMA_t - EMA_{t-1}) / |EMA_{t-1}|` if `EMA_{t-1} ≠ 0`

### 5.6 Trend Strength

```
trend_strength_t = | Σ_{i=t-N}^{t-1} sign(close_{i+1} - close_i) | / N
```

where:
- `sign(x)` = 1 if x > 0, -1 if x < 0, 0 if x = 0
- Only using filtered candles with `open_time_ms <= t`
- Range: 0 (completely ranging) to 1 (strong trend)

### 5.7 Market Breadth

```
breadth_t = (1 / M) * Σ_{s ∈ S} I(return_s > 0)
```

where:
- `M` = number of assets in universe at time t (from snapshot with `generated_at_ms <= t`)
- `return_s` = historical return of asset s (computed with PIT filtering)
- `I(·)` = indicator function (1 if condition true, 0 otherwise)
- Assets without sufficient history excluded (return_s = None → excluded from M and summation)

### 5.8 Cross-Sectional Dispersion

```
dispersion_t = IQR({return_s : s ∈ S})  or  stddev({return_s : s ∈ S})
```

where:
- IQR = interquartile range (Q3 - Q1) of asset returns
- Only assets with valid return scores included
- If fewer than 3 assets with valid returns, return UNKNOWN

### 5.9 Regime Component Scores

Each component (trend, vol, cross-sectional) produces a score:

```
component_score_t = z-score(component_input_t) = (component_input_t - μ_training) / σ_training
```

where:
- `μ_training` and `σ_training` = mean and stddev from training partition only
- Frozen after training; not recomputed on validation/test
- If stddev_training = 0, component_score_t = 0 (no variation in training)

### 5.10 Ensemble Regime Score

```
ensemble_score_t = w_trend * trend_score_t + w_vol * vol_score_t + w_cross * cross_score_t
```

where:
- `w_trend + w_vol + w_cross = 1` (weights fixed after training calibration)
- Default weights (before calibration): w_trend = w_vol = w_cross = 1/3

### 5.11 Classification Confidence

```
confidence_t = f(input_completeness, |ensemble_score_t - thresholds|, signal_duration)
```

where:
- `input_completeness` = fraction of required inputs available (0 to 1)
- `|ensemble_score_t - thresholds|` = distance to nearest threshold (larger = more confident)
- `signal_duration` = how long current regime has persisted (if applicable)
- Confidence is a value in [0, 1]; not a profitability claim
- If `input_completeness < minimum` (e.g., < 0.75), confidence = 0 and classification = UNKNOWN

## 6. Temporal and Point-in-Time Integrity

### 6.1 Strict Causal Requirements

- **Only completed candles may contribute to a classification**: Only 4H candles with `open_time_ms <= observation_ts_ms` may be used. No future candles. No incomplete candles at the observation timestamp.
- **Every input must have an auditable observation timestamp**: Each regime input must trace to a specific `observation_ts_ms`. The timestamp must be recordable and reproducible.
- **Historical universe membership must use the latest valid snapshot at or before the observation time**: Snapshot with largest `generated_at_ms <= observation_ts_ms`. If no such snapshot exists, classification = UNKNOWN.
- **Missing historical snapshots must produce an explicit limitation or UNKNOWN state**: If `universe_snapshot is None`, return UNKNOWN. Do not forward-fill or substitute.
- **No future data may influence historical classification**: All lookbacks, normalizations, and calibrations use only data from timestamps `< observation_ts_ms`. Zero tolerance for look-ahead.
- **Normalization and thresholds must not use future observations**: Training-phase means/stddevs, percentile ranks, and all normalization parameters must be computed from past data only.
- **Regime transitions must be timestamped and reproducible**: When regime changes, the `observation_ts_ms` of the transition must be recordable. Same inputs at same timestamp must produce same regime classification.

### 6.2 1D Confirmation and 4H Classification Interaction

- A 4H regime classification is **provisional** until 1D confirmation
- 1D confirmation: Aggregate 4H observations within a 1D window; if majority support the same 4H regime classification, the classification becomes **confirmed**
- If 1D aggregation is inconclusive (e.g., mixed 4H signals within the day), the 4H classification remains **provisional** with lower confidence
- The regime engine outputs: `{"classification": "X", "status": "provisional"|"confirmed", "observation_ts_ms": t, "confidence": c}`

### 6.3 1H Data in Regime Engine

- **Initial regime engine**: Exclude 1H data to reduce complexity; use only 4H confirmed candles
- **Refinement (future)**: 1H data may be incorporated in a subsequent phase (4.4.2) as an optional refinement, not a requirement of this milestone
- **If 1H data is used**: Must still respect `open_time_ms <= observation_ts_ms` for the 1H candle being evaluated; 1H data from the future must not influence the classification

## 7. Baselines and Validation

### 7.1 Baseline Classifiers

At minimum, the following baseline classifiers will be specified:

1. **Simple EMA trend classifier**: EMA 20 > EMA 60 → bullish; EMA 20 < EMA 60 → bearish; else neutral
2. **Rolling volatility percentile classifier**: Current realized vol percentile within historical distribution; ≥ 80th percentile → "high vol"; ≤ 20th → "low vol"; else "normal"
3. **Rule-based trend-volatility combination**: 2D grid: (trend × vol) → one of 5 regimes (strong bullish, weak bullish, neutral, weak bearish, strong bearish)
4. **Proposed ensemble classifier**: The 3-component ensemble described in this methodology

### 7.2 Chronological Splits

- **Training partition**: First 60% of available observations (chronologically earliest)
- **Validation partition**: Next 20% of observations
- **Test partition**: Last 20% of observations
- **No random shuffling**: Partitions are strictly chronological to prevent look-ahead bias

### 7.3 Walk-Forward Evaluation

- Train on partition 1, validate on partition 2, test on partition 3
- Then shift: train on partition 2, validate on partition 3, and if more data available, test on partition 4
- Each shift is a "fold"; report results across all folds
- Ensures regime classifications are not specific to a single time period

### 7.4 Minimum Sample Requirements

- **Minimum training observations**: 100 observations with valid inputs (enough for calibration of means/stddevs/percentiles)
- **Minimum validation observations**: 50 observations
- **Minimum test observations**: 50 observations
- If any partition does not meet minimum sample size, report: "insufficient data for reliable regime classification"

### 7.5 Regime Stability Metrics

- **Transition frequency**: Number of regime transitions per observation window
- **Regime duration**: Mean and median number of observations per regime state
- **Transition consistency**: How often does the same regime persist for ≥ K observations?
- If transition frequency is very high (≥1 transition per observation), the classifier may be overfitting to noise.

### 7.6 Classification Consistency

- **Same inputs → same classification**: Given identical observation timestamp and available data, the classifier must produce the same regime label
- **Cross-baseline comparison**: Compare ensemble classifications against all 3 baseline classifiers; report agreement/disagreement rates

### 7.7 Sensitivity Analysis

- **Threshold perturbation**: Vary each threshold by ±10%/±20%; report how classification rates change
- **Weight perturbation**: Vary ensemble weights; report classification stability
- **Input exclusion**: Omit one component at a time; report how classification distribution changes
- Results must be reported without optimizing thresholds

### 7.8 Threshold Robustness

- Thresholds must be calibrated on training data and frozen
- Report classification rates under the calibrated thresholds
- Do not adjust thresholds to achieve a desired regime distribution
- If thresholds produce very imbalanced regimes (e.g., 95% "normal volatility"), document as a limitation

### 7.9 Missing-Data Robustness

- System must return UNKNOWN when required inputs are missing
- Report fraction of observations returning UNKNOWN across each partition
- If >30% of observations return UNKNOWN, document as a significant limitation
- Test with various missing-data scenarios: missing snapshot, insufficient candle history, zero prev_close, etc.

### 7.10 Baselines Summary Table

| Baseline | Trend Input | Vol Input | Cross-Sectional Input | Classifications |
|----------|-------------|-----------|----------------------|-----------------|
| EMA trend | EMA slope | — | — | bullish/neutral/bearish |
| Vol percentile | — | Realized vol percentile | — | low/normal/high vol |
| Rule-based combination | EMA slope | Realized vol | — | 5 regimes (strong/weak/bull/bear/neutral) |
| **Ensemble** | **Trend score** | **Vol score** | **Breadth/dispersion score** | **3 (or 5) regimes + UNKNOWN** |

## 8. Strategy Attribution Research Design

### 8.1 Experiment Design (Future; Not Implemented in This Milestone)

This section designs a future experiment to evaluate existing strategies by regime. It does **not** implement the experiment, modify strategies, or introduce regime-based position sizing.

**Experiment structure**:

| Regime | Trend-Following Performance | Cross-Sectional Momentum Performance |
|--------|----------------------------|--------------------------------------|
| Each regime classification | Trade counts, returns after costs, drawdown, profit factor, exposure, statistical uncertainty | Same metrics |
| Across all regimes | Aggregate metrics | Aggregate metrics |

**What is NOT done in this milestone**:
- Do not modify existing strategies
- Do not introduce strategy switching or regime-based position sizing
- Do not present regime attribution as causal proof that a strategy works in a particular regime
- The experiment is defined but not executed in this phase

**8.2 Metrics to Report (per regime)**:
- Trade count
- Total return after costs
- Maximum drawdown
- Profit factor
- Average exposure
- Sharpe ratio (if backtester provides daily returns)
- Statistical uncertainty (confidence interval if sample size supports it)

**8.3 Analysis Goals**:
- Describe strategy performance across regimes (descriptive, not causal)
- Identify which regimes are associated with higher/lower returns (associational only)
- Document sample sizes per regime (small sample sizes limit interpretability)
- Note any regimes where strategies consistently underperform

**8.4 Limitations Disclosure**:
- Regime attribution is correlational, not causal
- Performance differences may be driven by market microstructure, transaction costs, or other confounds not captured by regime classification
- The regime classifier itself has limitations (UNKNOWN rates, missing data, PIT constraints)
- No strategy parameters are modified or optimized

## 9. Architecture Proposal

### 9.1 Proposed Module Structure (Specifications, Not Authorization to Create Files)

- `regimes/config.py` — Regime configuration: lookback periods, EMA α, component weights, classification thresholds, minimum sample sizes, UNKNOWN thresholds
- `regimes/features.py` — Feature computation functions: rolling returns, realized volatility, EMA slope, trend strength, market breadth, cross-sectional dispersion; each function documents PIT filtering, missing-data behavior, and timestamp requirements
- `regimes/classifier.py` — Ensemble classification logic: component scoring, aggregation, conflict resolution, confidence computation, UNKNOWN return conditions
- `regimes/models.py` — Calibration functions: fit means/stddevs/percentiles on training data; freeze before evaluation; no optimization during evaluation
- `regimes/validation.py` — Validation protocol: chronological splits, walk-forward evaluation, minimum sample requirements, regime stability metrics, sensitivity analysis, threshold robustness, missing-data robustness
- `regimes/output.py` — Output format: regime classification, confidence score, status (provisional/confirmed), observation timestamp, input completeness fraction, provenance dict

### 9.2 Interfaces and Data Contracts

**Feature function signature**:
```python
def compute_feature(
    observation_ts_ms: int,
    candles_by_symbol: dict[str, list[dict]],
    universe_snapshot: dict | None,
    feature_name: str
) -> float | None:
    # Returns feature value or None if insufficient data
    # All PIT filtering applied internally
    # Provenance dict returned alongside value
```

**Classifier function signature**:
```python
def classify_regime(
    observation_ts_ms: int,
    candles_by_symbol: dict[str, list[dict]],
    universe_snapshot: dict | None,
    config: RegimeConfig
) -> dict:
    # Returns:
    #   "classification": str one of [regime labels + "UNKNOWN"]
    #   "confidence": float in [0, 1]
    #   "status": "provisional" | "confirmed" (1D confirmation)
    #   "observation_ts_ms": int
    #   "input_completeness": float in [0, 1]
    #   "provenance": dict of input sources and PIT filtering
```

**Calibration result**:
```python
{
    "means": dict[str, float],     # frozen after training
    "stddevs": dict[str, float],   # frozen after training
    "percentiles": dict[str, float],# frozen after training
    "weights": dict[str, float],   # frozen after training; sums to 1
    "thresholds": dict[str, float] # frozen after training
}
```

### 9.3 Provenance Requirements

Every regime classification must include a provenance dict with:
- `observation_ts_ms`: the timestamp at which classification was made
- `input_completeness`: fraction of required inputs available (0 to 1)
- `pitchistamp`: `open_time_ms <= observation_ts_ms` verification for each candle used
- `snapshot_validity`: `generated_at_ms <= observation_ts_ms` verification for universe snapshot
- `feature_sources`: which of the 48 canonical features (or codebase-computed features) were used
- `calibration_version`: identifier of which training partition produced the frozen calibration parameters

### 9.4 Integration with Existing Infrastructure

- Regime classifications are **read-only** research outputs; they do not modify the strategy engine
- Regime outputs can be included in SignalEvent provenance as an additional feature_version field, but do not alter SignalEvent format
- No wallets, no order submission, no exchange endpoints, no signed requests
- All existing security boundaries preserved: ALLOWED_INFO_TYPES unchanged, no new endpoints

## 10. Required Documentation

The following 7 documentation files must be created:

1. `docs/PHASE_4_4_1_REGIME_METHODOLOGY.md` — This file (methodology overview)
2. `docs/PHASE_4_4_1_MATHEMATICAL_SPECIFICATION.md` — Explicit mathematical definitions (this section expanded into its own file)
3. `docs/PHASE_4_4_1_POINT_IN_TIME_REQUIREMENTS.md` — PIT integrity requirements (expanded from Section 6)
4. `docs/PHASE_4_4_1_VALIDATION_PROTOCOL.md` — Baselines, splits, walk-forward, sample sizes (expanded from Section 7)
5. `docs/PHASE_4_4_1_DATA_REQUIREMENTS.md` — Data availability, snapshot coverage, missing-data protocols (from audit in Section 2)
6. `docs/PHASE_4_4_1_ARCHITECTURE_SPECIFICATION.md` — Module structure, interfaces, provenance (expanded from Section 9)
7. `docs/PHASE_4_4_1_FINAL_REPORT.md` — Certification, verdict, deliverables, outstanding questions

## 11. Acceptance Criteria

The milestone is complete only when **all** of the following are satisfied:

- ✅ All regime dimensions are mathematically defined with explicit formulas
- ✅ Ensemble methodology is specified with component inputs, weights, aggregation, and conflict resolution
- ✅ Classification and confidence rules are explicit (including UNKNOWN return conditions)
- ✅ Point-in-time requirements are enforceable (candle filtering, snapshot filtering, timestamp auditing)
- ✅ Missing-data behavior is documented (UNKNOWN return conditions, missing-data robustness)
- ✅ Baselines and validation protocols are specified (chronological splits, walk-forward, minimum samples)
- ✅ Data limitations are honestly documented (survivorship bias, missing funding, snapshot gaps)
- ✅ Existing architecture and security boundaries remain unchanged (no ALLOWED_INFO_TYPES change, no new endpoints)
- ✅ No strategy optimization or implementation has occurred (existing strategies untouched)
- ✅ All 7 required documentation files are created and mutually consistent

## 12. Final Report (Template)

Provide:
- **Overall verdict**: PASS, PASS WITH LIMITATIONS, or FAIL
- **Completed deliverables**: List of all 7 files with status
- **Mathematical methodology summary**: Brief recap of key formulas
- **Data feasibility assessment**: What data is available, what gaps exist
- **Point-in-time integrity requirements**: Key PIT rules enforced
- **Validation design**: Splits, walk-forward, minimum samples
- **Outstanding research questions**: What still needs investigation
- **Explicit authorization required for Phase 4.4.2**: What specific go-ahead is needed to proceed

---

**IMPORTANT**: This milestone is research specification only. Do not implement code, modify strategies, change existing features, or begin Phase 4.4.2 automatically. The 7 documentation files must be created and pass internal consistency review before any further action.