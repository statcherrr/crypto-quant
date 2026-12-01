"""Read-only Hyperliquid public market-data connector.

Safety boundaries enforced in code, not only by convention:

1. Every HTTP call goes to a single path: ``POST {base_url}/info``.
   The exchange's signed trading endpoint (orders, cancels, transfers,
   withdrawals) is never constructed, referenced, or reachable.
2. Request bodies are validated against an allowlist of documented
   *read-only* info request types. An unknown type raises.
3. No private key, seed phrase, wallet address, or API credential is
   accepted by any method in this module.

Documented behaviour implemented here:

* ``meta`` / ``metaAndAssetCtxs`` — 20 weight each.
* ``allMids`` / ``l2Book`` — 2 weight each.
* ``candleSnapshot`` — 20 weight plus an extra weight per page of items;
  only the most recent 5000 candles exist; a time-range request returns
  at most 500 elements, so we paginate forward by the last open time.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger("hyperliquid.connector")

# ---------------------------------------------------------------- constants

MAINNET_URL = "https://api.hyperliquid.xyz"
TESTNET_URL = "https://api.hyperliquid-testnet.xyz"

INFO_PATH = "/info"

#: Documented read-only info request types this client may send.
ALLOWED_INFO_TYPES = frozenset(
    {
        "meta",
        "metaAndAssetCtxs",
        "allMids",
        "l2Book",
        "candleSnapshot",
    }
)

#: Documented request weights.
WEIGHTS: dict[str, int] = {
    "meta": 20,
    "metaAndAssetCtxs": 20,
    "allMids": 2,
    "l2Book": 2,
    "candleSnapshot": 20,
}

SUPPORTED_INTERVALS = ["1m", "5m", "15m", "1h", "4h", "1d"]

#: A time-range candle response is capped at 500 elements (documented).
MAX_CANDLES_PER_PAGE = 500

#: Only the most recent 5000 candles are available (documented).
MAX_HISTORICAL_CANDLES = 5000

INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


# ---------------------------------------------------------------- exceptions


class HyperliquidError(RuntimeError):
    """Base error for connector failures."""


class HyperliquidRequestError(HyperliquidError):
    """Transport-level failure after exhausting retries."""


class HyperliquidResponseError(HyperliquidError):
    """The exchange returned malformed or unexpected data."""


class HyperliquidRateLimitError(HyperliquidRequestError):
    """Rate limit budget could not be respected."""


# ---------------------------------------------------------------- utils


def normalize_interval(interval: str) -> str:
    """Normalize a timeframe string to the documented Hyperliquid form.

    Accepts common variants ("4H", "4h", "1D", "15min") and returns the
    lowercase documented interval ("4h", "1d", "15m").

    Raises:
        ValueError: if the interval is not supported.
    """
    if not interval or not isinstance(interval, str):
        raise ValueError("interval must be a non-empty string")

    key = interval.strip().lower()
    aliases = {
        "1min": "1m",
        "5min": "5m",
        "15min": "15m",
        "30min": "30m",
        "60min": "1h",
        "240min": "4h",
        "1hour": "1h",
        "4hour": "4h",
        "1day": "1d",
        "d": "1d",
        "h": "1h",
    }
    key = aliases.get(key, key)

    if key not in SUPPORTED_INTERVALS:
        raise ValueError(
            f"unsupported interval {interval!r}; supported: {SUPPORTED_INTERVALS}"
        )
    return key


def to_float(value: Any, default: float = 0.0) -> float:
    """Parse a string-or-number API value into float without exploding.

    Hyperliquid returns numbers as strings to preserve precision.
    """
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- rate limit


@dataclass
class RateLimiter:
    """Client-side weight budget mirroring Hyperliquid's 1200 weight/minute.

    This is deliberately conservative: it only prevents *our* process from
    hammering the API. It does not attempt to account for other processes
    sharing the same IP.
    """

    weight_per_minute: int = 1200
    window_seconds: float = 60.0
    used: float = 0.0
    window_start: float = field(default_factory=time.monotonic)
    _sleep_calls: int = 0

    def _roll(self, now: float) -> None:
        if now - self.window_start >= self.window_seconds:
            self.window_start = now
            self.used = 0.0

    def acquire(self, weight: int) -> None:
        """Reserve `weight` budget, sleeping if the window is exhausted."""
        now = time.monotonic()
        self._roll(now)

        if weight > self.weight_per_minute:
            raise HyperliquidRateLimitError(
                f"request weight {weight} exceeds budget {self.weight_per_minute}"
            )

        if self.used + weight > self.weight_per_minute:
            wait = self.window_seconds - (now - self.window_start)
            if wait > 0:
                logger.info("rate limit budget reached; sleeping %.2fs", wait)
                time.sleep(wait)
            self.window_start = time.monotonic()
            self.used = 0.0
            now = self.window_start

        self.used += weight


# ---------------------------------------------------------------- connector


class HyperliquidPublicClient:
    """Client for Hyperliquid's public, unauthenticated market-data endpoints."""

    def __init__(
        self,
        base_url: str = MAINNET_URL,
        *,
        timeout: float = 15.0,
        max_retries: int = 4,
        backoff_base: float = 0.5,
        max_backoff: float = 8.0,
        weight_per_minute: int = 1200,
        http_client: httpx.Client | None = None,
    ) -> None:
        if "testnet" in base_url:
            base_url = TESTNET_URL
        self.base_url = base_url.rstrip("/")
        self.info_url = f"{self.base_url}{INFO_PATH}"
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.max_backoff = max_backoff
        self.rate_limiter = RateLimiter(weight_per_minute=weight_per_minute)
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout,
            headers={"Content-Type": "application/json"},
            follow_redirects=False,
        )
        #: Diagnostics — useful in the test report.
        self.stats = {"requests": 0, "retries": 0, "errors": 0}

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        """Close the underlying HTTP client if we created it."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> HyperliquidPublicClient:
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # -- transport ---------------------------------------------------------

    def _weight_for(self, body_type: str, page_items: int = 0) -> int:
        base = WEIGHTS.get(body_type, 20)
        return base + (page_items // 60 if body_type == "candleSnapshot" else 0)

    def _validate_body(self, body: dict[str, Any]) -> None:
        body_type = body.get("type")
        if body_type not in ALLOWED_INFO_TYPES:
            raise HyperliquidError(
                f"refusing to send non-read-only info request type {body_type!r}; "
                f"allowed: {sorted(ALLOWED_INFO_TYPES)}"
            )

    def _post_once(self, body: dict[str, Any]) -> Any:
        """Perform exactly one HTTP request and return parsed JSON."""
        try:
            response = self._client.post(self.info_url, json=body)
        except httpx.HTTPError as exc:  # network, timeout, protocol errors
            raise HyperliquidRequestError(f"transport error: {exc}") from exc

        self.stats["requests"] += 1
        status = response.status_code

        if status == 429:
            raise HyperliquidRateLimitError("HTTP 429 from Hyperliquid")
        if 500 <= status < 600:
            raise HyperliquidRequestError(f"HTTP {status} from Hyperliquid")
        if status != 200:
            raise HyperliquidResponseError(
                f"unexpected HTTP {status}: {response.text[:200]}"
            )

        try:
            return response.json()
        except ValueError as exc:
            raise HyperliquidResponseError("response body was not valid JSON") from exc

    def _post(self, body: dict[str, Any], page_items: int = 0) -> Any:
        """POST a read-only info request with retry/backoff on transient errors."""
        self._validate_body(body)
        body_type = str(body["type"])
        weight = self._weight_for(body_type, page_items)

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self.rate_limiter.acquire(weight)
            try:
                return self._post_once(body)
            except HyperliquidRequestError as exc:  # includes rate-limit errors
                last_error = exc
                self.stats["errors"] += 1
                if attempt >= self.max_retries:
                    break
                self.stats["retries"] += 1
                delay = min(
                    self.max_backoff,
                    self.backoff_base * (2 ** attempt),
                )
                # Full jitter avoids synchronized retry storms.
                delay = random.uniform(0, delay)
                logger.warning(
                    "%s failed (%s); retry %d/%d in %.2fs",
                    body_type,
                    exc,
                    attempt + 1,
                    self.max_retries,
                    delay,
                )
                time.sleep(delay)
            except HyperliquidResponseError:
                raise  # malformed responses are not transient

        raise HyperliquidRequestError(
            f"{body_type} failed after {self.max_retries + 1} attempts: {last_error}"
        )

    # -- endpoints ---------------------------------------------------------

    def fetch_meta(self) -> dict[str, Any]:
        """``meta`` — perpetual market metadata (universe + margin tables)."""
        data = self._post({"type": "meta"})
        if not isinstance(data, dict) or "universe" not in data:
            raise HyperliquidResponseError("meta response missing 'universe'")
        if not isinstance(data["universe"], list):
            raise HyperliquidResponseError("meta.universe is not a list")
        return data

    def fetch_meta_and_asset_ctxs(self) -> dict[str, Any]:
        """``metaAndAssetCtxs`` — metadata plus per-market asset contexts.

        The documented response is a two-element array ``[meta, ctxs]`` where
        ``ctxs`` is index-aligned with ``meta["universe"]``. This method
        normalizes that pairing into explicit, auditable structures.

        Returns:
            {
              "universe": [ {name, szDecimals, maxLeverage, ...}, ... ],
              "contexts": [ {name, ...ctx fields...}, ... ],
              "by_name":  { "BTC": {metadata..., "context": {...}}, ... },
              "retrieved_at": <epoch ms>,
              "raw": <original response>
            }
        """
        raw = self._post({"type": "metaAndAssetCtxs"})
        retrieved_at = int(time.time() * 1000)

        if not isinstance(raw, list) or len(raw) != 2:
            raise HyperliquidResponseError(
                "metaAndAssetCtxs must be a two-element array [meta, ctxs]"
            )

        meta, ctxs = raw
        if not isinstance(meta, dict) or "universe" not in meta:
            raise HyperliquidResponseError("metaAndAssetCtxs[0] missing 'universe'")
        if not isinstance(ctxs, list):
            raise HyperliquidResponseError("metaAndAssetCtxs[1] is not a list")

        universe = meta["universe"]
        if len(universe) != len(ctxs):
            logger.warning(
                "universe/context length mismatch: %d markets vs %d contexts",
                len(universe),
                len(ctxs),
            )

        # ``contexts`` stays index-aligned with ``universe`` and holds the raw
        # asset contexts, padded with empty dicts if the exchange under-reports.
        contexts: list[dict[str, Any]] = [
            dict(ctxs[idx]) if idx < len(ctxs) and isinstance(ctxs[idx], dict) else {}
            for idx in range(len(universe))
        ]

        by_name: dict[str, dict[str, Any]] = {}
        for idx, market in enumerate(universe):
            name = market.get("name")
            if not name:
                continue
            merged = dict(market)
            merged["context"] = contexts[idx]
            by_name[name] = merged

        return {
            "universe": universe,
            "contexts": contexts,
            "by_name": by_name,
            "margin_tables": meta.get("marginTables"),
            "retrieved_at": retrieved_at,
            "raw": raw,
        }

    def fetch_all_mids(self) -> dict[str, float]:
        """``allMids`` — mid price (or last trade fallback) per coin."""
        raw = self._post({"type": "allMids"})
        if not isinstance(raw, dict):
            raise HyperliquidResponseError("allMids response is not an object")

        mids: dict[str, float] = {}
        for coin, value in raw.items():
            price = to_float(value, default=0.0)
            if price > 0:
                mids[coin] = price
        return mids

    def fetch_book(self, coin: str) -> dict[str, Any]:
        """``l2Book`` — top 20 levels per side for one coin.

        Returns:
            {"coin", "time", "levels": [bids, asks], "bids": [(px, sz)],
             "asks": [(px, sz)], "best_bid", "best_ask", "mid", "spread_ratio"}
        """
        if not coin:
            raise ValueError("coin is required")

        raw = self._post({"type": "l2Book", "coin": coin})
        if not isinstance(raw, dict) or "levels" not in raw:
            raise HyperliquidResponseError(
                f"l2Book for {coin} missing 'levels'"
            )

        levels = raw["levels"]
        if not isinstance(levels, list) or len(levels) != 2:
            raise HyperliquidResponseError(f"l2Book for {coin} has malformed levels")

        def parse_side(side: Any) -> list[tuple]:
            out = []
            for level in side or []:
                if isinstance(level, dict):
                    out.append((to_float(level.get("px")), to_float(level.get("sz"))))
                elif isinstance(level, (list, tuple)) and len(level) >= 2:
                    out.append((to_float(level[0]), to_float(level[1])))
            return out

        bids = parse_side(levels[0])
        asks = parse_side(levels[1])
        best_bid = max((px for px, _ in bids), default=0.0)
        best_ask = min((px for px, _ in asks if px > 0), default=0.0)

        mid = (best_bid + best_ask) / 2 if best_bid > 0 and best_ask > 0 else 0.0
        spread_ratio: float | None = None
        if mid > 0:
            spread_ratio = (best_ask - best_bid) / mid

        return {
            "coin": raw.get("coin", coin),
            "time": raw.get("time"),
            "levels": (bids, asks),
            "bids": bids,
            "asks": asks,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "mid": mid,
            "spread_ratio": spread_ratio,
        }

    def fetch_candles(
        self,
        coin: str,
        interval: str,
        *,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int = MAX_CANDLES_PER_PAGE,
    ) -> list[dict[str, Any]]:
        """``candleSnapshot`` with forward pagination.

        Args:
            coin: Market symbol from the ``meta`` universe (e.g. "BTC").
            interval: One of 1m, 5m, 15m, 1h, 4h, 1d.
            start_time: Epoch ms, inclusive. Defaults to ``limit`` bars before now.
            end_time: Epoch ms, inclusive. Defaults to now.
            limit: Max candles to return (capped at the 5000-candle history limit).

        Returns:
            Ascending list of normalized dicts:
            {timestamp, open, high, low, close, volume, trades, closed_at,
             symbol, interval}
        """
        if not coin:
            raise ValueError("coin is required")

        interval = normalize_interval(interval)
        if limit <= 0:
            return []
        limit = min(limit, MAX_HISTORICAL_CANDLES)

        now_ms = int(time.time() * 1000)
        end_ms = end_time or now_ms
        if start_time is None:
            start_ms = end_ms - INTERVAL_MS[interval] * limit
        else:
            start_ms = start_time
        if start_ms > end_ms:
            raise ValueError("start_time must be <= end_time")

        collected: dict[int, dict[str, Any]] = {}
        cursor = start_ms
        guard = 0

        while cursor <= end_ms and len(collected) < limit:
            guard += 1
            if guard > 60:  # hard stop: 60 pages * 500 = 30k candles
                logger.warning("pagination guard hit for %s %s", coin, interval)
                break

            page = self._post(
                {
                    "type": "candleSnapshot",
                    "req": {
                        "coin": coin,
                        "interval": interval,
                        "startTime": cursor,
                        "endTime": end_ms,
                    },
                },
                page_items=MAX_CANDLES_PER_PAGE,
            )

            if not isinstance(page, list):
                raise HyperliquidResponseError(
                    f"candleSnapshot for {coin} is not a list"
                )

            parsed = [self._parse_candle(row, coin, interval) for row in page]
            parsed = [c for c in parsed if c is not None]

            if not parsed:
                break

            newest_ts = max(c["timestamp"] for c in parsed)
            for candle in parsed:
                collected[candle["timestamp"]] = candle

            # Advance past the newest bar seen; stop if the page was short.
            next_cursor = newest_ts + INTERVAL_MS[interval]
            if next_cursor <= cursor or len(page) < MAX_CANDLES_PER_PAGE:
                break
            cursor = next_cursor

        ordered = [collected[ts] for ts in sorted(collected)]
        return ordered[-limit:]

    @staticmethod
    def _parse_candle(
        row: Any, coin: str, interval: str
    ) -> dict[str, Any] | None:
        """Parse one candle row (documented dict form, or positional list)."""
        if isinstance(row, dict):
            ts = row.get("t", row.get("timestamp", row.get("time")))
            opened = row.get("o", row.get("open"))
            high = row.get("h", row.get("high"))
            low = row.get("l", row.get("low"))
            close = row.get("c", row.get("close"))
            volume = row.get("v", row.get("volume"))
            trades = row.get("n")
            closed_at = row.get("T")
        elif isinstance(row, (list, tuple)) and len(row) >= 6:
            ts, opened, high, low, close, volume = row[:6]
            trades = None
            closed_at = None
        else:
            return None

        try:
            timestamp = int(ts)
        except (TypeError, ValueError):
            return None

        return {
            "timestamp": timestamp,
            "open": to_float(opened),
            "high": to_float(high),
            "low": to_float(low),
            "close": to_float(close),
            "volume": to_float(volume),
            "trades": int(trades) if trades is not None else None,
            "closed_at": int(closed_at) if closed_at is not None else None,
            "symbol": coin,
            "interval": interval,
        }

    # -- diagnostics -------------------------------------------------------

    def health_check(self) -> bool:
        """Return True if the public info endpoint is reachable and parseable."""
        try:
            self.fetch_all_mids()
            return True
        except HyperliquidError:
            return False


#: Backwards-compatible alias.
HyperliquidConnector = HyperliquidPublicClient


def default_client(testnet: bool = False, **kwargs: Any) -> HyperliquidPublicClient:
    """Build a client with Phase 1 defaults."""
    return HyperliquidPublicClient(
        base_url=TESTNET_URL if testnet else MAINNET_URL, **kwargs
    )


__all__ = [
    "HyperliquidPublicClient",
    "HyperliquidConnector",
    "HyperliquidError",
    "HyperliquidRequestError",
    "HyperliquidResponseError",
    "HyperliquidRateLimitError",
    "RateLimiter",
    "default_client",
    "normalize_interval",
    "to_float",
    "ALLOWED_INFO_TYPES",
    "SUPPORTED_INTERVALS",
    "MAINNET_URL",
    "TESTNET_URL",
    "MAX_CANDLES_PER_PAGE",
    "MAX_HISTORICAL_CANDLES",
]
