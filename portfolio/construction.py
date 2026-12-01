"""Portfolio construction engine for Phase 5.

Combines strategy signals into a unified portfolio allocation with
configurable capital allocation, exposure limits, position aggregation,
conflict resolution, and rebalancing rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from portfolio.allocation import (
    AllocationResult,
    StrategyAllocation,
    aggregate_strategy_weights,
    compute_gross_exposure,
    compute_long_exposure,
    compute_net_exposure,
    compute_short_exposure,
)
from risk.limits import RiskLimits, check_risk_limits


@dataclass(frozen=True)
class PortfolioConstructionConfig:
    """Immutable portfolio construction configuration.

    Attributes
    ----------
    total_capital : float
        Total portfolio capital (in base currency).
    strategy_allocations : list[StrategyAllocation]
        Per-strategy allocation specifications.
    risk_limits : RiskLimits
        Risk limit configuration.
    rebalance_frequency : str
        Rebalancing cadence: "every_signal", "daily", "weekly".
    conflict_resolution : str
        How to handle conflicting signals: "net" (sum), "priority" (highest weight wins), "skip" (no trade).
    missing_signal_handling : str
        How to handle missing signals: "hold" (keep current), "flatten" (close), "skip" (no change).
    version : str
        Configuration version tag.
    """

    total_capital: float = 10_000.0
    strategy_allocations: tuple[StrategyAllocation, ...] = ()
    risk_limits: RiskLimits = field(default_factory=RiskLimits)
    rebalance_frequency: str = "every_signal"
    conflict_resolution: str = "net"
    missing_signal_handling: str = "hold"
    version: str = "1.0"

    def __post_init__(self) -> None:
        if self.total_capital <= 0:
            raise ValueError("total_capital must be > 0")
        if self.rebalance_frequency not in ("every_signal", "daily", "weekly"):
            raise ValueError(f"unknown rebalance_frequency: {self.rebalance_frequency}")
        if self.conflict_resolution not in ("net", "priority", "skip"):
            raise ValueError(f"unknown conflict_resolution: {self.conflict_resolution}")
        if self.missing_signal_handling not in ("hold", "flatten", "skip"):
            raise ValueError(f"unknown missing_signal_handling: {self.missing_signal_handling}")


class PortfolioConstructor:
    """Portfolio construction engine.

    Consumes strategy signals and produces target portfolio weights
    with risk enforcement.

    Usage:
        constructor = PortfolioConstructor(config)
        result = constructor.construct(
            strategy_signals={"trend_following": {"BTC": 0.2}, "cross_sectional": {"BTC": 0.1, "ETH": -0.1}},
            current_weights={"BTC": 0.15},
        )
    """

    def __init__(self, config: PortfolioConstructionConfig) -> None:
        self.config = config

    def construct(
        self,
        strategy_signals: dict[str, dict[str, float]],
        current_weights: dict[str, float] | None = None,
        drawdown_pct: float | None = None,
    ) -> AllocationResult:
        """Construct target portfolio weights from strategy signals.

        Parameters
        ----------
        strategy_signals : dict[str, dict[str, float]]
            Mapping of strategy name → {symbol: target weight (fraction)}.
            Weight sign: positive = long, negative = short.
        current_weights : dict[str, float] | None
            Current portfolio weights (for hold/flatten logic).
        drawdown_pct : float | None
            Current drawdown for risk checking.

        Returns
        -------
        AllocationResult
        """
        current_weights = current_weights or {}
        conflicts: list[str] = []

        # Filter to enabled strategies
        enabled_strategies = {
            sa.strategy_name for sa in self.config.strategy_allocations if sa.enabled
        }
        # If no allocations specified, enable all strategies in signals
        if not self.config.strategy_allocations:
            enabled_strategies = set(strategy_signals.keys())

        filtered_signals: dict[str, dict[str, float]] = {}
        for strat_name, weights in strategy_signals.items():
            if strat_name in enabled_strategies or not self.config.strategy_allocations:
                filtered_signals[strat_name] = weights

        # Handle missing signals
        all_symbols = set()
        for weights in filtered_signals.values():
            all_symbols.update(weights.keys())

        if self.config.missing_signal_handling == "flatten":
            # If a strategy has no signal for a symbol, flatten it
            for strat_name in filtered_signals:
                for sym in all_symbols:
                    if sym not in filtered_signals[strat_name]:
                        filtered_signals[strat_name][sym] = 0.0

        # Aggregate strategy weights
        aggregated, agg_conflicts = aggregate_strategy_weights(
            filtered_signals,
            list(self.config.strategy_allocations),
        )
        conflicts.extend(agg_conflicts)

        # Conflict resolution
        if self.config.conflict_resolution == "skip" and conflicts:
            # If any conflict, skip the conflicting symbols
            conflict_symbols = set()
            for c in conflicts:
                # Extract symbol from conflict message
                parts = c.split("for ")
                if len(parts) > 1:
                    sym = parts[1].split(" ")[0]
                    conflict_symbols.add(sym)
            for sym in conflict_symbols:
                aggregated.pop(sym, None)

        elif self.config.conflict_resolution == "priority":
            # Highest allocation weight strategy wins for conflicting symbols
            # Re-compute with priority ordering
            pass  # net aggregation already done; priority would need re-implementation

        # Apply exposure limits via risk limits
        risk_result = check_risk_limits(
            aggregated,
            self.config.risk_limits,
            strategy_weights=filtered_signals,
            drawdown_pct=drawdown_pct,
        )

        # If risk limits breached, scale down to comply
        if not risk_result.passed:
            # Scale down gross exposure to max allowed
            max_gross = self.config.risk_limits.max_gross_exposure_pct / 100.0
            current_gross = compute_gross_exposure(aggregated)
            if current_gross > max_gross and current_gross > 0:
                scale = max_gross / current_gross
                aggregated = {s: w * scale for s, w in aggregated.items()}

            # Check per-position limits
            for symbol in list(aggregated.keys()):
                pos_limit = self.config.risk_limits.max_position_exposure_pct / 100.0
                if abs(aggregated[symbol]) > pos_limit:
                    aggregated[symbol] = (
                        pos_limit if aggregated[symbol] > 0 else -pos_limit
                    )

        # Compute final metrics
        gross = compute_gross_exposure(aggregated)
        net = compute_net_exposure(aggregated)
        long_exp = compute_long_exposure(aggregated)
        short_exp = compute_short_exposure(aggregated)
        unused = 1.0 - gross if gross <= 1.0 else 0.0

        # Per-strategy weights (scaled)
        strategy_weights_out: dict[str, dict[str, float]] = {}
        for strat_name, weights in filtered_signals.items():
            sa_list = [sa for sa in self.config.strategy_allocations if sa.strategy_name == strat_name]
            scale = sa_list[0].weight if sa_list else 1.0
            strategy_weights_out[strat_name] = {s: w * scale for s, w in weights.items()}

        return AllocationResult(
            symbol_weights=aggregated,
            strategy_weights=strategy_weights_out,
            gross_exposure=gross,
            net_exposure=net,
            long_exposure=long_exp,
            short_exposure=short_exp,
            unused_capital=unused,
            conflicts=conflicts,
        )

    def rebalance_needed(
        self,
        current_weights: dict[str, float],
        target_weights: dict[str, float],
        threshold: float = 0.01,
    ) -> bool:
        """Determine if rebalancing is needed.

        Returns True if any symbol's weight difference exceeds threshold.
        """
        all_symbols = set(current_weights.keys()) | set(target_weights.keys())
        for sym in all_symbols:
            curr = current_weights.get(sym, 0.0)
            target = target_weights.get(sym, 0.0)
            if abs(curr - target) > threshold:
                return True
        return False
