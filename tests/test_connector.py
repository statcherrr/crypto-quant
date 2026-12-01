"""Connector tests: parsing, normalization, pagination, retries, allowlist."""

from __future__ import annotations

import pytest

from connectors.hyperliquid import (
    ALLOWED_INFO_TYPES,
    MAX_CANDLES_PER_PAGE,
    HyperliquidError,
    HyperliquidPublicClient,
    HyperliquidRequestError,
    HyperliquidResponseError,
    RateLimiter,
    normalize_interval,
    to_float,
)
from tests.conftest import make_book, make_candles, make_meta_and_ctxs

# ---------------------------------------------------------------- endpoint safety


def test_info_url_is_the_only_endpoint():
    client = HyperliquidPublicClient()
    assert client.info_url.endswith("/info")
    assert "exchange" not in client.info_url
    client.close()


def test_allowlist_contains_only_read_only_types():
    assert ALLOWED_INFO_TYPES == {
        "meta",
        "metaAndAssetCtxs",
        "allMids",
        "l2Book",
        "candleSnapshot",
    }


def test_non_read_only_request_type_is_refused(mocked_client):
    client = mocked_client({})
    with pytest.raises(HyperliquidError, match="non-read-only"):
        client._post({"type": "order", "orders": []})
    with pytest.raises(HyperliquidError, match="non-read-only"):
        client._post({"type": "cancel"})
    assert client._recorded == []


# ---------------------------------------------------------------- parsing


def test_meta_returns_universe(mocked_client):
    payload = make_meta_and_ctxs([{"name": "BTC"}, {"name": "ETH"}])
    client = mocked_client({"meta": (200, payload[0])})
    meta = client.fetch_meta()
    assert [m["name"] for m in meta["universe"]] == ["BTC", "ETH"]


def test_meta_missing_universe_raises(mocked_client):
    client = mocked_client({"meta": (200, {"marginTables": []})})
    with pytest.raises(HyperliquidResponseError, match="universe"):
        client.fetch_meta()


def test_meta_and_asset_ctxs_pairs_by_index(mocked_client):
    raw = make_meta_and_ctxs(
        [
            {"name": "BTC", "context": {"markPx": "80000", "dayNtlVlm": "1000"}},
            {"name": "ETH", "context": {"markPx": "3000", "dayNtlVlm": "2000"}},
        ]
    )
    client = mocked_client({"metaAndAssetCtxs": (200, raw)})
    result = client.fetch_meta_and_asset_ctxs()

    assert result["universe"][0]["name"] == "BTC"
    assert result["by_name"]["ETH"]["context"]["markPx"] == "3000"
    assert result["contexts"][0]["markPx"] == "80000"
    assert result["by_name"]["BTC"]["szDecimals"] == 4


def test_meta_and_asset_ctxs_rejects_wrong_shape(mocked_client):
    client = mocked_client({"metaAndAssetCtxs": (200, {"universe": []})})
    with pytest.raises(HyperliquidResponseError, match="two-element"):
        client.fetch_meta_and_asset_ctxs()


def test_meta_and_asset_ctxs_tolerates_length_mismatch(mocked_client):
    raw = [
        {"universe": [{"name": "BTC", "szDecimals": 5}, {"name": "ETH", "szDecimals": 4}]},
        [{"markPx": "80000"}],
    ]
    client = mocked_client({"metaAndAssetCtxs": (200, raw)})
    result = client.fetch_meta_and_asset_ctxs()
    assert result["by_name"]["ETH"]["context"] == {}


def test_all_mids_parses_strings_and_skips_junk(mocked_client):
    client = mocked_client(
        {"allMids": (200, {"BTC": "80000.5", "ETH": "3000", "BAD": "n/a", "ZERO": "0"})}
    )
    mids = client.fetch_all_mids()
    assert mids == {"BTC": 80000.5, "ETH": 3000.0}


