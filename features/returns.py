"""Returns and momentum feature family (Phase 2 Family A).

Implements:
- 1H, 4H, and 1D percentage returns
- Log returns
- Rolling momentum
- Multi-period momentum
- Rate of change
- Cross-sectional relative strength
- Rolling cumulative returns

Point-in-time guarantee: all returns use only candles whose open_time_ms <=
observation_timestamp_ms. The feature computes the return from the open at
T - N periods to the close at T (or the most recent close available).
"""

from __future__ import annotations

import math
from typing import Any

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
# Simple return: (close - open) / open
# ---------------------------------------------------------------------------

def _simple_return(open_px: float | None, close_px: float | None) -> float | None:
    """(close - open) / open. Returns None when either is None or open == 0."""
    if open_px is None or close_px is None or open_px == 0:
        return None
    return (close_px - open_px) / open_px


# ---------------------------------------------------------------------------
# Log return: ln(close / open), derived as ln(1 + simple_ret)
# ---------------------------------------------------------------------------

def _log_return_from_simple(simple_ret: float | None) -> float | None:
    """log(close / open) = ln(1 + (close - open) / open) = ln(1 + simple_ret)."""
    if simple_ret is None or simple_ret <= -1:
        return None
    return math.log1p(simple_ret)


# ---------------------------------------------------------------------------
# Query candles and compute returns
# ---------------------------------------------------------------------------

def _return_for_interval(
    engine: FeatureEngine,
    symbol: str,
    interval: SupportedInterval,
    observation_ts_ms: int,
) -> float | None:
    """Compute simple percentage return for one interval, point-in-time."""
    candles = _candles_pit(
        engine.store,
        symbol,
        interval,
        observation_ts_ms,
        lookback_bars=100,
    )
    if not candles:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if not filtered:
        return None
    last = filtered[-1]
    open_px = last.get("open")
    close_px = last.get("close")
    if open_px is None or close_px is None:
        return None
    return _simple_return(float(open_px), float(close_px))


# ---------------------------------------------------------------------------
# Feature: ret_1h, ret_4h, ret_1d
# ---------------------------------------------------------------------------

def _compute_basic_returns(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, float | None]:
    """Compute ret_1h, ret_4h, ret_1d for the given context."""
    symbol = context.symbol
    obs_ts = context.observation_timestamp_ms

    ret_1h = _return_for_interval(engine, symbol, "1h", obs_ts)
    ret_4h = _return_for_interval(engine, symbol, "4h", obs_ts)
    ret_1d = _return_for_interval(engine, symbol, "1d", obs_ts)

    return {"ret_1h": ret_1h, "ret_4h": ret_4h, "ret_1d": ret_1d}


# ---------------------------------------------------------------------------
# Feature: log_ret_1h, log_ret_4h
# ---------------------------------------------------------------------------

def _compute_log_returns(
    basic: dict[str, float | None],
) -> dict[str, float | None]:
    """Derive log returns from simple returns."""
    result: dict[str, float | None] = {}
    for key in ("ret_1h", "ret_4h"):
        if basic[key] is not None:
            result[f"log_{key}"] = _log_return_from_simple(basic[key])
        else:
            result[f"log_{key}"] = None
    return result


# ---------------------------------------------------------------------------
# Feature: mom_5h, mom_1d — multi-period momentum / ROC
# ---------------------------------------------------------------------------

def _multi_period_roc(
    engine: FeatureEngine,
    symbol: str,
    interval: SupportedInterval,
    periods: int,
    observation_ts_ms: int,
) -> float | None:
    """Rate of change over ``periods`` intervals, point-in-time.

    ROC = (close_now - open_N_periods_ago) / open_N_periods_ago
    """
    candles = _candles_pit(
        engine.store,
        symbol,
        interval,
        observation_ts_ms,
        lookback_bars=periods + 2,
    )
    if len(candles) < periods + 2:
        return None
    filtered = verify_point_in_time(candles, observation_ts_ms)
    if len(filtered) < periods + 2:
        return None
    # Candles sorted ascending by open_time_ms
    current_close = float(filtered[-1]["close"])
    ago_open = float(filtered[-(periods + 1)]["open"])
    if ago_open == 0:
        return None
    return (current_close - ago_open) / ago_open


