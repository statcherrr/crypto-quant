"""Virtual position accounting for the backtesting engine.

``PositionManager`` tracks per-symbol long/short positions, computes
unrealized P&L, handles partial closes, full closes, and position reversals.
All operations are deterministic and point-in-time aware: entry prices and
quantities are recorded at the time of the opening fill, and subsequent
edits respect the simulation's chronological ordering.

Security boundaries
-------------------
- No exchange order submission.
- No credential involvement.
- Position accounting is entirely internal; the manager only records what
  has already been simulated by the execution engine.
"""

from __future__ import annotations

import logging
from typing import Any

from backtesting.data_adapter import FeatureEngineAdapter
from backtesting.events import FillEvent
from backtesting.portfolio import Portfolio

logger = logging.getLogger(__name__)


class PositionManager:
    """Manages virtual position state for a single symbol at a time.

    A backtest typically has one position per symbol (long or short), though
    the manager can handle reversal scenarios where a position direction
    flips.

    The manager does not decide when to enter or exit positions; it merely
    records the state changes produced by the ``ExecutionSimulator`` and
    ``Portfolio``.

    Parameters
    ----------
    portfolio : Portfolio
        The portfolio instance that owns this position manager.
    feature_adapter : FeatureEngineAdapter or None
        Adapter for point-in-time feature computation, if available.
    """

    def __init__(
        self,
        portfolio: Portfolio,
        feature_adapter: FeatureEngineAdapter | None = None,
    ) -> None:
        self.portfolio = portfolio
        self._positions: dict[str, dict[str, Any]] = {}  # symbol -> position dict
        self._trade_ledger: list[dict[str, Any]] = []
        self.feature_adapter = feature_adapter

    # ------------------------------------------------------------------
    # Position accessors
    # ------------------------------------------------------------------

    def has_position(self, symbol: str) -> bool:
        """Return True if the manager currently holds a position in ``symbol``."""
        return symbol in self._positions and self._positions[symbol] is not None

    def current_position(self, symbol: str = "") -> dict[str, Any] | None:
        """Return the position dict for ``symbol``, or ``None`` if flat."""
        if symbol and symbol in self._positions:
            return self._positions[symbol]
        # Return the first (and typically only) active position
        for _sym, pos in self._positions.items():
            if pos is not None:
                return pos
        return None

    def position_side(self, symbol: str) -> str | None:
        """Return ``"long"``, ``"short"``, or ``None`` if no position."""
        pos = self._positions.get(symbol)
        if pos is None:
            return None
        return pos.get("side")

    # ------------------------------------------------------------------
    # Fill handling — the core state-transition logic
    # ------------------------------------------------------------------

    def on_fill(self, fill: FillEvent) -> None:
        """Process a ``FillEvent`` and update position state accordingly.

        This is the main entry point: every simulated order fill passes
        through this method.  The logic handles:
        - Opening a new position (long or short)
        - Adding to an existing same-side position (averaging)
        - Closing an opposite-side position (partial or full)
        - Reversing a position (flat then opposite)

        Parameters
        ----------
        fill : FillEvent
            The simulated fill event produced by the execution engine.
        """
        symbol = fill.symbol
        qty = fill.quantity
        side = fill.side  # "buy" or "sell"
        fill_px = fill.fill_px

        # Determine the "trade side" from the fill: buy -> long, sell -> short
        trade_side = "long" if side == "buy" else "short"

        # Get existing position for this symbol
        existing = self._positions.get(symbol)

        if existing is None:
            # No existing position: open a new one
            self._positions[symbol] = {
                "symbol": symbol,
                "side": trade_side,
                "quantity": qty,
                "entry_price": fill_px,
                "entry_timestamp_ms": fill.timestamp_ms,
            }
            # Record in trade ledger
            self._trade_ledger.append({
                "symbol": symbol,
                "side": trade_side,
                "quantity": qty,
                "entry_price": fill_px,
                "entry_timestamp_ms": fill.timestamp_ms,
                "fill_price": fill_px,
                "fill_reason": "next_bar_open",  # set by execution
                "timestamp": fill.timestamp_ms,
            })
            logger.debug(
                "Opened new %s position in %s: qty=%s entry=%.4f",
                trade_side, symbol, qty, fill_px,
            )
        else:
            existing_side = existing["side"]
            existing_qty = existing["quantity"]
            existing_entry = existing["entry_price"]

            if existing_side == trade_side:
                # Same side: averaging into the position
                new_qty = existing_qty + qty
                if new_qty > 0:
                    # Weighted average entry price
                    new_entry_px = (
                        (existing_entry * existing_qty) + (fill_px * qty)
                    ) / new_qty
                else:
                    new_entry_px = fill_px

                self._positions[symbol] = {
                    "symbol": symbol,
                    "side": trade_side,
                    "quantity": new_qty,
                    "entry_price": new_entry_px,
                    "entry_timestamp_ms": existing.get("entry_timestamp_ms", fill.timestamp_ms),
                }

                # Record in trade ledger
                self._trade_ledger.append({
                    "symbol": symbol,
                    "side": trade_side,
                    "quantity": qty,
                    "entry_price": existing_entry,
                    "entry_timestamp_ms": existing.get("entry_timestamp_ms", fill.timestamp_ms),
                    "fill_price": fill_px,
                    "fill_reason": "add_to_position",
                    "timestamp": fill.timestamp_ms,
                })
                logger.debug(
                    "Added to existing %s position in %s: "
                    "old_qty=%s new_qty=%s new_entry=%.4f",
                    trade_side, symbol, existing_qty, new_qty, new_entry_px,
                )
            else:
                # Opposite side: closing or reversing
                if qty >= existing_qty:
                    # Full or over-close: realize P&L on the closed portion
                    # P&L = (mark - entry) * closed_qty, sign depends on side
                    if existing_side == "long":
                        pnl_realized = (fill_px - existing_entry) * existing_qty
                    else:  # short
                        pnl_realized = (existing_entry - fill_px) * existing_qty

                    self._trade_ledger.append({
                        "symbol": symbol,
                        "side": "close" if existing_side == "long" else "reverse",
                        "quantity": existing_qty,
                        "entry_price": existing_entry,
                        "fill_price": fill_px,
                        "pnl": pnl_realized,
                        "timestamp": fill.timestamp_ms,
                    })

                    if qty > existing_qty:
                        # Net reversal: new position is opposite, same magnitude as excess
                        new_side = "short" if existing_side == "long" else "long"
                        new_qty = qty - existing_qty
                        self._positions[symbol] = {
                            "symbol": symbol,
                            "side": new_side,
                            "quantity": new_qty,
                            "entry_price": fill_px,
                            "entry_timestamp_ms": fill.timestamp_ms,
                        }
                        # Record reversal in ledger
                        self._trade_ledger.append({
                            "symbol": symbol,
                            "side": "reverse",
                            "quantity": existing_qty,
                            "entry_price": existing_entry,
                            "fill_price": fill_px,
                            "pnl": pnl_realized,
                            "timestamp": fill.timestamp_ms,
                        })
                        logger.debug(
                            "Reversed position in %s: "
                            "closed %s qty=%s at %.4f, new %s qty=%s at %.4f",
                            symbol, existing_side, existing_qty, existing_entry,
                            new_side, new_qty, fill_px,
                        )
                    else:
                        # Fully flat
                        self._positions[symbol] = None
                        # Record in ledger
                        self._trade_ledger.append({
                            "symbol": symbol,
                            "side": "close",
                            "quantity": existing_qty,
                            "entry_price": existing_entry,
                            "fill_price": fill_px,
                            "pnl": pnl_realized,
                            "timestamp": fill.timestamp_ms,
                        })
                        logger.debug(
                            "Closed position in %s: full close at %.4f, P&L=%.4f",
                            symbol, fill_px, pnl_realized,
                        )
                else:
                    # Partial close: realize P&L on the closed portion only
                    if existing_side == "long":
                        pnl_realized = (fill_px - existing_entry) * qty
                    else:  # short
                        pnl_realized = (existing_entry - fill_px) * qty

                    # Update position quantity
                    new_qty = existing_qty - qty
                    if new_qty > 0:
                        # Keep same side, reduce quantity
                        self._positions[symbol] = {
                            "symbol": symbol,
                            "side": existing_side,
                            "quantity": new_qty,
                            "entry_price": existing_entry,
                            "entry_timestamp_ms": existing.get("entry_timestamp_ms", fill.timestamp_ms),
                        }
                    else:
                        # Flat (should not happen since qty < existing_qty, but handle)
                        self._positions[symbol] = None

                    # Record partial close in ledger
                    self._trade_ledger.append({
                        "symbol": symbol,
                        "side": "partial_close",
                        "quantity": qty,
                        "entry_price": existing_entry,
                        "fill_price": fill_px,
                        "pnl": pnl_realized,
                        "timestamp": fill.timestamp_ms,
                    })
                    logger.debug(
                        "Partial close of %s position in %s: "
                        "closed qty=%s P&L=%.4f remaining_qty=%s",
                        existing_side, symbol, qty, pnl_realized, new_qty,
                    )

        # Ensure position is never negative quantity
        if symbol in self._positions and self._positions[symbol] is not None:
            if self._positions[symbol]["quantity"] <= 0:
                self._positions[symbol] = None

    # ------------------------------------------------------------------
    # Trade ledger access
    # ------------------------------------------------------------------

    def trade_ledger(self) -> list[dict[str, Any]]:
        """Return a copy of the complete trade ledger."""
        return self._trade_ledger.copy()

    # ------------------------------------------------------------------
    # State introspection
    # ------------------------------------------------------------------

    def state_snapshot(self) -> dict[str, Any]:
        """Return a serializable snapshot of all current positions."""
        return {
            sym: pos for sym, pos in self._positions.items() if pos is not None
        }
