"""Universe selection tests: scoring, eligibility, exclusions, auditability."""

from __future__ import annotations

import json

import pytest

from tests.conftest import make_context, make_markets_payload
from universe import (
    SelectorConfig,
    SnapshotStore,
    UniverseSelector,
    composite_score,
    liquidity_score,
    normalize_components,
    render_audit_report,
)

FIXED_TS = 1_700_000_000_000


def books_for(payload, spread: float = 0.0005):
    """Build book snapshots for every market in a payload."""
    books = {}
    for name in payload["by_name"]:
        books[name] = {"spread_ratio": spread, "best_bid": 99.0, "best_ask": 99.0 * (1 + spread)}
    return books


def mids_for(payload):
    return {
        name: float(entry["context"].get("midPx", 0) or 0)
        for name, entry in payload["by_name"].items()
    }


# ---------------------------------------------------------------- components


def test_components_are_bounded():
    config = SelectorConfig()
    components = normalize_components(10**12, 10**12, 0.0, config)
    for value in components.values():
        assert 0.0 <= value <= 1.0


def test_spread_component_rewards_tighter_books():
    config = SelectorConfig(max_spread_ratio=0.01)
    tight = normalize_components(10**9, 10**8, 0.0, config)["spread"]
    mid = normalize_components(10**9, 10**8, 0.005, config)["spread"]
    wide = normalize_components(10**9, 10**8, 0.01, config)["spread"]
    assert tight == pytest.approx(1.0)
    assert tight > mid > wide
    assert wide == pytest.approx(0.0)


def test_volume_component_is_monotonic():
    config = SelectorConfig()
    low = normalize_components(10**6, 0, 0.0, config)["volume"]
    high = normalize_components(10**8, 0, 0.0, config)["volume"]
    assert high > low


def test_liquidity_score_prefers_liquid_markets():
    config = SelectorConfig()
    deep = liquidity_score(5_000_000_000, 500_000_000, 0.0002, config)
    thin = liquidity_score(6_000_000, 1_500_000, 0.009, config)
    assert deep > thin


def test_composite_score_uses_weights():
    weights = {"volume": 0.5, "open_interest": 0.5, "spread": 0.0}
    assert composite_score({"volume": 1.0, "open_interest": 0.0, "spread": 1.0}, weights) == pytest.approx(0.5)


# ---------------------------------------------------------------- selection


def test_selects_top_n_by_score():
    payload = make_markets_payload(
        [
            {"name": "AAA", "context": make_context(volume_24h="5000000000", open_interest="100000", mark_px="100", mid_px="100.01")},
            {"name": "BBB", "context": make_context(volume_24h="900000000", open_interest="50000", mark_px="50", mid_px="50.01")},
            {"name": "CCC", "context": make_context(volume_24h="50000000", open_interest="30000", mark_px="10", mid_px="10.01")},
        ]
    )
    selector = UniverseSelector(SelectorConfig(size=2))
    snapshot = selector.evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    assert len(snapshot["selected"]) == 2
    assert snapshot["selected"][0]["symbol"] == "AAA"
    assert snapshot["selected"][0]["rank"] == 1
    scores = [row["liquidity_score"] for row in snapshot["selected"]]
    assert scores == sorted(scores, reverse=True)


def test_nothing_is_hardcoded():
    """A market called BTC must win or lose purely on its numbers."""
    payload = make_markets_payload(
        [
            {"name": "BTC", "context": make_context(volume_24h="200000", open_interest="100", mark_px="80000", mid_px="80001")},
            {"name": "NEWCOIN", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="5", mid_px="5.0001")},
        ]
    )
    selector = UniverseSelector(SelectorConfig(size=1))
    snapshot = selector.evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    assert snapshot["selected_symbols"] == ["NEWCOIN"]
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert "BTC" in excluded
    assert "volume" in excluded["BTC"]["reason"]


