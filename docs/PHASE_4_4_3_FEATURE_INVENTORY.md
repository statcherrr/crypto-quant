# Phase 4.4.3: Feature Inventory

## Objective

Inventory all 49 canonical features from the existing feature engine. For each feature, document its name, mathematical definition, timeframe, required inputs, warm-up requirements, missing-data behavior, PIT guarantees, whether the regime engine currently uses it, and whether it is suitable for regime detection.

## Feature Families

### Family A — Returns & Momentum (10 features)

| # | Feature | Definition | Timeframe | Required Inputs | Warm-up | Missing Data | PIT Guarantee | Used by Regime Engine | Suitability |
|---|---------|------------|-----------|-----------------|---------|--------------|---------------|---------------------|-------------|
| 1 | `ret_1h` | 1H % return = (close - open) / open | 1H | 1H candles | 0 bars | None if < 2 1H candles | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (short timeframe) |
| 2 | `ret_4h` | 4H % return = (close - open) / open | 4H | 4H candles | 0 bars | None if < 2 4H candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 3 | `ret_1d` | 1D % return = (close - open) / open | 1D | 1D candles | 0 bars | None if < 2 1D candles | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (daily, too coarse) |
| 4 | `log_ret_1h` | 1H log return = ln(1 + ret_1h) | 1H | ret_1h (derived) | 0 bars | None if ret_1h is None | ✅ Derived from PIT data | ❌ No | 3 - Unsuitable (short timeframe) |
| 5 | `log_ret_4h` | 4H log return = ln(1 + ret_4h) | 4H | ret_4h (derived) | 0 bars | None if ret_4h is None | ✅ Derived from PIT data | ❌ No | 2 - Potentially useful |
| 6 | `mom_5h` | 5H momentum = ROC over 5 periods of 1H bars | 1H | 1H candles | 5 bars | None if < 6 1H candles | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (short timeframe) |
| 7 | `mom_1d` | 1D momentum = return from 1D ago | 1D | 1D candles | 1 bar | None if < 2 1D candles | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (daily, too coarse) |
| 8 | `roc_5h` | 5H ROC = (close_now - open_5h_ago) / open_5h_ago | 1H | 1H candles | 5 bars | None if < 6 1H candles | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (short timeframe) |
| 9 | `cum_4h` | 4H cumulative return = compounding of last 4 4H period returns | 4H | 4H candles | 4 bars | None if any constituent ret is None | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 10 | `xt_relative_strength` | Percentile rank of symbol's momentum within universe | 4H | mom_5h values for all universe symbols + target | universe at T | None if symbol not in universe or < 2 valid | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |

### Family B — Trend (11 features)

| # | Feature | Definition | Timeframe | Required Inputs | Warm-up | Missing Data | PIT Guarantee | Used by Regime Engine | Suitability |
|---|---------|------------|-----------|-----------------|---------|--------------|---------------|---------------------|-------------|
| 11 | `sma_20` | 20-period SMA of close | 4H | 4H candles | 19 bars | None if < 20 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 12 | `sma_50` | 50-period SMA | 4H | 4H candles | 49 bars | None if < 50 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 13 | `sma_100` | 100-period SMA | 4H | 4H candles | 99 bars | None if < 100 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 14 | `ema_9` | 9-period EMA | 4H | 4H candles | 8 bars | None if < 9 candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 15 | `ema_21` | 21-period EMA | 4H | 4H candles | 20 bars | None if < 21 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 16 | `ema_50` | 50-period EMA | 4H | 4H candles | 49 bars | None if < 50 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 17 | `price_above_sma_20` | Binary: 1 if close > SMA20, 0 if close ≤ SMA20 | 4H | SMA20 + last close | 19 bars | None if SMA20 is None | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 18 | `sma_20_slope` | SMA20 per-bar slope over 10 bars | 4H | SMA20 + 10-bar lookback | 30 bars | None if < 30 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 19 | `sma_50_slope` | SMA50 per-bar slope over 10 bars | 4H | SMA50 + 10-bar lookback | 60 bars | None if < 60 candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 20 | `sma_crossover_20_50` | SMA20 crosses above (+) or below (-) SMA50 | 4H | Candles with ≥50 bars | 50 bars | None if < 50 candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 21 | `trend_strength` | Magnitude of (SMA_fast - SMA_slow) / SMA_slow, clipped [0,1] | 4H | Candles with at least slow_ma_period bars | slow_ma_period | None if slow_MA is 0 | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |

### Family C — Volatility (7 features)

