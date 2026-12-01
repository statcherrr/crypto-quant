"""Phase 4.1.2 experiment matrix and result aggregation.

The study deliberately stays small: one identifiable baseline plus a handful of
single-factor variations.  It is not a parameter optimisation sweep, and the
test partition is never used to choose anything.
"""

from __future__ import annotations

import hashlib
import json
import random
import statistics
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from data import INTERVAL_MS, DataStore

from .preflight import build_preflight
from .simulator import (
    Phase412Config,
    SimResult,
    cached_ema_context,
    eligible_start_ms,
    simulate_symbol,
)

DEFAULT_SYMBOLS = ["BTC", "ETH", "HYPE", "LIT", "NEAR", "PUMP", "SOL", "XMR", "XRP", "ZEC"]

#: Experiments also evaluated on the three chronological partitions.
PARTITIONED_EXPERIMENTS = {"A_baseline", "E_1h_refinement_off"}

BOOTSTRAP_RESAMPLES = 5000
BOOTSTRAP_SEED = 20261130


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Experiment definitions
# ---------------------------------------------------------------------------


def build_experiments() -> list[Phase412Config]:
    """Single-factor variants around an unchanged Phase 4.1 baseline.

    Notes
    -----
    * ``B``/``C`` mask the *downstream* direction of the unmodified strategy.
      The strategy module is not edited.
    * ``E`` uses the strategy's own ``use_1h_entry`` flag, which also changes
      the decision cadence from 1H to 4H (the strategy needs no hourly bars
      when the refinement is off).  That is what the strategy itself requires;
      it is stated wherever the variant is reported.
    * ``D`` is *not* a true daily-filter-off test.  The unmodified strategy has
      no switch to disable the 1D filter, and Phase 4.1.2 forbids changing the
      logic.  The two ``D_proxy`` rows instead re-parameterise the 1D filter,
      and are reported as parameter sensitivity only.
    """
    baseline = Phase412Config(name="A_baseline")

    return [
        baseline,
        replace(baseline, name="B_long_only", allow_short=False),
        replace(baseline, name="C_short_only", allow_long=False),
        replace(baseline, name="E_1h_refinement_off", use_1h_entry=False),
        replace(baseline, name="S_hold_on_no_signal", exit_on_no_signal=False),
        replace(
            baseline,
            name="S_hold_1h_off",
            use_1h_entry=False,
            exit_on_no_signal=False,
        ),
        replace(baseline, name="D_proxy_1d_20_50", ema_fast_1d=20, ema_slow_1d=50),
        replace(baseline, name="D_proxy_1d_100_200", ema_fast_1d=100, ema_slow_1d=200),
        replace(baseline, name="cost_2x", taker_fee_bps=10, slippage_bps=20),
        replace(baseline, name="cost_4x", taker_fee_bps=20, slippage_bps=40),
        replace(baseline, name="risk_position_10pct", max_position_pct=10.0),
        replace(baseline, name="risk_position_30pct", max_position_pct=30.0),
        replace(baseline, name="risk_stop_100bps", stop_loss_bps=100),
        replace(baseline, name="risk_stop_disabled", stop_loss_bps=None),
    ]


# ---------------------------------------------------------------------------
# Chronological partitions
# ---------------------------------------------------------------------------


def partition_bounds(start_ms: int, end_ms: int) -> dict[str, tuple[int, int]]:
    """Split a window into 60% train / 20% validation / 20% test by timestamp."""
    span = end_ms - start_ms
    train_end = start_ms + int(span * 0.60)
    valid_end = start_ms + int(span * 0.80)
    return {
        "train": (start_ms, train_end),
        "valid": (train_end, valid_end),
        "test": (valid_end, end_ms),
    }


def _symbol_bounds(series: dict[str, list[dict[str, Any]]],
                   cfg: Phase412Config) -> dict[str, tuple[int, int]] | None:
    start = eligible_start_ms(series, cfg)
    bars = series.get(cfg.base_interval) or []
    if start is None or not bars:
        return None
    end = int(bars[-1]["timestamp"]) + INTERVAL_MS[cfg.base_interval]
    if start >= end:
        return None
    return partition_bounds(start, end)


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _bootstrap_mean_ci(values: list[float]) -> dict[str, float] | None:
    if len(values) < 3:
        return None
    rng = random.Random(BOOTSTRAP_SEED)
    means = []
    n = len(values)
    for _ in range(BOOTSTRAP_RESAMPLES):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    return {
        "mean": round(sum(values) / n, 6),
        "ci_low": round(means[int(0.05 * len(means))], 6),
        "ci_high": round(means[int(0.95 * len(means))], 6),
        "resamples": BOOTSTRAP_RESAMPLES,
    }


