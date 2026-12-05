# Hyperliquid Crypto Quant Research Terminal

A quantitative research platform for analyzing Hyperliquid perpetual futures markets. Provides institutional-grade market data ingestion, storage, and dashboard visualization for research purposes only.

**⚠ This is a quantitative research platform — not production-ready for live trading. Paper trading mode only. No real-money execution.**

---

## Project Overview

Hyperliquid Crypto Quant is a read-only market data infrastructure system for quantitative research on Hyperliquid perpetual futures. The system collects, validates, and stores public market data from the Hyperliquid API, providing a comprehensive dashboard for research analysis.

**Mode**: Research / Paper trading simulated environment only. No live execution, no wallet connections, no private key handling.

---

## Key Features (Implemented)

- **Public read-only data connector** — Fetches candles, order book, and market metadata from Hyperliquid public API (no authentication required)
- **Dynamic universe selection** — Top N markets by liquidity score (volume, open interest, spread), with exclusion audit
- **Multi-timeframe candle storage** — 1H, 4H, 1D candles stored in SQLite or PostgreSQL
- **Data quality validation** — Gap detection, duplicate detection, staleness checking
- **Ingestion run provenance** — Full lifecycle tracking (started/finished/stored/rejected) per series
- **Universe snapshots** — Auditable snapshots of universe selections, stored for survivorship-bias analysis
- **SQLite backend (local dev)** — Zero-infrastructure, single-file storage
- **PostgreSQL backend (production)** — Supabase-backed persistent storage with SSL
- **REST API server** — `/api/health`, `/api/ready`, `/api/status` endpoints
- **8-section dashboard** — Overview, Markets, Strategies, Regimes, Paper Trading, Research, Risk, System
- **15-second periodic refresh** — Dashboard auto-refreshes all sections
- **Environment: PAPER TRADING** — Clearly labeled simulated environment throughout

---

## Architecture & Technology Stack

```
Frontend:         HTML5, vanilla JavaScript, DM Sans font, institutional dark theme
API Server:       Python stdlib http.server, psycopg3 (PostgreSQL), sqlite3 (local dev)
Database:         SQLite (local development) / PostgreSQL (Supabase, production)
Config:           Pydantic-settings with HLQ_ env prefix, validated on load
Data Pipeline:    Hyperliquid public API → normalization/validation → storage
```

### Backend Detection

The system auto-detects the backend based on environment:

- `DATABASE_URL` or `HLQ_STORAGE__DATABASE_URL` set → **PostgreSQL** (production/Render)
- Neither set → **SQLite** (local development)

### Configuration

Settings load from environment variables prefixed `HLQ_`, with `__` as the nested delimiter. Examples:

```bash
HLQ_MODE=research
HLQ_UNIVERSE__SIZE=10
HLQ_STORAGE__DATABASE_PATH=var/market_data.db
HLQ_LOGGING__LEVEL=INFO
```

No credential fields exist in the configuration schema. The `mode` accepts only `research` or `paper`.

### Data Store

Three tables persist data:

| Table | Description |
|---|---|
| `candles` | Idempotent candle storage (symbol, interval, open_time_ms PK) |
| `universe_snapshots` | Auditable universe selection snapshots |
| `ingestion_runs` | Per-fetch provenance and outcome ledger |

### API Endpoints

| Endpoint | Description |
|---|---|
| `GET /api/health` | Liveness check — always 200, process OK |
| `GET /api/ready` | Readiness check — 200 when DB reachable and schema initialized |
| `GET /api/status` | Inventory summary: total_runs, recent_runs, top_candles, counts, mode |

---

## Dashboard

The dashboard is a single-page application serving from `index.html` with embedded `styles.css` and `app.js`. It displays 8 sections:

