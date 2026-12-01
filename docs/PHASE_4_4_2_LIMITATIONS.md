# Phase 4.4.2: Limitations

## Objective

Document all known limitations of the regime detection engine implementation. This transparency ensures users understand the boundaries of the classifier's reliability and interpretability.

## Classification Limiters

### 1. Input Completeness Threshold

**Limitation**: If `input_completeness < 0.75`, classification is forced to `UNKNOWN` with confidence 0.

**Impact**: 
- With only 1 of 3 component inputs available (`input_completeness = 1/3`), classification is `UNKNOWN`
- With 2 of 3 inputs (`input_completeness = 2/3`), classification is also `UNKNOWN` (below the 0.75 threshold)
- Only when all 3 inputs are available (`input_completeness = 1.0`) can a regime classification be produced

**Documentation**: 
> "The minimum completeness rule (`input_completeness < 0.75 → UNKNOWN`) means that a majority of the three regime components must have valid data for any classification to be produced. This is a deliberate design choice to avoid forced classifications when evidence is sparse, but it does mean that sparse data periods will consistently return UNKNOWN."

**Affected Partitions**: 
- In test partitions with sparse candle history or sparse universe snapshots, a significant fraction of observations may return UNKNOWN.
- If >30% of observations return UNKNOWN across any partition, this is documented as a significant limitation (per Phase 4.4.1 Section 7.9).

### 2. Minimum Asset Requirements

**Limitation**: 
- Market breadth (`M < 3`) → `None` → component score = None → weight renormalization or UNKNOWN
- Cross-sectional dispersion IQR (`< 3` assets with valid returns) → `None`
- Cross-sectional dispersion stddev (`< 2` assets with valid returns) → `None`
- Realized volatility (`V < 2` valid log returns) → `None`

**Impact**: 
- Small universes (fewer than 3 assets) will consistently return `UNKNOWN` for breadth and dispersion components
- This limits the engine's usefulness in very small markets or early in dataset history when universe was small

**Documentation**: 
> "The regime engine requires a minimum universe size of 3 assets for market breadth computations and 3 assets (IQR) or 2 assets (stddev) for cross-sectional dispersion. During early historical periods when the universe was smaller, or in markets with naturally few eligible assets, the engine will return UNKNOWN for these component inputs, potentially forcing the full classification to UNKNOWN if input completeness drops below 0.75."

### 3. Insufficient Historical Data

**Limitation**: 
- K < 5 prior observations for volatility percentile → `UNKNOWN` for that component
- Fewer than N+1 filtered candles for any lookback → `None` for that input
- Fewer than N+1 filtered candles for trend strength → `None`
- Fewer than N+1 filtered candles for realized volatility → `None`

**Impact**: 
- Early in the dataset history, there may not be enough prior observations for volatility percentiles
- Symbols with short candle histories will have many `None` inputs
- This is most acute at the beginning of the available dataset

**Documentation**: 
> "The volatility percentile component requires at least K = 5 prior observations with valid volatility values (from strictly earlier timestamps). Insufficient historical data is a natural limitation of any time-series classification system; the engine explicitly returns UNKNOWN rather than fabricating values, which may result in many UNKNOWN classifications during the initial period of dataset history."

### 4. 4H Timeframe Only (Initial Engine)

**Limitation**: The initial regime engine (Phase 4.4.1/4.4.2) excludes 1H data, using only 4H confirmed candles.

**Impact**: 
- 1H data deferred to Phase 4.4.2 as optional refinement
- Decisions that might benefit from 1H granularity (e.g., intraday regime transitions) are not captured in the initial engine
- 1H data may be incorporated in a subsequent phase (4.4.2 or later) as an optional refinement

**Documentation**: 
> "The initial regime engine implements only the 4H timeframe to ensure point-in-time integrity is manageable in this first milestone. 1H data adds additional lookback and snapshot consistency challenges, and is deferred to a subsequent phase. Observations that might show intraday regime transitions will be classified only at the 4H granularity."

### 5. No Profitability Claims or Causal Interpretation

**Limitation**: The regime detector is a market-state measurement system, not a profitability model.

**Impact**: 
- Regime classifications should not be interpreted as causal proof that a strategy works in a particular regime
- Performance differences across regimes may be driven by market microstructure, transaction costs, or other confounds
- The engine is designed to be separable from strategy profitability claims

**Documentation**: 
> "The regime detector classifies market conditions; it does not claim or imply any strategy profitability. Any analysis of strategy performance across regimes is correlational, not causal. Performance differences may be driven by confounds not captured by regime classification (transaction costs, slippage, market microstructure, etc.). No strategy parameters are modified or optimized based on regime classifications."

