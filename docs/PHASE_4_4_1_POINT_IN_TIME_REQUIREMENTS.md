# Phase 4.4.1: Point-in-Time Requirements

## Objective

Establish strict causal requirements for regime classification. Every input must use only information available at or before the classification timestamp. No future data may influence historical classification.

This file expands Section 6 of the Phase 4.4.1 regime methodology into its own standalone specification.

## 1. Core Causal Requirements

### 1.1 Only Completed Candles May Contribute

**Requirement**: Only 4H candles with `open_time_ms <= observation_ts_ms` may contribute to any regime input.

- **No future candles**: Candles with `open_time_ms > observation_ts_ms` are excluded from all lookback computations.
- **No incomplete candles**: The most recent candle at the observation timestamp is included only if its `open_time_ms <= observation_ts_ms`. If the market's current 4H period opens after `observation_ts_ms`, that period is incomplete and excluded.
- **Audit trail**: Every candle used in computation must have its `open_time_ms` recorded in the provenance dict.

**Formal PIT Predicate for Candles**:

```
PIT_candles(t, observation_ts_ms) ≡ (∀ c used in computation: c.open_time_ms <= observation_ts_ms)
```

If `PIT_candles` is violated, the classification returns `UNKNOWN`.

### 1.2 Every Input Must Have an Auditable Observation Timestamp

**Requirement**: Each regime input must trace to a specific, recordable `observation_ts_ms`.

- The `observation_ts_ms` must be the same timestamp used for all PIT filtering decisions.
- It must be possible to reconstruct the classification given the same `observation_ts_ms` and available data.
- The timestamp must not be ambiguous or derived from future data.

**Provenance requirement**: The classification output must include `observation_ts_ms` in the provenance dict.

### 1.3 Historical Universe Membership Must Use the Latest Valid Snapshot at or Before Observation Time

**Requirement**: The universe of assets at time t is the snapshot with the largest `generated_at_ms <= observation_ts_ms`.

```
universe_snapshot(t) = max{snapshot : snapshot.generated_at_ms <= observation_ts_ms}
```

- If no such snapshot exists (i.e., all snapshots have `generated_at_ms > observation_ts_ms`), the classification returns `UNKNOWN`.
- The strategy uses the provided `universe_snapshot`; the regime classifier must respect the same PIT filtering.
- No forward-filling of universe membership: if `universe_snapshot is None`, return `UNKNOWN`.

**Formal PIT Predicate for Snapshots**:

```
PIT_snapshot(t, observation_ts_ms) ≡ (universe_snapshot is None) → (classification = UNKNOWN)
                                                             ∨ (universe_snapshot.generated_at_ms <= observation_ts_ms)
```

### 1.4 Missing Historical Snapshots Must Produce an Explicit Limitation or UNKNOWN State

**Requirement**: If the universe snapshot is missing at the observation timestamp, the classification must explicitly return `UNKNOWN`, not forward-fill or substitute.

- `universe_snapshot is None` → `classification = UNKNOWN`
- Provenance must include: `"snapshot_validity": "missing"` or `"snapshot_validity": "valid"` with the `generated_at_ms` value
- No assumption of universe membership from prior timestamps

### 1.5 No Future Data May Influence Historical Classification

**Requirement**: Hard constraint — no input, normalization parameter, threshold, or weight may use information from timestamps `> observation_ts_ms`.

**Violations that must be caught**:
- Rolling lookbacks that include future candles
- Volatility percentiles that include future observations
- EMA initialization using future closes
- Training-partition calibration that uses validation or test data
- Threshold selection that uses out-of-sample evidence

**Automated check**: Before any classification is produced, a PIT validation step must pass (see Section 2).

### 1.6 Normalization and Thresholds Must Not Use Future Observations

**Requirement**: All normalization parameters (means, stddevs, percentiles, weights, thresholds) must be computed from data strictly before the classification timestamp.

- **Training-partition only**: μ, σ, thresholds, and weights are calibrated on T_train (first chronologically) and then frozen.
- **No incremental updating**: Parameters are not recomputed as new observations come in.
- **No rolling normalization**: Mean and stddev are not recalculated at each timestamp using a window that includes future data.

**Formal guarantee**: 

```
∀ parameter p used in classification at time t: p = f(data from timestamps < t)
```

If any parameter violates this, the classification returns `UNKNOWN`.

### 1.7 Regime Transitions Must Be Timestamped and Reproducible

**Requirement**: When a regime classification changes from state A to state B, the `observation_ts_ms` of the transition must be recordable.

- Same inputs at same timestamp → same classification (deterministic)
- Transition list: `[(ts_1, state_A), (ts_2, state_B), ...]` where each `ts_i` is the `observation_ts_ms` at which the classification changed
- Reproducibility: Given the same dataset and same chronological splits, the same transition timestamps are produced

### 1.8 1D Confirmation and 4H Classification Interaction

**Requirement**: A 4H regime classification is **provisional** until 1D confirmation.

**1D Confirmation Definition**:

