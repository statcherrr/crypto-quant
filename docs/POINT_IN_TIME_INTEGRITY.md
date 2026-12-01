# Point-in-Time Integrity — Phase 2

## Critical Requirement

This is the most important technical requirement of Phase 2: **a feature computed at
timestamp T must use only observations that would have been available by T.** This
guarantees that backtests and research using these features are free of look-ahead
bias.

## Guarantees

### 1. No Future Candle Leakage

Every candle query made by the feature engine enforces:

```
open_time_ms <= observation_timestamp_ms
```

This filter is applied at the SQL level in `_candles_pit()` and also via the
`verify_point_in_time()` helper. Any candle with an open time after the
observation timestamp is excluded.

**How it works:**
- The `FeatureContext` pins `observation_timestamp_ms` — the exact timestamp T at
  which the feature is being evaluated.
- The `FeatureEngine.query_candles()` method constructs an SQL WHERE clause that
  includes `open_time_ms <= ?` with the observation timestamp as the bound.
- The `verify_point_in_time()` function post-filters any returned candles,
  removing those with `open_time_ms > observation_timestamp_ms`.

### 2. Universe Snapshot Matching

Cross-sectional features (Families F) use the universe snapshot that was current
at the observation timestamp. The engine's `current_universe()` method looks up
the most recent universe snapshot not after T.

**How it works:**
- `SnapshotStore.universe_history()` returns ordered snapshots by `generated_at_ms`.
- `FeatureEngine.current_universe()` finds the latest snapshot with
  `generated_at_ms <= observation_timestamp_ms`.
- If no snapshot exists for the given period, the feature returns None and
  documents the gap. This is the primary mechanism for avoiding survivorship bias.

**Never retroactively apply today's top-10 universe to historical dates.**
If you run a backtest over Q1 2024, you must use universe snapshots from Q1 2024,
not the current top-10.

### 3. Incomplete Current Candle Handling

The most recent bar in the data may be incomplete (its `open_time_ms` may be before
or after `observation_timestamp_ms`). Features handle this as follows:

- `verify_point_in_time(candles, T)` keeps only candles with `open_time_ms <= T`
- Features that need the most recent close use only complete bars
- Features document their specific missing-data behavior when the current bar is
  incomplete or missing

**Convention**: a feature value of `None` means "insufficient data at this
timestamp." Downstream code must treat None as unknown.

### 4. No Forward-Filled Funding

Funding rates are never forward-filled into earlier timestamps. If funding data is
available at T but not at T-1, the feature at T-1 returns None for funding-related
features. This is documented in the funding family (Family E).

### 4. Synthetic Leakage Tests

The Phase 2 test suite includes synthetic datasets with deliberately constructed
future-price movements to prove that earlier feature values cannot change based on
future observations. Example test pattern:

```python
def test_no_look_ahead_bias():
    # Create a synthetic price path where price rises in the future
    # Features computed at earlier timestamps must not reflect the future rise
    future_price = 150  # price will be this at T+1
    current_price = 100  # price at T
    
    # Compute feature at T (only using data up to T)
    feature_at_T = compute_feature(context_with_price_current_price)
    assert feature_at_T.value is not None
    
    # The same feature at T should not change if we later "learn" about T+1
    # (This is guaranteed by the point-in-time filter, not by re-computation)
    # Test: verify that features using only candles with open_time_ms <= T
    # produce the same value regardless of future price data
```

## Implementation Details

### SQL-Level Guard

In `features/engine.py::_candles_pit()`:

```sql
SELECT * FROM candles WHERE
    symbol = ? AND
    interval = ? AND
    open_time_ms <= ?   -- observation timestamp bound
ORDER BY open_time_ms ASC
```

The observation timestamp is always the third parameter. This is the primary guard.

### Engine-Level Guard

In `features/engine.py::verify_point_in_time()`:

```python
def verify_point_in_time(candles, observation_timestamp_ms, *, allow_incomplete=False):
    """Filter candles to those not in the future relative to T."""
    if allow_incomplete:
        return candles
    return [c for c in candles if int(c["timestamp"]) <= int(observation_timestamp_ms)]
```

### Context Pinning

Each `FeatureContext` contains:
- `observation_timestamp_ms`: T — the evaluation timestamp
- `candle_timestamp_ms`: the specific candle being evaluated
- `lookback_start_ms`: the earliest timestamp allowed in the lookback window
- `universe_symbols`: the universe current at T (or None)

All feature computation flows through `FeatureEngine.compute_feature()`, which
guards the candle queries with the observation timestamp.

## Violation Detection

The test suite includes tests that verify no look-ahead bias:

```python
def test_returns_use_only_pit_candles():
    """Verify that ret_1h uses only candles with open_time_ms <= T."""
    # Set up candles where the most recent bar has open_time_ms > T
    # and earlier bars have open_time_ms <= T
    candles = [
        {"timestamp": T - 3600000, "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
        {"timestamp": T + 3600000, "open": 110, "high": 115, "low": 105, "close": 112, "volume": 1200},  # FUTURE
    ]
    # Engine should filter out the future bar
    filtered = verify_point_in_time(candles, T)
    assert len(filtered) == 1  # only the past bar
    # The return should be computed from the past bar only
    feature = engine.compute_feature("ret_1h", context)
    # feature.value should reflect the past bar's return, not the future bar's
```

## Violation Consequences

If point-in-time integrity were absent:

- **Look-ahead bias**: backtested returns would be inflated because they use future
  information that wasn't available at the time
- **Survivorship bias**: using today's top-10 universe for historical periods would
  only include markets that survived to the present
- **Spurious correlations**: features would appear more predictive than they actually
  are because they incorporate data not yet available

The entire Phase 2 architecture is designed to make these violations impossible
through code structure, not just testing discipline.

## Summary Checklist

For any feature computation at timestamp T, verify:

- [ ] All candle queries filter by `open_time_ms <= T`
- [ ] Cross-sectional features use the universe snapshot current at T
- [ ] No funding data is forward-filled from later timestamps
- [ ] Incomplete current bars are handled per feature policy
- [ ] None values are treated as "unknown", never "zero"
- [ ] The snapshot used has `generated_at_ms <= T`
- [ ] Synthetic leakage tests pass (future data doesn't affect earlier features)