def _compute_momentum(
    engine: FeatureEngine,
    context: FeatureContext,
    periods: int,
    interval: SupportedInterval,
) -> float | None:
    """Compute momentum over ``periods`` intervals."""
    return _multi_period_roc(
        engine,
        context.symbol,
        interval,
        periods,
        context.observation_timestamp_ms,
    )


# ---------------------------------------------------------------------------
# Feature: cum_4h — 4H rolling cumulative return (4 periods)
# ---------------------------------------------------------------------------

def _cumulative_return_from_returns(ret_list: list[float | None]) -> float | None:
    """Compound a list of simple returns: prod(1+r_i) - 1.

    None if any component is None.
    """
    if not ret_list or any(r is None for r in ret_list):
        return None
    product = 1.0
    for r in ret_list:
        product *= 1.0 + r
    return product - 1.0


def _compute_cumulative_4h(
    engine: FeatureEngine,
    context: FeatureContext,
) -> float | None:
    """4H cumulative return over the last 4 periods.

    We need 4 returns from 4H candles. Each return uses the last complete 4H bar.
    """
    # Get 4H candles, compute 4 individual returns, then compound
    candles = _candles_pit(
        engine.store,
        context.symbol,
        "4h",
        context.observation_timestamp_ms,
        lookback_bars=20,
    )
    if len(candles) < 5:
        return None
    filtered = verify_point_in_time(candles, context.observation_timestamp_ms)
    if len(filtered) < 5:
        return None

    # Compute 4 period returns from the 4 most recent complete 4H bars
    returns_list: list[float | None] = []
    # We'll take bars at indices -1, -2, -3, -4 (most recent to 4th prior)
    for i in range(1, 5):  # i = 1,2,3,4 = 1st to 4th prior
        ago_idx = -i - 1  # index of the open i periods ago
        if abs(ago_idx) > len(filtered):
            returns_list.append(None)
            continue
        current_close = float(filtered[-1]["close"])
        ago_open = float(filtered[ago_idx]["open"])
        if ago_open == 0:
            returns_list.append(None)
            continue
        period_ret = (current_close - ago_open) / ago_open
        returns_list.append(period_ret)

    # Check none missing
    if any(r is None for r in returns_list):
        return None

    # Compound
    return _cumulative_return_from_returns(returns_list)


# ---------------------------------------------------------------------------
# Feature: xt_relative_strength — cross-sectional relative strength
# ---------------------------------------------------------------------------

def _cross_sectional_relative_strength(
    symbol: str,
    feature_values: dict[str, float | None],
    universe_symbols: list[str],
    *,
    higher_is_better: bool = True,
) -> float | None:
    """Relative strength percentile of this symbol's value within the universe.

    Returns percentile (0 = worst, 1 = best) or None when insufficient data.
    """
    # Filter to valid (non-None) values for symbols in the universe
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
        return 0.5  # single member: assign midpoint

    # Count how many universe members have a better value
    if higher_is_better:
        better = sum(1 for v in valid.values() if v > symbol_val)
    else:
        better = sum(1 for v in valid.values() if v < symbol_val)

    return better / (total - 1)


# ---------------------------------------------------------------------------
# Feature computation dispatcher
# -------------------------------------------------------------------------


