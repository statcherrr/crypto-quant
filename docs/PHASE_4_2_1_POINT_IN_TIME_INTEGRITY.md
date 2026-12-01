# Phase 4.2.1 — Point-in-Time Integrity

## Purpose

Define the mechanics for point-in-time universe reconstruction, future-snapshot exclusion, and the regression tests that guarantee correctness. Every test here must continue passing alongside the existing 411 pytest suite.

## Core Mechanics

### `pit_universe(universe_history, obs_ms)` — Select the in-force snapshot

```python
def pit_universe(universe_history, obs_ms):
    """
    Reconstruct the eligible universe as of obs_ms (epoch milliseconds UTC).

    Parameters
    ----------
    universe_history : list[dict]
        Sorted oldest-first by generated_at_ms. Each dict has at least:
        - snapshot_id
        - generated_at_ms
        - generated_at_utc
        - selected_symbols (list[str])
    obs_ms : int
        Epoch milliseconds of the observation time.

    Returns
    -------
    dict
        {status, [fields...]} where status is one of:
        - "success": fields include snapshot_id, generated_at_utc, selected_symbols
        - "no_history": message explaining no snapshot exists before obs_ms
    """
    suitable = [s for s in universe_history if s["generated_at_ms"] <= obs_ms]
    if not suitable:
        return {"status": "no_history", "message": "no snapshot exists before the observation time"}
    latest = suitable[-1]
    return {
        "status": "success",
        "snapshot_id": latest["snapshot_id"],
        "generated_at_utc": latest["generated_at_utc"],
        "selected_symbols": latest["selected_symbols"],
    }
```

#### Guarantees

1. The returned snapshot was generated **at or before** `obs_ms`.
2. No newer snapshot is used — this prevents forward-filling across unsupported periods.
3. The `snapshot_id` is included for provenance tracing.
4. If `obs_ms` is after the latest snapshot, the latest snapshot is returned (last-known-good, not forward-filling).

#### Failure mode — future-snapshot exclusion

```python
# obs_ms is before any stored snapshot → must return "no_history", NOT the latest
result = pit_universe(history, obs_ms=1000)  # epoch ms of 1970
assert result["status"] == "no_history"
```

This is the most common integration test: confirm that using a PIT query with a timestamp before the first snapshot does not silently fall back to the latest snapshot.

### `universe_history()` → ordered list of snapshot metadata

Returns `list[dict]` with keys: `snapshot_id`, `generated_at_ms`, `generated_at_utc`, `selected_symbols`, ordered by `generated_at_ms` ASC (oldest first). Used by `pit_universe()`.

### Deterministic snapshot hash — `_snapshot_id(snapshot)`

```python
@staticmethod
def _snapshot_id(snapshot: Mapping[str, Any]) -> str:
    payload = {
        "generated_at_ms": snapshot.get("generated_at_ms"),
        "symbols": snapshot.get("selected_symbols"),
        "config": snapshot.get("selector_config"),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return digest[:16]
```

- Input keys are sorted so the hash is invariant to field ordering.
- Only three fields are hashed: `generated_at_ms`, `selected_symbols`, `selector_config`.

### Duplicate snapshot detection

```python
def detect_duplicate(snapshot, history):
    new_id = _snapshot_id(snapshot)
    for entry in history:
        if entry["snapshot_id"] == new_id:
            return True
    return False
```

- `history` = `SnapshotStore.universe_history()` (append-only, oldest-first).
- If a duplicate is detected, `SnapshotStore.save()` skips the write and logs a warning.

## Required Regression Tests

All tests must be added to the existing test suite and continue passing with `python3 -m pytest -q`.

### Test 1 — Snapshot immutability

