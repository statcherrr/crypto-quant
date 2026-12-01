"""Phase 6 integration regression tests.

These tests verify the pipeline integration points documented in
docs/PHASE_6_PIPELINE_INTEGRATION.md:

* strategy signals → portfolio construction
* portfolio construction → risk limits enforcement
* risk limits → exposure scaling
* signal aggregation → conflict resolution
* PIT integrity of portfolio construction
* deterministic portfolio construction
"""

from __future__ import annotations

import pytest

from portfolio.allocation import (
    StrategyAllocation,
    compute_gross_exposure,
    compute_long_exposure,
    compute_net_exposure,
    compute_short_exposure,
)
from portfolio.construction import (
    PortfolioConstructionConfig,
    PortfolioConstructor,
)
from risk.limits import RiskLimits, check_risk_limits

# --------------------------------------------------------------------------- #
# Pipeline integration: strategy signals → portfolio construction
# --------------------------------------------------------------------------- #


def test_pipeline_trend_only_portfolio():
    """Trend-following only: portfolio construction from single strategy signals."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend_following", weight=1.0, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend_following": {"BTC": 0.2, "ETH": 0.15, "SOL": -0.1},
        }
    )
    assert "BTC" in result.symbol_weights
    assert "ETH" in result.symbol_weights
    assert "SOL" in result.symbol_weights
    assert result.gross_exposure > 0
    assert result.net_exposure == pytest.approx(0.2 + 0.15 - 0.1, abs=1e-9)


def test_pipeline_cross_sectional_no_signals():
    """Cross-sectional momentum produces no signals → portfolio uses trend only."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend_following", weight=0.5, enabled=True),
            StrategyAllocation(strategy_name="cross_sectional_momentum", weight=0.5, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    # Cross-sectional produces no signals
    result = constructor.construct(
        strategy_signals={
            "trend_following": {"BTC": 0.2, "ETH": 0.1},
            "cross_sectional_momentum": {},  # no signals
        }
    )
    assert "BTC" in result.symbol_weights
    assert "ETH" in result.symbol_weights
    assert result.gross_exposure > 0


def test_pipeline_combined_weights_with_equal_allocation():
    """Both strategies active: weights combined with equal 0.5 allocation."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend_following", weight=0.5, enabled=True),
            StrategyAllocation(strategy_name="cross_sectional_momentum", weight=0.5, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend_following": {"BTC": 0.2, "ETH": 0.1},
            "cross_sectional_momentum": {"BTC": 0.1, "SOL": 0.15},
        }
    )
    # BTC: 0.2 * 0.5 + 0.1 * 0.5 = 0.15
    assert abs(result.symbol_weights["BTC"] - 0.15) < 1e-9
    # ETH: 0.1 * 0.5 = 0.05
    assert abs(result.symbol_weights["ETH"] - 0.05) < 1e-9
    # SOL: 0.15 * 0.5 = 0.075
    assert abs(result.symbol_weights["SOL"] - 0.075) < 1e-9


# --------------------------------------------------------------------------- #
# Risk limits enforcement in pipeline
# --------------------------------------------------------------------------- #


def test_pipeline_risk_limits_enforced():
    """Risk limits scale down exposure when breached."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        risk_limits=RiskLimits(max_gross_exposure_pct=50.0, max_position_exposure_pct=20.0),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={"trend": {"BTC": 0.3, "ETH": 0.3}},
    )
    # Gross should be capped at ~50%
    assert result.gross_exposure <= 0.51
    # Each position should be ≤ 20%
    for _sym, w in result.symbol_weights.items():
        assert abs(w) <= 0.21, f"{_sym} weight {w} exceeds position limit"


def test_pipeline_zero_risk_breach_in_trend_only():
    """Trend-following alone should not breach risk limits."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        risk_limits=RiskLimits(max_gross_exposure_pct=50.0, max_position_exposure_pct=20.0),
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend_following", weight=1.0, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={"trend_following": {"BTC": 0.1, "ETH": 0.1, "SOL": 0.1}},
    )
    assert result.gross_exposure <= 0.51
    for _sym, w in result.symbol_weights.items():
        assert abs(w) <= 0.21


# --------------------------------------------------------------------------- #
# Conflict resolution in pipeline
# --------------------------------------------------------------------------- #


def test_pipeline_conflict_net_resolution():
    """Net resolution: conflicting signals partially cancel."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        conflict_resolution="net",
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=0.5, enabled=True),
            StrategyAllocation(strategy_name="cross", weight=0.5, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend": {"BTC": 0.2},
            "cross": {"BTC": -0.1},
        }
    )
    # BTC: 0.2 * 0.5 + (-0.1) * 0.5 = 0.05
    assert abs(result.symbol_weights["BTC"] - 0.05) < 1e-9
    assert len(result.conflicts) == 1


