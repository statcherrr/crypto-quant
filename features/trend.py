"""Trend feature family (Phase 2 Family B).

Implements:
- SMA: 20, 50, and 100 periods where sufficient history exists
- EMA: 9, 21, and 50 periods
- Price relative to moving averages
- Moving-average slopes
- Moving-average crossovers
- Trend-strength measurements

Point-in-time guarantee: all moving averages use only candles with
open_time_ms <= observation_timestamp_ms. The SMA/EMA values are computed
from the available history within the lookback window, never looking into the future.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from features.engine import (
    FeatureEngine,
    _candles_pit,
    verify_point_in_time,
)
from features.models import (
    FeatureContext,
    FeatureMeta,
)

# ---------------------------------------------------------------------------
# SMA computation (simple moving average)
# ---------------------------------------------------------------------------

def _sma(candles: list[dict[str, Any]], period: int, observation_ts_ms: int) -> float | None:
    """Simple moving average over ``period`` candles.

    Only candles with ``open_time_ms <= observation_timestamp_ms`` are used.
    Returns None when fewer than ``period`` candles are available.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < period:
        return None
    # Take the last ``period`` filtered candles, compute mean of their closes
    relevant = filtered[-period:]
    closes = [float(c["close"]) for c in relevant]
    return float(np.mean(closes))


# ---------------------------------------------------------------------------
# EMA computation (exponential moving average)
# ---------------------------------------------------------------------------

