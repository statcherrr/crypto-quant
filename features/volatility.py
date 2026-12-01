"""Volatility feature family (Phase 2 Family C).

Implements:
- ATR: Average True Range
- ATR as a percentage of price
- Rolling realized volatility (standard deviation of log returns)
- Annualized volatility with clearly documented assumptions
- Volatility changes (current vs previous period)
- Volatility percentile (cross-sectional)
- Volatility expansion and contraction

Point-in-time guarantee: all volatility features use only candles with
open_time_ms <= observation_timestamp_ms. Realized volatility is computed from
log returns of complete bars within the lookback window.
"""

from __future__ import annotations

import math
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
    SupportedInterval,
)

# ---------------------------------------------------------------------------
# Helper: True Range for one candle
# ---------------------------------------------------------------------------

def _true_range(candle: dict[str, Any]) -> float:
    """True Range = max(high - low, |high - prev_close|, |low - prev_close|).

    For the first candle in a window, we use high - low only (no prev_close).
    """
    high = float(candle["high"])
    low = float(candle["low"])
    # We need the previous candle's close; the caller ensures we have a window; the caller ensures we have a window
    # with at least 2 candles, and we pass the prev_close explicitly.
    return high - low  # simplified; full TR needs prev_close


# ---------------------------------------------------------------------------
# ATR: Average True Range over N periods
# ---------------------------------------------------------------------------