def compute_returns_feature(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, Any]:
    """Compute the returns feature family at one point in time.

    Features included:
    - ret_1h: 1H percentage return
    - ret_4h: 4H percentage return
    - ret_1d: 1D percentage return
    - log_ret_1h: 1H log return
    - log_ret_4h: 4H log return
    - mom_5h: 5H momentum (5-period 1H ROC)
    - mom_1d: 1D momentum (1D ROC)
    - roc_5h: 5H rate of change (same as mom_5h)
    - cum_4h: 4H rolling cumulative return (4 periods)
    - xt_relative_strength: cross-sectional relative strength percentile

    Point-in-time: only candles with open_time_ms <= observation_timestamp_ms
    are used. Incomplete current bars are excluded by verify_point_in_time.
    """
    symbol = context.symbol
    obs_ts = context.observation_timestamp_ms

    # 1. Basic percentage returns
    basic = _compute_basic_returns(engine, context)

    # 2. Log returns (derived)
    log_returns = _compute_log_returns(basic)

    # 3. Momentum features
    mom_5h = _compute_momentum(engine, context, 5, "1h")
    mom_1d = _compute_momentum(engine, context, 1, "1d")
    roc_5h = mom_5h  # ROC and momentum are synonymous at the same horizon

    # 4. Cumulative return
    cum_4h = _compute_cumulative_4h(context)  # note: engine not needed separately

    # 5. Cross-sectional relative strength
    #    We'll set this to None here; the dataset builder will fill it using
    #    the universe at the observation timestamp.
    xt_relative_strength = None

    # Collect all computed values and missing reasons
    all_values = {}
    all_values.update(basic)
    all_values.update(log_returns)
    all_values["mom_5h"] = mom_5h
    all_values["mom_1d"] = mom_1d
    all_values["roc_5h"] = roc_5h
    all_values["cum_4h"] = cum_4h
    all_values["xt_relative_strength"] = xt_relative_strength

    # Determine overall missing reason
    missing_reasons: list[str] = []
    for k, v in all_values.items():
        if v is None:
            missing_reasons.append(f"{k}: insufficient_history")
    missing_reason = "; ".join(missing_reasons) if missing_reasons else None

    # Compute cross-sectional universe size and rank (later filled by dataset builder)
    universe = engine.current_universe(obs_ts)
    universe_size = len(universe) if universe else None
    # rank will be set by the builder

    return {
        "value": None,  # individual values are accessible via the dict keys
        "missing_reason": missing_reason,
        "requires_warmup": False,  # each feature has its own warm-up requirement
        "cross_sectional_rank": None,  # filled by dataset builder
        "cross_sectional_universe_size": universe_size,
        "provenance": {
            "features_computed": list(all_values.keys()),
            "candle_counts": {
                "1h": len(
                    _candles_pit(
                        engine.store, symbol, "1h", obs_ts, lookback_bars=100
                    )
                ),
                "4h": len(
                    _candles_pit(
                        engine.store, symbol, "4h", obs_ts, lookback_bars=50
                    )
                ),
                "1d": len(
                    _candles_pit(
                        engine.store, symbol, "1d", obs_ts, lookback_bars=30
                    )
                ),
            },
        },
    }


# ---------------------------------------------------------------------------
# Exports — family metadata
# ---------------------------------------------------------------------------

