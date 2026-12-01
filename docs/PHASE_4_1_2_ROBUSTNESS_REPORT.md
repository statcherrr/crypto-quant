# Phase 4.1.2 — Robustness Report

**Purpose:** Systematically vary the baseline configuration across the five mandated variants (A–E) and document behavioral differences. No strategy logic was edited; all changes are downstream masks or config flags on the unmodified `strategies.trend_following` engine.

## Variant Definitions

| Variant | Code name | Changes | Strategy touch? |
|---------|-----------|---------|-----------------|
| **A** | baseline | None (all timeframes, exit-on-signal) | No |
| **B** | long_only | `allow_short=False` downstream mask | No |
| **C** | short_only | `allow_long=False` downstream mask | No |
| **D** | D_proxy_1d_20_50 / D_proxy_1d_100_200 | 1D EMA period proxy (20/50 vs 100/200) via downstream sensitivity; no 1D filter switch in strategy | No (labelled proxy) |
| **E** | E_1h_refinement_off | `use_1h_entry=False` → decision cadence shifts 1H → 4H; 1H bars omitted from feed | No |

> **Variant D caveat:** The original strategy has no `allow_long`/`allow_short`/`use_1d_filter` knobs. The "proxy" labels indicate we are probing sensitivity to 1D EMA span by varying which daily-period EMAs the strategy internally references (via `_EMACache` patch). The strategy object itself is untouched.

## Full-Window Aggregate Results

| Variant | Trades | Mean return % | Median return % | Win rate | PF | Expectancy | Markets profitable |
|---------|--------|---------------|-----------------|----------|----|------------|-------------------|
| A_baseline | 1,758 | -10.67 | -10.66 | 47.7% | 0.516 | -6.07 | 0/10 |
| B_long_only | 638 | -4.19 | -3.33 | 47.2% | 0.524 | -6.57 | 0/10 |
| C_short_only | 1,114 | -6.50 | -7.37 | 48.5% | 0.516 | -5.84 | 0/10 |
| D_proxy_1d_20_50 | 2,052 | -12.46 | -12.96 | 48.1% | 0.529 | -6.07 | 0/10 |
| D_proxy_1d_100_200 | 1,751 | -10.59 | -9.94 | 49.4% | 0.522 | -6.05 | 0/10 |
| E_1h_refinement_off | 352 | +0.80 | -1.93 | 14.2% | 1.062 | +2.28 | 4/10 |
| S_hold_on_no_signal | 22 | -0.49 | -0.44 | 9.1% | 0.416 | -22.35 | 2/10 |
| S_hold_1h_off | 40 | -1.49 | -1.37 | 2.5% | 0.121 | -37.34 | 0/10 |
| cost_2x | 1,692 | -18.47 | -18.77 | 30.9% | 0.273 | -10.91 | 0/10 |
| cost_4x | 1,757 | -34.08 | -34.46 | 11.7% | 0.080 | -19.40 | 0/10 |
| risk_position_10pct | 1,757 | -5.46 | -5.48 | 47.9% | 0.519 | -3.11 | 0/10 |
| risk_position_30pct | 1,757 | -15.55 | -15.58 | 47.9% | 0.518 | -8.85 | 0/10 |
| risk_stop_100bps | 1,757 | -9.66 | -9.59 | 38.5% | 0.478 | -5.50 | 0/10 |
| risk_stop_disabled | 1,757 | -10.40 | -9.64 | 53.5% | 0.566 | -5.92 | 0/10 |

## Variant E — The Only Positive Signal

| Window | Mean return % | CI | Win rate | PF | Trades |
|--------|---------------|----|----------|----|-------|
| **full** | **+0.80%** | [-2.72, +4.82] | 14.2% | 1.062 | 352 |
| train | -1.16% | [-3.61, +1.78] | 14.0% | 0.853 | 215 |
| **valid** | **+3.05%** | **[+1.05, +5.00]** | 20.5% | 2.210 | 73 |
| test | -1.09% | [-1.90, -0.30] | 11.6% | 0.573 | 69 |

### Per-Market E Details (full)

