"""Typed historical market and simulation events.

Events are the fundamental units of the event-driven backtesting engine.
They are generated chronologically and processed by the simulation clock.
All events are immutable data carriers; none contain logic or side effects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class EventType(Enum):
    """Enum of event types the engine can process."""

    MARKET = "market"      # A market candle / snapshot at a given timestamp
    SIGNAL = "signal"      # A hypothetical long/short/flat signal
    ORDER = "order"        # A simulated order creation
    FILL = "fill"          # A simulated order fill
    FUNDING = "funding"    # A funding payment event
    LIQUIDATION = "liquidation"  # A liquidation event


@dataclass(frozen=True)
class Event:
    """Base event class.

    Attributes
    ----------
    event_type : EventType
        The kind of event.
    timestamp_ms : int
        Epoch milliseconds UTC when the event occurs.
    """
    event_type: EventType = EventType.MARKET
    timestamp_ms: int = 0


@dataclass(frozen=True)
class MarketEvent(Event):
    """A market candle or snapshot event at a given timestamp.

    Attributes
    ----------
    timestamp_ms : int
        Epoch ms when the candle/snapshot is observed.
    symbol : str
        Normalized symbol (e.g. "BTC").
    interval : str
        Bar interval (e.g. "1h", "4h", "1d").
    open_px : float
        Bar open price.
    high_px : float
        Bar high price.
    low_px : float
        Bar low price.
    close_px : float
        Bar close price.
    volume : float
        Bar traded volume.
    open_time_ms : int
        Epoch ms when this bar opened.
    """
    event_type: EventType = EventType.MARKET
    symbol: str = ""
    interval: str = ""
    open_px: float = 0.0
    high_px: float = 0.0
    low_px: float = 0.0
    close_px: float = 0.0
    volume: float = 0.0
    open_time_ms: int = 0


@dataclass(frozen=True)
class SignalEvent(Event):
    """A hypothetical trading signal generated at a given timestamp.

    A signal does not instruct the engine to place an order; it merely
    records what a strategy would have wanted to do under point-in-time
    constraints.  The execution engine may or may not act on it depending
    on the execution assumptions configured.

    Attributes
    ----------
    timestamp_ms : int
        Epoch ms when the signal was generated.
    symbol : str
        Target symbol.
    direction : str
        "long", "short", or "flat".
    timeframe : str
        Signal timeframe (e.g. "1h", "4h", "1d").
    strength : float | None, optional
        Signal strength, if provided (e.g. confidence score).
    reference_px : float | None, optional
        Reference price the signal was based on, if provided.
    source_feature_version : str | None, optional
        Feature version the signal was derived from.
    provenance : dict[str, Any], optional
        Additional metadata about signal origin.
    """
    event_type: EventType = EventType.SIGNAL
    symbol: str = ""
    direction: str = "flat"
    timeframe: str = "1h"
    strength: float | None = None
    reference_px: float | None = None
    source_feature_version: str | None = None
    provenance: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OrderEvent(Event):
    """A simulated order creation event.

    Attributes
    ----------
    timestamp_ms : int
        Epoch ms when the order was created.
    symbol : str
        Target symbol.
    side : str
        "buy" or "sell".
    order_type : str
        Market, limit, etc.
    quantity : float
        Order quantity.
    price : float | None, optional
        Limit price (None for market orders).
    time_in_force : str
        "GTC", "IOC", "FOK", etc.
    source_signal_timestamp_ms : int | None, optional
        The timestamp of the signal that generated this order.
    """
    event_type: EventType = EventType.ORDER
    symbol: str = ""
    side: str = "buy"
    order_type: str = "market"
    quantity: float = 0.0
    price: float | None = None
    time_in_force: str = "GTC"
    source_signal_timestamp_ms: int | None = None


@dataclass(frozen=True)
class FillEvent(Event):
    """A simulated order fill event.

    Attributes
    ----------
    timestamp_ms : int
        Epoch ms when the fill occurred.
    symbol : str
        Target symbol.
    side : str
        "buy" or "sell".
    quantity : float
        Filled quantity.
    fill_px : float
        Fill price.
    commission : float
        Execution commission/fees.
    order_id : str | None = None
        Identifier of the order that was filled.
    fill_reason : str = "next_bar_open"
        Why this fill happened at this price (e.g. "next_bar_open",
        "limit_order", "market_order").
    """
    event_type: EventType = EventType.FILL
    symbol: str = ""
    side: str = "buy"
    quantity: float = 0.0
    fill_px: float = 0.0
    commission: float = 0.0
    order_id: str | None = None
    fill_reason: str = "next_bar_open"


# ---------------------------------------------------------------------------
# Helper: build a MarketEvent from a normalized candle dict
# ---------------------------------------------------------------------------

def from_candle_dict(
    candle: dict[str, Any],
    *,
    symbol: str,
    interval: str,
    open_time_ms: int,
) -> MarketEvent:
    """Construct a MarketEvent from a normalized candle dictionary.

    Parameters
    ----------
    candle : dict
        Normalized candle with keys: t, T, o, h, l, c, v (and optionally
        timestamp, open_time_ms).
    symbol : str
        Normalized symbol token.
    interval : str
        Bar interval string.
    open_time_ms : int
        Epoch ms when this bar opened.

    Returns
    -------
    MarketEvent
        A fully-populated market event.
    """
    return MarketEvent(
        timestamp_ms=candle.get("t", candle.get("timestamp", 0)),
        symbol=symbol,
        interval=interval,
        open_px=float(candle["o"]),
        high_px=float(candle["h"]),
        low_px=float(candle["l"]),
        close_px=float(candle["c"]),
        volume=float(candle["v"]),
        open_time_ms=open_time_ms,
    )