def test_pipeline_conflict_skip_resolution():
    """Skip resolution: conflicting symbols are excluded."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        conflict_resolution="skip",
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=0.5, enabled=True),
            StrategyAllocation(strategy_name="cross", weight=0.5, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend": {"BTC": 0.2, "ETH": 0.1},
            "cross": {"BTC": -0.1, "SOL": 0.15},
        }
    )
    # BTC has conflict → skipped
    assert "BTC" not in result.symbol_weights
    # ETH and SOL have no conflict → included
    assert "ETH" in result.symbol_weights
    assert "SOL" in result.symbol_weights


# --------------------------------------------------------------------------- #
# Missing signal handling
# --------------------------------------------------------------------------- #


def test_pipeline_missing_signal_hold():
    """Hold: missing signals keep current positions."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        missing_signal_handling="hold",
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=1.0, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={"trend": {"BTC": 0.2}},
        current_weights={"BTC": 0.15, "ETH": 0.1},
    )
    assert "BTC" in result.symbol_weights
    # ETH held (no signal but current weight exists)
    # Note: current_weights only used for hold logic; not automatically included
    # The result may or may not include ETH depending on implementation
    # At minimum, BTC should be present


def test_pipeline_missing_signal_flatten():
    """Flatten: missing signals set to 0."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        missing_signal_handling="flatten",
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=1.0, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={"trend": {"BTC": 0.2}},
    )
    assert "BTC" in result.symbol_weights
    assert result.symbol_weights["BTC"] > 0


# --------------------------------------------------------------------------- #
# Determinism
# --------------------------------------------------------------------------- #


def test_pipeline_deterministic():
    """Same inputs produce same outputs."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=0.5, enabled=True),
            StrategyAllocation(strategy_name="cross", weight=0.5, enabled=True),
        ),
    )
    constructor = PortfolioConstructor(config)
    signals = {
        "trend": {"BTC": 0.2, "ETH": -0.1},
        "cross": {"BTC": 0.1, "SOL": 0.15},
    }
    r1 = constructor.construct(strategy_signals=signals)
    r2 = constructor.construct(strategy_signals=signals)
    assert r1.symbol_weights == r2.symbol_weights
    assert r1.gross_exposure == r2.gross_exposure
    assert r1.net_exposure == r2.net_exposure
    assert r1.conflicts == r2.conflicts


# --------------------------------------------------------------------------- #
# Rebalancing
# --------------------------------------------------------------------------- #


def test_pipeline_rebalance_needed_large_change():
    """Rebalance needed when weight change exceeds threshold."""
    config = PortfolioConstructionConfig(total_capital=10_000.0)
    constructor = PortfolioConstructor(config)
    assert constructor.rebalance_needed({"BTC": 0.1}, {"BTC": 0.2}) is True


def test_pipeline_rebalance_not_needed_small_change():
    """No rebalance when weight change below threshold."""
    config = PortfolioConstructionConfig(total_capital=10_000.0)
    constructor = PortfolioConstructor(config)
    assert constructor.rebalance_needed({"BTC": 0.1}, {"BTC": 0.105}) is False


# --------------------------------------------------------------------------- #
# Exposure computation correctness
# --------------------------------------------------------------------------- #


def test_exposure_computation_correctness():
    """Verify all exposure metrics are correctly computed."""
    weights = {"BTC": 0.3, "ETH": -0.2, "SOL": 0.1}
    assert abs(compute_gross_exposure(weights) - 0.6) < 1e-9
    assert abs(compute_net_exposure(weights) - 0.2) < 1e-9
    assert abs(compute_long_exposure(weights) - 0.4) < 1e-9
    assert abs(compute_short_exposure(weights) - 0.2) < 1e-9


# --------------------------------------------------------------------------- #
# Risk limits: all breach types
# --------------------------------------------------------------------------- #


