"""Regime feature computation.

Computes the feature inputs required by the regime classifier, all with
strict point-in-time integrity. Every function guarantees that only candles
with open_time_ms <= observation_ts_ms are used, and that universe snapshots
have generated_at_ms <= observation_ts_ms.

All functions return None when insufficient data is available, causing the
classifier to set the corresponding component score to None and renormalize
weights.

Each feature function accepts a ``config`` parameter (a config object with
the expected attributes) rather than importing RegimeConfig at module level
to avoid circular imports. The config object should be an instance of
regimes.config.RegimeConfig.
"""

from __future__ import annotations

from typing import Any

from features.engine import FeatureEngine, verify_point_in_time

# ---------------------------------------------------------------------------
# Rolling returns (shared by trend strength and market breadth)
# ---------------------------------------------------------------------------

def _compute_rolling_returns(
    engine: FeatureEngine,
    candles_by_symbol: dict[str, list[dict]],
    observation_ts_ms: int,
    lookback: int,
    *,
    config: Any,  # config object with lookback attributes; type narrowed by caller
) -> dict[str, float | None]:
    """Compute N-period rolling returns for each symbol.

    Only candles with open_time_ms <= observation_ts_ms are used.
    If fewer than lookback+1 filtered candles exist, returns None for that symbol.

    Parameters
    ----------
    engine : FeatureEngine
    candles_by_symbol : dict[str, list[dict]]
    observation_ts_ms : int
    lookback : int
    config : any
        Config object; accessed for lookback parameters if needed.

    Returns
    -------
    dict[str, float | None]
        Symbol → rolling return, or None if insufficient data
    """
    result: dict[str, float | None] = {}
    for sym, candles in candles_by_symbol.items():
        # Apply PIT filter: only candles with open_time_ms <= observation_ts_ms
        filtered = [
            c for c in candles
            if int(c.get("open_time_ms", 0)) <= int(observation_ts_ms)
        ]

        if len(filtered) < lookback + 1:
            result[sym] = None
            continue

        # Candles are sorted ascending by open_time_ms (per engine contract)
        oldest_in_window = filtered[-(lookback + 1)]
        most_recent = filtered[-1]

        oldest_close = oldest_in_window["close"]
        most_recent_close = most_recent["close"]

        if oldest_close <= 0:
            result[sym] = None
            continue

        ret = (most_recent_close - oldest_close) / oldest_close
        result[sym] = ret

    return result


# ---------------------------------------------------------------------------
# Realized volatility (Phase 4.4.1 Section 3)
# ---------------------------------------------------------------------------

def compute_realized_volatility(
    engine: FeatureEngine,
    candles_by_symbol: dict[str, list[dict]],
    observation_ts_ms: int,
    lookback: int = 20,
    *,
    config: Any = None,  # noqa: B008
) -> tuple[float | None, dict[str, Any]]:
    """Compute realized volatility over lookback window.

    σ_t(N) = sqrt( (1 / (V-1)) * Σ_{valid i} (log(c_i / c_{i-1}))^2 )

    Only candles with open_time_ms <= observation_ts_ms are used.
    Zero/negative prev_close values are skipped (existing Phase 4.3 guard).

    Parameters
    ----------
    engine : FeatureEngine
    candles_by_symbol : dict[str, list[dict]]
    observation_ts_ms : int
    lookback : int, default 20
    config : any, default None

    Returns
    -------
    (volatility, provenance) : tuple[float | None, dict]
    """
    provenance: dict[str, Any] = {
        "pit_mode": "verified",
        "lookback_candles": lookback,
        "valid_returns": 0,
        "total_considered": 0,
        "pit_reason": None,
    }

    # Aggregate candles across all symbols
    all_candles: list[dict] = []
    for sym_candles in candles_by_symbol.values():
        all_candles.extend(sym_candles)

    # PIT verification
    filtered_candles = verify_point_in_time(
        all_candles, observation_ts_ms, allow_incomplete=False
    )
    if len(filtered_candles) < len(all_candles):
        pit_reason = "pit_failure: future candles detected"
        provenance["pit_reason"] = pit_reason
        return None, provenance
    pit_reason = None

    # Sort all candles by open_time_ms ascending
    all_candles_sorted = sorted(all_candles, key=lambda c: int(c.get("open_time_ms", 0)))

    if len(all_candles_sorted) < lookback + 1:
        provenance["reason"] = "insufficient_candles"
        return None, provenance

    # Take the most recent (lookback + 1) candles
    window = all_candles_sorted[-(lookback + 1):]

    # Compute log returns
    import math
    log_sq_diffs: list[float] = []
    valid_count = 0

    for i in range(1, lookback + 1):
        c_old = window[i - 1]
        c_new = window[i]

        prev_close = c_old["close"]
        curr_close = c_new["close"]

        provenance["total_considered"] += 1

        if prev_close is None or prev_close <= 0:
            continue

        log_ret = math.log(curr_close / prev_close)
        log_sq_diffs.append(log_ret ** 2)
        valid_count += 1

    provenance["valid_returns"] = valid_count

    if valid_count < 2:
        return None, provenance

    # σ_t(N) = sqrt( (1 / (V-1)) * Σ valid(log returns)^2 )
    vol = math.sqrt(sum(log_sq_diffs) / (valid_count - 1))

    return vol, provenance


