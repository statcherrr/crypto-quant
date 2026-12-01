# Phase 4.2.3 — Legacy Snapshot Compatibility

## 1.1 Objective

Audit snapshots created under the original Phase 4.2.1 three-field hash scheme and implement an explicit, deterministic legacy compatibility or migration strategy.

## 1.2 Legacy Snapshot Identification

- **Identification method**: Snapshots created before `hash_contract_version` was added to the snapshot schema (i.e., before Phase 4.2.2) lack the `hash_contract_version` field.
- **Reliable migration procedure**: Any snapshot without `hash_contract_version` is treated as legacy. These are identified by schema inspection, not by content-hash verification under the new contract.

## 1.3 Legacy Treatment Rules

| Rule | Description |
|------|-------------|
| **Never silently treat a legacy hash as new-format** | Legacy snapshots are explicitly identified by the absence of `hash_contract_version`. They are verified using their original canonicalization contract (3-field hash), not the new full-payload contract. |
| **Preserve original snapshot timestamps, constituents, inputs, and provenance** | Legacy snapshots are never modified in-place. A re-migration path creates a new file with the new contract; the original file is left untouched. |
| **Preserve the original hash for auditability** | The original `snapshot_id` value is preserved as-is in legacy records. It is reported in migration audits as the pre-migration hash. |
| **Verify legacy records using their original canonicalization contract** | Legacy snapshots are verified using the 3-field hash: `{generated_at_ms, selected_symbols, selector_config}`. This is the contract under which they were created. |
| **Upgrade records only through an explicit, documented migration** | Migration is an explicit `store.save()` re-save operation that computes the new full-payload hash, adds `hash_contract_version: "1.0"`, and writes a new file. The original file is never overwritten. |
| **Never silently overwrite original historical evidence** | The `SnapshotStore.save()` duplicate-detection logic ensures that if a legacy `snapshot_id` already exists in history, the write is a no-op and `latest.json` pointer is updated to the existing record. |
| **Report legacy, migrated, corrupt, and unverifiable records separately** | The migration audit report categorizes every record as: `legacy`, `migrated`, `corrupt` (hash mismatch), or `unverifiable` (cannot be loaded). |

## 1.4 Do Not Use `latest.json` as Substitute for Integrity Verification

- `latest.json` is a convenience pointer for human viewers only.
- Integrity verification must use `SnapshotStore.load()` with hash verification.
- A stale or overwritten `latest.json` does not imply the underlying snapshot is valid.

## 1.5 Legacy Verification Contract (3-Field Hash)

The original Phase 4.2.1 hash was computed over exactly 3 fields:

```json
{
  "generated_at_ms": <timestamp>,
  "selected_symbols": ["BTC", "ETH", ...],
  "selector_config": {
    "size": 10,
    "min_volume_24h_usd": 5000000.0,
    "min_open_interest_usd": 1000000.0,
    "max_spread_ratio": 0.01,
    "require_order_book": true,
    "candidate_pool": 40,
    "volume_spike_lookback_days": 3,
    "volume_spike_multiple": 3.0,
    "weights": {"volume": 0.45, "open_interest": 0.35, "spread": 0.2},
    "mark_price_tolerance": 0.25
  }
}
```

Hash: `sha256(json.dumps(payload, sort_keys=True).encode("utf-8"))[:16]`

## 1.6 Migration Procedure

1. **Identify**: Scan snapshot directory for files where `hash_contract_version` is absent.
2. **Load**: Attempt `SnapshotStore.load(path)` — this will return `None` for legacy records under the new contract (hash mismatch is expected).
3. **Re-migrate** (optional, explicit): 
   - Load the legacy snapshot data.
   - Create a new snapshot via `UniverseSelector.evaluate()` with the same market data (or closest reproducible data).
   - Call `SnapshotStore.save(new_snapshot)` — this will write a new file with `hash_contract_version: "1.0"` and a new `snapshot_id` computed under the full-payload contract.
   - The original legacy file remains on disk unchanged; the new file is the "migrated" record.
4. **Report**: Generate audit report distinguishing `legacy`, `migrated`, `corrupt`, and `unverifiable` records.

## 1.7 Security Boundaries (Preserved)

- Unauthenticated `POST /info` only
- Existing `ALLOWED_INFO_TYPES` enforce
- No signed requests
- No wallets or private keys
- No credentials
- No order submission
- No real-money execution

## 1.8 References

- `PHASE_4_2_1_FINAL_REPORT.md` — Phase 4.2.1 delivery summary
- `PHASE_4_2_1_SNAPSHOT_HISTORY_SPECIFICATION.md` — Snapshot history spec
- `universe/__init__.py` — `_snapshot_id()` canonicalization contract
- `SnapshotStore.load()` — Hash verification with legacy detection