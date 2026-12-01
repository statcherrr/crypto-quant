"""Paper trading engine - main orchestration module.

Top-level engine for deterministic, event-driven paper trading simulation.
No real exchange interaction, no wallet, no keys, no order submission.

Security boundaries:
- No wallet connection ever
- No private keys ever
- No exchange order submission
- No credential collection
- Deterministic: same inputs produce same outputs
- Point-in-time aware: respects candle timestamps and universe snapshots
"""

from __future__ import annotations

import logging
from typing import Any

from backtesting.clock import SimulationClock
from backtesting.events import EventType
from paper_trading.execution import PaperTradingExecution, SimulatedOrder
from paper_trading.health import PaperTradingHealthMonitor
from paper_trading.persistence import PaperTradingStore
from paper_trading.portfolio import PaperTradingPortfolio
from paper_trading.risk import PaperTradingRiskMonitor

logger = logging.getLogger("paper_trading.engine")


class PaperTradingEngine:
    """Main paper trading engine orchestrating the simulation loop.

    The simulation proceeds as follows:
    1. The SimulationClock provides the current timestamp
    2. Events arriving at or before now_ms are processed in order
    3. Each event type is handled:
       - MarketEvent → feature computation, portfolio equity update
       - SignalEvent → order generation → simulated fill
       - FillEvent → portfolio and position update
    4. State is persisted after each event
    5. Risk controls are enforced before position creation

    Parameters
    ----------
    clock : SimulationClock
        The deterministic simulation clock.
    initial_capital : float, optional
        Starting cash equity. Defaults to 10_000.
    risk_limits : RiskLimits or None, optional
        Risk limits for enforcement. If None, default limits are used.
    slippage_bps : float, optional
        Slippage in basis points for market orders. Defaults to 10.0.
    """

    def __init__(
        self,
        clock: SimulationClock,
        *,
        initial_capital: float = 10_000.0,
        risk_limits: Any = None,
        slippage_bps: float = 10.0,
    ) -> None:
        self.clock = clock
        self.initial_capital = initial_capital
        self.slippage_bps = slippage_bps

        # Core components
        self.portfolio = PaperTradingPortfolio(initial_capital=initial_capital)
        self.execution = PaperTradingExecution(session_id="default", slippage_bps=slippage_bps)
        self.risk_monitor = PaperTradingRiskMonitor(risk_limits)
        self.health_monitor = PaperTradingHealthMonitor("default")
        self.store = PaperTradingStore()

        # State
        self._state_history: list[dict[str, Any]] = []
        self._order_counts: dict[str, int] = {"created": 0, "filled": 0, "rejected": 0}
        self._event_counts: dict[str, int] = {
            "market": 0,
            "signal": 0,
            "order": 0,
            "fill": 0,
            "funding": 0,
            "liquidation": 0,
        }
        self._session_id = "default_session"
        self._session_started = False

    def start_session(self, session_id: str = "default") -> None:
        """Start a new paper trading session."""
        self._session_id = session_id
        self._session_started = True
        # Reset portfolio
        self.portfolio.reset()
        # Reset execution state
        self.execution = type(self.execution)(
            session_id=session_id,
            slippage_bps=self.slippage_bps,
        )
        self.risk_monitor = PaperTradingRiskMonitor()
        self.health_monitor = PaperTradingHealthMonitor(session_id)
        self._state_history = []
        self._order_counts = {"created": 0, "filled": 0, "rejected": 0}
        self._event_counts = {
            "market": 0,
            "signal": 0,
            "order": 0,
            "fill": 0,
            "funding": 0,
            "liquidation": 0,
        }
        # Record session start
        self.store.create_session(
            session_id=session_id,
            initial_capital=self.initial_capital,
            config={"engine": "paper_trading", "start_ms": self.clock.now_ms},
        )

        # Record health event
        self.health_monitor.record_health_event(
            event_type="session_start",
            severity="info",
            message=f"Paper trading session started: {session_id}",
            timestamp_ms=self.clock.now_ms,
        )

    def stop_session(self) -> dict[str, Any]:
        """Stop the paper trading session and return final state."""
        self.health_monitor.record_health_event(
            event_type="session_stop",
            severity="info",
            message="Paper trading session stopped",
            timestamp_ms=self.clock.now_ms,
        )

        # Update session status
        self.store.update_session_status(
            session_id=self._session_id,
            status="stopped",
            current_equity=self.portfolio.equity,
        )

        final_state = self.final_report()
        self._session_started = False
        return final_state

    def advance_clock(self, target_ms: int) -> None:
        """Advance the simulation clock to target timestamp."""
        try:
            self.clock.advance_to(target_ms)
        except ValueError as exc:
            logger.error("Cannot advance clock: %s", exc)
            raise

    # -- event processing --

    def process_event(self, event: Any) -> Any:
        """Process a single event in the simulation loop."""
        # Validate event timestamp
        self.clock.validate_event_timestamp(event.timestamp_ms)

        # Advance clock to event time
        self.clock.advance_to(event.timestamp_ms)

        # Update health event timestamp
        self.health_monitor.update_last_update(event.timestamp_ms)

        # Increment event count
        try:
            self._event_counts[event.event_type.value] += 1
        except KeyError:
            self._event_counts[event.event_type.value] = 1

        # Process by event type
        if event.event_type == EventType.MARKET:
            self._process_market_event(event)
        elif event.event_type == EventType.SIGNAL:
            self._process_signal_event(event)
        elif event.event_type == EventType.ORDER:
            self._process_order_event(event)
        elif event.event_type == EventType.FILL:
            self._process_fill_event(event)
        elif event.event_type == EventType.FUNDING:
            self._process_funding_event(event)
        elif event.event_type == EventType.LIQUIDATION:
            self._process_liquidation_event(event)

        # Record state snapshot
        self._state_history.append(self.state_summary())

        return self.state_summary()

    def _process_market_event(self, event: Any) -> None:
        """Process a MarketEvent: update portfolio equity."""
        # Update portfolio with new market data
        self.portfolio.on_market_event(event)

        # Update mark-to-market
        if self.portfolio.has_position(event.symbol):
            self.portfolio.update_equity_from_price(
                symbol=event.symbol,
                price=event.close_px,
            )

        # Record health
        self.health_monitor.record_health_event(
            event_type="market_event",
            severity="info",
            message=f"Market event for {event.symbol} at {event.timestamp_ms}",
            timestamp_ms=event.timestamp_ms,
        )

    def _process_signal_event(self, event: Any) -> None:
        """Process a SignalEvent: generate order and simulate fill."""
        # Check if new entries are allowed
        if not self.risk_monitor.can_enter_new_position():
            logger.debug(
                "Signal blocked: risk halt or data failure for %s",
                event.symbol,
            )
            # Still record the signal but don't create positions
            self.health_monitor.record_health_event(
                event_type="signal_blocked",
                severity="warning",
                message=f"Signal blocked for {event.symbol}: risk halt or data failure",
                timestamp_ms=event.timestamp_ms,
            )
            return

        # Create simulated order from signal

        side = "buy" if event.direction == "long" else "sell"
        order = SimulatedOrder(
            order_id=f"order_{event.timestamp_ms}",
            session_id=self._session_id,
            symbol=event.symbol,
            side=side,
            order_type="market",
            quantity=1.0,  # default position size
            price=None,
            status="pending",
            creation_timestamp_ms=event.timestamp_ms,
        )

        # Simulate fill
        reference_px = event.reference_px if event.reference_px else event.close_px
        fill = self.execution.simulate_fill(
            order, reference_price=reference_px, fill_timestamp_ms=event.timestamp_ms
        )

        if fill is not None:
            # Process fill through portfolio
            fill_dict = fill.to_dict()
            self.portfolio.on_fill(
                symbol=fill_dict["symbol"],
                side=fill_dict["side"],
                quantity=fill_dict["quantity"],
                fill_price=fill_dict["fill_price"],
                commission=fill_dict["commission"],
                timestamp_ms=fill_dict["fill_timestamp_ms"],
            )

            # Record fill event
            self._event_counts["fill"] += 1

            # Record health
            self.health_monitor.record_health_event(
                event_type="order_fill",
                severity="info",
                message=f"Order filled for {fill_dict['symbol']} at {fill_dict['fill_price']}",
                timestamp_ms=fill_dict["fill_timestamp_ms"],
            )

            # Check risk after fill
            self._check_risk_after_fill(fill_dict)
        else:
            # Order rejected
            self._event_counts["order"] += 1  # track as processed
            self.risk_monitor.reject_order(order, order.rejection_reason or "rejected")

            self.health_monitor.record_health_event(
                event_type="order_rejected",
                severity="warning",
                message=f"Order rejected for {order.symbol}: {order.rejection_reason or 'rejected'}",
                timestamp_ms=event.timestamp_ms,
            )

    def _process_order_event(self, event: Any) -> None:
        """Process an OrderEvent: simulate execution."""
        from backtesting.events import OrderEvent

        if isinstance(event, OrderEvent):
            # Simulate the order
            result = self.execution.simulate_order(event)

            if result is not None:
                fill = result
                # Process fill through portfolio
                fill_dict = fill.to_dict()
                self.portfolio.on_fill(
                    symbol=fill_dict["symbol"],
                    side=fill_dict["side"],
                    quantity=fill_dict["quantity"],
                    fill_price=fill_dict["fill_price"],
                    commission=fill_dict.get("commission", 0.0),
                    timestamp_ms=fill_dict["fill_timestamp_ms"],
                )

                # Track counts
                self._event_counts["fill"] += 1
                self._order_counts["filled"] = self._order_counts.get("filled", 0) + 1

                # Record health
                self.health_monitor.record_health_event(
                    event_type="order_fill",
                    severity="info",
                    message=f"Order executed for {fill_dict['symbol']}",
                    timestamp_ms=fill_dict["fill_timestamp_ms"],
                )
            else:
                # Order rejected
                self._event_counts["order"] += 1
                self._order_counts["rejected"] = self._order_counts.get("rejected", 0) + 1

                # Check risk rejection
                if hasattr(event, 'rejection_reason') and event.rejection_reason:
                    self.risk_monitor.reject_order(
                        event,
                        event.rejection_reason,
                    )

    def _process_fill_event(self, event: Any) -> None:
        """Process a FillEvent: already handled by portfolio/execution."""
        # Fill events are produced by the execution simulator
        # The portfolio.on_fill handles the state update
        pass

    def _process_funding_event(self, event: Any) -> None:
        """Process a funding payment event."""

        # Simple funding handling
        # TODO: integrate with funding module if available
        self._event_counts["funding"] += 1

    def _process_liquidation_event(self, event: Any) -> None:
        """Process a liquidation event."""
        # TODO: implement if needed
        self._event_counts["liquidation"] += 1

    def _check_risk_after_fill(self, fill_dict: dict[str, Any]) -> None:
        """Check risk limits after a fill event."""
        # Get current weights for risk check
        weights = {}
        positions = self.portfolio.all_positions()
        total_exposure = 0.0

        for symbol, pos in positions.items():
            # Simple weight calculation based on position notional vs equity
            weight = abs(pos["quantity"] * pos["entry_price"]) / max(self.portfolio.equity, 1.0)
            weights[symbol] = weight
            total_exposure += weight

        # Check risk limits
        result = self.risk_monitor.check_risk(
            weights=weights,
            drawdown_pct=self.portfolio.unrealized_pnl / max(self.portfolio.initial_capital, 1.0) * 100.0,
            strategy_weights=None,
        )

        if not result.passed:
            logger.warning(
                "Risk breach after fill: %s. Action: %s",
                result.breaches,
                "new entries halted" if self.risk_monitor.is_halted else "monitoring",
            )

    # -- state management --

    def state_summary(self) -> dict[str, Any]:
        """Return a serializable snapshot of the engine's current state."""
        return {
            "session_id": self._session_id,
            "clock_now_ms": self.clock.now_ms,
            "equity": self.portfolio.equity,
            "cash": self.portfolio.cash,
            "unrealized_pnl": self.portfolio.unrealized_pnl,
            "realized_pnl": self.portfolio.realized_pnl,
            "positions": {
                s: p.to_dict() for s, p in self.portfolio.all_positions().items()
            },
            "event_counts": dict(self._event_counts),
            "risk_halted": self.risk_monitor.is_halted,
            "risk_breach_count": len(self.risk_monitor.get_breaches()),
        }

    def final_report(self) -> dict[str, Any]:
        """Produce the final paper trading report."""
        return {
            "session_id": self._session_id,
            "final_equity": self.portfolio.equity,
            "initial_equity": self.initial_capital,
            "total_return_pct": (
                (self.portfolio.equity - self.initial_capital) / self.initial_capital * 100.0
                if self.initial_capital > 0 else 0.0
            ),
            "trade_ledger": self.portfolio.trade_ledger(),
            "event_counts": dict(self._event_counts),
            "risk_breaches": self.risk_monitor.get_breaches(),
            "health_summary": self.health_monitor.get_health_report(),
            "state_history": self._state_history,
            "positions": {
                s: p.to_dict() for s, p in self.portfolio.all_positions().items()
            },
            "cash": self.portfolio.cash,
        }

    def reset(self) -> None:
        """Reset the engine to initial state."""
        self.portfolio.reset()
        self._state_history = []
        self._order_counts = {"created": 0, "filled": 0, "rejected": 0}
        self._event_counts = {
            "market": 0,
            "signal": 0,
            "order": 0,
            "fill": 0,
            "funding": 0,
            "liquidation": 0,
        }
        self._session_started = False
        # Keep session ID
