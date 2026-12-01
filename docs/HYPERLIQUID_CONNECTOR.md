# Hyperliquid Public Connector

`connectors/hyperliquid/__init__.py` — a read-only client for Hyperliquid's
public **`POST /info`** endpoint. It fetches perpetual metadata, asset contexts,
mid prices, L2 order books, and OHLCV candles. It cannot place, modify, cancel,
or transfer anything: no such method exists and the allowlist rejects such a
request body before the socket opens.

## Endpoint and host

| Item | Value |
| --- | --- |
| Host (mainnet) | `https://api.hyperliquid.xyz` |
| Host (testnet) | `https://api.hyperliquid-testnet.xyz` |
| Path | `/info` only — `INFO_PATH` |
| Method | `POST`, JSON body |
| Authentication | None. No signature, no nonce, no wallet. |
| Signed endpoint `/exchange` | Not constructed anywhere; a static test fails if the literal appears |

`HyperliquidPublicClient(base_url=…)` rewrites any base URL containing
`"testnet"` to the documented testnet host, so a typo cannot silently point at
production.

## Constructor

```python
HyperliquidPublicClient(
    base_url="https://api.hyperliquid.xyz",
    *,
    timeout=15.0,            # per-request seconds
    max_retries=4,           # retries on transient failures
    backoff_base=0.5,        # exponential backoff base
    max_backoff=8.0,         # backoff ceiling
    weight_per_minute=1200,  # documented per-IP weight budget
    http_client=None,        # inject httpx.Client (tests use MockTransport)
)
```

The signature is asserted by a safety test to contain no `key`, `secret`,
`wallet`, `account`, or `signer` parameter — there is no argument through which
credentials could be supplied.

## Request allowlist

`ALLOWED_INFO_TYPES` is a frozen set, checked in `_post` before any network I/O:

| `type` | Meaning | Weight |
| --- | --- | --- |
| `meta` | Perpetual universe metadata, margin tables | 20 |
| `metaAndAssetCtxs` | Metadata **plus** per-market contexts | 20 |
| `allMids` | Mid price per coin | 2 |
| `l2Book` | Top-20 levels per side for one coin | 2 |
| `candleSnapshot` | OHLCV history | 20 (+1 per 60 returned bars) |

Anything else — `order`, `cancel`, `usdClassTransfer`, … — raises
`HyperliquidError("refusing to send non-read-only info request type …")`
immediately. This is the single chokepoint that makes the read-only guarantee
structural rather than aspirational.

## Methods

### `fetch_meta() → dict`
`{"type": "meta"}`. Returns the raw `meta` object and validates that
`universe` is present and is a list.

### `fetch_meta_and_asset_ctxs() → dict`
`{"type": "metaAndAssetCtxs"}`. The exchange returns a **two-element array**
`[meta, ctxs]` with `ctxs` index-aligned to `meta["universe"]`. The client
normalizes this into an explicitly named structure so no caller has to remember
the positional convention:

```
{
  "universe": [ {name, szDecimals, maxLeverage, ...}, ... ],
  "contexts": [ {...ctx fields...}, ... ],     # raw, index-aligned
  "by_name":  { "BTC": {**metadata, "context": {...}}, ... },
  "margin_tables": ...,
  "retrieved_at": <epoch ms>,
  "raw": <original response>
}
```

A length mismatch between universe and contexts is logged as a warning and the
shorter side is padded with empty dicts, so one missing ctx cannot shift every
following market's data.

### `fetch_all_mids() → dict[str, float]`
`{"type": "allMids"}`. Returns `{coin: price}` for positive prices only;
non-numeric and zero entries are dropped rather than coerced to `0.0`.

### `fetch_book(coin) → dict`
`{"type": "l2Book", "coin": coin}`. Hyperliquid caps the public snapshot at 20
levels per side. The client parses `{px, sz}` levels and adds derived fields:

```
{coin, time, levels: [bids, asks], bids: [(px, sz)], asks: [(px, sz)],
 best_bid, best_ask, mid, spread_ratio}
```

