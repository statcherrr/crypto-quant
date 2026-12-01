"""Ingestion service tests using a fake, strictly read-only client."""

from __future__ import annotations

import pytest

from data import DataStore
from data.ingest import IngestionService, daily_notional_baseline
from tests.conftest import make_book, make_candles, make_context, make_markets_payload
from universe import SelectorConfig, SnapshotStore, UniverseSelector


class FakeClient:
    """Read-only market data client stub. Has no order methods by design."""

    info_url = "https://api.hyperliquid.xyz/info"

    def __init__(self, payload, candles=None, books=None, fail_books=()):
        self.payload = payload
        self.candles = candles or make_candles(5, interval_ms=86_400_000)
        self.books = books or {}
        self.fail_books = set(fail_books)
        self.calls = []

    def fetch_meta_and_asset_ctxs(self):
        self.calls.append("metaAndAssetCtxs")
        return self.payload

    def fetch_all_mids(self):
        self.calls.append("allMids")
        return {
            name: float(entry["context"].get("midPx") or 0)
            for name, entry in self.payload["by_name"].items()
        }

    def fetch_book(self, coin):
        self.calls.append(f"l2Book:{coin}")
        if coin in self.fail_books:
            raise RuntimeError(f"book unavailable for {coin}")
        return self.books.get(coin, make_book(9.99, 10.01))

    def fetch_candles(self, coin, interval, **kwargs):
        self.calls.append(f"candles:{coin}:{interval}")
        return self.candles


@pytest.fixture
def payload():
    return make_markets_payload(
        [
            {"name": "BTC", "context": make_context(volume_24h="2000000000", open_interest="100000", mark_px="80000", mid_px="80005")},
            {"name": "ETH", "context": make_context(volume_24h="900000000", open_interest="400000", mark_px="3000", mid_px="3000.5")},
        ]
    )


@pytest.fixture
def service(payload, tmp_path):
    store = DataStore(str(tmp_path / "market.db"))
    store.initialize()
    selector = UniverseSelector(SelectorConfig(size=2))
    client = FakeClient(payload)
    return IngestionService(
        client, store, selector, SnapshotStore(str(tmp_path / "snaps"))
    ), client, store


# ---------------------------------------------------------------- baselines


def test_daily_notional_baseline_is_median():
    candles = [
        {"close": 10.0, "volume": 1.0},
        {"close": 10.0, "volume": 2.0},
        {"close": 10.0, "volume": 100.0},
    ]
    assert daily_notional_baseline(candles, lookback_days=3) == pytest.approx(20.0)


def test_daily_notional_baseline_needs_history():
    assert daily_notional_baseline([{"close": 10.0, "volume": 1.0}], 3) is None
    assert daily_notional_baseline([], 3) is None


# ---------------------------------------------------------------- universe


def test_refresh_universe_produces_snapshot(service):
    svc, client, store = service
    snapshot = svc.refresh_universe()
    assert snapshot["selected_symbols"] == ["BTC", "ETH"]
    assert snapshot["provenance"]["books_sampled"] == 2
    # Persisted both as a JSON snapshot and a DB row.
    assert store.load_universe_snapshot(snapshot["snapshot_id"]) is not None
    assert store.universe_history()[0]["symbols"] == ["BTC", "ETH"]


def test_refresh_universe_survives_book_failure(payload, tmp_path):
    store = DataStore(str(tmp_path / "m.db"))
    client = FakeClient(payload, fail_books={"ETH"})
    svc = IngestionService(
        client,
        store,
        UniverseSelector(SelectorConfig(size=2, require_order_book=True)),
        SnapshotStore(str(tmp_path / "s")),
    )
    snapshot = svc.refresh_universe(with_volume_baselines=False)
    assert snapshot["selected_symbols"] == ["BTC"]
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert "no order book snapshot" in excluded["ETH"]["reason"]


def test_refresh_universe_can_skip_persistence(service):
    svc, _, store = service
    svc.refresh_universe(persist=False)
    assert store.universe_history() == []


def test_baselines_are_computed_and_discount_spikes(service):
    svc, client, _ = service
    snapshot = svc.refresh_universe(with_volume_baselines=True)
    assert snapshot["provenance"]["baselines_available"] == 2
    # The fake daily candles imply a tiny baseline next to 24h notional volume,
    # so every selected market is flagged as a volume spike.
    assert snapshot["selected"]
    assert all(row["volume_spike_discounted"] for row in snapshot["selected"])
    assert all(
        row["volume_used_for_score_usd"] < row["volume_24h_usd"]
        for row in snapshot["selected"]
    )


def test_no_baselines_means_no_spike_discount(service):
    svc, client, _ = service
    snapshot = svc.refresh_universe(with_volume_baselines=False)
    assert snapshot["provenance"]["baselines_available"] == 0
    assert all(not row["volume_spike_discounted"] for row in snapshot["selected"])
    assert all(
        row["volume_used_for_score_usd"] == row["volume_24h_usd"]
        for row in snapshot["selected"]
    )


# ---------------------------------------------------------------- candles


def test_ingest_candles_stores_and_reports(service):
    svc, _, store = service
    report = svc.ingest_candles("btc", "1d", limit=5)
    assert report["stored"] == 5
    assert report["rejected"] == 0
    assert store.candle_count("BTC", "1d") == 5
    assert report["last_bar_utc"].endswith("Z")


def test_ingest_candles_records_provenance(service):
    svc, _, store = service
    svc.ingest_candles("BTC", "1d", limit=5)
    runs = store.recent_runs()
    assert runs[0]["status"] == "ok"
    assert runs[0]["requested"] == 5
    assert runs[0]["stored"] == 5


def test_ingest_candles_reports_rejections(payload, tmp_path):
    store = DataStore(str(tmp_path / "m.db"))
    bad_candles = make_candles(2, interval_ms=86_400_000)
    bad_candles.append({"t": 1_700_000_000_000, "o": "1", "h": "0.5", "l": "2", "c": "1", "v": "1"})
    client = FakeClient(payload, candles=bad_candles)
    svc = IngestionService(client, store)
    report = svc.ingest_candles("BTC", "1d")
    assert report["stored"] == 2
    assert report["rejected"] == 1
    assert report["reject_reasons"]


def test_ingest_candles_marks_failed_run(payload, tmp_path):
    store = DataStore(str(tmp_path / "m.db"))

    class BrokenClient(FakeClient):
        def fetch_candles(self, coin, interval, **kwargs):
            raise RuntimeError("exchange exploded")

    svc = IngestionService(BrokenClient(payload), store)
    with pytest.raises(RuntimeError):
        svc.ingest_candles("BTC", "1h")
    run = store.recent_runs()[0]
    assert run["status"] == "error"
    assert "exchange exploded" in run["detail"]


def test_ingest_many_isolates_failures(payload, tmp_path):
    store = DataStore(str(tmp_path / "m.db"))

    class FlakyClient(FakeClient):
        def fetch_candles(self, coin, interval, **kwargs):
            if coin == "ETH":
                raise RuntimeError("nope")
            return make_candles(2, interval_ms=3_600_000)

    svc = IngestionService(FlakyClient(payload), store)
    reports = svc.ingest_many(["BTC", "ETH"], "1h")
    assert reports[0]["stored"] == 2
    assert "error" in reports[1]


def test_ingest_universe_timeframes(service):
    svc, client, store = service
    reports = svc.ingest_universe_timeframes(["1h", "4h"], limit=5)
    assert len(reports) == 4  # 2 symbols x 2 timeframes
    assert store.candle_count("BTC", "1h") == 5
    assert store.candle_count("ETH", "4h") == 5
