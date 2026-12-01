# Phase 4.2 — Final Report

**Milestone:** Historical Market Data Expansion & Research Readiness
**Date:** 2026-11-30
**Verdict:** **PASS WITH LIMITATIONS**

The expansion infrastructure is correct and the obtained dataset is clean and
substantial. The one material limitation is external and unavoidable: the public
API retains at most 5,000 hourly candles, so the `1h` research target of 7,200
bars cannot be met. That is reported honestly rather than imitated.

No Phase 4.1 strategy logic was modified, no indicator warm-up was lowered, and no
Phase 4.3 work was started.

---

## 1. Implementation correctness — PASS

| Deliverable | Status | Location |
|---|---|---|
| Controlled backfill (`--start/--end/--limit/--incremental`) | ✅ | `cli.py` (`cmd_backfill`) |
| Idempotent, duplicate-free ingestion | ✅ | `data/__init__.py` (`upsert_candles`) |
| Incremental coverage checks | ✅ | `cli.py` (`_series_covers`), store helpers |
| Research-readiness evaluator | ✅ | `data/readiness.py` |
| Readiness / quality / status CLI | ✅ | `cli.py` |
| Point-in-time universe membership | ✅ (defect fixed) | `features/engine.py`, `universe/__init__.py` |
| Backtest adapter PIT delegation | ✅ (stub fixed) | `backtesting/data_adapter.py` |
| Schema support | ✅ (no migration needed) | existing SQLite schema |
| Tests | ✅ 371 collected / 371 passing | `tests/` |
| Lint | ✅ zero Ruff errors | repo-wide |

### Defects found and fixed

1. **PIT universe leak.** `features.engine._universe_at` returned the newest
   snapshot regardless of the observation timestamp, so future universe
   membership could enter earlier backtests. It now selects the most recent
   snapshot with `generated_at_ms ≤ T`.
2. **Missing store method.** `SnapshotStore` had no `universe_history()`, so the
   PIT path would have raised `AttributeError`. Added, with `generated_at_ms`
   included (also added to `DataStore.universe_history()`).
3. **Backtest adapter stub.** `FeatureEngineAdapter.current_universe` ignored
   snapshots and always returned the default universe. It now delegates to the
   PIT-aware engine.
4. **CLI crash on `--universe`.** `cmd_backfill` / `cmd_readiness` called a
   nonexistent `SnapshotStore.latest()`; corrected to `load_latest()`.

Regression coverage: `tests/test_point_in_time_universe.py` includes an explicit
"future snapshot never leaks backwards" test.

---

## 2. Historical API availability — PASS WITH LIMITATIONS

| Capability | Finding |
|---|---|
| Endpoint | `POST https://api.hyperliquid.xyz/info`, public, unauthenticated |
| Intervals | `1m, 5m, 15m, 1h, 4h, 1d` |
| Max records per series | **5,000** (exchange retention cap) |
| Records per page | 500 |
| Pagination | forward from `startTime`, advance `newest_ts + step` |
| Rate limit | 1,200 weight/min; `candleSnapshot` = `20 + page_items//60` |
| Retries | bounded exponential backoff on 5xx/429/network |
| Historical funding | **Not available** — `fundingHistory` is outside the allowlist |

### Measured retention by interval

| Interval | 5,000-bar span | Earliest obtainable |
|---|---:|---|
| `1h` | ≈ 208 days | 2026-05-06 |
| `4h` | ≈ 833 days | 2024-08-19 |
| `1d` | ≈ 13.7 years | market inception |

**The `1h` 7,200-bar target is unreachable** (needs ≈ 300 days). This is the
milestone's principal limitation.

---

## 3. Actual data coverage — PASS

| Metric | Value |
|---|---:|
| Symbols | 10 |
| Series (`symbol × interval`) | 30 |
| Total candles | 106,487 |
| Baseline before Phase 4.2 | ≈ 60 per series (BTC only) |

### Targets vs. obtained

| Interval | Target | Best obtained | Verdict |
|---|---:|---:|---|
| `1d` | 300+ | 2,295 | Exceeded (7.6×) |
| `4h` | 1,800+ | 5,000 | Exceeded (2.8×) |
| `1h` | 7,200+ | 5,000 | Below target — API cap |

Full per-symbol coverage is in
[`PHASE_4_2_HISTORICAL_COVERAGE_REPORT.md`](./PHASE_4_2_HISTORICAL_COVERAGE_REPORT.md).

---

## 4. Data quality — PASS

| Check | Result |
|---|---|
| Duplicate timestamps | 0 / 30 series |
| Missing candles inside stored spans | 0 / 30 series |
| Invalid OHLC relationships | 0 |
| Negative / invalid volume | 0 |
| Zero / invalid prices | 0 |
| Out-of-order observations | 0 |
| Stale series at capture | 0 |
| Completeness within stored span | 100.00% for every series |

Rejected rows: 0. Interpolation: none. Full table in
[`PHASE_4_2_DATA_QUALITY_REPORT.md`](./PHASE_4_2_DATA_QUALITY_REPORT.md).

---

## 5. Point-in-time universe integrity — PASS (with a hard limit)

