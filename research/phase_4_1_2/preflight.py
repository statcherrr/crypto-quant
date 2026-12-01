"""Phase 4.1.2 preflight audit.

Inspects the stored dataset and the strategy's data requirements directly from
SQLite and from the unmodified strategy constants.  Nothing here is copied from
a previous phase's summary; every number is derived from the database.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from data import INTERVAL_MS, DataStore
from strategies.trend_following import TrendFollowingConfig

from .simulator import Phase412Config, eligible_start_ms

REQUIRED_INTERVALS = ("1d", "4h", "1h")


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class SeriesAudit:
    symbol: str
    interval: str
    bars: int
    first_open_ms: int
    last_open_ms: int
    expected_bars: int
    missing_bars: int
    misaligned_bars: int
    non_positive_prices: int
    ohlc_violations: int
    duplicates: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "interval": self.interval,
            "bars": self.bars,
            "first_open_ms": self.first_open_ms,
            "first_open_utc": _iso(self.first_open_ms),
            "last_open_ms": self.last_open_ms,
            "last_open_utc": _iso(self.last_open_ms),
            "expected_bars": self.expected_bars,
            "missing_bars": self.missing_bars,
            "misaligned_bars": self.misaligned_bars,
            "non_positive_prices": self.non_positive_prices,
            "ohlc_violations": self.ohlc_violations,
            "duplicates": self.duplicates,
            "span_days": round((self.last_open_ms - self.first_open_ms) / 86_400_000.0, 2),
        }


def audit_series(store: DataStore, symbol: str, interval: str) -> SeriesAudit | None:
    bars = store.load_candles(symbol, interval)
    if not bars:
        return None

    step = INTERVAL_MS[interval]
    opens = [int(b["timestamp"]) for b in bars]
    first, last = opens[0], opens[-1]
    expected = (last - first) // step + 1

    misaligned = sum(1 for ts in opens if ts % step != 0)
    duplicates = len(opens) - len(set(opens))

    non_positive = 0
    ohlc_bad = 0
    for b in bars:
        o, h, low, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
        if min(o, h, low, c) <= 0:
            non_positive += 1
            continue
        if h < max(o, c) or low > min(o, c) or h < low:
            ohlc_bad += 1

    return SeriesAudit(
        symbol=symbol,
        interval=interval,
        bars=len(bars),
        first_open_ms=first,
        last_open_ms=last,
        expected_bars=expected,
        missing_bars=expected - len(set(opens)),
        misaligned_bars=misaligned,
        non_positive_prices=non_positive,
        ohlc_violations=ohlc_bad,
        duplicates=duplicates,
    )


def cross_timeframe_alignment(store: DataStore, symbol: str) -> dict[str, Any]:
    """Check that coarser bars nest on finer bar boundaries."""
    sets = {
        interval: {int(b["timestamp"]) for b in store.load_candles(symbol, interval)}
        for interval in REQUIRED_INTERVALS
    }
    result: dict[str, Any] = {"symbol": symbol}
    for coarse, fine in (("1d", "4h"), ("4h", "1h"), ("1d", "1h")):
        if not sets[coarse] or not sets[fine]:
            result[f"{coarse}_vs_{fine}"] = None
            continue
        result[f"{coarse}_vs_{fine}"] = {
            "coarse_bars": len(sets[coarse]),
            "on_fine_boundary": len(sets[coarse] & sets[fine]),
            "missing_on_fine_boundary": len(sets[coarse] - sets[fine]),
        }
    return result


def funding_availability() -> dict[str, Any]:
    """Report historical funding availability without inventing values."""
    try:
        from connectors.hyperliquid import ALLOWED_INFO_TYPES

        allowlist: set[str] | None = set(ALLOWED_INFO_TYPES)
    except Exception:  # pragma: no cover - defensive
        allowlist = None

    has_funding = bool(allowlist and "fundingHistory" in allowlist)
    return {
        "info_allowlist": sorted(allowlist) if allowlist else None,
        "funding_history_requestable": has_funding,
        "note": (
            "Historical funding rates are not persisted in the market-data "
            "database and are not derivable from stored candles.  All results in "
            "Phase 4.1.2 are therefore reported gross of funding."
        ),
    }


def snapshot_summary(store: DataStore) -> dict[str, Any]:
    with store._connect() as conn:
        rows = conn.execute(
            "SELECT snapshot_id, generated_at_ms, payload FROM universe_snapshots "
            "ORDER BY generated_at_ms ASC"
        ).fetchall()

    out = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except Exception:
            payload = {}
        symbols = payload.get("symbols") or payload.get("universe") or []
        out.append(
            {
                "snapshot_id": row["snapshot_id"],
                "generated_at_ms": row["generated_at_ms"],
                "generated_at_utc": _iso(row["generated_at_ms"]),
                "symbol_count": len(symbols) if isinstance(symbols, list) else None,
                "candidate_pool_size": payload.get("candidate_pool_size"),
                "eligible_after_filters": payload.get("eligible_after_filters"),
            }
        )
    return {"snapshot_count": len(out), "snapshots": out}


def build_preflight(store: DataStore, symbols: list[str]) -> dict[str, Any]:
    """Full preflight audit covering every item required by Phase 4.1.2 §1."""
    series_audits: dict[str, list[dict[str, Any]]] = {}
    alignment: list[dict[str, Any]] = []
    eligibility: list[dict[str, Any]] = []

    default_cfg = TrendFollowingConfig()
    baseline = Phase412Config(name="A_baseline")
    permissive = Phase412Config(name="E_refinement_off", use_1h_entry=False)

    for symbol in symbols:
        series_audits[symbol] = []
        for interval in REQUIRED_INTERVALS:
            audit = audit_series(store, symbol, interval)
            if audit is not None:
                series_audits[symbol].append(audit.to_dict())

        alignment.append(cross_timeframe_alignment(store, symbol))

        series = {
            interval: store.load_candles(symbol, interval) for interval in REQUIRED_INTERVALS
        }
        base_start = eligible_start_ms(series, baseline)
        no1h_start = eligible_start_ms(series, permissive)
        last_1h = series["1h"][-1]["timestamp"] if series["1h"] else None
        last_4h = series["4h"][-1]["timestamp"] if series["4h"] else None

        eligibility.append(
            {
                "symbol": symbol,
                "baseline_all_timeframes_start_ms": base_start,
                "baseline_all_timeframes_start_utc": _iso(base_start),
                "baseline_evaluable_bars_1h": (
                    (last_1h + INTERVAL_MS["1h"] - base_start) // INTERVAL_MS["1h"]
                    if base_start and last_1h
                    else 0
                ),
                "no_1h_refinement_start_ms": no1h_start,
                "no_1h_refinement_start_utc": _iso(no1h_start),
                "no_1h_evaluable_bars_4h": (
                    (last_4h + INTERVAL_MS["4h"] - no1h_start) // INTERVAL_MS["4h"]
                    if no1h_start and last_4h
                    else 0
                ),
            }
        )

    with store._connect() as conn:
        total_bars = conn.execute("SELECT COUNT(*) AS n FROM candles").fetchone()["n"]
        total_runs = conn.execute("SELECT COUNT(*) AS n FROM ingestion_runs").fetchone()["n"]

    return {
        "generated_at_utc": _iso(int(datetime.now(UTC).timestamp() * 1000)),
        "database_path": store.path,
        "markets": len(symbols),
        "series_count": sum(len(v) for v in series_audits.values()),
        "candle_rows": int(total_bars),
        "ingestion_runs": int(total_runs),
        "strategy_warmup_requirements": {
            "1d": max(default_cfg.ema_fast_1d, default_cfg.ema_slow_1d),
            "4h": max(default_cfg.ema_fast_4h, default_cfg.ema_slow_4h),
            "1h": default_cfg.ema_1h_period,
        },
        "series": series_audits,
        "alignment": alignment,
        "eligibility": eligibility,
        "universe": snapshot_summary(store),
        "funding": funding_availability(),
    }