# ---------------------------------------------------------------------------
# Trend strength (Phase 4.4.1 Section 6)
# ---------------------------------------------------------------------------

def compute_trend_strength(
    engine: FeatureEngine,
    candles_by_symbol: dict[str, list[dict]],
    observation_ts_ms: int,
    lookback: int = 60,
    *,
    config: Any = None,  # noqa: B008
) -> tuple[float | None, dict[str, Any]]:
    """Compute trend strength over lookback window.

    trend_strength_t = | Σ_{i=t-N}^{t-1} sign(close_{i+1} - close_i) | / N

    Only using filtered candles with open_time_ms <= observation_ts_ms.

    Parameters
    ----------
    engine : FeatureEngine
    candles_by_symbol : dict[str, list[dict]]
    observation_ts_ms : int
    lookback : int, default 60
    config : any, default None

    Returns
    -------
    (trend_strength, provenance) : tuple[float | None, dict]
        trend_strength in [0, 1], or None if insufficient data
    """
    provenance: dict[str, Any] = {
        "pit_mode": "verified",
        "lookback_candles": lookback,
        "intervals_analyzed": 0,
        "positive_intervals": 0,
        "negative_intervals": 0,
        "zero_intervals": 0,
        "pit_reason": None,
    }

    # Aggregate candles across all symbols
    all_candles: list[dict] = []
    for sym_candles in candles_by_symbol.values():
        all_candles.extend(sym_candles)

    # PIT verification
    filtered_candles = verify_point_in_time(
        all_candles, observation_ts_ms, allow_incomplete=False
    )
    if len(filtered_candles) < len(all_candles):
        pit_reason = "pit_failure: future candles detected"
        provenance["pit_reason"] = pit_reason
        return None, provenance
    pit_reason = None

    # Sort by open_time_ms ascending
    all_candles_sorted = sorted(all_candles, key=lambda c: int(c.get("open_time_ms", 0)))

    if len(all_candles_sorted) < lookback + 1:
        provenance["reason"] = "insufficient_candles_for_trend"
        return None, provenance

    # Take the most recent lookback + 1 candles
    window = all_candles_sorted[-(lookback + 1):]

    # Compute sign(close_{i+1} / close_i) for each interval
    sign_sum = 0

    for i in range(lookback):
        c_old = window[i]
        c_new = window[i + 1]

        old_close = c_old["close"]
        new_close = c_new["close"]

        provenance["intervals_analyzed"] += 1

        if old_close is None or old_close == 0:
            continue

        # sign(close_{i+1} - close_i) per Phase 4.4.1 Section 6
        diff = new_close - old_close

        if diff > 0:
            sign = 1.0
        elif diff < 0:
            sign = -1.0
        else:
            sign = 0.0

        sign_sum += sign

    if provenance["intervals_analyzed"] == 0:
        return None, provenance

    trend_strength = abs(sign_sum) / provenance["intervals_analyzed"]
    # trend_strength ∈ [0, 1] by construction

    return trend_strength, provenance


# ---------------------------------------------------------------------------
# Market breadth (Phase 4.4.1 Section 7)
# ---------------------------------------------------------------------------

def compute_market_breadth(
    engine: FeatureEngine,
    candles_by_symbol: dict[str, list[dict]],
    universe_snapshot: dict[str, Any],
    observation_ts_ms: int,
    lookback: int = 60,
    *,
    config: Any = None,  # noqa: B008
) -> tuple[float | None, dict[str, Any]]:
    """Compute market breadth: percentage of assets with positive returns.

    Only assets from universe snapshot with generated_at_ms <= observation_ts_ms
    are considered. Assets without sufficient history are excluded.

    Parameters
    ----------
    engine : FeatureEngine
    candles_by_symbol : dict[str, list[dict]]
    universe_snapshot : dict
        Must contain "selected_symbols" list and "generated_at_ms"
    observation_ts_ms : int
    lookback : int, default 60
    config : any, default None

    Returns
    -------
    (breadth, provenance) : tuple[float | None, dict]
        breadth ∈ [0, 1], or None if insufficient data
    """
    provenance: dict[str, Any] = {
        "pit_mode": "verified",
        "universe_size": 0,
        "assets_with_returns": 0,
        "assets_positive": 0,
        "pit_reason": None,
    }

    # PIT verify universe snapshot
    generated_at_ms = universe_snapshot.get("generated_at_ms", 0)
    if int(generated_at_ms) > int(observation_ts_ms):
        provenance["pit_reason"] = (
            f"snapshot future: generated_at_ms={generated_at_ms} > "
            f"observation_ts_ms={observation_ts_ms}"
        )
        return None, provenance

    # Get the universe of symbols at this timestamp
    selected_symbols = universe_snapshot.get("selected_symbols", [])
    if not isinstance(selected_symbols, list):
        selected_symbols = []

    provenance["universe_size"] = len(selected_symbols)

    if len(selected_symbols) < 3:
        # M < 3 → return None per Section 7.4
        return None, provenance

    # Compute rolling return for each symbol in the universe
    returns_by_symbol = _compute_rolling_returns(
        engine, candles_by_symbol, observation_ts_ms, lookback, config=config
    )

    assets_with_returns = 0
    assets_positive = 0

    for sym in selected_symbols:
        ret = returns_by_symbol.get(sym)
        if ret is None:
            continue
        assets_with_returns += 1
        if ret > 0:
            assets_positive += 1

    M = assets_with_returns  # effective M after excluding insufficient-history assets
    if M < 3:
        return None, provenance

    breadth = assets_positive / M
    provenance["assets_with_returns"] = assets_with_returns
    provenance["assets_positive"] = assets_positive
    return breadth, provenance