| # | Feature | Definition | Timeframe | Required Inputs | Warm-up | Missing Data | PIT Guarantee | Used by Regime Engine | Suitability |
|---|---------|------------|-----------|-----------------|---------|--------------|---------------|---------------------|-------------|
| 22 | `atr` | 14-period ATR = mean of TR over 14 periods | 4H | 14+ candles with high, low, close | 13 bars | None if < 14+ candles | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 23 | `atr_pct` | ATR as % of price = ATR / ((high + low) / 2) | 4H | ATR + most recent candle's high, low | 13 bars | None if ATR is None or price midpoint is 0 | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 24 | `rv_14` | 14-period realized vol = stddev of log returns | 4H | 14+ candles with close | 13 bars | None if < 15 candles (need 14 returns) | ✅ open_time_ms ≤ T | ❌ No | 1 - Suitable |
| 25 | `rv_annualized_14` | 14-period RV annualized = RV_14 * sqrt(N) | 4H | RV_14 value | 13 bars | None if RV_14 is None | ✅ Derived from PIT data | ❌ No | 2 - Potentially useful |
| 26 | `rv_change` | Current 14-bar RV minus previous 14-bar RV | 4H | Two windows of 14-bar RV | 27 bars | None if < 28 candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 27 | `rv_percentile` | Cross-sectional volatility percentile | 4H | rv_14 values for all universe symbols + target | universe at T | None if symbol not in universe or < 2 valid | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |
| 28 | `rv_expansion` | True when current 14-bar RV > previous 14-bar RV | 4H | Two 14-bar RV windows | 27 bars | None if < 28 candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |

### Family D — Volume (8 features)

| # | Feature | Definition | Timeframe | Required Inputs | Warm-up | Missing Data | PIT Guarantee | Used by Regime Engine | Suitability |
|---|---------|------------|-----------|-----------------|---------|--------------|---------------|---------------------|-------------|
| 29 | `vol_base` | Current period base-asset volume | 4H | 1 candle with volume | 0 bars | None if candle has no volume | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (too noisy) |
| 30 | `vol_ma_10` | 10-period volume VMA | 4H | 10+ candles with volume | 9 bars | None if < 10 candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 31 | `vol_ma_20` | 20-period volume VMA | 4H | 20+ candles with volume | 19 bars | None if < 20 candles | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 32 | `rel_volume` | Current volume / mean of prior (N-1) bars | 4H | Current candle + (N-1) prior candles | 4 bars | None if < 5 candles or prior mean is 0 | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 33 | `vol_change` | (current VMA - previous VMA) / previous VMA | 4H | Two windows of 10-bar VMA | 20 bars | None if < 20 candles or previous VMA is 0 | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (too noisy) |
| 34 | `vol_zscore_20` | (current_vol - baseline_mean) / baseline_stddev | 4H | Current candle + 19 baseline candles | 19 bars | None if < 20 candles or baseline stddev is 0 | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 35 | `notional_usd` | Current period notional USD volume = vol_base * price_proxy | 4H | vol_base + price proxy | 0 bars | None if vol_base is None or price proxy <= 0 | ✅ open_time_ms ≤ T | ❌ No | 2 - Potentially useful |
| 36 | `abnormal_volume` | True when vol_current > 2.0 * mean(vol_prior) | 4H | Current candle + prior candles | 1 bar | None when current vol or prior baseline unavailable | ✅ open_time_ms ≤ T | ❌ No | 3 - Unsuitable (binary, too coarse) |

### Family E — Funding (7 features) — ALL RETURN None (Phase 1 limitation)

| # | Feature | Definition | Timeframe | Required Inputs | Warm-up | Missing Data | PIT Guarantee | Used by Regime Engine | Suitability |
|---|---------|------------|-----------|-----------------|---------|--------------|---------------|---------------------|-------------|
| 37 | `funding_rate` | Latest funding rate as decimal per funding interval | 4H | metaAndAssetCtxs context dict | N/A | None when funding field absent | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |
| 38 | `funding_rate_bps` | Funding rate in basis points | 4H | funding_rate | N/A | Same as funding_rate | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |
| 39 | `funding_8h_ago` | Funding rate ~8h before observation timestamp | 4H | Historical funding snapshots | N/A | None unless funding stored | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |
| 40 | `funding_average_24h` | Average funding over last 24h (3 × 8h intervals) | 4H | Three consecutive funding rates | 2 intervals | None unless stored | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |
| 41 | `funding_change_24h` | Change in funding over last 24h | 4H | Two funding values 24h apart | N/A | None unless stored | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |
| 42 | `funding_percentile` | Cross-sectional funding percentile | 4H | funding_rate values for all universe symbols + target | universe at T | None if < 2 valid members | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |
| 43 | `funding_persistence` | Fraction of last N funding intervals with non-zero funding | 4H | N consecutive funding rate values | N intervals | None unless stored | ❌ No historical storage | ❌ No | 4 - Unavailable (data limitation) |

### Family F — Cross-Sectional (6 features)