def aggregate(results: list[SimResult]) -> dict[str, Any]:
    """Equal-weight cross-market aggregate.  Never claims unbiased selection."""
    if not results:
        return {"markets": 0}

    returns = [r.metrics["total_return_pct"] for r in results]
    trades = [t for r in results for t in r.trades]
    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] < 0]
    gross_wins = sum(t["net_pnl"] for t in wins)
    gross_losses = abs(sum(t["net_pnl"] for t in losses))

    sharpes = [r.metrics["sharpe"] for r in results if r.metrics["sharpe"] is not None]

    window_starts = [r.trade_start_ms for r in results]
    window_ends = [r.trade_end_ms for r in results]

    return {
        "markets": len(results),
        "markets_profitable": sum(1 for x in returns if x > 0),
        "mean_return_pct": round(sum(returns) / len(returns), 6),
        "median_return_pct": round(statistics.median(returns), 6),
        "stdev_return_pct": round(statistics.pstdev(returns), 6) if len(returns) > 1 else 0.0,
        "best_market": max(results, key=lambda r: r.metrics["total_return_pct"]).symbol,
        "worst_market": min(results, key=lambda r: r.metrics["total_return_pct"]).symbol,
        "mean_return_ci": _bootstrap_mean_ci(returns),
        "pooled_trades": len(trades),
        "pooled_long_trades": sum(1 for t in trades if t["side"] == "long"),
        "pooled_short_trades": sum(1 for t in trades if t["side"] == "short"),
        "pooled_win_rate": round(len(wins) / len(trades), 6) if trades else 0.0,
        "pooled_profit_factor": (
            round(gross_wins / gross_losses, 6) if gross_losses > 0 else None
        ),
        "pooled_expectancy": (
            round(sum(t["net_pnl"] for t in trades) / len(trades), 6) if trades else 0.0
        ),
        "pooled_gross_pnl": round(sum(t["gross_pnl"] for t in trades), 6),
        "pooled_net_pnl": round(sum(t["net_pnl"] for t in trades), 6),
        "pooled_fees": round(sum(t["fees"] for t in trades), 6),
        "pooled_slippage": round(sum(t["slippage_cost"] for t in trades), 6),
        "mean_sharpe": round(sum(sharpes) / len(sharpes), 6) if sharpes else None,
        "worst_max_drawdown_pct": round(
            max(r.metrics["max_drawdown_pct"] for r in results), 6
        ),
        "total_liquidations": sum(r.liquidations for r in results),
        "total_stop_exits": sum(r.stop_exits for r in results),
        "mean_exposure": round(
            sum(r.metrics["exposure"] for r in results) / len(results), 6
        ),
        "window_start_utc": _iso(min(window_starts)),
        "window_end_utc": _iso(max(window_ends)),
        "survivorship_biased": True,
    }


def _per_market(result: SimResult) -> dict[str, Any]:
    exit_reasons: dict[str, int] = {}
    for trade in result.trades:
        exit_reasons[trade["exit_reason"]] = exit_reasons.get(trade["exit_reason"], 0) + 1
    payload = result.to_dict(include_trades=False, include_equity=False)
    payload["exit_reasons"] = exit_reasons
    payload["window_start_utc"] = _iso(result.trade_start_ms)
    payload["window_end_utc"] = _iso(result.trade_end_ms)
    return payload


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _code_fingerprint() -> dict[str, str]:
    root = Path(__file__).resolve().parents[2]
    targets = {
        "strategies/trend_following.py": root / "strategies" / "trend_following.py",
        "research/phase_4_1_2/simulator.py": root / "research" / "phase_4_1_2" / "simulator.py",
    }
    out = {}
    for label, path in targets.items():
        out[label] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def run_study(
    store_path: str = "var/market_data.db",
    out_path: str | None = "var/phase_4_1_2_results.json",
    symbols: list[str] | None = None,
) -> dict[str, Any]:
    """Execute the full Phase 4.1.2 experiment matrix."""
    symbols = symbols or DEFAULT_SYMBOLS
    store = DataStore(store_path)

    series_by_symbol = {
        symbol: {interval: store.load_candles(symbol, interval)
                 for interval in ("1d", "4h", "1h")}
        for symbol in symbols
    }

    preflight = build_preflight(store, symbols)

    experiments_out: list[dict[str, Any]] = []

    with cached_ema_context():
        for cfg in build_experiments():
            bounds = {s: _symbol_bounds(series_by_symbol[s], cfg) for s in symbols}

            windows: list[tuple[str, str | None]] = [("full", None)]
            if cfg.name in PARTITIONED_EXPERIMENTS:
                windows.extend([("train", "train"), ("valid", "valid"), ("test", "test")])

            for window_label, partition in windows:
                results: list[SimResult] = []
                for symbol in symbols:
                    series = series_by_symbol[symbol]
                    if partition is None:
                        result = simulate_symbol(symbol, series, cfg)
                    else:
                        bound = bounds.get(symbol)
                        if not bound:
                            continue
                        start, end = bound[partition]
                        result = simulate_symbol(
                            symbol, series, cfg,
                            trade_start_ms=start, trade_end_ms=end,
                        )
                    if result is not None:
                        results.append(result)

                experiments_out.append(
                    {
                        "config": cfg.to_dict(),
                        "window": window_label,
                        "aggregate": aggregate(results),
                        "per_market": [_per_market(r) for r in results],
                    }
                )

    payload = {
        "meta": {
            "phase": "4.1.2",
            "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "database_path": store_path,
            "symbols": symbols,
            "code_sha256": _code_fingerprint(),
            "semantics": {
                "signal_target": "long|short signal = target position; no signal = flat",
                "execution": "next base-interval bar open after the deciding bar closes",
                "completed_candles_only": True,
                "funding": "not applied (no historical funding observations exist)",
            },
        },
        "preflight": preflight,
        "experiments": experiments_out,
    }

    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    return payload


if __name__ == "__main__":  # pragma: no cover
    run_study()
