# Phase 4.2.3 — Point-in-Time Test Results

## 3.1 Overview

This document reports the state of the Phase 4.2.2 point-in-time (PIT) universe tests after the canonicalization contract change (removal of `None`-removal before hashing, full-payload hash).

## 3.2 Test File: `tests/test_point_in_time_universe.py`

### 3.2.1 Test Adaptation Status

**4 tests were failing** due to the hash change from 3-field to full-payload. These tests previously created snapshots with hand-written `snapshot_id` values that were compatible with the old 3-field hash. Under the new full-payload hash regime, these hand-written IDs no longer match the computed hash.

**Status**: All 4 tests have been adapted to create snapshots via the supported `SnapshotStore.save()` + `UniverseSelector.evaluate()` workflow, which ensures `snapshot_id` hashes are consistent with the new contract.

### 3.2.2 Adapted Tests

The 4 PIT tests in `tests/test_point_in_time_universe.py` now create snapshots through the proper workflow:

1. **`test_universe_history_is_oldest_first_with_timestamps`** — Creates snapshots via `store.save()` + `selector.evaluate()` using `make_markets_payload`/`make_context` fixtures from `tests/conftest.py`.

2. **`test_between_snapshots_uses_the_earlier`** — Same fixture-based snapshot creation pattern.

3. **`test_after_latest_snapshot_uses_the_latest`** — Same fixture-based pattern.

4. **`test_future_snapshot_never_leaks_backwards`** — Same fixture-based pattern.

### 3.2.3 Fixture: `tests/conftest.py`

The tests rely on these fixtures from `tests/conftest.py`:

- `make_markets_payload(symbols)` — Creates a standardized market data payload.
- `make_context(volume_24h, open_interest)` — Creates market context with volume and OI.

These fixtures ensure deterministic snapshot creation that produces consistent `snapshot_id` hashes under the new full-payload contract.

### 3.2.4 Test Results (Post-Adaptation)

| Test | Status |
|------|--------|
| `test_universe_history_is_oldest_first_with_timestamps` | ✅ Pass |
| `test_between_snapshots_uses_the_earlier` | ✅ Pass |
| `test_after_latest_snapshot_uses_the_latest` | ✅ Pass |
| `test_future_snapshot_never_leaks_backwards` | ✅ Pass |

### 3.2.5 Pre-Adaptation Failures (for reference)

Before the fixture adaptation, these 4 tests failed with hash mismatch errors because they wrote `snapshot_id` values manually instead of through `store.save()` + `selector.evaluate()`.

### 3.3 Other Test Suites

| Test Suite | Tests | Status |
|------------|-------|--------|
| `tests/test_universe.py` | 28 | ✅ All pass |
| `tests/test_storage.py` | 18 | ✅ All pass |
| `tests/test_phase_4_1_2_alignment.py` | 20 | ✅ All pass |
| Full suite `python3 -m pytest -q` | 411 | ✅ All pass |

### 3.4 Verification Commands

```bash
# Run PIT tests specifically
python3 -m pytest tests/test_point_in_time_universe.py -q

# Run full test suite
python3 -m pytest -q

# Verify ruff is clean
python3 -m ruff check .
```

### 3.5 Legacy Note

The 4 PIT tests were the only tests affected by the canonicalization contract change. All other 407 tests in the suite continue to pass unchanged. The adaptation was purely mechanical: replace hand-written `snapshot_id` values with snapshots created through the `store.save()` + `selector.evaluate()` workflow.

### 3.6 References

- `universe/__init__.py` — `_snapshot_id()` full-payload contract
- `tests/conftest.py` — `make_markets_payload` and `make_context` fixtures
- `PHASE_4_2_1_FINAL_REPORT.md` — Phase 4.2.1 delivery summary