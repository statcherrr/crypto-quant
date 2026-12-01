"""Risk limit definitions and breach detection for Phase 5.

All limits are configurable and enforced by the portfolio engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RiskLimits:
    """Immutable risk limit configuration.

    Attributes
    ----------
    max_position_exposure_pct : float
        Maximum exposure for any single position as % of portfolio equity.
    max_gross_exposure_pct : float
        Maximum total gross exposure as % of portfolio equity.
    max_net_exposure_pct : float
        Maximum absolute net exposure as % of portfolio equity.
    max_asset_concentration_pct : float
        Maximum concentration in any single asset as % of gross exposure.
    max_strategy_concentration_pct : float
        Maximum concentration in any single strategy as % of total allocation.
    max_drawdown_pct : float
        Maximum allowed drawdown as % of peak equity.
    volatility_target_pct : float | None
        Target annualized portfolio volatility (None = no targeting).
    """

    max_position_exposure_pct: float = 20.0
    max_gross_exposure_pct: float = 100.0
    max_net_exposure_pct: float = 100.0
    max_asset_concentration_pct: float = 30.0
    max_strategy_concentration_pct: float = 60.0
    max_drawdown_pct: float = 20.0
    volatility_target_pct: float | None = None

    def __post_init__(self) -> None:
        if self.max_position_exposure_pct < 0:
            raise ValueError("max_position_exposure_pct must be >= 0")
        if self.max_gross_exposure_pct < 0:
            raise ValueError("max_gross_exposure_pct must be >= 0")
        if self.max_net_exposure_pct < 0:
            raise ValueError("max_net_exposure_pct must be >= 0")
        if self.max_drawdown_pct < 0:
            raise ValueError("max_drawdown_pct must be >= 0")


@dataclass
class RiskCheckResult:
    """Result of a risk limit check.

    Attributes
    ----------
    passed : bool
        Whether all risk limits are satisfied.
    breaches : list[dict[str, Any]]
        List of breach descriptions with limit name, actual, and threshold.
    warnings : list[str]
        Non-blocking warnings (e.g., approaching limits).
    """

    passed: bool = True
    breaches: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "breaches": list(self.breaches),
            "warnings": list(self.warnings),
        }


def check_risk_limits(
    weights: dict[str, float],
    risk_limits: RiskLimits,
    strategy_weights: dict[str, dict[str, float]] | None = None,
    drawdown_pct: float | None = None,
) -> RiskCheckResult:
    """Check portfolio weights against risk limits.

    Parameters
    ----------
    weights : dict[str, float]
        Portfolio-level symbol weights (negative = short).
    risk_limits : RiskLimits
        Risk limit configuration.
    strategy_weights : dict[str, dict[str, float]] | None
        Per-strategy weight breakdown for concentration checks.
    drawdown_pct : float | None
        Current drawdown as % of peak equity.

    Returns
    -------
    RiskCheckResult
    """
    breaches: list[dict[str, Any]] = []
    warnings: list[str] = []

    gross = sum(abs(w) for w in weights.values())
    net = sum(weights.values())
    # long_exp and short_exp computed for documentation; not used in checks above
    _long_exp = sum(w for w in weights.values() if w > 0)
    _short_exp = sum(abs(w) for w in weights.values() if w < 0)

    # Max position exposure
    for symbol, w in weights.items():
        pos_pct = abs(w) * 100.0
        if pos_pct > risk_limits.max_position_exposure_pct:
            breaches.append({
                "limit": "max_position_exposure",
                "symbol": symbol,
                "actual_pct": pos_pct,
                "threshold_pct": risk_limits.max_position_exposure_pct,
            })

    # Max gross exposure
    gross_pct = gross * 100.0
    if gross_pct > risk_limits.max_gross_exposure_pct:
        breaches.append({
            "limit": "max_gross_exposure",
            "actual_pct": gross_pct,
            "threshold_pct": risk_limits.max_gross_exposure_pct,
        })

    # Max net exposure
    net_pct = abs(net) * 100.0
    if net_pct > risk_limits.max_net_exposure_pct:
        breaches.append({
            "limit": "max_net_exposure",
            "actual_pct": net_pct,
            "threshold_pct": risk_limits.max_net_exposure_pct,
        })

    # Asset concentration
    if gross > 0:
        for symbol, w in weights.items():
            concentration = abs(w) / gross * 100.0
            if concentration > risk_limits.max_asset_concentration_pct:
                breaches.append({
                    "limit": "max_asset_concentration",
                    "symbol": symbol,
                    "actual_pct": concentration,
                    "threshold_pct": risk_limits.max_asset_concentration_pct,
                })

    # Strategy concentration
    if strategy_weights:
        total_strat = sum(
            sum(abs(w) for w in sw.values()) for sw in strategy_weights.values()
        )
        if total_strat > 0:
            for strat_name, sw in strategy_weights.items():
                strat_exp = sum(abs(w) for w in sw.values())
                concentration = strat_exp / total_strat * 100.0
                if concentration > risk_limits.max_strategy_concentration_pct:
                    breaches.append({
                        "limit": "max_strategy_concentration",
                        "strategy": strat_name,
                        "actual_pct": concentration,
                        "threshold_pct": risk_limits.max_strategy_concentration_pct,
                    })

    # Drawdown
    if drawdown_pct is not None and drawdown_pct > risk_limits.max_drawdown_pct:
        breaches.append({
            "limit": "max_drawdown",
            "actual_pct": drawdown_pct,
            "threshold_pct": risk_limits.max_drawdown_pct,
        })

    # Warnings: approaching limits (> 80% of threshold)
    if gross_pct > risk_limits.max_gross_exposure_pct * 0.8:
        warnings.append(
            f"Gross exposure {gross_pct:.1f}% approaching limit "
            f"{risk_limits.max_gross_exposure_pct:.1f}%"
        )

    return RiskCheckResult(
        passed=len(breaches) == 0,
        breaches=breaches,
        warnings=warnings,
    )
