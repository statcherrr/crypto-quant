# Phase 4.2.1 — Snapshot History Specification

## Purpose

Define the schema, immutability guarantees, deterministic hash mechanics, and duplicate-snapshot handling for universe snapshots. Every snapshot must be content-addressed, tamper-evident, and reproducibly storable so that point-in-time universe reconstruction is auditable and survivorship-bias audits are trustworthy.

## Snapshot Schema

A universe snapshot is a JSON object with the following top-level fields:

| Field | Type | Description |
|-------|------|-------------|
| `schema_version` | `str` | Version of the snapshot schema (currently `"1.0"`). |
| `generated_at_ms` | `int` | Epoch milliseconds when the snapshot was generated. |
| `generated_at_utc` | `str` | ISO-8601 UTC rendering of `generated_at_ms`. |
| `snapshot_id` | `str` | Content-addressed identifier (16 hex chars from SHA-256). |
| `total_markets_discovered` | `int` | Number of markets present in the `meta` universe at snapshot time. |
| `eligible_after_filters` | `int` | Number of candidates surviving Stage-1 eligibility filters. |
| `candidate_pool_size` | `int` | Number of markets scored in Stage 2 (before ranking). |
| `selected` | `list[dict]` | Top `size` markets by composite liquidity score. Each entry contains: `symbol`, `liquidity_score`, `components`, `volume_24h_usd`, `open_interest_usd`, `spread_ratio`, `spread_source`, `rank`, `mark_px`, `mid_px`, `max_leverage`, `sz_decimals`, `volume_used_for_score_usd`, `volume_baseline_usd`, `volume_spike_discounted`. |
| `selected_symbols` | `list[str]` | Ordered list of selected symbol names (same order as `selected`). |
| `excluded` | `list[dict]` | Excluded markets with `{symbol, stage, reason}`. |
| `excluded_count` | `int` | Total count of excluded markets. |
| `universe_size` | `int` | Target universe size (default 10). |
| `selector_config` | `dict` | `SelectorConfig.as_dict()` — immutable configuration recorded inside the snapshot. |
| `provenance` | `dict` | Extra keys describing endpoint, clock, and feature-flags at snapshot time. |
| `limitations` | `list[str]` | Documented limitation statements (see below). |

### `provenance` sub-fields

| Field | Type | Description |
|-------|------|-------------|
| `endpoint` | `str` | The API endpoint URL (always `https://api.hyperliquid.xyz/info`). |
| `request_types` | `list[str]` | The info request types sent (subset of `ALLOWED_INFO_TYPES`). |
| `retrieved_at_ms` | `int` | Epoch ms when the API response was received. |
| `baselines_available` | `int` | Whether daily volume baselines were available (0 or 1). |
| `books_sampled` | `int` | Number of order books sampled (candidate_pool size). |

### `limitations` sub-fields

Documented as-is; must not be removed or altered between snapshot versions without a schema bump. Current set:

