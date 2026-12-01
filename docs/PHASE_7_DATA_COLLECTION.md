# PHASE 7: DATA COLLECTION

## Overview

Prospective paper-trading relies on reliable scheduled collection of public
market data. All collection reuses the existing approved public API connector.
No new endpoints are added and ALLOWED_INFO_TYPES is not modified.

## Collection Requirements

### Market Candles

- **Source**: Hyperliquid public API (`candleSnapshot`)
- **Intervals**: 1h, 4h, 1d (configurable)
- **Symbols**: Current eligible universe (from latest snapshot)
- **Validation**: OHLC relationship validation, positive prices, non-negative volume
- **Deduplication**: Primary key on (symbol, interval, open_time_ms)
- **Quality**: Gap detection, duplicate detection, staleness detection

### Current Eligible Universe

- **Source**: Hyperliquid public API (`metaAndAssetCtxs`, `allMids`, `l2Book`)
- **Frequency**: Daily (or on-demand)
- **Persisted**: Universe snapshots with content-addressed SHA-256 IDs
- **Provenance**: Timestamp, endpoint, request types, books sampled

### Daily Point-in-Time Universe Snapshots

- **Frequency**: Daily via `python cli.py universe`
- **Idempotent**: Duplicate saves are no-ops (content-addressed hashing)
- **Storage**: SQLite `universe_snapshots` table + file-based `SnapshotStore`
- **History**: Accumulated over time for survivorship-bias audit trail

### Required Market Metadata

- **Source**: `metaAndAssetCtxs` (funding rates, open interest, volumes)
- **Storage**: Derived and stored with universe snapshots
- **Usage**: Universe selection criteria, volume baselines

## Collection Monitoring

### Health Metrics

- Last successful update timestamp per symbol/interval
- Consecutive failure count per symbol/interval
- Total bars collected per symbol/interval
- Gap count and missing bars
- Duplicate detection count
- Stale data flag

### Recovery

- Interrupted collection: Safe to re-run (idempotent ingestion)
- Partial collection: Per-symbol isolation (one failure doesn't stop others)
- Network errors: Retry with exponential backoff
- Rate limits: Respected (1200 weight/minute)

## Historical Coverage Tracking

Track coverage by symbol and timeframe:
- Bar count per (symbol, interval)
- Earliest and latest bar timestamps
- Gap count and missing bars
- Readiness status per (symbol, interval)

## Snapshot Collection Health

- Monitor snapshot collection success rate
- Track snapshot timestamps and symbol counts
- Alert on missed daily snapshots
- Verify snapshot integrity (content hash)

## CLI Commands

- `python cli.py universe` — Collect current universe snapshot
- `python cli.py ingest --universe` — Ingest candles for selected universe
- `python cli.py backfill --universe --intervals 4h` — Backfill historical data
- `python cli.py readiness --universe` — Evaluate data readiness
- `python cli.py quality --symbol BTC --interval 4h` — Data quality report
- `python cli.py status` — Storage inventory and recent runs