RETURNS_META: FeatureMeta = {
    "family": "returns",
    "description": "Percentage returns, log returns, momentum, ROC, cumulative returns, and cross-sectional relative strength",
    "features": [
        {
            "name": "ret_1h",
            "definition": "1H percentage return = (close - open) / open of the last complete 1H bar at or before observation_timestamp_ms",
            "formula": "(C_close - C_open) / C_open where C is the last complete 1H candle",
            "input": "1H candles, point-in-time filtered",
            "lookback": "1 bar (the most recent complete bar at or before T)",
            "warmup": "0 bars — available after the first 1H candle is stored",
            "missing_data": "returns None when fewer than 2 1H candles are available; the current incomplete bar should not be used unless the downstream code explicitly allows it",
            "limitations": "uses only the most recent complete bar; does not average over multiple bars. Log return is derived from the simple return to preserve point-in-time consistency",
        },
        {
            "name": "ret_4h",
            "definition": "4H percentage return = (close - open) / open of the last complete 4H bar at or before observation_timestamp_ms",
            "formula": "(C_close - C_open) / C_open",
            "input": "4H candles, point-in-time filtered",
            "lookback": "1 bar",
            "warmup": "0 bars — available after the first 4H candle is stored",
            "missing_data": "None when fewer than 2 4H candles available",
            "limitations": "same as ret_1h but on 4H resolution",
        },
        {
            "name": "ret_1d",
            "definition": "1D percentage return = (close - open) / open of the last complete 1D bar at or before observation_timestamp_ms",
            "formula": "(C_close - C_open) / C_open",
            "input": "1D candles, point-in-time filtered",
            "lookback": "1 bar",
            "warmup": "0 bars",
            "missing_data": "None when fewer than 2 1D candles available",
            "limitations": "same as ret_1h but on 1D resolution. 24/7 assumption for perpetuals",
        },
        {
            "name": "log_ret_1h",
            "definition": "1H log return = ln(close / open) derived from the 1H simple return",
            "formula": "ln(1 + (C_close - C_open) / C_open) = ln(1 + ret_1h)",
            "input": "1H candles",
            "lookback": "1 bar",
            "warmup": "0 bars",
            "missing_data": "Same condition as ret_1h",
            "limitations": "derived, not independently measured",
        },
        {
            "name": "log_ret_4h",
            "definition": "4H log return = ln(close / open) derived from the 4H simple return",
            "formula": "ln(1 + ret_4h)",
            "input": "4H candles",
            "lookback": "1 bar",
            "warmup": "0 bars",
            "missing_data": "Same condition as ret_4h",
            "limitations": "derived, not independently measured",
        },
        {
            "name": "mom_5h",
            "definition": "5H momentum = ROC over 5 periods of 1H bars = (close_now - open_5h_ago) / open_5h_ago",
            "formula": "(close_at_T - open_at_T_minus_5h) / open_at_T_minus_5h",
            "input": "1H candles, point-in-time filtered",
            "lookback": "5 bars of 1H (5 hours)",
            "warmup": "5 bars of 1H",
            "missing_data": "None when fewer than 6 1H candles are available",
            "limitations": "assumes 1H bars are approximately evenly spaced; may be off by a bar during exchange maintenance or anomalous candles",
        },
        {
            "name": "mom_1d",
            "definition": "1D momentum = return from 1D ago = (close_at_T - open_1d_ago) / open_1d_ago",
            "formula": "(close_at_T - open_at_T_minus_1d) / open_at_T_minus_1d",
            "input": "1D candles",
            "lookback": "1 bar",
            "warmup": "1 bar of 1D",
            "missing_data": "None when fewer than 2 1D candles available",
            "limitations": "same resolution as ret_1d",
        },
        {
            "name": "roc_5h",
            "definition": "5H rate of change = (close_now - open_5h_ago) / open_5h_ago",
            "formula": "same as mom_5h",
            "input": "1H candles",
            "lookback": "5 bars",
            "warmup": "5 bars",
            "missing_data": "None when fewer than 6 1H candles available",
            "limitations": "identical to mom_5h; ROC and momentum are synonymous here",
        },
        {
            "name": "cum_4h",
            "definition": "4H rolling cumulative return = compounding of the last 4 4H period returns",
            "formula": "(prod_{i=1}^{4} (1 + r_i)) - 1 where r_i is the i-th prior period return",
            "input": "4H candles, point-in-time filtered",
            "lookback": "4 bars of 4H (16 hours)",
            "warmup": "4 bars of 4H",
            "missing_data": "None when any of the 4 constituent period returns is missing",
            "limitations": "compounding assumes each period's close is the next period's open; may not hold if there are gaps between bars",
        },
        {
            "name": "xt_relative_strength",
            "definition": "Cross-sectional relative strength percentile of this symbol's momentum score among its universe at the observation timestamp",
            "formula": "percentile = (number of universe members with lower momentum) / (universe_size - 1)",
            "input": "momentum values for all universe symbols at this timestamp, plus the target symbol's momentum value",
            "lookback": "the momentum value used should itself be point-in-time computed at the same timestamp",
            "warmup": "depends on the momentum feature used as input",
            "missing_data": "None when the target symbol is not in the universe, or when fewer than 2 universe members have valid momentum values",
            "limitations": "uses the universe snapshot current at observation_timestamp_ms; never retroactively applies a later universe. The momentum input feature must also be point-in-time computed at the same timestamp",
        },
    ],
    "known_limitations": [
        "Cross-sectional features depend on the universe snapshot that was current at the observation timestamp. If no snapshot exists for that period, the feature returns None and documents the gap.",
        "Funding rates are not yet incorporated into the returns family; they have their own family (E).",
        "All returns assume 24/7 trading, which holds for perpetual futures but may not hold for all instruments in a broader universe.",
    ],
}

__all__ = [
    "compute_returns_feature",
    "RETURNS_META",
]


# ---------------------------------------------------------------------------
# End of returns.py
# ---------------------------------------------------------------------------
