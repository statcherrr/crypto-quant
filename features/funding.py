"""Perpetual funding feature family (Phase 2 Family E).

Implements:
- Latest available funding rate
- Historical funding-rate observations where available
- Rolling funding averages
- Funding-rate changes
- Funding-rate percentiles
- Funding persistence

Point-in-time guarantee: funding rates are sourced from the universe snapshot
that was current at the observation timestamp. Never forward-fill future funding
observations into earlier timestamps. Document the availability and historical
limitations of each funding feature.

The funding rate comes from the ``metaAndAssetCtxs`` endpoint's ``funding`` field,
which is reported in basis points or as a percentage per funding interval. The
exchange typically funds every 8 hours, but this varies.
"""

from __future__ import annotations

from typing import Any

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
# Funding rate extraction from AssetContext
# The exchange reports funding as a rate (e.g. 0.0005 = 0.05% per 8h period).
# We store it as a decimal fraction representing the rate for the funding interval.


def _funding_rate_from_context(context: dict[str, Any] | None) -> float | None:
    """Extract funding rate from a metaAndAssetCtxs context dict.

    Returns the funding rate as a decimal (e.g. 0.0005 = 0.05% per funding
    interval). Returns None when the field is missing or non-numeric.
    """
    if context is None:
        return None
    funding_val = context.get("funding")
    if funding_val is None:
        return None
    try:
        f = float(funding_val)
    except (TypeError, ValueError):
        return None
    # Hyperliquid reports funding as a rate per funding interval (8h).
    # Values are typically small (< 0.01 for most markets).
    # If > 1, assume it's already a percentage/decimal rate.
    if abs(f) > 1.0:
        # Possibly basis points; convert to decimal
        f = f / 100.0
    return f


# ---------------------------------------------------------------------------
# Funding feature computation
# -------------------------------------------------------------------------


def _funding_at_timestamp(
    symbol: str,
    observation_ts_ms: int,
    store: Any,  # DataStore; we need candles or provenance to infer
    *,
    default_rate: float | None = None,
) -> float | None:
    """Get the funding rate that was available at ``observation_ts_ms``.

    In Phase 1, funding comes from the most recent ``metaAndAssetCtxs`` snapshot.
    We look up the candle or snapshot that was current at the given time.
    For now, we use a simple approach: query the most recent 1D candles and
    check if there's funding data available through the store's provenance.
    """
    # This is a stub/placeholder. In a full implementation, we would have
    # funding data stored alongside candles or in a separate table.
    # The Phase 1 connector fetches funding from metaAndAssetCtxs but does not
    # persist it long-term beyond what's in the last snapshot.
    # We return the default_rate if provided, else None.
    return default_rate


def _funding_rollover_info(
    candles_1d: list[dict[str, Any]],
    observation_ts_ms: int,
) -> dict[str, Any] | None:
    """Compute funding rollover info from 1D candles.

    Returns dict with funding_rate, funding_interval_hours, next_funding_ts
    or None when unavailable.
    """
    if not candles_1d:
        return None
    filtered = verify_point_in_time(candles_1d, observation_ts_ms)
    if not filtered:
        return None
    # Funding data is not persisted in Phase 1's SQLite schema; return None.
    return None


# ---------------------------------------------------------------------------
# Feature computation dispatcher
# -------------------------------------------------------------------------


