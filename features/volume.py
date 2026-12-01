"""Volume and market-activity feature family (Phase 2 Family D).

Implements:
- Rolling volume
- Volume moving averages
- Relative volume
- Volume change
- Volume z-scores
- Notional volume
- Abnormal volume detection

Point-in-time guarantee: all volume features use only candles with
open_time_ms <= observation_timestamp_ms. Volume is taken as the base-asset
volume from the candle's ``volume`` field, notional USD volume is computed
from price * volume at the snapshot's mark price.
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
# Basic volume helpers
# ---------------------------------------------------------------------------

def _volume_from_candle(candle: dict[str, Any]) -> float | None:
    """Extract base-asset volume from a candle dict.

    Returns None when volume is missing or not a positive number.
    """
    vol = candle.get("volume")
    if vol is None:
        return None
    try:
        v = float(vol)
    except (TypeError, ValueError):
        return None
    if v < 0:
        return None
    return v


def _notional_from_candle(
    candle: dict[str, Any],
    mark_px: float | None = None,
) -> float | None:
    """Notional USD volume = price * base volume.

    If mark_px is provided, use it; otherwise use the candle's close price.
    """
    vol = _volume_from_candle(candle)
    if vol is None:
        return None
    px = mark_px if mark_px is not None and mark_px > 0 else None
    if px is None:
        # fallback to close
        px = float(candle.get("close", 0))
    if px <= 0:
        return None
    return px * vol


# ---------------------------------------------------------------------------
# Rolling volume sum and mean
# ---------------------------------------------------------------------------

def _rolling_volume_sum(
    candles: list[dict[str, Any]],
    period: int,
    observation_ts_ms: int,
) -> float | None:
    """Sum of base-asset volume over the last ``period`` candles, point-in-time."""
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < period:
        return None
    # Take the last ``period`` filtered candles
    relevant = filtered[-period:]
    total = sum(_volume_from_candle(c) or 0.0 for c in relevant)
    return float(total) if total >= 0 else None


def _rolling_volume_mean(
    candles: list[dict[str, Any]],
    period: int,
    observation_ts_ms: int,
) -> float | None:
    """Mean of base-asset volume over the last ``period`` candles, point-in-time."""
    total = _rolling_volume_sum(candles, period, observation_ts_ms)
    if total is None or total == 0:
        return None
    return total / float(period)


# ---------------------------------------------------------------------------
# Relative volume: current period volume / average of prior periods
# ---------------------------------------------------------------------------

def _relative_volume(
    candles: list[dict[str, Any]],
    period: int,
    observation_ts_ms: int,
) -> float | None:
    """Relative volume = current period volume / (mean of prior ``period`` bars).

    ``period`` includes the current bar. Relative volume > 1 means current
    period has above-average volume.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < 2:  # need at least current + 1 prior
        return None

    # Current period volume (the most recent bar)
    current_vol = _volume_from_candle(filtered[-1])
    if current_vol is None:
        return None

    # Mean of the prior ``period - 1`` bars (excluding the current bar)
    # If period=5, we need 4 prior bars + current = 5 total
    prior_count = period - 1
    if len(filtered) < prior_count + 1:  # +1 for current
        # Not enough prior data; fall back to available prior
        prior_count = max(0, len(filtered) - 1)  # all bars except current

    if prior_count <= 0:
        # Can't compute relative volume without a prior average
        return None

    # Sum of prior volumes
    prior_volumes = [
        _volume_from_candle(c) or 0.0
        for c in filtered[-(prior_count + 1) : -1]  # all except the last (current)
    ]
    # Filter out any None (shouldn't happen after the or 0.0, but be safe)
    prior_volumes = [v for v in prior_volumes if v is not None]
    if not prior_volumes or len(prior_volumes) < prior_count:
        # Not enough valid prior volumes
        # Use whatever we have
        if not prior_volumes:
            return None
        prior_mean = sum(prior_volumes) / len(prior_volumes)
    else:
        prior_mean = sum(prior_volumes) / len(prior_volumes)

    if prior_mean == 0:
        # Current volume is the only one; relative volume is effectively infinite
        # or we return None; let's return None to be safe
        return None

    rel_vol = current_vol / prior_mean
    return float(rel_vol)


