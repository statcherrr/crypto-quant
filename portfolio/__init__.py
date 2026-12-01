"""Portfolio construction engine for the Phase 5 research framework.

Provides configurable, deterministic portfolio construction that can consume
strategy signals from the trend-following and cross-sectional momentum
strategies. Enforces capital allocation, exposure limits, position
aggregation, conflict resolution, rebalancing rules, and risk constraints.

Research-only: no wallet, no private keys, no order submission.
"""

from __future__ import annotations

from portfolio.allocation import (
    AllocationResult,
    StrategyAllocation,
)
from portfolio.construction import (
    PortfolioConstructionConfig,
    PortfolioConstructor,
)
from risk.limits import (
    RiskCheckResult,
    RiskLimits,
)

__all__ = [
    "PortfolioConstructionConfig",
    "PortfolioConstructor",
    "AllocationResult",
    "StrategyAllocation",
    "RiskLimits",
    "RiskCheckResult",
]
