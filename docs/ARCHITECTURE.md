# Architecture — Phase 1

## Purpose

Phase 1 delivers the substrate a quantitative research system needs before any
strategy exists: a trustworthy read-only market-data feed, a defensible universe
of liquid perpetual markets, validated local storage, and an auditable record of
both. Every design choice below is judged by one standard — *can a researcher
reproduce this decision six months from now?*

## Layer diagram

```
             ┌───────────────────────────────────────────────┐
             │                    cli.py                     │
             │  universe · ingest · status · quality · snaps  │
             └───────────────┬───────────────────────────────┘
                             │ wires settings + services
      ┌──────────────────────┼───────────────────────────┐
      │                      │                           │
┌─────▼──────┐      ┌────────▼────────┐        ┌─────────▼────────┐
│  config/   │      │  data/ingest.py │        │ universe/        │
│ validated  │─────▶│ IngestionService│───────▶│ UniverseSelector │
│  settings  │      └───┬─────────┬───┘        │ SnapshotStore    │
└────────────┘          │         │            └────────┬─────────┘
                        │         │                     │
             ┌──────────▼──┐  ┌───▼──────────┐   ┌──────▼─────────┐
             │connectors/  │  │ data/        │   │ models/        │
             │hyperliquid  │  │ DataStore    │   │ pydantic types │
             │ (read-only) │  │ validation   │   └────────────────┘
             └──────┬──────┘  └───┬──────────┘
                    │             │
             HTTPS POST /info   SQLite file (var/)
```

Dependencies point downward only. The connector knows nothing about storage or
scoring; storage knows nothing about HTTP; the selector is a pure function of
payloads it is handed.

## Modules

### `config/`

A `pydantic-settings` tree (`Settings` → `ExchangeConfig`, `DataConfig`,
`UniverseConfig`, `StorageConfig`, `LoggingConfig`) loaded from `HLQ_*`
environment variables and `.env`, with `extra="forbid"` so a typo fails loudly
instead of silently falling back to a default. Validators enforce the
cross-field invariants that matter: synchronized refresh intervals per
timeframe, score weights that sum to 1.0, https-only base URL, and
`mode ∈ {research, paper}`.

There is deliberately **no** field for keys, secrets, wallets, or account
identifiers. `load_settings()` accepts overrides for tests and CLI flags;
`ensure_data_dirs()` creates the `var/` tree.

### `connectors/hyperliquid/`

`HyperliquidPublicClient` is a thin `httpx` wrapper around the single public
endpoint `POST /info`. Read-only-ness is enforced at the only network call site
(`_post`): the request body's `type` must be in `ALLOWED_INFO_TYPES`
(`meta`, `metaAndAssetCtxs`, `allMids`, `l2Book`, `candleSnapshot`), otherwise
it raises before any socket is opened. A `RateLimiter` budgets the documented
1200 weight/minute, and a retry loop with exponential backoff plus jitter
handles 429/5xx and transport errors.

Public surface: `fetch_meta`, `fetch_meta_and_asset_ctxs`, `fetch_all_mids`,
`fetch_book`, `fetch_candles`, `health_check`, `close`. No order, cancel, or
transfer method exists — the safety test asserts the exact set.

See [HYPERLIQUID_CONNECTOR.md](HYPERLIQUID_CONNECTOR.md).

### `universe/`

`UniverseSelector.evaluate(market_data, mids, books=…, volume_baselines=…)` is a
pure function returning a JSON-serializable snapshot dict: discovery, hard
eligibility, a bounded order-book candidate pool, a composite liquidity score,
optional volume-spike discounting, ranking, and a per-exclusion audit trail with
a `stage` and human-readable `reason` for every market left out.

`stage_one_symbols()` exposes the pool the ingestion service needs to sample
books and baselines *before* scoring, so the expensive fetches are bounded
(default 40 markets, not all of them).

`SnapshotStore` writes each snapshot to `var/universe_snapshots/` as an
immutable JSON file, and the DB keeps an indexed history. Snapshot files are the
survivorship-bias defense: a backtest can be told exactly which markets were
eligible on a given date instead of being handed today's winners.

Scoring details and limitations: [UNIVERSE_METHODOLOGY.md](UNIVERSE_METHODOLOGY.md).

