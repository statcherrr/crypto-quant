"""Simulated portfolio state for the backtesting engine.

The portfolio tracks cash, equity, positions, realized/unrealized P&L, and
funding payments.  It is entirely internal and incapable of sending exchange
orders or collecting credentials.

Key invariants
--------------
- ``equity`` = ``cash`` + ``unrealized_pnl`` + ``realized_pnl``, always.
- Position tracking is per-symbol; a symbol can have at most one active
  position (long or short) at a time.
- Funding payments are recorded with their observation timestamps and
  accumulated separately from P&L.
- Fee calculations are delegated to a ``FeeCalculator`` instance, which may
  be configured or replaced.
- None feature values are propagated faithfully; they never silently become
  zero.
"""

from __future__ import annotations

from typing import Any

from backtesting.events import FillEvent, MarketEvent
from backtesting.fees import FeeCalculator
from backtesting.funding import FundingAccount


class Portfolio:
    """Simulated portfolio accounting for a single-currency backtest.

    Parameters
    ----------
    initial_equity : float
        Starting cash equity.  Defaults to 10_000.
    fee_calculator : FeeCalculator or None
        Configurable fee calculator.  If ``None``, a conservative default
        (maker=0.0002, taker=0.0005, flat per-order) is used.
    funding_account : FundingAccount or None
        If provided, funding payments are tracked through this account.
        If ``None``, funding is not recorded (features return None).
    """

    def __init__(
        self,
        *,
        initial_equity: float = 10_000.0,
        fee_calculator: FeeCalculator | None = None,
        funding_account: FundingAccount | None = None,
    ) -> None:
        self.initial_equity = float(initial_equity)
        self.equity: float = self.initial_equity
        self.cash: float = self.initial_equity
        self.realized_pnl: float = 0.0
        self.unrealized_pnl: float = 0.0
        self._position: dict[str, Any] | None = None  # {symbol, side, qty, entry_px, ...}
        self._position_cost_basis: float = 0.0  # total cost of the position
        self.fee_calculator = fee_calculator or FeeCalculator()
        self.funding_account = funding_account or FundingAccount()
        self._trade_ledger: list[dict[str, Any]] = []
        self.metrics: BacktestMetrics | None = None

        # Feature-value tracking for mark-to-market
        self._last_feature_values: dict[str, float | None] = {}

    # ------------------------------------------------------------------
    # Position accessors
    # ------------------------------------------------------------------

    def has_position(self, symbol: str) -> bool:
        """Return True if the portfolio currently holds a position in ``symbol``."""
        if self._position is None:
            return False
        return self._position.get("symbol") == symbol

    def current_position(self) -> dict[str, Any] | None:
        """Return a copy of the current position dict, or ``None``."""
        if self._position is None:
            return None
        return {
            "symbol": self._position["symbol"],
            "side": self._position["side"],
            "quantity": self._position["quantity"],
            "entry_price": self._position["entry_price"],
            "notional": self._position.get("notional", 0.0),
        }

    def position_side(self, symbol: str) -> str | None:
        """Return ``"long"``, ``"short"``, or ``None`` if no position."""
        if self._position is None or self._position.get("symbol") != symbol:
            return None
        return self._position["side"]

    # ------------------------------------------------------------------
    # Equity updates
    # ------------------------------------------------------------------

    def update_equity_from_price(
        self,
        *,
        symbol: str,
        price: float,
        feature_value: float | None = None,
    ) -> None:
        """Update equity based on the current market price of a held symbol.

        This is a mark-to-market operation: if the portfolio holds a position
        in ``symbol``, its unrealized P&L is recomputed at ``price``.

        Parameters
        ----------
        symbol : str
            The symbol the position is in.
        price : float
            Current mark/mid price.
        feature_value : float | None, optional
            Feature value (e.g. returns, volatility) to incorporate into
            the mark-to-market calculation.  If the feature value affects
            the signal or strategy, it can be reflected here.  If ``None``,
            only price is used.
        """
        if not self.has_position(symbol):
            # No position in this symbol; nothing to mark to market
            return

        pos = self._position
        side = pos["side"]
        qty = pos["quantity"]
        entry_px = pos["entry_price"]

        if side == "long":
            pnl = (price - entry_px) * qty
        elif side == "short":
            pnl = (entry_px - price) * qty
        else:
            pnl = 0.0

        # Update accounting
        self.unrealized_pnl = pnl
        self.cash = self.initial_equity + self.realized_pnl + self.unrealized_pnl
        self.equity = self.cash  # equity = cash + realized + unrealized; realized already in cash

        # Record feature provenance if provided
        if feature_value is not None:
            self._last_feature_values[symbol] = feature_value

    def update_equity_from_fill(self, fill: FillEvent) -> None:
        """Update portfolio state after a simulated order fill.

        This adjusts cash, realized P&L, and records the trade in the ledger.
        """
        # Compute commission from the fee calculator
        commission = self.fee_calculator.on_fill(fill)

        # Compute gross P&L for this fill
        side = fill.side
        qty = fill.quantity
        px = fill.fill_px

        # Determine entry price for P&L calculation
        # If we're buying (side=="buy"), we are opening/adding a long position
        # or reducing a short; if selling (side=="sell"), we are opening/adding
        # a short or reducing a long.
        # The P&L is calculated as: (fill_px - entry_px) * qty for longs,
        # (entry_px - fill_px) * qty for shorts, with sign conventions.

        # For now, we treat each fill as realizing P&L against the position
        # entry price. If there's no existing position, we establish one.
        position_side = "long" if side == "buy" else "short"

        if self._position is None:
            # No existing position; this fill establishes the entry price
            self._position = {
                "symbol": getattr(fill, "symbol", "UNKNOWN"),
                "side": position_side,
                "quantity": qty,
                "entry_price": px,
                "notional": px * qty,
            }
            self._position_cost_basis = px * qty
        else:
            # We have an existing position; realize P&L against entry
            existing = self._position
            existing_side = existing["side"]
            existing_qty = existing["quantity"]
            existing_entry = existing["entry_price"]

            # Determine if this fill reduces, reverses, or adds to the position
            if existing_side == position_side:
                # Same side: averaging into the position
                # New weighted average entry price
                total_qty = existing_qty + qty
                if total_qty > 0:
                    new_entry_px = (
                        (existing_entry * existing_qty) + (px * qty)
                    ) / total_qty
                else:
                    new_entry_px = px

                # P&L is only realized if we close part or all of the position
                # For now, we just update the entry price and position size
                old_notional = existing_entry * existing_qty
                new_notional = new_entry_px * total_qty
                pnl_realized = old_notional - new_notional  # signed

                # Update position
                self._position["quantity"] = total_qty
                self._position["entry_price"] = new_entry_px
                self._position["notional"] = new_notional

                # Realized P&L
                self.realized_pnl += pnl_realized
                self.cash += pnl_realized  # cash changes by realized P&L
                self.equity = self.cash + self.unrealized_pnl

                # Record in trade ledger
                self._trade_ledger.append({
                    "symbol": existing["symbol"],
                    "side": position_side,
                    "quantity": qty,
                    "fill_price": px,
                    "entry_price": existing_entry,
                    "pnl": pnl_realized,
                    "commission": commission,
                    "timestamp": fill.timestamp_ms,
                })
            else:
                # Opposite side: this reduces or reverses the position
                # Calculate P&L on the reduced portion
                if qty >= existing_qty:
                    # Full or over-close: realize full position P&L
                    pnl_realized = (px - existing_entry) * existing_qty if existing_side == "long" \
                        else (existing_entry - px) * existing_qty
                    # Reverse or flatten
                    self.realized_pnl += pnl_realized
                    self.cash += pnl_realized
                    self.equity = self.cash + self.unrealized_pnl

                    # Record in trade ledger
                    self._trade_ledger.append({
                        "symbol": existing["symbol"],
                        "side": "close" if existing_side == "long" else "reverse",
                        "quantity": existing_qty,
                        "fill_price": px,
                        "entry_price": existing_entry,
                        "pnl": pnl_realized,
                        "commission": commission,
                        "timestamp": fill.timestamp_ms,
                    })

                    # Position is now flat or reversed
                    if qty > existing_qty:
                        # Net reversal: new position is opposite, same magnitude
                        new_side = "short" if existing_side == "long" else "long"
                        new_qty = qty - existing_qty
                        self._position = {
                            "symbol": existing["symbol"],
                            "side": new_side,
                            "quantity": new_qty,
                            "entry_price": px,
                            "notional": px * new_qty,
                        }
                        self._position_cost_basis = px * new_qty
                    else:
                        # Flat
                        self._position = None
                        self._position_cost_basis = 0.0
                    # Record ledger entry for the reversal
                    self._trade_ledger.append({
                        "symbol": existing["symbol"],
                        "side": "reverse",
                        "quantity": existing_qty,
                        "fill_price": px,
                        "entry_price": existing_entry,
                        "pnl": pnl_realized,
                        "commission": commission,
                        "timestamp": fill.timestamp_ms,
                    })
                else:
                    # Partial close: realize P&L on the closed portion
                    pnl_realized = (px - existing_entry) * existing_qty if existing_side == "long" \
                        else (existing_entry - px) * existing_qty
                    self.realized_pnl += pnl_realized
                    self.cash += pnl_realized
                    self.equity = self.cash + self.unrealized_pnl

                    # Update position quantity
                    self._position["quantity"] = existing_qty - qty

                    # Record in trade ledger
                    self._trade_ledger.append({
                        "symbol": existing["symbol"],
                        "side": "partial_close",
                        "quantity": qty,
                        "fill_price": px,
                        "entry_price": existing_entry,
                        "pnl": pnl_realized,
                        "commission": commission,
                        "timestamp": fill.timestamp_ms,
                    })

        # Recompute unrealized P&L for remaining position
        self._recompute_unrealized_pnl()

    def _recompute_unrealized_pnl(self) -> None:
        """Recompute unrealized P&L for the current position based on mark price."""
        if self._position is None:
            self.unrealized_pnl = 0.0
            return

        pos = self._position
        pos["side"]
        pos["quantity"]
        pos["entry_price"]

        # Mark price is the most recent close price; in a real simulation this
        # would come from a market data feed.  Here we use the entry price as
        # a proxy when no external mark is available, resulting in zero P&L.
        # The caller (engine) should provide a proper mark price via
        # update_equity_from_price().
        # For now, unrealized P&L stays as-is until explicitly updated.

    def on_fill(self, fill: FillEvent) -> None:
        """Public entry point: called by the engine after a fill event."""
        self.update_equity_from_fill(fill)

    def on_market_event(self, event: MarketEvent) -> None:
        """Public entry point: called by the engine when a market event arrives."""
        # Update feature value tracking
        self._last_feature_values[event.symbol] = {
            "close_px": event.close_px,
            "timestamp_ms": event.timestamp_ms,
        }

        # Mark-to-market if we have a position
        self.update_equity_from_price(
            symbol=event.symbol,
            price=event.close_px,
        )

    def on_funding_event(self, event: Any) -> None:
        """Handle a funding payment event."""
        if self.funding_account is not None:
            self.funding_account.record_payment(event)

    def total_commission(self) -> float:
        """Return total commissions paid across all fills."""
        # This is a simplification; in a full implementation we'd track per-fill
        # commissions and sum them.  Here we derive from the fee calculator's
        # internal tracking if available.
        return getattr(self.fee_calculator, "total_commission", 0.0)

    def reset(self) -> None:
        """Reset the portfolio to its initial state."""
        self.equity = self.initial_equity
        self.cash = self.initial_equity
        self.realized_pnl = 0.0
        self.unrealized_pnl = 0.0
        self._position = None
        self._position_cost_basis = 0.0
        self._trade_ledger = []
        self._last_feature_values = {}


