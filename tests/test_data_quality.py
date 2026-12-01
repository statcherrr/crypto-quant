"""Data quality tests: normalization, validation, duplicates, gaps, staleness."""

from __future__ import annotations

import pytest

from data import (
    find_duplicates,
    find_gaps,
    find_stale,
    interval_ms,
    iso_from_ms,
    normalize_candles,
    normalize_interval,
    normalize_symbol,
    quality_report,
    to_ms,
    validate_candle,
)
from tests.conftest import make_candles

ONE_HOUR = 3_600_000


# ---------------------------------------------------------------- symbols


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("btc", "BTC"),
        (" ETH ", "ETH"),
        ("btc/usdt", "BTCUSDT"),
        ("BTC-USDC", "BTCUSDC"),
        ("kPEPE", "KPEPE"),
    ],
)
def test_normalize_symbol(raw, expected):
    assert normalize_symbol(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", "///", None, 42])
def test_normalize_symbol_rejects_junk(bad):
    with pytest.raises(ValueError):
        normalize_symbol(bad)


@pytest.mark.parametrize(
    "raw,expected",
    [("1H", "1h"), ("4h", "4h"), ("1D", "1d"), ("60min", "1h"), ("240min", "4h")],
)
def test_normalize_interval(raw, expected):
    assert normalize_interval(raw) == expected


def test_normalize_interval_rejects_unknown():
    with pytest.raises(ValueError, match="unsupported interval"):
        normalize_interval("2h")


def test_interval_ms():
    assert interval_ms("1h") == ONE_HOUR
    assert interval_ms("1d") == 86_400_000


# ---------------------------------------------------------------- timestamps


def test_to_ms_handles_seconds_and_millis():
    assert to_ms(1_700_000_000) == 1_700_000_000_000
    assert to_ms(1_700_000_000_000) == 1_700_000_000_000
    assert to_ms("1700000000") == 1_700_000_000_000
    assert to_ms("2023-11-14T22:13:20Z") == 1_700_000_000_000


@pytest.mark.parametrize("bad", [None, "", 0, -5, "not-a-date", True])
def test_to_ms_rejects_invalid(bad):
    assert to_ms(bad) is None


def test_iso_from_ms_is_utc():
    assert iso_from_ms(1_700_000_000_000) == "2023-11-14T22:13:20Z"


# ---------------------------------------------------------------- candle validation


def test_validate_candle_accepts_good_row():
    candle = {
        "timestamp": 1_700_000_000_000,
        "open": 100.0,
        "high": 105.0,
        "low": 99.0,
        "close": 101.0,
        "volume": 5.0,
    }
    assert validate_candle(candle) is None


@pytest.mark.parametrize(
    "overrides,expected_fragment",
    [
        ({"missing": True}, "missing field"),
        ({"high": 99.0}, "high below open/close"),
        ({"low": 104.0}, "low above open/close"),
        ({"open": 0.0}, "prices must be positive"),
        ({"volume": -1.0}, "volume must be non-negative"),
        ({"timestamp": 0}, "timestamp must be positive"),
        ({"close": "abc"}, "non-numeric"),
    ],
)
def test_validate_candle_rejects(overrides, expected_fragment):
    candle = {
        "timestamp": 1_700_000_000_000,
        "open": 100.0,
        "high": 105.0,
        "low": 99.0,
        "close": 101.0,
        "volume": 5.0,
    }
    if overrides.pop("missing", False):
        candle.pop("volume")
    candle.update(overrides)
    reason = validate_candle(candle)
    assert reason is not None
    assert expected_fragment in reason


# ---------------------------------------------------------------- normalization


def test_normalize_candles_tags_provenance():
    candles, issues = normalize_candles(make_candles(3), "btc", "1H")
    assert issues == []
    assert len(candles) == 3
    assert all(c["symbol"] == "BTC" for c in candles)
    assert all(c["interval"] == "1h" for c in candles)
    assert all(c["source"] == "hyperliquid" for c in candles)
    assert all(c["ingested_at_ms"] > 0 for c in candles)
    timestamps = [c["timestamp"] for c in candles]
    assert timestamps == sorted(timestamps)


def test_normalize_candles_dedupes_keeping_last():
    rows = make_candles(2)
    duplicate = dict(rows[0])
    duplicate["c"] = "101.5"
    candles, issues = normalize_candles(rows + [duplicate], "BTC", "1h")
    assert len(candles) == 2
    assert candles[0]["close"] == 101.5  # last occurrence wins
    assert issues == []


def test_normalize_candles_reports_invalid_rows():
    rows = make_candles(2)
    rows.append({"t": 1_700_000_000_000, "o": "1", "h": "0.5", "l": "2", "c": "1", "v": "1"})
    rows.append("garbage")
    candles, issues = normalize_candles(rows, "BTC", "1h")
    assert len(candles) == 2
    assert len(issues) == 2
    reasons = " ".join(issue.reason for issue in issues)
    assert "high below open/close" in reasons
    assert "unparseable" in reasons


def test_normalize_candles_accepts_positional_rows():
    candles, issues = normalize_candles(
        [[1_700_000_000_000, "10", "12", "9", "11", "100"]], "BTC", "4h"
    )
    assert issues == []
    assert candles[0]["high"] == 12.0


def test_normalize_candles_empty_input():
    candles, issues = normalize_candles([], "BTC", "1h")
    assert candles == []
    assert issues == []


# ---------------------------------------------------------------- duplicates


def test_find_duplicates_detects_repeats():
    candles, _ = normalize_candles(make_candles(3), "BTC", "1h")
    dupe = dict(candles[1])
    assert find_duplicates(candles + [dupe]) == [dupe["timestamp"]]


def test_find_duplicates_none_for_unique():
    candles, _ = normalize_candles(make_candles(4), "BTC", "1h")
    assert find_duplicates(candles) == []


# ---------------------------------------------------------------- gaps


def test_find_gaps_detects_missing_bars():
    candles, _ = normalize_candles(make_candles(5), "BTC", "1h")
    holed = [c for i, c in enumerate(candles) if i != 2]  # drop the middle bar
    gaps = find_gaps(holed, "1h")
    assert len(gaps) == 1
    assert gaps[0]["missing_bars"] == 1


def test_find_gaps_detects_multi_bar_gap():
    candles, _ = normalize_candles(make_candles(4), "BTC", "1h")
    holed = [candles[0], candles[3]]
    gaps = find_gaps(holed, "1h")
    assert gaps[0]["missing_bars"] == 2


def test_find_gaps_empty_for_contiguous():
    candles, _ = normalize_candles(make_candles(10), "BTC", "1h")
    assert find_gaps(candles, "1h") == []


def test_find_gaps_needs_two_points():
    candles, _ = normalize_candles(make_candles(1), "BTC", "1h")
    assert find_gaps(candles, "1h") == []


# ---------------------------------------------------------------- staleness


def test_find_stale_flags_old_data():
    candles, _ = normalize_candles(make_candles(3), "BTC", "1h")
    newest = max(c["timestamp"] for c in candles)
    stale = find_stale(candles, "1h", now_ms=newest + 10 * ONE_HOUR)
    assert len(stale) == 1
    assert stale[0]["age_ms"] > stale[0]["max_age_ms"]


def test_find_stale_accepts_fresh_data():
    candles, _ = normalize_candles(make_candles(3), "BTC", "1h")
    newest = max(c["timestamp"] for c in candles)
    assert find_stale(candles, "1h", now_ms=newest + 1000) == []


def test_find_stale_handles_empty():
    assert find_stale([], "1h") == []


# ---------------------------------------------------------------- report


def test_quality_report_summarizes_everything():
    candles, _ = normalize_candles(make_candles(6), "BTC", "1h")
    holed = [c for i, c in enumerate(candles) if i != 3]
    newest = max(c["timestamp"] for c in holed)
    report = quality_report(
        holed, "btc", "1H", now_ms=newest + 5 * ONE_HOUR
    )
    assert report["symbol"] == "BTC"
    assert report["interval"] == "1h"
    assert report["candle_count"] == 5
    assert report["gap_count"] == 1
    assert report["missing_bars"] == 1
    assert report["duplicate_count"] == 0
    assert report["invalid_count"] == 0
    assert report["is_stale"] is True
    assert report["first_bar_utc"].endswith("Z")
    assert report["last_bar_utc"].endswith("Z")


def test_quality_report_clean_series():
    candles, _ = normalize_candles(
        make_candles(4, interval_ms=4 * ONE_HOUR), "BTC", "4h"
    )
    newest = max(c["timestamp"] for c in candles)
    report = quality_report(candles, "BTC", "4h", now_ms=newest + 1)
    assert report["gap_count"] == 0
    assert report["is_stale"] is False
    assert report["stale_detail"] is None