| Question | Answer |
|---|---|
| Snapshots preserved | 1 (`8efd8e1f6ba6398a`, 2026-11-29T23:23:57Z) |
| Immutable / content-addressed | Yes |
| Point-in-time aware membership | Yes (after this milestone's fix; tested) |
| Future info can leak backwards | No, via `_universe_at` / `current_universe` |
| Pre-collection membership reconstructable | **No** — and not attempted |
| Current dataset bias-free | **No** — applies the 2026-11-29 universe across all history |

The dataset is therefore a **current-universe** dataset and must be labeled as
survivorship-biased in any backtest that spans time before the snapshot. Details
in [`PHASE_4_2_UNIVERSE_INTEGRITY.md`](./PHASE_4_2_UNIVERSE_INTEGRITY.md).

---

## 6. Phase 4.1 research readiness — PASS

Readiness of every series, per the Phase 4.1 warm-up floors (EMA 200/50/20 on
1d/4h/1h):

| Result | Count |
|---|---:|
| `fully_ready` | 30 / 30 |
| `insufficient_history` | 0 |
| `insufficient_observations` | 0 |
| `out_of_sample` | 0 |

Every symbol has clean 1d, 4h, and 1h data that clears warm-up **and** leaves a
tradeable out-of-sample tail. The thinnest is LIT (`1d` = 344 bars): still above
the 200-bar floor, leaving 144 tradeable bars — usable but thin.

Sanity check: the Phase 4.1 strategy computes on the expanded data
(BTC EMA 200 over 2,295 daily bars = 73,961.60) without modification.

---

## 7. Verification runs

```
python3 -m pytest -q                  → 371 passed
python3 -m pytest --collect-only -q   → 371 tests collected
python3 -m ruff check .               → All checks passed!
```

### Test distribution

| File | Tests |
|---|---:|
| `test_safety.py` | 162 |
| `test_data_quality.py` | 49 |
| `test_connector.py` | 33 |
| `test_universe.py` | 28 |
| `test_config.py` | 22 |
| `test_storage.py` | 18 |
| `test_models.py` | 17 |
| `test_readiness.py` | 13 (new) |
| `test_ingest.py` | 13 |
| `test_backfill.py` | 9 (new) |
| `test_point_in_time_universe.py` | 7 (new) |
| **Total** | **371** |

### Prior phases intact

All modules import cleanly: connector, data, universe, features, backtesting,
strategy, risk, paper_trading, research, api, dashboard, models. The 162 safety
tests pass, and the request allowlist remains exactly
`{meta, metaAndAssetCtxs, allMids, l2Book, candleSnapshot}`.

---

## 8. Security boundary — PASS (unchanged)

| Requirement | Status |
|---|---|
| Public unauthenticated market-data requests only | ✅ |
| No wallet or private-key handling | ✅ |
| No signed exchange requests | ✅ |
| No order submission | ✅ |
| No credential storage | ✅ |
| No real-money execution | ✅ |
| No unrelated third-party integrations | ✅ |

New code (`data/readiness.py`, new CLI paths, new tests) contains no signing,
wallet, or order logic. Every network path still resolves to `POST /info`.

---

## 9. Remaining limitations (consolidated)

1. **`1h` coverage caps at 5,000 bars (≈208 days).** The 7,200-bar target is not
   reachable from this endpoint. 1H validation beyond ≈208 days is impossible
   without a different data source (out of scope and not introduced).
2. **Pre-2024 `4h` and pre-2026-05 `1h` history is unrecoverable** from the public
   API, regardless of request size.
3. **Young markets have short daily history** (LIT 344, PUMP 509, HYPE 726). They
   pass warm-up but leave thin out-of-sample tails.
4. **Only one universe snapshot exists.** True multi-year point-in-time backtests
   are not yet possible; coverage grows only by capturing snapshots going forward.
5. **The current dataset is survivorship-biased** by construction (single
   current-universe snapshot applied across history) and must be labeled as such.
6. **No historical funding data.** Only the current funding rate is captured.
7. **Coverage is a moving target.** The 1h/4h start dates will advance as old bars
   age out of exchange retention; reports are snapshots in time.

---

## 10. What this milestone did NOT do

- Did not modify Phase 4.1 strategy logic or lower its warm-up requirements.
- Did not fabricate, interpolate, or backfill any missing candle.
- Did not claim pre-snapshot universe membership.
- Did not add historical funding, a second exchange, or any unrelated integration.
- Did not begin Phase 4.3.

## 11. Verdict

**PASS WITH LIMITATIONS.** The backfill, quality, storage, point-in-time, and
readiness infrastructure is implemented correctly and verified by 371 passing
tests and zero lint errors. The acquired dataset is large (106,487 candles across
30 series) and perfectly clean (0 gaps / 0 duplicates / 0 invalid), and all 30
series are `fully_ready` for the Phase 4.1 warm-up rules.

The limitations are external and clearly bounded: the `1h` 7,200-bar target
exceeds the API's 5,000-bar retention, the universe history is a single snapshot,
and the dataset is explicitly survivorship-biased. None of these were papered
over with invented coverage.