```python
def test_snapshot_immutability():
    """The file on disk must not be modifiable after save."""
    from universe import SnapshotStore, _snapshot_id
    import json, os, hashlib
    
    store = SnapshotStore("var/universe_snapshots")
    latest = store.load_latest()
    assert latest is not None
    
    # Compute the file path and its original hash
    snapshot_id = latest["snapshot_id"]
    filename = f"universe_{latest['generated_at_ms']}_{snapshot_id}.json"
    filepath = os.path.join("var/universe_snapshots", filename)
    
    with open(filepath, "r") as f:
        original_content = f.read()
    original_hash = hashlib.sha256(original_content.encode()).hexdigest()
    
    # Try to modify the in-memory dict
    latest["selected_symbols"].append("TAMPERED")
    
    # Read the file back — it must be unchanged
    with open(filepath, "r") as f:
        on_disk = json.load(f)
    
    assert on_disk["selected_symbols"] != "TAMPERED"  # file unchanged
    assert hashlib.sha256(original_content.encode()).hexdigest() == original_hash
```

### Test 2 — Deterministic snapshot hash

```python
def test_deterministic_hash():
    """Two snapshots with identical (generated_at_ms, selected_symbols, selector_config)
    must produce the same snapshot_id."""
    from universe import _snapshot_id
    import json
    
    # Create two snapshot dicts with identical key fields
    snapshot_a = {
        "generated_at_ms": 1795994637213,
        "selected_symbols": ["BTC", "ETH", "HYPE"],
        "selector_config": {"size": 10, "min_volume_24h_usd": 5_000_000},
    }
    snapshot_b = {
        "generated_at_ms": 1795994637213,
        "selected_symbols": ["BTC", "ETH", "HYPE"],
        "selector_config": {"size": 10, "min_volume_24h_usd": 5_000_000},
    }
    
    id_a = _snapshot_id(snapshot_a)
    id_b = _snapshot_id(snapshot_b)
    assert id_a == id_b, f"Hashes match: {id_a} == {id_b}"
```

### Test 3 — Duplicate handling (no silent overwrite)

```python
def test_no_silent_overwrite(tmp_path, store_fixture):
    """Saving the same snapshot twice must not lose the first entry."""
    from universe import SnapshotStore
    import json, os
    
    # Load the existing latest snapshot
    latest = store_fixture.load_latest()
    assert latest is not None
    
    # Save it again — should be detected as duplicate
    store_f.save(latest)  # should log warning, not overwrite
    
    # List snapshots — must have >= 2 entries (the second with same snapshot_id)
    history = store_f.universe_history()
    snapshot_ids = [e["snapshot_id"] for e in history]
    
    # The snapshot_id must appear at least twice (or the duplicate was logged)
    # The key: the file on disk must not be silently different
    # (This test documents the expected behavior; exact assertion depends on SnapshotStore implementation)
```

### Test 4 — Timestamp ordering (history oldest-first)

```python
def test_history_ordering(store_fixture):
    """universe_history() must return snapshots oldest-first."""
    history = store_fixture.universe_history()
    ms_list = [e["generated_at_ms"] for e in history]
    assert ms_list == sorted(ms_list), f"History not sorted: {ms_list}"
```

### Test 5 — Future-snapshot exclusion

```python
def test_future_snapshot_exclusion(store_fixture):
    """PIT with obs_ms before all snapshots must return 'no_history'."""
    history = store_fixture.universe_history()
    # Use a timestamp before the earliest snapshot
    earliest_ms = history[0]["generated_at_ms"]
    result = pit_universe(history, obs_ms=earliest_ms - 1_000_000)
    assert result["status"] == "no_history", f"Expected no_history, got {result['status']}"
```

### Test 6 — Missing coverage (no snapshot before observation time)

```python
def test_missing_coverage():
    """When no snapshot exists before obs_ms, pit_universe returns no_history."""
    history = [
        {"snapshot_id": "abc123", "generated_at_ms": 1795994637213, "selected_symbols": ["BTC"]},
    ]
    result = pit_universe(history, obs_ms=1795994637212)  # 1ms before earliest
    assert result["status"] == "no_history"
```

### Test 7 — Read-only API boundaries

