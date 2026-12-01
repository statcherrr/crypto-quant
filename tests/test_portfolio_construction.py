"""Tests for Phase 5 portfolio construction and risk management."""

from __future__ import annotations

import pytest

from portfolio.allocation import (
    StrategyAllocation,
    aggregate_strategy_weights,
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
from risk.metrics import (
    compute_drawdown_series,
    compute_max_drawdown,
    compute_portfolio_volatility,
)

# ---------------------------------------------------------------- allocation


def test_strategy_allocation_validation():
    with pytest.raises(ValueError):
        StrategyAllocation(strategy_name="test", weight=1.5)
    with pytest.raises(ValueError):
        StrategyAllocation(strategy_name="test", weight=-0.1)
    with pytest.raises(ValueError):
        StrategyAllocation(strategy_name="test", max_exposure_pct=-1.0)


def test_compute_gross_exposure():
    weights = {"A": 0.3, "B": -0.2, "C": 0.1}
    assert abs(compute_gross_exposure(weights) - 0.6) < 1e-9


def test_compute_net_exposure():
    weights = {"A": 0.3, "B": -0.2, "C": 0.1}
    assert abs(compute_net_exposure(weights) - 0.2) < 1e-9


def test_compute_long_exposure():
    weights = {"A": 0.3, "B": -0.2, "C": 0.1}
    assert abs(compute_long_exposure(weights) - 0.4) < 1e-9


def test_compute_short_exposure():
    weights = {"A": 0.3, "B": -0.2, "C": 0.1}
    assert abs(compute_short_exposure(weights) - 0.2) < 1e-9


def test_aggregate_strategy_weights():
    strategy_weights = {
        "trend": {"BTC": 0.2, "ETH": -0.1},
        "cross": {"BTC": 0.1, "SOL": 0.15},
    }
    allocations = [
        StrategyAllocation(strategy_name="trend", weight=0.6),
        StrategyAllocation(strategy_name="cross", weight=0.4),
    ]
    agg, conflicts = aggregate_strategy_weights(strategy_weights, allocations)
    assert abs(agg["BTC"] - (0.2 * 0.6 + 0.1 * 0.4)) < 1e-9
    assert abs(agg["ETH"] - (-0.1 * 0.6)) < 1e-9
    assert abs(agg["SOL"] - (0.15 * 0.4)) < 1e-9
    # BTC has same sign from both → no conflict
    assert len(conflicts) == 0


def test_aggregate_conflicting_signals():
    strategy_weights = {
        "trend": {"BTC": 0.2},
        "cross": {"BTC": -0.1},
    }
    allocations = [
        StrategyAllocation(strategy_name="trend", weight=0.5),
        StrategyAllocation(strategy_name="cross", weight=0.5),
    ]
    agg, conflicts = aggregate_strategy_weights(strategy_weights, allocations)
    assert len(conflicts) == 1
    assert "Conflict" in conflicts[0]


def test_disabled_strategy_excluded():
    strategy_weights = {
        "trend": {"BTC": 0.2},
        "cross": {"BTC": 0.1},
    }
    allocations = [
        StrategyAllocation(strategy_name="trend", weight=0.5, enabled=True),
        StrategyAllocation(strategy_name="cross", weight=0.5, enabled=False),
    ]
    agg, conflicts = aggregate_strategy_weights(strategy_weights, allocations)
    assert abs(agg["BTC"] - 0.1) < 1e-9  # only trend contributes


# ---------------------------------------------------------------- construction


def test_portfolio_constructor_basic():
    config = PortfolioConstructionConfig(
        total_capital=10000.0,
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=0.5),
            StrategyAllocation(strategy_name="cross", weight=0.5),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend": {"BTC": 0.2},
            "cross": {"ETH": 0.1},
        }
    )
    assert "BTC" in result.symbol_weights
    assert "ETH" in result.symbol_weights
    assert result.gross_exposure > 0


def test_portfolio_constructor_conflict_skip():
    config = PortfolioConstructionConfig(
        total_capital=10000.0,
        conflict_resolution="skip",
        strategy_allocations=(
            StrategyAllocation(strategy_name="trend", weight=0.5),
            StrategyAllocation(strategy_name="cross", weight=0.5),
        ),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={
            "trend": {"BTC": 0.2},
            "cross": {"BTC": -0.1},
        }
    )
    # Conflict → BTC should be skipped
    assert "BTC" not in result.symbol_weights


