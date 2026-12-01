"""Point-in-time feature computation engine.

This engine guarantees that a feature evaluated at timestamp T uses only
observations that would have been available by T. It works with the Phase 1
SQLite store and universe snapshots.

Core concept: every feature receives a ``FeatureContext`` that pins the
observation timestamp, the candle being evaluated, the lookback window, and
optionally the universe that was current at that time. The engine then queries
the data store for candles that are guaranteed to be from the past relative to
the observation timestamp.

Key design decisions:
- Candles are always filtered by ``observation_timestamp_ms`` so that only bars
  with ``open_time_ms <= observation_timestamp_ms`` are considered.
- The lookback window is defined as [lookback_start_ms, observation_timestamp_ms].
  If ``lookback_start_ms`` is None, the window starts from the earliest stored
  candle for that symbol/interval.
- Incomplete current candles are handled per the feature's missing-data policy.
- Cross-sectional features always use the universe snapshot that was current at
  the observation timestamp (never a later, larger universe).
- All queries are read-only; nothing is modified.
"""

from __future__ import annotations

import logging
from typing import Any

from data import DataStore, normalize_interval, normalize_symbol, utc_now_ms
from features.models import (
    ComputedFeature,
    FeatureAvailability,
    FeatureContext,
    FeatureMeta,
    FeatureVersion,
    SupportedInterval,
)
from universe import SnapshotStore

logger = logging.getLogger("features.engine")


# ---------------------------------------------------------------------------
# Helper: query candles point-in-time
# ---------------------------------------------------------------------------

