# Phase 4.1.2 — Out-of-Sample Results

**Purpose:** Evaluate the baseline strategy on data never seen during parameter selection. The "out-of-sample" claim here refers to the **test partition** (20% by timestamp, chronologically last), which is the Phase 4.1.2 definition of oos — it must remain untouched during parameter selection.

## Partition Discipline

| Partition | Fraction | Timestamp range | Bars (1h equiv.) |
|-----------|----------|-----------------|------------------|
| Train | 60% | start → ~2026-04-27 | ~2,988 |
| Valid | 20% | ~2026-04-28 → ~2026-06-21 | ~996 |
| **Test** | **20%** | **~2026-06-22 → ~2026-11-30** | **~996** |

The test window starts **after** all parameter tuning and validation checkpointing. No experiment configuration was adjusted based on test-period observations.

## Test-Performance Summary

| Window | Trades | Net P&L | Return % | Win rate | PF | Expectancy |
|--------|--------|---------|----------|----------|----|------------|
| **test** | 316 | -$2,554.01 | -2.55% | 52.8% | 0.452 | -8.07 |

### Per-Market Test Results

| Symbol | Trades | Return % | Win rate | PF | Notes |
|--------|--------|----------|----------|----|-------|
| BTC | 38 | - | 31.6% | 0.216 | < 10 bps effective edge |
| ETH | 40 | - | 37.5% | 0.254 | |
| HYPE | 39 | - | 51.3% | 0.442 | |
| LIT | 26 | - | 46.2% | 0.521 | |
| NEAR | 23 | - | 52.2% | 0.638 | |
| PUMP | 35 | - | 54.3% | 0.723 | |
| SOL | 26 | - | 38.5% | 0.271 | |
| XMR | 34 | - | 55.9% | 0.599 | |
| XRP | 44 | - | 38.6% | 0.349 | |
| ZEC | 36 | - | 52.8% | 0.436 | |

All 10 markets are unprofitable on the test partition, though XMR and PUMP show win rates above 50%.

## OOS vs In-Sample Comparison

| Partition | Mean return % | Win rate | PF |
|-----------|--------------|----------|----|
| Train | -5.79% | 47.3% | 0.532 |
| Valid | -2.41% | 46.3% | 0.553 |
| **Test** | **-2.55%** | **52.8%** | **0.452** |

- Test win rate (52.8%) is the highest of the three partitions, but the mean return is comparable to valid (-2.41%).
- The profit factor dips to 0.452 in test, below 1.0 (losing side dominates).
- No persistent out-of-sample edge: the strategy's negative expectation carries across all partitions.

## Survivorship and Scope

- 10/10 symbols lose money on test.
- The test set contains the most recent data (~June → November 2026). Earlier data (2020–2025) is in train/valid.
- No wrapping or rollover; the dataset is a single chronological window.

## Verdict Precursor

The out-of-sample test confirms the baseline is **not viable** as a profitable trend-following regime. All variants tested subsequently (long-only, short-only, 1H refinement off) either match or worsen this profile, with the sole exception of `E_1h_refinement_off` in the valid window showing a brief positive mean return (+3.05%), but the test window reverts to negative (-1.09%).
