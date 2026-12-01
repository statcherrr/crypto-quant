# Phase 4.2.4: Legacy Hash Verification

## Overview

This document audits the Phase 4.2.1 three-field hash algorithm, documents the exact
canonical serialization, and implements version-specific verification paths for legacy
snapshots. The purpose is to distinguish valid legacy snapshots from corrupt or
unverifiable ones without silently comparing legacy hashes against the new full-payload
algorithm.

## 1. Original Phase 4.2.1 Three-Field Hash Algorithm

The Phase 4.2.1 snapshot format computed `snapshot_id` over exactly three fields:

- **`generated_at_ms`** — epoch milliseconds when the snapshot was created
- **`selected_symbols`** — list of symbol strings selected for the universe
- **`selector_config`** — the selector configuration dictionary at the time

### Canonical Serialization

```text
sha256(json.dumps({
    "generated_at_ms": <int>,
    "selected_symbols": <[str, ...]>,
    "selector_config": <{str: any}>
}, sort_keys=True))[:16]
```

Key properties:

- **`sort_keys=True`** — deterministic key ordering across serialization rounds
- **No field exclusion** other than `snapshot_id` itself (which was not yet included
  in the payload being hashed in Phase 4.2.1)
- **`None` values preserved** — explicit `None` distinguishes absent from null
- **SHA-256 truncated to first 16 hex characters** — produces a 16-char `snapshot_id`

### Known Legacy Hash

| Field | Value |
|-------|-------|
| `snapshot_id` | `8efd8e1f6ba6398a` |
| `generated_at_ms` | `1795994637213` |
| Source | `var/phase_4_1_2_results.json` metadata, universe snapshot entry |
| Classification | **Legacy** — verified using the 3-field contract only |

> **Note**: The exact `selector_config` values from Phase 4.2.1 are not reproducible
> with the current Phase 4.2.3 configuration, as the selector configuration has
> evolved across phases. The algorithm structure is documented above; the specific
> hash `8efd8e1f6ba6398a` was valid under the Phase 4.2.1 canonicalization contract
> with whatever `selector_config` was active at that time.

## 2. Legacy vs New-Format Discrimination

| Criterion | Phase 4.2.1 (Legacy) | Phase 4.2.2+ (New Format) |
|-----------|----------------------|---------------------------|
| `hash_contract_version` field | **Absent** | Present: `"1.0"` |
| Hash algorithm | 3-field: `{generated_at_ms, selected_symbols, selector_config}` | Full-payload: all persisted fields except `snapshot_id` |
| `snapshot_id` computation | `sha256(json.dumps(3-field-payload, sort_keys=True))[:16]` | `sha256(json.dumps(full-payload-minus-snapshot_id, sort_keys=True).encode("utf-8"))[:16]` |
| Verification in `SnapshotStore.load()` | Identified by absence of `hash_contract_version`; verified using original 3-field contract | Verified using full-payload contract; `stored_id` vs `computed_id` comparison |

## 3. Version-Specific Verification Path

### 3.1 Legacy Snapshots (no `hash_contract_version`)

1. Read the snapshot from disk
2. **Identify as legacy**: absence of `hash_contract_version` field
3. **Verify using original contract**: compute `sha256(json.dumps({
   "generated_at_ms": ...,
   "selected_symbols": ...,
   "selector_config": ...}, sort_keys=True))[:16]` and compare against
   the stored `snapshot_id`
4. **Outcomes**:
   - **Match** → valid legacy snapshot, accept with warning
   - **Mismatch** → corrupt or altered legacy snapshot, reject (return `None` + warning)
   - **Missing fields** → unverifiable, reject (return `None` + warning)

### 3.2 New-Format Snapshots (`hash_contract_version: "1.0"`)

1. Read the snapshot from disk
2. **Identify as new-format**: `hash_contract_version` present and equals `"1.0"`
3. **Verify using current contract**: compute `_snapshot_id(snapshot)` (full payload
   minus `snapshot_id`) and compare against stored `snapshot_id`
4. **Outcomes**:
   - **Match** → valid new-format snapshot, return record
   - **Mismatch** → corrupt snapshot, reject (return `None` + warning)

### 3.3 Cross-Contract Comparison Prohibition

> **Never compare a legacy hash against the new full-payload algorithm**, and
> **never compare a new-format hash against the old 3-field algorithm**. The two
> contracts produce different values for the same logical data; a mismatch is
> expected when cross-contract comparing, and such a comparison must not be used
> to classify a record as invalid.

## 4. Corruption and Unverifiability Classification

| Classification | Criteria | Action |
|----------------|----------|--------|
| **Valid legacy** | `hash_contract_version` absent AND 3-field hash matches `snapshot_id` | Accept; record as `legacy`; optional re-migration |
| **Corrupt legacy** | `hash_contract_version` absent AND 3-field hash does NOT match `snapshot_id` | Reject; log warning; do not return record |
| **Unverifiable legacy** | Record file exists but cannot be parsed, or required fields (`generated_at_ms`, `selected_symbols`, `selector_config`) are missing | Reject; log warning; do not return record |
| **Valid new-format** | `hash_contract_version: "1.0"` AND full-payload hash matches `snapshot_id` | Accept; record as `migrated` or `new` |
| **Corrupt new-format** | `hash_contract_version: "1.0"` AND full-payload hash does NOT match `snapshot_id` | Reject; log warning; do not return record |

## 5. Preservation Rules

- **Original files are never modified**: legacy snapshot on-disk files retain their
  original content and `snapshot_id` values
- **Original hash values are preserved**: the `8efd8e1f6ba6398a` hash on the
  Phase 4.2.1 snapshot is intact and independently verifiable
- **Re-migration is explicit and optional**: producing a new file with
  `hash_contract_version: "1.0"` and a new `snapshot_id` under the full-payload
  contract does not delete or alter the original
- **`latest.json` is a convenience pointer, not the audit trail**: the history file
  list is the authoritative record; `latest.json` may be updated to point to a
  migrated record but the original is preserved unchanged

## 6. Summary

- The Phase 4.2.1 three-field hash algorithm is fully documented and reproducible
- Legacy snapshots are identified by the absence of `hash_contract_version`
- A dedicated verification path computes the 3-field hash and compares against
  the stored `snapshot_id`
- Cross-contract comparisons are explicitly prohibited
- Corrupt and unverifiable records are rejected with warnings, never silently
  classified as valid
- Original files and hash values are preserved unchanged
