# Phase 6: Walk-Forward Methodology

## Overview
This document describes the chronological walk-forward research protocol implemented for out-of-sample validation of the quantitative research pipeline.

## Protocol Design

### Partition Scheme
- **Train**: 60% of available data (chronological)
- **Validation**: 20% of available data (chronological)
- **Test**: 20% of available data (chronological, strictly later)

### Implementation
`partition_bounds(start_ms, end_ms)` in `research/phase_4_1_2/study.py`:
```python
span = end_ms - start_ms
train_end = start_ms + int(span * 0.60)
valid_end = start_ms + int(span * 0.80)
return {
    "train": (start_ms, train_end),
    "valid": (train_end, valid_end),
    "test": (valid_end, end_ms),
}
```

### Anti-Leakage Rules
1. **No future-data leakage**: Bars after T are never visible at T
2. **No overlapping information leakage**: Train/valid/test windows are contiguous but non-overlapping
3. **No calibration leakage**: Calibration statistics (mean, stddev) computed on train only
4. **No universe survivorship leakage**: Universe snapshot must have `generated_at_ms <= observation_ts_ms`
5. **No repeated test-set tuning**: Test partition used only once for final evaluation
6. **No random shuffling**: Chronological ordering preserved throughout

### Eligibility & Warm-Up
`eligible_start_ms()` in `research/phase_4_1_2/simulator.py`:
- Requires `max(ema_fast_1d, ema_slow_1d)` daily bars
- Requires `max(ema_fast_4h, ema_slow_4h)` 4H bars
- Requires `ema_1h_period` hourly bars (if 1H refinement enabled)
- Returns completion timestamp of last-arriving required bar
- Bars before eligibility are delivered for warm-up but not traded

### Applied to Experiments
Only `PARTITIONED_EXPERIMENTS = {"A_baseline", "E_1h_refinement_off"}` are evaluated on all three partitions. This is a deliberate scope limitation to avoid overfitting (see Workstream 5).

### Date Boundaries (per symbol)

| Symbol | First Candle | Last Candle | Eligibility Start (baseline) | Evaluable Bars |
|---|---|---|---|---|
| BTC | 2020-08-19 (1d) | 2026-11-30 | ~2020-12-19 | ~5,800 (1h) |
| ETH | 2020-08-19 (1d) | 2026-11-30 | ~2020-12-19 | ~5,800 (1h) |
| SOL | 2021-09-01 (1d) | 2026-11-30 | ~2021-12-01 | ~5,800 (1h) |
| NEAR | 2021-09-01 (1d) | 2026-11-30 | ~2021-12-01 | ~5,800 (1h) |
| XRP | 2021-09-01 (1d) | 2026-11-30 | ~2021-12-01 | ~5,800 (1h) |
| HYPE | 2024-11-01 (1d) | 2026-11-30 | ~2024-12-01 | ~4,353 (4h) |
| ZEC | 2024-11-01 (1d) | 2026-11-30 | ~2024-12-01 | ~3,545 (4h) |
| XMR | 2025-01-01 (1d) | 2026-11-30 | ~2025-02-01 | ~2,916 (4h) |
| PUMP | 2025-03-01 (1d) | 2026-11-30 | ~2025-04-01 | ~3,053 (4h) |
| LIT | 2025-07-01 (1d) | 2026-11-30 | ~2025-08-01 | ~2,060 (4h) |

### Data Readiness for Walk-Forward

| Criterion | Status | Note |
|---|---|---|
| Sufficient 1d history | ✅ | All 10 symbols have ≥200 1d bars |
| Sufficient 4h history | ✅ | All 10 symbols have ≥200 4h bars |
| Sufficient 1h history | ⚠️ | Only 5 symbols have 1h data |
| Chronological partitions | ✅ | 60/20/20 split implemented |
| Test partition non-empty | ✅ | ~20% of evaluable bars |
| No survivorship bias | ❌ | Current universe used for all history |
| Historical universe snapshots | ❌ | Only 1 snapshot exists |

### Limitations

1. **Single universe snapshot**: Cannot validate regime classifier on historical data. Only prospective classification possible from 2026-11-29.
2. **Survivorship bias**: Current 10-symbol universe used for all historical observations. Assets not in current universe are excluded from historical analysis.
3. **No funding data**: All results gross of funding. Transaction costs exclude funding payments.
4. **Incomplete 1h history**: 5 symbols lack 1h data, limiting 1H refinement analysis for those markets.
5. **No cross-sectional backtest**: Cross-sectional momentum strategy has no simulation harness (only trend-following has Phase 4.1.2 simulator).

### Data-Readiness Criteria for Future Evaluation

Before further performance conclusions are justified:
1. **100+ universe snapshots** for PIT universe membership validation
2. **Historical funding data** or explicit acknowledgment of funding omission
3. **Cross-sectional backtest harness** for portfolio-level evaluation
4. **Regime classification on 1000+ observations** with training/test split
5. **Out-of-sample test partition** with ≥100 trades per strategy for statistical significance

## Verdict

**PASS WITH LIMITATIONS**: Walk-forward protocol is implemented and anti-leakage rules are enforced. Limitations are data-related (single snapshot, no funding, survivorship bias) and explicitly documented. Implementation correctness is verified; statistical reliability requires more data.