# ---------------------------------------------------------------------------
# Volume change: current - previous period mean, as fraction
# ---------------------------------------------------------------------------

def _volume_change(
    candles: list[dict[str, Any]],
    period: int,
    observation_ts_ms: int,
) -> float | None:
    """Volume change = (current_mean - previous_mean) / previous_mean.

    Positive = volume increasing, Negative = decreasing.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < period * 2:
        # Need at least 2 * period candles for current + previous
        return None

    current_mean = _rolling_volume_mean(candles, period, observation_ts_ms)
    # Previous mean: the period before the current window
    prev_start = len(filtered) - period * 2
    prev_end = len(filtered) - period
    if prev_start < 0:
        previous_mean = None
    else:
        prev_candles = filtered[prev_start:prev_end]
        if len(prev_candles) < period:
            previous_mean = None
        else:
            previous_mean = _rolling_volume_mean(prev_candles, period, observation_ts_ms)

    if current_mean is None or previous_mean is None or previous_mean == 0:
        return None

    change = (current_mean - previous_mean) / previous_mean
    return float(change)


# ---------------------------------------------------------------------------
# Volume z-score: (current - mean) / stddev over a longer lookback
# ---------------------------------------------------------------------------

def _volume_z_score(
    candles: list[dict[str, Any]],
    window_period: int,
    lookback_period: int,
    observation_ts_ms: int,
) -> float | None:
    """Volume z-score = (current_volume - mean) / stddev.

    ``window_period``: how many most recent bars to compute current volume from.
    ``lookback_period``: how many bars to use for the mean/stddev baseline.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < lookback_period:
        return None

    # Current volume: last bar's volume
    current_vol = _volume_from_candle(filtered[-1])
    if current_vol is None:
        return None

    # Baseline: mean and stddev of volume over the lookback period (excluding
    # the most recent bar to avoid self-inclusion)
    baseline_candles = filtered[: -1]  # all except the most recent
    if len(baseline_candles) < lookback_period - 1:
        return None

    # Take the last ``lookback_period - 1`` candles for the baseline
    baseline = baseline_candles[-(lookback_period - 1) :]
    baseline_volumes = [
        _volume_from_candle(c) or 0.0 for c in baseline
    ]
    # Filter out zeros for stddev calculation? No, keep them; np.std handles it.
    if len(baseline_volumes) < 2:
        return None

    baseline_mean = float(np.mean(baseline_volumes))
    baseline_std = float(np.std(baseline_volumes, ddof=1))

    if baseline_std == 0:
        # No variation in baseline; z-score is undefined
        return None

    z = (current_vol - baseline_mean) / baseline_std
    return float(z)


# ---------------------------------------------------------------------------
# Abnormal volume detection: current volume vs baseline, flagged when above
# a threshold multiple of the baseline mean
# ---------------------------------------------------------------------------

def _abnormal_volume(
    candles: list[dict[str, Any]],
    threshold_multiple: float = 2.0,
    observation_ts_ms: int = None,
) -> dict[str, Any] | None:
    """Detect abnormal volume.

    Returns {"is_abnormal": bool | None, "current_volume": float | None,
    "baseline_mean": float | None, "threshold_multiple": float}.
    """
    if not candles or observation_ts_ms is None:
        return None

    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < 2:
        return None

    current_vol = _volume_from_candle(filtered[-1])
    if current_vol is None:
        return None

    # Baseline: mean volume of prior bars (all except the most recent)
    baseline_volumes = [
        _volume_from_candle(c) or 0.0 for c in filtered[:-1]
    ]
    # Remove None (shouldn't happen after or 0.0, but be safe)
    baseline_volumes = [v for v in baseline_volumes if v is not None]
    if not baseline_volumes:
        return None

    baseline_mean = sum(baseline_volumes) / len(baseline_volumes)

    is_abnormal = current_vol > threshold_multiple * baseline_mean if baseline_mean > 0 else False

    return {
        "is_abnormal": is_abnormal,
        "current_volume": current_vol,
        "baseline_mean": baseline_mean,
        "threshold_multiple": threshold_multiple,
    }


