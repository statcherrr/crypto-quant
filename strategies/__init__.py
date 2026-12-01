"""Strategy implementations for Hyperliquid crypto quant trading system.

Phase 4.1: multi-timeframe trend-following strategy research.

Available strategies:
- trend_following: Multi-timeframe EMA-based trend-following strategy
  operating within the event-driven backtesting framework.
"""

# Export the research strategy
from .trend_following import (  # noqa: F401
    TrendFollowingConfig,
    TrendFollowingStrategy,
    build_signal_event,
    evaluate_signal,
)

__all__ = [
    "TrendFollowingConfig",
    "TrendFollowingStrategy",
    "build_signal_event",
    "evaluate_signal",
]
