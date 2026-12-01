"""Typed model tests: validation, immutability, derived properties."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from models import (
    AssetContext,
    BookLevel,
    Candle,
    DataProvenance,
    Exclusion,
    LiquidityMetrics,
    OrderBook,
    PerpMarket,
    UniverseSnapshot,
)


def make_candle(**overrides) -> dict:
    base = {
        "symbol": "btc",
        "interval": "4h",
        "timestamp": 1_700_000_000_000,
        "open": 100.0,
        "high": 105.0,
        "low": 99.0,
        "close": 104.0,
        "volume": 12.0,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------- candles


def test_candle_normalizes_symbol_case():
    candle = Candle(**make_candle())
    assert candle.symbol == "BTC"
    assert candle.interval == "4h"


def test_candle_high_low_consistency_enforced():
    with pytest.raises(ValidationError, match="high must be >= open and close"):
        Candle(**make_candle(high=101.0))


def test_candle_low_above_body_rejected():
    with pytest.raises(ValidationError, match="low must be <= open and close"):
        Candle(**make_candle(low=103.0))


def test_candle_rejects_non_positive_prices():
    with pytest.raises(ValidationError):
        Candle(**make_candle(open=0.0))


def test_candle_rejects_negative_volume():
    with pytest.raises(ValidationError):
        Candle(**make_candle(volume=-1.0))


def test_candle_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        Candle(**make_candle(surprise="value"))


def test_candle_derived_properties():
    candle = Candle(**make_candle())
    assert candle.is_up is True
    assert candle.range == pytest.approx(6.0)
    assert candle.body_fraction == pytest.approx(4.0 / 6.0)


def test_candle_frozen():
    candle = Candle(**make_candle())
    with pytest.raises(ValidationError):
        candle.close = 1.0


# ---------------------------------------------------------------- order book


def test_order_book_spread_and_mid():
    book = OrderBook(
        coin="BTC",
        bids=[BookLevel(px=99.5, sz=1.0), BookLevel(px=99.0, sz=2.0)],
        asks=[BookLevel(px=100.5, sz=1.0), BookLevel(px=101.0, sz=2.0)],
    )
    assert book.best_bid == 99.5
    assert book.best_ask == 100.5
    assert book.mid == pytest.approx(100.0)
    assert book.spread_ratio == pytest.approx(0.01)


def test_order_book_empty_side_has_no_spread():
    book = OrderBook(coin="BTC", bids=[], asks=[BookLevel(px=100.0, sz=1.0)])
    assert book.best_bid is None
    assert book.mid is None
    assert book.spread_ratio is None


# ---------------------------------------------------------------- market rows


def test_perp_market_keeps_extra_exchange_fields():
    market = PerpMarket(name="BTC", sz_decimals=5, max_leverage=50, onlyIsolated=False)
    assert market.name == "BTC"
    assert market.sz_decimals == 5


def test_asset_context_coerces_exchange_strings():
    ctx = AssetContext(
        openInterest="1000.5", dayNtlVlm="2500000", markPx="80000", midPx="80010"
    )
    assert ctx.open_interest == pytest.approx(1000.5)
    assert ctx.day_notional_volume == pytest.approx(2_500_000.0)


def test_liquidity_metrics_score_bounds():
    with pytest.raises(ValidationError):
        LiquidityMetrics(
            symbol="BTC",
            liquidity_score=1.5,
            volume_24h_usd=1.0,
            open_interest_usd=1.0,
            spread_ratio=0.001,
        )


def test_liquidity_metrics_rejects_negative_spread():
    with pytest.raises(ValidationError):
        LiquidityMetrics(
            symbol="BTC",
            liquidity_score=0.5,
            volume_24h_usd=1.0,
            open_interest_usd=1.0,
            spread_ratio=-0.01,
        )


def test_exclusion_stage_is_constrained():
    with pytest.raises(ValidationError):
        Exclusion(symbol="BTC", stage="not_a_stage", reason="x")


def test_universe_snapshot_round_trip(sample_universe):
    snapshot = UniverseSnapshot(
        snapshot_id="abc123",
        universe_size=10,
        generated_at_ms=1_700_000_000_000,
        generated_at_utc="2023-11-14T22:13:20Z",
        total_markets_discovered=4,
        eligible_after_filters=3,
        candidate_pool_size=3,
        selected=[],
        selected_symbols=[],
        excluded=[Exclusion(symbol="THINCOIN", stage="eligibility", reason="thin")],
        excluded_count=1,
    )
    assert snapshot.excluded[0].symbol == "THINCOIN"
    assert snapshot.schema_version == "1.0"


def test_data_provenance_requires_counts():
    provenance = DataProvenance(
        retrieved_at_ms=1_700_000_000_000,
        interval="4h",
        record_count=500,
    )
    assert provenance.source == "hyperliquid"
    with pytest.raises(ValidationError):
        DataProvenance(retrieved_at_ms=1, interval="4h", record_count=-1)
