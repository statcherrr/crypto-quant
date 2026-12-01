"""Research-readiness evaluation per symbol and interval.

Evaluates whether a given symbol/interval combination has sufficient
historical candle data for Phase 4.1 multi-timeframe strategy research.

Design decisions:
- All timestamps are epoch milliseconds UTC.
- EMA warm-up minimums mirror the Phase 4.1 strategy: 200 for 1D (EMA 200),
  50 for 4H (EMA 50), 20 for 1H (EMA 20). These are never lowered.
- Readiness is a quality gate, not a count threshold: a market with exactly
  200 candles is *not* automatically research-ready.
- Statuses, in increasing order of usability:
    ``insufficient_history``      fewer stored candles than the warm-up floor
    ``insufficient_observations`` warm-up met, but gaps/duplicates/invalid/
                                  stale observations remain
    ``out_of_sample``             clean warm-up met, but no post-warm-up bars
                                  remain to evaluate out-of-sample
    ``fully_ready``               clean warm-up plus a tradeable out-of-sample
                                  segment
- Gap detection uses the interval step; duplicates use the (symbol, interval,
  open_time_ms) primary key.
- Universe provenance is attached from the latest preserved snapshot so a
  result can be traced to the market membership in force when it was built.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from data import (
    DataStore,
    normalize_interval,
    normalize_symbol,
    quality_report,
)

# ---------------------------------------------------------------------------
# EMA warm-up minimums per interval (must match the Phase 4.1 strategy)
# ---------------------------------------------------------------------------

EMA_WARMUP_MINIMUMS: dict[str, int] = {
    "1d": 200,  # EMA 200
    "4h": 50,   # EMA 50
    "1h": 20,   # EMA 20
}

DEFAULT_WARMUP_MINIMUM: int = 200

# Chronological split ratios applied to the tradeable (post-warm-up) segment.
TRAIN_RATIO: float = 0.6
VALID_RATIO: float = 0.2
TEST_RATIO: float = 0.2


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(int(ms) / 1000, UTC).isoformat()


def evaluate_readiness(
    store: DataStore,
    symbol: str,
    interval: str,
) -> dict[str, Any]:
    """Evaluate research-readiness for one symbol/interval combination.

    Returns a dict describing candle coverage, quality, warm-up eligibility,
    train/validation/test eligibility, universe provenance, and an overall
    ``status``. The evaluation reads only local storage; it never calls the
    exchange.
    """
    symbol_norm = normalize_symbol(symbol)
    interval_norm = normalize_interval(interval)
    warmup_min = EMA_WARMUP_MINIMUMS.get(
        interval_norm, DEFAULT_WARMUP_MINIMUM
    )

    candles = store.load_candles(symbol_norm, interval_norm)

    result: dict[str, Any] = {
        "symbol": symbol_norm,
        "interval": interval_norm,
        "candle_count": len(candles),
        "clean_count": 0,
        "earliest_utc": None,
        "latest_utc": None,
        "ema_warmup": "not_eligible",
        "warmup_minimum": warmup_min,
        "gap_count": 0,
        "missing_bars": 0,
        "duplicate_count": 0,
        "invalid_count": 0,
        "is_stale": False,
        "train_count": 0,
        "valid_count": 0,
        "test_count": 0,
        "provenance": None,
        "status": "insufficient_history",
    }

    # Universe provenance is independent of coverage: attach it first so even
    # an empty series can be traced to the snapshot in force.
    try:
        snap = store.load_universe_snapshot()
        if snap:
            result["provenance"] = {
                "snapshot_id": snap.get("snapshot_id"),
                "generated_at_utc": snap.get("generated_at_utc"),
                "symbols": list(snap.get("selected_symbols", [])),
            }
    except Exception:  # provenance is best-effort, never fatal
        result["provenance"] = None

    if not candles:
        return result

    timestamps = [int(c["timestamp"]) for c in candles]
    result["earliest_utc"] = _iso(min(timestamps))
    result["latest_utc"] = _iso(max(timestamps))

    qr = quality_report(candles, symbol_norm, interval_norm)
    result["gap_count"] = qr["gap_count"]
    result["missing_bars"] = qr["missing_bars"]
    result["duplicate_count"] = qr["duplicate_count"]
    result["invalid_count"] = qr["invalid_count"]
    result["is_stale"] = qr["is_stale"]

    # Stored rows are already unique on (symbol, interval, open_time_ms) and
    # already passed validate_candle on write, so the clean count is the row
    # count; quality flags below decide whether it is usable.
    clean_count = len(candles)
    result["clean_count"] = clean_count

    # --- warm-up floor -----------------------------------------------------
    if clean_count < warmup_min:
        result["ema_warmup"] = "ineligible"
        result["status"] = "insufficient_history"
        return result

    result["ema_warmup"] = "eligible"

    # --- quality gate ------------------------------------------------------
    has_quality_issues = bool(
        result["gap_count"]
        or result["duplicate_count"]
        or result["invalid_count"]
        or result["is_stale"]
    )

    tradeable = clean_count - warmup_min
    if tradeable <= 0:
        # Exactly enough for warm-up: nothing left to test on.
        result["status"] = "out_of_sample"
        result["train_count"] = clean_count
        return result

    if has_quality_issues:
        result["status"] = "insufficient_observations"
        result["train_count"] = warmup_min
        return result

    # --- fully ready: chronological split of the tradeable segment ---------
    train_n = int(TRAIN_RATIO * tradeable)
    valid_n = int(VALID_RATIO * tradeable)
    test_n = tradeable - train_n - valid_n

    result["status"] = "fully_ready"
    result["train_count"] = warmup_min + train_n  # warm-up plus train segment
    result["valid_count"] = valid_n
    result["test_count"] = test_n

    return result


def readiness_report(
    store: DataStore,
    symbols: list[str] | None = None,
    intervals: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate readiness for many symbol/interval combinations.

    ``symbols`` defaults to the latest preserved universe snapshot;
    ``intervals`` defaults to ``["1h", "4h", "1d"]``.
    """
    if symbols is None:
        try:
            snap = store.load_universe_snapshot()
            symbols = list(snap.get("selected_symbols", [])) if snap else []
        except Exception:
            symbols = []

    if intervals is None:
        intervals = ["1h", "4h", "1d"]

    return [
        evaluate_readiness(store, symbol, interval)
        for symbol in symbols
        for interval in intervals
    ]
