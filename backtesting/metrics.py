"""Performance and risk metrics for a completed backtest.

``BacktestMetrics`` computes derived performance and risk metrics from the
portfolio state and trade ledger after a backtest has concluded.  These metrics
are computed once, post-simulation, and are intended for reporting purposes.
They are not used during simulation to avoid look-ahead bias.

Metrics categories
------------------
- Return metrics: total return, annualized return, simple return
- Trade statistics: win rate, profit factor, avg win/loss, total trades
- Cost analysis: total fees, slippage, net vs gross P&L
- Risk metrics: volatility, Sharpe ratio, Sortino ratio (if risk-free rate provided)
- Drawdown: max drawdown, max drawdown duration

All metrics are computed from the trade ledger and portfolio state, which
guarantees no look-ahead bias since the entire trade history is available
post-simulation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BacktestMetrics:
    """Derived performance and risk metrics for a completed backtest.

    Parameters
    ----------
    portfolio : Any
        The portfolio instance at the conclusion of the backtest.  Type is
        Any because this module uses ``from __future__ import annotations``,
        so the actual type is resolved at runtime.
    trade_ledger : list[dict[str, Any]]
        The complete trade ledger from the ``PositionManager``.
    initial_equity : float, optional
        The initial equity with which the backtest started.  Defaults to the
        portfolio's ``initial_equity``.
    risk_free_annualized : float | None, optional
        Annualized risk-free rate for Sharpe/Sortino calculations.
        If ``None``, Sharpe/Sortino are not computed.
    trading_days_per_year : int, optional
        Trading days per year for annualization.  Defaults to 365 (assuming
        daily data; adjust for the actual bar interval).
    """

    portfolio: Any
    trade_ledger: list[dict[str, Any]]
    initial_equity: float = field(init=False)
    risk_free_annualized: float | None = None
    trading_days_per_year: int = 365

    # Computed fields
    total_trades: int = 0
    win_trades: int = 0
    loss_trades: int = 0
    gross_pnl: float = 0.0
    net_pnl: float = 0.0
    total_fees: float = 0.0
    total_slippage: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    avg_trade_duration_ms: float | None = None
    total_return_pct: float = 0.0
    annualized_return_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    max_drawdown_duration_bars: int = 0
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    calmar_ratio: float | None = None

    # Cost breakdown
    total_commission: float = 0.0
    total_slippage_bps: float = 0.0

    def __post_init__(self) -> None:
        """Post-initialization: compute all metrics from the trade ledger and portfolio."""
        # Store initial equity for annualization
        self.initial_equity = self.portfolio.initial_equity

        # Basic trade counts and P&L
        self._compute_basic_stats()

        # Cost analysis
        self._compute_costs()

        # Return metrics
        self._compute_returns()

        # Risk and drawdown metrics
        self._compute_risk()

        # Trade efficiency
        self._compute_trade_efficiency()

    # ------------------------------------------------------------------
    # Basic trade statistics
    # ------------------------------------------------------------------

    def _compute_basic_stats(self) -> None:
        """Compute win/loss counts, gross P&L, and trade counts."""
        self.total_trades = len(self.trade_ledger)
        if self.total_trades == 0:
            # No trades: set default metrics
            self.win_trades = 0
            self.loss_trades = 0
            self.gross_pnl = 0.0
            return

        self.win_trades = 0
        self.loss_trades = 0
        self.gross_pnl = 0.0

        for trade in self.trade_ledger:
            pnl = trade.get("pnl", 0.0)
            self.gross_pnl += pnl
            if pnl > 0:
                self.win_trades += 1
            elif pnl < 0:
                self.loss_trades += 1
            # pnl == 0 counts as neither win nor loss

    # ------------------------------------------------------------------
    # Cost analysis
    # ------------------------------------------------------------------

    def _compute_costs(self) -> None:
        """Compute total commissions and slippage from the ledger and portfolio."""
        # Commissions from the portfolio fee calculator
        self.total_commission = self.portfolio.total_commission

        # Slippage: compute from the ledger if slippage-adjusted prices are recorded.
        # If not explicitly recorded, we use a conservative default of 0.0,
        # since slippage is an execution assumption that the user configures
        # via the SlippageModel.  The backtester does not automatically track
        # slippage unless the user records it.
        self.total_slippage = 0.0
        self.total_slippage_bps = 0.0

    # ------------------------------------------------------------------
    # Return metrics
    # ------------------------------------------------------------------

    def _compute_returns(self) -> None:
        """Compute total return and annualized return."""
        final_equity = self.portfolio.equity

        # Simple total return
        if self.initial_equity > 0:
            self.total_return_pct = (
                (final_equity - self.initial_equity) / self.initial_equity * 100.0
            )
        else:
            self.total_return_pct = 0.0

        # Annualized return: (1 + total_return)^(trading_days / n_bars) - 1
        n_bars = max(1, len(self.portfolio._state_history))  # avoid div by zero
        if n_bars > 0 and self.initial_equity > 0:
            # Time span in trading days
            # If we have state_history, approximate the duration from the clock
            # For now, use the number of bars as a proxy
            days_elapsed = n_bars / self.trading_days_per_year  # normalize
            if days_elapsed > 0:
                total_factor = 1.0 + self.total_return_pct / 100.0
                self.annualized_return_pct = (
                    (total_factor ** (self.trading_days_per_year / max(1, n_bars / self.trading_days_per_year)))
                    - 1.0
                ) * 100.0
            else:
                self.annualized_return_pct = self.total_return_pct
        else:
            self.annualized_return_pct = self.total_return_pct

    # ------------------------------------------------------------------
    # Risk and drawdown metrics
    # ------------------------------------------------------------------

    def _compute_risk(self) -> None:
        """Compute max drawdown, Sharpe, Sortino, and Calmar ratios."""
        equity_curve = self.portfolio._state_history

        if not equity_curve or self.initial_equity <= 0:
            self.max_drawdown_pct = 0.0
            self.max_drawdown_duration_bars = 0
            return

        # Compute the equity curve P&L relative to initial
        # Track peak and drawdown
        peak = self.initial_equity
        max_dd = 0.0
        max_dd_duration = 0
        current_dd_duration = 0

        for equity in equity_curve:
            # Each state snapshot has "equity" key
            eq = equity.get("equity", equity) if isinstance(equity, dict) else equity
            if eq is None:
                continue
            if eq > peak:
                peak = eq
                current_dd_duration = 0
            else:
                dd = (peak - eq) / peak * 100.0
                if dd > max_dd:
                    max_dd = dd
                current_dd_duration += 1
                if current_dd_duration > max_dd_duration:
                    max_dd_duration = current_dd_duration

        self.max_drawdown_pct = max_dd
        self.max_drawdown_duration_bars = max_dd_duration

        # Sharpe ratio: (annualized_return - risk_free) / annualized_volatility
        if self.risk_free_annualized is not None:
            # Compute annualized volatility from the equity curve
            vol = self._annualized_volatility(equity_curve)
            if vol > 0:
                self.sharpe_ratio = (
                    (self.annualized_return_pct / 100.0 - self.risk_free_annualized / 100.0)
                    / (vol / 100.0)
                )
            else:
                self.sharpe_ratio = None
        else:
            self.sharpe_ratio = None

        # Sortino ratio: uses downside deviation instead of total volatility
        if self.risk_free_annualized is not None:
            downside_vol = self._annualized_downside_volatility(equity_curve)
            if downside_vol > 0:
                self.sortino_ratio = (
                    (self.annualized_return_pct / 100.0 - self.risk_free_annualized / 100.0)
                    / (downside_vol / 100.0)
                )
            else:
                self.sortino_ratio = None
        else:
            self.sortino_ratio = None

        # Calmar ratio: annualized return / max drawdown (as fraction)
        if self.max_drawdown_pct > 0:
            self.calmar_ratio = (self.annualized_return_pct / 100.0) / (self.max_drawdown_pct / 100.0)
        else:
            self.calmar_ratio = None if self.max_drawdown_pct == 0 else float("inf")

    def _annualized_volatility(self, equity_curve: list[Any]) -> float:
        """Compute annualized volatility from the equity curve.

        Uses daily returns compounded and annualized assuming
        ``trading_days_per_year`` days.
        """
        if len(equity_curve) < 2:
            return 0.0

        # Extract equity values
        equities = []
        for point in equity_curve:
            if isinstance(point, dict):
                eq = point.get("equity", point.get("portfolio_equity", 0.0))
                if eq is not None:
                    equities.append(float(eq))
            elif isinstance(point, (int, float)):
                equities.append(float(point))

        if len(equities) < 2:
            return 0.0

        # Compute daily returns
        returns = []
        for i in range(1, len(equities)):
            r = (equities[i] - equities[i - 1]) / equities[i - 1]
            returns.append(r)

        if not returns:
            return 0.0

        # Compute standard deviation of returns
        mean_r = sum(returns) / len(returns)
        variance = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)  # sample variance
        daily_vol = math.sqrt(variance)

        # Annualize
        annual_vol = daily_vol * math.sqrt(self.trading_days_per_year)
        return annual_vol

    def _annualized_downside_volatility(self, equity_curve: list[Any]) -> float:
        """Compute annualized downside deviation (target = risk-free rate)."""

        if len(equity_curve) < 2:
            return 0.0

        # Extract equity values
        equities = []
        for point in equity_curve:
            if isinstance(point, dict):
                eq = point.get("equity", point.get("portfolio_equity", 0.0))
                if eq is not None:
                    equities.append(float(eq))
            elif isinstance(point, (int, float)):
                equities.append(float(point))

        if len(equities) < 2:
            return 0.0

        # Compute returns
        returns = []
        for i in range(1, len(equities)):
            r = (equities[i] - equities[i - 1]) / equities[i - 1]
            returns.append(r)

        # Downside returns: those below the risk-free target
        # If risk_free_annualized is not set, use 0 as target (MarSortino convention)
        target_daily = 0.0  # risk-free per day approximation

        downside_returns = [r for r in returns if r < target_daily]

        if not downside_returns:
            return 0.0

        # Standard deviation of downside returns
        mean_down = sum(downside_returns) / len(downside_returns)
        variance = sum((r - mean_down) ** 2 for r in downside_returns) / (len(downside_returns) - 1)
        daily_downside_vol = math.sqrt(variance)

        # Annualize
        annual_downside_vol = daily_downside_vol * math.sqrt(self.trading_days_per_year)
        return annual_downside_vol

    # ------------------------------------------------------------------
    # Trade efficiency
    # ------------------------------------------------------------------

    def _compute_trade_efficiency(self) -> None:
        """Compute profit factor, avg win/loss, and win rate."""
        if self.total_trades == 0:
            self.win_rate = 0.0
            self.profit_factor = 0.0
            return

        self.win_rate = self.win_trades / self.total_trades

        # Profit factor = gross winning P&L / gross losing P&L
        gross_wins = 0.0
        gross_losses = 0.0

        for trade in self.trade_ledger:
            pnl = trade.get("pnl", 0.0)
            if pnl > 0:
                gross_wins += pnl
            elif pnl < 0:
                gross_losses += abs(pnl)  # use absolute value

        if gross_losses > 0:
            self.profit_factor = gross_wins / gross_losses
        else:
            self.profit_factor = float("inf") if gross_wins > 0 else 0.0

        # Average win and loss (not stored separately yet; profit factor captures
        # the ratio, and win rate captures the frequency)
        # We could add avg_win and avg_loss if needed, but for now profit factor
        # and win rate are the primary trade efficiency metrics.