def test_low_volume_market_excluded_with_reason():
    payload = make_markets_payload(
        [
            {"name": "LIQUID", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="10", mid_px="10.001")},
            {"name": "THIN", "context": make_context(volume_24h="120000", open_interest="1000000", mark_px="10", mid_px="10.001")},
        ]
    )
    snapshot = UniverseSelector(SelectorConfig(size=10, min_volume_24h_usd=5_000_000)).evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert "THIN" in excluded
    assert excluded["THIN"]["stage"] == "eligibility"
    assert "24h volume" in excluded["THIN"]["reason"]
    assert snapshot["selected_symbols"] == ["LIQUID"]


def test_low_open_interest_excluded():
    payload = make_markets_payload(
        [{"name": "LOWOI", "context": make_context(volume_24h="900000000", open_interest="10", mark_px="1", mid_px="1.0001")}]
    )
    snapshot = UniverseSelector(SelectorConfig(min_open_interest_usd=1_000_000)).evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert "open interest" in excluded["LOWOI"]["reason"]


def test_wide_spread_excluded():
    payload = make_markets_payload(
        [{"name": "WIDE", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="10", mid_px="10.001")}]
    )
    snapshot = UniverseSelector(SelectorConfig(max_spread_ratio=0.01)).evaluate(
        payload,
        mids_for(payload),
        books=books_for(payload, spread=0.02),
        generated_at_ms=FIXED_TS,
    )
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert excluded["WIDE"]["stage"] == "spread"
    assert "spread" in excluded["WIDE"]["reason"]
    assert snapshot["selected"] == []


def test_missing_book_excluded_when_required():
    payload = make_markets_payload(
        [{"name": "NOBOOK", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="10", mid_px="10.001")}]
    )
    snapshot = UniverseSelector(SelectorConfig(require_order_book=True)).evaluate(
        payload, mids_for(payload), books={}, generated_at_ms=FIXED_TS
    )
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert "no order book snapshot" in excluded["NOBOOK"]["reason"]


def test_missing_book_uses_mark_mid_proxy_when_allowed():
    payload = make_markets_payload(
        [{"name": "PROXY", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="100", mid_px="100.2")}]
    )
    snapshot = UniverseSelector(
        SelectorConfig(require_order_book=False, max_spread_ratio=0.01)
    ).evaluate(payload, mids_for(payload), books={}, generated_at_ms=FIXED_TS)
    assert snapshot["selected_symbols"] == ["PROXY"]
    assert snapshot["selected"][0]["spread_source"].startswith("proxy")


def test_missing_context_fields_excluded_at_eligibility():
    payload = make_markets_payload([{"name": "BROKEN", "context": {"markPx": "10"}}])
    snapshot = UniverseSelector().evaluate(
        payload, {"BROKEN": 10.0}, books=books_for(payload), generated_at_ms=FIXED_TS
    )
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert excluded["BROKEN"]["stage"] == "eligibility"
    assert "dayNtlVlm" in excluded["BROKEN"]["reason"]
    assert "openInterest" in excluded["BROKEN"]["reason"]


def test_mark_price_divergence_excluded_as_data_quality():
    payload = make_markets_payload(
        [{"name": "CORRUPT", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="10", mid_px="25")}]
    )
    snapshot = UniverseSelector(SelectorConfig(mark_price_tolerance=0.25)).evaluate(
        payload, {"CORRUPT": 25.0}, books=books_for(payload), generated_at_ms=FIXED_TS
    )
    excluded = {item["symbol"]: item for item in snapshot["excluded"]}
    assert excluded["CORRUPT"]["stage"] == "data_quality"


def test_non_numeric_volume_excluded():
    payload = make_markets_payload(
        [{"name": "JUNK", "context": {"markPx": "10", "dayNtlVlm": "n/a", "openInterest": "5"}}]
    )
    snapshot = UniverseSelector().evaluate(
        payload, {"JUNK": 10.0}, books=books_for(payload), generated_at_ms=FIXED_TS
    )
    assert snapshot["selected"] == []
    assert snapshot["excluded"][0]["stage"] == "eligibility"