def test_all_mids_rejects_non_object(mocked_client):
    client = mocked_client({"allMids": (200, ["BTC", "80000"])})
    with pytest.raises(HyperliquidResponseError):
        client.fetch_all_mids()


def test_book_derives_spread(mocked_client):
    client = mocked_client({"l2Book": (200, make_book(99.0, 101.0))})
    book = client.fetch_book("BTC")
    assert book["best_bid"] == 99.0
    assert book["best_ask"] == 101.0
    assert book["mid"] == pytest.approx(100.0)
    assert book["spread_ratio"] == pytest.approx(0.02)


def test_empty_book_has_no_spread(mocked_client):
    client = mocked_client({"l2Book": (200, {"coin": "BTC", "levels": [[], []]})})
    book = client.fetch_book("BTC")
    assert book["spread_ratio"] is None
    assert book["mid"] == 0.0


def test_book_missing_levels_raises(mocked_client):
    client = mocked_client({"l2Book": (200, {"coin": "BTC"})})
    with pytest.raises(HyperliquidResponseError):
        client.fetch_book("BTC")


# ---------------------------------------------------------------- candles


def test_candles_parse_documented_dict_form(mocked_client):
    client = mocked_client({"candleSnapshot": (200, make_candles(3))})
    candles = client.fetch_candles("BTC", "1h", limit=3)
    assert len(candles) == 3
    first = candles[0]
    assert first["open"] == 100.0
    assert first["high"] == 102.0
    assert first["low"] == 98.0
    assert first["close"] == 101.0
    assert first["volume"] == 10.5
    assert first["trades"] == 42
    assert first["symbol"] == "BTC"
    assert first["interval"] == "1h"


def test_candles_parse_positional_form(mocked_client):
    rows = [[1_700_000_000_000, "1", "2", "0.5", "1.5", "100"]]
    client = mocked_client({"candleSnapshot": (200, rows)})
    candles = client.fetch_candles("ETH", "4h", limit=1)
    assert candles[0]["close"] == 1.5
    assert candles[0]["low"] == 0.5


def test_candles_sorted_ascending_and_capped(mocked_client):
    client = mocked_client({"candleSnapshot": (200, list(reversed(make_candles(5))))})
    candles = client.fetch_candles("BTC", "1h", limit=3)
    assert len(candles) == 3
    timestamps = [c["timestamp"] for c in candles]
    assert timestamps == sorted(timestamps)


def test_short_page_stops_pagination(mocked_client):
    client = mocked_client({"candleSnapshot": (200, make_candles(2))})
    calls = len(client._recorded)
    client.fetch_candles("BTC", "1h", limit=100)
    assert len(client._recorded) == calls + 1


def test_full_page_advances_the_cursor(mocked_client):
    import time

    now_ms = int(time.time() * 1000)
    page = make_candles(
        MAX_CANDLES_PER_PAGE, start_ms=now_ms - MAX_CANDLES_PER_PAGE * 3_600_000
    )
    client = mocked_client({"candleSnapshot": (200, page)})
    client.fetch_candles("BTC", "1h", limit=MAX_CANDLES_PER_PAGE * 2)

    # The first page was full, so a second window was requested from the bar
    # after the newest one seen. The mock replays the same page, so the client
    # then detects no forward progress and stops instead of looping.
    assert len(client._recorded) == 2
    first_start = client._recorded[0]["body"]["req"]["startTime"]
    second_start = client._recorded[1]["body"]["req"]["startTime"]
    assert second_start > first_start


def test_candle_request_body_shape(mocked_client):
    client = mocked_client({"candleSnapshot": (200, make_candles(1))})
    client.fetch_candles("BTC", "4h", limit=1, start_time=1_600_000_000_000)
    body = client._recorded[0]["body"]
    assert body["type"] == "candleSnapshot"
    assert body["req"]["coin"] == "BTC"
    assert body["req"]["interval"] == "4h"
    assert body["req"]["startTime"] == 1_600_000_000_000
    assert body["req"]["endTime"] >= body["req"]["startTime"]