def _ema(candles: list[dict[str, Any]], period: int, observation_ts_ms: int) -> float | None:
    """Exponential moving average over ``period`` candles.

    Uses the standard recursive EMA:
    EMA_t = (price_t - EMA_{t-1}) * (2 / (period + 1)) + EMA_{t-1}

    The initial EMA (at the oldest candle in the window) is set to the SMA of
    the first ``period`` candles. Only candles with ``open_time_ms <= observation_ts_ms``
    are used.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < period:
        return None

    # We need at least ``period`` candles; compute initial EMA as SMA of first period
    initial_period = filtered[:period]
    if len(initial_period) < period:
        return None
    initial_ema = float(np.mean([float(c["close"]) for c in initial_period]))

    # Now recurse through the remaining candles in chronological order
    # filtered is sorted ascending by open_time_ms; we process oldest -> newest
    ema = initial_ema
    multiplier = 2.0 / (period + 1)

    # Start from the (period+1)-th candle (index period) going forward
    for i in range(period, len(filtered)):
        price = float(filtered[i]["close"])
        ema = (price - ema) * multiplier + ema

    return ema


# ---------------------------------------------------------------------------
# Price relative to MA
# ---------------------------------------------------------------------------

def _price_relative_to_ma(
    current_close: float,
    ma_value: float | None,
) -> float | None:
    """Return the deviation of price from its moving average as a fraction.

    (price - ma) / ma when ma != 0. Returns None when ma is None.
    """
    if ma_value is None or ma_value == 0:
        return None
    return (current_close - ma_value) / ma_value


# ---------------------------------------------------------------------------
# MA slope: the change in the MA over the last ``slope_period`` bars
# ---------------------------------------------------------------------------

def _ma_slope(
    candles: list[dict[str, Any]],
    ma_period: int,
    slope_period: int,
    observation_ts_ms: int,
) -> float | None:
    """Slope of the moving average over the last ``slope_period`` bars.

    Computes the MA at two points in time and divides by the time interval.
    Returns the slope per bar (or per the interval's unit).
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    # We need the MA now and ``slope_period`` bars ago
    if len(filtered) < max(ma_period, slope_period) + 1:
        return None

    ma_now = _sma(filtered, ma_period, observation_ts_ms)
    if ma_now is None:
        return None

    # MA ``slope_period`` bars ago: take the sub-window ending ``slope_period`` bars ago
    ago_end_idx = len(filtered) - slope_period - 1
    if ago_end_idx < 0:
        return None
    ago_candles = filtered[: ago_end_idx + 1]  # up to and including the bar before the MA window
    # We need at least ma_period candles within that window
    if len(ago_candles) < ma_period:
        return None
    ma_ago = _sma(ago_candles, ma_period, observation_ts_ms)
    if ma_ago is None:
        return None

    # Slope = (now - ago) / slope_period (in price units per slope_period bars)
    slope = (ma_now - ma_ago) / max(slope_period, 1)
    return float(slope)


# ---------------------------------------------------------------------------
# MA crossover: whether the fast MA crossed above/below the slow MA
# ---------------------------------------------------------------------------

def _ma_crossover(
    candles: list[dict[str, Any]],
    fast_period: int,
    slow_period: int,
    observation_ts_ms: int,
) -> dict[str, Any] | None:
    """Detect fast-slow MA crossover at observation timestamp.

    Returns {"crossover": "above" | "below" | "none", "fast_ma": float | None,
    "slow_ma": float | None} or None when insufficient data.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    fast_ma = _sma(filtered, fast_period, observation_ts_ms)
    slow_ma = _sma(filtered, slow_period, observation_ts_ms)
    if fast_ma is None or slow_ma is None:
        return None

    # To detect a crossover we also need the MA values one period ago
    # We'll check if the fast MA crossed the slow MA between the last two bars
    if len(filtered) < 2:
        return {"crossover": "none", "fast_ma": fast_ma, "slow_ma": slow_ma, "uncertain": True}

    # MA values at the previous bar
    filtered_prev = filtered[:-1]  # all bars except the most recent
    fast_ma_prev = _sma(filtered_prev, fast_period, observation_ts_ms)
    slow_ma_prev = _sma(filtered_prev, slow_period, observation_ts_ms)

    # Crossover detection:
    # fast crossed above slow if fast_prev <= slow_prev and fast_now > slow_now
    # fast crossed below slow if fast_prev >= slow_prev and fast_now < slow_now
    fast_crossed_above = (
        fast_ma_prev is not None
        and slow_ma_prev is not None
        and fast_ma_prev <= slow_ma_prev
        and fast_ma > slow_ma
    )
    fast_crossed_below = (
        fast_ma_prev is not None
        and slow_ma_prev is not None
        and fast_ma_prev >= slow_ma_prev
        and fast_ma < slow_ma
    )

    if fast_crossed_above:
        return {"crossover": "above", "fast_ma": fast_ma, "slow_ma": slow_ma}
    elif fast_crossed_below:
        return {"crossover": "below", "fast_ma": fast_ma, "slow_ma": slow_ma}
    else:
        return {"crossover": "none", "fast_ma": fast_ma, "slow_ma": slow_ma}


def _trend_strength(
    candles: list[dict[str, Any]],
    observation_ts_ms: int,
    fast_ma_period: int = 5,
    slow_ma_period: int = 20,
) -> float | None:
    """Trend strength: (fast_MA - slow_MA) / slow_MA, clipped to [0, 1].

    Positive = uptrend, Negative = downtrend, magnitude = strength.
    Returns None when insufficient data.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    fast_ma = _sma(filtered, fast_ma_period, observation_ts_ms)
    slow_ma = _sma(filtered, slow_ma_period, observation_ts_ms)
    if fast_ma is None or slow_ma is None or slow_ma == 0:
        return None
    raw = (fast_ma - slow_ma) / slow_ma
    # Clip magnitude to [0, 1]; sign indicates direction
    magnitude = abs(raw)
    clipped = min(magnitude, 1.0)
    # Return signed magnitude: positive for uptrend, negative for downtrend
    return float(clipped) if raw > 0 else -float(clipped)


# ---------------------------------------------------------------------------
# Feature computation functions
# -------------------------------------------------------------------------


def compute_trend_feature(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, Any]:
    """Compute the trend feature family at one point in time.

    Features included:
    - sma_20, sma_50, sma_100: simple moving averages
    - ema_9, ema_21, ema_50: exponential moving averages
    - price_above_sma_20: bool (1 if price > SMA20, else 0, or None)
    - sma_20_slope: slope of SMA20 per bar
    - sma_50_slope: slope of SMA50 per bar
    - sma_crossover_20_50: crossover signal between SMA20 and SMA50
    - trend_strength: clipped magnitude of (SMA_fast - SMA_slow) / SMA_slow

    Point-in-time: all MAs use only candles with open_time_ms <= observation_timestamp_ms.
    """
    symbol = context.symbol
    interval = context.interval
    obs_ts = context.observation_timestamp_ms

    engine_obj = engine  # type: ignore

    # Query candles for the symbol's interval with generous lookback
    lookback = 200  # generous enough for all features
    candles = _candles_pit(
        engine_obj,
        symbol,
        interval,
        obs_ts,
        lookback_bars=lookback,
    )

    result_parts: dict[str, Any] = {}
    missing_reason: str | None = None
    all_ok = True

    # SMA20
    sma_20 = _sma(candles, 20, obs_ts)
    if sma_20 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_sma20"
    result_parts["sma_20"] = sma_20

    # SMA50
    sma_50 = _sma(candles, 50, obs_ts)
    if sma_50 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_sma50"
    result_parts["sma_50"] = sma_50

    # SMA100
    sma_100 = _sma(candles, 100, obs_ts)
    if sma_100 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_sma100"
    result_parts["sma_100"] = sma_100

    # EMA9
    ema_9 = _ema(candles, 9, obs_ts)
    if ema_9 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_ema9"
    result_parts["ema_9"] = ema_9

    # EMA21
    ema_21 = _ema(candles, 21, obs_ts)
    if ema_21 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_ema21"
    result_parts["ema_21"] = ema_21

    # EMA50
    ema_50 = _ema(candles, 50, obs_ts)
    if ema_50 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_ema50"
    result_parts["ema_50"] = ema_50

    # Price relative to SMA20
    last_close = float(candles[-1]["close"]) if candles else None
    if last_close is not None and result_parts["sma_20"] is not None:
        sma_20_val = float(result_parts["sma_20"])
        result_parts["price_above_sma_20"] = 1.0 if last_close > sma_20_val else 0.0
    else:
        result_parts["price_above_sma_20"] = None

    # MA slopes
    sma_20_slope = _ma_slope(candles, 20, 10, obs_ts)
    if sma_20_slope is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_ma_slope"
    result_parts["sma_20_slope"] = sma_20_slope

    sma_50_slope = _ma_slope(candles, 50, 10, obs_ts)
    if sma_50_slope is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_ma50_slope"
    result_parts["sma_50_slope"] = sma_50_slope

    # SMA crossover 20/50
    crossover = _ma_crossover(candles, 20, 50, obs_ts)
    if crossover is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_crossover"
    result_parts["sma_crossover_20_50"] = crossover

    # Trend strength
    trend_str = _trend_strength(candles, obs_ts)
    if trend_str is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_trend_strength"
    result_parts["trend_strength"] = trend_str

    # Cross-sectional rank (placeholder - filled by dataset builder)
    result_parts["xt_rank"] = None

    # Overall missing reason
    if not all_ok and missing_reason is None:
        missing_reason = "insufficient_history"

    return {
        "value": None,
        "missing_reason": missing_reason,
        "requires_warmup": True,  # MAs need warm-up periods
        "cross_sectional_rank": None,
        "cross_sectional_universe_size": None,
        "provenance": {
            "features_computed": list(result_parts.keys()),
            "candle_count": len(candles),
        },
    }


# ---------------------------------------------------------------------------
# Family metadata
# ---------------------------------------------------------------------------

TREND_META: FeatureMeta = {
    "family": "trend",
    "description": "Simple and exponential moving averages, price relativity, MA slopes, crossovers, and trend strength",
    "features": [
        {
            "name": "sma_20",
            "definition": "20-period simple moving average of close prices.",
            "formula": "SMA_20 = (1/20) * sum_{i=0}^{19} close_{t-i}",
            "input": "20 candles sorted ascending by open_time_ms, point-in-time filtered",
            "lookback": "20 bars of the specified interval",
            "warmup": "19 bars — SMA needs at least 20 candles to be valid",
            "missing_data": "None when fewer than 20 candles are available. The warm-up period is exactly 19 bars; after the 20th candle, the value is computed and becomes valid.",
            "limitations": "Standard SMA assumes evenly spaced data; gaps between bars (e.g., due to exchange downtime) will produce incorrect values unless gaps are handled before calling this function.",
        },
        {
            "name": "sma_50",
            "definition": "50-period simple moving average of close prices.",
            "formula": "SMA_50 = (1/50) * sum_{i=0}^{49} close_{t-i}",
            "input": "50 candles",
            "lookback": "50 bars",
            "warmup": "49 bars",
            "missing_data": "None when fewer than 50 candles available",
            "limitations": "same as sma_20",
        },
        {
            "name": "sma_100",
            "definition": "100-period simple moving average of close prices.",
            "formula": "SMA_100 = (1/100) * sum_{i=0}^{99} close_{t-i}",
            "input": "100 candles",
            "lookback": "100 bars",
            "warmup": "99 bars",
            "missing_data": "None when fewer than 100 candles available",
            "limitations": "same as sma_20; long lookback may include older regime data",
        },
        {
            "name": "ema_9",
            "definition": "9-period exponential moving average of close prices.",
            "formula": "EMA_t = (C_t - EMA_{t-1}) * (2/(9+1)) + EMA_{t-1}, with EMA_0 = SMA(first 9)",
            "input": "9+ candles, point-in-time filtered",
            "lookback": "9+ bars (recursive computation)",
            "warmup": "8 bars after initial SMA",
            "missing_data": "None when fewer than 9 candles available",
            "limitations": "EMA is more responsive than SMA but recursive computation accumulates numerical error over very long histories",
        },
        {
            "name": "ema_21",
            "definition": "21-period EMA of close prices.",
            "formula": "same recursive formula with period=21",
            "input": "21+ candles",
            "lookback": "21 bars",
            "warmup": "20 bars after initial SMA",
            "missing_data": "None when fewer than 21 candles available",
            "limitations": "same as ema_9",
        },
        {
            "name": "ema_50",
            "definition": "50-period EMA of close prices.",
            "formula": "same recursive formula with period=50",
            "input": "50+ candles",
            "lookback": "50 bars",
            "warmup": "49 bars after initial SMA",
            "missing_data": "None when fewer than 50 candles available",
            "limitations": "same as ema_9; long EMA windows may be dominated by very old data if the price regime has changed",
        },
        {
            "name": "price_above_sma_20",
            "definition": "Binary indicator: 1 when the last close > SMA20, 0 when close <= SMA20, None when SMA20 is not available.",
            "formula": "I = 1 if C_last > SMA20 else 0",
            "input": "SMA20 and last close",
            "lookback": "depends on SMA20 warm-up",
            "warmup": "same as SMA20",
            "missing_data": "None when SMA20 is None",
            "limitations": "discrete indicator; may flip abruptly near the SMA20 value",
        },
        {
            "name": "sma_20_slope",
            "definition": "Slope of SMA20 per bar = (SMA20_now - SMA20_10bars_ago) / 10",
            "formula": "(SMA20_at_T - SMA20_at_T-minus_10bars) / 10",
            "input": "SMA20 computed over a rolling window",
            "lookback": "10+ bars beyond the SMA20 window",
            "warmup": "10+ bars beyond warm-up",
            "missing_data": "None when fewer than 30 candles available (20 for SMA20 + 10 for slope computation)",
            "limitations": "slope is a linear approximation of a potentially nonlinear trend; a positive slope does not guarantee continuation",
        },
        {
            "name": "sma_50_slope",
            "definition": "Slope of SMA50 per bar, computed over the last 10 bars.",
            "formula": "(SMA50_now - SMA50_10bars_ago) / 10",
            "input": "SMA50 and a 10-bar lookback for the ago value",
            "lookback": "10+ bars beyond SMA50 warm-up",
            "warmup": "10+ beyond SMA50 warm-up",
            "missing_data": "None when fewer than 60 candles available",
            "limitations": "same caveats as sma_20_slope",
        },
        {
            "name": "sma_crossover_20_50",
            "definition": "Signal when SMA20 crosses above (+) or below (-) SMA50.",
            "formula": "crossover detected if SMA20_prev <= SMA50_prev and SMA20_now > SMA50_now (above) or SMA20_prev >= SMA50_prev and SMA20_now < SMA50_now (below)",
            "input": "Candles with at least 50 bars of history",
            "lookback": "requires at least 50 bars for both SMAs",
            "warmup": "depends on SMA warm-up; typically after 100+ bars",
            "missing_data": "None when fewer than 50 candles available or crossover cannot be determined from the available data",
            "limitations": "crossover signals can be frequent and may include whipsaws; a single crossover is not a prediction of sustained trend",
        },
        {
            "name": "trend_strength",
            "definition": "Magnitude of (SMA_fast - SMA_slow) / SMA_slow, clipped to [0, 1]. Positive = uptrend, negative would indicate downtrend (sign handled by sign of result).",
            "formula": "trend_strength = clip([0,1], (SMA_fast - SMA_slow) / SMA_slow)",
            "input": "Candles with at least slow_ma_period bars",
            "lookback": "slow_ma_period bars (default 20)",
            "warmup": "same as slow MA warm-up",
            "missing_data": "None when slow_MA is 0 or fewer than slow_ma_period candles",
            "limitations": "magnitude clipped at 1; a value of 0.5 does not mean 'half-strength' in any absolute sense; it only means the fast MA is 50% of the slow MA above it",
        },
    ],
    "known_limitations": [
        "All moving averages are point-in-time: only candles with open_time_ms <= observation_timestamp_ms are used. This prevents look-ahead bias but means that early in a new interval's history, values may be None.",
        "SMA and EMA assume continuous, evenly spaced data. Hyperliquid perpetual markets operate 24/7, but gaps can occur during maintenance or extreme volatility events.",
        "EMA recursion may accumulate floating-point error over very long histories.",
        "Cross-sectional features (not in this family but in F) depend on the universe snapshot current at the observation timestamp. If no snapshot exists, the feature returns None.",
    ],
}

__all__ = [
    "compute_trend_feature",
    "TREND_META",
]


# ---------------------------------------------------------------------------
# End of trend.py
# ---------------------------------------------------------------------------