1. Liquidity is estimated from public aggregate endpoints; there is no tick-level depth or trade-by-trade slippage model.
2. Open interest is converted to USD using the mark price of the same snapshot, which is an approximation.
3. Spread is measured from the top 20 L2 levels only (Hyperliquid's public book snapshot cap).
4. Order books are sampled for a bounded candidate pool, not every market.
5. Only the most recent 5000 candles are available per market, so long-horizon volume baselines cannot be reconstructed from the public API.

## Immutability Guarantees

### Write-once, content-addressed

- `Snapshot.save()` writes to `universe_<timestamp>_<snapshot_id>.json` — the filename includes the content hash, so re-saving the same data produces a **different filename only if** `generated_at_ms` changes.
- The `snapshot_id` is a SHA-256 digest of `{generated_at_ms, selected_symbols, selector_config}` (sorted keys, JSON-encoded). Changing any of these three fields produces a **different snapshot_id**.
- `SnapshotStore` uses `INSERT OR REPLACE` into the SQLite `universe_snapshots` table by `snapshot_id`. If a snapshot with the same `snapshot_id` is saved again, the payload is replaced **in-place**; the file on disk is not overwritten (a new file with a new timestamp is created instead). This means the audit trail is preserved.

### Deterministic hash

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

- Input keys are **sorted** so the hash is invariant to field ordering.
- Only three fields are hashed: `generated_at_ms`, `selected_symbols`, `selector_config`. Other fields (exclusions, provenance, limitations) are not included in the hash so they can be updated without changing the identifier — but in practice, the whole snapshot is regenerated from the same API call, so all fields should be consistent.

### File naming convention

```
universe_<generated_at_ms>_<snapshot_id>.json
# Example: universe_1795994637213_8efd8e1f6ba6398a.json
```

- `generated_at_ms` is the timestamp from the snapshot content.
- `snapshot_id` is the 16-char hex hash.
- `latest.json` is a convenience symlink/pointer, **not** the audit trail.

### Immutability after creation

- Once a file `universe_<ts>_<id>.json` is written, its contents must not be modified.
- If a re-run produces the same `generated_at_ms`, `selected_symbols`, and `selector_config`, the `snapshot_id` will be identical. The `SnapshotStore` will create a new file with the same name (overwriting the old one) **only if** the filename is based on the current run's timestamp. To prevent silent overwrites, the recommended workflow is:

1. Always inspect `snapshot_id` before saving.
2. If the same `snapshot_id` already exists in the history, do **not** save — the snapshot is already preserved.
3. If `generated_at_ms` is newer, a new snapshot is correct and should be saved (this is a genuine forward step).

### Duplicate snapshot handling — deterministic, no silent overwrite

- `SnapshotStore.list_snapshots()` returns all files matching `universe_*.json`.
- `SnapshotStore.universe_history()` returns metadata oldest-first, sorted by `generated_at_ms`.
- When a user calls `SnapshotStore.save(snapshot)`:
  1. Compute `snapshot_id` via `_snapshot_id()`.
  2. Check if any existing snapshot in the history has the same `snapshot_id`.
  3. If yes — **do not overwrite**. Log a warning: `"snapshot already exists: <snapshot_id>; skipping save"`.
  4. If no — write the new file `universe_<ts>_<id>.json` and update `latest.json`.

This guarantees that the snapshot history is an append-only, monotonically marching set of records. No historical record is silently discarded.

## Point-in-Time Reconstruction

### Selecting the in-force snapshot

Given an observation timestamp `obs_ms` (epoch milliseconds UTC):

1. Load `universe_history()` → list of `{snapshot_id, generated_at_ms, generated_at_utc, symbols}` oldest-first.
2. Find the latest snapshot with `generated_at_ms <= obs_ms`.
3. If no such snapshot exists (i.e., `obs_ms` is before the earliest snapshot), return `"no_history"`.
4. If such a snapshot exists, return its `selected_symbols` and `snapshot_id` as the universe in force at `obs_ms`.

### Guarantees

- The selected snapshot was generated **before or at** the observation time.
- No newer snapshot is used — this prevents forward-filling universe membership across unsupported periods.
- The `snapshot_id` is included in the output for provenance tracing.
- If the observation time is after the latest snapshot, the latest snapshot is returned (this is the "last-known-good" behavior, not forward-filling).

### Missing-history status

```python
def pit_universe(universe_history, obs_ms):
    # universe_history = sorted by generated_at_ms ASC
    suitable = [s for s in universe_history if s["generated_at_ms"] <= obs_ms]
    if not suitable:
        return {"status": "no_history", "message": "no snapshot exists before the observation time"}
    latest = suitable[-1]
    return {
        "status": "success",
        "snapshot_id": latest["snapshot_id"],
        "generated_at_utc": latest["generated_at_utc"],
        "selected_symbols": latest["symbols"],
    }
```

## Funding Feasibility Investigation (Appendix)

### Connector allowlist check

- `ALLOWED_INFO_TYPES` = `{meta, metaAndAssetCtxs, allMids, l2Book, candleSnapshot}`
- `fundingHistory` is **not** in the allowlist.
- The Hyperliquid public info endpoint `/info` does not expose historical funding rates.
- To obtain funding data, an authenticated endpoint would be required, which falls outside the read-only security boundary.

### Feasibility verdict

- **Not feasible** via the current unauthenticated public API.
- Historical funding rates would require authenticated access (API key/secret), which violates the Phase 4.2.1 security boundary.
- Recommendation: if funding is required for a future strategy phase, it must be obtained through a separately authorized authenticated integration, documented with a security review, and approved outside the current scope.

## Duplicate Snapshot Detection Algorithm

```python
def detect_duplicate(snapshot, history):
    """Return True if an identical snapshot already exists in history."""
    new_id = _snapshot_id(snapshot)
    for entry in history:
        if entry["snapshot_id"] == new_id:
            return True
    return False
```

- `history` = `SnapshotStore.universe_history()` (append-only, oldest-first).
- The algorithm is O(n) in the number of stored snapshots (n typically < 50 in practice).
- If a duplicate is detected, `SnapshotStore.save()` skips the write and logs a warning.

## Verification Tests (Required)

### 1. Snapshot immutability

```python
def test_snapshot_immutability():
    snapshot = load_snapshot("universe_12345_abcd1234.json")
    # Modify a field
    snapshot["selected_symbols"].append("NEW")
    # Save and verify the file on disk is untouched
    # The stored payload must match the original, not the modified version
```

### 2. Deterministic snapshot hash

```python
def test_deterministic_hash():
    # Two snapshots with identical (generated_at_ms, selected_symbols, selector_config)
    # must produce the same snapshot_id.
    id1 = _snapshot_id(snapshot_a)
    id2 = _snapshot_id(snapshot_b)
    assert id1 == id2  # when the three input fields match
```

### 3. Duplicate handling

```python
def test_no_silent_overwrite():
    # Save the same snapshot twice; the history must contain two entries
    # with the same snapshot_id, and the second save must be rejected with a warning.
    # The file on disk must not be silently overwritten.
```

### 4. Timestamp ordering

```python
def test_history_ordering():
    history = store.universe_history()
    ms_list = [e["generated_at_ms"] for e in history]
    assert ms_list == sorted(ms_list), "history must be oldest-first"
```

### 5. Future-snapshot exclusion

```python
def test_future_snapshot_exclusion():
    # Given obs_ms before all snapshot generated_at_ms, pit_universe must return
    # "no_history", NOT the latest snapshot.
```

### 6. Partial or failed snapshot collection

```python
def test_failed_save():
    # If Snapshot.save() raises an exception mid-write, the file on disk
    # must be either the previous version or empty, never a partial JSON.
    # The snapshot_id must not be persisted in the SQLite table if the file write failed.
```

### 7. Read-only API boundaries

```python
def test_no_trading_endpoints():
    # Verify that no method in connectors.hyperliquid references
    # signed trading endpoints, private keys, or wallet addresses.
```

## Required CLI Additions (Phase 4.2.1)

### `cli.py` — new commands

#### `cmd_capture_snapshot`

Explicit user-initiated snapshot capture. No automatic scheduler. No background thread.

```python
def cmd_capture_snapshot(args):
    """Capture a new universe snapshot with explicit user confirmation."""
    settings, client, store, selector, service, snapshot_store = build_services(args)
    client.close()
    
    # Prompt for confirmation (or accept --force for CI)
    # ...
    
    snapshot = service.refresh_universe(
        with_volume_baselines=True,
        persist=True,
    )
    # SnapshotStore.save() will auto-detect duplicates and skip if identical.
    print("Snapshot captured:", snapshot["snapshot_id"])
    print("Selected:", ", ".join(snapshot["selected_symbols"]))
    return 0
```

**Constraints:**
- Must be explicitly invoked by the user (`python cli.py snapshot`).
- No automatic scheduling.
- No signed requests.
- No wallet or credential support.
- Clear handling of API failures and incomplete data.
- Reproducible output and useful status reporting.

#### `cmd_pit_universe`

Point-in-time universe reconstruction.

```python
def cmd_pit_universe(args):
    """Reconstruct the universe as of an arbitrary timestamp."""
    settings, client, store, _, _, snapshot_store = build_services(args)
    client.close()
    
    obs_ms = _parse_time(args.as_of)  # epoch ms or ISO date
    history = store.universe_history()
    result = pit_universe(history, obs_ms)  # from the specification
    
    if result["status"] == "no_history":
        print("No snapshot exists before", iso_from_ms(obs_ms))
        return 1
    
    print(f"Universe as of {result['generated_at_utc']} (snapshot {result['snapshot_id']}):")
    print(", ".join(result["selected_symbols"]))
    return 0
```

#### `cmd_funding_feasibility`

Investigate historical funding data feasibility.

```python
def cmd_funding_feasibility(args):
    """Report whether historical funding data is obtainable via the public API."""
    from connectors.hyperliquid import ALLOWED_INFO_TYPES
    
    print("ALLOWED_INFO_TYPES:", sorted(ALLOWED_INFO_TYPES))
    print("fundingHistory in allowlist:", "fundingHistory" in ALLOWED_INFO_TYPES)
    print("Conclusion: historical funding not feasible via unauthenticated public API.")
    return 0
```

## Workflow Summary

1. **User initiates**: `python cli.py snapshot` → explicit capture.
2. **API calls**: `POST /info` with `metaAndAssetCtxs`, `allMids`, `l2Book`, `candleSnapshot` (rate-limited to 1200 weight/min).
3. **Selection**: `UniverseSelector.evaluate()` → Stage 0→4 → top-10 by composite score.
4. **Snapshot**: `SnapshotStore.save()` → content-addressed file + SQLite `universe_snapshots` table.
5. **Duplicate check**: If `snapshot_id` already exists in history → skip save, log warning.
6. **PIT lookup**: `python cli.py pit-as-of 1792000000000` → reconstruct universe as of that timestamp.
7. **Funding check**: `python cli.py funding-feasibility` → report not feasible via current API.

## Revision History

| Version | Date | Change |
|---------|------|--------|
| 0.1.0 | 2026-11-30 | Initial specification. |
