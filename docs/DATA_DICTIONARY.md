# Data Dictionary

Every field, table, and unit used by Phase 1. Times are **UTC epoch
milliseconds** unless a field name ends in `_utc` (ISO-8601 string) or `_ms`.

## Conventions

| Concept | Rule |
| --- | --- |
| Symbol | Uppercase, exchange-native (`BTC`, `kPEPE`). `normalize_symbol(" btc ")` → `"BTC"`. |
| Interval | `1m, 5m, 15m, 1h, 4h, 1d` only. Aliases (`1H`, `60m`, `1D`) normalize; anything else raises. |
| Timestamp | Bar **open** time, epoch ms UTC. `closed_at` is the last ms of the bar. |
| Price | Quote-currency units (USD for USD-margined perps). |
| Volume | **Base-asset** units from candles (`v`); notional USD from `dayNtlVlm`. The two are never mixed in one field. |
| Money fields | Suffixed `_usd` when notional USD. |
| Missing data | `None`/`null`. Never `0.0` as a stand-in — a fabricated zero would rank a market as illiquid rather than unknown. |

## Candle (normalized)

Produced by `normalize_candles`, returned by `fetch_candles`, stored in `candles`,
and modeled by `models.Candle`.

| Field | Type | Unit | Notes |
| --- | --- | --- | --- |
| `timestamp` | int | epoch ms UTC | Bar open; primary key component |
| `open` | float | quote | > 0 |
| `high` | float | quote | ≥ max(open, close) |
| `low` | float | quote | ≤ min(open, close) |
| `close` | float | quote | > 0 |
| `volume` | float | base units | ≥ 0 |
| `trades` | int \| null | count | Exchange `n`; `null` when absent |
| `closed_at` | int | epoch ms UTC | Exchange `T`; last ms of the bar |
| `symbol` | str | — | Normalized uppercase |
| `interval` | str | — | Normalized timeframe |
| `source` | str | — | `"hyperliquid"` |
| `ingested_at_ms` | int | epoch ms UTC | Provenance: when this process received the row |

### Raw exchange row (before normalization)

`{t, T, s, i, o, h, l, c, v, n}` — numeric values arrive as strings. `t`/`T` are
open/close ms; `o/h/l/c` prices; `v` base volume; `n` trade count; `s` symbol;
`i` interval.

## `candles` table

```sql
CREATE TABLE candles (
  symbol          TEXT    NOT NULL,
  interval        TEXT    NOT NULL,
  open_time_ms    INTEGER NOT NULL,
  open            REAL    NOT NULL,
  high            REAL    NOT NULL,
  low             REAL    NOT NULL,
  close           REAL    NOT NULL,
  volume          REAL    NOT NULL,
  trades          INTEGER,
  source          TEXT    NOT NULL DEFAULT 'hyperliquid',
  ingested_at_ms  INTEGER NOT NULL,
  PRIMARY KEY (symbol, interval, open_time_ms)
);
CREATE INDEX idx_candles_lookup ON candles (symbol, interval, open_time_ms DESC);
```

Writes use `INSERT OR REPLACE` on the primary key, so re-ingesting an overlapping
window is idempotent: a bar is updated, never duplicated. `ingested_at_ms` records
the **most recent** write, so "when did this row change last" is answerable.

## `universe_snapshots` table

| Column | Type | Meaning |
| --- | --- | --- |
| `snapshot_id` | TEXT PK | First 16 hex chars of SHA-256 over `{generated_at_ms, selected_symbols, selector_config}` |
| `generated_at_ms` | INTEGER | Selection time, epoch ms UTC |
| `generated_at_utc` | TEXT | Same instant as ISO-8601 |
| `payload` | TEXT | Full snapshot JSON (see below) |

The payload is written once and never rewritten; the JSON file in
`var/universe_snapshots/` is the primary artifact and the table is the queryable
index over it.

## `ingestion_runs` table

One row per fetch attempt, the provenance trail for every stored bar.

| Column | Type | Meaning |
| --- | --- | --- |
| `run_id` | INTEGER PK AUTOINCREMENT | Run identifier |
| `started_at_ms` | INTEGER | Fetch start, epoch ms UTC |
| `finished_at_ms` | INTEGER \| null | Fetch end; `null` while running |
| `endpoint` | TEXT | e.g. `/info:candleSnapshot` |
| `symbol` | TEXT | Normalized symbol |
| `interval` | TEXT | Normalized interval |
| `requested` | INTEGER | Rows returned by the exchange |
| `stored` | INTEGER | Rows upserted after validation |
| `rejected` | INTEGER | Rows dropped by validation |
| `status` | TEXT | `running`, `ok`, `empty`, or `error` |
| `detail` | TEXT \| null | Rejection summary or error message (≤500 chars) |

`requested − stored = rejected` holds for successful runs; `status="error"` rows
carry the failure reason and keep the series' history intact.

## Universe snapshot document

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | str | `"1.0"` |
| `snapshot_id` | str | Content hash (see above) |
| `universe_size` | int | Configured target size |
| `generated_at_ms` | int | Selection time, epoch ms UTC |
| `generated_at_utc` | str | ISO-8601 UTC |
| `total_markets_discovered` | int | Markets in the payload |
| `eligible_after_filters` | int | Markets passing hard filters |
| `candidate_pool_size` | int | Markets for which a book was sampled |
| `selected` | list[LiquidityMetrics] | Ranked selected rows |
| `selected_symbols` | list[str] | Symbols of `selected`, in rank order |
| `excluded` | list[Exclusion] | Every rejection with a reason |
| `excluded_count` | int | `len(excluded)` |
| `selector_config` | dict | Thresholds and weights used for this run |
| `provenance` | dict | `endpoint`, `request_types`, `books_sampled`, `baselines_available`, `retrieved_at_ms` |
| `limitations` | list[str] | Standing caveats, stored with the data |

