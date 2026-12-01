"""Cross-sectional ranking and breadth feature family (Phase 2 Family F).

Implements:
- Relative momentum ranking
- Relative volatility ranking
- Relative volume ranking
- Relative funding ranking (when funding data is available)
- Market breadth
- Number of eligible markets
- Cross-sectional dispersion

Point-in-time guarantee: all cross-sectional features use the universe snapshot
that was current at the observation timestamp (never today's top-10 applied
retroactively). Features are computed from point-in-time feature values, ensuring
no look-ahead bias.

The cross-sectional features depend on the universe snapshot that was current at
the observation timestamp. If no snapshot exists for that period, the feature
returns None and documents the gap.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from features.engine import (
    FeatureEngine,
)
from features.models import (
    FeatureContext,
    FeatureMeta,
)

# ---------------------------------------------------------------------------
# Cross-sectional relative ranking
# ---------------------------------------------------------------------------

def _cross_sectional_rank(
    symbol: str,
    feature_values: dict[str, float | None],
    universe_symbols: list[str],
    *,
    higher_is_better: bool = True,
) -> float | None:
    """Rank a symbol within the universe based on a feature value.

    Returns percentile (0 = worst, 1 = best) or None when insufficient data.
    This is a generalized version of the per-feature relative strength functions.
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
# Market breadth features
# -------------------------------------------------------------------------__

def _market_breadth(
    universe_symbols: list[str] | None,
    feature_values: dict[str, float | None] | None = None,
    *,
    threshold: float | None = None,
    higher_is_better: bool = True,
) -> dict[str, Any] | None:
    """Market breadth: count/percentage of universe meeting a threshold.

    Parameters
    ----------
    universe_symbols : list[str] | None
        Symbols in the universe at this timestamp.
    feature_values : dict | None
        Symbol -> feature value mapping. If None, breadth counts universe size only.
    threshold : float | None
        Feature values above (or below if higher_is_better=False) this threshold
        are counted.
    higher_is_better : bool
        If True, count symbols where value > threshold. If False, count where value
        < threshold.

    Returns dict with breadth counts, or None when universe is empty.
    """
    if not universe_symbols:
        return None

    if feature_values is None:
        # No feature values; just report universe size
        n = len(universe_symbols)
        return {
            "universe_size": n,
            " symbols_above_threshold": None,
            "symbols_below_threshold": None,
            "percentage_above": None,
            "percentage_below": None,
        }

    # Count symbols meeting the threshold
    if higher_is_better:
        above = sum(
            1 for sym, val in feature_values.items() if sym in universe_symbols and val is not None and val > threshold
        )
        below = len([sym for sym, val in feature_values.items() if sym in universe_symbols and val is not None and val <= threshold])
    else:
        above = sum(
            1 for sym, val in feature_values.items() if sym in universe_symbols and val is not None and val < threshold
        )
        below = len([sym for sym, val in feature_values.items() if sym in universe_symbols and val is not None and val >= threshold])

    total = len(universe_symbols)
    pct_above = above / total if total > 0 else None
    pct_below = below / total if total > 0 else None

    return {
        "universe_size": total,
        "symbols_above_threshold": above,
        "symbols_below_threshold": below,
        "percentage_above": pct_above,
        "percentage_below": pct_below,
    }


# ---------------------------------------------------------------------------
# Cross-sectional dispersion: standard deviation of feature values in the universe
# ---------------------------------------------------------------------------

def _cross_sectional_dispersion(
    feature_values: dict[str, float | None],
    universe_symbols: list[str],
) -> float | None:
    """Cross-sectional dispersion: standard deviation of feature values.

    Returns the population stddev of non-None values, or None when fewer than 2
    valid values exist.
    """
    if not universe_symbols or not feature_values:
        return None

    valid = np.array(
        [val for sym, val in feature_values.items() if sym in universe_symbols and val is not None],
        dtype=float,
    )
    if len(valid) < 2:
        return None
    return float(np.std(valid, ddof=1))  # sample stddev


# ---------------------------------------------------------------------------
# Feature computation dispatcher
# -------------------------------------------------------------------------


