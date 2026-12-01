# Phase 1 Test Report

Environment and results captured on this build.

```
Platform ........... macOS (darwin), Python 3.15.2
pytest ............. 9.2.0
ruff ............... 0.17.5
Network ............ not used by any test (httpx MockTransport + fake clients)
Credentials ........ none used, none required
Result ............. 262 passed, 0 failed, 0 skipped, 0 errors (0.71s)
Lint ............... ruff check . -> All checks passed!
```

## Suite composition

| File | Tests | Covers |
| --- | ---: | --- |
| `tests/test_config.py` | 22 | Defaults, env/`.env` loading, `HLQ_` prefix and `__` nesting, `extra="forbid"`, weight-sum validator, timeframe validator, https guard, `mode` restriction, directory creation, absence of credential fields |
| `tests/test_connector.py` | 33 | Allowlist refusal, `/info`-only URL, interval aliases, meta/metaAndAssetCtxs normalization (incl. length mismatch padding), mid parsing, book parsing and spread, candle normalization, pagination and cursor advance, 5000-cap, retry/backoff on 429/5xx, non-retryable 4xx, invalid JSON, rate-limiter budget, `health_check` |
| `tests/test_data_quality.py` | 49 | Symbol/interval normalization, `to_ms` for ms/s/ISO inputs, every `validate_candle` rule, duplicate/gap/stale detection, `quality_report` shape, rejection counting |
| `tests/test_storage.py` | 18 | Schema creation, idempotent upsert, ordering and limits on load, counts, `stored_series`, snapshot save/load/history, run lifecycle incl. error rows, summary |
| `tests/test_models.py` | 17 | Candle OHLC invariants, symbol normalization, `AssetContext` camelCase aliases and numeric-string coercion, LiquidityMetrics bounds, snapshot required fields, OrderBook derived values, provenance defaults |
| `tests/test_universe.py` | 28 | Eligibility exclusions and reasons, price-deviation guard, candidate-pool cap, spread gating with/without books, score components and weights, spike discount, deterministic tie-break, snapshot completeness and JSON-serializability, audit rendering, Stage-1 pool == Stage-2 pool |
| `tests/test_ingest.py` | 13 | Baseline median math and insufficiency, refresh universe snapshot persistence, book-failure isolation, baseline computation and spike discounting, candle ingest counts/provenance, per-symbol failure isolation, multi-timeframe ingest |
| `tests/test_safety.py` | 82 | Static AST scans (forbidden identifiers, endpoint literals, URL literals, signing imports, credential patterns, network code outside the connector) + runtime allowlist, client surface, constructor signature, placeholder emptiness |
| **Total** | **262** | |

All network access is mocked: the connector tests inject
`httpx.Client(transport=httpx.MockTransport(handler))`, and ingestion tests use a
`FakeClient` implementing only the read-only `MarketDataClient` protocol. No test
requires an API key, a wallet, or connectivity.

## Notable test design points

- **Determinism.** `UniverseSelector.evaluate` accepts `generated_at_ms`, so
  snapshot ids are reproducible; tests assert exact symbols, ranks, and reasons.
- **Failure isolation is tested, not assumed.**
  `test_refresh_universe_survives_book_failure` makes one book raise and asserts
  the other market is still selected and the failure is recorded as an exclusion
  reason. `ingest_many` is tested the same way per symbol.
- **The safety scan guards itself.** `test_source_files_were_found` fails if the
  file walk finds fewer than 10 files, so the parametrized scans cannot pass
  vacuously.
- **Pagination is asserted on the request bodies**, not just the returned bars:
  the second request's `startTime` must exceed the first.

## Bugs found and fixed during Phase 1 verification

These surfaced while getting the suite green, and are recorded because each was a
real defect rather than a test bug:

1. **`daily_notional_baseline` received raw exchange rows.** The ingestion service
   passed `c`/`v` rows directly, so `close`/`volume` lookups yielded nothing and
   no volume baseline was ever produced against the live API. Fixed by
   normalizing the daily candles before computing the baseline. Now covered by
   `test_baselines_are_computed_and_discount_spikes`.
