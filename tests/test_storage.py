"""Storage tests: idempotent upserts, ordering, snapshots, run provenance."""

from __future__ import annotations

import json

import pytest

from data import DataStore, normalize_candles
from tests.conftest import make_candles


@pytest.fixture
def store(tmp_path):
    """A file-backed store in a temp directory."""
    return DataStore(str(tmp_path / "market.db"))


@pytest.fixture
def candles():
    normalized, issues = normalize_candles(make_candles(5), "BTC", "1h")
    assert issues == []
    return normalized


# ---------------------------------------------------------------- candles


def test_upsert_and_load_roundtrip(store, candles):
    assert store.upsert_candles("BTC", "1h", candles) == 5
    loaded = store.load_candles("BTC", "1h")
    assert len(loaded) == 5
    assert [c["timestamp"] for c in loaded] == sorted(c["timestamp"] for c in candles)
    assert loaded[0]["open"] == candles[0]["open"]
    assert loaded[0]["ingested_at_ms"] == candles[0]["ingested_at_ms"]


def test_upsert_is_idempotent(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    store.upsert_candles("BTC", "1h", candles)
    assert store.candle_count("BTC", "1h") == 5


def test_upsert_overwrites_with_newer_exchange_value(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    revised = dict(candles[-1])
    revised["close"] = revised["high"]
    store.upsert_candles("BTC", "1h", [revised])
    loaded = store.load_candles("BTC", "1h")
    assert loaded[-1]["close"] == pytest.approx(revised["close"])
    assert store.candle_count("BTC", "1h") == 5


def test_series_are_isolated_by_symbol_and_interval(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    store.upsert_candles("ETH", "1h", candles)
    store.upsert_candles("BTC", "4h", candles)
    assert store.candle_count("BTC", "1h") == 5
    assert store.candle_count("ETH", "1h") == 5
    assert store.candle_count("BTC", "4h") == 5


def test_symbol_normalization_on_write_and_read(store, candles):
    store.upsert_candles("btc/usdt", "1H", candles)
    assert store.candle_count("BTCUSDT", "1h") == 5


def test_load_respects_limit_returning_latest(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    loaded = store.load_candles("BTC", "1h", limit=2)
    assert len(loaded) == 2
    assert loaded[-1]["timestamp"] == max(c["timestamp"] for c in candles)


def test_load_respects_time_window(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    start = candles[1]["timestamp"]
    end = candles[3]["timestamp"]
    loaded = store.load_candles("BTC", "1h", start_ms=start, end_ms=end)
    assert len(loaded) == 3
    assert loaded[0]["timestamp"] == start


def test_invalid_candles_are_not_stored(store, candles):
    bad = dict(candles[0])
    bad["timestamp"] = candles[0]["timestamp"] + 1
    bad["high"] = 1.0  # below open/close
    assert store.upsert_candles("BTC", "1h", [bad]) == 0
    assert store.candle_count("BTC", "1h") == 0


def test_load_empty_returns_empty_list(store):
    assert store.load_candles("NOPE", "1h") == []


def test_stored_series_reports_ranges(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    series = store.stored_series()
    assert len(series) == 1
    assert series[0]["symbol"] == "BTC"
    assert series[0]["bars"] == 5
    assert series[0]["first_bar_utc"].endswith("Z")


# ---------------------------------------------------------------- snapshots


def _snapshot(snapshot_id="abc123", generated=1_700_000_000_000):
    return {
        "snapshot_id": snapshot_id,
        "generated_at_ms": generated,
        "generated_at_utc": "2023-11-14T22:13:20Z",
        "selected_symbols": ["BTC", "ETH"],
        "selected": [],
        "excluded": [],
    }


def test_save_and_load_snapshot(store):
    store.save_universe_snapshot(_snapshot())
    loaded = store.load_universe_snapshot("abc123")
    assert loaded["selected_symbols"] == ["BTC", "ETH"]


def test_load_latest_snapshot(store):
    store.save_universe_snapshot(_snapshot("older", 1_700_000_000_000))
    store.save_universe_snapshot(_snapshot("newer", 1_700_003_600_000))
    assert store.load_universe_snapshot()["snapshot_id"] == "newer"


def test_missing_snapshot_returns_none(store):
    assert store.load_universe_snapshot("nope") is None
    assert store.load_universe_snapshot() is None


def test_universe_history_preserves_order(store):
    store.save_universe_snapshot(_snapshot("a", 1))
    store.save_universe_snapshot(_snapshot("b", 2))
    history = store.universe_history()
    assert [h["snapshot_id"] for h in history] == ["a", "b"]


# ---------------------------------------------------------------- provenance


def test_ingestion_run_lifecycle(store):
    run_id = store.start_run("/info:candleSnapshot", "BTC", "4h")
    store.finish_run(run_id, requested=500, stored=498, rejected=2, status="ok")
    runs = store.recent_runs()
    assert len(runs) == 1
    run = runs[0]
    assert run["symbol"] == "BTC"
    assert run["interval"] == "4h"
    assert run["stored"] == 498
    assert run["rejected"] == 2
    assert run["status"] == "ok"
    assert run["finished_at_ms"] is not None


def test_summary_is_json_serializable(store, candles):
    store.upsert_candles("BTC", "1h", candles)
    store.save_universe_snapshot(_snapshot())
    summary = store.summary()
    json.dumps(summary)  # must not raise
    assert summary["counts"]["candles"] == 5
    assert summary["counts"]["universe_snapshots"] == 1


def test_in_memory_store_works():
    memory = DataStore(":memory:")
    memory.initialize()
    normalized, _ = normalize_candles(make_candles(2), "BTC", "1h")
    assert memory.upsert_candles("BTC", "1h", normalized) == 2
    assert memory.candle_count("BTC", "1h") == 2


def test_schema_init_is_idempotent(store):
    store.initialize()
    store.initialize()
    assert store.summary()["counts"]["candles"] == 0
