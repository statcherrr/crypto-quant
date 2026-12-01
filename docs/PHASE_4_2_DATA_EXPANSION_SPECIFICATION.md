# Phase 4.2 — Historical Market Data Expansion & Research Readiness Specification

## Objective

Expand the existing Hyperliquid historical market-data infrastructure so the research
system can validate multi-timeframe strategies with sufficient historical
observations. The pre-Phase-4.2 database held roughly 60 candles per symbol per
interval — far short of the 200-period daily EMA warm-up required by the Phase 4.1
strategy.

This milestone covers **data acquisition, storage, quality, universe integrity, and
research readiness only**. Phase 4.1 strategy logic is not modified, and its
indicator warm-up requirements are not lowered.

This remains a read-only, educational research system: no wallet integration, no
private keys, no signed exchange requests, no order submission, and no real-money
trading.

## 1. Security boundary (unchanged)

Every data path in this milestone resolves to a single unauthenticated read-only
endpoint:

| Property | Value |
|---|---|
| Endpoint | `POST https://api.hyperliquid.xyz/info` |
| Authentication | None (public) |
| Request allowlist | `meta`, `metaAndAssetCtxs`, `allMids`, `l2Book`, `candleSnapshot` |
| Wallet / key handling | None |
| Signed requests | None |
| Order submission | None |
| Credential storage | None |

Any request whose `type` is not in the allowlist is refused by the connector before
it reaches the network (`connectors/hyperliquid/__init__.py`).

## 2. Audited public-API capabilities

All figures below were verified against the live public endpoint during this
milestone; none are assumed.

### 2.1 Supported candle intervals

`1m`, `5m`, `15m`, `1h`, `4h`, `1d`. Any other interval is rejected with
`ValueError`.

### 2.2 Pagination and per-request limits

| Parameter | Value | Evidence |
|---|---|---|
| Records per page | 500 (`MAX_CANDLES_PER_PAGE`) | Request body caps page size at 500 |
| Retention cap per series | 5,000 candles (`MAX_HISTORICAL_CANDLES`) | A `limit=5000` request returns exactly 5000; earlier history is unavailable |
| Pagination direction | Forward from `startTime`, advancing by `newest_ts + interval_step` | `fetch_candles` loop |
| Stop conditions | Short page (< 500 rows), no forward progress, or 60-page guard | `fetch_candles` |

### 2.3 Historical retention

The public endpoint retains **at most 5,000 candles per `(coin, interval)`**. This
is an exchange-side retention limit, not a client limit. Consequence by interval
(measured 2026-11-30):

| Interval | 5,000 bars span | Earliest obtainable | Implication for the research targets |
|---|---:|---|---|
| `1h` | ≈ 208 days | 2026-05-06 | **Cannot** reach the 7,200-bar target (needs ≈ 300 days) |
| `4h` | ≈ 833 days | 2024-08-19 | Comfortably meets the 1,800-bar target |
| `1d` | ≈ 13.7 years | market inception | Meets the 300-bar target; actual history is shorter where the market is younger |

### 2.4 Rate limits and retries

| Property | Value |
|---|---|
| Budget | 1,200 weight / minute |
| `candleSnapshot` weight | `20 + (page_items // 60)` per page |
| Retry policy | Bounded exponential backoff on 5xx, 429, and network errors |
| Backoff base / cap | Configurable (`backoff_base_seconds`, `max_backoff_seconds`) |
| Non-retryable | 4xx client errors (raised immediately) |

### 2.5 Historical funding data

The exchange's public `/info` API documents a `fundingHistory` request type, but
this project's allowlist deliberately does **not** include it. Therefore:

- **Historical funding data is not available through this system's supported
  endpoint set.**
- Only the *current* funding rate is captured, as a field of the
  `metaAndAssetCtxs` context (`funding`).
- Enabling historical funding would require adding `fundingHistory` to the
  allowlist in a future milestone, with its own weight accounting and tests.

### 2.6 Query-window behavior

`fetch_candles` accepts `start_time` and `end_time` (epoch ms, inclusive).
Defaults: `end_time = now`, `start_time = end_time − limit × interval_step`.
`start_time > end_time` is rejected.

## 3. Backfill mechanism

Implemented as the `backfill` CLI subcommand over the existing
`IngestionService`, preserving the read-only boundary.

### 3.1 Coverage targets (research goals, not guarantees)

| Interval | Target | Rationale |
|---|---:|---|
| `1d` | 300+ | 200-period EMA warm-up plus a tradeable out-of-sample tail |
| `4h` | 1,800+ | ~300 days for multi-regime validation |
| `1h` | 7,200+ | ~300 days of entry-refinement data |

Where the API cannot supply a target (the `1h` case above), the maximum obtainable
coverage is recorded honestly rather than mimicked.

### 3.2 Requirements and how each is met

| Requirement | Implementation |
|---|---|
| Configurable start / end | `--start`, `--end` (epoch ms or ISO-8601) |
| Incremental backfill | `--incremental` skips a series already spanning the window (`_series_covers`) |
| Idempotent ingestion | `INSERT OR REPLACE` on `(symbol, interval, open_time_ms)` |
| Duplicate prevention | Primary-key uniqueness; re-ingest does not grow row count |
| Deterministic ordering | `load_candles` orders by `open_time_ms ASC`; the connector sorts ascending |
| Bounded retry / backoff | Connector retry policy (see §2.4) |
| Rate-limit awareness | Shared `RateLimiter`; per-page weight accounting |
| Request/response provenance | `ingestion_runs` ledger row per series (requested/stored/rejected/status/detail) |
| Per-market status | Per-series `OK` / `FAIL` / `SKIP` lines and JSON reports |
| Safe interruption / resumption | Each series commits independently; a later run resumes from the stored max timestamp |
| No repeated downloads | `--incremental` coverage check |

