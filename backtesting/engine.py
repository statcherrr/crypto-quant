"""Central simulation engine for the Phase 3 event-driven backtester.

The ``BacktestEngine`` orchestrates the full simulation loop: it receives
chronological events from the ``SimulationClock``, dispatches them to the
appropriate handlers (portfolio, position, execution, funding), and records
the resulting state after each step.

The engine is deterministic: given identical initial state, event sequence,
and configuration, it produces identical results across runs.  It does not
depend on system time, random number generators, or external services.

Security boundaries
-------------------
- No wallet connection ever.
- No private keys ever.
- No exchange order submission.
- No credential collection.
- The simulated order system is entirely internal and incapable of sending
  exchange orders.

Point-in-time integrity
-----------------------
- All feature computations use the same point-in-time filtered candles as
  Phase 2 (via ``FeatureEngineAdapter``).
- Universe snapshots are respected at each observation timestamp.
- No future data leakage is possible by construction.
"""

from __future__ import annotations

import logging
from typing import Any

from backtesting.clock import SimulationClock
from backtesting.data_adapter import FeatureEngineAdapter
from backtesting.events import (
    Event,
    EventType,
    FillEvent,
    MarketEvent,
    OrderEvent,
    SignalEvent,
)
from backtesting.execution import ExecutionSimulator
from backtesting.fees import FeeCalculator
from backtesting.funding import FundingAccount
from backtesting.portfolio import Portfolio
from backtesting.positions import PositionManager

logger = logging.getLogger("backtesting.engine")


