"""Phase 4.1.2 — timestamp alignment and point-in-time tests.

These tests pin the properties the Phase 4.1.2 study relies on:

* a strategy bar is only delivered once it has completed,
* a decision taken at time T cannot see any bar that opens at or after T,
* truncating the dataset after T changes nothing before T,
* the incremental EMA cache is exactly equivalent to the strategy's own EMA,
* eligible start times respect the strategy's warm-up requirements,
* simulations are deterministic.
"""

from __future__ import annotations

import random

import pytest

from data import INTERVAL_MS
from research.phase_4_1_2.simulator import (
    Phase412Config,
    _EMACache,
    _merged_feed_events,
    eligible_start_ms,
    simulate_symbol,
)
from research.phase_4_1_2.study import partition_bounds
from strategies import trend_following as tf

BASE_MS = 1_700_000_000_000 - (1_700_000_000_000 % INTERVAL_MS["1d"])
HOURLY_BARS = 5800

_SERIES_CACHE: dict[tuple[int, int], dict[str, list[dict]]] = {}


def _synthetic_series(hours: int = HOURLY_BARS, seed: int = 7) -> dict[str, list[dict]]:
    """Cached synthetic dataset (rebuilt identical on every call)."""
    key = (hours, seed)
    if key not in _SERIES_CACHE:
        _SERIES_CACHE[key] = _build_series(hours, seed)
    return _SERIES_CACHE[key]


def _build_series(hours: int, seed: int) -> dict[str, list[dict]]:
    """Build coherent 1H/4H/1D series from one deterministic hourly path."""
    rng = random.Random(seed)
    price = 100.0
    hourly: list[dict] = []
    for i in range(hours):
        drift = 0.02 * rng.gauss(0.0, 1.0) + 0.0004
        open_px = price
        close_px = max(0.01, open_px * (1.0 + drift))
        high = max(open_px, close_px) * (1.0 + abs(rng.gauss(0.0, 0.0015)))
        low = min(open_px, close_px) * (1.0 - abs(rng.gauss(0.0, 0.0015)))
        hourly.append(
            {
                "timestamp": BASE_MS + i * INTERVAL_MS["1h"],
                "open": open_px,
                "high": high,
                "low": low,
                "close": close_px,
                "volume": 10.0,
            }
        )
        price = close_px

    def aggregate(bars: list[dict], size: int) -> list[dict]:
        out = []
        for start in range(0, len(bars) - size + 1, size):
            chunk = bars[start:start + size]
            out.append(
                {
                    "timestamp": chunk[0]["timestamp"],
                    "open": chunk[0]["open"],
                    "high": max(c["high"] for c in chunk),
                    "low": min(c["low"] for c in chunk),
                    "close": chunk[-1]["close"],
                    "volume": sum(c["volume"] for c in chunk),
                }
            )
        return out

    return {
        "1h": hourly,
        "4h": aggregate(hourly, 4),
        "1d": aggregate(hourly, 24),
    }


def _truncate(series: dict[str, list[dict]], cutoff_ms: int) -> dict[str, list[dict]]:
    """Drop every bar whose completion time is after ``cutoff_ms``."""
    out = {}
    for interval, bars in series.items():
        step = INTERVAL_MS[interval]
        out[interval] = [b for b in bars if b["timestamp"] + step <= cutoff_ms]
    return out


# ---------------------------------------------------------------------------
# EMA equivalence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("period", [20, 50, 200])
def test_incremental_ema_matches_reference(period: int) -> None:
    rng = random.Random(11)
    candles: list[dict] = []
    cache = _EMACache()
    price = 500.0

    for i in range(400):
        price *= 1.0 + rng.gauss(0.0, 0.01)
        candles.append({"close": price, "open_time_ms": i * 86_400_000})

        expected = tf._ema(candles, period)
        actual = cache.ema(candles, period)
        assert actual == expected, f"mismatch at bar {i} for period {period}"