`spread_ratio = (best_ask - best_bid) / mid`, or `None` when either side is
empty. The universe selector consumes `spread_ratio` when present and otherwise
falls back to parsing raw `levels`.

### `fetch_candles(coin, interval, *, start_time, end_time, limit) → list[dict]`
`{"type": "candleSnapshot", "req": {...}}`. Returns ascending, normalized bars:

```
{timestamp, closed_at, open, high, low, close, volume, trades,
 symbol, interval}
```

Raw exchange rows are `{t, T, s, i, o, h, l, c, v, n}` with numeric strings;
`t`/`T` are bar open/close in epoch ms. Timestamps are UTC epoch milliseconds
throughout the project — no local timezones anywhere.

### `health_check() → bool`
One cheap `allMids` round trip; returns `True` on success, logs and returns
`False` on failure. Intended for startup diagnostics, not monitoring.

### `close()` / context manager
Releases the underlying `httpx.Client` only if the client created it (an
injected client stays the caller's responsibility).

## Pagination

Two documented limits drive the loop:

- `MAX_CANDLES_PER_PAGE = 500` — a single time-range response is capped at 500
  bars.
- `MAX_HISTORICAL_CANDLES = 5000` — only the most recent 5000 candles exist per
  market.

Algorithm:

1. Clamp `limit` to 5000.
2. Default the window to `limit` bars before now (or use `start_time`).
3. Request a page; parse and store bars in a `{timestamp: bar}` map, so repeats
   across page boundaries collapse instead of duplicating.
4. Advance the cursor to `newest_timestamp + interval_ms`.
5. Stop when the map holds `limit` bars, the page was shorter than 500, the
   cursor stops advancing, or a 60-page guard trips (60 × 500 = 30k bars, well
   above the documented ceiling).
6. Return the newest `limit` bars in ascending order.

The dedupe-by-timestamp step matters: the documented "use the last timestamp as
the next `startTime`" advice can return an overlapping bar, and without the map
the same bar would be ingested twice.

Intervals accepted: `1m, 5m, 15m, 1h, 4h, 1d`. Phase 1 requires `1h, 4h, 1d`;
the finer intervals exist for later entry-refinement research. `normalize_interval`
maps aliases (`1H`, `4h`, `1D`, `60m`) and raises on anything unknown instead of
guessing.

## Rate limiting and retries

`RateLimiter` implements a rolling 60-second budget of `weight_per_minute`
(1200 by default, matching the documented per-IP allowance). `acquire(weight)`
sleeps only when the budget would be exceeded.

`_post` retries `HyperliquidRequestError` (transport failures, 5xx, and 429)
up to `max_retries` times with **exponential backoff and full jitter**
(`random.uniform(0, min(max_backoff, backoff_base * 2**attempt))`), which avoids
synchronized retry storms. Non-retryable responses (unexpected 4xx, invalid
JSON) raise immediately. `stats` counts `requests`, `retries`, and `errors` for
diagnostics.

## Errors

| Exception | Raised when |
| --- | --- |
| `HyperliquidError` | Base class; also the read-only refusal |
| `HyperliquidRequestError` | Transport error, 5xx, or 429 after retries are exhausted |
| `HyperliquidRateLimitError` | HTTP 429 (subclass of `HyperliquidRequestError`) |
| `HyperliquidResponseError` | Unexpected status, non-JSON body, or a payload failing shape validation |

Ingestion treats a failure per symbol as survivable for universe refresh (a
missing book becomes an exclusion reason) and fatal only for that one candle
series, which is recorded with `status="error"` in `ingestion_runs`.

## Manual smoke check

```bash
python3 -c "
from connectors.hyperliquid import HyperliquidPublicClient
with HyperliquidPublicClient() as c:
    print('healthy:', c.health_check())
    print('markets:', len(c.fetch_meta()['universe']))
    print('BTC 4h bars:', len(c.fetch_candles('BTC', '4h', limit=10)))
"
```

This is the only part of the system that touches the network, and it only reads.
