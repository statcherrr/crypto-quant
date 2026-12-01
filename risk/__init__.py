"""Portfolio risk management module for Phase 5.

Provides risk limits, breach detection, volatility measurement, drawdown
monitoring, and exposure-aware risk reporting. All risk controls are enforced
by the portfolio engine, not merely displayed in reports.

Research-only: no wallet, no private keys, no order submission.
"""

from __future__ import annotations

from risk.limits import (
    RiskCheckResult,
    RiskLimits,
    check_risk_limits,
)
from risk.metrics import (
    compute_drawdown_series,
    compute_max_drawdown,
    compute_portfolio_volatility,
)

__all__ = [
    "RiskLimits",
    "RiskCheckResult",
    "check_risk_limits",
    "compute_portfolio_volatility",
    "compute_max_drawdown",
    "compute_drawdown_series",
]