def test_incremental_ema_returns_none_before_warmup() -> None:
    cache = _EMACache()
    candles = [{"close": 1.0, "open_time_ms": i} for i in range(10)]
    assert cache.ema(candles, 20) is None
    assert cache.ema([], 20) is None


# ---------------------------------------------------------------------------
# Delivery timing
# ---------------------------------------------------------------------------


def test_events_are_delivered_at_bar_completion() -> None:
    series = _synthetic_series(hours=200)
    merged = _merged_feed_events(series, ("1d", "4h", "1h"), "TEST")

    assert merged, "expected a non-empty feed"
    for completion, _rank, event in merged:
        step = INTERVAL_MS[event.interval]
        assert event.open_time_ms + step == completion
        # The bar's close is only knowable at its completion timestamp.
        assert event.timestamp_ms == completion


def test_feed_is_chronological_and_coarse_first_at_equal_timestamps() -> None:
    series = _synthetic_series(hours=400)
    merged = _merged_feed_events(series, ("1d", "4h", "1h"), "TEST")

    keys = [(completion, rank) for completion, rank, _ in merged]
    assert keys == sorted(keys)


def test_feed_labels_each_interval_correctly() -> None:
    series = _synthetic_series(hours=200)
    merged = _merged_feed_events(series, ("1d", "4h", "1h"), "TEST")
    counts: dict[str, int] = {}
    for _completion, _rank, event in merged:
        counts[event.interval] = counts.get(event.interval, 0) + 1
    assert counts["1h"] == len(series["1h"])
    assert counts["4h"] == len(series["4h"])
    assert counts["1d"] == len(series["1d"])


# ---------------------------------------------------------------------------
# Warm-up eligibility
# ---------------------------------------------------------------------------


def test_eligible_start_respects_strategy_warmup() -> None:
    series = _synthetic_series(hours=24 * 260)
    config = Phase412Config(name="t")

    start = eligible_start_ms(series, config)
    assert start is not None

    # 1H is the binding constraint once 200 daily bars exist: the 20th hourly
    # bar must have completed, and daily bar 200 must have completed.
    daily_completion = series["1d"][199]["timestamp"] + INTERVAL_MS["1d"]
    hourly_completion = series["1h"][19]["timestamp"] + INTERVAL_MS["1h"]
    assert start == max(daily_completion, hourly_completion)


def test_eligible_start_none_when_history_too_short() -> None:
    series = _synthetic_series(hours=24 * 100)  # only ~100 daily bars
    assert eligible_start_ms(series, Phase412Config(name="t")) is None


def test_1h_off_variant_does_not_require_hourly_history() -> None:
    series = _synthetic_series(hours=24 * 260)
    config = Phase412Config(name="t", use_1h_entry=False)
    start = eligible_start_ms(series, config)
    assert start is not None
    # Bound by the 200th daily bar, not by 1H availability.
    assert start == series["1d"][199]["timestamp"] + INTERVAL_MS["1d"]


# ---------------------------------------------------------------------------
# Point-in-time integrity
# ---------------------------------------------------------------------------