def _candles_pit(
    store: DataStore,
    symbol: str,
    interval: SupportedInterval,
    observation_timestamp_ms: int,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return candles for point-in-time computation.

    Only candles with ``open_time_ms <= observation_timestamp_ms`` are included.
    The lookback start further restricts the window.

    Returns candles sorted ascending by open_time_ms.
    """
    symbol_norm = normalize_symbol(symbol)
    interval_norm = normalize_interval(interval)

    # The observation cap is always applied.
    obs_cap = int(observation_timestamp_ms)

    clauses = [
        "symbol = ?",
        "interval = ?",
        "open_time_ms <= ?",
    ]
    params: list[Any] = [symbol_norm, interval_norm, obs_cap]

    if start_ms is not None:
        lookback = int(start_ms)
        clauses.append("open_time_ms >= ?")
        params.append(lookback)

    if limit is not None:
        sql = (
            "SELECT * FROM candles WHERE "
            + " AND ".join(clauses)
            + " ORDER BY open_time_ms ASC"
        )
        params.append(int(limit))
    else:
        sql = (
            "SELECT * FROM candles WHERE "
            + " AND ".join(clauses)
            + " ORDER BY open_time_ms ASC"
        )

    with store._connect() as conn:
        rows = conn.execute(sql, params).fetchall()

    return [store._row_to_candle(row) for row in rows]


# ---------------------------------------------------------------------------
# Helper: get the universe snapshot current at a given timestamp
# ---------------------------------------------------------------------------

def _universe_at(
    snapshot_store: SnapshotStore | None,
    observation_timestamp_ms: int,
    *,
    default_universe: list[str] | None = None,
) -> list[str]:
    """Return the symbols that were selected in the universe at the given time.

    If no snapshot exists for this timestamp, return the default_universe (or None).
    Snapshots are content-hashed; we find the most recent one not after the
    observation time.
    """
    if snapshot_store is None:
        return default_universe or []

    # History is oldest-first. Select the most recent snapshot whose effective
    # time is at or before the observation time. A newer snapshot must never
    # leak into an earlier observation — that would be survivorship bias.
    try:
        history = snapshot_store.universe_history()
    except Exception:  # a store without history support cannot be trusted
        return default_universe or []

    selected: list[str] | None = None
    for entry in history:
        generated_at_ms = entry.get("generated_at_ms")
        if generated_at_ms is None:
            continue
        if int(generated_at_ms) <= int(observation_timestamp_ms):
            selected = list(entry.get("symbols", []))
        else:
            break  # history is sorted ascending; nothing later can qualify

    # No snapshot existed yet at T: fall back to the caller's default (which is
    # itself documented as a survivorship-biased current-universe baseline).
    return selected if selected is not None else (default_universe or [])


# ---------------------------------------------------------------------------
# Core engine class
# ---------------------------------------------------------------------------

class FeatureEngine:
    """Point-in-time feature computation engine.

    Responsibilities:
    - Ensure no future data leakage by constraining all candle queries to
      ``open_time_ms <= observation_timestamp_ms``.
    - Provide a consistent candle-query API used by all feature families.
    - Coordinate with the data store and universe snapshot store.
    - Track feature versions and provenance.
    """

    def __init__(
        self,
        store: DataStore,
        *,
        snapshot_store: SnapshotStore | None = None,
        default_universe: list[str] | None = None,
    ) -> None:
        self.store = store
        self.snapshot_store = snapshot_store
        self.default_universe = default_universe or []

    # ---- public API -------------------------------------------------------

    def compute_feature(
        self,
        feature_name: str,
        context: FeatureContext,
        *,
        version: FeatureVersion | None = None,
    ) -> ComputedFeature:
        """Compute one feature at one point in time.

        Parameters
        ----------
        feature_name : str
            Name of the feature (must match a registered feature in the builder).
        context : FeatureContext
            Everything the feature needs: symbol, interval, observation timestamp,
            candle timestamp, lookback window, and optionally the current universe.
        version : FeatureVersion | None
            Explicit version stamp. If None, the feature's default version is used.

        Returns
        -------
        ComputedFeature
            The result, with ``value`` set to the computed number or None if the
            feature cannot be computed (insufficient data, missing candles, etc.).
        """
        try:
            result = self._compute_raw(feature_name, context)
        except Exception as exc:
            logger.exception(
                "Feature %s failed for %s at %s",
                feature_name,
                context.symbol,
                context.observation_timestamp_ms,
            )
            result = {
                "value": None,
                "missing_reason": f"computation_error: {exc}",
                "requires_warmup": False,
                "cross_sectional_rank": None,
                "cross_sectional_universe_size": None,
                "provenance": {"error": str(exc)},
            }

        # Build the response model
        return ComputedFeature(
            feature_name=feature_name,
            feature_version=version
            or FeatureVersion(family="unknown", major=0, minor=0, patch=0, notes=""),
            value=result.get("value"),
            missing_reason=result.get("missing_reason"),
            requires_warmup=result.get("requires_warmup", False),
            cross_sectional_rank=result.get("cross_sectional_rank"),
            cross_sectional_universe_size=result.get("cross_sectional_universe_size"),
            provenance=result.get("provenance", {}),
        )

    def _compute_raw(self, feature_name: str, context: FeatureContext) -> dict[str, Any]:
        """Dispatch to the appropriate family handler."""
        from features import cross_sectional, funding, returns, trend, volatility, volume  # noqa: F401

        handlers = {
            "returns": returns.compute_returns_feature,
            "trend": trend.compute_trend_feature,
            "volatility": volatility.compute_volatility_feature,
            "volume": volume.compute_volume_feature,
            "funding": funding.compute_funding_feature,
            "cross_sectional": cross_sectional.compute_cross_sectional_feature,
        }
        handler = handlers.get(feature_name)
        if handler is None:
            return {
                "value": None,
                "missing_reason": f"unknown_feature: {feature_name}",
                "requires_warmup": False,
                "cross_sectional_rank": None,
                "cross_sectional_universe_size": None,
                "provenance": {"error": f"unknown feature: {feature_name}"},
            }
        return handler(self, context)

    # ---- convenience: query candles PIT ---------------------------------

    def query_candles(
        self,
        symbol: str,
        interval: SupportedInterval,
        observation_timestamp_ms: int,
        *,
        lookback_bars: int | None = None,
        lookback_start_ms: int | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query candles point-in-time, optionally limited by bars or start_ms."""
        end_ms = observation_timestamp_ms
        return _candles_pit(
            self.store,
            symbol,
            interval,
            observation_timestamp_ms,
            start_ms=lookback_start_ms,
            end_ms=end_ms,
            limit=limit,
        )

    # ---- convenience: current universe ----------------------------------

    def current_universe(self, observation_timestamp_ms: int) -> list[str]:
        """Return the universe symbols current at the given timestamp."""
        return _universe_at(
            self.snapshot_store,
            observation_timestamp_ms,
            default_universe=self.default_universe,
        )


# ---------------------------------------------------------------------------
# Point-in-time guard: ensure a candle's open time is not after the observation cap
# ---------------------------------------------------------------------------

def verify_point_in_time(
    candles: list[dict[str, Any]],
    observation_timestamp_ms: int,
    *,
    allow_incomplete: bool = False,
) -> list[dict[str, Any]]:
    """Filter candles to those that are not in the future relative to T.

    Parameters
    ----------
    candles : list[dict]
        Candles returned from the store (may include the incomplete current bar).
    observation_timestamp_ms : int
        The timestamp T at which features are being evaluated.
    allow_incomplete : bool
        If True, the newest candle is kept even if its open time is after T
        (it is simply marked incomplete). Use with caution.

    Returns
    -------
    list[dict]
        Candles with ``open_time_ms <= observation_timestamp_ms``, unless
        ``allow_incomplete`` is True.
    """
    if allow_incomplete:
        return candles

    filtered = [
        c for c in candles
        if int(c.get("open_time_ms", c.get("timestamp", 0))) <= int(observation_timestamp_ms)
    ]
    removed = len(candles) - len(filtered)
    if removed > 0:
        logger.debug(
            "Point-in-time guard removed %d future/incomplete candles (cap %d)",
            removed,
            observation_timestamp_ms,
        )
    return filtered


# ---------------------------------------------------------------------------
# Warm-up utilities
# ---------------------------------------------------------------------------

def check_warmup(
    candles: list[dict[str, Any]],
    min_bars: int,
    *,
    require_full: bool = True,
) -> bool:
    """Check whether enough candles exist for a warm-up period.

    Parameters
    ----------
    candles : list[dict]
        Candles sorted ascending by open_time_ms.
    min_bars : int
        Minimum number of bars required.
    require_full : bool
        If True, the last candle must also be complete (open_time_ms <= now_ms).
        If False, the feature can operate on an incomplete current bar.

    Returns
    -------
    bool
        True if the warm-up requirement is satisfied.
    """
    if len(candles) < min_bars:
        return False
    if require_full:
        newest = int(candles[-1]["timestamp"])
        if newest > utc_now_ms():
            return False
    return True


# ---------------------------------------------------------------------------
# Feature-family registration helpers
# ---------------------------------------------------------------------------

# Each feature family registers its features here so the dataset builder can
# discover them and surface metadata in reports.

FeatureRegistry = dict[str, FeatureMeta]


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

__all__ = [
    "FeatureEngine",
    "verify_point_in_time",
    "check_warmup",
    "FeatureRegistry",
    "FeatureAvailability",
    "ComputedFeature",
    "FeatureContext",
    "FeatureVersion",
    "SupportedInterval",
    "_candles_pit",
    "_universe_at",
]
