"""Adapter bridging the backtesting engine with Phase 1 and Phase 2 feature infrastructure.

This adapter ensures that the backtesting engine can compute features using the
same point-in-time logic as the Phase 2 feature engine, without duplicating
the candle-query or universe-snapshot logic.  It translates between the
backtesting event model and the Phase 2 ``FeatureEngine`` / ``FeatureContext``
API.

Key design decisions
--------------------
- **Read-only**: never modifies the Phase 2 data store or feature registries.
- **Point-in-time guaranteed**: all candle queries go through the same
  ``_candles_pit`` / ``verify_point_in_time`` pipeline used by Phase 2 features.
- **Universe snapshot alignment**: respects the universe snapshot that was
  current at each observation timestamp, never retroactively applying a later
  universe.
- **None = insufficient data**: feature values of None are propagated faithfully;
  they are never silently converted to zero.
"""

from __future__ import annotations

import logging
from typing import Any

from backtesting.events import MarketEvent
from features.engine import (
    FeatureContext,
    FeatureEngine,
    _candles_pit,
)

logger = logging.getLogger("backtesting.data_adapter")


class FeatureEngineAdapter:
    """Adapter that exposes Phase 2 FeatureInterface as backtesting-compatible methods.

    Wraps a ``features.engine.FeatureEngine`` instance and translates
    ``backtesting`` event types into feature-computation calls, producing
    ``ComputedFeature`` results that the backtester can record.
    """

    def __init__(self, feature_engine: FeatureEngine, *, snapshot_store=None,
                 default_universe: list[str] | None = None) -> None:
        self._engine = feature_engine
        self._snapshot_store = snapshot_store
        self._default_universe = default_universe or []

    # ------------------------------------------------------------------
    # Candle query helpers (mirroring Phase 2 engine API)
    # ------------------------------------------------------------------

    def query_candles_pit(self, symbol: str, interval: str,
                          observation_timestamp_ms: int,
                          *,
                          lookback_bars: int | None = None,
                          lookback_start_ms: int | None = None,
                          limit: int | None = None) -> list[dict[str, Any]]:
        """Query candles point-in-time, identical to the Phase 2 engine.

        Parameters
        ----------
        symbol : str
            Normalized symbol (e.g. "BTC").
        interval : str
            Bar interval (e.g. "1h", "4h", "1d").
        observation_timestamp_ms : int
            Epoch ms at which the feature is evaluated.
        lookback_bars, lookback_start_ms, limit : optional
            Same semantics as ``features.engine._candles_pit``.

        Returns
        -------
        list[dict]
            Candles with ``open_time_ms <= observation_timestamp_ms``, sorted
            ascending by open_time_ms.
        """
        return _candles_pit(
            self._engine.store,
            symbol,
            interval,
            observation_timestamp_ms,
            lookback_bars=lookback_bars,
            lookback_start_ms=lookback_start_ms,
            limit=limit,
        )

    def current_universe(self, observation_timestamp_ms: int) -> list[str]:
        """Return the universe symbols current at the given timestamp.

        Parameters
        ----------
        observation_timestamp_ms : int
            Epoch ms at which to look up the universe.

        Returns
        -------
        list[str]
            Symbols that were in the universe at ``observation_timestamp_ms``.
        """
        # Delegate to the Phase 2 point-in-time lookup so a backtest sees only
        # the universe snapshot in force at this observation time. Using the
        # engine's own snapshot store keeps both layers consistent.
        engine = self._engine
        if getattr(engine, "snapshot_store", None) is None:
            # No snapshots available: this is the documented current-universe
            # fallback and carries survivorship bias by construction.
            return list(self._default_universe) if self._default_universe else []
        return engine.current_universe(observation_timestamp_ms)

    # ------------------------------------------------------------------
    # Feature computation entry points
    # ------------------------------------------------------------------

    def compute_returns_feature(self, context: Any) -> dict[str, Any]:
        """Compute the returns feature family using the wrapped FeatureEngine.

        Accepts either a ``FeatureContext`` or a minimal dict-like object
        with the required fields: ``symbol``, ``interval``,
        ``observation_timestamp_ms``.

        Parameters
        ----------
        context : FeatureContext or dict
            Feature context containing symbol, interval, and observation timestamp.

        Returns
        -------
        dict
            Computed feature dict compatible with backtesting result format.
        """
        # Normalize context to FeatureContext if needed
        if not hasattr(context, 'symbol'):
            # Build a minimal FeatureContext from a dict
            ctx = FeatureContext(
                symbol=str(context.get("symbol", "")),
                interval=str(context.get("interval", "1h")),
                observation_timestamp_ms=int(context.get("observation_timestamp_ms", 0)),
                candle_timestamp_ms=int(context.get("candle_timestamp_ms", 0)),
                lookback_start_ms=context.get("lookback_start_ms"),
                universe_symbols=context.get("universe_symbols"),
                data_provenance=context.get("data_provenance", {}),
            )
        else:
            ctx = context

        result = self._engine.compute_feature("returns", ctx)
        # Translate to backtesting-friendly format
        return {
            "value": result.value,
            "missing_reason": result.missing_reason,
            "requires_warmup": result.requires_warmup,
            "cross_sectional_rank": result.cross_sectional_rank,
            "cross_sectional_universe_size": result.cross_sectional_universe_size,
            "provenance": dict(result.provenance),
        }

    def compute_trend_feature(self, context: Any) -> dict[str, Any]:
        """Compute the trend feature family using the wrapped FeatureEngine."""
        if not hasattr(context, 'symbol'):
            ctx = FeatureContext(
                symbol=str(context.get("symbol", "")),
                interval=str(context.get("interval", "1h")),
                observation_timestamp_ms=int(context.get("observation_timestamp_ms", 0)),
                candle_timestamp_ms=int(context.get("candle_timestamp_ms", 0)),
                lookback_start_ms=context.get("lookback_start_ms"),
                universe_symbols=context.get("universe_symbols"),
                data_provenance=context.get("data_provenance", {}),
            )
        else:
            ctx = context

        result = self._engine.compute_feature("trend", ctx)
        return {
            "value": result.value,
            "missing_reason": result.missing_reason,
            "requires_warmup": result.requires_warmup,
            "cross_sectional_rank": result.cross_sectional_rank,
            "cross_sectional_universe_size": result.cross_sectional_universe_size,
            "provenance": dict(result.provenance),
        }

    def compute_volatility_feature(self, context: Any) -> dict[str, Any]:
        """Compute the volatility feature family using the wrapped FeatureEngine."""
        if not hasattr(context, 'symbol'):
            ctx = FeatureContext(
                symbol=str(context.get("symbol", "")),
                interval=str(context.get("interval", "1h")),
                observation_timestamp_ms=int(context.get("observation_timestamp_ms", 0)),
                candle_timestamp_ms=int(context.get("candle_timestamp_ms", 0)),
                lookback_start_ms=context.get("lookback_start_ms"),
                universe_symbols=context.get("universe_symbols"),
                data_provenance=context.get("data_provenance", {}),
            )
        else:
            ctx = context

        result = self._engine.compute_feature("volatility", ctx)
        return {
            "value": result.value,
            "missing_reason": result.missing_reason,
            "requires_warmup": result.requires_warmup,
            "cross_sectional_rank": result.cross_sectional_rank,
            "cross_sectional_universe_size": result.cross_sectional_universe_size,
            "provenance": dict(result.provenance),
        }

    def compute_volume_feature(self, context: Any) -> dict[str, Any]:
        """Compute the volume feature family using the wrapped FeatureEngine."""
        if not hasattr(context, 'symbol'):
            ctx = FeatureContext(
                symbol=str(context.get("symbol", "")),
                interval=str(context.get("interval", "1h")),
                observation_timestamp_ms=int(context.get("observation_timestamp_ms", 0)),
                candle_timestamp_ms=int(context.get("candle_timestamp_ms", 0)),
                lookback_start_ms=context.get("lookback_start_ms"),
                universe_symbols=context.get("universe_symbols"),
                data_provenance=context.get("data_provenance", {}),
            )
        else:
            ctx = context

        result = self._engine.compute_feature("volume", ctx)
        return {
            "value": result.value,
            "missing_reason": result.missing_reason,
            "requires_warmup": result.requires_warmup,
            "cross_sectional_rank": result.cross_sectional_rank,
            "cross_sectional_universe_size": result.cross_sectional_universe_size,
            "provenance": dict(result.provenance),
        }

    def compute_funding_feature(self, context: Any) -> dict[str, Any]:
        """Compute the funding feature family using the wrapped FeatureEngine.

        Funding features return None with explicit provenance because Phase 1
        does not persist historical funding rates.  This adapter makes that
        contract explicit.
        """
        if not hasattr(context, 'symbol'):
            ctx = FeatureContext(
                symbol=str(context.get("symbol", "")),
                interval=str(context.get("interval", "1h")),
                observation_timestamp_ms=int(context.get("observation_timestamp_ms", 0)),
                candle_timestamp_ms=int(context.get("candle_timestamp_ms", 0)),
                lookback_start_ms=context.get("lookback_start_ms"),
                universe_symbols=context.get("universe_symbols"),
                data_provenance=context.get("data_provenance", {}),
            )
        else:
            ctx = context

        result = self._engine.compute_feature("funding", ctx)
        # Ensure the provenance explicitly documents the Phase 1 limitation
        prov = dict(result.provenance)
        if result.value is None and "funding_not_available" not in prov:
            prov["funding_not_available"] = (
                "Phase 1 does not persist historical funding rates from "
                "metaAndAssetCtxs; all funding features return None until "
                "a future extension stores funding observations during ingestion"
            )
        return {
            "value": result.value,
            "missing_reason": result.missing_reason,
            "requires_warmup": result.requires_warmup,
            "cross_sectional_rank": result.cross_sectional_rank,
            "cross_sectional_universe_size": result.cross_sectional_universe_size,
            "provenance": prov,
        }

    # ------------------------------------------------------------------
    # Convenience: compute a feature from a MarketEvent
    # ------------------------------------------------------------------

    def compute_from_market_event(self, event: MarketEvent) -> dict[str, Any]:
        """Compute returns feature from a MarketEvent, for convenience.

        This is a thin wrapper that builds a FeatureContext from the event
        and dispatches to the returns family.  Other families can be called
        similarly.
        """
        ctx = FeatureContext(
            symbol=event.symbol,
            interval=event.interval,
            observation_timestamp_ms=event.timestamp_ms,
            candle_timestamp_ms=event.open_time_ms,
            lookback_start_ms=None,
            universe_symbols=None,
            data_provenance={},
        )
        return self.compute_returns_feature(ctx)