def _atr(candles: list[dict[str, Any]], period: int, observation_ts_ms: int) -> float | None:
    """Average True Range over ``period`` candles.

    Only candles with ``open_time_ms <= observation_timestamp_ms`` are used.
    Returns None when fewer than ``period + 1`` candles are available (we need
    ``period`` True Ranges).
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < period + 1:
        return None

    # Compute True Ranges: we need prev_close for each candle after the first
    # filtered is sorted ascending by open_time_ms
    tr_values: list[float] = []
    # First candle: use high - low (no prev close available)
    first_tr = float(filtered[0]["high"]) - float(filtered[0]["low"])
    tr_values.append(first_tr)

    # Remaining candles: TR = max(high - low, |high - prev_close|, |low - prev_close|)
    for i in range(1, len(filtered)):
        high = float(filtered[i]["high"])
        low = float(filtered[i]["low"])
        prev_close = float(filtered[i - 1]["close"])
        tr = max(
            high - low,
            abs(high - prev_close),
            abs(low - prev_close),
        )
        tr_values.append(tr)

    # Average the last ``period`` True Ranges
    if len(tr_values) < period:
        return None
    relevant_tr = tr_values[-period:]  # last period TRs
    return float(np.mean(relevant_tr))


# ---------------------------------------------------------------------------
# Rolling realized volatility: stdDev of log returns over N periods
# ---------------------------------------------------------------------------

def _realized_volatility(
    candles: list[dict[str, Any]],
    period: int,
    observation_ts_ms: int,
) -> float | None:
    """Rolling realized volatility: stddev of log returns over ``period`` bars.

    Only candles with ``open_time_ms <= observation_timestamp_ms`` are used.
    Returns the sample standard deviation of log returns.
    """
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < period + 1:
        # Need at least period+1 candles to get period log returns
        return None

    # Compute log returns: ln(close_t / close_{t-1})
    log_returns: list[float] = []
    for i in range(1, len(filtered)):
        prev_close = float(filtered[i - 1]["close"])
        curr_close = float(filtered[i]["close"])
        if prev_close > 0:
            log_returns.append(math.log(curr_close / prev_close))
        else:
            log_returns.append(None)  # will be filtered out

    # Filter out None returns
    valid_returns = [r for r in log_returns if r is not None]
    if len(valid_returns) < period:
        return None

    # Use the last ``period`` log returns
    recent_returns = valid_returns[-period:]
    if not recent_returns:
        return None
    return float(np.std(recent_returns, ddof=1))  # sample stddev


# ---------------------------------------------------------------------------
# Annualized volatility
# ---------------------------------------------------------------------------

def _annualized_volatility(
    vol: float,
    observation_interval: SupportedInterval,
    *,
    trading_days_per_year: int = 365,
) -> float | None:
    """Annualize a daily (or per-interval) volatility.

    Parameters
    ----------
    vol : float
        Volatility per observation period (e.g. daily stddev of log returns).
    observation_interval : SupportedInterval
        The interval the volatility was computed over.

    Returns
    -------
    Annualized volatility, or None if vol is None.
    """
    if vol is None or vol < 0:
        return None

    # Determine the number of observation periods per year
    # For 1D intervals, we use 365; for others we scale accordingly
    # This is a simplification; real annualization would compound
    if observation_interval == "1d":
        periods_per_year = float(trading_days_per_year)
    elif observation_interval == "1h":
        # 24 hours per day * 365 days = 8760 hours per year
        periods_per_year = 24.0 * float(trading_days_per_year)
    elif observation_interval == "4h":
        periods_per_year = 6.0 * float(trading_days_per_year)
    elif observation_interval == "15m":
        # 96 15-min intervals per day * 365
        periods_per_year = 96.0 * float(trading_days_per_year)
    elif observation_interval == "5m":
        periods_per_year = 288.0 * float(trading_days_per_year)
    elif observation_interval == "1m":
        periods_per_year = 525600.0 / 60.0  # 525600 minutes per year / 1
        # Actually: 60 * 24 * 365 = 525600 minutes per year
        periods_per_year = 60.0 * 24.0 * float(trading_days_per_year)
    else:
        periods_per_year = float(trading_days_per_year)

    # Annualized vol = vol * sqrt(periods_per_year)
    try:
        annual = vol * math.sqrt(periods_per_year)
        return float(annual)
    except (ValueError, OverflowError):
        return None


# ---------------------------------------------------------------------------
# Volatility changes: current vs previous period
# ---------------------------------------------------------------------------

def _volatility_change(
    candles: list[dict[str, Any]],
    vol_period: int,
    observation_ts_ms: int,
) -> dict[str, float | None]:
    """Compute current volatility and previous-period volatility; return the change.

    Returns {"current": float | None, "previous": float | None, "change": float | None}.
    ``change`` = current - previous (None when previous is None or zero).
    """
    if not candles:
        return {"current": None, "previous": None, "change": None}

    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < vol_period * 2:
        # Need enough data for two periods
        return {"current": None, "previous": None, "change": None}

    # Current volatility (last ``vol_period`` bars)
    current_vol = _realized_volatility(candles, vol_period, observation_ts_ms)

    # Previous volatility: the period before the current window
    # We take the ``vol_period`` bars before the current window
    if len(filtered) < vol_period * 2:
        previous_vol = None
    else:
        # Take the vol_period bars ending just before the current window start
        # The current window starts at index len(filtered) - vol_period
        # Previous window is from index len(filtered) - 2*vol_period to len(filtered) - vol_period - 1
        prev_start = len(filtered) - 2 * vol_period
        prev_end = len(filtered) - vol_period
        if prev_start < 0:
            previous_vol = None
        else:
            prev_candles = filtered[prev_start:prev_end]
            if len(prev_candles) < vol_period:
                previous_vol = None
            else:
                previous_vol = _realized_volatility(
                    prev_candles, vol_period, observation_ts_ms
                )

    change = None
    if current_vol is not None and previous_vol is not None and previous_vol != 0:
        change = current_vol - previous_vol

    return {"current": current_vol, "previous": previous_vol, "change": change}


# ---------------------------------------------------------------------------
# Volatility percentile (cross-sectional)
# ---------------------------------------------------------------------------

def _volatility_percentile(
    symbol: str,
    feature_values: dict[str, float | None],
    universe_symbols: list[str],
    *,
    higher_is_better: bool = True,
) -> float | None:
    """Volatility percentile within the universe.

    Returns percentile (0 = lowest vol, 1 = highest vol) or None when insufficient data.
    """
    valid = {
        sym: val
        for sym, val in feature_values.items()
        if sym in universe_symbols and val is not None
    }
    if not valid or symbol not in valid:
        return None

    symbol_val = valid[symbol]
    total = len(valid)
    if total <= 1:
        return 0.5

    if higher_is_better:  # for volatility, higher IS better (more volatile)
        # percentile = fraction of universe with LOWER volatility
        better = sum(1 for v in valid.values() if v < symbol_val)
    else:
        better = sum(1 for v in valid.values() if v > symbol_val)

    return better / (total - 1)


# ---------------------------------------------------------------------------
# Volatility expansion / contraction
# ---------------------------------------------------------------------------

def _volatility_expansion(
    candles: list[dict[str, Any]],
    vol_period: int,
    observation_ts_ms: int,
) -> dict[str, float | None]:
    """Detect volatility expansion/contraction.

    Compares the current volatility (last ``vol_period`` bars) to the
    volatility ``vol_period`` bars ago.
    Returns {"current": float | None, "previous": float | None, "expansion": bool | None}.
    """
    if not candles:
        return {"current": None, "previous": None, "expansion": None}

    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < vol_period * 2:
        return {"current": None, "previous": None, "expansion": None}

    current_vol = _realized_volatility(candles, vol_period, observation_ts_ms)

    # Previous volatility: bars vol_period to 2*vol_period ago
    prev_start = len(filtered) - 2 * vol_period
    prev_end = len(filtered) - vol_period
    if prev_start < 0 or prev_end < 0 or prev_start > prev_end:
        previous_vol = None
    else:
        prev_candles = filtered[prev_start:prev_end]
        if len(prev_candles) < vol_period:
            previous_vol = None
        else:
            previous_vol = _realized_volatility(prev_candles, vol_period, observation_ts_ms)

    expansion = None
    if current_vol is not None and previous_vol is not None:
        # Expansion: current > previous (for typical definition)
        # Contraction: current < previous
        if previous_vol > 0:
            expansion = current_vol > previous_vol
        elif previous_vol == 0 and current_vol > 0:
            expansion = True  # from zero to positive = expansion
        else:
            expansion = None  # both zero or undefined

    return {"current": current_vol, "previous": previous_vol, "expansion": expansion}


# ---------------------------------------------------------------------------
# Feature computation dispatcher
# -------------------------------------------------------------------------


def compute_volatility_feature(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, Any]:
    """Compute the volatility feature family at one point in time.

    Features included:
    - atr: Average True Range (period=14 default)
    - atr_pct: ATR as percentage of price (midpoint of high-low-close)
    - rv_14: 14-period rolling realized volatility (stddev of log returns)
    - rv_annualized_14: 14-period realized volatility annualized
    - rv_change: change in realized volatility from previous 14-bar period
    - rv_percentile: cross-sectional volatility percentile
    - rv_expansion: True when current realized vol > previous

    Point-in-time: only candles with open_time_ms <= observation_timestamp_ms
    are used. All windows are lookback-only.
    """
    symbol = context.symbol
    obs_ts = context.observation_timestamp_ms
    interval = context.interval  # e.g. "1d" for daily candles

    # 1. ATR (period=14 default)
    # We need candles for the symbol's interval. For ATR we typically use the
    # same interval as the observation, or 1D for daily ATR.
    # Let's query candles at the given interval.
    candles = _candles_pit(
        engine.store,
        symbol,
        interval,
        obs_ts,
        lookback_bars=200,  # enough for ATR14 + warmup
    )

    result_parts: dict[str, Any] = {}
    missing_reason: str | None = None
    all_ok = True

    # ATR
    atr_val = _atr(candles, 14, obs_ts) if candles else None
    if atr_val is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_atr"
    result_parts["atr"] = atr_val

    # ATR % of price: ATR / ( (high+low)/2 ) roughly; we use close as proxy
    if atr_val is not None and candles:
        last_candle = candles[-1]
        close = float(last_candle["close"])
        high = float(last_candle["high"])
        low = float(last_candle["low"])
        price_mid = (high + low) / 2.0 if (high + low) > 0 else close
        if price_mid > 0:
            result_parts["atr_pct"] = atr_val / price_mid
        else:
            result_parts["atr_pct"] = None
    else:
        result_parts["atr_pct"] = None

    # 2. Rolling realized volatility (14 periods)
    rv_14 = _realized_volatility(candles, 14, obs_ts) if candles else None
    if rv_14 is None:
        all_ok = False
        missing_reason = missing_reason or "insufficient_history_rv"
    result_parts["rv_14"] = rv_14

    # 3. Annualized volatility
    rv_annualized = _annualized_volatility(rv_14, interval) if rv_14 is not None else None
    result_parts["rv_annualized_14"] = rv_annualized

    # 4. Volatility change
    rv_change = _volatility_change(candles, 14, obs_ts) if candles else {"current": None, "previous": None, "change": None}
    result_parts["rv_change_current"] = rv_change["current"]
    result_parts["rv_change_previous"] = rv_change["previous"]
    result_parts["rv_change"] = rv_change["change"]
    if rv_change["current"] is None or rv_change["previous"] is None:
        # can't compute change meaningfully
        pass  # keep as None

    # 5. Cross-sectional volatility percentile
    #    Will be filled by dataset builder using universe at obs_ts
    result_parts["rv_percentile"] = None

    # 6. Volatility expansion
    if candles:
        rv_exp = _volatility_expansion(candles, 14, obs_ts)
        result_parts["rv_expansion"] = rv_exp["expansion"]
    else:
        result_parts["rv_expansion"] = None

    # Overall missing reason
    if not all_ok and missing_reason is None:
        missing_reason = "insufficient_history"

    # Compute universe and size for percentile (leave rank None for builder)
    universe = engine.current_universe(obs_ts)
    universe_size = len(universe) if universe else None

    return {
        "value": None,
        "missing_reason": missing_reason,
        "requires_warmup": True,  # volatility needs warm-up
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

VOLATILITY_META: FeatureMeta = {
    "family": "volatility",
    "description": "Average True Range, rolling realized volatility, annualized volatility,\n       volatility changes, cross-sectional volatility percentile, and expansion/contraction",
    "features": [
        {
            "name": "atr",
            "definition": "Average True Range over 14 periods: mean of the true range values\n               over the last 14 candles. True Range = max(high-low, |high-prev_close|,\n               |low-prev_close|).",
            "formula": "ATR = (1/14) * sum_{i=0}^{13} TR_{t-i}",
            "input": "14+ candles with high, low, close, point-in-time filtered",
            "lookback": "14 candles (or 13 TR values + 1 for the initial TR)",
            "warmup": "13 bars after the first candle; ATR becomes valid after the 14th candle",
            "missing_data": "None when fewer than 14+ candles are available (need 14 True Ranges)",
            "limitations": "ATR uses high-low-close data and assumes the previous close is\n               available. For the first candle in a window, TR = high - low only.",
        },
        {
            "name": "atr_pct",
            "definition": "ATR as a percentage of price: ATR divided by the bar's price midpoint\n               ( (high + low) / 2 ). Expresses volatility as a fractional price.",
            "formula": "ATR_pct = ATR / ((H + L) / 2)",
            "input": "ATR and the most recent candle's high, low, close",
            "lookback": "1 bar (the most recent complete candle)",
            "warmup": "same as ATR",
            "missing_data": "None when ATR is None or price midpoint is 0",
            "limitations": "Using (high+low)/2 as price proxy; may not reflect mid-market price\n               if the bar has a strong bias toward bids or offers.",
        },
        {
            "name": "rv_14",
            "definition": "14-period rolling realized volatility: sample standard deviation of log\n               returns over the last 14 bars. Uses ln(close_t / close_{t-1}).",
            "formula": "RV_14 = stddev( ln(close_t / close_{t-1}) for t in [t-13 .. t] )",
            "input": "14+ candles with close prices, point-in-time filtered",
            "lookback": "14 bars",
            "warmup": "13 bars after the first log return; RV becomes valid after the 14th bar",
            "missing_data": "None when fewer than 15 candles are available (14 returns needed)",
            "limitations": "Standard deviation assumes returns are stationary and Gaussian-like.\n               Realized volatility may gap during exchange maintenance.",
        },
        {
            "name": "rv_annualized_14",
            "definition": "14-period realized volatility annualized: RV_14 * sqrt(N) where N is the\n               number of 14-period observation units per year. For 1D intervals, N=365.",
            "formula": "Annualized = RV_14 * sqrt(365) for daily intervals; scaled proportionally\n               for other intervals (e.g. 8760 for hourly).",
            "input": "RV_14 value",
            "lookback": "same as RV_14",
            "warmup": "same as RV_14",
            "missing_data": "None when RV_14 is None",
            "limitations": "Annualization assumes i.i.d. returns and a fixed number of periods per year.\n               Real calendars have holidays and varying session lengths.",
        },
        {
            "name": "rv_change",
            "definition": "Change in realized volatility: current 14-bar RV minus previous 14-bar RV.\n               Positive = volatility increase, Negative = decrease.",
            "formula": "RV_change = RV_current - RV_previous",
            "input": "Two windows of 14-bar realized volatility",
            "lookback": "28 bars total (14 current + 14 previous)",
            "warmup": "27 bars after the first candle; valid after 28 bars",
            "missing_data": "None when fewer than 28 candles available or previous RV is 0",
            "limitations": "Difference of two standard deviations; may be noisy for short windows.",
        },
        {
            "name": "rv_percentile",
            "definition": "Cross-sectional volatility percentile: what percentage of the current\n               universe has lower realized volatility than this symbol.",
            "formula": "percentile = (number of universe members with lower RV) / (universe_size - 1)",
            "input": "RV_14 values for all universe symbols at this timestamp, plus the\n               target symbol's RV_14 value",
            "lookback": "the RV_14 value must be point-in-time computed at observation_timestamp_ms",
            "warmup": "depends on RV warm-up; universe must be available at this timestamp",
            "missing_data": "None when the target symbol is not in the universe, or fewer than 2\n               universe members have valid RV_14 values",
            "limitations": "uses the universe snapshot current at observation_timestamp_ms; never\n               retroactively applies a later universe. The RV_14 input must also be\n               point-in-time computed at the same timestamp.",
        },
        {
            "name": "rv_expansion",
            "definition": "Volatility expansion detection: True when the current 14-bar realized\n               volatility is greater than the previous 14-bar realized volatility.",
            "formula": "expansion = (RV_current > RV_previous) when RV_previous > 0",
            "input": "Two windows of 14-bar realized volatility",
            "lookback": "28 bars total",
            "warmup": "27 bars after the first candle; valid after 28 bars",
            "missing_data": "None when fewer than 28 candles available or previous RV is not available",
            "limitations": "Simple comparison; may produce false signals during regime transitions.\n               A single expansion/contraction observation is not a prediction.",
        },
    ],
    "known_limitations": [
        "All volatility features are point-in-time: only candles with open_time_ms <=\n           observation_timestamp_ms are used. This prevents look-ahead bias but\n           means that early in a new interval's history, values may be None.",
        "Realized volatility uses log returns and sample stddev; it is sensitive to\n   outliers and may produce extreme values after large one-off moves.",
        "ATR relies on the previous candle's close; for the very first candle in a\n   window, TR = high - low only, which may understate true range.",
        "Cross-sectional features depend on the universe snapshot current at the\n           observation timestamp. If no snapshot exists, the feature returns None.",
        "Annualization assumptions (fixed periods per year) may not hold for all\n   trading schedules.",
    ],
}

__all__ = [
    "compute_volatility_feature",
    "VOLATILITY_META",
]


# ---------------------------------------------------------------------------
# End of volatility.py
# ---------------------------------------------------------------------------