### `LiquidityMetrics` (one selected row)

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `symbol` | str | — | Market symbol |
| `rank` | int | — | 1..N within the universe |
| `liquidity_score` | float | 0..1 | Weighted composite |
| `components` | dict[str, float] | 0..1 | `volume`, `open_interest`, `spread` sub-scores |
| `volume_24h_usd` | float | USD | Raw `dayNtlVlm` |
| `volume_used_for_score_usd` | float | USD | Volume actually scored (baseline if spike-discounted) |
| `volume_baseline_usd` | float \| null | USD | Median daily notional over the lookback window |
| `volume_spike_discounted` | bool | — | True when `volume_24h > multiple × baseline` |
| `open_interest_usd` | float | USD | `openInterest × markPx` at snapshot time |
| `open_interest_base` | float \| null | base units | Exchange `openInterest` as reported |
| `spread_ratio` | float | fraction | `(ask − bid) / mid`; 0.0005 = 5 bps |
| `spread_source` | str | — | `"measured"` or `"proxy: mark/mid deviation"` |
| `mark_px` | float \| null | quote | Exchange mark price |
| `mid_px` | float \| null | quote | `allMids` mid (falls back to context `midPx`) |
| `sz_decimals` | int \| null | — | Size precision from metadata |
| `max_leverage` | int \| null | × | Maximum leverage from metadata |

### `Exclusion` (one rejected row)

| Field | Type | Meaning |
| --- | --- | --- |
| `symbol` | str | Market symbol |
| `stage` | enum | `discovery`, `eligibility`, `data_quality`, `candidate_pool`, `spread`, `ranking` |
| `reason` | str | Human-readable cause, including measured values |

## Models (`models/`)

| Model | Purpose | Key rules |
| --- | --- | --- |
| `Candle` | One validated bar | `extra="forbid"`; validates `high ≥ max(open, close)`, `low ≤ min(open, close)`; `symbol` upper-cased. Properties: `is_up`, `range`, `body_fraction` |
| `PerpMarket` | `meta` universe entry | `name`, `sz_decimals ≥ 0`, `max_leverage ≥ 1`, `only_isolated` |
| `AssetContext` | `metaAndAssetCtxs` ctx | Aliases mirror exchange camelCase (`dayNtlVlm`, `openInterest`, `markPx`, …); numeric strings coerced; empty strings → `None` |
| `LiquidityMetrics` | Selected universe row | `liquidity_score ∈ [0, 1]`, non-negative USD fields |
| `Exclusion` | Rejection row | `stage` is a closed enum |
| `UniverseSnapshot` | Full snapshot | `extra="forbid"`; requires `universe_size ≥ 1` |
| `BookLevel` / `OrderBook` | L2 snapshot | `px > 0`, `sz ≥ 0`; derived `best_bid`, `best_ask`, `mid`, `spread_ratio` |
| `DataProvenance` | Dataset origin | `endpoint` defaults to `/info`, `retrieved_at_ms`, bar range, counts |

## Quality report (`quality_report()`)

Emitted by `cli.py quality` and by every ingestion report.

| Field | Meaning |
| --- | --- |
| `symbol`, `interval` | Normalized identifiers |
| `candle_count` | Bars analyzed |
| `first_bar_utc`, `last_bar_utc` | Coverage |
| `duplicate_count`, `duplicate_timestamps` | Repeated open times (first 20 shown) |
| `gap_count`, `missing_bars` | Gaps larger than 1.5× the interval, and total missing bars |
| `gaps` | First 20: `{gap_start_ms, gap_end_ms, missing_bars}` |
| `invalid_count` | Bars failing `validate_candle` |
| `is_stale` | Last bar older than `stale_data_max_age_seconds` |
| `stale_detail` | `{last_bar_ms, age_seconds, max_age_seconds}` when stale |

Ingestion reports add `requested`, `stored`, `rejected`, and
`reject_reasons` (`{reason: count}`).

## Validation rules (`validate_candle`)

Rejected with a stated reason — never silently repaired:

| Rule | Reason string |
| --- | --- |
| Required fields present | `missing field '<name>'` |
| Numeric OHLCV | `non-numeric OHLCV value` |
| `timestamp > 0` | `timestamp must be positive` |
| Prices `> 0` | `prices must be positive` |
| `volume ≥ 0` | `volume must be non-negative` |
| `high ≥ max(open, close)` | `high below open/close` |
| `low ≤ min(open, close)` | `low above open/close` |
| `high ≥ low` | `high below low` |

Duplicate open times are resolved by **last write wins** during normalization
(the exchange's newest revision), then deduplicated before storage.

## Configuration fields

`Settings` → `mode` (`research` | `paper`), plus five groups:

| Group | Fields |
| --- | --- |
| `exchange` | `name`, `environment`, `testnet`, `base_url`, `timeout_seconds`, `max_retries`, `backoff_base_seconds`, `max_backoff_seconds`, `rate_limit_weight_per_minute` |
| `data` | `refresh_intervals_seconds` (per timeframe), `eligible_timeframes`, `candle_page_size`, `max_candles_per_request`, `stale_data_max_age_seconds` |
| `universe` | `size`, `recalc_interval_seconds`, `min_volume_24h_usd`, `min_open_interest_usd`, `max_spread_ratio`, `require_order_book`, `volume_spike_lookback_days`, `volume_spike_multiple`, `weights`, `snapshot_dir` |
| `storage` | `backend`, `database_path`, `snapshot_dir`, `export_dir` |
| `logging` | `level`, `json_logs` |

No group contains a key, secret, wallet, or account field, and `extra="forbid"`
rejects any attempt to add one via the environment.