def test_portfolio_constructor_missing_signal_hold():
    config = PortfolioConstructionConfig(
        total_capital=10000.0,
        missing_signal_handling="hold",
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={"trend": {"BTC": 0.2}},
        current_weights={"BTC": 0.15, "ETH": 0.1},
    )
    # ETH not in signals but held
    assert "BTC" in result.symbol_weights


def test_portfolio_constructor_risk_enforcement():
    config = PortfolioConstructionConfig(
        total_capital=10000.0,
        risk_limits=RiskLimits(max_gross_exposure_pct=50.0, max_position_exposure_pct=10.0),
    )
    constructor = PortfolioConstructor(config)
    result = constructor.construct(
        strategy_signals={"trend": {"BTC": 0.3, "ETH": 0.3}},
    )
    # Gross should be capped at 50%
    assert result.gross_exposure <= 0.51  # small tolerance


def test_portfolio_constructor_deterministic():
    config = PortfolioConstructionConfig(total_capital=10000.0)
    constructor = PortfolioConstructor(config)
    signals = {"trend": {"BTC": 0.2, "ETH": -0.1}}
    r1 = constructor.construct(strategy_signals=signals)
    r2 = constructor.construct(strategy_signals=signals)
    assert r1.symbol_weights == r2.symbol_weights
    assert r1.gross_exposure == r2.gross_exposure


def test_rebalance_needed():
    config = PortfolioConstructionConfig(total_capital=10000.0)
    constructor = PortfolioConstructor(config)
    assert constructor.rebalance_needed({"BTC": 0.1}, {"BTC": 0.2}) is True
    assert constructor.rebalance_needed({"BTC": 0.1}, {"BTC": 0.105}) is False


# ---------------------------------------------------------------- risk limits


