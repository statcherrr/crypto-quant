# Phase 4.2 — Data Quality Report

**Measured:** 2026-11-30
**Scope:** 10 universe symbols × `{1d, 4h, 1h}` = 30 series, 106,487 candles
**Tooling:** `data.quality_report` (local, no network)

## 1. Headline result

| Check | Result |
|---|---|
| Duplicate timestamps | 0 across all 30 series |
| Missing candles | 0 across all 30 series |
| Out-of-order observations | 0 (all loads ascending; invariant verified) |
| Invalid OHLC relationships | 0 |
| Negative / invalid volume | 0 |
| Zero / invalid prices | 0 |
| Unexpected interval boundaries | 0 |
| Stale observations | 0 |
| Timestamp consistency | Epoch-ms UTC throughout |

**Completeness within every stored span is 100.00%.** For each series,
`expected_bars = (last_ts − first_ts) / interval_step + 1` equals the stored row
count exactly.

## 2. Per-series quality table

| Symbol | Interval | Bars | Expected | Complete | Gaps | Dup | Invalid | Stale |
|---|---|---:|---:|---:|---:|---:|---:|---|
| BTC | 1d | 2295 | 2295 | 100.00% | 0 | 0 | 0 | No |
| BTC | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| BTC | 4h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| ETH | 1d | 2295 | 2295 | 100.00% | 0 | 0 | 0 | No |
| ETH | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| ETH | 4h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| HYPE | 1d | 726 | 726 | 100.00% | 0 | 0 | 0 | No |
| HYPE | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| HYPE | 4h | 4353 | 4353 | 100.00% | 0 | 0 | 0 | No |
| LIT | 1d | 344 | 344 | 100.00% | 0 | 0 | 0 | No |
| LIT | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| LIT | 4h | 2060 | 2060 | 100.00% | 0 | 0 | 0 | No |
| NEAR | 1d | 2117 | 2117 | 100.00% | 0 | 0 | 0 | No |
| NEAR | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| NEAR | 4h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| PUMP | 1d | 509 | 509 | 100.00% | 0 | 0 | 0 | No |
| PUMP | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| PUMP | 4h | 3053 | 3053 | 100.00% | 0 | 0 | 0 | No |
| SOL | 1d | 2269 | 2269 | 100.00% | 0 | 0 | 0 | No |
| SOL | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| SOL | 4h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| XMR | 1d | 1319 | 1319 | 100.00% | 0 | 0 | 0 | No |
| XMR | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| XMR | 4h | 2916 | 2916 | 100.00% | 0 | 0 | 0 | No |
| XRP | 1d | 2262 | 2262 | 100.00% | 0 | 0 | 0 | No |
| XRP | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| XRP | 4h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| ZEC | 1d | 1424 | 1424 | 100.00% | 0 | 0 | 0 | No |
| ZEC | 1h | 5000 | 5000 | 100.00% | 0 | 0 | 0 | No |
| ZEC | 4h | 3545 | 3545 | 100.00% | 0 | 0 | 0 | No |

## 3. Validation rules applied

1. **Duplicate timestamps** — `(symbol, interval, open_time_ms)` is the primary
   key; `INSERT OR REPLACE` makes re-ingestion idempotent and physically prevents
   duplicates. `find_duplicates` independently confirms zero.
2. **Missing candles** — `find_gaps` walks consecutive rows and compares the
   timestamp delta to the interval step, accumulating `missing_bars`.
3. **Out-of-order observations** — `load_candles` orders by `open_time_ms ASC`;
   the connector also sorts every page ascending before storage.
4. **Invalid OHLC** — `validate_candle` enforces `high ≥ max(open, close)`,
   `low ≤ min(open, close)`, `high ≥ low`, and positive prices.
5. **Negative / invalid volume** — volume must be ≥ 0.
6. **Zero / invalid prices** — all four OHLC values must be > 0 and finite.
7. **Unexpected interval boundaries** — bars whose timestamp is not on the
   interval grid produce a gap/warning rather than silent acceptance.
8. **Stale observations** — `find_stale` flags a newest bar older than a
   per-interval freshness window. All 30 series were fresh at capture (all ended
   within one interval of 2026-11-30).
9. **Timestamp consistency** — every timestamp is integer epoch milliseconds UTC;
   `iso_from_ms` renders UTC ISO-8601 for reporting.
10. **Cross-interval alignment** — the readiness layer evaluates 1h/4h/1d together
    per symbol; all three are present and fresh for every symbol.

## 4. Distinguishing the four "absence" categories

The system deliberately separates causes of absent data:

| Category | Detection | Present in this dataset? |
|---|---|---|
| **Expected market inactivity** | No bar exists because the market did not yet trade (before inception) | Yes — e.g. LIT daily history starts 2025-12-22 |
| **Missing API history** | Bars older than the 5,000-bar retention cap | Yes — `1h` before 2026-05-06, `4h` before 2024-08-19 |
| **Failed ingestion** | `ingestion_runs.status = 'error'` | No — all runs `ok` |
| **Actual data gaps** | `gap_count > 0` inside a stored span | No — 0 everywhere |

A consumer must not treat the first two categories as defects. They are documented
boundaries of the public API and of market age, respectively.

## 5. Rejected rows and normalization

- **Rejected rows:** none. Every fetched candle passed validation; `rejected = 0`
  for all 30 series.
- **Normalization performed:** values are stored verbatim after type coercion
  (strings → floats) and unit alignment (seconds → epoch ms where applicable). No
  price, volume, or timestamp is smoothed, filled, or rewritten.
- **Interpolation:** none. Gaps are never bridged.

## 6. Reproducing this report

```bash
# Whole-DB inventory
python3 cli.py status

# Per-series diagnostics
python3 cli.py quality --symbol BTC --interval 1d
python3 cli.py quality --symbol ETH --interval 4h
python3 cli.py quality --symbol SOL --interval 1h
# … one call per series, or loop over the stored_series() inventory

# Machine-readable
python3 cli.py --json quality --symbol BTC --interval 1h
```

## 7. Residual quality limitations

1. **Completeness is only within the stored span.** A series that is 100% complete
   from 2026-05-06 still says nothing about 2025. Report completeness relative to
   the requested research window, not the stored extent.
2. **Staleness is a snapshot property.** A series fresh today ages out; the
   freshness window is per-interval (e.g. ≈ 2 bars) and re-evaluated on each run.
3. **No cross-exchange validation.** OHLC values are the exchange's own; this
   system does not reconcile against a second venue.
4. **Volume/price outliers are not trimmed.** Extreme-but-valid observations are
   preserved as-is; outlier handling belongs to the strategy/backtest layer, not
   the storage layer.