Missing candles are **never fabricated or interpolated**. A gap is recorded as a
gap.

### 3.3 Universe selection preserved

The backfill draws its symbol list from the most recent preserved universe snapshot
(`--universe`) or an explicit `--symbols` list. The universe-selection methodology
(`UniverseSelector`) is unchanged. Each acquisition is attributable to the
`snapshot_id` and `generated_at_utc` in force at the time.

## 4. Data quality model

Validation extends the existing `quality_report` and `validate_candle` checks.

| Check | Rule |
|---|---|
| Duplicate timestamps | Duplicate `(symbol, interval, open_time_ms)` rejected by the primary key |
| Missing candles | Interval-grid gaps counted; `missing_bars` summed |
| Out-of-order observations | Loaded and reported in ascending order; order is never assumed |
| Invalid OHLC | `high ≥ max(open, close)`, `low ≤ min(open, close)`, positive values |
| Negative / invalid volume | Volume must be ≥ 0 |
| Zero or invalid prices | Prices must be > 0 |
| Unexpected interval boundaries | Step must equal the interval; misaligned bars flagged as gaps |
| Stale observations | Newest bar older than a per-interval freshness window is flagged |
| Timestamp consistency | Epoch-ms UTC throughout |
| Cross-interval alignment | Evaluated by the readiness layer across 1h/4h/1d |

The system distinguishes **expected market inactivity**, **missing API history**,
**failed ingestion**, and **actual data gaps** by combining the `ingestion_runs`
status ledger with per-series gap/staleness diagnostics.

Original observations are preserved verbatim; no normalization rewrites stored
values. Rejected rows are counted and summarized, not repaired.

## 5. Storage and performance

The existing SQLite schema already supports the expanded dataset; **no schema
migration was required**.

| Item | Detail |
|---|---|
| Primary key | `(symbol, interval, open_time_ms)` — uniqueness and fast point lookup |
| Index | `idx_candles_lookup (symbol, interval, open_time_ms DESC)` |
| Ingestion safety | Transactional `executemany` per batch |
| Retrieval | `load_candles` filters by symbol/interval and optional time bounds, ordered ascending |
| Duplicate records | Prevented by the primary key |
| Storage growth | Reported by `status` (row counts and per-series spans) |
| Existing data | Never reset or destroyed |

Supporting helpers added: `oldest_timestamp` / `newest_timestamp` for O(1)
incremental coverage checks (index-backed `MIN`/`MAX`).

## 6. Research readiness evaluator

Implemented in `data/readiness.py`, surfaced by the `readiness` CLI subcommand.

Per `(symbol, interval)` it reports: available candle count, earliest/latest
timestamp, gap count, missing-data percentage, EMA warm-up eligibility,
train/validation/test eligibility, universe provenance, and an overall status.

### 6.1 Readiness statuses

| Status | Meaning |
|---|---|
| `insufficient_history` | Fewer stored candles than the warm-up floor |
| `insufficient_observations` | Warm-up met, but gaps/duplicates/invalid/stale rows remain |
| `out_of_sample` | Clean warm-up met, but no post-warm-up bars remain to test on |
| `fully_ready` | Clean warm-up plus a tradeable out-of-sample segment |

### 6.2 Warm-up floors (unchanged from Phase 4.1)

| Interval | EMA | Minimum candles |
|---|---:|---:|
| `1d` | EMA 200 | 200 |
| `4h` | EMA 50 | 50 |
| `1h` | EMA 20 | 20 |

A market is **not** classified `fully_ready` merely because it has 200 candles; it
must also be gap/duplicate/invalid/stale-free and have a post-warm-up segment.

## 7. CLI surface

| Command | Purpose |
|---|---|
| `backfill --universe \| --symbols … --intervals … --limit N [--start] [--end] [--incremental]` | Controlled acquisition |
| `readiness --universe \| --symbols … [--intervals …]` | Research-readiness report |
| `quality --symbol S --interval I` | Data-quality diagnostics |
| `status` | Storage inventory and recent ingestion runs |
| `snapshots` | Preserved universe snapshots (survivorship audit trail) |
| `universe`, `ingest` | Unchanged from earlier phases |

All commands accept `--json` for machine-readable output and are deterministic
given the same stored state and captured API responses.

## 8. Testing strategy

Unit tests use mocked public-API responses; no test depends on live exchange
availability or credentials.

| Area | Test file |
|---|---|
| Historical pagination, retries, rate-limit handling | `tests/test_connector.py` |
| Incremental acquisition, windowing, idempotency, resumption | `tests/test_backfill.py` |
| Readiness calculations, warm-up tiers, status classification, provenance | `tests/test_readiness.py` |
| Duplicate/quality validation, timestamp ordering | `tests/test_data_quality.py`, `tests/test_storage.py` |
| Phase 4.1 warm-up behavior | `tests/test_strategy.py` |

The full regression suite (364 tests) passes and Ruff reports zero errors.

## 9. Explicit non-goals

- Modifying Phase 4.1 strategy logic or lowering warm-up requirements.
- Fabricating or interpolating candles.
- Treating today's top-10 as historically point-in-time.
- Starting Phase 4.3 or any live-execution work.
- Adding unrelated third-party integrations.
