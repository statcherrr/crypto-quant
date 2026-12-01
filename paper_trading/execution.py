"""Paper trading simulated execution.

Models simulated order fills with fees, slippage, and rejection logic.
No real exchange interaction.

Security: No wallet, keys, signing, or order submission.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from backtesting.slippage import SlippageModel


@dataclass
class SimulatedOrder:
    """A simulated order in paper trading."""
    order_id: str
    session_id: str
    symbol: str
    side: str  # buy or sell
    order_type: str  # market or limit
    quantity: float
    price: float | None
    status: str  # pending, filled, rejected
    creation_timestamp_ms: int
    fill_timestamp_ms: int | None = None
    fill_price: float | None = None
    rejection_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "session_id": self.session_id,
            "symbol": self.symbol,
            "side": self.side,
            "order_type": self.order_type,
            "quantity": self.quantity,
            "price": self.price,
            "status": self.status,
            "creation_timestamp_ms": self.creation_timestamp_ms,
            "fill_timestamp_ms": self.fill_timestamp_ms,
            "fill_price": self.fill_price,
            "rejection_reason": self.rejection_reason,
        }


@dataclass
class SimulatedFill:
    """A simulated fill record."""
    fill_id: str
    order_id: str
    session_id: str
    symbol: str
    side: str
    quantity: float
    fill_price: float
    commission: float
    slippage: float
    fill_timestamp_ms: int
    fill_reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "fill_id": self.fill_id,
            "order_id": self.order_id,
            "session_id": self.session_id,
            "symbol": self.symbol,
            "side": self.side,
            "quantity": self.quantity,
            "fill_price": self.fill_price,
            "commission": self.commission,
            "slippage": self.slippage,
            "fill_timestamp_ms": self.fill_timestamp_ms,
            "fill_reason": self.fill_reason,
        }


class PaperTradingExecution:
    """Simulated execution engine for paper trading.

    Handles order creation, fill simulation, fee/slippage application,
    and rejection logic. No exchange interaction.
    """

    def __init__(
        self,
        session_id: str,
        slippage_bps: float = 10.0,
        maker_fee_bps: float = 2.0,
        taker_fee_bps: float = 5.0,
        flat_fee_per_order: float = 0.0,
    ) -> None:
        self.session_id = session_id
        self.slippage_bps = slippage_bps
        self.maker_fee_bps = maker_fee_bps
        self.taker_fee_bps = taker_fee_bps
        self.flat_fee_per_order = flat_fee_per_order
        self.slippage_model = SlippageModel(basis_points=int(slippage_bps))
        self._orders: list[SimulatedOrder] = []
        self._fills: list[SimulatedFill] = []
        self._rejected_count: int = 0
        self._filled_count: int = 0

    def new_simulated_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "market",
        price: float | None = None,
        creation_timestamp_ms: int = 0,
    ) -> SimulatedOrder:
        """Create a simulated order."""
        order = SimulatedOrder(
            order_id=str(uuid.uuid4()),
            session_id=self.session_id,
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            status="pending",
            creation_timestamp_ms=creation_timestamp_ms,
        )
        self._orders.append(order)
        return order

    def simulate_fill(
        self,
        order: SimulatedOrder,
        reference_price: float,
        fill_timestamp_ms: int | None = None,
    ) -> SimulatedFill | None:
        """Simulate filling an order.

        Returns a SimulatedFill if filled, None if rejected.
        """
        # Validate quantity
        if order.quantity <= 0:
            order.status = "rejected"
            order.rejection_reason = "invalid_quantity"
            self._rejected_count += 1
            return None

        # Validate reference price
        if reference_price <= 0:
            order.status = "rejected"
            order.rejection_reason = "invalid_price"
            self._rejected_count += 1
            return None

        # Determine fill price
        if order.order_type == "market":
            fill_px = self.slippage_model.apply_slip(
                reference_price, order.side, order.quantity
            )
        else:
            # Limit order: fill at limit price if reasonable
            if order.price is None or order.price <= 0:
                order.status = "rejected"
                order.rejection_reason = "invalid_price"
                self._rejected_count += 1
                return None
            fill_px = order.price

        # Compute commission (taker for market, maker for limit)
        if order.order_type == "market":
            fee_rate = self.taker_fee_bps / 10000.0
        else:
            fee_rate = self.maker_fee_bps / 10000.0
        commission = fill_px * order.quantity * fee_rate + self.flat_fee_per_order

        # Compute slippage amount
        slippage_amount = abs(fill_px - reference_price) * order.quantity

        # Determine fill timestamp
        if fill_timestamp_ms is None:
            fill_timestamp_ms = order.creation_timestamp_ms + 3_600_000  # next bar

        # Create fill
        fill = SimulatedFill(
            fill_id=str(uuid.uuid4()),
            order_id=order.order_id,
            session_id=self.session_id,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            fill_price=fill_px,
            commission=commission,
            slippage=slippage_amount,
            fill_timestamp_ms=fill_timestamp_ms,
            fill_reason="next_bar_open" if order.order_type == "market" else "limit_order",
        )

        # Update order
        order.status = "filled"
        order.fill_timestamp_ms = fill_timestamp_ms
        order.fill_price = fill_px

        self._fills.append(fill)
        self._filled_count += 1
        return fill

    def reject_order(self, order: SimulatedOrder, reason: str) -> None:
        """Reject an order with a reason."""
        order.status = "rejected"
        order.rejection_reason = reason
        self._rejected_count += 1

    def get_orders(self) -> list[SimulatedOrder]:
        return list(self._orders)

    def get_fills(self) -> list[SimulatedFill]:
        return list(self._fills)

    def get_rejected_count(self) -> int:
        return self._rejected_count

    def get_filled_count(self) -> int:
        return self._filled_count

    def get_order_count(self) -> int:
        return len(self._orders)

    def get_fill_count(self) -> int:
        return len(self._fills)