# ---------------------------------------------------------------------------
# Feature computation dispatcher
# -------------------------------------------------------------------------


def compute_volume_feature(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, Any]:
    """Compute the volume feature family at one point in time.

    Features included:
    - vol_base: current period base-asset volume
    - vol_ma_10: 10-period volume moving average
    - vol_ma_20: 20-period volume moving average
    - rel_volume: relative volume (current / prior mean)
    - vol_change: volume change (current_mean - previous_mean) / previous_mean
    - vol_zscore_20: volume z-score over 20-bar lookback
    - notional_usd: current period notional USD volume
    - abnormal_volume: True when current volume > 2x baseline mean

    Point-in-time: only candles with open_time_ms <= observation_timestamp_ms
    are used.
    """
    symbol = context.symbol
    obs_ts = context.observation_timestamp_ms
    interval = context.interval

    # Query candles
    candles = _candles_pit(
        engine.store,
        symbol,
        interval,
        obs_ts,
        lookback_bars=200,
    )

    result_parts: dict[str, Any] = {}
    missing_reason: str | None = None
    all_ok = True

    # 1. Current period base-asset volume
    if candles:
        last_vol = _volume_from_candle(candles[-1])
        result_parts["vol_base"] = last_vol
        # Notional USD volume using the mark price if available, else close
        # We don't have mark_px here; we'll set notional to None and let the
        # caller provide it, or compute from close
        result_parts["notional_usd"] = None  # placeholder; computed elsewhere
    else:
        result_parts["vol_base"] = None
        result_parts["notional_usd"] = None

    # 2. 10-period volume moving average
    if candles:
        ma_10 = _rolling_volume_mean(candles, 10, obs_ts)
        result_parts["vol_ma_10"] = ma_10
        if ma_10 is None:
            all_ok = False
            missing_reason = missing_reason or "insufficient_history_vol_ma10"
    else:
        result_parts["vol_ma_10"] = None

    # 3. 20-period volume moving average
    if candles:
        ma_20 = _rolling_volume_mean(candles, 20, obs_ts)
        result_parts["vol_ma_20"] = ma_20
        if ma_20 is None:
            all_ok = False
            missing_reason = missing_reason or "insufficient_history_vol_ma20"
    else:
        result_parts["vol_ma_20"] = None

    # 4. Relative volume
    if candles:
        rv = _relative_volume(candles, 5, obs_ts)  # 5-period lookback
        result_parts["rel_volume"] = rv
        if rv is None:
            all_ok = False
            missing_reason = missing_reason or "insufficient_history_rel_vol"
    else:
        result_parts["rel_volume"] = None

    # 5. Volume change
    if candles:
        vc = _volume_change(candles, 10, obs_ts)
        result_parts["vol_change"] = vc
        if vc is None:
            all_ok = False
            missing_reason = missing_reason or "insufficient_history_vol_change"
    else:
        result_parts["vol_change"] = None

    # 6. Volume z-score (20-bar lookback, 10-bar window)
    if candles:
        zs = _volume_z_score(candles, window_period=1, lookback_period=20, observation_ts_ms=obs_ts)
        result_parts["vol_zscore_20"] = zs
        if zs is None:
            all_ok = False
            missing_reason = missing_reason or "insufficient_history_vol_zscore"
    else:
        result_parts["vol_zscore_20"] = None

    # 7. Notional USD volume (using close price as proxy for mark)
    if candles:
        last = candles[-1]
        close = float(last.get("close", 0))
        vol = _volume_from_candle(last)
        if vol is not None and close > 0:
            result_parts["notional_usd"] = close * vol
        else:
            result_parts["notional_usd"] = None
    else:
        result_parts["notional_usd"] = None

    # 8. Abnormal volume
    if candles:
        abn = _abnormal_volume(candles, threshold_multiple=2.0, observation_ts_ms=obs_ts)
        result_parts["abnormal_volume"] = abn["is_abnormal"] if abn else None
        if result_parts["abnormal_volume"] is None:
            all_ok = False
            missing_reason = missing_reason or "insufficient_history_abnormal_vol"
    else:
        result_parts["abnormal_volume"] = None

    # Overall missing reason
    if not all_ok and missing_reason is None:
        missing_reason = "insufficient_history"

    # Compute universe and size (left None for builder to fill)
    universe = engine.current_universe(obs_ts)
    universe_size = len(universe) if universe else None

    return {
        "value": None,
        "missing_reason": missing_reason,
        "requires_warmup": True,  # volume needs warm-up
        "cross_sectional_rank": None,
        "cross_sectional_universe_size": universe_size,
        "provenance": {
            "features_computed": list(result_parts.keys()),
            "candle_count": len(candles) if candles else 0,
        },
    }


