# Phase 4.2.4: Migration Provenance

## Overview

This document tracks the complete migration provenance for every snapshot that has been
migrated from Phase 4.2.1 (three-field hash) through Phase 4.2.2/4.2.3 (full-payload
hash with `hash_contract_version` metadata). Each migrated snapshot must retain a
complete audit trail of its original and new state.

## 1. Required Provenance Fields per Migrated Snapshot

Every migrated snapshot must retain the following fields, forming a complete audit
trail from original through migrated state:

| Field | Phase 4.2.1 (Original) | Phase 4.2.3 (Migrated) | Description |
|-------|------------------------|------------------------|-------------|
| `snapshot_id` | Original 3-field hash (e.g., `8efd8e1f6ba6398a`) | New full-payload hash (e.g., `fe114af3a6567fa9`) | Original identifier vs new content-addressed identifier |
| `hash_contract_version` | **Absent** (Phase 4.2.1) | `"1.0"` (Phase 4.2.2+) | Marks the format era |
| `verification_result` | `legacy` (identified by absence of contract version) | `migrated` (explicitly migrated) | What the verification determined |
| `migration_timestamp` | N/A (original creation time) | ISO timestamp of migration | When the migration occurred |
| `new_snapshot_id` | N/A | New full-payload `snapshot_id` | The new content hash |
| `new_hash_contract_version` | N/A | `"1.0"` | The new contract version |
| `source_file_or_record_reference` | Original on-disk path (e.g., `var/universe_snapshots/universe_1795994637213_8efd8e1f6ba6398a.json`) | Path to new migrated file | Traceability from old to new |

## 2. Migration Properties

### 2.1 Explicit

Migration must be a deliberate, user- or tool-initiated action. It must not happen
silently or as a side effect of another operation.

**SnapshotStore.load() behavior**: when a legacy snapshot is loaded and the full-payload
hash does not match the stored `snapshot_id`, the record is returned as `None` with a
warning. Migration is **not** automatic. The user must explicitly choose to remigrate.

**SnapshotStore.save() behavior**: when a snapshot is saved through the normal workflow
(`selector.evaluate()` + `store.save()`), the new snapshot automatically receives
`hash_contract_version: "1.0"` and a new full-payload `snapshot_id`. This is the
standard path for new snapshots, not a migration of old records.

### 2.2 Idempotent

Repeated migration of the same record must produce the same result and never double-
migrate or corrupt the history.

**Idempotency check**: before migrating, check if a new-format version of this snapshot
already exists (same `generated_at_ms` + original `snapshot_id`). If so, skip the
migration and point `latest.json` to the existing migrated record.

**Duplicate detection** (already implemented in `SnapshotStore.save()`): if the same
`snapshot_id` (under either contract) already exists in history, the write is a no-op
and `latest.json` is updated to point to the existing record.

### 2.3 Auditable

Every migration step must be recordable and inspectable. The provenance fields listed
above form the audit trail.

**Migration audit log format** (example):

```json
{
  "original_snapshot_id": "8efd8e1f6ba6398a",
  "original_hash_contract_version": null,
  "original_verification": "legacy",
  "migration_timestamp": "2026-11-30T00:00:00Z",
  "new_snapshot_id": "fe114af3a6567fa9",
  "new_hash_contract_version": "1.0",
  "source_file": "var/universe_snapshots/universe_1795994637213_8efd8e1f6ba6398a.json",
  "migration_reason": "full-payload contract upgrade",
  "operator": "user or automated process",
  "previous_latest_pointer": "var/universe_snapshots/latest.json",
  "new_latest_pointer": "var/universe_snapshots/universe_1795994637213_fe114af3a6567fa9.json"
}
```

### 2.4 Non-Destructive

- **Original records are never deleted**: the Phase 4.2.1 snapshot file remains on
  disk unchanged after migration
- **Original `snapshot_id` is preserved**: the old 3-field hash remains as a historical
  reference, never overwritten
- **Original file path is preserved**: the original filename (based on old `snapshot_id`)
  is kept; a new file is created alongside with the new `snapshot_id`-based name
- **`latest.json` pointer may be updated**: but only to point to the migrated record;
  the original file is not altered

### 2.5 Transaction-Safe (Where Applicable)

Where snapshots are stored in a transaction-backed system (e.g., SQLite), migration
must be wrap-in-a-transaction so that either the full migration commits or nothing
changes. For the file-backed `SnapshotStore`, non-destructive file creation ensures
atomicity at the file-system level.

## 3. Migration Workflow

### 3.1 Standard New Snapshot (not migration)

```
selector.evaluate() → produces snapshot with hash_contract_version: "1.0"
store.save(snapshot) → new file created, latest.json updated
```

This is the normal path; all new snapshots going forward use this format.

### 3.2 Explicit Legacy Remigration

```
1. Store loads legacy snapshot (no hash_contract_version)
2. User explicitly initiates remigration
3. Original snapshot read from disk, 3-field hash verified
4. New snapshot created via store.save() with full-payload contract
5. New file written with hash_contract_version: "1.0" and new snapshot_id
6. Original file preserved unchanged
7. latest.json updated to point to new migrated record
8. Provenance fields recorded as documented above
```

### 3.3 Automated Batch Remigration (if/when performed)

```
1. Iterate all snapshot files in var/universe_snapshots/
2. For each without hash_contract_version:
   a. Verify 3-field hash against stored snapshot_id
   b. If valid: create new file with full-payload contract
   c. If invalid: log as corrupt, skip
3. Update latest.json to point to most recently migrated record
4. Record provenance for each migration
5. Do NOT delete original files
```

## 4. Migration Audit Log Example

| Field | Value |
|-------|-------|
| `original_snapshot_id` | `8efd8e1f6ba6398a` |
| `original_hash_contract_version` | (null/absent) |
| `original_verification` | `legacy` |
| `migration_timestamp` | `2026-11-30T00:00:00Z` |
| `new_snapshot_id` | `fe114af3a6567fa9` |
| `new_hash_contract_version` | `1.0` |
| `source_file` | `var/universe_snapshots/universe_1795994637213_8efd8e1f6ba6398a.json` |
| `migration_reason` | `full-payload contract upgrade — Phase 4.2.3` |
| `operator` | `user` or `automated script` |
| `previous_latest_pointer` | `var/universe_snapshots/latest.json` |
| `new_latest_pointer` | `var/universe_snapshots/universe_1795994637213_fe114af3a6567fa9.json` |

## 5. Summary

- Every migrated snapshot retains 7 provenance fields forming a complete audit trail
- Migration is explicit, idempotent, auditable, and non-destructive
- Original records are never deleted or altered; new files are created alongside
- `latest.json` pointer may be updated but the original is preserved
- Standard new snapshots automatically carry `hash_contract_version: "1.0"` via
  `store.save()` + `selector.evaluate()` workflow
- Cross-contract hash comparison is prohibited; migration is an explicit operation
