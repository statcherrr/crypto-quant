# Hyperliquid Quant Research System — Phase 1

Read-only market-data infrastructure for a quantitative research system on
**Hyperliquid perpetual futures**. Phase 1 builds only the foundation: a public
data connector, a dynamic universe selector, validated local storage, config,
and tests. There is **no trading code** in this repository.

```
Primary timeframe .......... 4H   (signal research)
Trend confirmation ......... 1D   (regime/trend filter)
Entry refinement ........... 1H   (execution timing study)
Direction .................. long and short
Mode ....................... research / paper only
Infrastructure budget ...... $0 (public endpoints + local SQLite)
```

## Safety boundaries (read this first)

Phase 1 is read-only **by construction**, not by convention:

- No private keys, seed phrases, wallet addresses, or API trading credentials
  are requested, generated, stored, or used. The config schema has no field
  capable of holding one.
- No wallet connection. No signing library is installed or imported.
- No order submission, modification, cancellation, or account management. The
  connector can only `POST /info` with five documented read-only request types,
  enforced by an allowlist at the single network call site.
- No live execution path and no module that could accidentally become one.
- No public deployment; every command runs locally.

A parametrized static AST scan plus runtime allowlist tests fail the suite if any
of this changes: see [docs/SECURITY_BOUNDARIES.md](docs/SECURITY_BOUNDARIES.md).

## What Phase 1 does

| Capability | Where |
| --- | --- |
| Validated config (no credential fields) | `config/__init__.py` |
| Public read-only connector: meta, asset contexts, mids, L2 book, candles (1H/4H/1D) | `connectors/hyperliquid/` |
| Dynamic top-10 universe from liquidity data, with exclusion audit | `universe/__init__.py` |
| Candle normalization, validation, gap/duplicate/stale detection | `data/__init__.py` |
| SQLite persistence + ingestion provenance | `data/__init__.py`, `data/ingest.py` |
| CLI: `universe`, `ingest`, `status`, `quality`, `snapshots` | `cli.py` |
| Typed models for every payload | `models/__init__.py` |

`research/`, `strategies/`, `backtesting/`, `risk/`, `paper_trading/`, `api/`,
and `dashboard/` are **empty placeholders** (a docstring and `__all__ = []`, no
code). [Phase 2](features/) quantitative feature engineering work begins after Phase 1
review.

## Quick start

Requirements: Python 3.11+ (developed on 3.15), no paid services.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # optional; every setting has a safe default

python3 cli.py universe                  # recalculate + persist the top-10
python3 cli.py ingest --universe         # ingest 1H/4H/1D for selected markets
python3 cli.py status                    # storage inventory + recent runs
python3 cli.py quality --symbol BTC --interval 4h
python3 cli.py snapshots                 # preserved universe snapshots
```

Useful flags: `--json` for machine-readable output, `--universe-size N` to
override the universe size, `--no-baselines` to skip daily-candle baseline
fetches, `--dry-run` to skip snapshot persistence.

Run the tests (fully mocked; no network, no credentials):

```bash
python3 -m pytest -q        # 262 passed
python3 -m ruff check .     # All checks passed!
```

## Directory layout

```
config/                  validated settings (pydantic-settings, HLQ_ env prefix)
connectors/hyperliquid/  read-only public API client
universe/                liquidity scoring, universe snapshots, audit report
data/                    normalization, validation, quality, SQLite store, ingestion
models/                  pydantic models for payloads and snapshots
cli.py                   command-line entry point
tests/                   mocked unit tests + safety scans
docs/                    architecture, data dictionary, connector and test docs
var/                     generated at runtime (DB, snapshots, exports) — git-ignored
```

Local artifacts live under `var/` (`var/market_data.db`,
`var/universe_snapshots/`, `var/exports/`) so they never collide with the
`data/` Python package.

## Configuration

Settings load from environment variables prefixed `HLQ_`, with `__` as the
nested delimiter, and are validated on load (`extra="forbid"`). Examples:

```bash
HLQ_UNIVERSE__SIZE=10
HLQ_UNIVERSE__MIN_VOLUME_24H_USD=5000000
HLQ_STORAGE__DATABASE_PATH=var/market_data.db
```

Defaults: universe size 10, minimum 24h notional volume $5M, minimum open
interest $1M, maximum spread 1%, 1H/4H/1D timeframes, SQLite storage. There is
no environment variable that enables trading, and `mode` accepts only
`research` or `paper`.

## Storage

SQLite via the standard library (zero infrastructure, single file, transactional,
indexed). Three tables: `candles` (idempotent upsert on
`symbol, interval, open_time_ms`), `universe_snapshots` (immutable JSON payload
per selection), and `ingestion_runs` (per-fetch provenance and outcome). JSON is
used only for human-readable exports and universe snapshot files.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — layers, data flow, design decisions
- [docs/HYPERLIQUID_CONNECTOR.md](docs/HYPERLIQUID_CONNECTOR.md) — endpoints, pagination, rate limits
- [docs/UNIVERSE_METHODOLOGY.md](docs/UNIVERSE_METHODOLOGY.md) — scoring, exclusions, limitations
- [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) — every field, table, and unit
- [docs/PHASE_1_TEST_REPORT.md](docs/PHASE_1_TEST_REPORT.md) — test results and coverage map
- [docs/SECURITY_BOUNDARIES.md](docs/SECURITY_BOUNDARIES.md) — the read-only guarantees and how they are enforced

## Known limitations

- Open interest is converted to USD at the current mark price (an approximation,
  not a historical cost basis).
- Spread is measured from top-of-book on a bounded candidate pool, not full depth
  on every market.
- Hyperliquid serves only the most recent ~5000 candles per market, so long-horizon
  volume baselines cannot be rebuilt from the public API.
- Historical universe selection is only as good as the snapshots you have
  collected; backfilling the past is not possible retroactively. This is the
  documented answer to survivorship bias: preserve snapshots from now on and
  replay them.

## Status

Phase 1 foundation: complete and tested (262 tests, clean lint). Strategy,
backtesting, risk, and paper-trading modules are **not implemented** and remain
placeholders pending review.