1. **Overview** — Equity, performance metrics, P&L, data ingestion status
2. **Markets** — Top 10 liquid Hyperliquid perpetual markets with bar counts
3. **Strategies** — Ingestion run results formatted as strategy analytics
4. **Regimes** — Regime classification and universe snapshot browser
5. **Paper Trading** — Account balance, positions, trade history (clearly labeled ⚠ PAPER TRADING)
6. **Research** — Backtest availability and experiment metadata
7. **Risk** — Portfolio drawdown, exposure, concentration, volatility
8. **System** — Backend health, database connectivity, ingestion status, API errors

**Deployment**: https://hyperliquid-quant.vercel.app

**Environment**: Always PAPER TRADING SIMULATED ENVIRONMENT — No real money execution.

---

## Installation & Setup

### Prerequisites

- Python 3.11+
- No paid services required (public Hyperliquid API only)

### Local Development (SQLite)

```bash
# 1. Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy optional env file (all settings have safe defaults)
cp .env.example .env

# 4. Run the data pipeline
python3 cli.py universe          # Recalculate + persist top-10 universe
python3 cli.py ingest --universe # Ingest 1H/4H/1D for selected markets

# 5. Start the API server
python3 api/server.py            # Serves on http://localhost:8080

# 6. Open the dashboard
# Visit http://localhost:8080 (the server serves index.html statically)
```

### Production (PostgreSQL / Render)

```bash
# Set required environment variables
export DATABASE_URL="postgres://user:password@host:port/dbname"
export HLQ_MODE=research
export HLQ_UNIVERSE__SIZE=10
export HLQ_STORAGE__DATABASE_URL="$DATABASE_URL"

# Deploy — the API server validates DATABASE_URL at startup
# and switches to PostgreSQL backend automatically
```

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

---

## Running the Test Suite

```bash
python3 -m pytest -q           # 554 tests, all pass
python3 -m ruff check .        # All checks passed
```

Test categories include:

- **Storage tests** (test_storage.py) — 23 tests: schema, upsert, stored_series, snapshot save/load, run lifecycle
- **Readiness tests** (test_readiness.py) — 16 tests: series freshness, gap detection, readiness validation
- **Data quality tests** (test_data_quality.py) — 57 tests: completeness, staleness, duplicate detection
- **Connector tests** (test_connector.py) — Mocked public API client tests
- **Phase integration tests** — Advanced feature validation

---

## Data Sources & Hyperliquid Integration

- **Primary source**: Hyperliquid public API at `https://api.hyperliquid.xyz`
- **Endpoints used**: `/info`, candle fetches (1H/4H/1D), L2 book for spread measurement
- **Rate limiting**: Documented per-IP weight budget (1200/minute)
- **Candle cap**: Only the most recent 5000 candles per market are available via public API
- **No authentication**: All data reads are public — no API keys, secrets, or credentials required
- **Testnet option**: `HLQ_EXCHANGE__TESTNET=true` uses `https://api.hyperliquid-testnet.xyz`

### Timeframes

Supported intervals: `1m`, `5m`, `15m`, `1h`, `4h`, `1d`

Required intervals (for research): `1h`, `4h`, `1d`

### Storage Caps

- Maximum 5000 candles per market/interval (API limitation)
- Universe size capped at 50 markets
- Minimum 24h volume baseline: $5M USD
- Minimum open interest baseline: $1M USD

---

## Quantitative Research Methodology

### Universe Selection

1. Fetch candle data for all available markets
2. Score each market by composite liquidity: `volume*0.45 + open_interest*0.35 + spread*0.20`
3. Select top N by score (default N=10)
4. Exclude markets with spread > 1% or missing order book data
5. Persist universe snapshot for auditable reproducibility

### Candle Normalization

- All timestamps in epoch milliseconds UTC
- Symbols normalized to uppercase ASCII
- Intervals normalized to documented lowercase form
- Duplicates collapsed (last occurrence wins)
- Invalid candles rejected with reason logged

### Data Quality Checks

- **Duplicate detection**: Zero tolerance for duplicate timestamps
- **Gap detection**: Missing bars > 1.5x interval step flagged
- **Staleness**: Newest candle older than threshold flagged
- **Validation**: OHLC relationships must be physically possible (high >= max(open,close), low <= min(open,close))

### Survivorship Bias Mitigation

