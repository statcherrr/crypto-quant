# Architecture — Hyperliquid Crypto Quant Research Terminal

## Overview

This repository implements a quantitative research platform for analyzing
Hyperliquid perpetual futures markets. The system provides institutional-grade
market data ingestion, validated storage (SQLite or PostgreSQL), and an 8-section
dashboard for research analysis. The platform is **research/paper-trading only**
— no live execution, no wallet connections, no private key handling.

Architectural philosophy: every design choice is judged by *can a researcher
reproduce this decision six months from now?* The codebase is structured in
layers with downward-facing dependencies, narrow interfaces, and strict
fail-closed safety boundaries.

## Technology Stack

```text
Frontend:         HTML5, vanilla JavaScript, DM Sans font, institutional dark theme
API Server:       Python stdlib http.server, psycopg3 (PostgreSQL), sqlite3 (local dev)
Database:         SQLite (local development) / PostgreSQL (Supabase, production)
Config:           Pydantic-settings with HLQ_ env prefix, validated on load, extra="forbid"
Data Pipeline:    Hyperliquid public API → normalization/validation → storage
Deployment:       https://hyperliquid-quant.vercel.app (static serve from project root)
```

## Backend Detection

The system auto-detects the backend based on environment:

- `DATABASE_URL` or `HLQ_STORAGE__DATABASE_URL` set → **PostgreSQL** (production/Render)
- Neither set → **SQLite** (local development)

## Configuration

Settings load from environment variables prefixed `HLQ_`, with `__` as the nested
delimiter. All settings are validated on load; `extra="forbid"` means a typo
fails loudly instead of silently falling back to a default.

Key invariants enforced:
- `mode ∈ {research, paper}` — only these two modes are accepted
- Score weights sum to 1.0
- https-only base URL
- Synchronized refresh intervals per timeframe

No credential fields exist in the configuration schema.

### Environment Variables

| Variable | Default | Description |
|---|---|---|
| `HLQ_MODE` | `research` | Operating mode: `research` or `paper` |
| `HLQ_EXCHANGE__TESTNET` | `false` | Use testnet base URL |
| `HLQ_EXCHANGE__TIMEOUT_SECONDS` | `15` | Per-request HTTP timeout |
| `HLQ_UNIVERSE__SIZE` | `10` | Number of markets in universe |
| `HLQ_UNIVERSE__MIN_VOLUME_24H_USD` | `5000000` | Minimum 24h notional volume |
| `HLQ_UNIVERSE__MIN_OPEN_INTEREST_USD` | `1000000` | Minimum open interest in USD |
| `HLQ_STORAGE__DATABASE_PATH` | `var/market_data.db` | SQLite path (local dev only) |
| `HLQ_STORAGE__DATABASE_URL` | _(set for PG)_ | PostgreSQL connection string |
| `HLQ_LOGGING__LEVEL` | `INFO` | Root logging level |

**.env.example** contains placeholders only — do not commit real credentials.

## Data Store

Three tables persist data:

| Table | Description |
|---|---|
| `candles` | Idempotent candle storage (symbol, interval, open_time_ms PK) |
| `universe_snapshots` | Auditable universe selection snapshots |
| `ingestion_runs` | Per-fetch provenance and outcome ledger |

## API Endpoints

| Endpoint | Description |
|---|---|
| `GET /api/health` | Liveness check — always 200, process OK |
| `GET /api/ready` | Readiness check — 200 when DB reachable and schema initialized |
| `GET /api/status` | Inventory summary: total_runs, recent_runs, top_candles, counts, mode |

## Key Design Decisions

| Decision | Why |
|---|---|
| **SQLite over JSON or Postgres** (local dev) | Zero infrastructure and $0 budget; single file, ACID, real indexes, primary key gives free idempotency |
| **PostgreSQL / Supabase** (production) | Persistent storage with SSL for deployment; auto-detected via `DATABASE_URL` |
| **Absolute paths under `var/`** | Keeps mutable artifacts separate and git-ignorable; avoids collision with `data/` package |
| **Connector allowlist at one call site** | One chokepoint to audit; fails closed on unknown request types |
| **Pure selector, injected inputs** | Scoring function is testable without HTTP; service controls which markets get expensive fetches |
| **Exclusions carry stage + reason** | Every drop is recorded so thresholds can be tuned against evidence |
| **Snapshot per selection, content-hashed `snapshot_id`** | Reproducibility and survivorship-bias control; identical inputs produce identical ids |
| **Reject rather than repair bad candles** | Silently fixing a bad bar corrupts every downstream backtest; rejection is visible and counted |
| **`httpx` rather than `requests`** | Already present; timeout and transport-level mocks (`MockTransport`) are cleaner |