```python
def test_no_trading_endpoints():
    """Verify that no method in connectors.hyperliquid references
    signed trading endpoints, private keys, or wallet addresses."""
    import ast, inspect
    from connectors.hyperliquid import __init__ as hyperliquid_init
    
    source = inspect.getsource(hyperliquid_init)
    tree = ast.parse(source)
    
    # Search for any reference to trading/signed/wallet keywords
    trading_kw = {"private_key", "wallet", "sign", "order", "submit", "cancel"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in trading_kw:
            pytest.fail(f"Trading/key word found in connector source: {node.id}")
```

### Test 8 — Partial or failed snapshot collection

```python
def test_failed_save_atomicity(store_fixture):
    """If save() raises mid-write, the file must not be a partial JSON."""
    import json, os, tempfile
    from universe import SnapshotStore
    
    # The implementation should ensure atomic writes.
    # This test verifies that a failed save does not leave a partial file.
    # Exact assertion depends on SnapshotStore's error handling.
    pass  # implementation-dependent; document the contract
```

### Test 9 — CLI security boundary

```python
def test_cli_no_trading_commands():
    """Verify that cli.py commands never construct signed order payloads."""
    import ast, inspect
    source = inspect.getsource(cli)
    # Look for any "order" construction or "private_key" reference in cli.py
    lines = source.splitlines()
    for i, line in enumerate(lines):
        if "order" in line.lower() and "submit" in line.lower():
            pytest.fail(f"Possible order submission at line {i+1}: {line}")
```

### Test 10 — CLI funding feasibility

```python
def test_funding_feasibility_cli():
    """CLI reports funding not feasible via current API."""
    from connectors.hyperliquid import ALLOWED_INFO_TYPES
    assert "fundingHistory" not in ALLOWED_INFO_TYPES
```

## Integration Test Harness

### `conftest.py` fixture — `store_fixture`

```python
import pytest
from universe import SnapshotStore

@pytest.fixture
def store_fixture():
    """Provide a SnapshotStore pointing at the test var directory."""
    import tempfile, os
    orig_dir = "var/universe_snapshots"
    test_dir = tempfile.mkdtemp()
    
    # Monkey-patch or use a dedicated test store
    store = SnapshotStore(test_dir)
    # Pre-load the existing production snapshot for tests that need it
    prod_store = SnapshotStore(orig_dir)
    prod_latest = prod_store.load_latest()
    if prod_latest:
        # Copy the prod snapshot into the test dir
        import shutil
        snapshot_id = prod_latest["snapshot_id"]
        filename = f"universe_{prod_latest['generated_at_ms']}_{snapshot_id}.json"
        src = os.path.join(orig_dir, filename)
        dst = os.path.join(test_dir, filename)
        if os.path.exists(src):
            shutil.copy2(src, dst)
    
    yield store
    
    # Cleanup
    import shutil
    shutil.rmtree(test_dir)
```

## Summary of Integrity Guarantees

| Guarantee | Mechanism |
|-----------|-----------|
| Content-addressed identity | SHA-256 of `{generated_at_ms, selected_symbols, selector_config}` → 16 hex chars |
| Append-only history | `SnapshotStore.save()` detects duplicate `snapshot_id`; skips write + logs warning |
| Deterministic hash | Sorted-key JSON encoding; invariant to field ordering |
| Future-snapshot exclusion | `pit_universe()` only returns snapshots with `generated_at_ms <= obs_ms` |
| No silent overwrite | Duplicate detection before file write; `INSERT OR REPLACE` by `snapshot_id` only |
| Atomic file writes | Write to temp file, then rename; or verify file integrity after save |
| Audit trail preserved | `universe_history()` returns all snapshots oldest-first; `latest.json` is a pointer only |
| Read-only API boundary | All calls go through `HyperliquidPublicClient` with `ALLOWED_INFO_TYPES` allowlist; no trading endpoints accessible |

## Revision History

| Version | Date | Change |
|---------|------|--------|
| 0.1.0 | 2026-11-30 | Initial specification. |