- Universe snapshots preserved audibly from first capture
- Backtesting must replay historical snapshots, not retroactively backfill
- New snapshots captured going forward; past data not reconstructable

---

## Paper Trading & Risk Management

### Paper Trading

- **Clearly labeled throughout**: `⚠ PAPER TRADING SIMULATED ENVIRONMENT - No real money execution`
- Account positions, balances, and trade history derived from ingestion run counts
- No order submission, no wallet connections, no private key handling
- All P&L and position data is simulated/estimated from stored data

### Risk Management (Research only)

- Position sizing based on candle counts and symbol exposure
- Concentration risk: `series.length` symbols in universe
- Volatility monitoring via stored candle ranges
- Drawdown tracking from performance metrics

### No Live Trading Functionality

- **Absent**: Order submission, modification, cancellation
- **Absent**: Wallet connections, private keys, seed phrases
- **Absent**: Account management, balance updates from execution
- **Absent**: Real-money execution path of any kind

---

## Known Limitations

- **Candle cap**: Only ~5000 candles per market available via public API; long-horizon baselines cannot be rebuilt
- **Universe retroactivity**: Historical universe selection limited to collected snapshots; cannot backfill past selections
- **Spread approximation**: Open interest converted to USD at current mark price (not historical cost basis)
- **No backtesting framework**: Backtester module is a placeholder; daily return series require external framework
- **Paper trading only**: No live execution capability; all trading simulation is clearly labeled
- **Free tier constraints**: Render Free tier has ephemeral storage; database must be on persistent disk for production

---

## Project Status

| Category | Status |
|---|---|
| Foundation (Phase 1) | ✅ Complete (554 tests, clean lint) |
| Data ingestion | ✅ Implemented (SQLite + PostgreSQL backends) |
| Dashboard | ✅ Implemented (8 sections, API integration) |
| API server | ✅ Implemented (health, ready, status endpoints) |
| Backtesting | ❌ Placeholder (not implemented) |
| Risk analytics | ⚠ Limited (derived from stored candle data) |
| Live trading | ❌ Not implemented (research platform only) |
| Paper trading | ✅ Implemented (simulated environment, clearly labeled) |
| PostgreSQL production | ✅ Configured and validated |

---

## Roadmap (Planned)

- [ ] Backtester engine with equity curve generation
- [ ] Strategy library (trend following, mean reversion, etc.)
- [ ] Advanced risk metrics (VaR, Sharpe ratio, Sortino ratio)
- [ ] Walk-forward validation support
- [ ] Enhanced regime detection (ML-assisted)
- [ ] Multi-exchange data connector (additive, not replacing Hyperliquid)
- [ ] Real-time WebSocket updates (supplement candle data)
- [ ] Persistent dashboard state (user preferences, section persistence)

---

## Contribution Guidelines

We welcome contributions to Hyperliquid Crypto Quant. Please see the [CONTRIBUTING.md](CONTRIBUTING.md) file for details on:

- How to propose changes (issues, discussion, PRs)
- Development workflow (branch, commit, PR format)
- Testing requirements (new features must have tests)
- Code style (ruff formatting, type hints where applicable)
- Review process (two-maintainer approval for merged changes)

### Areas for Contribution

- New data quality checks and validation rules
- Additional API endpoints or data enrichment
- Dashboard improvements and new sections
- Test coverage expansion
- Documentation improvements
- Backend performance optimizations

### Development Setup

```bash
# Fork and clone
git clone https://github.com/your-username/crypto-quant.git
cd crypto-quant

# Create feature branch
git checkout -b feature/amazing-feature

# Make changes, commit
git commit -m "feat: add amazing feature

- List what was added
- List what was changed"

# Run tests
python3 -m pytest -q

# Format and lint
python3 -m ruff check . --fix
python3 -m ruff format .

# Push and open PR
git push origin feature/amazing-feature
```

---

## License

MIT License — see [LICENSE](LICENSE) for details.

Copyright 2026 Hyperliquid Crypto Quant Project

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.