# Phase 4.2.1 — Collection Guide

## Purpose

Provide a CLI workflow for capturing a new universe snapshot using the existing unauthenticated, read-only Hyperliquid connector. This is an explicitly user-initiated process with no automatic scheduler, no signed requests, no wallet or credential support, and no order submission.

## Security Boundaries (enforced in code)

1. **Every HTTP call goes to a single path**: `POST {base_url}/info`. The exchange's signed trading endpoint (orders, cancels, transfers, withdrawals) is never constructed, referenced, or reachable.
2. **Request bodies validated against an allowlist** of documented read-only info request types. An unknown type raises `HyperliquidError`.
3. **No private key, seed phrase, wallet address, or API credential is accepted** by any method in the connector or CLI.
4. **No order submission** of any kind — every command path leads to informational endpoints only.

## CLI Workflow

### Recommended command: `python cli.py snapshot`

This command performs the following steps:

1. **Wire services** — config, `HyperliquidPublicClient`, `DataStore`, `UniverseSelector`, `IngestionService`, `SnapshotStore`.
2. **Invoke the selector**: `service.refresh_universe(with_volume_baselines=True, persist=True)`.
   - This calls the API, runs the full selection pipeline (Stages 0–4), and returns a snapshot dict.
3. **Persist the snapshot**: `SnapshotStore.save(snapshot)`.
   - Writes `universe_<timestamp>_<snapshot_id>.json` to `var/universe_snapshots/`.
   - Updates `latest.json` pointer.
   - Computes `snapshot_id` via SHA-256 of `{generated_at_ms, selected_symbols, selector_config}`.
   - **Duplicate detection**: If an identical `snapshot_id` already exists in the history, the save is skipped and a warning is logged: `"snapshot already exists: <id>; skipping save"`.
4. **Report results**: Print the audit report (selected symbols, exclusion reasons, provenance) and confirm persistence.

### Optional: Dry-run mode

```
python cli.py snapshot --dry-run
```

- Performs all API calls and selection logic.
- Does **not** persist the snapshot to disk.
- Useful for testing the selection output before committing.

### Optional: Override universe size

```
python cli.py snapshot --universe-size 15
```

- Overrides the `size` in `SelectorConfig` for this run only.
- The new size is recorded in the snapshot's `selector_config` for provenance.

## Explicit User Initiation (no automatic scheduler)

- The collection step must be manually invoked. There is no background daemon, no cron job, and no automatic snapshot capture.
- If the user re-runs `cli.py snapshot`, a **new** snapshot is only written if the `snapshot_id` changes (i.e., the selected universe actually changed). If the same markets pass the filters with the same config, the duplicate-detection logic skips the disk write.
- This design ensures that the snapshot history is append-only and that no historical record is silently overwritten.

## No Signed Requests

- All API calls use the `HyperliquidPublicClient._post()` method, which:
  - Validates the request body type against `ALLOWED_INFO_TYPES` frozenset.
  - Mirrors Hyperliquid's 1200 weight/minute rate limit.
  - Retries with exponential backoff on transient errors.
  - Never constructs signed trading payloads.
- The CLI never sends a request body type outside the allowlist: `{meta, metaAndAssetCtxs, allMids, l2Book, candleSnapshot}`.

## No Wallet or Credential Support

- `HyperliquidPublicClient.__init__()` does not accept `private_key`, `seed`, `wallet_address`, or `api_key` arguments.
- `default_client()` builds a client from config only (base_url, timeout, retries, rate limit).
- The CLI `build_services()` wires the client from settings — no environment variables for keys or secrets are read.
- If a user attempts to pass a wallet-related arg, the code will either ignore it or raise a `ValueError`/`TypeError` from missing expected fields.

## No Order Submission

- No CLI command places, modifies, cancels, or transfers any position.
- The `universe` command only reads and persists selection results.
- The `ingest` command only fetches candles via `candleSnapshot`.
- The `backfill` command only fetches historical candles incrementally.
- All connector methods (`fetch_meta`, `fetch_meta_and_asset_ctxs`, `fetch_all_mids`, `fetch_book`, `fetch_candles`) are read-only.

## API Failure and Incomplete Data Handling

### API failure

If any `_post()` call raises `HyperliquidRequestError` or `HyperliquidResponseError`:
- The `refresh_universe()` method propagates the error.
- `cmd_snapshot` catches the exception and prints:
  ```
  error: <error message>
  ```
- The snapshot is **not** persisted. The previous snapshot (if any) remains unchanged.
- The user can re-run the command after the API recovers.

### Incomplete data (partial API response)

- If the API returns a partial `metaAndAssetCtxs` payload (e.g., some markets missing contexts), the selector handles it gracefully:
  - Markets with missing/-malformed contexts are excluded with reason `discovery` / `malformed context`.
  - The `total_markets_discovered` count reflects what the API actually returned.
  - The snapshot is still persisted with whatever selections were valid.
