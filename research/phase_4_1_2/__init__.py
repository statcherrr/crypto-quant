"""Phase 4.1.2 — expanded historical validation of the multi-timeframe strategy.

Research and simulation only.  No wallet, private-key, signed-request,
credential, or live-execution functionality exists anywhere in this package.

Modules
-------
- ``simulator``: deterministic bar-by-bar simulator that drives the real,
  unmodified ``strategies.trend_following`` strategy with next-bar-open
  execution, explicit transaction costs, and stop-loss / liquidation checks.
- ``study``: experiment matrix (baseline, direction masks, 1H refinement,
  1D filter sensitivity, cost and risk sensitivity), chronological partitions,
  and result serialisation.
"""

from .simulator import (
    Phase412Config,
    SimResult,
    eligible_start_ms,
    simulate_symbol,
)
from .study import build_experiments, partition_bounds, run_study

__all__ = [
    "Phase412Config",
    "SimResult",
    "build_experiments",
    "eligible_start_ms",
    "partition_bounds",
    "run_study",
    "simulate_symbol",
]