def compute_funding_feature(
    engine: FeatureEngine,
    context: FeatureContext,
) -> dict[str, Any]:
    """Compute the funding feature family at one point in time.

    Features included:
    - funding_rate: latest available funding rate (decimal, per funding interval)
    - funding_rate_bps: funding rate in basis points (rate * 10000)
    - funding_8h_ago: funding rate 8 hours ago (when available)
    - funding_average_24h: average funding rate over the last 24h (3 intervals)
    - funding_change_24h: change in funding rate over 24h
    - funding_percentile: cross-sectional funding rate percentile
    - funding_persistence: fraction of last N intervals with non-zero funding

    Point-in-time: funding rates are from the universe snapshot current at
    observation_timestamp_ms. No future data is forward-filled.

    Note: Phase 1's public API provides funding via ``metaAndAssetCtxs`` but
    does not persist historical funding rates across ingestion runs. The features
    here document the desired features; the actual data population would require
    storing funding rates from each ``metaAndAssetCtxs`` response during ingestion.
    """
    symbol = context.symbol
    obs_ts = context.observation_timestamp_ms

    # Query 1D candles for funding context (funding is typically reported per 8h,
    # and 1D candles give us a way to anchor to a timestamp)
    candles_1d = _candles_pit(
        engine.store,
        symbol,
        "1d",
        obs_ts,
        lookback_bars=30,
    )

    result_parts: dict[str, Any] = {}
    missing_reasons: list[str] = []

    # 1. Latest funding rate — None because Phase 1 does not persist funding data
    funding_rate = None
    funding_rate_bps = None
    result_parts["funding_rate"] = funding_rate
    result_parts["funding_rate_bps"] = funding_rate_bps
    missing_reasons.append("funding_rate: funding_data_not_stored_in_phase_1")

    # 2. Funding 8h ago — similarly None
    funding_8h_ago = None
    funding_8h_ago_bps = None
    result_parts["funding_8h_ago"] = funding_8h_ago
    result_parts["funding_8h_ago_bps"] = funding_8h_ago_bps
    missing_reasons.append("funding_8h_ago: funding_data_not_stored_in_phase_1")

    # 3. Funding average 24h — None
    funding_average_24h = None
    funding_average_24h_bps = None
    result_parts["funding_average_24h"] = funding_average_24h
    result_parts["funding_average_24h_bps"] = funding_average_24h_bps
    missing_reasons.append("funding_average_24h: funding_data_not_stored_in_phase_1")

    # 4. Funding change 24h — None
    funding_change_24h = None
    funding_change_24h_bps = None
    result_parts["funding_change_24h"] = funding_change_24h
    result_parts["funding_change_24h_bps"] = funding_change_24h_bps
    missing_reasons.append("funding_change_24h: funding_data_not_stored_in_phase_1")

    # 5. Cross-sectional funding percentile — None
    result_parts["funding_percentile"] = None
    missing_reasons.append("funding_percentile: funding_data_not_stored_in_phase_1")

    # 6. Funding persistence — None
    result_parts["funding_persistence"] = None
    missing_reasons.append("funding_persistence: funding_data_not_stored_in_phase_1")

    # Overall missing reason
    missing_reason = "; ".join(missing_reasons) if missing_reasons else None

    # Compute universe and size (left None for builder)
    universe = engine.current_universe(obs_ts)
    universe_size = len(universe) if universe else None

    return {
        "value": None,
        "missing_reason": missing_reason,
        "requires_warmup": False,  # funding rates are per-event, not warm-up-based
        "cross_sectional_rank": None,
        "cross_sectional_universe_size": universe_size,
        "provenance": {
            "features_computed": list(result_parts.keys()),
            "candle_count": len(candles_1d) if candles_1d else 0,
            "note": (
                "Funding rates (funding_rate, funding_rate_bps, etc.) are None because "
                "Phase 1 does not persist historical funding rates from the "
                "\"metaAndAssetCtxs\" endpoint. These features are documented for "
                "when funding data is stored in a future Phase 2 extension. All "
                "other features (returns, trend, volatility, volume) are fully "
                "functional with the current data."
            ),
        },
    }


# ---------------------------------------------------------------------------
# Family metadata
# ---------------------------------------------------------------------------

