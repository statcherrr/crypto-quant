# Phase 4.2 — Historical Coverage Report

**Measured:** 2026-11-30
**Source:** `POST https://api.hyperliquid.xyz/info` (`candleSnapshot`), unauthenticated
**Database:** `var/market_data.db` (SQLite)

This report records the historical candle coverage **actually obtained** from the
public API. It does not infer coverage the API does not provide.

## 1. Summary

| Metric | Value |
|---|---:|
| Universe symbols backfilled | 10 |
| Series (`symbol × interval`) | 30 |
| Total candles stored | 106,487 |
| Pre-Phase-4.2 baseline | ≈ 60 per series (BTC only) |
| Series with 0 gaps | 30 / 30 |
| Series with 0 duplicates | 30 / 30 |
| Series with 0 invalid rows | 30 / 30 |
| Series stale at capture | 0 / 30 |

## 2. Coverage against research targets

| Interval | Target | Best obtained | Verdict |
|---|---:|---:|---|
| `1d` | 300+ | 2,295 (BTC, ETH) | **Exceeded** — 7.6× target |
| `4h` | 1,800+ | 5,000 (BTC, ETH, SOL, NEAR, XRP) | **Exceeded** — 2.8× target |
| `1h` | 7,200+ | 5,000 (all symbols) | **Not reachable** — capped by the 5,000-candle API retention limit |

The `1h` target of 7,200 bars requires ≈ 300 days of hourly history; the public
endpoint retains at most 5,000 hourly bars (≈ 208 days). This is an exchange-side
retention limit, reported here as a **PASS WITH LIMITATIONS** condition rather than
papered over.

## 3. Per-symbol coverage

| Symbol | 1D bars | 1D span | 4H bars | 4H span | 1H bars | 1H span |
|---|---:|---|---:|---|---:|---|
| BTC | 2295 | 2020-08-19 → 2026-11-30 | 5000 | 2024-08-19 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| ETH | 2295 | 2020-08-19 → 2026-11-30 | 5000 | 2024-08-19 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| HYPE | 726 | 2024-12-05 → 2026-11-30 | 4353 | 2024-12-05 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| ZEC | 1424 | 2023-01-07 → 2026-11-30 | 3545 | 2025-04-19 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| SOL | 2269 | 2020-09-14 → 2026-11-30 | 5000 | 2024-08-19 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| XMR | 1319 | 2023-04-22 → 2026-11-30 | 2916 | 2025-08-01 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| NEAR | 2117 | 2021-02-13 → 2026-11-30 | 5000 | 2024-08-19 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| XRP | 2262 | 2020-09-21 → 2026-11-30 | 5000 | 2024-08-19 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| LIT | 344 | 2025-12-22 → 2026-11-30 | 2060 | 2025-12-22 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |
| PUMP | 509 | 2025-07-10 → 2026-11-30 | 3053 | 2025-07-10 → 2026-11-30 | 5000 | 2026-05-06 → 2026-11-30 |

### Observations

- **Daily history is market-dependent.** BTC/ETH/SOL/NEAR/XRP/SOL reach 2020–2021
  inception; HYPE (2024-12), LIT (2025-12), and PUMP (2025-07) are younger markets
  with proportionally shorter daily histories. This is genuine history, not a
  gap.
- **`1h` start is uniform** at 2026-05-06 for every symbol because the 5,000-bar
  retention cap binds identically.
- **`4h` is capped at 5,000** for the oldest markets and shorter for younger ones.

## 4. Missing periods

| Interval | Missing period | Cause |
|---|---|---|
| `1h` | Before 2026-05-06 (i.e. > 208 days ago) | Exchange retention cap (5,000 bars) — **not** a data gap |
| `4h` | Before 2024-08-19 for mature markets | Exchange retention cap (5,000 bars) |
| `1d` | Before each market's inception | Market did not exist — **expected inactivity** |

No candle inside a stored span is missing: every series reports `gap_count = 0`
and `missing_bars = 0` over its stored extent.

## 5. Acquisition provenance

Each series acquisition is recorded in the `ingestion_runs` ledger with the
requested/stored/rejected counts, status, and free-text detail. The ledger holds one row per series acquisition, all with status `ok`
(38 rows at the time of writing). Representative tail:

```
#   SYMBOL  INTERVAL  STATUS  STORED  REJECTED
34  XRP     1h        ok      5000    0
35  LIT     1h        ok      5000    0
36  PUMP    1h        ok      5000    0
```

Backfill commands used (reproducible):

```bash
python3 cli.py backfill --symbols BTC,ETH --intervals 1h 4h 1d --limit 5000
python3 cli.py backfill --symbols HYPE,ZEC,SOL,XMR,NEAR,XRP,LIT,PUMP \
    --intervals 1d --limit 5000
python3 cli.py backfill --symbols HYPE,ZEC,SOL,XMR,NEAR,XRP,LIT,PUMP \
    --intervals 4h --limit 5000
python3 cli.py backfill --symbols HYPE,ZEC,SOL,XMR,NEAR,XRP,LIT,PUMP \
    --intervals 1h --limit 5000
```

Each run completed with `0 failures` and `0 rejected` rows.

### Incremental re-runs

With `--incremental`, the command fetches only the missing part of the requested
window — the pre-history gap before the oldest stored bar, or the forward gap
after the newest one — and skips entirely when neither exists:

```text
# A covered window: no network fetch at all
$ python3 cli.py backfill --symbols BTC --intervals 1d --limit 100 --incremental
SKIP: BTC        1d   already covered

# A historic window before market inception: one bounded probe, 0 rows returned
$ python3 cli.py backfill --symbols BTC --intervals 1d \
      --start 2020-01-01 --end 2020-08-01 --incremental
OK: BTC        1d   requested=0     stored=0     rejected=0
```

The pre-inception case makes a single request that correctly returns nothing —
it does not fabricate or backfill candles across the empty period.

## 6. Storage footprint

| Item | Value |
|---|---:|
| Candle rows | 106,487 |
| Ingestion run rows | 38 |
| Universe snapshots | 1 |
| Database file | `var/market_data.db` |

Per-row storage is on the order of tens of bytes (two TEXT keys, six REALs, one
INTEGER timestamp, plus metadata). The 30-series dataset fits comfortably in a
few tens of MB.

## 7. Remaining limitations

1. **`1h` cannot meet the 7,200-bar target** — the API retains only 5,000 hourly
   bars. Any 1H validation beyond ≈ 208 days is impossible from this endpoint.
2. **Pre-2024 `4h` and pre-2026 `1h` history is unrecoverable** from the public
   API regardless of request size.
3. **Young markets have short daily history** (e.g. LIT at 344 daily bars). They
   still clear the 200-bar EMA warm-up but leave a thin out-of-sample tail.
4. **Coverage is a snapshot in time.** Values reflect the API state on
   2026-11-30; continuing backfills will shift the `1h`/`4h` start dates forward as
   old bars age out of retention.
5. **No historical funding data.** Only the current funding rate is captured via
   `metaAndAssetCtxs`; `fundingHistory` is outside the allowlist (see the
   specification, §2.5).
