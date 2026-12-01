# Phase 4.2 — Historical Universe Integrity

**Measured:** 2026-11-30
**Scope:** point-in-time (PIT) universe membership for survivorship-bias control

This document is deliberately blunt about a hard limitation: **today's top-10
markets were not the top-10 markets of 2020–2024, and this system cannot
reconstruct their historical membership.**

## 1. The rule

> A backtest evaluated at timestamp T may use only the universe snapshot that was
> in force at or before T. A later snapshot must never leak backwards.

Any result that applies the *current* top-10 to an earlier period is a
**current-universe backtest**, and must be labeled as survivorship-biased. It must
never be described as survivorship-bias-free.

## 2. Preserved snapshots

| Property | Value |
|---|---|
| Snapshots stored | 1 |
| Snapshot dir | `var/universe_snapshots/` (file) + `universe_snapshots` table (SQLite) |
| Snapshot id | `8efd8e1f6ba6398a` |
| Effective time | 2026-11-29T23:23:57Z (`generated_at_ms = 1795994637213`) |
| Selected symbols | BTC, ETH, HYPE, ZEC, SOL, XMR, NEAR, XRP, LIT, PUMP |
| Markets discovered | 235 |
| Eligible after liquidity filters | 22 |

Each snapshot is content-addressed (id derived from its payload) and immutable.
The file store keeps both an immutable `universe_<ts>_<id>.json` and a mutable
`latest.json` convenience pointer; the audit trail is the immutable set, not
`latest.json`.

### Selector configuration in force at capture

| Parameter | Value |
|---|---:|
| Universe size | 10 |
| Candidate pool | 40 |
| Min 24h volume (USD) | 5,000,000 |
| Min open interest (USD) | 1,000,000 |
| Max spread ratio | 1% |
| Require order book | yes |
| Volume-spike lookback | 3 days |
| Volume-spike multiple | 3× |
| Weights (volume / OI / spread) | 0.45 / 0.35 / 0.20 |

## 3. Point-in-time membership mechanism

`features.engine._universe_at(store, T)` selects the **most recent snapshot with
`generated_at_ms ≤ T`** and returns its symbols. If no snapshot predates T, it
returns the caller-supplied default universe (or empty), and that fallback is
documented as survivorship-biased.

`features.engine.FeatureEngine.current_universe(T)` exposes this to the feature
layer, and `backtesting.data_adapter.FeatureEngineAdapter.current_universe(T)`
delegates to it so the backtester uses the same PIT logic.

### 3.1 Defect found and fixed in this milestone

Before this milestone, `_universe_at` returned the **newest** snapshot regardless
of `T`, and `SnapshotStore` had no `universe_history()` — so the PIT path either
leaked future membership or raised `AttributeError`. Both were corrected:

- `SnapshotStore.universe_history()` now returns snapshots oldest-first, each with
  `generated_at_ms`.
- `DataStore.universe_history()` now includes `generated_at_ms`.
- `_universe_at` filters by `generated_at_ms ≤ T` and stops at the first
  future snapshot.
- `FeatureEngineAdapter.current_universe` now delegates to the PIT-aware engine
  instead of unconditionally returning the default universe.

Regression tests: `tests/test_point_in_time_universe.py` (7 tests), including an
explicit "future snapshot never leaks backwards" assertion.

## 4. What cannot be reconstructed

**Historical membership before snapshot collection began is unrecoverable from
current rankings.** The public API exposes *current* liquidity (24h volume, open
interest, spread), not a time series of those metrics. Therefore:

- We cannot say which markets were top-10 on 2021-06-15.
- We cannot say when SOL or HYPE first qualified.
- We cannot say whether a market that is illiquid today was liquid then.

Any reconstruction from today's rankings would be circular and is forbidden.

## 5. The two permitted research modes

### Mode A — Current-universe historical backtest (survivorship-biased)

Uses the single snapshot above (or an explicit symbol list) applied across the
whole history.

- **Permitted** for exploratory work and for measuring a strategy on markets that
  exist today.
- **Must be labeled**: "Current-universe snapshot as of 2026-11-29; survivorship
  bias present; not a point-in-time backtest."
- **Must not** report metrics as if they were achievable by a trader in 2020.

### Mode B — Point-in-time universe backtest (bias-controlled)

Uses only snapshots actually captured at the time.

- **Permitted** and preferred for any result described as bias-free.
- **Current coverage is one snapshot**, so a true multi-year PIT backtest is not
  yet possible. Coverage grows only by capturing snapshots going forward.
- Where no snapshot predates T, the engine falls back to the default universe and
  the result reverts to Mode A for that span — which the caller must detect and
  label.

## 6. Backfill-to-universe association

Every backfilled series is attributable to the snapshot in force because:

1. The `backfill` command selects `--universe` from `SnapshotStore.load_latest()`.
2. The `readiness` report attaches `provenance` (`snapshot_id`,
   `generated_at_utc`, `symbols`) to every series it evaluates.
3. The `ingestion_runs` ledger records each acquisition's symbol, interval,
   counts, and status.

This makes it impossible to silently mix "data for a symbol because it is top-10
today" with "data for a symbol because it was top-10 then" without the provenance
showing it.

## 7. Honest summary

| Question | Answer |
|---|---|
| Are historical snapshots preserved? | Yes — 1 snapshot, immutable, content-addressed |
| Is membership point-in-time aware? | Yes, after this milestone's fix (tested) |
| Can future universe info enter earlier backtests? | No, not through `_universe_at` / `current_universe` |
| Can pre-collection membership be reconstructed? | **No** — and it is not attempted |
| Are current-universe backtests labeled as biased? | Yes, required by this document |
| Is the current dataset bias-free? | **No** — it uses the 2026-11-29 universe across all history |