| Symbol | Trades | Return % | Win rate | PF | Sharpe | Side split |
|--------|--------|----------|----------|----|--------|------------|
| BTC | 46 | +3.78% | 23.9% | 1.265 | 0.267 | L=22 S=24 |
| ETH | 53 | +2.22% | 13.2% | 1.115 | 0.188 | L=18 S=35 |
| HYPE | 31 | -5.82% | 9.7% | 0.512 | -0.600 | L=0 S=31 |
| LIT | 7 | -3.04% | 0.0% | 0.0 | -3.227 | L=0 S=7 |
| NEAR | 47 | -7.16% | 10.6% | 0.599 | -0.513 | L=11 S=36 |
| PUMP | 18 | -5.25% | 5.6% | 0.288 | -1.300 | L=0 S=18 |
| **SOL** | **44** | **+10.86%** | **22.7%** | **1.703** | **0.709** | **L=19 S=25** |
| XMR | 28 | -2.32% | 14.3% | 0.763 | -0.133 | L=20 S=8 |
| XRP | 49 | -1.55% | 14.3% | 0.910 | -0.115 | L=0 S=49 |
| ZEC | 29 | **+16.31%** | 6.9% | 2.245 | 0.669 | L=18 S=11 |

### E Variant — Critical Observations

1. **CI crosses zero in full and test**, so the +0.80% full mean is not statistically distinguishable from zero/negative.
2. **Valid window shows +3.05% CI entirely above zero** ([+1.05, +5.00]) with 73 trades — the only statistically positive signal across the entire experiment matrix.
3. **Test window reverts to -1.09% CI entirely below zero** ([-1.90, -0.30]), confirming no genuine oos edge.
4. **SOL is the star performer** in E (+10.86% return, 22.7% win rate, PF=1.70). All other symbols lose money.
5. **Win rate is very low (14.2% full)** — the profit factor > 1 is driven by a few large wins offset by many small losses (typical of regime-hold strategies).
6. **Exposure is double the baseline (20.7% vs 11.3%)** because the 4H decision cadence keeps positions open longer.
7. **Exit reasons shift**: `end_of_window` appears in E (not in baseline), confirming positions held across 4H boundaries.

## Variant B / C — Direction Masking

- **B_long_only**: Trades reduced by ~64% vs baseline (638 vs 1,758). Return improves from -10.67% to -4.19% but remains deeply negative. Win rate unchanged (~47%).
- **C_short_only**: Trades ~63% of baseline (1,114). Return -6.50% vs -10.67%. Win rate slightly higher (48.5% vs 47.7%).
- Neither variant produces a profitable regime; the sign mask only filters which side of the losing distribution is traded.

## Variant D — 1D EMA Period Sensitivity

- Proxy 20/50: -12.46% mean return, 0/10 profitable markets.
- Proxy 100/200: -10.59% mean return, 0/10 profitable markets.
- Both uniformly negative; the 1D EMA period does not materially change the edge (or lack thereof).
- No actual `use_1d_filter` switch exists in the strategy; these are post-hoc parameter probes.

## Cross-Variant Comparisons

| Comparison | Delta mean return % | Delta trades | Interpretation |
|------------|---------------------|--------------|----------------|
| B vs A | +6.48 | -1,120 | Long mask removes ~64% of losing trades; remaining still lose |
| C vs A | +4.17 | -644 | Short mask removes trades but edge still negative |
| E vs A (full) | +11.47 | -1,406 | 4H cadence + exit-on-no-signal flip produces very different trade profile; CI overlaps zero |
| cost_2x vs A | -7.80 | -66 | Double fees widen the deficit |
| cost_4x vs A | -23.41 | -17 | Fees dominate at 4× bps |
| risk_stop_disabled vs A | +0.27 | 0 | Disabling stops changes nothing — target_change dominates exits |

## Summary of Robustness

- **A, B, C, D** are all uniformly unprofitable (0/10 markets ever positive).
- **E** is the only variant with any positive-signal windows, but the edge is **fragile**: valid window positive, test window negative, full CI includes zero.
- **Sample size limitation**: Variant E's valid window (+3.05%, 73 trades) is the smallest viable dataset (no 1H bars → earlier start). The test window (69 trades) is comparable size but flips sign.
- **No variant produces a persistent out-of-sample edge**. The baseline and all variants fail the profitability test.