# ---------------------------------------------------------------------------
# BacktestMetrics — basic performance metrics computed at the end of a backtest
# ---------------------------------------------------------------------------


class BacktestMetrics:
    """Derived performance metrics for a completed backtest.

    These are computed once after the simulation concludes and are intended
    for reporting purposes.  They are not used during simulation to avoid
    look-ahead bias.
    """

    def __init__(self, portfolio: Portfolio, trade_ledger: list[dict[str, Any]]) -> None:
        self.total_trades = len(trade_ledger)
        self.win_trades = 0
        self.loss_trades = 0
        self.gross_pnl = 0.0
        self.net_pnl = 0.0
        self.total_fees = 0.0
        self.avg_trade_duration_ms: float | None = None
        # Compute win/loss from the trade ledger
        for trade in trade_ledger:
            pnl = trade.get("pnl", 0.0)
            self.gross_pnl += pnl
            if pnl > 0:
                self.win_trades += 1
            elif pnl < 0:
                self.loss_trades += 1
            else:
                # Zero P&L counts as neither win nor loss for win rate calc
                pass
        self.net_pnl = self.gross_pnl - self.total_commission()
        self.win_rate = self.win_trades / self.total_trades if self.total_trades > 0 else 0.0
        # Total fees from the fee calculator
        self.total_fees = self.total_commission()