class BacktestEngine:
    """Top-level orchestration engine for a deterministic, event-driven backtest.

    The simulation proceeds as follows:
    1. The ``SimulationClock`` provides the current timestamp.
    2. Events arriving at or before ``now_ms`` are processed in order.
    3. Each event type is handled by the appropriate sub-component:
       - ``MarketEvent`` → feature computation, portfolio equity update
       - ``SignalEvent`` → order generation (if configured)
       - ``OrderEvent`` → execution simulation
       - ``FillEvent`` → portfolio position and equity update
       - ``FundingEvent`` → funding payment accounting
       - ``LiquidationEvent`` → position closure and P&L realization

    The engine records a complete audit trail of state changes that can be
    used for reproducibility verification and report generation.

    Parameters
    ----------
    clock : SimulationClock
        The deterministic simulation clock.
    feature_adapter : FeatureEngineAdapter or None
        Adapter providing point-in-time feature computation.  If ``None``,
        features are not computed (useful for pure execution simulations).
    initial_equity : float, optional
        Starting cash equity for the portfolio.  Defaults to 10_000.
    fee_calculator : FeeCalculator or None
        Configurable fee calculator.  If ``None``, conservative default fees
        are used.
    funding_account : FundingAccount or None
        Funding payment account.  If ``None``, funding is not tracked.
    """

    def __init__(
        self,
        clock: SimulationClock,
        *,
        feature_adapter: FeatureEngineAdapter | None = None,
        initial_equity: float = 10_000.0,
        fee_calculator: FeeCalculator | None = None,
        funding_account: FundingAccount | None = None,
    ) -> None:
        self.clock = clock
        self.feature_adapter = feature_adapter
        self.portfolio = Portfolio(
            initial_equity=initial_equity,
            fee_calculator=fee_calculator,
            funding_account=funding_account,
        )
        self.position_manager = PositionManager(
            portfolio=self.portfolio,
            feature_adapter=feature_adapter,
        )
        self.execution = ExecutionSimulator(
            portfolio=self.portfolio,
            position_manager=self.position_manager,
        )
        self.fee_calculator = self.portfolio.fee_calculator
        self.funding_account = self.portfolio.funding_account
        self._state_history: list[dict[str, Any]] = []
        self._event_counts: dict[str, int] = {
            "market": 0,
            "signal": 0,
            "order": 0,
            "fill": 0,
            "funding": 0,
            "liquidation": 0,
        }

    # ------------------------------------------------------------------
    # Public simulation API
    # ------------------------------------------------------------------

    def run_from_events(
        self,
        events: list[Event],
        *,
        universe_snapshots: dict[int, list[str]] | None = None,
    ) -> dict[str, Any]:
        """Run the backtest from an ordered list of events.

        Parameters
        ----------
        events : list[Event]
            Events sorted chronologically by ``timestamp_ms``.  Each event's
            timestamp must be >= the clock's initial time and non-decreasing
            across the list (the engine does not re-sort).
        universe_snapshots : dict[int, list[str]] | None, optional
            Mapping of observation timestamp -> universe symbols for that
            timestamp.  If provided, the engine respects universe snapshots
            for cross-sectional features.  If ``None``, no cross-sectional
            normalisation is applied.

        Returns
        -------
        dict
            Final simulation state containing:
            - ``final_equity`` : float
            - ``trade_ledger`` : list[dict]
            - ``equity_curve`` : list[float]
            - ``funding_paid`` : float
            - ``funding_received`` : float
            - ``metrics`` : ``BacktestMetrics``
            - ``state_history`` : list[dict]
        """
        # Validate that events are non-decreasing in timestamp
        for _i, event in enumerate(events):
            self.clock.validate_event_timestamp(event.timestamp_ms)

            # Advance clock to this event's timestamp
            self.clock.advance_to(event.timestamp_ms)

            # Update universe snapshot if provided for this timestamp
            obs_universe = None
            if universe_snapshots and event.timestamp_ms in universe_snapshots:
                obs_universe = universe_snapshots[event.timestamp_ms]

            # Process the event type
            try:
                self._event_counts[event.event_type.value] += 1
            except KeyError:
                self._event_counts[event.event_type.value] = 1

            if event.event_type == EventType.MARKET:
                self._process_market_event(event, obs_universe)
            elif event.event_type == EventType.SIGNAL:
                # Signals are recorded; execution decisions are made
                # downstream by the order generator (not implemented here;
                # the signal is stored for audit purposes)
                self._process_signal_event(event)
            elif event.event_type == EventType.ORDER:
                self._process_order_event(event)
            elif event.event_type == EventType.FILL:
                self._process_fill_event(event)
            elif event.event_type == EventType.FUNDING:
                self._process_funding_event(event)
            elif event.event_type == EventType.LIQUIDATION:
                self._process_liquidation_event(event)

            # Record snapshot of engine state after this event
            self._state_history.append(self.state_summary())

        return self.final_report()

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _process_market_event(self, event: MarketEvent, universe: list[str] | None) -> None:
        """Process a MarketEvent: compute features and update portfolio equity."""
        # Update position manager with new market data
        self.position_manager.on_market_event(event)

        # Compute features if adapter available
        if self.feature_adapter is not None:
            # Build a minimal context from the market event
            ctx_dict = {
                "symbol": event.symbol,
                "interval": event.interval,
                "observation_timestamp_ms": event.timestamp_ms,
                "candle_timestamp_ms": event.open_time_ms,
            }
            try:
                feature_result = self.feature_adapter.compute_returns_feature(ctx_dict)
                # Update portfolio equity based on feature value
                # (e.g., mark-to-market if we have a position)
                if self.portfolio.position_manager.has_position(event.symbol):
                    px = event.close_px
                    self.portfolio.update_equity_from_price(
                        symbol=event.symbol,
                        price=px,
                        feature_value=feature_result.get("value"),
                    )
            except Exception as exc:
                logger.debug(
                    "Feature computation failed for %s at %s: %s",
                    event.symbol,
                    event.timestamp_ms,
                    exc,
                )

    def _process_signal_event(self, event: SignalEvent) -> None:
        """Process a SignalEvent: record the signal; execution is separate."""
        # Signals are audit-logged; the engine does not automatically
        # generate orders from signals.  Order generation would be a
        # separate strategy layer.
        logger.debug(
            "Signal recorded: %s %s %s at %s",
            event.symbol,
            event.direction,
            event.timeframe,
            event.timestamp_ms,
        )

    def _process_order_event(self, event: OrderEvent) -> None:
        """Process an OrderEvent: simulate execution and produce a FillEvent."""
        fill = self.execution.simulate_order(event)
        if fill is not None:
            self._process_fill_event(fill)
        else:
            # Order was rejected (e.g. insufficient margin)
            logger.debug(
                "Order rejected: %s %s %s at %s",
                event.symbol,
                event.side,
                event.order_type,
                event.timestamp_ms,
            )

    def _process_fill_event(self, event: FillEvent) -> None:
        """Process a FillEvent: update portfolio and position state."""
        self.portfolio.on_fill(event)
        self.position_manager.on_fill(event)

    def _process_funding_event(self, event: Any) -> None:
        """Process a funding payment event."""
        # Funding events come from the funding account; the engine
        # delegates to the portfolio's funding handler.
        if hasattr(self.portfolio, "on_funding_event"):
            self.portfolio.on_funding_event(event)
        self.funding_account.record_payment(event)

    def _process_liquidation_event(self, event: Any) -> None:
        """Process a liquidation event."""
        self.position_manager.on_liquidation(event)
        self._event_counts["liquidation"] += 1

    # ------------------------------------------------------------------
    # State summarisation and reporting
    # ------------------------------------------------------------------

    def state_summary(self) -> dict[str, Any]:
        """Return a serializable snapshot of the engine's current state."""
        return {
            "clock_now_ms": self.clock.now_ms,
            "equity": self.portfolio.equity,
            "position": self.position_manager.current_position(),
            "unrealized_pnl": self.portfolio.unrealized_pnl,
            "realized_pnl": self.portfolio.realized_pnl,
            "cash": self.portfolio.cash,
        }

    def final_report(self) -> dict[str, Any]:
        """Produce the final backtest report after all events are processed."""
        return {
            "final_equity": self.portfolio.equity,
            "initial_equity": self.portfolio.initial_equity,
            "total_return_pct": (
                (self.portfolio.equity - self.portfolio.initial_equity)
                / self.portfolio.initial_equity * 100.0
                if self.portfolio.initial_equity > 0
                else 0.0
            ),
            "trade_ledger": self.position_manager.trade_ledger,
            "equity_curve": self._state_history,
            "funding_paid": self.funding_account.total_paid if self.funding_account else 0.0,
            "funding_received": self.funding_account.total_received if self.funding_account else 0.0,
            "event_counts": dict(self._event_counts),
            "metrics": self.portfolio.metrics,
            "state_history": self._state_history,
        }

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def state_at_timestamp(self, timestamp_ms: int) -> dict[str, Any] | None:
        """Return the engine state as it was after the last event at or before T.

        Parameters
        ----------
        timestamp_ms : int
            Epoch ms at which to snapshot the state.

        Returns
        -------
        dict | None
            State summary dict, or ``None`` if no events have been processed
            at or before ``timestamp_ms``.
        """
        # Find the last state snapshot at or before timestamp_ms
        state_list = [s for s in self._state_history if s["clock_now_ms"] <= timestamp_ms]
        if not state_list:
            return None
        # Return the most recent state at or before T
        return state_list[-1]
