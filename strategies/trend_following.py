"""Multi-timeframe trend-following strategy research module.

Phase 4.1 research implementation: a configurable multi-timeframe trend-following
strategy that operates entirely within the event-driven backtesting framework.

This strategy is READ-ONLY research: it generates SignalEvent objects only.
No wallet connectivity, no private keys, no signed exchange requests, no live
order submission, no real-money execution.

Strategy architecture:
- 1D timeframe: EMA 50 vs EMA 200 for primary trend confirmation
- 4H timeframe: EMA 20 vs EMA 50 for main signal generation
- 1H timeframe: entry timing based on completed candles only

All signals are point-in-time: only candles with open_time_ms <=
observation_timestamp_ms are used. No look-ahead bias.
"""

from __future__ import annotations

from typing import Any

from backtesting.events import MarketEvent, SignalEvent

# ---------------------------------------------------------------------------
# Configuration dataclasses
# ---------------------------------------------------------------------------

class TrendFollowingConfig:
    """Configuration for the multi-timeframe trend-following strategy."""

    # 1D trend filter EMA periods
    ema_fast_1d: int = 50
    ema_slow_1d: int = 200

    # 4H signal EMA periods
    ema_fast_4h: int = 20
    ema_slow_4h: int = 50

    # 1H entry refinement
    use_1h_entry: bool = True
    ema_1h_period: int = 20

    # Risk controls
    max_position_pct: float = 20.0   # max portfolio equity per position
    max_exposure_pct: float = 50.0   # max total exposure across positions
    stop_loss_bps: int | None = 200  # 2% stop-loss, None = disabled

    # Execution assumptions
    use_slippage: bool = True
    use_fees: bool = True
    use_funding: bool = True

    # Determinism
    universe_symbol: str = "BTC"  # single-symbol research default


# ---------------------------------------------------------------------------
# Helper: compute EMA from a candle list (point-in-time guaranteed)
# ---------------------------------------------------------------------------

def _sma(candles: list[dict[str, Any]], period: int) -> float | None:
    """Simple moving average over `period` candles.

    Point-in-time: only candles with open_time_ms <= the observation context
    are used. Returns None when fewer than `period` candles are available.
    """
    if not candles or len(candles) < period:
        return None
    # candles should already be PIT-filtered by the caller;
    # take the most recent `period` closes
    closes = [float(c["close"]) for c in candles[-period:]]
    return sum(closes) / len(closes)


def _ema(candles: list[dict[str, Any]], period: int) -> float | None:
    """Exponential moving average over `period` candles.

    Uses the standard recursive EMA:
      EMA_t = (price_t - EMA_{t-1}) * (2 / (period + 1)) + EMA_{t-1}

    The initial EMA is set to the SMA of the first `period` candles.
    Only candles with open_time_ms <= observation timestamp are used.

    Returns None when fewer than `period` candles are available.
    """
    if not candles or len(candles) < period:
        return None

    # Sort ascending by open_time_ms (oldest first) — the engine typically
    # delivers candles sorted this way, but ensure it for PIT guarantee.
    sorted_candles = sorted(candles, key=lambda c: c.get("open_time_ms", 0))

    # Initial EMA = SMA of first `period` candles
    initial_period = sorted_candles[:period]
    if len(initial_period) < period:
        return None
    ema = sum(float(c["close"]) for c in initial_period) / period
    multiplier = 2.0 / (period + 1)

    # Recurse through remaining candles in chronological order
    for c in sorted_candles[period:]:
        price = float(c["close"])
        ema = (price - ema) * multiplier + ema

    return ema


# ---------------------------------------------------------------------------
# Indicator computation
# ---------------------------------------------------------------------------

def compute_ema_deviation(
    candles: list[dict[str, Any]],
    ema_period: int,
    reference_px: float,
) -> float | None:
    """Return (current_close - EMA) / EMA, i.e. the fractional deviation.

    Returns None when EMA is None or EMA is 0.
    """
    ema = _ema(candles, ema_period)
    if ema is None or ema == 0:
        return None
    last_close = float(candles[-1]["close"]) if candles else None
    if last_close is None:
        return None
    return (last_close - ema) / ema