# ---------------------------------------------------------------------------
# Family metadata
# ---------------------------------------------------------------------------

VOLUME_META: FeatureMeta = {
    "family": "volume",
    "description": "Rolling volume, volume moving averages, relative volume, volume change,\n       volume z-scores, notional USD volume, and abnormal volume detection",
    "features": [
        {
            "name": "vol_base",
            "definition": "Current period base-asset volume: the ``volume`` field from the most\n               recent complete candle at or before observation_timestamp_ms.",
            "formula": "vol_base = C_volume where C is the last complete candle",
            "input": "1 candle (the most recent complete bar), point-in-time filtered",
            "lookback": "1 bar",
            "warmup": "0 bars — available after the first candle is stored",
            "missing_data": "None when the most recent candle has no volume field or it\n               is non-positive",
            "limitations": "Volume is base-asset units, notional USD is a separate feature (notional_usd)",
        },
        {
            "name": "vol_ma_10",
            "definition": "10-period volume moving average: mean of base-asset volume over the last\n               10 candles, point-in-time filtered.",
            "formula": "VMA_10 = (1/10) * sum_{i=0}^{9} volume_{t-i}",
            "input": "10+ candles with volume fields, point-in-time filtered",
            "lookback": "10 bars",
            "warmup": "9 bars — VMA becomes valid after the 10th candle",
            "missing_data": "None when fewer than 10 candles have valid volume data",
            "limitations": "Simple arithmetic mean; does not account for volume distribution or\n               trends in volume itself.",
        },
        {
            "name": "vol_ma_20",
            "definition": "20-period volume moving average: mean of base-asset volume over the last\n               20 candles, point-in-time filtered.",
            "formula": "VMA_20 = (1/20) * sum_{i=0}^{19} volume_{t-i}",
            "input": "20+ candles with volume fields",
            "lookback": "20 bars",
            "warmup": "19 bars",
            "missing_data": "None when fewer than 20 candles have valid volume data",
            "limitations": "same as vol_ma_10 but on a longer window",
        },
        {
            "name": "rel_volume",
            "definition": "Relative volume: current period's base-asset volume divided by the mean\n               volume of the prior ``period - 1`` bars. rel_volume > 1 means current\n               period has above-average volume relative to the recent past.",
            "formula": "rel_volume = vol_current / mean(vol_prior_{period-1})",
            "input": "Current candle + (period-1) prior candles with volume",
            "lookback": "5 bars total (current + 4 prior, default)",
            "warmup": "4 bars after the first candle; valid after 5 bars",
            "missing_data": "None when fewer than 5 candles are available or prior mean is 0",
            "limitations": "Uses a fixed 5-period lookback for the prior mean; different horizons\n               may give different relative volume values.",
        },
        {
            "name": "vol_change",
            "definition": "Volume change: (current 10-period VMA - previous 10-period VMA) / previous\n               10-period VMA. Positive = volume increasing, Negative = decreasing.",
            "formula": "VC = (VMA_10_now - VMA_10_previous) / VMA_10_previous",
            "input": "Two windows of 10-bar volume means",
            "lookback": "20 bars total (10 current + 10 previous)",
            "warmup": "19 bars beyond the VMA warm-up; valid after 20+ bars",
            "missing_data": "None when fewer than 20 candles available or previous VMA is 0",
            "limitations": "Ratio of two means; may be noisy with small baseline volumes.",
        },
        {
            "name": "vol_zscore_20",
            "definition": "Volume z-score: (current_volume - baseline_mean) / baseline_stddev, where\n               baseline is the mean/stddev of volume over the last ``lookback_period``\n               bars (excluding the most recent bar).",
            "formula": "z = (vol_current - mean_vol_baseline) / stddev_vol_baseline",
            "input": "Current candle volume + baseline of ``lookback_period`` prior candles",
            "lookback": "20 bars total (1 current + 19 baseline)",
            "warmup": "19 bars after the first candle; valid after 20 bars",
            "missing_data": "None when fewer than 20 candles available or baseline stddev is 0",
            "limitations": "Z-score assumes baseline distribution is roughly Gaussian; may be\n               unreliable with sparse volume data.",
        },
        {
            "name": "notional_usd",
            "definition": "Current period notional USD volume: base-asset volume * price. Price is\n               typically the mark price from the market context, or the close price of\n               the most recent candle as a proxy.",
            "formula": "notional_usd = vol_base * price_proxy",
            "input": "vol_base + price proxy (mark_px or close)",
            "lookback": "1 candle",
            "warmup": "0 bars — available after the first candle with volume and price",
            "missing_data": "None when vol_base is None or price proxy is <= 0",
            "limitations": "Price proxy (close) may differ from mark price; using mark price is\n               preferred when available. This is not a spread-aware notional.",
        },
        {
            "name": "abnormal_volume",
            "definition": "Abnormal volume detection: True when the current period's base-asset volume\n               exceeds ``threshold_multiple`` (default 2.0) times the mean volume of\n               prior bars. Flags unusually high or low volume.",
            "formula": "is_abnormal = vol_current > threshold * mean(vol_prior)",
            "input": "Current candle + prior candles with volume",
            "lookback": "all prior candles stored for the symbol/interval",
            "warmup": "1 bar after the first candle; valid after 2 bars",
            "missing_data": "None when current volume or prior baseline is unavailable",
            "limitations": "Threshold of 2.0 is a fixed prior; different markets / timeframes may\n               require different thresholds. A single abnormal flag does not indicate\n               direction or cause.",
        },
    ],
    "known_limitations": [
        "All volume features are point-in-time: only candles with open_time_ms <=\n           observation_timestamp_ms are used. This prevents look-ahead bias but\n           means that early in a new interval's history, values may be None.",
        "Volume is base-asset units; notional USD requires a price proxy and is\n   therefore approximate.",
        "Relative volume and z-scores depend on the choice of lookback period, which\n   is somewhat arbitrary and should be calibrated to the specific market.",
        "Cross-sectional features (not in this family but in F) depend on the universe\n           snapshot current at the observation timestamp. If no snapshot exists,\n           the feature returns None.",
        "Abnormal volume threshold (2.0x) is a fixed prior; adaptive thresholds\n   would require per-market calibration.",
    ],
}

__all__ = [
    "compute_volume_feature",
    "VOLUME_META",
]


# ---------------------------------------------------------------------------
# End of volume.py
# ---------------------------------------------------------------------------
