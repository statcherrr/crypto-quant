# Universe Selection Methodology

How the top-10 perpetual markets are chosen — and, just as importantly, what the
method cannot see.

`universe/__init__.py` → `UniverseSelector.evaluate(market_data, mids, books=…,
volume_baselines=…)` is a **pure function**: exchange payloads in, auditable
snapshot dict out. No network, no clock dependency beyond an injectable
timestamp, no hidden state. That is what makes the selection replayable in a
backtest and testable with fixtures.

There is no hardcoded symbol list anywhere. BTC and ETH appear in the universe
only because the data puts them there.

## Pipeline

```
discovery ──▶ eligibility ──▶ candidate pool ──▶ scoring ──▶ ranking ──▶ snapshot
 (all markets)  (data present)   (≤40 markets)   (0..1 score)  (top N)    (audit)
```

Every market that leaves the pipeline before ranking is recorded with a `stage`
and a `reason` in `snapshot["excluded"]`. Nothing is dropped silently.

### Stage 0 — Discovery

All entries of `metaAndAssetCtxs` are enumerated. Malformed entries (missing
symbol, non-mapping context) are excluded with `stage="discovery"`.

### Stage 1 — Hard eligibility

A market is dropped (`stage="eligibility"`) unless all of the following are
present and sane:

| Requirement | Field | Rationale |
| --- | --- | --- |
| 24h notional volume | `dayNtlVlm` | The primary liquidity signal; without it nothing can be ranked |
| Open interest (base units) | `openInterest` | Distinguishes a real market from a freshly listed shell |
| Positive mark price | `markPx` | Needed to convert OI to USD and to sanity-check pricing |

`open_interest_usd = openInterest × markPx` — an approximation, documented as a
limitation rather than hidden.

A **price-deviation guard** (`stage="data_quality"`) drops a market whose
`markPx` deviates more than `mark_price_tolerance` (default 25%) from its mid or
previous-day price. That catches corrupt or stale contexts, which would
otherwise poison the OI-to-USD conversion.

Configured floors (`min_volume_24h_usd` = $5M, `min_open_interest_usd` = $1M)
are applied to the resulting rows.

### Stage 1.5 — Bounded candidate pool

Order books cost one request each (weight 2), so score every listed market would
mean hundreds of requests per refresh. Instead the eligible markets are sorted
by a **spread-free preliminary score**

```
prelim = log10(1 + volume_24h) / log10(1 + 1e9)
       + log10(1 + open_interest_usd) / log10(1 + 1e8)
```

and only the top `candidate_pool` (default 40, or `size` if larger) are sampled.
Everything below the cap is excluded with `stage="candidate_pool"` and the
reason states that spread was never sampled — an honest "unknown", not a
fabricated rejection.

Spread deliberately does **not** enter this ordering, because it is unknown
before the books are fetched. Feeding a default or assumed spread into this stage
would create exactly the kind of invented score the design forbids.

`stage_one_symbols()` returns this same ordered pool, which is why the ingestion
service samples books and baselines for markets that can actually be selected.

### Stage 2 — Spread