### `data/`

Two responsibilities, kept separate:

- **Validation/normalization** — pure functions: `normalize_symbol`,
  `normalize_interval`, `to_ms`, `validate_candle`, `normalize_candles`,
  `find_duplicates`, `find_gaps`, `find_stale`, `quality_report`. They take raw
  exchange rows (`t`, `T`, `o`, `h`, `l`, `c`, `v`, `n` strings) and return
  typed dict rows with UTC epoch-ms timestamps, rejecting — not repairing —
  impossible bars (non-positive prices, `high < low`, `high < open/close`,
  out-of-order or duplicate timestamps).
- **Persistence** — `DataStore` owns a SQLite file and the three tables.

`data/ingest.py` orchestrates: fetch → normalize → validate → upsert → record a
provenance run → return a quality report. It depends on a narrow
`MarketDataClient` protocol (five read-only methods), which is what makes the
mocked tests possible.

### `models/`

Pydantic v2 models used at boundaries: `Candle` (with OHLC consistency
validation), `PerpMarket`, `AssetContext` (aliases mirror the exchange's
camelCase payload and coerce numeric strings), `LiquidityMetrics`, `Exclusion`,
`UniverseSnapshot`, `BookLevel`, `OrderBook`, `DataProvenance`. Nothing here
models orders, positions, or account state.

## Data flow

1. **Universe refresh** (`IngestionService.refresh_universe`)
   `metaAndAssetCtxs` → `allMids` → bounded `l2Book` sample → optional daily
   `candleSnapshot` baselines → `UniverseSelector.evaluate` → snapshot written
   to `var/universe_snapshots/` and `universe_snapshots` table.
2. **Candle ingestion** (`ingest_candles` / `ingest_many` /
   `ingest_universe_timeframes`)
   `candleSnapshot` pages → normalize → validate → `INSERT OR REPLACE` on
   `(symbol, interval, open_time_ms)` → `ingestion_runs` row with
   requested/stored/rejected counts → quality report for the CLI.
3. **Inspection** (`status`, `quality`, `snapshots`)
   Reads only from the local store; no network calls.

## Key design decisions

| Decision | Why |
| --- | --- |
| **SQLite** over JSON or Postgres | Zero infrastructure and $0 budget; single file, ACID, real indexes, primary key gives free idempotency. JSON is kept for exports and immutable snapshots where append-only readability matters more than query speed. Postgres was available locally but required credentials we do not have and do not need. |
| **Absolute paths under `var/`** | The project needs a `data/` *package*; a `data/` database directory would collide. `var/` keeps mutable artifacts separate and git-ignorable. |
| **Connector allowlist at one call site** | One chokepoint to audit instead of "no one calls `/exchange`" discipline. It fails closed on unknown request types. |
| **Pure selector, injected inputs** | The scoring function is testable without HTTP, and the service controls which markets get expensive book/baseline fetches. |
| **Exclusions carry stage + reason** | A universe that quietly shrinks is unfalsifiable. Every drop is recorded, so thresholds can be tuned against evidence. |
| **Snapshot per selection, content-hashed `snapshot_id`** | Reproducibility and survivorship-bias control; identical inputs produce identical ids. |
| **Reject rather than repair bad candles** | Silently fixing a bad bar corrupts every downstream backtest; the rejection is counted in `ingestion_runs.rejected`. |
| **`httpx` rather than `requests`** | Already present in the environment; timeout and transport-level mocks (`MockTransport`) are cleaner. |

## Extension points (not implemented in Phase 1)

The placeholders exist so the next phases have an obvious home, and so the
safety scan can prove they are still empty:

- `research/` — feature construction and studies over stored candles.
- `strategies/` — signal generation on 4H with 1D trend confirmation.
- `backtesting/` — event-driven replay that reads `universe_snapshots` instead
  of a hardcoded symbol list.
- `risk/` — position sizing, drawdown and exposure limits (research values only).
- `paper_trading/` — simulated fills against historical book snapshots; no
  signing, no exchange credentials.
- `api/`, `dashboard/` — local-only read views over the store.

None of them exist yet. Phase 1 stops at the data boundary on purpose.
