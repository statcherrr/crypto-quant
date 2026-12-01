# Phase 4.2.1 — Architecture Audit

## Objective

Inspect the existing implementation before making changes. Identify all universe discovery and ranking modules, snapshot persistence models and storage, existing snapshot hashing and provenance, point-in-time universe lookup, CLI conventions, data validation and readiness reporting, and existing security tests and API allowlist.

Do not duplicate existing functionality.

## Universe Discovery and Ranking

### `universe/__init__.py` — `UniverseSelector` class

The core selection logic lives in `universe.SelectorConfig` (frozen dataclass) and `UniverseSelector` (stateless selector).

**Stage 0 — Discovery:**
- `fetch_meta_and_asset_ctxs()` pulls `metaAndAssetCtxs` from `POST /info`
- Normalizes the raw `[meta, ctxs]` pair into `by_name` dict keyed by symbol name
- Every market in the `meta` universe is a candidate (no hardcoding)

**Stage 1 — Hard eligibility filters:**
- `dayNtlVlm` (24h notional volume) must parse and be positive
- `openInterest` must parse and be positive
- Mark price must be within `mark_price_tolerance` of mid/last price
- `min_volume_24h_usd` (default $5M) filter — excludes low-volume markets
- `min_open_interest_usd` (default $1M) filter — excludes illiquid markets
- Mark price deviation > tolerance → excluded with reason `data_quality`

**Stage 2 — Candidate pool (bounded spread sampling):**
- Prelim ordering uses volume + OI only (spread unknown until books sampled)
- `_candidate_pool()` sorts by `_prelim_score` (volume_component + oi_component), symbol-tiebroken
- Returns `(pool, overflow)` capped at `candidate_pool` (default 40)
- Overflow markets excluded with reason `candidate_pool`

**Stage 3 — Spread check on pool:**
- For each pool member, `fetch_book()` → `spread_ratio` from L2 top 20 levels
- If `spread_ratio > max_spread_ratio` (default 0.01 = 1%) → excluded with reason `spread`
- Fallback: mark/mid deviation if order book unavailable and `require_order_book=False`

**Stage 4 — Composite liquidity score:**
- `normalize_components()` → volume (log-scaled), open_interest (log-scaled), spread (1 - ratio/ceiling)
- `composite_score()` → weighted sum, clipped [0,1]
- Weights default: volume=0.45, open_interest=0.35, spread=0.20
- Markets sorted by score descending, symbol-tiebroken
- Top `size` (default 10) selected; rest excluded with reason `ranking`

**Survivorship bias note:** The universe is constructed from a single snapshot's candidate pool. Historical replay using today's winners would import survivorship bias — this is why persistent snapshots are critical.

### `connectors/hyperliquid/__init__.py` — `HyperliquidPublicClient`

Read-only public market-data client. Safety boundaries:

- Single endpoint: `POST {base_url}/info`
- No signed trading endpoints constructable/reachable
- Request bodies validated against `ALLOWED_INFO_TYPES` frozenset: `{meta, metaAndAssetCtxs, allMids, l2Book, candleSnapshot}`
- No private key, seed phrase, wallet address, or API credential accepted
- Rate limiter mirrors Hyperliquid's 1200 weight/minute budget
- Endpoints: `fetch_meta()`, `fetch_meta_and_asset_ctxs()`, `fetch_all_mids()`, `fetch_book()`, `fetch_candles()`

## Snapshot Persistence and Storage

### `universe/__init__.py` — `SnapshotStore` class

Writes immutable, auditable universe snapshots to disk:

- `save(snapshot)` → writes `universe_<timestamp>_<snapshot_id>.json` + `latest.json` pointer
- `load_latest()` → returns most recent snapshot or `None`
- `list_snapshots()` → ordered list of snapshot file paths
- `universe_history()` → metadata (snapshot_id, generated_at_ms/utc, symbols) oldest-first
- Content hash: `_snapshot_id()` → SHA-256 of `{generated_at_ms, selected_symbols, selector_config}`, truncated to 16 hex chars

### `data/data_store.py` — `DataStore` class

SQLite-backed store for candles, universe snapshots, and run provenance.

**`universe_snapshots` table:**
- `snapshot_id` TEXT PRIMARY KEY
- `generated_at_ms` INTEGER NOT NULL
- `generated_at_utc` TEXT NOT NULL
- `payload` TEXT NOT NULL (JSON-serialized full snapshot)

**`load_universe_snapshot(snapshot_id)`** → returns parsed snapshot dict or `None`

**`universe_history()`** → list of snapshot metadata oldest-first, used for survivorship-bias audits

### Existing snapshot (verified)

- `var/universe_snapshots/latest.json` — 1 snapshot stored
- `snapshot_id`: `8efd8e1f6ba6398a`
- `generated_at_ms`: `1795994637213` (2026-11-29T23:23:57 UTC)
- `selected_symbols`: `[BTC, ETH, HYPE, ZEC, SOL, XMR, NEAR, XRP, LIT, PUMP]`
- `total_markets_discovered`: 235
- `eligible_after_filters`: 22 (survivorship-biased by construction — only 22/235 candidates passed all Stage-1 filters)
- `excluded_count`: 225
- `candidate_pool_size`: 22 (same as eligible_after_filters — no spread sampling needed since only 22 candidates remained)
- `selector_config`: size=10, min_volume_24h_usd=$5M, min_open_interest_usd=$1M, max_spread_ratio=0.01, weights: volume=0.45, open_interest=0.35, spread=0.20
- `limitations` list: 5 documented limitations (no tick-level depth, OI USD conversion approximation, spread from top 20 L2 only, bounded candidate pool, only 5000 candles historical)
- `provenance`: endpoint, request types, retrieved_at_ms

