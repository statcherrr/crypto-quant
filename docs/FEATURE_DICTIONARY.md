# Feature Dictionary — Phase 2

Per-feature definitions, formulas, inputs, lookback periods, warm-up requirements,
missing-data behavior, and known limitations. All features are from the `features/`
module and are documented with their full metadata.

## Usage

Each feature family has a `FEATURE_META` dict registered with the dataset builder.
The metadata here mirrors those dicts for human readability and report generation.

### Family A — Returns & Momentum (RETURNS_META)

| Feature | Definition | Formula | Input | Lookback | Warm-up | Missing Data | Limitations |
|---|---|---|---|---|---|---|---|
| `ret_1h` | 1H % return = (close - open) / open | `(C_close - C_open) / C_open` | 1H candle, PIT filtered | 1 bar | 0 bars | None if < 2 1H candles | Uses most recent complete bar only |
| `ret_4h` | 4H % return | same as ret_1h but 4H | 4H candle | 1 bar | 0 bars | None if < 2 4H candles | same as ret_1h, 4H resolution |
| `ret_1d` | 1D % return | same as ret_1h but 1D | 1D candle | 1 bar | 0 bars | None if < 2 1D candles | 24/7 assumption for perpetuals |
| `log_ret_1h` | 1H log return = ln(1 + ret_1h) | `ln(1 + ret_1h)` | ret_1h derived | 1 bar | 0 bars | None if ret_1h is None | derived, not independently measured |
| `log_ret_4h` | 4H log return | `ln(1 + ret_4h)` | ret_4h derived | 1 bar | 0 bars | None if ret_4h is None | derived |
| `mom_5h` | 5H momentum = ROC over 5×1H periods | `(close_T - open_{T-5h}) / open_{T-5h}` | 1H candles, PIT filtered | 5 bars of 1H | 5 bars | None if < 6 1H candles | assumes ~evenly spaced 1H bars |
| `mom_1d` | 1D momentum = return from 1D ago | `(close_T - open_{T-1d}) / open_{T-1d}` | 1D candle | 1 bar | 1 bar | None if < 2 1D candles | same resolution as ret_1d |
| `roc_5h` | 5H ROC = (close_now - open_5h_ago) / open_5h_ago | same formula as mom_5h | 1H candles | 5 bars | 5 bars | None if < 6 1H candles | identical to mom_5h |
| `cum_4h` | 4H cumulative return = prod(1+r_i) - 1 over 4 periods | `(1+r_1)(1+r_2)(1+r_3)(1+r_4) - 1` | 4H candles, PIT filtered | 4 bars of 4H (16h) | 4 bars | None if any constituent ret is None | compounding assumes close=next open |
| `xt_relative_strength` | Percentile rank of symbol's momentum within universe | `better_count / (universe_size - 1)` | mom_5h values for all universe symbols + target | universe at T | depends on mom_5h warm-up | None if symbol not in universe or < 2 valid | uses universe snapshot at T; never retroactive |

**Known limitations (from RETURNS_META):**
- Cross-sectional features depend on universe snapshot current at T
- Funding not yet incorporated
- 24/7 assumption for perpetuals

### Family B — Trend (TREND_META)

