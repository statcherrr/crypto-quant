"""Phase 3 — Event-driven backtesting engine for Hyperliquid perpetual futures.

This package implements a deterministic, event-driven backtesting engine that
processes historical market events chronologically and evaluates hypothetical
trading signals under realistic execution assumptions.

The engine is read-only: it never sends exchange orders, never collects
credentials, and never introduces wallet connections or private keys. All
simulation is entirely internal.
"""

from __future__ import annotations

__all__ = [
    "Event",
    "EventType",
    "MarketEvent",
    "SignalEvent",
    "OrderEvent",
    "FillEvent",
    "SimulationClock",
    "FeatureEngineAdapter",
    "BacktestEngine",
    "BacktestMetrics",
    "Portfolio",
    "PositionManager",
    "Order",
    "OrderSide",
    "OrderType",
    "TimeInForce",
    "OrderBatch",
    "ExecutionSimulator",
    "FeeCalculator",
    "FundingAccount",
    "BacktestReport",
    "MarginConfig",
    "MarginAccount",
    "compute_liquidation_price",
]

# ---------------------------------------------------------------------------
# Event types — chronological markers the engine processes
# ---------------------------------------------------------------------------

from .clock import SimulationClock
from .data_adapter import FeatureEngineAdapter
from .engine import BacktestEngine
from .events import Event, EventType, FillEvent, MarketEvent, OrderEvent, SignalEvent
from .execution import ExecutionSimulator
from .fees import FeeCalculator
from .funding import FundingAccount
from .margin import MarginAccount, MarginConfig, compute_liquidation_price
from .metrics import BacktestMetrics
from .orders import Order, OrderBatch, OrderSide, OrderType, TimeInForce
from .portfolio import Portfolio
from .positions import PositionManager
from .reporting import BacktestReport
