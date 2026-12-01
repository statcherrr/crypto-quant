"""Backfill / incremental acquisition tests.

Verifies the Phase 4.2 backfill contract without touching the network:
- incremental coverage detection (no repeated downloads)
- configurable start/end window propagation
- idempotent re-ingestion (duplicate prevention)
- resumption after a partial/interrupted acquisition
"""

from __future__ import annotations

import time

import pytest

from cli import _parse_time, _series_covers
from data import INTERVAL_MS, DataStore, normalize_candles
from data.ingest import IngestionService
from tests.conftest import make_candles


def norm(raw, symbol="BTC", interval="1h"):
    """Normalize a raw exchange candle page into store-shaped dicts."""
    candles, _issues = normalize_candles(raw, symbol, interval)
    return candles


class RecordingClient:
    """Read-only stub that records candle requests and returns a page."""

    info_url = "https://api.hyperliquid.xyz/info"

    def __init__(self, candles):
        self.candles = candles
        self.requests = []

    def fetch_candles(self, coin, interval, *, start_time=None, end_time=None, limit=500):
        self.requests.append(
            {
                "coin": coin,
                "interval": interval,
                "start_time": start_time,
                "end_time": end_time,
                "limit": limit,
            }
        )
        return self.candles


@pytest.fixture
def store(tmp_path):
    s = DataStore(str(tmp_path / "market.db"))
    s.initialize()
    return s


# ---------------------------------------------------------------- time parsing

def test_parse_time_accepts_epoch_ms():
    assert _parse_time("1700000000000") == 1_700_000_000_000
    assert _parse_time(None) is None
    assert _parse_time("") is None


def test_parse_time_accepts_iso_dates():
    # 2024-01-01T00:00:00Z == 1704067200000
    assert _parse_time("2024-01-01") == 1_704_067_200_000
    assert _parse_time("2024-01-01T00:00:00Z") == 1_704_067_200_000


# ---------------------------------------------------------------- coverage

def test_series_covers_true_when_window_held(store):
    now = int(time.time() * 1000)
    step = INTERVAL_MS["1h"]
    candles = norm(make_candles(10, interval_ms=step, start_ms=now - step * 10), "BTC", "1h")
    store.upsert_candles("BTC", "1h", candles)

    # Window fully inside stored span
    assert _series_covers(store, "BTC", "1h", now - step * 5, now)


def test_series_covers_false_when_window_extends_before_data(store):
    now = int(time.time() * 1000)
    step = INTERVAL_MS["1h"]
    candles = norm(make_candles(10, interval_ms=step, start_ms=now - step * 10), "BTC", "1h")
    store.upsert_candles("BTC", "1h", candles)

    # Requesting 100 bars back, but only 10 are stored
    assert not _series_covers(store, "BTC", "1h", now - step * 100, now)


def test_series_covers_false_when_empty(store):
    assert not _series_covers(store, "BTC", "1h", 0, 1)


def test_store_oldest_newest_helpers(store):
    now = int(time.time() * 1000)
    step = INTERVAL_MS["4h"]
    candles = norm(make_candles(3, interval_ms=step, start_ms=now - step * 3), "ETH", "4h")
    store.upsert_candles("ETH", "4h", candles)

    assert store.oldest_timestamp("ETH", "4h") == candles[0]["timestamp"]
    assert store.newest_timestamp("ETH", "4h") == candles[-1]["timestamp"]
    assert store.oldest_timestamp("ETH", "1d") is None


# ---------------------------------------------------------------- idempotency

def test_repeated_backfill_is_idempotent(store):
    """Re-ingesting an identical window must not grow the row count."""
    client = RecordingClient(make_candles(8, interval_ms=INTERVAL_MS["1d"]))
    svc = IngestionService(client, store)

    first = svc.ingest_candles("BTC", "1d", limit=8)
    count_after_first = store.candle_count("BTC", "1d")
    second = svc.ingest_candles("BTC", "1d", limit=8)

    assert first["stored"] == 8
    assert second["stored"] == 8  # rows written (replace), not count added
    assert store.candle_count("BTC", "1d") == count_after_first == 8


# ---------------------------------------------------------------- windows

def test_start_time_is_forwarded_to_client(store):
    client = RecordingClient(make_candles(2, interval_ms=INTERVAL_MS["1d"]))
    svc = IngestionService(client, store)
    svc.ingest_candles("BTC", "1d", limit=2, start_time_ms=1_600_000_000_000)
    assert client.requests[0]["start_time"] == 1_600_000_000_000
    assert client.requests[0]["limit"] == 2


# ---------------------------------------------------------------- resumption

def test_resumption_after_partial_acquisition(store):
    """A first page stored successfully; a later run fills the rest.

    Simulates an interrupted backfill: the store holds an older window, a
    subsequent run writes a newer window, and the union is gap-free.
    """
    step = INTERVAL_MS["1d"]
    base = 1_700_000_000_000 // step * step

    older = norm(make_candles(3, interval_ms=step, start_ms=base), "BTC", "1d")
    newer = norm(make_candles(3, interval_ms=step, start_ms=base + step * 3), "BTC", "1d")

    store.upsert_candles("BTC", "1d", older)
    assert store.candle_count("BTC", "1d") == 3

    store.upsert_candles("BTC", "1d", newer)
    assert store.candle_count("BTC", "1d") == 6

    loaded = store.load_candles("BTC", "1d")
    timestamps = [c["timestamp"] for c in loaded]
    assert timestamps == sorted(timestamps)
    steps = {
        b["timestamp"] - a["timestamp"]
        for a, b in zip(loaded, loaded[1:], strict=False)
    }
    assert steps == {step}  # contiguous, no gap introduced by resumption
