# Phase 4.4.3: Funding Data Feasibility

## Objective

Assess whether funding rate data can be integrated into the regime detection engine, given the current data architecture and ALLOWED_INFO_TYPES constraints.

## Current State

### Feature Engine Status

All 7 funding features in `features/funding.py` return `None` because Phase 1 does not persist historical funding rates from the `metaAndAssetCtxs` endpoint.

| Feature | Status | Reason |
|---------|--------|--------|
| `funding_rate` | None | Phase 1 does not persist historical rates |
| `funding_rate_bps` | None | Derived from funding_rate (also None) |
| `funding_8h_ago` | None | No historical funding snapshots stored |
| `funding_average_24h` | None | Requires 3 consecutive funding rates; none stored |
| `funding_change_24h` | None | Requires 2 funding values 24h apart; none stored |
| `funding_percentile` | None | Requires funding_rate for all universe symbols; none stored |
| `funding_persistence` | None | Requires N consecutive funding rates; none stored |

### Data Source

The `metaAndAssetCtxs` endpoint provides funding rates as part of its response, but:
1. Funding rates are per-funding-interval (typically 8 hours)
2. Phase 1 only queries this endpoint for current context; no historical persistence
3. The `DataStore` schema does not include a funding rate table

### ALLOWED_INFO_TYPES

The `ALLOWED_INFO_TYPES` configuration in `config.py` does not include funding data types. Adding funding support would require:
- New info type: `funding_rate`
- New storage table: `funding_rates` (symbol, interval, funding_rate, timestamp_ms)
- New ingestion pipeline for historical funding data backfill

## Feasibility Assessment

### Technical Feasibility: MODERATE

**Can be implemented**, but requires:
1. Schema extension for funding rate storage
2. Historical backfill from Hyperliquid API (or other exchanges)
3. PIT-safe querying of funding data
4. Cross-sectional funding features for universe

### Data Availability: LIMITED

Hyperliquid provides funding rates via `metaAndAssetCtxs`, but:
- Historical funding data requires querying at specific timestamps
- Rate limits may restrict backfill speed
- Funding intervals are 8h; fine-grained historical data may not be available

### PIT Integrity: ACHIEVABLE

Funding rates can be stored with `timestamp_ms` and queried PIT-safe using the same `open_time_ms <= observation_ts_ms` pattern used for candles.

### Impact on Regime Engine

The regime engine currently uses 3 components (trend, volatility, cross-sectional). Funding data could be added as a **4th component** (funding sentiment), but:
- All 7 funding features currently return None
- Adding funding would require new config parameters, weight calibration, and testing
- The current 3-component ensemble is functional without funding

### Recommendations

1. **Phase 4.4.3 (Current)**: Document the limitation; do not implement funding integration. The 3-component ensemble is sufficient for research readiness.

2. **Future Phase (4.5+)**: If funding data becomes available:
   - Add `funding_rate` storage to DataStore
   - Implement PIT-safe funding queries
   - Add funding sentiment as 4th regime component
   - Recalibrate ensemble weights (trend, vol, cross, funding)
   - Update ALLOWED_INFO_TYPES (requires explicit authorization)

3. **Immediate workaround**: Use funding rate from `metaAndAssetCtxs` as a real-time overlay (not PIT-safe) for live monitoring only, clearly labeled as non-PIT.

### Verdict

**Funding data integration is NOT feasible within Phase 4.4.3 scope.** All 7 funding features return None due to Phase 1 data limitations. The regime engine functions correctly without funding data. Funding integration should be deferred to a future phase with explicit authorization for ALLOWED_INFO_TYPES modification.