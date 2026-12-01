"""Simulated order representations for the backtesting engine.

``Order`` and its variants are pure data carriers; they contain no logic
for sending exchange orders, collecting credentials, or performing any
action beyond what the ``ExecutionSimulator`` defines.  The order system
is entirely internal and is explicitly incapable of interacting with any
exchange API.

Security boundaries
-------------------
- No wallet connection.
- No private keys.
- No signing.
- No exchange order submission — the ``ExecutionSimulator`` deliberately
  does not call any external API.
- No credential collection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from backtesting.events import SignalEvent


class OrderSide(Enum):
    """Side of an order: buy (long) or sell (short)."""
    BUY = "buy"
    SELL = "sell"


class OrderType(Enum):
    """Types of orders supported by the simulated system."""

    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class TimeInForce(Enum):
    """Time-in-force specifications for order lifetime."""

    GTC = "GTC"   # Good 'til cancelled
    IOC = "IOC"   # Immediate or cancel
    FOK = "FOK"   # Fill or kill
    DAY = "DAY"   # Good for day


@dataclass(frozen=True)
class Order:
    """A simulated order representation.

    Attributes
    ----------
    symbol : str
        Target normalized symbol (e.g. "BTC").
    side : OrderSide
        Order side (buy/sell).
    order_type : OrderType
        Type of order (market, limit, etc.).
    quantity : float
        Order quantity (base asset amount).
    price : float | None
        Limit price; ``None`` for market orders.
    time_in_force : TimeInForce
        How long the order should remain active.
    order_id : str
        Unique identifier for this order.
    creation_timestamp_ms : int
        Epoch ms when the order was created.
    source_signal_timestamp_ms : int | None, optional
        If the order was generated from a signal, the signal's timestamp.
    """
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    price: float | None
    time_in_force: TimeInForce
    order_id: str
    creation_timestamp_ms: int
    source_signal_timestamp_ms: int | None = None

    def is_market(self) -> bool:
        """Return True if this is a market order."""
        return self.order_type == OrderType.MARKET

    def is_limit(self) -> bool:
        """Return True if this is a limit order."""
        return self.order_type == OrderType.LIMIT

    def would_fill_at(self, price: float, *, now_ms: int) -> bool:
        """Check whether a limit order would fill at the given price.

        This is a consultative method; the actual fill decision is made by
        the ``ExecutionSimulator`` and respects point-in-time constraints.

        Parameters
        ----------
        price : float
            The price at which the order would fill.
        now_ms : int
            Current simulation time, for validation.

        Returns
        -------
        bool
            ``True`` if a limit order at ``price`` would execute now.
        """
        if self.order_type != OrderType.LIMIT:
            return False
        limit_px = self.price or 0.0
        if self.side == OrderSide.BUY:
            # Buy limit fills when market price <= limit price
            return price <= limit_px
        else:
            # Sell limit fills when market price >= limit price
            return price >= limit_px


@dataclass(frozen=True)
class OrderBatch:
    """A batch of orders created at the same time (e.g. from a signal).

    Attributes
    ----------
    orders : list[Order]
        The individual orders in the batch.
    batch_timestamp_ms : int
        Epoch ms when the batch was created.
    source_signal_timestamp_ms : int | None
        The signal timestamp that generated this batch, if any.
    """
    orders: list[Order] = field(default_factory=list)
    batch_timestamp_ms: int = 0
    source_signal_timestamp_ms: int | None = None


# ---------------------------------------------------------------------------
# Helper: create an Order from a SignalEvent + execution assumptions
# ---------------------------------------------------------------------------

def order_from_signal(
    signal: SignalEvent,
    *,
    order_type: OrderType = OrderType.MARKET,
    quantity: float | None = None,
    price: float | None = None,
    time_in_force: TimeInForce = TimeInForce.GTC,
) -> Order:
    """Create an ``Order`` from a ``SignalEvent`` under execution assumptions.

    This is a convenience constructor; it does NOT submit any order to any
    exchange.  The returned ``Order`` is immediately consumed by the
    ``ExecutionSimulator``.

    Parameters
    ----------
    signal : SignalEvent
        The hypothetical signal that generated the desire to trade.
    order_type : OrderType, optional
        Order type.  Defaults to ``Market``, which is the default for
        signal-driven backtesting.
    quantity : float | None, optional
        Order quantity.  If ``None``, a default of 1.0 of the base asset is
        used.
    price : float | None, optional
        Limit price.  ``None`` for market orders.
    time_in_force : TimeInForce, optional
        Time-in-force policy.  Defaults to ``GTC``.

    Returns
    -------
    Order
        A new order representation, ready for execution simulation.
    """
    import uuid as _uuid
    order_id = str(_uuid.uuid4())

    if quantity is None:
        # Default: 1.0 of the base asset; signal-driven strategies would
        # normally specify a position size.  Using 1.0 keeps the simulation
        # deterministic without requiring strategy-specific logic here.
        quantity = 1.0

    return Order(
        symbol=signal.symbol,
        side=OrderSide.BUY if signal.direction == "long" else OrderSide.SELL,
        order_type=order_type,
        quantity=quantity,
        price=price,
        time_in_force=time_in_force,
        order_id=order_id,
        creation_timestamp_ms=signal.timestamp_ms,
        source_signal_timestamp_ms=signal.timestamp_ms,
    )