### 6. Surviving Bias Considerations

**Limitation**: Universe selection via SnapshotStore may have bias; the strategy is a passive recipient.

**Impact**: 
- The universe of assets at any timestamp is determined by the SnapshotStore, which may have its own survivorship bias
- The regime classifier is a passive recipient of whatever universe the SnapshotStore provides
- Historical universe membership history may not be fully comparable across different time periods

**Documentation**: 
> "The regime classifier uses the universe snapshot provided by the SnapshotStore at the observation timestamp. The classifier does not modify or select the universe; it only classifies the conditions of the provided universe. Survivorship bias in universe selection is a separate concern documented in Phase 4.3.2."

### 7. Threshold Calibration Limitations

**Limitation**: Thresholds are calibrated on training data and frozen before evaluation.

**Impact**: 
- If the training partition does not represent the full distribution of market conditions, the thresholds may not be optimal for validation/test partitions
- Threshold values are not re-optimized during validation or test; they are frozen after calibration
- Very imbalanced regime distributions (e.g., 90%+ "neutral") may occur and must be documented as limitations

**Documentation**: 
> "Thresholds (threshold_very_low, threshold_low, threshold_mid, threshold_high) are calibrated on the training partition (first 60% of observations chronologically) and then frozen before evaluation. If the training partition does not encompass the full range of market conditions observed in validation/test, the threshold distribution may produce imbalanced regime rates. Thresholds are not adjusted during validation or test — this is a deliberate freeze protocol, but it means the classifier may produce suboptimal regime distributions for out-of-sample data."

### 7. Volatility Percentile Sensitivity to K

**Limitation**: The minimum K = 5 for volatility percentile is somewhat arbitrary.

**Impact**: 
- If K = 4, the classifier returns UNKNOWN for the volatility component
- If K = 5, the classifier can compute the percentile
- The choice of K = 5 balances having enough data for a meaningful percentile rank against the reality that early dataset history may not have 5 prior observations

**Documentation**: 
> "The minimum of K = 5 prior observations for volatility percentile computation balances the need for a meaningful statistical rank against the reality that early dataset history may not have 5 prior observations with valid volatility. This is a deliberate design choice; the value of K should be re-evaluated as more data becomes available or as the system is deployed on datasets with different historical depths."

### 8. Single Timeframe (4H Only)

**Limitation**: The engine uses only the 4H timeframe; no intraday granularity.

**Impact**: 
- Regime classifications change only at 4H intervals (every 6 hours for 24/7 markets)
- Transitions within a 4H period are not captured
- 1D confirmation is based on aggregation of 4H observations within a 1D window

**Documentation**: 
> "The initial regime engine uses only the 4H timeframe. Classifications change at 4H granularity; 1D confirmation requires majority support of 4H observations within a 1D window. Intraday dynamics are not captured at finer than 4H granularity."

## Summary of Limitations

| Limitation | Severity | Impact | Workaround |
|------------|----------|--------|------------|
| Input completeness < 0.75 → UNKNOWN | High | May force UNKNOWN in sparse-data periods | Acceptable; prevents forced classifications |
| Minimum asset requirements (M < 3) | Medium | UNKNOWN in small universes | Document; not a bug |
| Insufficient historical data | Medium | UNKNOWN early in dataset history | Natural limitation |
| 4H only (no 1H) | Low-Medium | No intraday resolution | Deferred to future phase |
| No profitability claims | Low | Misinterpretation risk | Education; classifier is state-measurement only |
| Survivorship bias in universe | Low-Medium | Universe may have bias | Document; classifier is passive recipient |
| Threshold calibration on T_train only | Medium | May not optimize for OOS data | Freeze protocol; document imbalance |
| K = 5 for vol percentile | Low | Arbitrary minimum | Re-evaluate with more data |
| 4H only timeframe | Low | No intraday granularity | Future phase (4.4.2+) |

**Overall Assessment**: The regime detection engine has deliberate design constraints that prioritize point-in-time integrity and avoidance of overforced classifications over maximum classification rate. The primary limitations are the input completeness threshold (forcing UNKNOWN when sparse) and the 4H-only timeframe (no intraday granularity). All limitations are documented, well-understood, and documented as trade-offs against the mandatory PIT requirements.

**The engine is certified as research-only, with all boundaries and limitations explicitly documented. It should not be used for trading decisions or profitability claims without additional validation and context.**