# ---------------------------------------------------------------------------
# Cross-sectional dispersion (Phase 4.4.1 Section 8)
# ---------------------------------------------------------------------------

def compute_cross_sectional_dispersion(
    engine: FeatureEngine,
    candles_by_symbol: dict[str, list[dict]],
    universe_snapshot: dict[str, Any],
    observation_ts_ms: int,
    lookback: int = 60,
    *,
    config: Any = None,
    dispersion_type: str = "iqr",
) -> tuple[float | None, dict[str, Any]]:
    """Compute cross-sectional dispersion of asset returns.

    Options: "iqr" (Q3 - Q1) or "stddev" (sample stddev, ddof=1).

    Only assets with valid return scores included. If fewer than 3 assets
    have valid returns (IQR) or 2 (stddev), return None.

    Parameters
    ----------
    engine : FeatureEngine
    candles_by_symbol : dict[str, list[dict]]
    universe_snapshot : dict
        Must contain "selected_symbols" list and "generated_at_ms"
    observation_ts_ms : int
    lookback : int, default 60
    config : any, default None
    dispersion_type : str, default "iqr"

    Returns
    -------
    (dispersion, provenance) : tuple[float | None, dict]
    """
    provenance: dict[str, Any] = {
        "pit_mode": "verified",
        "dispersion_type": dispersion_type,
        "universe_size": 0,
        "assets_with_valid_returns": 0,
        "pit_reason": None,
    }

    # PIT verify universe snapshot
    generated_at_ms = universe_snapshot.get("generated_at_ms", 0)
    if int(generated_at_ms) > int(observation_ts_ms):
        provenance["pit_reason"] = (
            f"snapshot future: generated_at_ms={generated_at_ms} > "
            f"observation_ts_ms={observation_ts_ms}"
        )
        return None, provenance

    # Get the universe of symbols at this timestamp
    selected_symbols = universe_snapshot.get("selected_symbols", [])
    if not isinstance(selected_symbols, list):
        selected_symbols = []

    provenance["universe_size"] = len(selected_symbols)

    if len(selected_symbols) == 0:
        return None, provenance

    # Compute rolling returns for each symbol in the universe
    returns_by_symbol = _compute_rolling_returns(
        engine, candles_by_symbol, observation_ts_ms, lookback, config=config
    )

    # Collect valid returns (None excluded)
    valid_returns: list[float] = []
    for sym in selected_symbols:
        ret = returns_by_symbol.get(sym)
        if ret is None:
            continue
        valid_returns.append(ret)

    provenance["assets_with_valid_returns"] = len(valid_returns)

    if dispersion_type == "iqr":
        if len(valid_returns) < 3:
            return None, provenance
        # Compute IQR: Q3 - Q1
        sorted_returns = sorted(valid_returns)

        def percentile(sorted_data: list[float], p: float) -> float:
            k = (len(sorted_data) - 1) * p
            f = int(k)
            c = f + 1
            if c >= len(sorted_data):
                return sorted_data[f]
            d = k - f
            return sorted_data[f] + d * (sorted_data[c] - sorted_data[f])

        q1 = percentile(sorted_returns, 0.25)
        q3 = percentile(sorted_returns, 0.75)
        dispersion = q3 - q1
        return dispersion, provenance

    elif dispersion_type == "stddev":
        if len(valid_returns) < 2:
            return None, provenance
        import math
        mean = sum(valid_returns) / len(valid_returns)
        variance = sum((r - mean) ** 2 for r in valid_returns) / (len(valid_returns) - 1)
        dispersion = math.sqrt(variance)
        return dispersion, provenance

    else:
        raise ValueError(
            f"Unknown dispersion_type: {dispersion_type}. "
            "Use 'iqr' or 'stddev'."
        )