def test_risk_limits_position_breach():
    limits = RiskLimits(max_position_exposure_pct=10.0)
    result = check_risk_limits({"BTC": 0.15}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_position_exposure" for b in result.breaches)


def test_risk_limits_gross_breach():
    limits = RiskLimits(max_gross_exposure_pct=50.0)
    result = check_risk_limits({"BTC": 0.3, "ETH": 0.3}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_gross_exposure" for b in result.breaches)


def test_risk_limits_net_breach():
    limits = RiskLimits(max_net_exposure_pct=20.0)
    result = check_risk_limits({"BTC": 0.3, "ETH": -0.05}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_net_exposure" for b in result.breaches)


def test_risk_limits_asset_concentration():
    limits = RiskLimits(max_asset_concentration_pct=40.0)
    result = check_risk_limits({"BTC": 0.8, "ETH": 0.2}, limits)
    assert not result.passed
    assert any(b["limit"] == "max_asset_concentration" for b in result.breaches)


def test_risk_limits_strategy_concentration():
    limits = RiskLimits(max_strategy_concentration_pct=50.0)
    result = check_risk_limits(
        {"BTC": 0.5},
        limits,
        strategy_weights={"trend": {"BTC": 0.5}, "cross": {"BTC": 0.01}},
    )
    assert not result.passed
    assert any(b["limit"] == "max_strategy_concentration" for b in result.breaches)


def test_risk_limits_drawdown():
    limits = RiskLimits(max_drawdown_pct=10.0)
    result = check_risk_limits({"BTC": 0.1}, limits, drawdown_pct=15.0)
    assert not result.passed
    assert any(b["limit"] == "max_drawdown" for b in result.breaches)


def test_risk_limits_pass():
    limits = RiskLimits(max_asset_concentration_pct=100.0)
    result = check_risk_limits({"BTC": 0.1, "ETH": 0.05}, limits)
    assert result.passed
    assert len(result.breaches) == 0


def test_risk_limits_validation():
    with pytest.raises(ValueError):
        RiskLimits(max_position_exposure_pct=-1.0)
    with pytest.raises(ValueError):
        RiskLimits(max_gross_exposure_pct=-1.0)


# ---------------------------------------------------------------- metrics


def test_portfolio_volatility():
    returns = [0.01, -0.02, 0.03, -0.01, 0.02]
    result = compute_portfolio_volatility(returns)
    assert result["volatility"] > 0
    assert result["n_observations"] == 5


def test_portfolio_volatility_empty():
    result = compute_portfolio_volatility([])
    assert result["volatility"] == 0.0


def test_portfolio_volatility_single():
    result = compute_portfolio_volatility([0.05])
    assert result["volatility"] == 0.0


def test_max_drawdown():
    curve = [100, 105, 95, 110, 90]
    result = compute_max_drawdown(curve)
    assert result["max_drawdown_depth"] > 0
    assert result["trough"] == 90


def test_max_drawdown_empty():
    result = compute_max_drawdown([])
    assert result["max_drawdown"] == 0.0


def test_drawdown_series():
    curve = [100, 105, 95]
    series = compute_drawdown_series(curve)
    assert len(series) == 3
    assert series[0]["drawdown"] == 0.0
    assert series[2]["drawdown"] > 0


# ---------------------------------------------------------------- trend strength regression


def test_trend_strength_positive_change():
    from regimes.features import compute_trend_strength

    engine = None
    # Create candles with increasing prices
    candles = []
    for i in range(65):
        candles.append({"open_time_ms": i * 3600000, "close": 100 + i})
    result, prov = compute_trend_strength(engine, {"BTC": candles}, 64 * 3600000, lookback=60)
    assert result is not None
    assert result > 0  # all positive changes → trend strength = 1.0


def test_trend_strength_negative_change():
    from regimes.features import compute_trend_strength

    engine = None
    # Create candles with decreasing prices
    candles = []
    for i in range(65):
        candles.append({"open_time_ms": i * 3600000, "close": 200 - i})
    result, prov = compute_trend_strength(engine, {"BTC": candles}, 64 * 3600000, lookback=60)
    assert result is not None
    assert result > 0  # all negative changes → trend strength = 1.0 (abs)


def test_trend_strength_zero_change():
    from regimes.features import compute_trend_strength

    engine = None
    # Create candles with flat prices
    candles = []
    for i in range(65):
        candles.append({"open_time_ms": i * 3600000, "close": 100})
    result, prov = compute_trend_strength(engine, {"BTC": candles}, 64 * 3600000, lookback=60)
    assert result is not None
    assert result == 0.0  # all zero changes → trend strength = 0


def test_trend_strength_mixed():
    from regimes.features import compute_trend_strength

    engine = None
    # Create candles: up, down, up, down...
    candles = []
    price = 100
    for i in range(65):
        candles.append({"open_time_ms": i * 3600000, "close": price})
        price += 1 if i % 2 == 0 else -1
    result, prov = compute_trend_strength(engine, {"BTC": candles}, 64 * 3600000, lookback=60)
    assert result is not None
    assert 0 <= result <= 1


def test_market_breadth_provenance():
    from regimes.features import compute_market_breadth

    engine = None
    candles = {"BTC": [{"open_time_ms": i * 3600000, "close": 100 + i} for i in range(65)]}
    snapshot = {"selected_symbols": ["BTC"], "generated_at_ms": 64 * 3600000}
    # Universe too small (< 3) → None
    result, prov = compute_market_breadth(engine, candles, snapshot, 64 * 3600000, lookback=60)
    # With 1 symbol, should return None (M < 3)
    assert result is None
    assert prov["assets_with_returns"] == 0  # provenance updated (even when None)


def test_trend_strength_sign_uses_diff_not_ratio():
    """Regression test: verify sign uses price difference, not price ratio."""
    from regimes.features import compute_trend_strength

    engine = None
    # Prices: 100 → 101 → 102 (all positive, increasing)
    # Old bug: sign(101/100) = +1, sign(102/101) = +1 → always +1
    # Fixed: sign(101-100) = +1, sign(102-101) = +1 → +1
    # Both give +1 here, so test with decreasing prices to distinguish
    candles = []
    for i in range(65):
        candles.append({"open_time_ms": i * 3600000, "close": 200 - i * 2})
    result, prov = compute_trend_strength(engine, {"BTC": candles}, 64 * 3600000, lookback=60)
    assert result is not None
    # All decreasing → abs(sum of -1) / 60 = 1.0
    assert abs(result - 1.0) < 1e-9
    # Verify provenance tracks intervals
    assert prov["intervals_analyzed"] == 60