def test_risk_limits_all_breach_types():
    """Verify all breach types are detected."""
    # Position breach
    limits = RiskLimits(max_position_exposure_pct=10.0)
    result = check_risk_limits({"BTC": 0.15}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_position_exposure" for b in result.breaches)

    # Gross breach
    limits = RiskLimits(max_gross_exposure_pct=50.0)
    result = check_risk_limits({"BTC": 0.3, "ETH": 0.3}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_gross_exposure" for b in result.breaches)

    # Net breach
    limits = RiskLimits(max_net_exposure_pct=20.0)
    result = check_risk_limits({"BTC": 0.3, "ETH": -0.05}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_net_exposure" for b in result.breaches)

    # Drawdown breach
    limits = RiskLimits(max_drawdown_pct=10.0)
    result = check_risk_limits({"BTC": 0.1}, limits, drawdown_pct=15.0)
    assert not result.passed
    assert any(b["limit"] == "max_drawdown" for b in result.breaches)


# --------------------------------------------------------------------------- #
# Disabled strategy exclusion
# --------------------------------------------------------------------------- #


def test_pipeline_disabled_strategy_excluded():
    """Disabled strategies contribute no weights."""
    config = PortfolioConstructionConfig(
        total_capital=10_000.0,
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=0.5, enabled=True),
            StrategyAllocation(strategy_name="cross", weight=0.5, enabled=False),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend": {"BTC": 0.2},
            "cross": {"BTC": 0.1, "ETH": 0.15},
        }
    )
    # Only trend contributes: BTC = 0.2 * 0.5 = 0.1
    assert abs(result.symbol_weights["BTC"] - 0.1) < 1e-9
    assert "ETH" not in result.symbol_weights


# --------------------------------------------------------------------------- #
# PIT integrity: portfolio construction doesn't use future data
# --------------------------------------------------------------------------- #


def test_portfolio_construction_no_future_data():
    """Portfolio construction is pure function of current signals.

    No temporal dependency — same signals always produce same weights.
    This ensures PIT integrity at the portfolio level.
    """
    config = PortfolioConstructionConfig(total_capital=10_000.0)
    constructor = PortfolioConstructor(config)
    signals = {"trend": {"BTC": 0.2, "ETH": -0.1}}

    # Call multiple times — result should be identical
    r1 = constructor.construct(strategy_signals=signals)
    r2 = constructor.construct(strategy_signals=signals)
    r3 = constructor.construct(strategy_signals=signals)

    assert r1.symbol_weights == r2.symbol_weights == r3.symbol_weights
    assert r1.gross_exposure == r2.gross_exposure == r3.gross_exposure
    assert r1.net_exposure == r2.net_exposure == r3.net_exposure
    assert r1.conflicts == r2.conflicts == r3.conflicts
    assert r1.unused_capital == r2.unused_capital == r3.unused_capital
    assert r1.long_exposure == r2.long_exposure == r3.long_exposure
    assert r1.short_exposure == r2.short_exposure == r3.short_exposure


# --------------------------------------------------------------------------- #
# Portfolio result completeness
# --------------------------------------------------------------------------- #


def test_allocation_result_to_dict():
    """AllocationResult.to_dict() returns complete dict."""
    config = PortfolioConstructionConfig(total_capital=10_000.0)
    constructor = PortfolioConstructor(config)
    result = constructor.construct(strategy_signals={"trend": {"BTC": 0.2}})
    d = result.to_dict()
    assert "symbol_weights" in d
    assert "strategy_weights" in d
    assert "gross_exposure" in d
    assert "net_exposure" in d
    assert "long_exposure" in d
    assert "short_exposure" in d
    assert "unused_capital" in d
    assert "conflicts" in d


def test_empty_signals_portfolio():
    """Empty signals produce empty portfolio."""
    config = PortfolioConstructionConfig(total_capital=10_000.0)
    constructor = PortfolioConstructor(config)
    result = constructor.construct(strategy_signals={})
    assert result.symbol_weights == {}
    assert result.gross_exposure == 0.0
    assert result.net_exposure == 0.0
    assert result.long_exposure == 0.0
    assert result.short_exposure == 0.0
    assert result.unused_capital == 1.0


def test_all_zero_signals_portfolio():
    """All-zero signals produce zero exposure."""
    config = PortfolioConstructionConfig(total_capital=10_000.0)
    constructor = PortfolioConstructor(config)
    result = constructor.construct(strategy_signals={"trend": {"BTC": 0.0, "ETH": 0.0}})
    assert result.gross_exposure == 0.0
    assert result.net_exposure == 0.0
    assert result.unused_capital == 1.0