## Extension Points (Implemented or Planned)

The following modules exist or are planned:

- `config/` — Pydantic-settings configuration tree with validated schema
- `connectors/hyperliquid/` — Read-only `httpx` wrapper around `POST /info`
- `universe/` — `UniverseSelector.evaluate` with snapshot storage
- `data/` — Validation/normalization pure functions + `DataStore` persistence
- `models/` — Pydantic v2 boundary models (Candle, PerpMarket, etc.)
- `research/` — Feature construction and studies over stored candles *(placeholder)*
- `strategies/` — Signal generation on 4H with 1D trend confirmation *(placeholder)*
- `backtesting/` — Event-driven replay that reads `universe_snapshots` *(placeholder)*
- `risk/` — Position sizing, drawdown and exposure limits *(research values only)*
- `paper_trading/` — Simulated fills against historical book snapshots *(placeholder, no execution)*
- `api/` — REST API server with `/api/health`, `/api/ready`, `/api/status` endpoints
- `dashboard/` — 8-section SPA with API integration and 15-second periodic refresh

## Data Flow

1. **Universe refresh** (`IngestionService.refresh_universe`)
   `metaAndAssetCtxs` → `allMids` → bounded `l2Book` sample →
   `UniverseSelector.evaluate` → snapshot written to `var/universe_snapshots/`
   and `universe_snapshots` table.

2. **Candle ingestion** (`ingest_candles` / `ingest_many` /
   `ingest_universe_timeframes`)
   `candleSnapshot` pages → normalize → validate → `INSERT OR REPLACE` on
   `(symbol, interval, open_time_ms)` → `ingestion_runs` row with
   requested/stored/rejected counts → quality report for the CLI.

3. **Inspection** (`/api/status`, dashboard)
   Reads only from the store; no network calls beyond the initial data pipeline.

4. **Dashboard** — 8 sections (Overview, Markets, Strategies, Regimes,
   Paper Trading, Research, Risk, System) auto-refresh every 15 seconds from
   `/api/status`.

## Safety Boundaries (Verified)

The following guarantees are proven by the test suite on every run:

- **No credentials**: `config.Settings` and its sub-models contain no field
  capable of holding a secret; `SettingsConfigDict(extra="forbid")` refuses
  unknown environment keys. `HyperliquidPublicClient` has no key/secret/wallet
  parameters.

- **No wallet connection/signing**: No signing library is installed or imported.
  The client's entire public surface consists of read-only methods only.

- **No order submission**: Every network call goes through
  `HyperliquidPublicClient._post`, which enforces a fail-closed allowlist of
  allowed info request types (`meta`, `metaAndAssetCtxs`, `allMids`, `l2Book`,
  `candleSnapshot`). The `/exchange` endpoint is never constructed.

- **No live execution mode**: `Settings.mode` accepts only `research` or `paper`;
  a post-validator raises for anything else. No code path could trade even if
  credentials existed.

- **Read-only data handling**: Ingestion rejects malformed candles rather than
  repairing them; the rejection count is recorded in `ingestion_runs.rejected`.

Verification: `python3 -m pytest tests/test_safety.py -q` → 82 passed.

## What These Guarantees Do NOT Cover

- Network-level attacks (TLS verification is `httpx`'s default; no certificate pinning)
- Dependency compromise (third-party packages are trusted)
- Someone deliberately adding execution code (the scans make this loud and obvious;
  a reviewer must update the expected allowlist for such a change to pass)

## Historical Phases

This repository has evolved through multiple phases. Earlier documentation
(Phase 1 through Phase 7) documented incremental additions to the system. The
current codebase incorporates learning and architecture from all phases, but the
implementation is verified against the current verified state described above.

Historical reports and phase certifications are preserved in `docs/` with clear
distinction from the current verified implementation. See the individual phase
reports for historical detail.