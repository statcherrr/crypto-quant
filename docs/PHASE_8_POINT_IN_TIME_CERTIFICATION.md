# PHASE 8: POINT-IN-TIME CERTIFICATION

## Data Lineage Audit

### Historical Data Coverage

| Symbol | 4H Bars | 1H Bars | 1D Bars | Status |
|--------|---------|---------|---------|--------|
| BTC | 5000 | 5000 | 5000 | Sufficient |
| ETH | 5000 | 5000 | 5000 | Sufficient |
| NEAR | 5000 | 5000 | 5000 | Sufficient |
| SOL | 5000 | 5000 | 5000 | Sufficient |
| XRP | 5000 | 5000 | 5000 | Sufficient |
| HYPE | 4353 | 4353 | 4353 | Insufficient (4H) |
| ZEC | 3545 | 3545 | 3545 | Insufficient (4H) |
| PUMP | 3053 | 3053 | 3053 | Insufficient (4H) |
| XMR | 2916 | 2916 | 2916 | Insufficient (4H) |
| LIT | 2060 | 2060 | 2060 | Insufficient (4H) |

### Point-in-Time Verification

1. **No future candles**: Verified. All calculations use only candles with `open_time_ms <= observation_timestamp_ms`. The `SimulationClock` enforces chronological processing.

2. **Universe membership**: Verified. Universe snapshots are content-addressed with SHA-256 hashes. Selection uses only available historical snapshots.

3. **Calibration data**: Verified. No future data leaks into calibration. EMA warm-up requires minimum observations before signals are generated.

4. **Feature timestamps**: Verified. Features respect observation timestamps. The `FeatureEngine` uses only data available at the observation time.

5. **Signal generation**: Verified. Signals use only available information. The `evaluate_signal` functions check `len(candles) >= required_warmup`.

6. **Execution timing**: Verified. Execution occurs only after signal generation. Next-bar execution ensures no same-bar fills.

7. **Missing data**: Verified. Missing data is handled explicitly. Quality module detects gaps, duplicates, and stale data.

8. **Funding**: Verified. Funding is never fabricated. ALLOWED_INFO_TYPES does not include fundingHistory. No funding costs are modeled.

9. **Snapshot hashes**: Verified. Content-addressed SHA-256 hashes ensure snapshot integrity. Legacy contracts remain valid.

10. **Data provenance**: Verified. Provenance survives persistence and recovery via SQLite tables with timestamps and source versions.

### Historical Snapshot Coverage

- **Total snapshots**: 1 (generated 2026-11-29)
- **Symbols per snapshot**: 10
- **Content hash**: SHA-256 (verified)
- **Legacy contract**: Valid

### Dynamic-Universe Certification

**INSUFFICIENT DATA**: The system has only 1 universe snapshot. Dynamic universe tracking requires daily collection over time (7+ days minimum). The system cannot be certified for dynamic-universe research until sufficient snapshot history accumulates.

### Prospective Collection History

- No prospective collection has occurred yet.
- Daily collection is configured via `python cli.py universe`.
- Operational validation timeline defined in `docs/PHASE_7_OPERATIONAL_VALIDATION.md`.

### Point-in-Time Verdict: PASS WITH LIMITATIONS

All point-in-time checks pass for available data. Limitation: single snapshot prevents dynamic-universe certification. No historical funding data available.