def test_candidate_pool_cap_is_auditable():
    markets = [
        {
            "name": f"M{i:02d}",
            "context": make_context(
                volume_24h=str(10_000_000 * (i + 1)),
                open_interest=str(1_000_000),
                mark_px="10",
                mid_px="10.001",
            ),
        }
        for i in range(8)
    ]
    payload = make_markets_payload(markets)
    selector = UniverseSelector(SelectorConfig(size=2, candidate_pool=3))
    snapshot = selector.evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    assert len(snapshot["selected"]) == 2
    pool_exclusions = [e for e in snapshot["excluded"] if e["stage"] == "candidate_pool"]
    assert len(pool_exclusions) == 5
    assert all("candidate pool cap" in e["reason"] for e in pool_exclusions)


def test_ranking_exclusions_record_position():
    payload = make_markets_payload(
        [
            {"name": f"R{i}", "context": make_context(volume_24h=str(10**9 - i * 10**6), open_interest="1000000", mark_px="10", mid_px="10.001")}
            for i in range(4)
        ]
    )
    snapshot = UniverseSelector(SelectorConfig(size=2)).evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    ranking = [e for e in snapshot["excluded"] if e["stage"] == "ranking"]
    assert len(ranking) == 2
    assert "universe size is 2" in ranking[0]["reason"]


# ---------------------------------------------------------------- spike discount


def test_volume_spike_is_discounted():
    payload = make_markets_payload(
        [{"name": "SPIKE", "context": make_context(volume_24h="2000000000", open_interest="1000000", mark_px="10", mid_px="10.001")}]
    )
    selector = UniverseSelector(SelectorConfig(volume_spike_multiple=3.0))
    with_discount = selector.evaluate(
        payload,
        mids_for(payload),
        books=books_for(payload),
        volume_baselines={"SPIKE": 50_000_000},
        generated_at_ms=FIXED_TS,
    )
    without_discount = selector.evaluate(
        payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS
    )
    spike_row = with_discount["selected"][0]
    assert spike_row["volume_spike_discounted"] is True
    assert spike_row["volume_used_for_score_usd"] == pytest.approx(50_000_000.0)
    assert spike_row["liquidity_score"] < without_discount["selected"][0]["liquidity_score"]


def test_normal_volume_is_not_discounted():
    payload = make_markets_payload(
        [{"name": "STEADY", "context": make_context(volume_24h="100000000", open_interest="1000000", mark_px="10", mid_px="10.001")}]
    )
    snapshot = UniverseSelector(SelectorConfig(volume_spike_multiple=3.0)).evaluate(
        payload,
        mids_for(payload),
        books=books_for(payload),
        volume_baselines={"STEADY": 90_000_000},
        generated_at_ms=FIXED_TS,
    )
    assert snapshot["selected"][0]["volume_spike_discounted"] is False


# ---------------------------------------------------------------- audit trail


def test_snapshot_is_json_serializable_and_complete(sample_universe):
    snapshot = UniverseSelector(SelectorConfig(size=10)).evaluate(
        sample_universe,
        mids_for(sample_universe),
        books=books_for(sample_universe),
        generated_at_ms=FIXED_TS,
    )
    json.dumps(snapshot)  # must not raise
    assert snapshot["snapshot_id"]
    assert snapshot["generated_at_utc"] == "2023-11-14T22:13:20Z"
    assert snapshot["total_markets_discovered"] == 5
    assert snapshot["excluded_count"] == len(snapshot["excluded"])
    assert snapshot["limitations"]
    assert snapshot["selector_config"]["size"] == 10


def test_snapshot_id_is_deterministic():
    payload = make_markets_payload(
        [{"name": "AAA", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="10", mid_px="10.001")}]
    )
    selector = UniverseSelector()
    first = selector.evaluate(payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS)
    second = selector.evaluate(payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS)
    assert first["snapshot_id"] == second["snapshot_id"]


