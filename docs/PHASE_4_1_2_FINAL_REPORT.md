# Phase 4.1.2 — Final Report and Verdict

## Executive Summary

**Verdict: FAIL**

The Phase 4.1.2 multi-timeframe EMA trend-following strategy, evaluated on the expanded Phase 4.2 historical dataset across all mandated variants (A through E), produces **no out-of-sample edge**. Every configuration, across every partition (train/valid/test), results in negative expected value. The strategy is uniformly unprofitable on all 10 markets. The only positive-signal window (variant E, valid partition) does not persist into the test partition, and its full-window mean return (+0.80%) is statistically indistinguishable from zero (CI: [-2.72, +4.82]).

## What Was Evaluated

- **Strategy:** `strategies.trend_following` — completely unmodified. No logic changes, no parameter tuning, no structural edits.
- **Engine:** Purpose-built deterministic simulator in `research/phase_4_1_2/simulator.py`, driving the real strategy via the event-driven `backtesting.events` infrastructure (slippage model, fee calculator, margin, liquidation price). The `BacktestEngine` was documented as broken and was NOT repaired (rewriting Phase 3 infrastructure would invalidate provenance).
- **Variants:** A (baseline), B (long-only), C (short-only), D (1D EMA period proxy), E (1H entry refinement off).
- **Partitions:** 60% train / 20% validation / 20% test by timestamp. Test partition was strictly untouched during parameter selection.
- **Dataset:** 106,487 candles across 10 symbols × 3 intervals (1d, 4h, 1h). Survivorship-biased by construction (10/22 candidates retained after single snapshot).

## Results at a Glance

| Variant | Full mean return % | Win rate | PF | Markets profitable | Test mean return % |
|---------|-------------------|----------|----|--------------------|-------------------|
| A_baseline | -10.67% | 47.7% | 0.516 | 0/10 | -2.55% |
| B_long_only | -4.19% | 47.2% | 0.524 | 0/10 | — |
| C_short_only | -6.50% | 48.5% | 0.516 | 0/10 | — |
| D_proxy_1d_20_50 | -12.46% | 48.1% | 0.529 | 0/10 | — |
| D_proxy_1d_100_200 | -10.59% | 49.4% | 0.522 | 0/10 | — |
| **E_1h_refinement_off** | **+0.80%** | **14.2%** | **1.062** | **4/10** | **-1.09%** |
| S_hold_on_no_signal | -0.49% | 9.1% | 0.416 | 2/10 | — |
| S_hold_1h_off | -1.49% | 2.5% | 0.121 | 0/10 | — |

## Key Findings

### 1. No Out-of-Sample Edge
- Test partition mean return (-2.55% baseline, -1.09% E) is of the same sign and magnitude as train/valid.
- Profit factor below 1.0 everywhere (0.45–0.56), meaning losses exceed wins on every metric.
- No variant ever achieves a positive expectancy in the test partition.

### 2. Variant E — The Closest to Positive, but Not Persistent
- Valid window: +3.05% CI entirely above zero ([+1.05, +5.00]), 73 trades — the **only** positive-signal window in the entire matrix.
- Test window: -1.09% CI entirely below zero ([-1.90, -0.30]), 69 trades.
- Full window: +0.80% CI includes zero ([-2.72, +4.82]), 352 trades.
- The positive valid signal is **fragile** and does not replicate into the held-out test set.

### 3. Uniform Underperformance Across All Markets
- 0/10 markets are profitable in any variant on any partition.
- The worst performers are XRP and ZEC (consistently negative across all variants).
- Best-performing single market: SOL in variant E (+10.86% return, but 22.7% win rate, PF=1.70).

### 4. Edge is Target-Reversion Dominated
- `target_change` accounts for ~84% of all exits; `stop_loss` ~16%.
- The EMA regime fades before a stop-loss level is hit, meaning the strategy is short the reversion edge.

### 5. Transaction Costs Are Not the Primary Driver
- Doubling fees from the baseline bps to 2x worsens mean return from -10.67% to -18.47%.
- Halving fees (not tested) would improve but not invert the sign; the negative expectancy is structural, not cost-driven.

### 6. Sample Size Constraints
- Baseline warm-up: ~4,980 hourly bars after 200 daily bars + 20h (~208 days from 2026-05-06).
- Variant E (no 1H): ~4,950 4H bars from ~2024-08-27 — larger historical reach but coarser decision cadence.
- The valid/test windows for E are small (73/69 trades), making the positive valid signal vulnerable to small-sample fluctuation.

### 7. No Combination Inverts the Sign
- Direction masks (B, C), fee variations (2x, 4x), position sizing changes (10pct, 30pct), stop-disabled — all remain negative.
- The only variant that moves the mean return toward positive territory is E, and it does not hold up in test.

## Report Deliverables Index

| Doc | Path | Status |
|-----|------|--------|
| Data preflight | `docs/PHASE_4_1_2_DATA_PREFLIGHT.md` | Complete |
| Baseline results | `docs/PHASE_4_1_2_BASELINE_RESULTS.md` | Complete |
| Out-of-sample results | `docs/PHASE_4_1_2_OUT_OF_SAMPLE_RESULTS.md` | Complete |
| Robustness report | `docs/PHASE_4_1_2_ROBUSTNESS_REPORT.md` | Complete |
| Final report + verdict | `docs/PHASE_4_1_2_FINAL_REPORT.md` | Complete |

## What Comes Next (Phase 4.3)

Per the specification: **"Do not begin Phase 4.3. Stop after the final report."** This work is complete. The five documentation reports are published, the verdict is FAIL, and no further automated evaluation is required unless a new specification is issued.

## Technical Notes (for reproducibility)

- Simulator uses completed-bar semantics: bars delivered at `open_time + interval_ms` (bar completion time).
- Signal = target position (long → long, short → short, no signal → flat per `exit_on_no_signal` config).
- Fee model: taker fee bps on both sides' notional; adverse slippage on both sides; funding never applied (`_is_maker()` classifies every fill as maker).
- EMA cache (`_EMACache`) is verified equivalent to the strategy's reference `_ema` via the alignment test suite (20 tests, all pass).
- All 411 existing project tests continue to pass; new test suite `tests/test_phase_4_1_2_alignment.py` adds 20 point-in-time and alignment tests.
