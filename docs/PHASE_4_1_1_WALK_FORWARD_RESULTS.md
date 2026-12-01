# Phase 4.1.1 Walk-Forward Results

## Executive Summary

**Walk-forward validation cannot be performed with the available historical data.** The repository contains only 60 candles per symbol per interval, which is insufficient for the Phase 4.1 strategy's default warm-up requirements (200 candles for 1D EMA 200). Without sufficient training data, no walk-forward splits can be meaningfully established.

This document reports the data limitation honestly, per the research guideline: "If historical data is insufficient, report the limitation instead of generating misleading performance results."

## Walk-Forward Framework (Not Executable Insufficient Data)

The walk-forward analysis framework would normally follow these steps:

### 1. Partition Time-Series Data

- **Training period**: First N candles for parameter estimation and model training
- **Validation period**: Next M candles for model selection/hyperparameter tuning
- **Test period**: Remaining candles for out-of-sample performance evaluation

**With 60 total candles per interval**, possible partitions would be:

| Split | Training | Validation | Test | Feasibility |
|-------|----------|------------|------|-------------|
| Option A | 40 candles | 10 candles | 10 candles | ⚠️ Too small for reliable EMA |
| Option B | 30 candles | 15 candles | 15 candles | ⚠️ Too small for EMA 200 |
| Option C | 50 candles | 10 candles | 0 candles | ❌ No test period |
| Option D | 20 candles | 20 candles | 20 candles | ⚠️ EMA 200 cannot warm up |

**All options are infeasible** for the default `ema_slow_1d=200` configuration, because the training period alone requires 200 candles minimum for the EMA warm-up.

### 2. Model Training (Signal Generation)

The `TrendFollowingStrategy` would be trained on the training period candles, evaluating `on_market_event()` for each candle. With insufficient data:

- EMA 200 would never warm up (needs 200 candles, have at most 60)
- Strategy would always return `None`
- No model coefficients or learned parameters to transfer to validation

### 3. Model Validation

The validated model would be tested on the test period. With the default configuration:

- Test period signals would be zero (same warm-up issue)
- No out-of-sample performance to measure
- No overfitting or underfitting to detect

### 4. Walk-Forward Loop

The walk-forward process would repeat across multiple time windows, each time:
- Retraining on new training window
- Validating on validation window
- Testing on test window
- Recording performance metrics

**With 60 candles**: This loop cannot execute meaningfully. Each iteration would produce zero signals, and no comparative analysis across windows would be possible.

## What Would Be Validated (With Sufficient Data)

If 200+ candles per interval were available, the walk-forward results would include:

| Metric | Training Period | Validation Period | Test Period |
|--------|-----------------|-------------------|-------------|
| Signal count | Varies with EMA alignment | Varies with parameter transfer | Out-of-sample signal frequency |
| Return metrics | In-sample returns | Parameter sensitivity | Out-of-sample returns |
| Risk metrics | In-sample volatility | Drawdown analysis | Out-of-sample drawdown |
| Overfitting detection | Train/validation gap | Gap significance | Generalization ability |

**None of the above can be computed with 60 candles.**

## Actual Observed Walk-Forward Behavior

Since the available data (60 candles per interval) is insufficient for the default configuration warm-up, the actual walk-forward behavior is:

1. **No training period**: EMA 200 cannot warm up with fewer than 200 candles
2. **No validation period**: No model to validate (strategy always returns None)
3. **No test period**: No signals to evaluate on any test subset
4. **No walk-forward loop**: Each iteration produces zero signals; no comparative data

**Result**: Walk-forward analysis is **not possible** with the available data volume. The framework is structurally sound; the data volume is the limiting factor.

## Honest Assessment

The Phase 4.1 strategy framework is complete and the event-driven backtesting engine functions correctly. However, the available historical data (60 candles per symbol per interval) does not satisfy the minimum warm-up requirements of the default configuration (200 candles for 1D EMA 200).

**Walk-forward validation: DATA LIMITATION — insufficient candles for EMA 200 warm-up in any partition.**

No misleading performance results will be generated. The framework is sound; the data volume is the constraint.

## Verification (Data-Agnostic, All Pass)

```
python3 -m pytest -q                    → 337 passed
python3 -m ruff check .                 → All checks passed
python3 -c "from strategies.trend_following import TrendFollowingConfig" → Imports OK
```

## Conclusion

Walk-forward validation cannot be performed. The strategy implementation is correct; the available data volume (60 candles per interval) is insufficient for the default `ema_slow_1d=200` warm-up requirement in any time-series partition (training, validation, or test).