For each pooled market, `spread_ratio = (best_ask − best_bid) / mid` from the L2
snapshot (top 20 levels per side, Hyperliquid's public cap).

- If the book is missing and `require_order_book=True` (default), the market is
  excluded with `stage="spread"` and reason `no order book snapshot`.
- If `require_order_book=False`, the mark/mid deviation is used as a proxy and
  the row records `spread_source="proxy: mark/mid deviation"`.
- A measured spread above `max_spread_ratio` (default 1%) is excluded.

`spread_source` on every selected row tells a reviewer which of the two paths
produced the number.

### Stage 3 — Composite liquidity score

Each metric is mapped to 0..1 and combined with configured weights:

```
volume_component  = clip01( log10(1 + volume_used) / log10(1 + 1_000_000_000) )
oi_component      = clip01( log10(1 + oi_usd)      / log10(1 + 100_000_000) )
spread_component  = clip01( 1 − spread_ratio / max_spread_ratio )

score = 0.45·volume + 0.35·open_interest + 0.20·spread      (clipped to 0..1)
```

Why log scaling: liquidity spans orders of magnitude (a $2B market vs a $6M
market), and a linear score would make every other metric noise. Saturating at
a $1B volume / $100M OI reference means "deep enough" is capped, so the model
stops rewarding size past the point where it stops mattering for a research
sleeve.

Weights live in `UniverseConfig.weights` and must sum to 1.0 (validated at load).
The full `components` dict is stored on every selected row, so the ranking can be
decomposed after the fact.

### Stage 4 — Volume-spike discount

A single liquidation cascade or listing pump can put a market in the top ten for
one day and out the next. If a baseline daily notional volume is available (the
median of the last `volume_spike_lookback_days` = 3 daily candles) and
`volume_24h > volume_spike_multiple × baseline` (default 3×), the market is
**scored** using the baseline instead of the spike, and
`volume_spike_discounted=True` is recorded. The raw volume stays in
`volume_24h_usd` for audit.

If no baseline exists, no discount is applied and no baseline is invented —
`volume_baseline_usd` stays `null`.

### Stage 5 — Ranking

Scored rows sort by `(−score, symbol)` for deterministic tie-breaking. The top
`size` (default 10) become `selected` with `rank` 1..N; the rest are excluded
with `stage="ranking"` and their exact score and position in the reason.

## Snapshot schema

`evaluate` returns (and `SnapshotStore` + the `universe_snapshots` table
preserve) a JSON document containing:

| Field | Meaning |
| --- | --- |
| `schema_version` | Snapshot format version (`"1.0"`) |
| `snapshot_id` | First 16 hex chars of SHA-256 over `{generated_at_ms, selected_symbols, selector_config}` |
| `universe_size` | Configured size |
| `generated_at_ms` / `generated_at_utc` | Selection timestamp (UTC) |
| `total_markets_discovered` | Markets in the payload |
| `eligible_after_filters` | Markets passing stages 1 and the data-quality guard |
| `candidate_pool_size` | Markets that received a book sample |
| `selected` | Ranked `LiquidityMetrics` rows |
| `selected_symbols` | Convenience list of the same |
| `excluded` | `{symbol, stage, reason}` for every rejection |
| `excluded_count` | Length of `excluded` |
| `selector_config` | Every threshold and weight used |
| `provenance` | Endpoint, request types, books sampled, baselines available, retrieval time |
| `limitations` | The standing caveats below |

`snapshot_id` is content-derived, so identical inputs produce identical ids and
any edit to the selection is detectable. Files are written as
`var/universe_snapshots/universe_<epoch_ms>_<snapshot_id>.json` and never
rewritten.

## Survivorship bias

A universe chosen today reflects today's liquidity. Running a backtest over last
year's data with today's top ten silently selects markets that *survived* to be
liquid now, which inflates returns.

Hyperliquid's public API cannot reconstruct the historical universe (no
point-in-time market-cap or volume history beyond the recent candle window). The
system therefore does the only honest thing available:

1. Every selection is persisted with its config, inputs, timestamp, and a
   content hash.
2. Backtests must be driven by snapshots from the period being tested; the
   `universe_snapshots` table and JSON files are that replay source.
3. Where no snapshot exists, the correct answer is "this period cannot be
   backtested faithfully yet" — not a retroactive guess.

This is a limitation with a mitigation, not a solved problem. Selection accuracy
improves as snapshots accumulate.

## Limitations (recorded in every snapshot)

- Liquidity is estimated from public aggregate endpoints; there is no tick-level
  depth or trade-by-trade slippage model.
- Open interest is converted to USD at the same snapshot's mark price, an
  approximation.
- Spread is measured from the top 20 L2 levels only.
- Order books are sampled for a bounded candidate pool, not every market.
- Only the most recent ~5000 candles per market are available, so long-horizon
  volume baselines cannot be rebuilt from the public API.

Additional known gaps:

- Funding rate is fetched and stored in the context but does **not** yet enter
  the score. Adding it would require a defensible weighting argument, not a
  guess.
- No minimum listing age: a brand-new market with genuine day-one volume can be
  selected. The volume-spike discount blunts the most common false positive but
  does not eliminate it.
- The three weights are a stated prior, not an optimized parameter. They are
  configurable precisely so that later research can challenge them.

## Recalculating

```bash
python3 cli.py universe              # full selection, persists a snapshot
python3 cli.py universe --dry-run    # selection without persisting
python3 cli.py universe --no-baselines   # skip daily-candle baselines
python3 cli.py universe --json       # machine-readable snapshot
python3 cli.py universe --universe-size 15
```

Universe recalc interval is a config value (`recalc_interval_seconds`, default
3600); Phase 1 does not run a scheduler, so refreshes are explicit. A scheduler
belongs with the later research loop, where its cadence can be tied to signal
timing.