def test_snapshot_id_changes_with_time():
    payload = make_markets_payload(
        [{"name": "AAA", "context": make_context(volume_24h="900000000", open_interest="1000000", mark_px="10", mid_px="10.001")}]
    )
    selector = UniverseSelector()
    first = selector.evaluate(payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS)
    second = selector.evaluate(payload, mids_for(payload), books=books_for(payload), generated_at_ms=FIXED_TS + 1)
    assert first["snapshot_id"] != second["snapshot_id"]


def test_audit_report_lists_inclusions_and_exclusions(sample_universe):
    snapshot = UniverseSelector(SelectorConfig(size=2)).evaluate(
        sample_universe,
        mids_for(sample_universe),
        books=books_for(sample_universe),
        generated_at_ms=FIXED_TS,
    )
    report = render_audit_report(snapshot)
    assert "UNIVERSE SELECTION AUDIT" in report
    assert snapshot["selected"][0]["symbol"] in report
    assert "EXCLUDED" in report
    assert "LIMITATIONS" in report


def test_stage_one_symbols_respects_pool():
    payload = make_markets_payload(
        [
            {"name": f"S{i}", "context": make_context(volume_24h=str(10**8 + i * 10**6), open_interest="1000000", mark_px="10", mid_px="10.001")}
            for i in range(6)
        ]
    )
    selector = UniverseSelector(SelectorConfig(size=2, candidate_pool=3))
    symbols = selector.stage_one_symbols(payload, mids_for(payload))
    assert len(symbols) == 3


def test_stage_one_pool_is_the_pool_that_gets_scored():
    """Books sampled for stage-one symbols must cover evaluate's pool.

    A mismatch here would let a market reach scoring without a book (and be
    excluded for it) or be sampled yet never scored.
    """
    payload = make_markets_payload(
        [
            {
                "name": f"P{i}",
                "context": make_context(
                    volume_24h=str(10**8 * (i + 1)),
                    open_interest=str(10**5 * (10 - i)),
                    mark_px="10",
                    mid_px="10.001",
                ),
            }
            for i in range(9)
        ]
    )
    selector = UniverseSelector(SelectorConfig(size=2, candidate_pool=4))
    mids = mids_for(payload)
    pool = selector.stage_one_symbols(payload, mids)

    snapshot = selector.evaluate(
        payload,
        mids,
        books=books_for(payload),
        generated_at_ms=FIXED_TS,
    )

    # Every market excluded for a missing book is outside the sampled pool.
    missing_book = {
        e["symbol"] for e in snapshot["excluded"] if "no order book snapshot" in e["reason"]
    }
    assert missing_book == set()
    assert snapshot["candidate_pool_size"] == len(pool) == 4
    scored = {row["symbol"] for row in snapshot["selected"]}
    assert scored.issubset(set(pool))


# ---------------------------------------------------------------- snapshot store


def test_snapshot_store_preserves_history(tmp_path, sample_universe):
    store = SnapshotStore(str(tmp_path / "snaps"))
    selector = UniverseSelector(SelectorConfig(size=2))
    for offset in (0, 1):
        snapshot = selector.evaluate(
            sample_universe,
            mids_for(sample_universe),
            books=books_for(sample_universe),
            generated_at_ms=FIXED_TS + offset,
        )
        store.save(snapshot)

    files = store.list_snapshots()
    assert len(files) == 2
    latest = store.load_latest()
    assert latest["generated_at_ms"] == FIXED_TS + 1
    assert store.load_latest()["snapshot_id"] == snapshot["snapshot_id"]


def test_snapshot_store_empty(tmp_path):
    store = SnapshotStore(str(tmp_path / "empty"))
    assert store.list_snapshots() == []
    assert store.load_latest() is None


def test_selector_rejects_bad_payload():
    with pytest.raises(ValueError):
        UniverseSelector().evaluate({"nope": 1}, {})