2. **`AssetContext` ignored exchange field names.** Fields were snake_case with
   no aliases, so `dayNtlVlm`/`openInterest`/`markPx` fell into `extra` and every
   value kept its default `0.0`/`None`. Fixed with exchange aliases plus
   `populate_by_name=True` and per-field numeric-string coercion.
3. **Two different candidate-pool orderings.** `evaluate` ranked the pool by the
   log-scaled prelim score while `stage_one_symbols` used a raw
   `(volume, oi)` tuple. A market could therefore receive a book sample yet not
   be scored (or be scored with no book), silently shrinking the universe. Both
   now share `_candidate_pool()`, with a symbol tie-break for reproducibility.
4. **The selector could not read a raw `l2Book` payload.** Only the connector's
   parsed dict (`best_bid`/`best_ask`/`spread_ratio`) was understood. Fixed by
   parsing `levels` directly, so either shape works.
5. **Candle pagination did not advance reliably.** The cursor/time-range handling
   could re-request the same window; fixed by advancing past the newest bar,
   stopping on short pages or no forward progress, and deduping by open time.

## Live smoke test (manual, read-only)

A single end-to-end run against the public API was performed to confirm the
mocked suite matches reality. Every request was an unauthenticated `POST /info`.

```
python3 cli.py universe --dry-run --no-baselines
  235 markets discovered, 22 eligible, 22 books sampled, 10 selected
  BTC, ETH, HYPE, ZEC, SOL, XMR, NEAR, XRP, LIT, PUMP
  exclusions rendered with real values, e.g.
    ATOM [eligibility] 24h volume $660,815 < $5,000,000

python3 cli.py ingest --symbols BTC --timeframes 1h 4h 1d --limit 60
  OK BTC 1h bars=60 rejected=0 gaps=0 last=2026-11-29T23:00:00Z
  OK BTC 4h bars=60 rejected=0 gaps=0 last=2026-11-29T20:00:00Z
  OK BTC 1d bars=60 rejected=0 gaps=0 last=2026-11-29T00:00:00Z

python3 cli.py status
  candles=180, ingestion_runs=3, series ranges correct

python3 cli.py quality --symbol BTC --interval 4h
  candle_count=60, duplicate_count=0, gap_count=0, invalid_count=0,
  is_stale=false

python3 cli.py universe       # with baselines
  books_sampled=22, baselines_available=22, discounted=[]
  BTC baseline $3,521,278,660 vs 24h volume $3,644,861,398 -> correctly
  not flagged as a spike

python3 cli.py snapshots
  1 snapshot(s): 2026-11-29T23:23:57Z 8efd8e1f6ba6398a BTC, ETH, ...
```

The last block is the regression check for bug 1 below: baselines are now
non-zero and plausible against real daily candles instead of silently `null`.

## What is verified vs. what is not

**Verified:** configuration validation, request allowlisting and refusal paths,
payload normalization and validation, pagination/retry/rate-limit logic, SQLite
persistence and idempotency, quality diagnostics, universe selection determinism
and audit completeness, and the absence of any trading capability.

**Not verified in Phase 1 (by design):**

- Live network behaviour **in the automated suite**. Tests are fully mocked; the
  live run above was a one-off manual check and cannot guard against future
  regressions. Endpoint drift would surface only when that check is repeated.
- Code coverage percentage — `pytest-cov` is not a dependency. Test count and the
  behaviour matrix above are the evidence instead of a coverage number.
- Anything about returns, signal quality, or strategy viability. No strategy code
  exists yet, so there is nothing to evaluate.
- Long-horizon history accuracy: the public API caps at ~5000 candles, so bars
  older than that window cannot be validated against the exchange.

## Commands

```bash
python3 -m pytest -q                    # 262 passed
python3 -m pytest tests/test_safety.py -q   # 82 passed
python3 -m ruff check .                 # All checks passed!
```

Reproduce a single area, e.g. universe selection or the guards:

```bash
python3 -m pytest tests/test_universe.py -q
python3 -m pytest tests/test_safety.py -q -k "allowlist or refuses or constructor"
```
