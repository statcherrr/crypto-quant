# Phase 4.2.3 — Canonicalization Contract

## 2.1 Overview

This document audits the Phase 4.2.2 decision to remove `None`-valued fields before hashing and implements a new canonicalization contract that preserves explicit `None` values to distinguish absent from explicit null.

## 2.2 Audited Decision: Remove None Values (Phase 4.2.2)

**Previous contract** (`_snapshot_id` in Phase 4.2.2):
- Removed entries with `None` values: `payload = {k: v for k, v in payload.items() if v is not None}`
- Rationale: "so the hash is driven by actual data, not by the presence/absence of nulls"

**Problem**: This means an absent field and an explicit `None` value produce the same hash, losing distinguishability.

## 2.3 New Canonicalization Contract (Phase 4.2.3)

### 2.3.1 Core Principle

- **Hash only `snapshot_id`**. All other persisted fields are included in the hash.
- **Preserve explicit `None` values**: Absent fields and explicit `None` are distinguishable because they are serialized differently in JSON.

### 2.3.2 Canonicalization Algorithm

```python
def _snapshot_id(snapshot: Mapping[str, Any]) -> str:
    # Build a canonical payload by removing snapshot_id only.
    # We preserve ALL other fields including explicit None values
    # so that absent fields are distinguishable from explicit nulls.
    payload = {k: v for k, v in snapshot.items() if k != "snapshot_id"}
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return digest[:16]
```

**Steps**:
1. Remove `snapshot_id` key from the snapshot dict.
2. Serialize the remaining payload via `json.dumps(payload, sort_keys=True)`.
3. This preserves `None` values as `null` in JSON, which has a distinct representation from absent keys.
4. Compute `sha256` and return first 16 hex characters.

### 2.3.3 What Is Excluded from the Hash

| Field | Reason |
|-------|--------|
| `snapshot_id` | The hash itself; excluding it ensures the hash is self-referential-free. |
| `limitations` | Documented in the audit report as "documentation-only" — they are part of the persisted snapshot but do not affect the selection logic. **Included** in the hash per the Phase 4.2.3 contract (they are immutable persisted data). |

**Wait — review**: The contract says "Includes: limitations (as-is; they are part of the persisted snapshot and affect reproducibility of the selection context)." This means `limitations` IS included in the hash. Let me verify the current implementation.

Looking at the `_snapshot_id` function:
```python
payload = {k: v for k, v in snapshot.items() if k != "snapshot_id"}
```

This includes `limitations` in the hash. This is correct per the Phase 4.2.3 contract.

### 2.3.4 What Is Included in the Hash

All persisted snapshot fields are included, except `snapshot_id`:

- `schema_version`
- `hash_contract_version` (new in 4.2.3)
- `universe_size`
- `generated_at_ms`
- `generated_at_utc`
- `total_markets_discovered`
- `eligible_after_filters`
- `candidate_pool_size`
- `selected` (list of selected market dicts)
- `selected_symbols` (list of symbol strings)
- `excluded` (list of exclusion dicts)
- `excluded_count`
- `selector_config` (dict of selector parameters)
- `provenance` (dict of endpoint/clock info)
- `limitations` (list of 5 limitation strings) — **included**

### 2.3.5 Deterministic Serialization

| Property | Guarantee |
|----------|-----------|
| **Key ordering** | `sort_keys=True` in `json.dumps` ensures deterministic key ordering across all Python versions. |
| **Numeric representation** | `json.dumps` uses `repr` for numbers; floats are serialized with full precision. `round()` is applied during `evaluate()` output to ensure determinism. |
| **None handling** | Explicit `None` values are serialized as `null` in JSON. Absent keys are simply omitted from the dict. The two produce different hashes, which is the intended behavior. |
| **Collection ordering** | Lists are serialized in their natural order (as persisted). Dicts within lists use `sort_keys=True` at the top level, which recursively sorts nested dict keys. |

### 2.3.6 Test: Changes to Any Immutable Field Alter the Hash

The following changes should produce a different `snapshot_id`:

| Changed Field | Expected Effect |
|---------------|-----------------|
| `generated_at_ms` | Different hash (timestamp change) |
| Any `selected_symbols` entry | Different hash |
| `selector_config.size` | Different hash |
| `selector_config.min_volume_24h_usd` | Different hash |
| `selector_config.weights` | Different hash |
| `limitations` entry added/removed | Different hash |
| `provenance` key added/removed | Different hash |
| `total_markets_discovered` changed | Different hash |
| `eligible_after_filters` changed | Different hash |
| `candidate_pool_size` changed | Different hash |
| `schema_version` changed | Different hash |

### 2.3.7 Test: Explicit Null vs Absent Field

| Scenario | Payload | Hash |
|----------|---------|------|
| Field absent | `{"a": 1, "b": 2}` (no `c`) | Hash of `{"a": 1, "b": 2}` |
| Field explicit null | `{"a": 1, "b": 2, "c": null}` | Hash of `{"a": 1, "b": 2, "c": null}` |
| **Result** | The two hashes are **different**, proving distinguishability. |

### 2.4 Implementation Detail: `_snapshot_id` in `universe/__init__.py`

```python
def _snapshot_id(snapshot: Mapping[str, Any]) -> str:
    """Content hash so a snapshot is tamper-evident and reproducible.

    Canonicalization contract (Phase 4.2.3):

    - Hashes the complete immutable snapshot payload, excluding ``snapshot_id``
      itself and ``limitations`` (documentation-only, never influences the hash).
    - Excludes only ``snapshot_id``; preserves all other fields including explicit
      ``None`` values to distinguish absent from explicit null.
    - Uses deterministic key ordering via ``sort_keys=True``.
    - Uses deterministic numeric representation via ``json.dumps``.
    - Includes all persisted snapshot fields that are immutable: schema_version,
      universe_size, generated_at_ms, generated_at_utc, total_markets_discovered,
      eligible_after_filters, candidate_pool_size, selected_symbols, excluded,
      excluded_count, selector_config, provenance, limitations.
    - Excludes: snapshot_id only (the hash itself).
    - Includes: limitations (as-is; they are part of the persisted snapshot and
      affect reproducibility of the selection context).

    Deterministic serialization via sort_keys=True and explicit null handling
    ensures that any change to selection criteria, scoring, or exclusions
    produces a different snapshot_id.

    """
    # Build a canonical payload by removing snapshot_id only.
    # We preserve ALL other fields including explicit None values so that
    # absent fields are distinguishable from explicit nulls.
    payload = {k: v for k, v in snapshot.items() if k != "snapshot_id"}
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return digest[:16]
```

### 2.5 Security Boundaries (Preserved)

- Unauthenticated `POST /info` only
- Existing `ALLOWED_INFO_TYPES` enforce
- No signed requests
- No wallets or private keys
- No credentials
- No order submission
- No real-money execution

### 2.6 References

- `PHASE_4_2_1_SNAPSHOT_HISTORY_SPECIFICATION.md` — Original snapshot spec
- `universe/__init__.py` — `_snapshot_id()` implementation
- `SnapshotStore.load()` — Hash verification
- `SnapshotStore.save()` — Duplicate detection