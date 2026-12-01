"""Paper trading portfolio accounting.

Simulated portfolio with cash, equity, positions, realized/unrealized P&L.
No real exchange interaction.

Security: No wallet, keys, signing, or order submission.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class PaperPosition:
    """A simulated position in a single symbol."""
    symbol: str
    side: str  # long or short
    quantity: float
    entry_price: float
    entry_timestamp_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "quantity": self.quantity,
            "entry_price": self.entry_price,
            "entry_timestamp_ms": self.entry_timestamp_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperPosition:
        return cls(
            symbol=data["symbol"],
            side=data["side"],
            quantity=data["quantity"],
            entry_price=data["entry_price"],
            entry_timestamp_ms=data["entry_timestamp_ms"],
        )


class PaperTradingPortfolio:
    """Simulated portfolio accounting for paper trading.

    Tracks cash, equity, positions, realized/unrealized P&L.
    """

    def __init__(self, initial_capital: float = 10_000.0) -> None:
        self.initial_capital = float(initial_capital)
        self.cash: float = self.initial_capital
        self.equity: float = self.initial_capital
        self.realized_pnl: float = 0.0
        self.unrealized_pnl: float = 0.0
        self._positions: dict[str, PaperPosition] = {}
        self._trade_ledger: list[dict[str, Any]] = []

    # -- position accessors --

    def has_position(self, symbol: str) -> bool:
        return symbol in self._positions

    def get_position(self, symbol: str) -> PaperPosition | None:
        return self._positions.get(symbol)

    def all_positions(self) -> dict[str, PaperPosition]:
        return dict(self._positions)

    def position_count(self) -> int:
        return len(self._positions)

    # -- equity calculations --

    def update_unrealized_pnl(self, mark_prices: dict[str, float]) -> None:
        """Update unrealized P&L based on current mark prices."""
        total_unrealized = 0.0
        for symbol, pos in self._positions.items():
            mark = mark_prices.get(symbol)
            if mark is None:
                continue
            if pos.side == "long":
                pnl = (mark - pos.entry_price) * pos.quantity
            else:
                pnl = (pos.entry_price - mark) * pos.quantity
            total_unrealized += pnl
        self.unrealized_pnl = total_unrealized
        self.equity = self.cash + self.unrealized_pnl

    def update_equity(self) -> None:
        """Recalculate equity from cash + unrealized P&L."""
        self.equity = self.cash + self.unrealized_pnl

    # -- trade execution --

    def on_fill(
        self,
        symbol: str,
        side: str,
        quantity: float,
        fill_price: float,
        commission: float = 0.0,
        timestamp_ms: int = 0,
    ) -> dict[str, Any]:
        """Process a simulated fill and update portfolio state.

        Returns a trade record dict.
        """
        trade_side = "long" if side == "buy" else "short"
        existing = self._positions.get(symbol)

        if existing is None:
            # Open new position
            self._positions[symbol] = PaperPosition(
                symbol=symbol,
                side=trade_side,
                quantity=quantity,
                entry_price=fill_price,
                entry_timestamp_ms=timestamp_ms,
            )
            # Cash decreases by cost of position + commission
            if trade_side == "long":
                self.cash -= fill_price * quantity + commission
            else:
                self.cash -= commission  # short: receive proceeds
                self.cash += fill_price * quantity
            self.equity = self.cash + self.unrealized_pnl

            trade_record = {
                "symbol": symbol,
                "side": trade_side,
                "quantity": quantity,
                "entry_price": fill_price,
                "fill_price": fill_price,
                "pnl": 0.0,
                "commission": commission,
                "timestamp_ms": timestamp_ms,
            }
            self._trade_ledger.append(trade_record)
            return trade_record

        elif existing.side == trade_side:
            # Add to existing position (averaging)
            new_qty = existing.quantity + quantity
            new_entry = (
                (existing.entry_price * existing.quantity + fill_price * quantity) / new_qty
                if new_qty > 0 else fill_price
            )
            existing.quantity = new_qty
            existing.entry_price = new_entry
            if trade_side == "long":
                self.cash -= fill_price * quantity + commission
            else:
                self.cash += fill_price * quantity
                self.cash -= commission
            self.equity = self.cash + self.unrealized_pnl

            trade_record = {
                "symbol": symbol,
                "side": trade_side,
                "quantity": quantity,
                "entry_price": existing.entry_price,
                "fill_price": fill_price,
                "pnl": 0.0,
                "commission": commission,
                "timestamp_ms": timestamp_ms,
            }
            self._trade_ledger.append(trade_record)
            return trade_record

        else:
            # Opposite side: close or reverse
            if quantity >= existing.quantity:
                # Full or over-close
                if existing.side == "long":
                    pnl = (fill_price - existing.entry_price) * existing.quantity
                else:
                    pnl = (existing.entry_price - fill_price) * existing.quantity

                self.realized_pnl += pnl
                if existing.side == "long":
                    self.cash += fill_price * existing.quantity
                else:
                    self.cash -= fill_price * existing.quantity
                self.cash -= commission

                excess = quantity - existing.quantity
                if excess > 0:
                    # Reverse position
                    new_side = "short" if existing.side == "long" else "long"
                    self._positions[symbol] = PaperPosition(
                        symbol=symbol,
                        side=new_side,
                        quantity=excess,
                        entry_price=fill_price,
                        entry_timestamp_ms=timestamp_ms,
                    )
                    if new_side == "long":
                        self.cash -= fill_price * excess
                    else:
                        self.cash += fill_price * excess
                else:
                    # Flat
                    del self._positions[symbol]

                self.equity = self.cash + self.unrealized_pnl

                trade_record = {
                    "symbol": symbol,
                    "side": "close",
                    "quantity": existing.quantity,
                    "entry_price": existing.entry_price,
                    "fill_price": fill_price,
                    "pnl": pnl,
                    "commission": commission,
                    "timestamp_ms": timestamp_ms,
                }
                self._trade_ledger.append(trade_record)
                return trade_record
            else:
                # Partial close
                if existing.side == "long":
                    pnl = (fill_price - existing.entry_price) * quantity
                else:
                    pnl = (existing.entry_price - fill_price) * quantity

                self.realized_pnl += pnl
                if existing.side == "long":
                    self.cash += fill_price * quantity
                else:
                    self.cash -= fill_price * quantity
                self.cash -= commission

                existing.quantity -= quantity
                if existing.quantity <= 0:
                    del self._positions[symbol]

                self.equity = self.cash + self.unrealized_pnl

                trade_record = {
                    "symbol": symbol,
                    "side": "partial_close",
                    "quantity": quantity,
                    "entry_price": existing.entry_price,
                    "fill_price": fill_price,
                    "pnl": pnl,
                    "commission": commission,
                    "timestamp_ms": timestamp_ms,
                }
                self._trade_ledger.append(trade_record)
                return trade_record

    # -- portfolio snapshot --

    def snapshot(self, timestamp_ms: int) -> dict[str, Any]:
        """Create a portfolio snapshot."""
        return {
            "timestamp_ms": timestamp_ms,
            "equity": self.equity,
            "cash": self.cash,
            "realized_pnl": self.realized_pnl,
            "unrealized_pnl": self.unrealized_pnl,
            "position_count": len(self._positions),
            "positions": {s: p.to_dict() for s, p in self._positions.items()},
        }

    def trade_ledger(self) -> list[dict[str, Any]]:
        return list(self._trade_ledger)

    def reset(self) -> None:
        """Reset portfolio to initial state."""
        self.cash = self.initial_capital
        self.equity = self.initial_capital
        self.realized_pnl = 0.0
        self.unrealized_pnl = 0.0
        self._positions.clear()
        self._trade_ledger.clear()

    # -- serialization --

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_capital": self.initial_capital,
            "cash": self.cash,
            "equity": self.equity,
            "realized_pnl": self.realized_pnl,
            "unrealized_pnl": self.unrealized_pnl,
            "positions": {s: p.to_dict() for s, p in self._positions.items()},
            "trade_ledger": self._trade_ledger,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperTradingPortfolio:
        portfolio = cls(initial_capital=data.get("initial_capital", 10_000.0))
        portfolio.cash = data.get("cash", portfolio.initial_capital)
        portfolio.equity = data.get("equity", portfolio.initial_capital)
        portfolio.realized_pnl = data.get("realized_pnl", 0.0)
        portfolio.unrealized_pnl = data.get("unrealized_pnl", 0.0)
        for sym, pos_data in data.get("positions", {}).items():
            portfolio._positions[sym] = PaperPosition.from_dict(pos_data)
        portfolio._trade_ledger = data.get("trade_ledger", [])
        return portfolio
