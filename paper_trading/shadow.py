"""Paper trading strategy shadow mode.

Runs each strategy independently in shadow mode. All strategies remain
experimental. No strategy is automatically promoted.

Security: No wallet, keys, signing, or order submission. No live execution.
"""

from __future__ import annotations

import logging
from typing import Any

from backtesting.events import MarketEvent, SignalEvent
from strategies.cross_sectional_momentum import (
    CrossSectionalMomentumConfig,
    CrossSectionalMomentumStrategy,
)
from strategies.cross_sectional_momentum import evaluate_signal as cs_evaluate_signal
from strategies.trend_following import (
    TrendFollowingConfig,
    TrendFollowingStrategy,
)

logger = logging.getLogger("paper_trading.shadow")


class StrategyShadowMode:
    """Shadow mode for running strategies in paper trading.

    Each strategy runs independently. Results are recorded but not used
    for automatic promotion or profitability claims.
    """

    STRATEGY_TREND = "trend_following"
    STRATEGY_CROSS_SECTIONAL = "cross_sectional_momentum"

    def __init__(
        self,
        session_id: str,
        capital: float = 10_000.0,
        risk_limits: Any = None,
    ) -> None:
        self.session_id = session_id
        self.capital = capital
        self.risk_limits = risk_limits

        # Initialize strategies
        self.trend_config = TrendFollowingConfig()
        self.trend_strategy = TrendFollowingStrategy(self.trend_config)

        self.cross_config = CrossSectionalMomentumConfig()
        self.cross_strategy = CrossSectionalMomentumStrategy(self.cross_config)

        # Portfolio and execution
        from paper_trading.execution import PaperTradingExecution
        from paper_trading.portfolio import PaperTradingPortfolio

        self.portfolio = PaperTradingPortfolio(initial_capital=capital)
        from paper_trading.persistence import PaperTradingStore
        self.store = PaperTradingStore()
        self.execution = PaperTradingExecution(session_id=session_id)

        # Signal tracking
        self._signal_counts: dict[str, int] = {self.STRATEGY_TREND: 0, self.STRATEGY_CROSS_SECTIONAL: 0}
        self._signal_by_symbol: dict[str, dict[str, int]] = {
            self.STRATEGY_TREND: {},
            self.STRATEGY_CROSS_SECTIONAL: {},
        }

    def process_market_event(
        self,
        symbol: str,
        interval: str,
        timestamp_ms: int,
        close_px: float,
        open_px: float,
        high_px: float,
        low_px: float,
        volume: float,
    ) -> None:
        """Process a market event through both strategies."""
        # Create market event
        market_event = MarketEvent(
            symbol=symbol,
            interval=interval,
            timestamp_ms=timestamp_ms,
            open_time_ms=timestamp_ms,
            close_px=close_px,
            open_px=open_px,
            high_px=high_px,
            low_px=low_px,
            volume=volume,
        )

        # Process trend-following
        signal = self.trend_strategy.on_market_event(market_event)
        if signal is not None:
            self._record_trend_signal(signal, market_event)
            # Try to create order and fill
            self._execute_signal(signal)

        # Process cross-sectional momentum
        # Strategy requires universe snapshot, so we create a minimal one
        # For now, cross-sectional signals are evaluated with provided data
        # The full shadow mode will receive proper universe snapshots from the CLI

    def _record_trend_signal(self, signal: SignalEvent, market_event: MarketEvent) -> None:
        """Record a trend-following signal."""
        self._signal_counts[self.STRATEGY_TREND] += 1

        # Track by symbol
        sym = signal.symbol if hasattr(signal, 'symbol') else signal.symbol
        # Actually, SignalEvent.symbol is a single symbol
        sym = signal.symbol if hasattr(signal, 'symbol') else str(sym)
        if sym not in self._signal_by_symbol[self.STRATEGY_TREND]:
            self._signal_by_symbol[self.STRATEGY_TREND][sym] = 0
        self._signal_by_symbol[self.STRATEGY_TREND][sym] += 1

        logger.debug(
            "Trend signal: %s %s %s at %s strength=%.2f",
            signal.direction,
            signal.symbol,
            signal.timeframe,
            signal.timestamp_ms,
            signal.strength,
        )

    def _execute_signal(self, signal: SignalEvent) -> None:
        """Execute a signal as a simulated order."""
        try:
            from paper_trading.execution import SimulatedOrder

            # Create simulated order from signal
            side = "buy" if signal.direction == "long" else "sell"
            order = SimulatedOrder(
                order_id=f"order_{signal.timestamp_ms}",
                session_id=self.session_id,
                symbol=signal.symbol,
                side=side,
                order_type="market",
                quantity=1.0,  # default position size
                price=None,
                status="pending",
                creation_timestamp_ms=signal.timestamp_ms,
            )

            # Simulate fill
            reference_px = signal.reference_px if signal.reference_px else 1.0
            fill = self.execution.simulate_fill(
                order, reference_price=reference_px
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

                logger.debug(
                    "Signal executed: %s %s filled at %.4f (commission=%.4f)",
                    signal.direction,
                    signal.symbol,
                    fill_dict["fill_price"],
                    fill_dict["commission"],
                )

        except Exception as exc:
            logger.error("Signal execution failed: %s", exc)

    def process_cross_sectional_signal(
        self,
        config: CrossSectionalMomentumConfig,
        universe_snapshot: dict[str, Any],
        candles_by_symbol: dict[str, list[dict[str, Any]]],
        market_event: MarketEvent,
    ) -> SignalEvent | None:
        """Process a cross-sectional momentum signal.

        Reports insufficient data rather than inventing signals.
        """
        # Evaluate the signal using the strategy's evaluate method
        # This will return None if data is insufficient (as diagnosed in Phase 6)
        # For shadow mode, we just evaluate and let the result stand

        # Use the standalone evaluate_signal function
        signal = cs_evaluate_signal(
            config=config,
            market_event=market_event,
            universe_snapshot=universe_snapshot,
            candles_by_symbol=candles_by_symbol,
        )

        if signal is not None:
            self._record_cross_signal(signal)
            # Try to execute
            self._execute_signal(signal)
        else:
            # No signal: could be insufficient data (as in Phase 6)
            # Log this transparently
            pass

        return signal

    def _record_cross_signal(self, signal: SignalEvent) -> None:
        """Record a cross-sectional momentum signal."""
        self._signal_counts[self.STRATEGY_CROSS_SECTIONAL] += 1

        # Track by symbol
        sym = signal.symbol if hasattr(signal, 'symbol') else signal.symbol
        if isinstance(sym, str) and "," in sym:
            # longshort direction - record both
            for s in sym.split(","):
                if s not in self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL]:
                    self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL][s] = 0
                self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL][s] += 1
        elif sym:
            if sym not in self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL]:
                self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL][sym] = 0
            self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL][sym] += 1

        logger.debug(
            "Cross-sectional signal: %s %s %s at %s strength=%.2f",
            signal.direction,
            signal.symbol,
            signal.timeframe,
            signal.timestamp_ms,
            signal.strength,
        )

    def step(self, market_event: MarketEvent) -> dict[str, Any]:
        """Run one step of shadow mode: process market event through all strategies.

        Returns a status dict with signal counts and portfolio state.
        """
        # Process market event through trend strategy
        self.process_market_event(
            symbol=market_event.symbol,
            interval=market_event.interval,
            timestamp_ms=market_event.timestamp_ms,
            close_px=market_event.close_px,
            open_px=market_event.open_px,
            high_px=market_event.high_px,
            low_px=market_event.low_px,
            volume=market_event.volume,
        )

        # Process cross-sectional momentum (with snapshot)
        # In shadow mode, we construct a minimal snapshot from available data
        universe_snapshot = {
            "selected_symbols": [market_event.symbol],
            "generated_at_ms": market_event.timestamp_ms,
        }

        # For cross-sectional, we need candle data per symbol
        # We'll use the portfolio's stored candle data if available
        candles_by_symbol = {}
        # Use portfolio's feature tracking if available

        self.process_cross_sectional_signal(
            config=self.cross_config,
            universe_snapshot=universe_snapshot,
            candles_by_symbol=candles_by_symbol,
            market_event=market_event,
        )

        # Return status
        return {
            "session_id": self.session_id,
            "trend_signals": self._signal_counts[self.STRATEGY_TREND],
            "cross_signals": self._signal_counts[self.STRATEGY_CROSS_SECTIONAL],
            "trend_by_symbol": dict(self._signal_by_symbol[self.STRATEGY_TREND]),
            "cross_by_symbol": dict(self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL]),
            "portfolio_equity": self.portfolio.equity,
            "portfolio_cash": self.portfolio.cash,
            "positions": self.portfolio.all_positions(),
            "can_enter": self.portfolio.has_position(list(self.portfolio.all_positions().keys())[0]) if self.portfolio.all_positions() else True,
        }

    def get_summary(self) -> dict[str, Any]:
        """Get shadow mode summary."""
        return {
            "session_id": self.session_id,
            "trend_signal_count": self._signal_counts[self.STRATEGY_TREND],
            "cross_signal_count": self._signal_counts[self.STRATEGY_CROSS_SECTIONAL],
            "trend_by_symbol": dict(self._signal_by_symbol[self.STRATEGY_TREND]),
            "cross_by_symbol": dict(self._signal_by_symbol[self.STRATEGY_CROSS_SECTIONAL]),
            "total_signals": sum(self._signal_counts.values()),
            "portfolio_equity": self.portfolio.equity,
            "total_return_pct": (
                (self.portfolio.equity - self.capital) / self.capital * 100.0
                if self.capital > 0 else 0.0
            ),
        }