```
1D_confirmation(t) = 
  "confirmed"  if ≥ majority of 4H observations within the 1D window 
                 [t - 86400000, t] (i.e., exactly 6 completed 4H candles 
                  with open_time_ms <= t) support the same 4H regime 
                 classification
  "provisional" otherwise
```

**1D Window**: All 4H candles with `open_time_ms ∈ [t - 86400000, t]` and `open_time_ms <= t`.

**Classification Status**:
- `"provisional"`: 4H classification identified but not yet confirmed by 1D aggregation
- `"confirmed"`: 1D confirmation met; the regime is now "locked in" for the observation period

**Output Field**: `"status": "provisional" | "confirmed"` in the regime output dict.

### 1.9 1H Data in Regime Engine

**Requirement**: The **initial regime engine** (Phase 4.4.1) **excludes 1H data**.

- Regime classification uses only 4H timeframe candles with `open_time_ms <= observation_ts_ms`
- 1H data may be incorporated in Phase 4.4.2 as an optional refinement, not a requirement of this milestone
- **If 1H data is incidentally used** (e.g., in a subsequent phase): it must still respect `open_time_ms_1H <= observation_ts_ms`; 1H future data must not influence the classification

**Rationale**: Reducing complexity to the 4H timeframe ensures the PIT integrity problem is manageable in this first milestone; 1H data adds additional lookback and snapshot consistency challenges.

## 2. PIT Validation Step (Pre-Classification)

Before any regime classification is produced, the following PIT validation must pass:

```python
def validate_pit(observation_ts_ms, candles_by_symbol, universe_snapshot):
    """
    Validate point-in-time integrity before regime classification.
    Returns (valid: bool, reason: str | None).
    """
    # 1. Check universe snapshot
    if universe_snapshot is None:
        return False, "missing_universe_snapshot"
    
    if universe_snapshot["generated_at_ms"] > observation_ts_ms:
        return False, f"snapshot future: generated_at_ms={universe_snapshot['generated_at_ms']} > observation_ts_ms={observation_ts_ms}"
    
    # 2. Check all candles used in computation
    for sym, candles in candles_by_symbol.items():
        for c in candles:
            if c["open_time_ms"] > observation_ts_ms:
                return False, f"future candle for {sym}: open_time_ms={c['open_time_ms']} > observation_ts_ms={observation_ts_ms}"
    
    # 3. If all checks pass
    return True, None
```

**If `valid = False`**: The regime classifier must return `{"classification": "UNKNOWN", "confidence": 0, "provenance": {"pit_reason": reason}}`.

**If `valid = True`**: Normal classification proceeds.

## 3. 1H Data Exclusion Rationale

| Concern | Resolution |
|---------|------------|
| **1H candle PIT filtering** | 1H candles have their own `open_time_ms`; must be `<= observation_ts_ms` — adds an additional filtering layer |
| **1H snapshot consistency** | Universe snapshots are generated at 4H granularity; 1H snapshots may not exist or may have different generation timestamps |
| **Look-ahead risk** | 1H data is closer to real-time; including it increases the risk of using data that appears available but is actually from a future relative period |
| **Complexity reduction** | Phase 4.4.1 focuses on 4H; 1H is deferred to Phase 4.4.2 |
| **Deterministic reproducibility** | 4H only ensures each observation has a clear, auditable candle boundary |

**Formal statement**: The Phase 4.4.1 regime engine classifies using only 4H timeframe data. 1H data is excluded from the initial engine implementation.

## 3. PIT Validation Step Summary

| Check | Pass Condition | Fail Action |
|-------|---------------|-------------|
| Universe snapshot exists | `universe_snapshot is not None` | Return `UNKNOWN` |
| Snapshot timestamp validity | `generated_at_ms <= observation_ts_ms` | Return `UNKNOWN` with reason |
| All candle timestamps | `c.open_time_ms <= observation_ts_ms ∀ c` | Return `UNKNOWN` with reason (which candle failed) |
| Overall PIT status | All above pass | Normal classification proceeds |
| Any PIT failure | Any check fails | Return `UNKNOWN`; do not produce regime classification |

## 4. PIT Integrity Checklist (for Every Classification)

- [x] Universe snapshot `generated_at_ms <= observation_ts_ms`
- [x] All used candles `open_time_ms <= observation_ts_ms`
- [x] No future candle data in any lookback computation
- [x] No forward-filled universe membership
- [x] Observation timestamp is auditable and reproducible
- [x] 1D confirmation uses only 4H candles within the 1D window
- [x] 1H data excluded from initial engine (deferred to 4.4.2)
- [x] Normalization parameters from training partition only
- [x] Thresholds and weights frozen after calibration
- [x] Classification returns `UNKNOWN` (not error or substitute) on any PIT failure

---
*All point-in-time requirements are enforceable via the PIT validation step (Section 2). Any violation results in `UNKNOWN` output, not a substituted or forward-filled value. The goal is audit-grade causal integrity, not just "reasonable" filtering.*