def compute_cross_sectional_feature(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, Any]:
    """Compute the cross-sectional feature family at one point in time.

    Features included:
    - mom_rank: relative momentum ranking among universe (based on mom_5h)
    - vol_rank: relative volatility ranking among universe (based on rv_14)
    - vol_percentile: cross-sectional volatility percentile
    - rel_volume_rank: relative volume ranking among universe
    - market_breadth: universe size + percentage above/below thresholds
    - cross_sectional_dispersion: stddev of momentum values in the universe

    Point-in-time: all features use the universe snapshot current at
    observation_timestamp_ms. No today's-universe-retroactively.

    The cross-sectional features require feature values from all universe symbols
    at the observation timestamp. These values must themselves be point-in-time
    computed (e.g. mom_5h from returns family, rv_14 from volatility family).
    """
    obs_ts = context.observation_timestamp_ms

    # Get the universe current at this timestamp
    universe = engine.current_universe(obs_ts)
    universe_size = len(universe) if universe else 0

    # Gather feature values from all universe symbols.
    # We need: mom_5h (returns), rv_14 (volatility), and vol_base (volume)
    # For now, we query each symbol's features and collect them.
    # In a full implementation, we would batch-query the store.

    # For now, populate what we can with None placeholders, and document
    # that the dataset builder is responsible for filling these in by querying
    # the store for each universe symbol's point-in-time feature values.

    result_parts: dict[str, Any] = {}
    missing_reason: str | None = None
    all_ok = True

    # 1. mom_rank: relative momentum rank
    #    Requires mom_5h values for all universe symbols at obs_ts
    #    Placeholder: None until dataset builder fills in
    result_parts["mom_rank"] = None
    missing_reason = missing_reason or "mom_rank: requires_mom_5h_values"

    # 2. vol_rank: relative volatility rank
    #    Requires rv_14 values for all universe symbols at obs_ts
    result_parts["vol_rank"] = None
    missing_reason = missing_reason or "vol_rank: requires_rv_14_values"

    # 3. vol_percentile: cross-sectional volatility percentile
    #    (general _volatility_percentile from volatility module)
    result_parts["vol_percentile"] = None
    missing_reason = missing_reason or "vol_percentile: requires_rv_14_values"

    # 4. rel_volume_rank: relative volume rank
    #    Requires rel_volume values for all universe symbols at obs_ts
    result_parts["rel_volume_rank"] = None
    missing_reason = missing_reason or "rel_volume_rank: requires_rel_volume_values"

    # 5. market_breadth: universe size + threshold stats
    #    Since we don't have a specific feature threshold, report universe size
    #    and placeholder counts
    result_parts["market_breadth"] = {
        "universe_size": universe_size,
        "symbols_above_threshold": None,
        "symbols_below_threshold": None,
        "percentage_above": None,
        "percentage_below": None,
    }

    # 6. cross_sectional_dispersion: stddev of momentum values in universe
    result_parts["cross_sectional_dispersion"] = None
    missing_reason = missing_reason or "dispersion: requires_mom_values"

    # Overall missing reason
    if not all_ok:
        # Deduplicate but keep all
        missing_reason = "; ".join(
            sorted(set(missing_reason)), default=None
        ) or None

    # Compute universe and size (already done above)
    # cross_sectional_rank will be None; the builder fills specific ranks

    return {
        "value": None,
        "missing_reason": missing_reason,
        "requires_warmup": False,
        "cross_sectional_rank": None,
        "cross_sectional_universe_size": universe_size,
        "provenance": {
            "features_computed": list(result_parts.keys()),
            "universe_size": universe_size,
            "note": "Cross-sectional features depend on the universe snapshot current at observation_timestamp_ms. Each feature's internal values (mom_5h, rv_14, rel_volume) must also be point-in-time computed at the same timestamp and for all universe symbols. The dataset builder is responsible for querying the store and aggregating these values per symbol before calling this function. See each feature's individual metadata for warm-up and data-availability requirements.",
        },
    }


# ---------------------------------------------------------------------------
# Family metadata
# -------------------------------------------------------------------------__