FUNDING_META: FeatureMeta = {
    "family": "funding",
    "description": (
        "Perpetual funding rates and derived statistics. Note: Phase 1 does not "
        "persist historical funding rates; features are documented for when funding "
        "data is stored in a future Phase 2 extension."
    ),
    "features": [
        {
            "name": "funding_rate",
            "definition": (
                "Latest available funding rate as a decimal fraction per funding interval. "
                "e.g. 0.0005 = 0.05% per 8-hour funding period. Positive = long traders "
                "pay short traders; negative = short traders pay long traders."
            ),
            "formula": (
                "funding_rate = field \"funding\" from metaAndAssetCtxs context"
            ),
            "input": (
                "metaAndAssetCtxs context dict for the target symbol at the "
                "observation timestamp"
            ),
            "lookback": "1 context entry (the most recent)",
            "warmup": "N/A — funding rate is a single snapshot value",
            "missing_data": (
                "None when funding field is absent from the context, which will be the "
                "case unless funding is explicitly stored during ingestion. This is a "
                "known Phase 1 limitation; see known_limitations."
            ),
            "limitations": (
                "Phase 1's public API provides funding via metaAndAssetCtxs but does "
                "not persist historical rates. The field may be missing or 0 for many "
                "markets. Future Phase 2 storage of funding rates from each ingestion "
                "run is required."
            ),
        },
        {
            "name": "funding_rate_bps",
            "definition": "Funding rate in basis points: funding_rate * 10000. e.g. 0.0005 = 5 bps.",
            "formula": "funding_rate_bps = funding_rate * 10000",
            "input": "funding_rate",
            "lookback": "1 context entry",
            "warmup": "N/A",
            "missing_data": "Same as funding_rate — None when funding data is not stored",
            "limitations": "Same as funding_rate; basis points are a re-scaling, not new data.",
        },
        {
            "name": "funding_8h_ago",
            "definition": "Funding rate that was in effect approximately 8 hours before the observation timestamp.",
            "formula": "Same as funding_rate but from the context ~8h prior",
            "input": "metaAndAssetCtxs context from ~8h before observation_ts_ms",
            "lookback": "requires historical funding snapshots",
            "warmup": "N/A",
            "missing_data": "None unless funding historical snapshots are stored",
            "limitations": "Phase 1 does not store historical funding snapshots; this will almost always be None. A future Phase 2 persistence layer is needed.",
        },
        {
            "name": "funding_average_24h",
            "definition": "Average funding rate over the last 24 hours (3 × 8-hour funding intervals).",
            "formula": "funding_average_24h = (funding_t + funding_{t-8h} + funding_{t-16h}) / 3",
            "input": "three consecutive funding rates from stored historical snapshots",
            "lookback": "3 funding intervals (24h)",
            "warmup": "2 funding intervals after the first; valid after 3 intervals",
            "missing_data": "None unless funding data is stored for all three intervals",
            "limitations": "Same fundamental limitation: Phase 1 does not persist funding rates.",
        },
        {
            "name": "funding_change_24h",
            "definition": "Change in funding rate over the last 24 hours: funding_today - funding_24h_ago.",
            "formula": "funding_change_24h = funding_today - funding_24h_ago",
            "input": "two funding rate values 24h apart",
            "lookback": "2 funding intervals",
            "warmup": "N/A",
            "missing_data": "None unless funding data is stored for both intervals",
            "limitations": "Same fundamental limitation.",
        },
        {
            "name": "funding_percentile",
            "definition": "Cross-sectional funding rate percentile: what percentage of the current universe has a lower funding rate than this symbol.",
            "formula": (
                "percentile = (number of universe members with lower funding_rate) / "
                "(universe_size - 1)"
            ),
            "input": "funding_rate values for all universe symbols at this timestamp",
            "lookback": "the funding_rate must be point-in-time computed at the same timestamp",
            "warmup": "N/A (depends on funding data being stored)",
            "missing_data": "None when funding data is not stored for the symbol or universe",
            "limitations": "Uses the universe snapshot current at observation_timestamp_ms; never retroactively applies a later universe. Funding data must be stored in Phase 1 for this to work.",
        },
        {
            "name": "funding_persistence",
            "definition": "Fraction of the last N funding intervals that had non-zero funding rates. e.g. funding_persistence_8 = fraction of last 8 intervals with non-zero funding.",
            "formula": "persistence = count(non-zero funding rates) / N",
            "input": "N consecutive funding rate values from stored historical snapshots",
            "lookback": "N funding intervals",
            "warmup": "N intervals after data starts being stored",
            "missing_data": "None unless funding data is stored for all N intervals",
            "limitations": "Same fundamental limitation; also, what constitutes 'non-zero' may vary by market.",
        },
    ],
    "known_limitations": [
        "Phase 1 does not persist historical funding rates from the "
        "\"metaAndAssetCtxs\" endpoint. All funding-related features return None unless "
        "a future Phase 2 extension stores funding rates during each ingestion run.",
        "The funding field in metaAndAssetCtxs may be 0 or absent for many markets "
        "at many times; this is a data availability issue, not a code bug.",
        "Funding rates are per-funding-interval (typically 8 hours). Features that "
        "operate on a different basis (e.g. daily) implicitly scale assuming 3 intervals "
        "per day, which may not hold for all markets or exchanges.",
        "Cross-sectional funding features (funding_percentile) depend on the universe "
        "snapshot current at the observation timestamp. If no snapshot exists, the "
        "feature returns None.",
        "Funding rates can be negative (traders on the other side pay), and the sign "
        "convention must be preserved. Some exchanges report absolute funding rates; "
        "others use different conventions.",
    ],
}

__all__ = [
    "compute_funding_feature",
    "FUNDING_META",
]


# ---------------------------------------------------------------------------
# End of funding.py
# ---------------------------------------------------------------------------
