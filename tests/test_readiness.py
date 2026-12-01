"""Readiness evaluation tests.

All tests use an in-memory or temporary SQLite store; no network access.
Verifies EMA warm-up eligibility, gap detection, dual-status classification,
and honest reporting of data limitations.
"""

from __future__ import annotations

import pytest

from data import DataStore, utc_now_ms
from data.readiness import (
    EMA_WARMUP_MINIMUMS,
    evaluate_readiness,
)

INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


def make_series(count: int, interval: str, *, start_offset_bars: int = 0) -> list[dict]:
    """Build `count` synthetic candles ascending in time, ending near now.

    Candles are deliberately valid (OHLC relationships hold) so only the
    count/gap logic is under test.
    """
    step = INTERVAL_MS[interval]
    # End 1 bar before now so the series is "fresh"
    end = utc_now_ms() - step
    start = end - step * (count - 1)
    candles = []
    for i in range(count):
        ts = start + step * i
        price = 100.0 + i * 0.5
        candles.append(
            {
                "timestamp": ts,
                "open": price,
                "high": price + 1.0,
                "low": price - 1.0,
                "close": price + 0.25,
                "volume": 1000.0,
            }
        )
    return candles


@pytest.fixture
def store(tmp_path):
    s = DataStore(str(tmp_path / "market.db"))
    s.initialize()
    return s


# ---------------------------------------------------------------- warm-up tiers

def test_warmup_minimums_are_documented():
    """The three EMAs used by Phase 4.1 have explicit minima."""
    assert EMA_WARMUP_MINIMUMS["1d"] == 200
    assert EMA_WARMUP_MINIMUMS["4h"] == 50
    assert EMA_WARMUP_MINIMUMS["1h"] == 20


def test_no_data_is_insufficient_history(store):
    result = evaluate_readiness(store, "BTC", "1d")
    assert result["status"] == "insufficient_history"
    assert result["candle_count"] == 0
    assert result["ema_warmup"] == "not_eligible"
    assert result["earliest_utc"] is None
    assert result["latest_utc"] is None


def test_fewer_than_warmup_is_insufficient_history(store):
    """60 daily candles cannot satisfy the 200-candle EMA 200 warm-up."""
    store.upsert_candles("BTC", "1d", make_series(60, "1d"))
    result = evaluate_readiness(store, "BTC", "1d")
    assert result["status"] == "insufficient_history"
    assert result["candle_count"] == 60
    assert result["ema_warmup"] == "ineligible"
    assert result["warmup_minimum"] == 200


def test_1h_warmup_met_at_20_candles(store):
    """1H needs only 20 candles; 25 is enough for a fresh, clean series."""
    store.upsert_candles("BTC", "1h", make_series(25, "1h"))
    result = evaluate_readiness(store, "BTC", "1h")
    assert result["ema_warmup"] == "eligible"
    assert result["status"] == "fully_ready"


def test_4h_warmup_met_at_50_candles(store):
    store.upsert_candles("BTC", "4h", make_series(55, "4h"))
    result = evaluate_readiness(store, "BTC", "4h")
    assert result["ema_warmup"] == "eligible"
    assert result["status"] == "fully_ready"


def test_1d_warmup_met_at_200_candles(store):
    store.upsert_candles("BTC", "1d", make_series(210, "1d"))
    result = evaluate_readiness(store, "BTC", "1d")
    assert result["ema_warmup"] == "eligible"
    assert result["warmup_minimum"] == 200
    assert result["status"] == "fully_ready"


# ---------------------------------------------------------------- quality states

def test_gap_produces_insufficient_observations(store):
    """A gap in the middle of an otherwise large series is reported, not hidden."""
    candles = make_series(250, "1d")
    # Remove 10 bars from the middle to force a gap (avoids duplicate keys)
    del candles[120:130]
    store.upsert_candles("BTC", "1d", candles)

    result = evaluate_readiness(store, "BTC", "1d")
    assert result["gap_count"] >= 1
    assert result["missing_bars"] >= 10
    # Warm-up still satisfied, but quality is not perfect
    assert result["ema_warmup"] == "eligible"
    assert result["status"] == "insufficient_observations"


def test_exactly_warmup_candles_is_out_of_sample(store):
    """Exactly the warm-up floor leaves nothing to evaluate out-of-sample."""
    store.upsert_candles("BTC", "1d", make_series(200, "1d"))
    result = evaluate_readiness(store, "BTC", "1d")
    assert result["ema_warmup"] == "eligible"
    assert result["status"] == "out_of_sample"
    assert result["test_count"] == 0


def test_duplicates_are_rejected_by_primary_key(store):
    """The upsert primary key prevents duplicate timestamps from being stored."""
    candles = make_series(5, "1h")
    stored = store.upsert_candles("BTC", "1h", candles)
    assert stored == 5
    # Re-ingest the same window: still 5 rows, not 10
    stored_again = store.upsert_candles("BTC", "1h", candles)
    assert stored_again == 5
    assert store.candle_count("BTC", "1h") == 5


def test_invalid_candle_is_rejected(store):
    """OHLC-impossible candles are rejected, never silently repaired."""
    bad = {
        "timestamp": utc_now_ms(),
        "open": 100.0,
        "high": 90.0,  # high below open/close: impossible
        "low": 85.0,
        "close": 95.0,
        "volume": 10.0,
    }
    stored = store.upsert_candles("BTC", "1h", [bad])
    assert stored == 0
    assert store.candle_count("BTC", "1h") == 0


# ---------------------------------------------------------------- thresholds

def test_5000_candle_target_reported_against_7200_goal(store):
    """A 1H series of the API-max 5000 bars is below the 7200 research target.

    This documents the research-target vs API-capability gap honestly.
    """
    store.upsert_candles("BTC", "1h", make_series(5000, "1h"))
    result = evaluate_readiness(store, "BTC", "1h")
    assert result["candle_count"] == 5000
    # 5000 > EMA 20 warm-up, so it is research-ready by the strategy's rule
    assert result["status"] == "fully_ready"
    # But the expansion spec target of 7200 cannot be met from this endpoint
    assert result["candle_count"] < 7200


def test_readiness_includes_train_valid_test_split(store):
    """A fully-ready series gets a chronological train/valid/test breakdown."""
    store.upsert_candles("BTC", "1d", make_series(1000, "1d"))
    result = evaluate_readiness(store, "BTC", "1d")
    assert result["status"] == "fully_ready"
    # train_count starts at the warm-up boundary and grows
    assert result["train_count"] >= 200
    assert result["train_count"] <= 1000
    assert result["train_count"] + result["test_count"] <= 1000


def test_readiness_reflects_provenance(store):
    """When a universe snapshot exists, readiness carries it for auditability."""
    store.save_universe_snapshot(
        {
            "snapshot_id": "test-snapshot-001",
            "generated_at_ms": utc_now_ms(),
            "generated_at_utc": "2026-11-30T00:00:00Z",
            "selected_symbols": ["BTC", "ETH"],
        }
    )
    result = evaluate_readiness(store, "BTC", "1h")
    assert result["provenance"] is not None
    assert result["provenance"]["snapshot_id"] == "test-snapshot-001"
    assert "BTC" in result["provenance"]["symbols"]