| Feature | Definition | Formula | Input | Lookback | Warm-up | Missing Data | Limitations |
|---|---|---|---|---|---|---|---|
| `sma_20` | 20-period SMA of close | `(1/20) * sum_{i=0}^{19} close_{t-i}` | 20 candles, PIT filtered | 20 bars | 19 bars | None if < 20 candles | Standard SMA assumes even spacing |
| `sma_50` | 50-period SMA | same formula with period=50 | 50 candles | 50 bars | 49 bars | None if < 50 candles | same as sma_20 |
| `sma_100` | 100-period SMA | same with period=100 | 100 candles | 100 bars | 99 bars | None if < 100 candles | long window may include older regime |
| `ema_9` | 9-period EMA | `EMA_t = (C_t - EMA_{t-1}) * (2/10) + EMA_{t-1}`, EMA_0 = SMA(first 9)` | 9+ candles, PIT filtered | 9+ bars (recursive) | 8 bars after initial SMA | None if < 9 candles | recursive computation accumulates numerical error |
| `ema_21` | 21-period EMA | same formula with period=21 | 21+ candles | 21 bars | 20 bars | None if < 21 candles | same as ema_9 |
| `ema_50` | 50-period EMA | same with period=50 | 50+ candles | 50 bars | 49 bars | None if < 50 candles | long EMA may be dominated by very old data |
| `price_above_sma_20` | Binary: 1 if close > SMA20, 0 if close <= SMA20, None if SMA20 unavailable | `I = 1 if C_last > SMA20 else 0` | SMA20 + last close | depends on SMA20 | same as SMA20 | None if SMA20 is None | discrete indicator; may flip abruptly near SMA20 value |
| `sma_20_slope` | SMA20 per-bar slope = (SMA20_now - SMA20_10bars_ago) / 10 | `(SMA20_T - SMA20_{T-10bars}) / 10` | SMA20 + 10-bar lookback | 10+ beyond SMA20 warm-up | 10+ beyond warm-up | None if < 30 candles (20+10) | linear approximation of potentially nonlinear trend |
| `sma_50_slope` | SMA50 per-bar slope over 10 bars | `(SMA50_now - SMA50_10bars_ago) / 10` | SMA50 + 10-bar lookback | 10+ beyond SMA50 warm-up | 10+ beyond warm-up | None if < 60 candles | same caveats as sma_20_slope |
| `sma_crossover_20_50` | SMA20 crosses above (+) or below (-) SMA50 | crossover if SMA20_prev <= SMA50_prev and SMA20_now > SMA50_now (above) or >=/< (below) | Candles with at least 50 bars | requires 50 bars for both SMAs | typically after 100+ bars | None if < 50 candles or crossover undetermined | crossover signals can be frequent/whipsaw; single crossover not a prediction |
| `trend_strength` | Magnitude of (SMA_fast - SMA_slow) / SMA_slow, clipped [0,1] | `clip([0,1], (SMA_fast - SMA_slow) / SMA_slow)` | Candles with at least slow_ma_period bars | slow_ma_period (default 20) | same as slow MA warm-up | None if slow_MA is 0 or < slow_ma_period candles | magnitude clipped at 1; 0.5 does not mean "half-strength" |

**Known limitations (from TREND_META):**
- All MAs are point-in-time only
- SMA/EMA assume continuous, evenly spaced data
- EMA may accumulate floating-point error over long histories
- Cross-sectional features (not in this family) depend on universe snapshot at T

### Family C — Volatility (VOLATILITY_META)

| Feature | Definition | Formula | Input | Lookback | Warm-up | Missing Data | Limitations |
|---|---|---|---|---|---|---|---|
| `atr` | 14-period ATR = mean of TR over 14 periods | `ATR = (1/14) * sum_{i=0}^{13} TR_{t-i}` | 14+ candles with high, low, close, PIT filtered | 14 candles (need 14 TR values) | 13 bars after first candle | None if < 14+ candles | For first candle in window, TR = high - low only |
| `atr_pct` | ATR as % of price = ATR / ((high + low) / 2) | `ATR / ((H + L) / 2)` | ATR + most recent candle's high, low | 1 bar (most recent complete) | same as ATR | None if ATR is None or price midpoint is 0 | uses (high+low)/2 as price proxy; may not reflect mid-market |
| `rv_14` | 14-period realized vol = stddev of log returns | `stddev( ln(close_t / close_{t-1}) for t in [t-13..t] )` | 14+ candles with close, PIT filtered | 14 bars | 13 bars after first log return | None if < 15 candles (need 14 returns) | assumes returns stationary/Gaussian-like; gaps may occur |
| `rv_annualized_14` | 14-period RV annualized | `RV_14 * sqrt(N)` where N = periods/year | RV_14 value | same as RV_14 | same | None if RV_14 is None | annualization assumes i.i.d. returns, fixed periods/year |
| `rv_change` | Current 14-bar RV minus previous 14-bar RV | `RV_current - RV_previous` | Two windows of 14-bar RV | 28 bars total (14+14) | 27 bars after first candle | None if < 28 candles or previous RV is 0 | difference of two std devs; may be noisy |
| `rv_percentile` | Cross-sectional volatility percentile | `better_count / (universe_size - 1)` where better = lower vol | rv_14 values for all universe symbols + target | universe at T | depends on rv_14 warm-up + funding data not stored in Phase 1 | None if symbol not in universe or < 2 valid universe members | uses universe snapshot at T; never retroactive. Funding data not stored in Phase 1. |
| `rv_expansion` | True when current 14-bar RV > previous 14-bar RV | `current_RV > previous_RV when previous_RV > 0` | Two 14-bar RV windows | 28 bars total | 27 bars after first candle | None if < 28 candles or previous RV unavailable | simple comparison; may produce false signals during regime transitions |

**Known limitations (from VOLATILITY_META):**
- All volatility features are point-in-time
- Realized volatility sensitive to outliers
- ATR relies on previous candle's close; first candle uses TR=high-low only
- Cross-sectional features depend on universe snapshot at T
- Annualization assumptions may not hold for all schedules

### Family D — Volume (VOLUME_META)

| Feature | Definition | Formula | Input | Lookback | Warm-up | Missing Data | Limitations |
|---|---|---|---|---|---|---|---|
| `vol_base` | Current period base-asset volume | `C_volume` where C is last complete candle | 1 candle, PIT filtered | 1 bar | 0 bars | None if candle has no volume or non-positive | Volume is base-asset units, notional USD separate |
| `vol_ma_10` | 10-period volume VMA | `(1/10) * sum_{i=0}^{9} volume_{t-i}` | 10+ candles with volume, PIT filtered | 10 bars | 9 bars | None if < 10 candles have valid volume | simple arithmetic mean; does not account for volume trends |
| `vol_ma_20` | 20-period volume VMA | same with period=20 | 20+ candles with volume | 20 bars | 19 bars | None if < 20 candles have valid volume | same as vol_ma_10, longer window |
| `rel_volume` | Current volume / mean of prior (N-1) bars | `vol_current / mean(vol_prior_{N-1})` | Current candle + (N-1) prior candles with volume | N bars total (current + N-1 prior), default N=5 | 4 bars after first candle; valid after 5 bars | None if < 5 candles or prior mean is 0 | fixed 5-period lookback for prior mean; different horizons give different values |
| `vol_change` | (current VMA - previous VMA) / previous VMA | `(VMA_now - VMA_previous) / VMA_previous` | Two windows of 10-bar VMA | 20 bars total (10 current + 10 previous) | 19 bars beyond VMA warm-up; valid after 20+ | None if < 20 candles or previous VMA is 0 | ratio of two means; noisy with small baseline volumes |
| `vol_zscore_20` | (current_vol - baseline_mean) / baseline_stddev | `z = (vol_current - mean_vol_baseline) / stddev_vol_baseline` | Current candle volume + baseline of (lookback-1) prior candles | 20 bars total (1 current + 19 baseline) | 19 bars after first candle; valid after 20 bars | None if < 20 candles or baseline stddev is 0 | assumes baseline distribution roughly Gaussian; unreliable with sparse data |
| `notional_usd` | Current period notional USD volume = vol_base * price_proxy | `vol_base * price_proxy` (close as proxy for mark) | vol_base + price proxy (mark_px or close) | 1 candle | 0 bars | None if vol_base is None or price proxy <= 0 | price proxy (close) may differ from mark price; using mark preferred when available |
| `abnormal_volume` | True when vol_current > threshold * mean(vol_prior), default threshold=2.0 | `is_abnormal = vol_current > 2.0 * mean(vol_prior)` | Current candle + prior candles with volume | all prior candles stored | 1 bar after first candle; valid after 2 bars | None when current vol or prior baseline unavailable | threshold 2.0 is fixed prior; adaptive thresholds would need per-market calibration |

**Known limitations (from VOLUME_META):**
- All volume features are point-in-time
- Volume is base-asset units; notional USD approximate using price proxy
- Relative volume and z-scores depend on choice of lookback period
- Cross-sectional features (not in this family) depend on universe snapshot at T
- Abnormal volume threshold (2.0x) is fixed prior; adaptive thresholds need calibration

### Family E — Funding (FUNDING_META)

**All features in this family return None because Phase 1 does not persist historical
funding rates from the metaAndAssetCtxs endpoint. Features are documented for when
funding data is stored in a future Phase 2 extension.**

| Feature | Definition | Formula | Input | Lookback | Warm-up | Missing Data | Limitations |
|---|---|---|---|---|---|---|---|
| `funding_rate` | Latest funding rate as decimal per funding interval | `field "funding" from metaAndAssetCtxs context` | metaAndAssetCtxs context dict | 1 context entry | N/A | None when funding field absent from context (Phase 1 limitation) | Phase 1 does not persist historical rates; field may be 0 or absent |
| `funding_rate_bps` | Funding rate in basis points | `funding_rate * 10000` | funding_rate | 1 context entry | N/A | Same as funding_rate | basis points are a re-scaling, not new data |
| `funding_8h_ago` | Funding rate ~8h before observation timestamp | same as funding_rate but from context ~8h prior | historical funding snapshots | requires historical snapshots | N/A | None unless funding historical snapshots stored | Phase 1 does not store historical funding snapshots |
| `funding_average_24h` | Average funding over last 24h (3 × 8h intervals) | `(funding_t + funding_{t-8h} + funding_{t-16h}) / 3` | three consecutive funding rates | 3 funding intervals (24h) | 2 after first; valid after 3 intervals | None unless funding stored for all three intervals | same fundamental limitation |
| `funding_change_24h` | Change in funding over last 24h | `funding_today - funding_24h_ago` | two funding values 24h apart | 2 funding intervals | N/A | None unless funding stored for both intervals | same fundamental limitation |
| `funding_percentile` | Cross-sectional funding percentile | `better_count / (universe_size - 1)` where better = lower funding_rate | funding_rate values for all universe symbols + target | universe at T | funding data must be stored | None if symbol not in universe or < 2 valid members | uses universe snapshot at T; never retroactive. Funding data must be stored. |
| `funding_persistence` | Fraction of last N funding intervals with non-zero funding | `count(non-zero funding rates) / N` | N consecutive funding rate values | N funding intervals | N intervals after data starts being stored | None unless funding stored for all N intervals | threshold of "non-zero" may vary by market; same fundamental limitation |

**Known limitations (from FUNDING_META):**
- Phase 1 does not persist historical funding rates — all features return None
- Funding field may be 0 or absent for many markets/many times
- Funding rates are per-funding-interval (typically 8 hours); cross-period features assume 3 intervals/day
- Cross-sectional funding features depend on universe snapshot at T
- Funding rates can be negative; sign convention must be preserved

### Family F — Cross-Sectional (CROSS_SECTIONAL_META)

| Feature | Definition | Formula | Input | Lookback | Warm-up | Missing Data | Limitations |
|---|---|---|---|---|---|---|---|
| `mom_rank` | Relative momentum rank among universe | `better_count / (universe_size - 1)` where better = lower mom_5h | mom_5h values for all universe symbols + target | universe at T | mom_5h must be PIT computed at T | None if symbol not in universe or < 2 members have valid mom_5h | uses universe snapshot at T; never retroactive. mom_5h must also be PIT at same T. |
| `vol_rank` | Relative volatility rank among universe | `better_count / (universe_size - 1)` where better = lower rv_14 | rv_14 values for all universe symbols + target | universe at T | rv_14 must be PIT computed at T | None if symbol not in universe or < 2 members have valid rv_14 | uses universe snapshot at T; never retroactive. rv_14 must also be PIT at same T. |
| `vol_percentile` | Cross-sectional volatility percentile | same formula as vol_rank (lower vol = higher percentile) | rv_14 values for all universe symbols + target | universe at T | rv_14 must be PIT computed at T | None if symbol not in universe or < 2 valid | same as vol_rank; volatility percentile |
| `rel_volume_rank` | Relative volume rank among universe | `better_count / (universe_size - 1)` where better = lower rel_volume | rel_volume values for all universe symbols + target | universe at T | rel_volume must be PIT computed at T | None if symbol not in universe or < 2 valid | uses universe snapshot at T; never retroactive. rel_volume must also be PIT at same T. |
| `market_breadth` | Breadth stats: universe size + % above/below threshold | `count / universe_size` where condition depends on threshold | feature values for all universe symbols + threshold | feature values at T | depends on underlying feature warm-up | None if universe empty or any member lacks feature values | threshold must be specified by caller; different thresholds give different breadth |
| `cross_sectional_dispersion` | Stddev of feature values across universe | `stddev( feature_values[sym] for sym in universe )` (sample ddof=1) | feature values for all universe symbols at T | feature values at T | depends on underlying feature warm-up | None if < 2 universe members have valid values | sensitive to outliers; unreliable with sparse data |

**Known limitations (from CROSS_SECTIONAL_META):**
- All cross-sectional features depend on universe snapshot current at T
- If no snapshot exists for period, feature returns None (key survivorship-bias guard)
- Each feature requires PIT computed input values from ALL universe symbols
- Dataset builder responsible for ensuring no look-ahead bias in input values
- Dispersion/breadth unreliable with < 5 universe members or many None values
- Funding-related cross-sectional features are None (Phase 1 limitation)

## Cross-Family Conventions

| Convention | Meaning |
|---|---|
| `None` feature value | "Insufficient data", never "zero" |
| `universe_symbols` | Must be the snapshot current at `observation_timestamp_ms` |
| Point-in-time filter | `open_time_ms <= observation_timestamp_ms` on all candle queries |
| Feature version | Tracked via `FeatureVersion`; bump patch for minor changes |
| Missing-data behavior | Always documented per feature; downstream must handle None |
| Cross-sectional features | Always use universe at observation timestamp, never today's top-10 retroactively |

## Per-Feature Note: Missing Data is Not Zero

A feature value of `None` does **not** mean the feature evaluated to zero. It means
the feature could not be computed because there was insufficient data at the given
timestamp. Downstream code must:

1. **Drop rows** with None values if they would corrupt analysis
2. **Flag rows** for manual review
3. **Impute using a documented method** (not covered by this library; imputation
   strategy is downstream responsibility)

Never silently replace None with 0.0 — a fabricated zero would rank a market as
illiquid rather than unknown, and could corrupt backtest results.
