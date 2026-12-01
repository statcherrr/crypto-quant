"""Shared test fixtures.

All exchange interaction is mocked: no test touches the network, needs a
wallet, or requires credentials.
"""

from __future__ import annotations

import json
import os
import sys

import httpx
import pytest

# Make the flat project layout importable regardless of pytest rootdir logic.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from connectors.hyperliquid import HyperliquidPublicClient  # noqa: E402

# ---------------------------------------------------------------- payloads


def make_context(
    *,
    volume_24h: str = "100000000",
    open_interest: str = "5000",
    mark_px: str = "100",
    mid_px: str = "100.05",
    prev_day_px: str = "99.5",
    funding: str = "0.0001",
) -> dict:
    """Build one asset context in the documented exchange shape."""
    return {
        "funding": funding,
        "openInterest": open_interest,
        "prevDayPx": prev_day_px,
        "dayNtlVlm": volume_24h,
        "premium": "0.0001",
        "oraclePx": mark_px,
        "markPx": mark_px,
        "midPx": mid_px,
        "impactPxs": ["99.9", "100.1"],
        "dayBaseVlm": "1000",
    }


def make_meta_and_ctxs(markets: list[dict]) -> list:
    """Build the raw two-element ``[meta, ctxs]`` response."""
    universe = [
        {
            "name": m["name"],
            "szDecimals": m.get("szDecimals", 4),
            "maxLeverage": m.get("maxLeverage", 50),
        }
        for m in markets
    ]
    ctxs = [m.get("context", make_context()) for m in markets]
    return [{"universe": universe, "marginTables": []}, ctxs]


def make_markets_payload(markets: list[dict]) -> dict:
    """Build the connector's normalized ``metaAndAssetCtxs`` structure."""
    raw = make_meta_and_ctxs(markets)
    meta, ctxs = raw
    by_name = {}
    for index, market in enumerate(meta["universe"]):
        entry = dict(market)
        entry["context"] = ctxs[index]
        by_name[market["name"]] = entry
    return {
        "universe": meta["universe"],
        "contexts": list(ctxs),
        "by_name": by_name,
        "retrieved_at": 1_700_000_000_000,
        "raw": raw,
    }


def make_candles(count: int, start_ms: int = 1_700_000_000_000, interval_ms: int = 3_600_000):
    """Build ``count`` valid candles in documented dict form."""
    out = []
    for i in range(count):
        base = 100 + i
        out.append(
            {
                "t": start_ms + i * interval_ms,
                "T": start_ms + (i + 1) * interval_ms - 1,
                "s": "BTC",
                "i": "1h",
                "o": str(base),
                "h": str(base + 2),
                "l": str(base - 2),
                "c": str(base + 1),
                "v": "10.5",
                "n": 42,
            }
        )
    return out


def make_book(best_bid: float = 99.99, best_ask: float = 100.01) -> dict:
    """Build an ``l2Book`` response with a controllable spread."""
    return {
        "coin": "BTC",
        "time": 1_700_000_000_000,
        "levels": [
            [{"px": str(best_bid), "sz": "1.0", "n": 3}],
            [{"px": str(best_ask), "sz": "1.0", "n": 2}],
        ],
    }


# ---------------------------------------------------------------- clients


@pytest.fixture
def mocked_client():
    """Factory that builds a client backed by an httpx MockTransport.

    ``responses`` maps request-type -> (status_code, payload). Returned client
    records every request body so tests can assert on what was sent.
    """

    def _build(responses, *, max_retries: int = 2, calls: list | None = None):
        recorded = calls if calls is not None else []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content or b"{}")
            recorded.append({"url": str(request.url), "body": body})
            body_type = body.get("type")
            spec = responses.get(body_type, (404, {"error": "not mocked"}))
            if isinstance(spec, list):  # scripted sequence of responses
                status, payload = spec.pop(0) if len(spec) > 1 else spec[0]
            else:
                status, payload = spec
            return httpx.Response(status, json=payload)

        transport = httpx.MockTransport(handler)
        client = HyperliquidPublicClient(
            http_client=httpx.Client(transport=transport),
            max_retries=max_retries,
            backoff_base=0.0,
            max_backoff=0.0,
        )
        client._recorded = recorded  # type: ignore[attr-defined]
        return client

    return _build


@pytest.fixture
def btc_context():
    """A single BTC asset context."""
    return make_context()


@pytest.fixture
def sample_universe():
    """A small, realistic mixed-liquidity market set."""
    return make_markets_payload(
        [
            {
                "name": "BTC",
                "context": make_context(
                    volume_24h="5000000000", open_interest="90000", mark_px="80000",
                    mid_px="80005", prev_day_px="79500",
                ),
            },
            {
                "name": "ETH",
                "context": make_context(
                    volume_24h="2500000000", open_interest="400000", mark_px="3000",
                    mid_px="3000.5", prev_day_px="2980",
                ),
            },
            {
                "name": "SOL",
                "context": make_context(
                    volume_24h="900000000", open_interest="2000000", mark_px="150",
                    mid_px="150.05", prev_day_px="149",
                ),
            },
            {
                "name": "THINCOIN",
                "context": make_context(
                    volume_24h="120000", open_interest="5000", mark_px="1.2",
                    mid_px="1.2001", prev_day_px="1.19",
                ),
            },
            {
                "name": "SPIKECOIN",
                "context": make_context(
                    volume_24h="900000000", open_interest="20000000", mark_px="10",
                    mid_px="10.001", prev_day_px="9.9",
                ),
            },
        ]
    )