def test_truncating_after_t_does_not_change_anything_before_t() -> None:
    series = _synthetic_series()
    config = Phase412Config(name="pit")

    full = simulate_symbol("TEST", series, config)
    assert full is not None and full.trades, "synthetic series should produce trades"

    mid_ts = full.equity_curve[len(full.equity_curve) // 2][0]
    truncated = simulate_symbol("TEST", _truncate(series, mid_ts), config)
    assert truncated is not None

    before_full = [t for t in full.trades if t["exit_ts"] < mid_ts]
    before_trunc = [t for t in truncated.trades if t["exit_ts"] < mid_ts]
    assert before_full == before_trunc

    full_eq = [eq for ts, eq in full.equity_curve if ts <= mid_ts]
    trunc_eq = [eq for ts, eq in truncated.equity_curve if ts <= mid_ts]
    assert full_eq == trunc_eq


def test_no_trade_enters_before_eligible_start() -> None:
    series = _synthetic_series()
    config = Phase412Config(name="warmup")
    result = simulate_symbol("TEST", series, config)
    assert result is not None
    for trade in result.trades:
        assert trade["entry_ts"] >= result.trade_start_ms


def test_execution_uses_the_open_of_the_bar_after_the_decision() -> None:
    series = _synthetic_series()
    result = simulate_symbol("TEST", series, Phase412Config(name="exec"))
    assert result is not None and result.trades

    config = Phase412Config(name="exec")
    opens = {b["timestamp"]: b["open"] for b in series["1h"]}
    slip = config.slippage_bps / 10_000.0
    for trade in result.trades:
        if trade["exit_reason"] == "end_of_window":
            continue
        bar_open = opens[trade["entry_ts"]]
        expected = bar_open * (1.0 + slip if trade["side"] == "long" else 1.0 - slip)
        # ``SlippageModel`` rounds adjusted prices to 8 decimals.
        assert trade["entry_px"] == pytest.approx(expected, abs=1e-6)


def test_each_trade_opens_on_a_bar_open_time() -> None:
    series = _synthetic_series()
    result = simulate_symbol("TEST", series, Phase412Config(name="align"))
    assert result is not None
    open_times = {b["timestamp"] for b in series["1h"]}
    for trade in result.trades:
        assert trade["entry_ts"] in open_times
        assert trade["exit_ts"] in open_times


# ---------------------------------------------------------------------------
# Determinism and convention
# ---------------------------------------------------------------------------


def test_simulation_is_deterministic() -> None:
    series = _synthetic_series()
    config = Phase412Config(name="det")
    first = simulate_symbol("TEST", series, config)
    second = simulate_symbol("TEST", series, config)
    assert first is not None and second is not None
    assert first.trades == second.trades
    assert first.equity_curve == second.equity_curve


def test_hold_convention_never_increases_trade_count() -> None:
    series = _synthetic_series()
    exit_cfg = Phase412Config(name="exit")
    hold_cfg = Phase412Config(name="hold", exit_on_no_signal=False)

    exit_run = simulate_symbol("TEST", series, exit_cfg)
    hold_run = simulate_symbol("TEST", series, hold_cfg)
    assert exit_run is not None and hold_run is not None
    assert len(hold_run.trades) <= len(exit_run.trades)


def test_direction_mask_cannot_create_trades() -> None:
    series = _synthetic_series()
    both = simulate_symbol("TEST", series, Phase412Config(name="both"))
    long_only = simulate_symbol(
        "TEST", series, Phase412Config(name="long", allow_short=False)
    )
    assert both is not None and long_only is not None
    assert all(t["side"] == "long" for t in long_only.trades)
    assert len(long_only.trades) <= len(both.trades)


def test_partition_bounds_are_contiguous_and_cover_the_window() -> None:
    bounds = partition_bounds(0, 1000)
    assert bounds["train"][0] == 0
    assert bounds["train"][1] == bounds["valid"][0]
    assert bounds["valid"][1] == bounds["test"][0]
    assert bounds["test"][1] == 1000
    assert bounds["train"][1] - bounds["train"][0] == 600


def test_cost_and_risk_controls_are_monotonic() -> None:
    series = _synthetic_series()
    cheap = simulate_symbol("TEST", series, Phase412Config(name="cheap"))
    dear = simulate_symbol(
        "TEST", series, Phase412Config(name="dear", taker_fee_bps=50, slippage_bps=100)
    )
    assert cheap is not None and dear is not None
    assert dear.metrics["fees"] > cheap.metrics["fees"]


# ---------------------------------------------------------------------------
# Security boundary
# ---------------------------------------------------------------------------


def test_simulator_imports_no_exchange_or_wallet_code() -> None:
    import inspect

    from research.phase_4_1_2 import simulator

    source = inspect.getsource(simulator)
    forbidden = (
        "private_key",
        "privatekey",
        "wallet",
        "sign_",
        "signature",
        "api_secret",
        "ordersubmit",
        "place_order",
    )
    lowered = source.lower()
    for token in forbidden:
        assert token not in lowered, f"forbidden token {token!r} in simulator source"