- If `candleSnapshot` returns fewer than 5000 candles per market, the ingestion service records the actual count and does not pad with fabricated data.

## Reproducible Output and Status Reporting

### Audit report printed to stdout

After a successful capture, the CLI prints:

```
UNIVERSE SELECTION AUDIT
========================
snapshot_id      : 8efd8e1f6ba6398a
generated (UTC)  : 2026-11-29T23:23:57.213000Z
universe size    : 10
discovered       : 235
passed filters   : 22
excluded         : 225

SELECTED (by composite liquidity score)
----------------------------------------
 1. BTC   score=0.9997 vol=$3.64B oi=$2.11B spread=0.00002
 2. ETH   score=0.9862 vol=$559M  oi=$1.02B spread=0.00006
 3. HYPE  score=0.9760 vol=$336M  oi=$309M  spread=0.00002
 4. ZEC   score=0.9599 vol=$240M  oi=$67M   spread=0.00001
 5. SOL   score=0.9470 vol=$161M  oi=$284M  spread=0.00001
 6. XMR   score=0.9217 vol=$79M   oi=$28M   spread=0.00002
 7. NEAR  score=0.9085 vol=$34M   oi=$57M   spread=0.00001
 8. XRP   score=0.9057 vol=$30M   oi=$57M   spread=0.00004
 9. LIT   score=0.8878 vol=$18M   oi=$57M   spread=0.00001
10. PUMP score=0.8805 vol=$16M   oi=$45M   spread=0.00039

EXCLUDED [details truncated for brevity]

LIMITATIONS
----------------------------------------
 - Liquidity is estimated from public aggregate endpoints; there is no tick-level depth or trade-by-trade slippage model.
 - Open interest is converted to USD using the mark price of the same snapshot, which is an approximation.
 - Spread is measured from the top 20 L2 levels only (Hyperliquid's public book snapshot cap).
 - Order books are sampled for a bounded candidate pool, not every market.
 - Only the most recent 5000 candles are available per market, so long-horizon volume baselines cannot be reconstructed from the public API.

Selected universe: BTC, ETH, HYPE, ZEC, SOL, XMR, NEAR, XRP, LIT, PUMP
```

### JSON output (optional)

```
python cli.py snapshot --json
```

Emits the full snapshot dict as JSON to stdout, in addition to the human-readable audit report.

## Step-by-Step Example

```bash
# 1. Capture a new universe snapshot (interactive, with audit report)
python cli.py snapshot

# 2. Dry-run first to inspect the selection without persisting
python cli.py snapshot --dry-run

# 3. Override the universe size for this run only
python cli.py snapshot --universe-size 15

# 4. List all preserved snapshots
python cli.py snapshots

# 5. Point-in-time reconstruction as of a historical timestamp
python cli.py pit-as-of 1792000000000

# 6. Check funding data feasibility
python cli.py funding-feasibility
```

## Interacting with the Existing Snapshot Infrastructure

### Loading the latest snapshot

```python
from universe import SnapshotStore
store = SnapshotStore("var/universe_snapshots")
latest = store.load_latest()  # returns dict or None
```

### Listing all snapshots (audit trail)

```python
for entry in store.universe_history():
    print(f"{entry['generated_at_utc']}  {entry['snapshot_id']}  {', '.join(entry['symbols'])}")
```

### Point-in-time reconstruction (Python API)

```python
def pit_universe(universe_history, obs_ms):
    """Reconstruct the universe as of obs_ms (epoch ms UTC)."""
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

### Verifying deterministic hash

```python
from universe import _snapshot_id
id1 = _snapshot_id(snapshot_a)
id2 = _snapshot_id(snapshot_b)
assert id1 == id2  # when the three input fields match
```

## FAQ

**Q: What if I run `cli.py snapshot` twice with the same config?**
A: The second run will produce the same `snapshot_id`. `SnapshotStore.save()` detects the duplicate and skips the disk write, logging `"snapshot already exists: <id>; skipping save"`. The snapshot history remains append-only.

**Q: Can I automate snapshot capture?**
A: No. Phase 4.2.1 explicitly requires manual, user-initiated execution. There is no scheduler, no background thread, and no automatic capture. If you need periodic snapshots, that is a Phase 4.3 concern outside the current scope.

**Q: What if the API returns different data on re-run?**
A: The `snapshot_id` will change (because `selected_symbols` or `generated_at_ms` differ), and a new snapshot file will be created. The history grows append-only. The old snapshot is preserved for point-in-time reconstruction.

**Q: Does the CLI support wallets or API keys?**
A: No. The security boundary is strict: no private keys, no seed phrases, no wallet addresses, no API credentials are accepted or stored.