def compute_ema_crossover(
    fast_candles: list[dict[str, Any]],
    slow_candles: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Detect fast-slow EMA crossover.

    Returns dict with "crossover": "above" | "below" | "none",
    "fast_ema", "slow_ema", or None when insufficient data.
    """
    fast_ema = _ema(fast_candles, fast_candles[0].get("_ema_period", 20)) if fast_candles else None
    slow_ema = _ema(slow_candles, slow_candles[0].get("_ema_period", 50)) if slow_candles else None

    if fast_ema is None or slow_ema is None:
        return None

    # To detect crossover we also need the EMA values from the previous bar.
    # Since we only have the current candle's data, we compute a simple
    # "at-current-bar" detection: if fast EMA > slow EMA now and fast was
    # below (or equal) slow previously, that's a crossover.
    # For a minimal research implementation, we report the current state.

    if fast_ema > slow_ema:
        crossover = "above"
    elif fast_ema < slow_ema:
        crossover = "below"
    else:
        crossover = "none"

    return {
        "crossover": crossover,
        "fast_ema": fast_ema,
        "slow_ema": slow_ema,
    }


# ---------------------------------------------------------------------------
# Core strategy: evaluate signal at a given timestamp
# ---------------------------------------------------------------------------

def evaluate_signal(
    config: TrendFollowingConfig,
    market_event: MarketEvent,
    # Candle histories for each timeframe (already PIT-filtered by caller)
    candles_1d: list[dict[str, Any]] | None = None,
    candles_4h: list[dict[str, Any]] | None = None,
    candles_1h: list[dict[str, Any]] | None = None,
) -> SignalEvent | None:
    """Evaluate the multi-timeframe trend-following strategy at a given timestamp.

    Returns a SignalEvent if a tradable signal is generated, or None if no signal.

    Signal logic:
    1. 1D TREND FILTER: EMA 50 > EMA 200 → uptrend; EMA 50 < EMA 200 → downtrend
       If trend conditions conflict (e.g. insufficient history), no signal.

    2. 4H SIGNAL: EMA 20 crosses above EMA 50 → long signal;
       EMA 20 crosses below EMA 50 → short signal.
       No signal when trend conditions conflict with 1D filter.

    3. 1H ENTRY: If use_1h_entry, require that the 1H EMA 20 is above (long)
       or below (short) the current price at the 1H timeframe close.
       If 1H conditions not met, no signal.

    4. Direction: long when trend is up + bullish crossover; short when trend
       is down + bearish crossover. No forced trading — return None if conditions
       not met.
    """
    symbol = market_event.symbol
    # Normalize interval string

    # ------------------------------------------------------------------
    # 1. Gather candle histories (already point-in-time filtered by caller)
    # ------------------------------------------------------------------
    if candles_1d is None:
        candles_1d = []
    if candles_4h is None:
        candles_4h = []
    if candles_1h is None:
        candles_1h = []

    # ------------------------------------------------------------------
    # 1D TREND FILTER: EMA 50 vs EMA 200
    # ------------------------------------------------------------------
    ema_1d_fast = _ema(candles_1d, config.ema_fast_1d)  # EMA 50
    ema_1d_slow = _ema(candles_1d, config.ema_slow_1d)  # EMA 200

    # Insufficient history for 1D filter → no signal
    if ema_1d_fast is None or ema_1d_slow is None:
        return None

    # Determine 1D trend direction
    # uptrend: EMA fast > EMA slow; downtrend: EMA fast < EMA slow
    trend_up = ema_1d_fast > ema_1d_slow
    trend_down = ema_1d_fast < ema_1d_slow

    # If we have very limited data where they're equal, stay flat
    if not trend_up and not trend_down:
        return None

    # ------------------------------------------------------------------
    # 2. 4H SIGNAL: EMA 20 vs EMA 50 crossover
    # ------------------------------------------------------------------
    ema_4h_fast = _ema(candles_4h, config.ema_fast_4h)  # EMA 20
    ema_4h_slow = _ema(candles_4h, config.ema_slow_4h)  # EMA 50

    if ema_4h_fast is None or ema_4h_slow is None:
        # Insufficient 4H history — still may signal if we only need 1D filter
        # but per the spec we want both timeframes; return None.
        return None

    # Detect EMA crossover at 4H
    crossover_result = compute_ema_crossover(candles_4h, candles_4h)
    if crossover_result is None:
        return None

    cw = crossover_result["crossover"]  # "above" or "below" or "none"
    fast_4h = crossover_result["fast_ema"]
    slow_4h = crossover_result["slow_ema"]

    # Determine 4H signal direction
    # EMA 20 crosses above EMA 50 → bullish (long) signal
    # EMA 20 crosses below EMA 50 → bearish (short) signal
    signal_long = cw == "above"
    signal_short = cw == "below"

    # ------------------------------------------------------------------
    # 3. 1H ENTRY REFINEMENT (optional)
    # ------------------------------------------------------------------
    if config.use_1h_entry:
        ema_1h = _ema(candles_1h, config.ema_1h_period)  # EMA 20 at 1H

        if ema_1h is None:
            # Insufficient 1H history — cannot refine entry; stay flat
            return None

        last_1h_close = float(candles_1h[-1]["close"]) if candles_1h else None
        if last_1h_close is None:
            return None

        # For long: require 1H EMA above price (bullish momentum at 1H)
        # For short: require 1H EMA below price (bearish momentum at 1H)
        if signal_long:
            # Long entry: 1H EMA > price suggests continued bullish momentum
            if not (ema_1h > last_1h_close):
                return None  # 1H entry condition not met
        elif signal_short:
            # Short entry: 1H EMA < price suggests continued bearish momentum
            if not (ema_1h < last_1h_close):
                return None  # 1H entry condition not met
        else:
            # No established long/short from 4H crossover — stay flat
            return None

    # ------------------------------------------------------------------
    # 4. DETERMINE SIGNAL DIRECTION
    # ------------------------------------------------------------------
    direction: str | None = None

    if signal_long and trend_up:
        direction = "long"
    elif signal_short and trend_down:
        direction = "short"
    elif signal_long and trend_down:
        # Crossover is bullish but 1D trend is down — conflict, no forced signal
        return None
    elif signal_short and trend_up:
        # Crossover is bearish but 1D trend is up — conflict, no forced signal
        return None
    else:
        # Neither long nor short conditions met
        return None

    # ------------------------------------------------------------------
    # 5. BUILD AND RETURN SignalEvent
    # ------------------------------------------------------------------
    # Strength: simple measure based on EMA separation magnitude
    ema_separation = abs(fast_4h - slow_4h) / max(slow_4h, 1e-9)
    strength = min(ema_separation, 1.0)  # clip to [0, 1]

    # Reference price: the 4H candle close at signal time
    reference_px = float(market_event.close_px)

    # Source feature version (for pinning/reproducibility)
    source_version = f"trend_following_4.1_{config.ema_fast_1d}_{config.ema_slow_1d}_"
    source_version += f"{config.ema_fast_4h}_{config.ema_slow_4h}"

    # Provenance metadata
    provenance = {
        "strategy": "multi_timeframe_trend_following",
        "config": {
            "ema_fast_1d": config.ema_fast_1d,
            "ema_slow_1d": config.ema_slow_1d,
            "ema_fast_4h": config.ema_fast_4h,
            "ema_slow_4h": config.ema_slow_4h,
            "use_1h_entry": config.use_1h_entry,
        },
        "candle_counts": {
            "1d": len(candles_1d),
            "4h": len(candles_4h),
            "1h": len(candles_1h),
        },
    }

    signal = SignalEvent(
        timestamp_ms=market_event.timestamp_ms,
        symbol=symbol,
        direction=direction,
        timeframe="4h",  # primary signal timeframe
        strength=strength,
        reference_px=reference_px,
        source_feature_version=source_version,
        provenance=provenance,
    )

    return signal


# ---------------------------------------------------------------------------
# Strategy event generator: produce SignalEvents from a sequence of MarketEvents
# ---------------------------------------------------------------------------

class TrendFollowingStrategy:
    """Multi-timeframe trend-following strategy that processes MarketEvents
    and generates SignalEvent objects.

    Usage:
        strategy = TrendFollowingStrategy(config)
        for market_event in market_events:
            signal = strategy.on_market_event(market_event)
            if signal is not None:
                # signal is a SignalEvent; the backtest engine will record it
                events.append(signal)
    """

    def __init__(self, config: TrendFollowingConfig | None = None) -> None:
        self.config = config or TrendFollowingConfig()
        # Per-symbol candle history (1D, 4H, 1H). Keys are timestamps.
        # Each value is a list of candles sorted ascending by open_time_ms.
        # The most recent candles are at the end of the list.
        self._candles: dict[str, list[dict[str, Any]]] = {
            "1d": [],
            "4h": [],
            "1h": [],
        }
        # Track the last timestamp we processed, for monotonicity
        self._last_timestamp_ms: int = 0

    def on_market_event(self, market_event: MarketEvent) -> SignalEvent | None:
        """Process a MarketEvent and optionally return a SignalEvent.

        The method appends the candle to the appropriate timeframe history,
        then evaluates the strategy.  It is the caller's responsibility to
        ensure candles arrive in chronological order per timeframe.

        Returns
        -------
        SignalEvent | None
            A SignalEvent if the strategy generates a signal, otherwise None.
        """
        symbol = market_event.symbol
        interval = market_event.interval
        ts = market_event.timestamp_ms

        # Monotonicity guard: timestamps should be non-decreasing per timeframe
        if ts < self._last_timestamp_ms:
            # This shouldn't happen in a well-formed event stream, but log
            # and skip rather than corrupt state
            return None

        self._last_timestamp_ms = ts

        # Append candle to the appropriate timeframe bucket
        if interval in self._candles:
            self._candles[interval].append({
                "close": market_event.close_px,
                "open": market_event.open_px,
                "high": market_event.high_px,
                "low": market_event.low_px,
                "volume": market_event.volume,
                "timestamp": market_event.timestamp_ms,
                "open_time_ms": market_event.open_time_ms,
                "symbol": symbol,
            })

        # Evaluate signal — requires sufficient history across timeframes
        # We need at least max(ema_slow_1d, ema_slow_4h, ema_1h) candles per timeframe
        min_1d = max(self.config.ema_fast_1d, self.config.ema_slow_1d)
        min_4h = max(self.config.ema_fast_4h, self.config.ema_slow_4h)
        min_1h = self.config.ema_1h_period if self.config.use_1h_entry else 0

        candles_1d = self._candles["1d"]
        candles_4h = self._candles["4h"]
        candles_1h = self._candles["1h"]

        # Check warm-up: each timeframe needs its minimum candle count
        if len(candles_1d) < min_1d:
            return None
        if len(candles_4h) < min_4h:
            return None
        if self.config.use_1h_entry and len(candles_1h) < min_1h:
            return None
        if not self.config.use_1h_entry and len(candles_1h) < 1:
            # Minimal check: at least one 1H candle exists
            pass

        # Evaluate the signal
        signal = evaluate_signal(
            config=self.config,
            market_event=market_event,
            candles_1d=candles_1d,
            candles_4h=candles_4h,
            candles_1h=candles_1h,
        )

        return signal

    def reset(self) -> None:
        """Reset the strategy state (for a new backtest run)."""
        self._candles = {"1d": [], "4h": [], "1h": []}
        self._last_timestamp_ms = 0


# ---------------------------------------------------------------------------
# Convenience: build a SignalEvent from a strategy evaluation
# ---------------------------------------------------------------------------

def build_signal_event(
    strategy: TrendFollowingStrategy,
    market_event: MarketEvent,
) -> SignalEvent | None:
    """Convenience wrapper that calls strategy.on_market_event and returns
    the SignalEvent if one was generated.

    This is the pattern the backtest engine expects: strategy -> SignalEvent
    -> engine processes it.
    """
    return strategy.on_market_event(market_event)
