# Phase 4.4.4: Data Limitations

## Objective

Document all data limitations that affect the Phase 4.4.4 historical regime analysis
and strategy attribution. These limitations determine what analyses are feasible and
what must be deferred.

## Data Inventory

| Data Type | Available | Coverage | Details |
|-----------|-----------|----------|---------|
| 1H candles | ✅ | 50,000 rows (5,000 per 10 symbols) | 2024-08-19 to 2026-11-30 |
| 4H candles | ✅ | 40,927 rows (varies by symbol) | 2024-08-19 to 2026-11-30 |
| 1D candles | ✅ | 16,118 rows (varies by symbol) | 2020-08-19 to 2026-11-30 |
| Universe snapshots | ❌ | 1 snapshot | 2026-11-29 23:23:57 UTC |
| Funding data | ❌ | 0 rows | Not collected (Phase 1 limitation) |
| Ingestion runs | ✅ | 38 runs | All successful |

## Limitation 1: Single Universe Snapshot

| Aspect | Detail |
|--------|--------|
| Current state | 1 universe snapshot from 2026-11-29 |
| Impact | Historical regime classification is only PIT-valid at the snapshot timestamp |
| Observations excluded | All observations before 2026-11-29 (no universe provenance) |
| Observations excluded | All observations after 2026-11-29 (no universe provenance) |
| Mitigation | Generate universe snapshots at multiple historical timestamps |
| Severity | **CRITICAL** — blocks all historical regime analysis except single point |

## Limitation 2: Survivorship Bias

| Aspect | Detail |
|--------|--------|
| Current universe | 10 symbols selected by 2026 liquidity (BTC, ETH, HYPE, ZEC, SOL, XMR, NEAR, XRP, LIT, PUMP) |
| Impact | Historical performance may be biased toward assets that survived to 2026 |
| New assets (HYPE, LIT, PUMP) | May not have existed or been liquid in 2020-2024 |
| Excluded assets | May have been top-10 by liquidity in earlier periods |
| Mitigation | Generate historical universe snapshots using point-in-time liquidity criteria |
| Severity | **HIGH** — affects all cross-sectional and regime analysis |

## Limitation 3: No Historical Funding Data

| Aspect | Detail |
|--------|--------|
| Current state | 0 funding rate observations |
| Impact | All 7 funding features return None; funding payments not tracked in backtester |
| Affected features | funding_rate, funding_rate_change, funding_rate_ma, funding_rate_std, cumulative_funding, funding_rate_percentile, funding_rate_zscore |
| Mitigation | Add funding data ingestion to Phase 2; requires ALLOWED_INFO_TYPES modification |
| Severity | **MEDIUM** — affects cost accounting only |

## Limitation 4: Limited Candle History for New Assets

| Symbol | 4H Candles | First Candle | Coverage |
|--------|-----------|-------------|----------|
| BTC | 5,000 | 2024-08-19 | ~2 years |
| ETH | 5,000 | 2024-08-19 | ~2 years |
| SOL | 5,000 | 2024-08-19 | ~2 years |
| NEAR | 5,000 | 2024-08-19 | ~2 years |
| XRP | 5,000 | 2024-08-19 | ~2 years |
| HYPE | 4,353 | 2024-11-29 | ~1.9 years |
| ZEC | 3,545 | 2025-03-01 | ~1.7 years |
| XMR | 2,916 | 2025-05-01 | ~1.6 years |
| LIT | 2,060 | 2025-08-01 | ~1.3 years |
| PUMP | 3,053 | 2025-04-01 | ~1.6 years |

**Impact**: Newer assets have less historical data, limiting long-horizon analysis.

## Limitation 5: 4H Candle Limit (5,000 bars)

| Aspect | Detail |
|--------|--------|
| Current state | Hyperliquid API returns max 5,000 candles per request |
| Impact | BTC/ETH/SOL/NEAR/XRP 4H history limited to ~2 years |
| Mitigation | Paginate API requests or use 1D data for longer horizons |
| Severity | **MEDIUM** — limits 4H analysis to ~2 years |

## Limitation 6: No Historical Universe Provenance

| Aspect | Detail |
|--------|--------|
| Current state | Only the most recent universe snapshot is stored |
| Impact | Cannot reconstruct which assets were in the top-10 at any historical timestamp |
| Historical analysis | All regime classifications before 2026-11-29 are PIT-invalid |
| Mitigation | Implement rolling universe snapshots (e.g., weekly) |
| Severity | **CRITICAL** — blocks all historical regime analysis |

## Summary of Feasible vs. Infeasible Analyses

| Analysis | Feasible? | Reason |
|----------|-----------|--------|
| Regime classification at snapshot timestamp | ✅ Yes | 1 PIT-valid snapshot |
| Regime distribution (single observation) | ⚠️ Limited | n=1, no statistical power |
| Regime transition analysis | ❌ No | Need 2+ observations |
| Regime duration analysis | ❌ No | Need 2+ observations |
| Threshold sensitivity | ✅ Yes | Perturbation testing on single point |
| Weight sensitivity | ✅ Yes | Perturbation testing on single point |
| Universe size sensitivity | ✅ Yes | Subset testing on single point |
| Deterministic replay | ✅ Yes | Repeated classification calls |
| Strategy attribution (trend-following) | ❌ No | Need multiple regime observations |
| Strategy attribution (cross-sectional) | ❌ No | Need multiple regime observations |
| Block bootstrap | ❌ No | n=1 |
| Walk-forward calibration | ❌ No | Need 3+ partitions of observations |
| Statistical confidence intervals | ❌ No | n=1 |

## Required Data Collection for Phase 4.5+

1. **Historical universe snapshots**: Generate at weekly intervals from 2024-08-19 to present
2. **Funding rate ingestion**: Add funding data collection to Phase 2
3. **Extended candle history**: Paginate 4H requests to get > 2 years
4. **Universe provenance audit**: Verify historical top-10 membership at each snapshot

---
*Data Limitations generated by Codebuff on December 1, 2026.*