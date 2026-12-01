"""Portfolio risk metrics for Phase 5.

Provides volatility, drawdown, and other risk measurements for research
purposes. All computations are deterministic and point-in-time aware.
"""

from __future__ import annotations

from typing import Any


def compute_portfolio_volatility(
    returns: list[float],
    risk_free_rate: float = 0.0,
    annualization_factor: float = 365.0 * 24 * 60 * 60 / 1000,
) -> dict[str, Any]:
    """Compute sample standard deviation of returns and annualize.

    Parameters
    ----------
    returns : list[float]
        List of period returns (not percentages; e.g., 0.02 for 2%).
    risk_free_rate : float
        Risk-free rate for the same periodicity (default 0 → Sharpe=0 context).
    annualization_factor : float
        Factor to annualize the volatility (default: seconds in a year / ms per period).

    Returns
    -------
    dict with keys: volatility, annualized_volatility, period, risk_free_rate
    """
    if not returns:
        return {
            "volatility": 0.0,
            "annualized_volatility": 0.0,
            "period_volatility": 0.0,
        }

    n = len(returns)
    mean = sum(returns) / n
    if n < 2:
        var = 0.0
    else:
        var = sum((r - mean) ** 2 for r in returns) / (n - 1)

    volatility = var ** 0.5

    # Annualize
    annualized = volatility * (annualization_factor ** 0.5)

    return {
        "volatility": volatility,
        "annualized_volatility": annualized,
        "period_volatility": volatility,
        "risk_free_rate": risk_free_rate,
        "n_observations": n,
    }


def compute_max_drawdown(
    equity_curve: list[float],
) -> dict[str, Any]:
    """Compute maximum drawdown and associated metrics.

    Parameters
    ----------
    equity_curve : list[float]
        Sequence of portfolio equity values over time.

    Returns
    -------
    dict with keys: max_drawdown, max_drawdown_depth, peak, trough, recovery
    """
    if not equity_curve:
        return {
            "max_drawdown": 0.0,
            "max_drawdown_depth": 0.0,
            "peak": 0.0,
            "trough": 0.0,
        }

    peak = equity_curve[0]
    max_dd = 0.0
    max_dd_depth = 0.0
    trough = equity_curve[0]

    for val in equity_curve:
        if val > peak:
            peak = val
        dd = (peak - val) / peak if peak > 0 else 0.0
        if dd > max_dd_depth:
            max_dd_depth = dd
            trough = val
            max_dd = dd

    return {
        "max_drawdown": max_dd,
        "max_drawdown_depth": max_dd_depth,
        "peak": peak,
        "trough": trough,
    }


def compute_drawdown_series(
    equity_curve: list[float],
) -> list[dict[str, Any]]:
    """Compute drawdown at each point in the equity curve.

    Returns a list of dicts with keys: timestamp, equity, peak, drawdown.
    Timestamps are assumed to be sequential (index-based).
    """
    if not equity_curve:
        return []

    peak = equity_curve[0]
    series: list[dict[str, Any]] = []

    for i, val in enumerate(equity_curve):
        if val > peak:
            peak = val
        dd = (peak - val) / peak if peak > 0 else 0.0
        series.append({
            "index": i,
            "equity": val,
            "peak": peak,
            "drawdown": dd,
        })

    return series