def test_candle_non_list_response_raises(mocked_client):
    client = mocked_client({"candleSnapshot": (200, {"candles": []})})
    with pytest.raises(HyperliquidResponseError):
        client.fetch_candles("BTC", "1h", limit=5)


def test_invalid_interval_rejected(mocked_client):
    client = mocked_client({})
    with pytest.raises(ValueError, match="unsupported interval"):
        client.fetch_candles("BTC", "7h")


def test_start_after_end_rejected(mocked_client):
    client = mocked_client({})
    with pytest.raises(ValueError, match="start_time"):
        client.fetch_candles("BTC", "1h", start_time=2_000, end_time=1_000)


# ---------------------------------------------------------------- retries


def test_retries_on_server_error_then_succeeds(mocked_client):
    client = mocked_client(
        {"allMids": [(500, {"error": "boom"}), (200, {"BTC": "100"})]}, max_retries=2
    )
    mids = client.fetch_all_mids()
    assert mids == {"BTC": 100.0}
    assert len(client._recorded) == 2
    assert client.stats["retries"] == 1


def test_retries_on_rate_limit(mocked_client):
    client = mocked_client(
        {"allMids": [(429, {"error": "slow down"}), (200, {"BTC": "101"})]},
        max_retries=1,
    )
    assert client.fetch_all_mids() == {"BTC": 101.0}
    assert client.stats["retries"] == 1


def test_gives_up_after_max_retries(mocked_client):
    client = mocked_client(
        {"allMids": [(503, {"error": "down"})]}, max_retries=2
    )
    with pytest.raises(HyperliquidRequestError, match="after 3 attempts"):
        client.fetch_all_mids()
    assert len(client._recorded) == 3


def test_client_error_is_not_retried(mocked_client):
    client = mocked_client({"allMids": (400, {"error": "bad request"})})
    with pytest.raises(HyperliquidResponseError, match="HTTP 400"):
        client.fetch_all_mids()
    assert len(client._recorded) == 1
    assert client.stats["retries"] == 0


def test_network_error_is_wrapped_and_retried():
    import httpx

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("no route to host", request=request)

    client = HyperliquidPublicClient(
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=1,
        backoff_base=0.0,
        max_backoff=0.0,
    )
    with pytest.raises(HyperliquidRequestError, match="transport error"):
        client.fetch_all_mids()
    assert calls["n"] == 2


def test_invalid_json_raises_response_error():
    import httpx

    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"<html>oops</html>")
    )
    client = HyperliquidPublicClient(
        http_client=httpx.Client(transport=transport), max_retries=0
    )
    with pytest.raises(HyperliquidResponseError, match="not valid JSON"):
        client.fetch_all_mids()


# ---------------------------------------------------------------- helpers


def test_rate_limiter_enforces_budget():
    limiter = RateLimiter(weight_per_minute=10, window_seconds=0.01)
    limiter.acquire(10)
    assert limiter.used == 10
    limiter.acquire(10)  # triggers a roll, not an exception
    assert limiter.used == 10


def test_rate_limiter_rejects_oversized_request():
    limiter = RateLimiter(weight_per_minute=5)
    from connectors.hyperliquid import HyperliquidRateLimitError

    with pytest.raises(HyperliquidRateLimitError):
        limiter.acquire(6)


def test_normalize_interval_variants():
    assert normalize_interval("4H") == "4h"
    assert normalize_interval("1D") == "1d"
    assert normalize_interval("60min") == "1h"
    assert normalize_interval(" 15M ") == "15m"


def test_to_float_handles_exchange_strings():
    assert to_float("1.25") == 1.25
    assert to_float(None) == 0.0
    assert to_float("") == 0.0
    assert to_float("abc") == 0.0
    assert to_float("abc", default=-1.0) == -1.0


def test_health_check_false_on_failure(mocked_client):
    client = mocked_client({"allMids": (500, {"error": "down"})}, max_retries=0)
    assert client.health_check() is False