| # | Feature | Definition | Timeframe | Required Inputs | Warm-up | Missing Data | PIT Guarantee | Used by Regime Engine | Suitability |
|---|---------|------------|-----------|-----------------|---------|--------------|---------------|---------------------|-------------|
| 44 | `mom_rank` | Relative momentum rank among universe | 4H | mom_5h values for all universe symbols + target | universe at T | None if symbol not in universe or < 2 valid | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |
| 45 | `vol_rank` | Relative volatility rank among universe | 4H | rv_14 values for all universe symbols + target | universe at T | None if symbol not in universe or < 2 valid | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |
| 46 | `vol_percentile` | Cross-sectional volatility percentile | 4H | rv_14 values for all universe symbols + target | universe at T | None if symbol not in universe or < 2 valid | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |
| 47 | `rel_volume_rank` | Relative volume rank among universe | 4H | rel_volume values for all universe symbols + target | universe at T | None if symbol not in universe or < 2 valid | ✅ Universe snapshot at T | ❌ No | 2 - Potentially useful |
| 48 | `market_breadth` | Breadth stats: universe size + % above/below threshold | 4H | feature values for all universe symbols + threshold | depends on underlying feature | None if universe empty | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |
| 49 | `cross_sectional_dispersion` | Stddev of feature values across universe | 4H | feature values for all universe symbols at T | depends on underlying feature | None if < 2 universe members | ✅ Universe snapshot at T | ❌ No | 1 - Suitable |

## Summary

| Category | Count | Features |
|----------|-------|----------|
| 1 - Suitable for regime detection | 15 | xt_relative_strength, sma_20, sma_50, sma_100, ema_21, ema_50, sma_20_slope, sma_50_slope, trend_strength, atr, atr_pct, rv_14, rv_percentile, mom_rank, vol_rank, vol_percentile, market_breadth, cross_sectional_dispersion |
| 2 - Potentially useful but requires validation | 14 | ret_4h, log_ret_4h, cum_4h, ema_9, price_above_sma_20, sma_crossover_20_50, rv_annualized_14, rv_change, rv_expansion, vol_ma_10, vol_ma_20, rel_volume, vol_zscore_20, notional_usd, rel_volume_rank |
| 3 - Unsuitable or redundant | 13 | ret_1h, ret_1d, log_ret_1h, mom_5h, mom_1d, roc_5h, vol_base, vol_change, abnormal_volume |
| 4 - Unavailable (data limitation) | 7 | All 7 funding features |

**Total: 49 canonical features**

## Redundancy Analysis

### Redundant Indicators

1. **mom_5h = roc_5h**: These are identical features (ROC and momentum are synonymous). `roc_5h` should be deprecated or removed to avoid double-counting.

2. **ret_1h, log_ret_1h**: log_ret_1h is derived from ret_1h via `ln(1 + ret_1h)`. Using both would be redundant.

3. **ret_4h, log_ret_4h**: Same redundancy as above.

4. **sma_20, sma_50, sma_100**: These are highly correlated (all SMA-based). Consider using only one or two.

5. **ema_9, ema_21, ema_50**: Similarly correlated.

6. **vol_ma_10, vol_ma_20**: Correlated volume moving averages.

7. **vol_rank, vol_percentile**: These appear to be identical (both compute percentile rank of volatility). `vol_percentile` may be a duplicate.

### Highly Correlated Feature Families

1. **SMA family** (sma_20, sma_50, sma_100, sma_20_slope, sma_50_slope, sma_crossover_20_50, trend_strength): All derived from moving averages of close prices. High correlation expected.

2. **EMA family** (ema_9, ema_21, ema_50): All derived from exponential moving averages. High correlation expected.

3. **Volatility family** (atr, atr_pct, rv_14, rv_annualized_14, rv_change, rv_expansion): All derived from price volatility. High correlation expected.

4. **Volume family** (vol_base, vol_ma_10, vol_ma_20, rel_volume, vol_change, vol_zscore_20): All derived from volume data. High correlation expected.

5. **Cross-sectional family** (mom_rank, vol_rank, vol_percentile, rel_volume_rank, market_breadth, cross_sectional_dispersion): All derived from cross-sectional comparisons. Correlation depends on underlying features.

### Recommendations for Regime Engine Integration

1. **Immediate candidates** (Category 1 - Suitable): 15 features that could be integrated into the regime engine as additional component inputs. Priority: `rv_14`, `rv_percentile`, `sma_20_slope`, `trend_strength`, `atr_pct`, `mom_rank`, `vol_rank`, `market_breadth`, `cross_sectional_dispersion`.

2. **Requires validation** (Category 2): 14 features that need additional validation before regime integration. Priority: `ret_4h`, `cum_4h`, `ema_21`, `ema_50`, `rv_annualized_14`, `rv_change`, `rv_expansion`.

3. **Avoid** (Category 3): 13 features that are too noisy, redundant, or coarse for regime detection.

4. **Blocked by data** (Category 4): 7 funding features that return None due to Phase 1 data limitations. See PHASE_4_4_3_FUNDING_FEASIBILITY.md for details.