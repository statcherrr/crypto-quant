# Contributing to Hyperliquid Crypto Quant

We welcome contributions to Hyperliquid Crypto Quant. Please read the following
guidelines before opening a pull request.

## Development Workflow

1. **Fork and clone**

   ```bash
   git clone https://github.com/your-username/crypto-quant.git
   cd crypto-quant
   ```

2. **Create a feature branch**

   ```bash
   git checkout -b feature/amazing-feature
   ```

3. **Make changes, commit**

   ```bash
   git commit -m "feat: add amazing feature

   - List what was added
   - List what was changed"
   ```

4. **Run tests**

   ```bash
   python3 -m pytest -q
   ```

   All 554 tests must pass before a PR can be merged.

5. **Format and lint**

   ```bash
   python3 -m ruff check . --fix
   python3 -m ruff format .
   ```

   All checks must pass. The project uses ruff for linting and formatting.

6. **Push and open PR**

   ```bash
   git push origin feature/amazing-feature
   ```

   Open a pull request against the `main` branch. PRs require two-maintainer
   approval for merged changes.

## Areas for Contribution

New contributions are encouraged in these areas:

- **New data quality checks and validation rules** — Extend the existing
  quality validation suite with additional rules for candle integrity.
- **Additional API endpoints or data enrichment** — Add new read-only endpoints
  or enrich existing ones with additional market metadata.
- **Dashboard improvements and new sections** — Extend the 8-section SPA with
  new visualizations or functionality.
- **Test coverage expansion** — Add new test cases, especially for edge cases
  in data validation, backend switching, and safety boundaries.
- **Documentation improvements** — Update README, architecture docs, or safety
  boundaries to reflect current implementation accurately.
- **Backend performance optimizations** — Optimize SQLite or PostgreSQL query
  performance, or add connection pooling.
- **Research feature development** — Implement the placeholder modules:
  `research/`, `strategies/`, `backtesting/`, `risk/` with proper
  research-grade implementations (no live execution).

## Development Setup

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

## Testing Requirements

New features must have tests. The test suite is categorized as:

- **Storage tests** (`test_storage.py`) — schema, upsert, stored_series,
  snapshot save/load, run lifecycle
- **Readiness tests** (`test_readiness.py`) — series freshness, gap detection,
  readiness validation
- **Data quality tests** (`test_data_quality.py`) — completeness, staleness,
  duplicate detection
- **Connector tests** (`test_connector.py`) — Mocked public API client tests
- **Safety tests** (`test_safety.py`) — No credentials, no signing, no order
  submission, read-only enforcement (82 tests, all must pass)

Run the full suite with:

```bash
python3 -m pytest -q           # 554 tests, all pass
python3 -m ruff check .        # All checks passed
```

## Pull Request Process

1. Ensure all tests pass (`python3 -m pytest -q`)
2. Ensure ruff passes (`python3 -m ruff check . --fix`)
3. Ensure ruff format passes (`python3 -m ruff format .`)
4. Fill the PR template with:
   - Clear description of the change
   - Motivation and context
   - List of files modified
   - How the change was tested
   - Any relevant screenshots
5. Address reviewer feedback promptly
2-maintainer approval required for merge

## Code Style

- Use Python 3.11+ type hints where applicable
- Follow the existing code style (verified by `ruff format`)
- All new public functions and classes must have docstrings
- Use Pydantic v2 models for data boundaries
- Keep the `extra="forbid"` policy on all Settings models
- Never add credential fields to the configuration schema
- Maintain fail-closed safety boundaries

## License

By contributing to Hyperliquid Crypto Quant, you agree that your contributions
will be licensed under the MIT License found in the `LICENSE` file.

Copyright 2026 Hyperliquid Crypto Quant Project