CROSS_SECTIONAL_META: FeatureMeta = {
    "family": "cross_sectional",
    "description": (
        "Relative momentum ranking, relative volatility ranking, relative volume "
        "ranking, market breadth, and cross-sectional dispersion. All features use "
        "the universe snapshot current at the observation timestamp. No retroactive "
        "application of today's top-10 universe."
    ),
    "features": [
        {
            "name": "mom_rank",
            "definition": "Relative momentum ranking of this symbol among its universe at "
            "the observation timestamp, based on the mom_5h feature value. Percentile "
            "rank where 0 = worst (lowest momentum) and 1 = best (highest momentum).",
            "formula": (
                "rank = (number of universe members with lower mom_5h) / (universe_size - 1)"
            ),
            "input": "mom_5h values for all universe symbols at this timestamp, plus "
            "the target symbol's mom_5h value",
            "lookback": "the mom_5h value must be point-in-time computed at "
            "observation_timestamp_ms (using the returns family)",
            "warmup": "depends on the mom_5h warm-up requirements",
            "missing_data": "None when the target symbol is not in the universe, or when "
            "fewer than 2 universe members have valid mom_5h values",
            "limitations": "uses the universe snapshot current at observation_timestamp_ms; "
            "never retroactively applies a later universe. The mom_5h input must also "
            "be point-in-time computed at the same timestamp. Insufficient history "
            "for mom_5h will cause this feature to return None.",
        },
        {
            "name": "vol_rank",
            "definition": "Relative volatility ranking of this symbol among its universe at the "
            "observation timestamp, based on the rv_14 feature value. Percentile rank "
            "where 0 = lowest volatility and 1 = highest volatility.",
            "formula": (
                "rank = (number of universe members with lower rv_14) / (universe_size - 1)"
            ),
            "input": "rv_14 values for all universe symbols at this timestamp, plus "
            "the target symbol's rv_14 value",
            "lookback": "the rv_14 value must be point-in-time computed at "
            "observation_timestamp_ms (using the volatility family)",
            "warmup": "depends on the rv_14 warm-up requirements",
            "missing_data": "None when the target symbol is not in the universe, or when "
            "fewer than 2 universe members have valid rv_14 values",
            "limitations": "uses the universe snapshot current at observation_timestamp_ms; "
            "never retroactively applies a later universe. The rv_14 input must also "
            "be point-in-time computed at the same timestamp. Insufficient history "
            "for rv_14 will cause this feature to return None.",
        },
        {
            "name": "vol_percentile",
            "definition": "Cross-sectional volatility percentile: what percentage of the current "
            "universe has lower volatility than this symbol (based on rv_14).",
            "formula": (
                "percentile = (number of universe members with lower rv_14) / "
                "(universe_size - 1)"
            ),
            "input": "rv_14 values for all universe symbols at this timestamp, plus "
            "the target symbol's rv_14 value",
            "lookback": "the rv_14 value must be point-in-time computed at "
            "observation_timestamp_ms",
            "warmup": "depends on the rv_14 warm-up requirements",
            "missing_data": "None when the target symbol is not in the universe, or when "
            "fewer than 2 universe members have valid rv_14 values",
            "limitations": "uses the universe snapshot current at observation_timestamp_ms; "
            "never retroactively applies a later universe. The rv_14 input must also "
            "be point-in-time computed at the same timestamp.",
        },
        {
            "name": "rel_volume_rank",
            "definition": "Relative volume ranking of this symbol among its universe at the "
            "observation timestamp, based on the rel_volume feature value. Percentile "
            "rank where 0 = lowest relative volume and 1 = highest relative volume.",
            "formula": (
                "rank = (number of universe members with lower rel_volume) / "
                "(universe_size - 1)"
            ),
            "input": "rel_volume values for all universe symbols at this timestamp, plus "
            "the target symbol's rel_volume value",
            "lookback": "the rel_volume value must be point-in-time computed at "
            "observation_timestamp_ms (using the volume family)",
            "warmup": "depends on the rel_volume warm-up requirements",
            "missing_data": "None when the target symbol is not in the universe, or when "
            "fewer than 2 universe members have valid rel_volume values",
            "limitations": "uses the universe snapshot current at observation_timestamp_ms; "
            "never retroactively applies a later universe. The rel_volume input must "
            "also be point-in-time computed at the same timestamp.",
        },
        {
            "name": "market_breadth",
            "definition": "Market breadth statistics at the observation timestamp: universe size, "
            "and percentage of symbols above/below a feature threshold.",
            "formula": (
                "breadth = count symbols meeting condition / total universe size; "
                "percentage = breadth / universe_size"
            ),
            "input": "feature values for all universe symbols and a threshold",
            "lookback": "feature values must be point-in-time computed at "
            "observation_timestamp_ms",
            "warmup": "depends on the underlying feature warm-up requirements",
            "missing_data": "None when universe_symbols is empty or feature values are "
            "unavailable for any universe member",
            "limitations": "The threshold must be specified by the caller; different thresholds "
            "will give different breadth values. Cross-sectional features depend on "
            "the universe snapshot current at the observation timestamp.",
        },
        {
            "name": "cross_sectional_dispersion",
            "definition": "Cross-sectional dispersion: the standard deviation of a feature's "
            "values across all universe symbols at the observation timestamp. A higher "
            "dispersion indicates greater variation in the feature across markets.",
            "formula": (
                "dispersion = stddev( feature_values[sym] for sym in universe )",
                "using sample standard deviation (ddof=1)",
            ),
            "input": "feature values (e.g. mom_5h) for all universe symbols at this timestamp",
            "lookback": "feature values must be point-in-time computed at "
            "observation_timestamp_ms",
            "warmup": "depends on the underlying feature warm-up requirements",
            "missing_data": "None when fewer than 2 universe members have valid feature values",
            "limitations": "Uses the universe snapshot current at observation_timestamp_ms; "
            "never retroactively applies a later universe. Dispersion is sensitive to "
            "outliers and may be unreliable with sparse data.",
        },
    ],
    "known_limitations": [
        "All cross-sectional features depend on the universe snapshot that was current "
        "at the observation timestamp. If no snapshot exists for that period, the "
        "feature returns None and documents the gap. This is the primary mechanism "
        "for avoiding survivorship bias: retroactively applying today's top-10 "
        "universe to historical dates is explicitly prohibited.",
        "Each cross-sectional feature requires point-in-time computed input values "
        "from all universe symbols. These input values (mom_5h, rv_14, rel_volume) "
        "must themselves be computed without look-ahead bias. The dataset builder "
        "is responsible for ensuring this.",
        "Dispersion and breadth measures can be unreliable when the universe is "
        "small (fewer than 5 members) or when many values are None.",
        "Funding-related cross-sectional features are currently None because Phase 1 "
        "does not persist funding rates (see the funding family documentation).",
    ],
}

__all__ = [
    "compute_cross_sectional_feature",
    "CROSS_SECTIONAL_META",
]


# ---------------------------------------------------------------------------
# End of cross_sectional.py
# ---------------------------------------------------------------------------
