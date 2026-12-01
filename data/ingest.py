"""Ingestion service.

Orchestrates: fetch from a public market-data client -> normalize ->
validate -> persist -> record provenance. The service depends only on a
small client protocol, so tests inject fake clients and the real connector
stays swappable and independent of research code.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from data import (
    DataStore,
    normalize_candles,
    normalize_interval,
    normalize_symbol,
    quality_report,
    utc_now_ms,
)
from universe import SnapshotStore, UniverseSelector, median

logger = logging.getLogger("data.ingest")


class MarketDataClient(Protocol):
    """The subset of the public connector that ingestion needs.

    Deliberately narrow: it exposes no order, cancel, transfer, or account
    method, so ingestion code cannot reach one even by mistake.
    """

    info_url: str

    def fetch_meta_and_asset_ctxs(self) -> dict[str, Any]: ...

    def fetch_all_mids(self) -> dict[str, float]: ...

    def fetch_book(self, coin: str) -> dict[str, Any]: ...

    def fetch_candles(
        self, coin: str, interval: str, **kwargs: Any
    ) -> list[dict[str, Any]]: ...


def daily_notional_baseline(
    candles: Sequence[Mapping[str, Any]], lookback_days: int
) -> float | None:
    """Median daily notional volume (close * volume) over complete days.

    Used to discount one-off volume spikes. Returns None when there is not
    enough history to form a baseline — better a missing baseline than a
    fabricated one.
    """
    if not candles:
        return None

    notionals = [
        float(c["close"]) * float(c["volume"])
        for c in candles
        if c.get("close") and c.get("volume") is not None
    ]
    if len(notionals) < 2:
        return None
    return median(notionals[-lookback_days:]) if notionals else None


class IngestionService:
    """Fetches, validates, and stores public market data."""

    def __init__(
        self,
        client: MarketDataClient,
        store: DataStore | None = None,
        selector: UniverseSelector | None = None,
        snapshot_store: SnapshotStore | None = None,
    ) -> None:
        self.client = client
        self.store = store or DataStore()
        self.selector = selector or UniverseSelector()
        self.snapshot_store = snapshot_store or SnapshotStore()

    # -- universe ----------------------------------------------------------

    def refresh_universe(
        self,
        *,
        with_volume_baselines: bool = True,
        persist: bool = True,
    ) -> dict[str, Any]:
        """Recalculate the universe and persist an auditable snapshot."""
        market_data = self.client.fetch_meta_and_asset_ctxs()
        mids = self.client.fetch_all_mids()

        pool = self.selector.stage_one_symbols(market_data, mids)

        books: dict[str, Any] = {}
        for symbol in pool:
            try:
                books[symbol] = self.client.fetch_book(symbol)
            except Exception as exc:  # a single bad book must not kill a refresh
                logger.warning("order book fetch failed for %s: %s", symbol, exc)

        baselines: dict[str, float] = {}
        if with_volume_baselines:
            lookback = self.selector.config.volume_spike_lookback_days
            for symbol in pool:
                try:
                    daily = self.client.fetch_candles(
                        symbol, "1d", limit=lookback + 1
                    )
                    normalized, _issues = normalize_candles(daily, symbol, "1d")
                    baseline = daily_notional_baseline(normalized, lookback)
                    if baseline:
                        baselines[symbol] = baseline
                except Exception as exc:
                    logger.warning(
                        "baseline fetch failed for %s: %s", symbol, exc
                    )

        snapshot = self.selector.evaluate(
            market_data,
            mids,
            books=books,
            volume_baselines=baselines,
            provenance={
                "endpoint": getattr(self.client, "info_url", "/info"),
                "request_types": [
                    "metaAndAssetCtxs",
                    "allMids",
                    "l2Book",
                    "candleSnapshot",
                ],
                "books_sampled": len(books),
                "baselines_available": len(baselines),
                "retrieved_at_ms": utc_now_ms(),
            },
        )

        if persist:
            self.snapshot_store.save(snapshot)
            self.store.save_universe_snapshot(snapshot)

        return snapshot

    # -- candles -----------------------------------------------------------

    def ingest_candles(
        self,
        symbol: str,
        interval: str,
        *,
        limit: int = 500,
        start_time_ms: int | None = None,
        end_time_ms: int | None = None,
    ) -> dict[str, Any]:
        """Fetch, validate, and store candles for one symbol/interval.

        ``start_time_ms`` / ``end_time_ms`` bound the query window; both default
        to the connector's own defaults (``limit`` bars before now, ending now).
        """
        symbol_norm = normalize_symbol(symbol)
        interval_norm = normalize_interval(interval)

        run_id = self.store.start_run("/info:candleSnapshot", symbol_norm, interval_norm)
        try:
            raw = self.client.fetch_candles(
                symbol_norm,
                interval_norm,
                limit=limit,
                start_time=start_time_ms,
                end_time=end_time_ms,
            )
        except Exception as exc:
            self.store.finish_run(
                run_id, requested=0, stored=0, rejected=0,
                status="error", detail=str(exc)[:500],
            )
            raise

        candles, issues = normalize_candles(raw, symbol_norm, interval_norm)
        stored = self.store.upsert_candles(symbol_norm, interval_norm, candles)
        self.store.finish_run(
            run_id,
            requested=len(raw),
            stored=stored,
            rejected=len(issues),
            status="ok" if stored else "empty",
            detail=None if not issues else f"{len(issues)} invalid rows rejected",
        )

        report = quality_report(candles, symbol_norm, interval_norm)
        report.update(
            {
                "requested": len(raw),
                "stored": stored,
                "rejected": len(issues),
                "reject_reasons": _summarize_issues(issues),
            }
        )
        return report

    def ingest_many(
        self,
        symbols: Sequence[str],
        interval: str,
        *,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Ingest several symbols, isolating failures per symbol."""
        reports = []
        for symbol in symbols:
            try:
                reports.append(self.ingest_candles(symbol, interval, limit=limit))
            except Exception as exc:
                logger.error("ingestion failed for %s %s: %s", symbol, interval, exc)
                reports.append(
                    {
                        "symbol": normalize_symbol(symbol),
                        "interval": normalize_interval(interval),
                        "error": str(exc),
                    }
                )
        return reports

    def ingest_universe_timeframes(
        self,
        timeframes: Sequence[str],
        *,
        limit: int = 500,
        snapshot: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Ingest every selected symbol across the configured timeframes."""
        snap = snapshot or self.refresh_universe(persist=False)
        symbols = list(snap.get("selected_symbols") or [])
        reports: list[dict[str, Any]] = []
        for interval in timeframes:
            reports.extend(self.ingest_many(symbols, interval, limit=limit))
        return reports


def _summarize_issues(issues: Sequence[Any]) -> dict[str, int]:
    """Group rejection reasons into counts for reporting."""
    summary: dict[str, int] = {}
    for issue in issues:
        reason = getattr(issue, "reason", "unknown")
        summary[reason] = summary.get(reason, 0) + 1
    return summary


__all__ = ["IngestionService", "MarketDataClient", "daily_notional_baseline"]
