# Phase 4.1.2 — Data Preflight Report

**Purpose:** Verify that the expanded Phase 4.2 historical dataset is complete, consistent, and suitable for driving the Phase 4.1.2 multi-timeframe EMA trend-following strategy with all required timeframes and variants.

## Dataset Overview

| Metric | Value |
|--------|-------|
| Total candles | 106,487 |
| Symbols | 10 (BTC, ETH, HYPE, LIT, NEAR, PUMP, SOL, XMR, XRP, ZEC) |
| Intervals | 1d, 4h, 1h |
| 1h candles per symbol | 5,000 (starting 2026-05-06) |
| 4h candles per symbol | 5,000 from 2024-08-19 (BTC/ETH/NEAR/SOL/XRP), varies for others |
| 1d candles per symbol | 2,295 BTC/ETH to 726 HYPE |

### Interval Details

| Interval | Bars/symbol | Start | End | Notes |
|----------|-------------|-------|-----|-------|
| 1h | 5,000 | 2026-05-06 00:00 UTC | 2026-11-30 00:00 UTC | Dense, 10 symbols |
| 4h | 5,000 | 2024-08-19 00:00 UTC | 2026-11-30 00:00 UTC | BTC/ETH/NEAR/SOL/XRP only; fewer for HYPE/LIT/PUMP/XMR/ZEC |
| 1d | 2,295 | 2020-01-01 00:00 UTC | 2026-11-30 00:00 UTC | BTC/ETH; smallest for others |

### Snapshots

| Field | Value |
|-------|-------|
| Universe snapshots | 38 recorded |
| Current snapshot ID | 8efd8e1f6ba6398a |
| Generated at (ms) | 1795994637213 |
| Symbols in universe | 10 (survivorship-biased by construction) |
| Candidate pool size | 22 |
| Eligible after filters | 22 (no filtering beyond construction) |

### Funding Information

- ALLOWED_INFO_TYPES: {meta, metaAndAssetCtxs, allMids, l2Book, candleSnapshot}
- `fundingHistory` **not** in allowlist → funding data not available via public info endpoints
- Funding never applied in any simulation (FeeCalculator bps only, `_is_maker()` classifies every fill as maker)

### Chronological Partition Constraints

- **60% train / 20% validation / 20% test** by timestamp
- Train: earliest data → `~2026-04-27`
- Valid: `~2026-05-06` → `~2026-06-21`
- **Test: `~2026-06-22` → `~2026-11-30`** — final test partition must remain untouched during parameter selection
- Baseline cannot start before 2026-05-06 + 20h (200 hourly bars + 200 daily warm-up) → ~4,980 hourly bars (~208 days)
- Variant E (no 1H) can start ≈ 2024-08-27 → ~4,950 4H bars

### Survivorship Bias Note

The universe contains exactly 10 symbols from a candidate pool of 22, selected by a single snapshot. All downstream simulations are survivorship-biased by construction; no additional markets can be introduced without editing strategy logic.