## Point-in-Time Universe Lookup

### Existing capability

- `SnapshotStore.universe_history()` returns snapshots oldest-first with `generated_at_ms`
- Callers can select the snapshot in force at a given observation time
- `DataStore.universe_history()` mirrors this for SQLite-backed store

### Gap — no automated PIT lookup in CLI or readiness

- No CLI command reconstructs the eligible/selected universe as of an arbitrary timestamp
- `evaluate_readiness()` in `data/readiness.py` attaches provenance from the *latest* snapshot only, with no PIT selection mechanism
- No regression tests for future-snapshot leakage (using a newer snapshot to explain older data)

## CLI Conventions

### `cli.py` — existing commands

| Command | Purpose | Reads API? | Writes? |
|---------|---------|-----------|---------|
| `universe` | Recalculate and print the current universe | Yes (read-only info endpoint) | Persists snapshot to disk |
| `ingest` | Ingest historical candles for symbols/intervals | Yes (candleSnapshot, metaAndAssetCtxs) | Populates SQLite |
| `status` | Print storage inventory | No | — |
| `quality` | Data quality diagnostics | No (reads local SQLite) | — |
| `snapshots` | List preserved universe snapshots | No | — |
| `backfill` | Controlled historical data backfill | Yes (incremental) | Populates SQLite |
| `readiness` | Research-readiness evaluation | No (reads local SQLite + latest snapshot) | — |

**Security boundary:** Every command path leads to `POST /info`. No command places, modifies, cancels, or transfers anything. No wallet, no keys, no order submission.

### Missing CLI capabilities for 4.2.1

- No `point-in-time` command to reconstruct universe as of a given timestamp
- No `funding` investigation command
- No `collection` CLI for explicit user-initiated snapshot capture (currently `cmd_universe` does this but could be more explicit about the "user-initiated" requirement)
- No deterministic hash-verification CLI

## Data Validation and Readiness Reporting

### `data/readiness.py` — `evaluate_readiness()` and `readiness_report()`

**EMA warm-up minimums** (must match Phase 4.1 strategy):
- `1d`: 200 (EMA 200)
- `4h`: 50 (EMA 50)
- `1h`: 20 (EMA 20)

**Readiness statuses** (increasing usability):
1. `insufficient_history` — fewer stored candles than warm-up floor
2. `insufficient_observations` — warm-up met but gaps/duplicates/invalid/stale remain
3. `out_of_sample` — warm-up met but no post-warm-up bars remain for testing
4. `fully_ready` — clean warm-up plus tradeable out-of-sample segment

**Quality flags tracked:** gap_count, missing_bars, duplicate_count, invalid_count, is_stale

**Universe provenance** attached from latest snapshot, enabling traceability

### Gap — no PIT-aware readiness

- `evaluate_readiness()` always reads the latest snapshot, regardless of the observation timestamp
- No mechanism to attach the snapshot that was in force at a given historical time

## Existing Security Tests and API Allowlist

### `connectors/hyperliquid/__init__.py` — allowlist enforcement

- `ALLOWED_INFO_TYPES` frozenset: `{meta, metaAndAssetCtxs, allMids, l2Book, candleSnapshot}`
- `_validate_body()` raises `HyperliquidError` if body type not in allowlist
- Every `_post()` call validates before transmission
- No pathway to signed trading endpoints

### CLI security boundary

- `cmd_universe` → `refresh_universe()` → API calls only through `HyperliquidPublicClient`
- `cmd_ingest` → `ingest_universe_timeframes()` or `ingest_many()` → same client
- `cmd_backfill` → `ingest_candles()` → same client with incremental windowing
- No command accepts private keys, seed phrases, or wallet addresses
- No command constructs order payloads

### Gap — no explicit security tests in the test suite

- No pytest tests verifying that the allowlist is enforced
- No tests confirming no trading endpoints are importable from the connector
- No tests verifying CLI commands refuse to send non-allowed info types

## Summary of Findings

| Area | Status | Gaps |
|------|--------|------|
| Universe discovery/ranking | Complete (`UniverseSelector`, `SelectorConfig`) | No PIT reconstruction CLI; no deterministic hash verification |
| Snapshot persistence | Partially complete (`SnapshotStore` on disk) | No immutability enforcement after save; no duplicate-detection across saves |
| PIT universe lookup | Partial (`universe_history()` oldest-first) | No CLI command; no automated PIT readiness; no future-snapshot leakage tests |
| CLI conventions | Complete (7 commands, read-only only) | No explicit "user-initiated snapshot capture" workflow; no funding investigation CLI |
| Data validation/readiness | Complete (`evaluate_readiness()`) | No PIT-aware readiness; latest-snapshot bias |
| Security tests/API allowlist | Partial (allowlist enforced in code) | No pytest tests for allowlist enforcement; no CLI security tests |
| Historical funding | Not investigated | No feasibility study; connector has no fundingHistory in allowlist |

**Most critical gaps:**
1. No persistent snapshot history before the single existing snapshot (2026-11-29) → all tests are survivorship-biased by construction
2. No CLI point-in-time reconstruction command
3. No deterministic snapshot hash verification tool
4. No funding data feasibility investigation
5. No PIT-aware readiness evaluation
