"""Paper trading risk monitoring and enforcement.

Integrates Phase 5 risk controls into the running simulation.
No real exchange interaction.

Security: No wallet, keys, signing, or order submission.
"""

from __future__ import annotations

from typing import Any

from risk.limits import RiskLimits, check_risk_limits


class PaperTradingRiskMonitor:
    """Risk monitoring for paper trading simulation.

    Monitors exposure, concentration, volatility, drawdown, and data staleness.
    Enforces risk controls before simulated positions are created or increased.
    """

    def __init__(self, risk_limits: RiskLimits | None = None) -> None:
        self.risk_limits = risk_limits or RiskLimits()
        self._halted: bool = False
        self._halt_reason: str | None = None
        self._breaches: list[dict[str, Any]] = []
        self._data_stale: bool = False
        self._data_failure: bool = False

    @property
    def is_halted(self) -> bool:
        return self._halted

    @property
    def halt_reason(self) -> str | None:
        return self._halt_reason

    def check_risk(
        self,
        weights: dict[str, float],
        drawdown_pct: float = 0.0,
        strategy_weights: dict[str, dict[str, float]] | None = None,
    ) -> Any:
        """Check risk limits against current weights.

        Returns the result from check_risk_limits.
        """
        result = check_risk_limits(
            weights,
            self.risk_limits,
            drawdown_pct=drawdown_pct,
            strategy_weights=strategy_weights,
        )
        if not result.passed:
            self._breaches.extend(result.breaches)
        return result

    def halt_entries(self, reason: str) -> None:
        """Halt new simulated entries."""
        self._halted = True
        self._halt_reason = reason

    def resume_entries(self) -> None:
        """Resume new simulated entries."""
        self._halted = False
        self._halt_reason = None

    def set_data_stale(self, stale: bool) -> None:
        """Set data staleness flag."""
        self._data_stale = stale
        if stale and not self._halted:
            # Stale data alone doesn't halt, but is tracked
            pass

    def set_data_failure(self, failure: bool) -> None:
        """Set critical data failure flag."""
        self._data_failure = failure
        if failure and not self._halted:
            self.halt_entries("critical_data_failure")

    def can_enter_new_position(self) -> bool:
        """Check if new positions can be entered."""
        if self._halted:
            return False
        if self._data_failure:
            return False
        return True

    def get_breaches(self) -> list[dict[str, Any]]:
        return list(self._breaches)

    def clear_breaches(self) -> None:
        self._breaches.clear()

    def get_status(self) -> dict[str, Any]:
        return {
            "halted": self._halted,
            "halt_reason": self._halt_reason,
            "data_stale": self._data_stale,
            "data_failure": self._data_failure,
            "breach_count": len(self._breaches),
            "can_enter": self.can_enter_new_position(),
        }
