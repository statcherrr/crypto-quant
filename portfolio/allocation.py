"""Portfolio allocation logic for Phase 5.

Defines strategy-level allocation weights, capital allocation rules,
and the resulting position weights after combining signals from multiple
strategies.

All allocations are deterministic: same inputs → same outputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class StrategyAllocation:
    """Immutable allocation specification for a single strategy.

    Attributes
    ----------
    strategy_name : str
        Name of the strategy (e.g., "trend_following", "cross_sectional_momentum").
    weight : float
        Fraction of total portfolio capital allocated to this strategy (0..1).
    max_exposure_pct : float
        Maximum exposure as % of portfolio equity for this strategy's positions.
    enabled : bool
        Whether this strategy is currently active.
    version : str
        Version tag for the allocation configuration.
    """

    strategy_name: str
    weight: float = 0.5
    max_exposure_pct: float = 50.0
    enabled: bool = True
    version: str = "1.0"

    def __post_init__(self) -> None:
        if self.weight < 0 or self.weight > 1:
            raise ValueError(f"weight must be in [0, 1], got {self.weight}")
        if self.max_exposure_pct < 0:
            raise ValueError(f"max_exposure_pct must be >= 0, got {self.max_exposure_pct}")


@dataclass
class AllocationResult:
    """Result of a portfolio allocation computation.

    Attributes
    ----------
    symbol_weights : dict[str, float]
        Final target weight per symbol (negative = short).
    strategy_weights : dict[str, dict[str, float]]
        Per-strategy weight breakdown: strategy → {symbol: weight}.
    gross_exposure : float
        Total gross exposure (sum of absolute weights).
    net_exposure : float
        Net exposure (sum of signed weights).
    long_exposure : float
        Total long exposure (sum of positive weights).
    short_exposure : float
        Total short exposure (sum of absolute negative weights).
    unused_capital : float
        Fraction of capital not allocated (1 - gross_exposure if cash held).
    conflicts : list[str]
        List of conflict descriptions (e.g., contradictory signals).
    """

    symbol_weights: dict[str, float] = field(default_factory=dict)
    strategy_weights: dict[str, dict[str, float]] = field(default_factory=dict)
    gross_exposure: float = 0.0
    net_exposure: float = 0.0
    long_exposure: float = 0.0
    short_exposure: float = 0.0
    unused_capital: float = 0.0
    conflicts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol_weights": dict(self.symbol_weights),
            "strategy_weights": {k: dict(v) for k, v in self.strategy_weights.items()},
            "gross_exposure": self.gross_exposure,
            "net_exposure": self.net_exposure,
            "long_exposure": self.long_exposure,
            "short_exposure": self.short_exposure,
            "unused_capital": self.unused_capital,
            "conflicts": list(self.conflicts),
        }


def compute_gross_exposure(weights: dict[str, float]) -> float:
    """Sum of absolute weights."""
    return sum(abs(w) for w in weights.values())


def compute_net_exposure(weights: dict[str, float]) -> float:
    """Sum of signed weights."""
    return sum(weights.values())


def compute_long_exposure(weights: dict[str, float]) -> float:
    """Sum of positive weights."""
    return sum(w for w in weights.values() if w > 0)


def compute_short_exposure(weights: dict[str, float]) -> float:
    """Sum of absolute negative weights."""
    return sum(abs(w) for w in weights.values() if w < 0)


def aggregate_strategy_weights(
    strategy_weights: dict[str, dict[str, float]],
    strategy_allocations: list[StrategyAllocation],
) -> tuple[dict[str, float], list[str]]:
    """Aggregate per-strategy weights into portfolio-level weights.

    Each strategy's weights are scaled by its allocation weight.
    Conflicting signals (same symbol, opposite directions) are recorded
    but NOT silently resolved — the caller must decide.

    Returns
    -------
    (aggregated_weights, conflicts)
    """
    allocation_map = {sa.strategy_name: sa for sa in strategy_allocations}
    aggregated: dict[str, float] = {}
    conflicts: list[str] = []

    for strategy_name, weights in strategy_weights.items():
        sa = allocation_map.get(strategy_name)
        # If no allocation config provided, default to enabled with weight 1.0
        if sa is None:
            if strategy_allocations:
                # Allocations provided but this strategy not in them → skip
                continue
            scale = 1.0
            enabled = True
        else:
            if not sa.enabled:
                continue
            scale = sa.weight
            enabled = True
        if not enabled:
            continue
        for symbol, w in weights.items():
            scaled_w = w * scale
            if symbol in aggregated:
                # Check for conflict: opposite signs
                if aggregated[symbol] * scaled_w < 0:
                    conflicts.append(
                        f"Conflict: {strategy_name} wants {scaled_w:+.4f} "
                        f"for {symbol} but aggregate is {aggregated[symbol]:+.4f}"
                    )
            aggregated[symbol] = aggregated.get(symbol, 0.0) + scaled_w

    return aggregated, conflicts


def normalize_weights(
    weights: dict[str, float],
    target_gross: float,
) -> dict[str, float]:
    """Scale weights so gross exposure equals target_gross.

    If current gross is zero, returns weights unchanged.
    """
    current_gross = compute_gross_exposure(weights)
    if current_gross == 0:
        return dict(weights)
    scale = target_gross / current_gross
    return {s: w * scale for s, w in weights.items()}
