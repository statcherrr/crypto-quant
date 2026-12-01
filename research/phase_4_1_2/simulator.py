"""Deterministic Phase 4.1.2 simulation harness.

Why this module exists
----------------------
Phase 4.1.2 requires a baseline backtest of the Phase 4.1 multi-timeframe
strategy against the expanded Phase 4.2 dataset.  The repository's
``backtesting.engine.BacktestEngine`` cannot be used for that purpose:

* ``BacktestEngine.__init__`` constructs ``ExecutionSimulator(portfolio=...,
  position_manager=...)``, but ``ExecutionSimulator.__init__`` does not accept
  those keywords, so the engine raises ``TypeError`` before any event is
  processed.
* ``ExecutionSimulator.simulate_order`` returns
  ``ExecutionResult(reason=...).fill`` and derives market fill prices from a
  ``reference_px`` attribute that ``OrderEvent`` does not define, so a market
  order can never produce a fill even if construction succeeded.
* ``BacktestEngine.final_report`` returns ``self.position_manager.trade_ledger``
  (the bound method) rather than the ledger.
* ``FeeCalculator._is_maker`` classifies every priced fill as maker liquidity,
  which understates taker cost.

Those defects are documented in ``docs/PHASE_4_1_2_DATA_PREFLIGHT.md`` rather
than repaired here: Phase 4.1.2 is a *validation* milestone, and silently
rewriting Phase 3 infrastructure would invalidate the study's provenance.

This module therefore implements the smallest simulation needed to evaluate
the strategy honestly.  It reuses the repository's real components where they
are sound — ``data.INTERVAL_MS`` for bar arithmetic, ``backtesting.events``
for event types, ``backtesting.slippage.SlippageModel`` for adverse price
adjustment, ``backtesting.fees.FeeCalculator`` constants for fee rates, and
``backtesting.margin`` for liquidation prices — and adds only the glue that
the engine lacks.

Semantics, stated explicitly
----------------------------
1. **Completed candles only.**  A bar is delivered to the strategy at its
   *completion* timestamp (``open_time_ms + interval_ms``).  A strategy can
   therefore never read a bar whose close is not yet known.
2. **Next-bar-open execution.**  A decision formed from bars completing at or
   before time ``T`` is executed at the ``open`` of the base-interval bar whose
   ``open_time_ms == T``.  The fill price was not knowable at any earlier
   moment.
3. **Signal = target position.**  ``evaluate_signal`` in the Phase 4.1 strategy
   reports the *current* 4H EMA regime rather than a crossover transition, so
   it emits a persistent directional signal on every bar where the regime and
   filters align.  Each signal is interpreted as a desired target position:
   a long signal targets long, a short signal targets short, and the absence of
   a signal targets flat.  A trade occurs only when the target changes.
   This convention is documented, never altered inside the strategy.
4. **Costs.**  Taker fee in basis points on each side's notional, plus adverse
   slippage in basis points applied to both entry and exit.  Funding is never
   applied because no historical funding observations exist (see Phase 4.2).
5. **Risk.**  Optional stop-loss in basis points evaluated against each bar's
   adverse extreme after entry; isolated margin sizing with an explicit
   liquidation price.  No future prices are consulted.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from backtesting.events import MarketEvent
from backtesting.margin import compute_liquidation_price
from backtesting.slippage import SlippageModel
from data import INTERVAL_MS
from strategies import trend_following as tf
from strategies.trend_following import TrendFollowingConfig, TrendFollowingStrategy

MS_PER_YEAR = 365.25 * 24 * 60 * 60 * 1000

#: Interval -> delivery order within one timestamp.  Coarser bars are delivered
#: first so that the finest interval's close is the last thing the strategy sees
#: at a shared timestamp.
_DELIVERY_RANK = {"1d": 0, "4h": 1, "1h": 2}


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class Phase412Config:
    """Experiment configuration for one simulated variant.

    ``feed_intervals`` controls both which candle series are delivered to the
    strategy and the decision cadence (``base_interval``).  Variants that keep
    the 1H refinement need 1H data; the variant that disables it is driven by
    4H bars only, which is what the unmodified strategy actually requires.
    """

    name: str = "baseline"

    # Strategy parameters (defaults are the Phase 4.1 defaults, unchanged)
    ema_fast_1d: int = 50
    ema_slow_1d: int = 200
    ema_fast_4h: int = 20
    ema_slow_4h: int = 50
    use_1h_entry: bool = True
    ema_1h_period: int = 20

    # Direction mask applied *downstream* of the unmodified strategy
    allow_long: bool = True
    allow_short: bool = True

    # Target-position convention when the strategy emits no signal on a bar.
    # True  -> no signal means "flat" (exit).
    # False -> no signal means "hold the existing target" until an opposite
    #          signal arrives (stop-losses and liquidation still apply).
    exit_on_no_signal: bool = True

    # Risk controls
    max_position_pct: float = 20.0
    max_exposure_pct: float = 50.0
    stop_loss_bps: int | None = 200

    # Execution assumptions
    taker_fee_bps: int = 5
    slippage_bps: int = 10

    # Margin
    initial_margin_bps: int = 1000
    maintenance_margin_bps: int = 500

    # Accounting
    initial_equity: float = 10_000.0

    @property
    def feed_intervals(self) -> tuple[str, ...]:
        return ("1d", "4h", "1h") if self.use_1h_entry else ("1d", "4h")

    @property
    def base_interval(self) -> str:
        return "1h" if self.use_1h_entry else "4h"

    def strategy_config(self) -> TrendFollowingConfig:
        """Build the real strategy config.

        ``TrendFollowingConfig`` is a plain class with class-level defaults and
        no generated ``__init__``, so attributes are assigned on an instance.
        Only fields the strategy itself defines are touched.
        """
        config = TrendFollowingConfig()
        config.ema_fast_1d = self.ema_fast_1d
        config.ema_slow_1d = self.ema_slow_1d
        config.ema_fast_4h = self.ema_fast_4h
        config.ema_slow_4h = self.ema_slow_4h
        config.use_1h_entry = self.use_1h_entry
        config.ema_1h_period = self.ema_1h_period
        config.max_position_pct = self.max_position_pct
        config.max_exposure_pct = self.max_exposure_pct
        config.stop_loss_bps = self.stop_loss_bps
        config.use_slippage = self.slippage_bps > 0
        config.use_fees = self.taker_fee_bps > 0
        config.use_funding = False  # no historical funding observations exist
        return config

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ema_fast_1d": self.ema_fast_1d,
            "ema_slow_1d": self.ema_slow_1d,
            "ema_fast_4h": self.ema_fast_4h,
            "ema_slow_4h": self.ema_slow_4h,
            "use_1h_entry": self.use_1h_entry,
            "ema_1h_period": self.ema_1h_period,
            "allow_long": self.allow_long,
            "allow_short": self.allow_short,
            "exit_on_no_signal": self.exit_on_no_signal,
            "max_position_pct": self.max_position_pct,
            "max_exposure_pct": self.max_exposure_pct,
            "stop_loss_bps": self.stop_loss_bps,
            "taker_fee_bps": self.taker_fee_bps,
            "slippage_bps": self.slippage_bps,
            "initial_margin_bps": self.initial_margin_bps,
            "maintenance_margin_bps": self.maintenance_margin_bps,
            "initial_equity": self.initial_equity,
            "feed_intervals": list(self.feed_intervals),
            "base_interval": self.base_interval,
        }


# ---------------------------------------------------------------------------
# Incremental EMA cache
# ---------------------------------------------------------------------------


class _EMACache:
    """Memoised, incrementally-extended equivalent of ``trend_following._ema``.

    ``_ema`` re-sorts the whole history and recomputes from the first bar on
    every call.  Because the strategy only ever appends bars in chronological
    order, the EMA of a longer prefix can be obtained by extending the EMA of a
    shorter one.  The arithmetic is identical — the recursion is the same and
    the seed is the same SMA — so results match the reference implementation
    exactly (asserted in ``tests/test_phase_4_1_2_alignment.py``).
    """

    def __init__(self) -> None:
        self._state: dict[tuple[int, int], tuple[int, float]] = {}

    def ema(self, candles: list[dict[str, Any]], period: int) -> float | None:
        if not candles or len(candles) < period:
            return None

        key = (id(candles), period)
        multiplier = 2.0 / (period + 1)
        state = self._state.get(key)

        if state is None:
            ema = sum(float(c["close"]) for c in candles[:period]) / period
            for candle in candles[period:]:
                ema = (float(candle["close"]) - ema) * multiplier + ema
            self._state[key] = (len(candles), ema)
            return ema

        done, ema = state
        for candle in candles[done:]:
            ema = (float(candle["close"]) - ema) * multiplier + ema
        self._state[key] = (len(candles), ema)
        return ema


@contextmanager
def cached_ema_context() -> Iterator[_EMACache]:
    """Temporarily swap ``trend_following._ema`` for the incremental version.

    Affects performance only: the patched function returns the same values as
    the original for append-only, chronologically ordered candle histories.
    """
    cache = _EMACache()
    original = tf._ema
    tf._ema = cache.ema  # type: ignore[assignment]
    try:
        yield cache
    finally:
        tf._ema = original  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------


@dataclass
class SimResult:
    """Outcome of simulating one variant on one market over one window."""

    symbol: str
    config_name: str
    base_interval: str
    trade_start_ms: int
    trade_end_ms: int
    initial_equity: float
    final_equity: float
    equity_curve: list[tuple[int, float]] = field(default_factory=list)
    trades: list[dict[str, Any]] = field(default_factory=list)
    signal_count: int = 0
    long_signal_count: int = 0
    short_signal_count: int = 0
    flat_signal_count: int = 0
    bars_with_position: int = 0
    bars_total: int = 0
    liquidations: int = 0
    stop_exits: int = 0
    funding_applied: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, include_trades: bool = True,
                include_equity: bool = True) -> dict[str, Any]:
        payload = {
            "symbol": self.symbol,
            "config_name": self.config_name,
            "base_interval": self.base_interval,
            "trade_start_ms": self.trade_start_ms,
            "trade_end_ms": self.trade_end_ms,
            "initial_equity": self.initial_equity,
            "final_equity": self.final_equity,
            "signal_count": self.signal_count,
            "long_signal_count": self.long_signal_count,
            "short_signal_count": self.short_signal_count,
            "flat_signal_count": self.flat_signal_count,
            "bars_with_position": self.bars_with_position,
            "bars_total": self.bars_total,
            "liquidations": self.liquidations,
            "stop_exits": self.stop_exits,
            "funding_applied": self.funding_applied,
            "metrics": self.metrics,
        }
        if include_trades:
            payload["trades"] = self.trades
        if include_equity:
            payload["equity_curve"] = [
                {"ts": ts, "equity": eq} for ts, eq in self.equity_curve
            ]
        return payload


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def _max_drawdown(equity: list[float], initial: float) -> tuple[float, int]:
    peak = initial
    worst = 0.0
    worst_duration = 0
    current = 0
    for value in equity:
        if value > peak:
            peak = value
            current = 0
            continue
        if peak > 0:
            dd = (peak - value) / peak * 100.0
            worst = max(worst, dd)
        current += 1
        worst_duration = max(worst_duration, current)
    return worst, worst_duration


def compute_metrics(result: SimResult) -> dict[str, Any]:
    """Derive performance statistics from a completed simulation."""
    trades = result.trades
    equities = [eq for _ts, eq in result.equity_curve]

    total_return_pct = (
        (result.final_equity - result.initial_equity) / result.initial_equity * 100.0
        if result.initial_equity > 0
        else 0.0
    )

    gross_pnl = sum(t["gross_pnl"] for t in trades)
    fees = sum(t["fees"] for t in trades)
    slippage_cost = sum(t["slippage_cost"] for t in trades)
    net_pnl = sum(t["net_pnl"] for t in trades)

    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] < 0]
    gross_wins = sum(t["net_pnl"] for t in wins)
    gross_losses = abs(sum(t["net_pnl"] for t in losses))

    win_rate = len(wins) / len(trades) if trades else 0.0
    profit_factor = (gross_wins / gross_losses) if gross_losses > 0 else (
        float("inf") if gross_wins > 0 else 0.0
    )
    expectancy = (net_pnl / len(trades)) if trades else 0.0

    # --- per-bar returns for risk statistics ------------------------------
    interval_ms = INTERVAL_MS[result.base_interval]
    bars_per_year = MS_PER_YEAR / interval_ms
    returns: list[float] = []
    for i in range(1, len(equities)):
        prev = equities[i - 1]
        if prev > 0:
            returns.append((equities[i] - prev) / prev)

    sharpe = None
    sortino = None
    if len(returns) > 2:
        mean_r = sum(returns) / len(returns)
        var = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
        sd = math.sqrt(var)
        if sd > 0:
            sharpe = mean_r / sd * math.sqrt(bars_per_year)
        downside = [r for r in returns if r < 0]
        if len(downside) > 1:
            dd_mean = sum(downside) / len(downside)
            dd_var = sum((r - dd_mean) ** 2 for r in downside) / (len(downside) - 1)
            dd_sd = math.sqrt(dd_var)
            if dd_sd > 0:
                sortino = mean_r / dd_sd * math.sqrt(bars_per_year)

    max_dd, max_dd_bars = _max_drawdown(equities, result.initial_equity)

    span_ms = max(1, result.trade_end_ms - result.trade_start_ms)
    years = span_ms / MS_PER_YEAR
    avg_equity = (sum(equities) / len(equities)) if equities else result.initial_equity
    traded_notional = sum(t["notional_entry"] + t["notional_exit"] for t in trades)
    turnover = (traded_notional / avg_equity / years) if avg_equity > 0 and years > 0 else 0.0

    exposure = (
        result.bars_with_position / result.bars_total if result.bars_total else 0.0
    )

    return {
        "trades": len(trades),
        "long_trades": sum(1 for t in trades if t["side"] == "long"),
        "short_trades": sum(1 for t in trades if t["side"] == "short"),
        "gross_pnl": round(gross_pnl, 6),
        "net_pnl": round(net_pnl, 6),
        "fees": round(fees, 6),
        "slippage_cost": round(slippage_cost, 6),
        "win_rate": round(win_rate, 6),
        "profit_factor": None if profit_factor == float("inf") else round(profit_factor, 6),
        "profit_factor_unbounded": profit_factor == float("inf"),
        "expectancy": round(expectancy, 6),
        "total_return_pct": round(total_return_pct, 6),
        "sharpe": None if sharpe is None else round(sharpe, 6),
        "sortino": None if sortino is None else round(sortino, 6),
        "max_drawdown_pct": round(max_dd, 6),
        "max_drawdown_bars": max_dd_bars,
        "turnover_per_year": round(turnover, 6),
        "exposure": round(exposure, 6),
        "avg_bars_held": (
            round(sum(t["bars_held"] for t in trades) / len(trades), 4) if trades else None
        ),
        "liquidations": result.liquidations,
        "stop_exits": result.stop_exits,
        "years": round(years, 6),
        "bars": result.bars_total,
    }


# ---------------------------------------------------------------------------
# Eligibility
# ---------------------------------------------------------------------------


def eligible_start_ms(
    series: dict[str, list[dict[str, Any]]],
    config: Phase412Config,
) -> int | None:
    """Earliest timestamp at which every required timeframe is warmed up.

    Warm-up counts come straight from the unmodified strategy: it needs
    ``max(ema_fast_1d, ema_slow_1d)`` daily bars, ``max(ema_fast_4h,
    ema_slow_4h)`` 4H bars, and — only when the 1H refinement is enabled —
    ``ema_1h_period`` hourly bars.  Returns the completion timestamp of the
    last-arriving required bar.
    """
    required = {
        "1d": max(config.ema_fast_1d, config.ema_slow_1d),
        "4h": max(config.ema_fast_4h, config.ema_slow_4h),
    }
    if config.use_1h_entry:
        required["1h"] = config.ema_1h_period

    latest: int | None = None
    for interval, count in required.items():
        bars = series.get(interval) or []
        if len(bars) < count:
            return None
        completion = int(bars[count - 1]["timestamp"]) + INTERVAL_MS[interval]
        latest = completion if latest is None else max(latest, completion)
    return latest


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------


def _market_event(bar: dict[str, Any], interval: str, symbol: str) -> MarketEvent:
    """Build a MarketEvent that is only observable once the bar has completed."""
    return MarketEvent(
        timestamp_ms=int(bar["timestamp"]) + INTERVAL_MS[interval],
        symbol=symbol,
        interval=interval,
        open_px=float(bar["open"]),
        high_px=float(bar["high"]),
        low_px=float(bar["low"]),
        close_px=float(bar["close"]),
        volume=float(bar["volume"]),
        open_time_ms=int(bar["timestamp"]),
    )


def _merged_feed_events(
    series: dict[str, list[dict[str, Any]]],
    intervals: tuple[str, ...],
    symbol: str,
) -> list[tuple[int, int, MarketEvent]]:
    """Merge all feed intervals into one chronological delivery order.

    Sort key: completion timestamp, then coarsest interval first.  Everything
    completing at the same instant is delivered before any decision is taken at
    that instant.
    """
    def _events_for(interval: str):
        # A named function (rather than a generator expression) binds
        # `interval` per call; a generator expression would capture the loop
        # variable late and label every event with the final interval.
        step = INTERVAL_MS[interval]
        rank = _DELIVERY_RANK[interval]
        for bar in series.get(interval) or []:
            yield (
                int(bar["timestamp"]) + step,
                rank,
                _market_event(bar, interval, symbol),
            )

    merged = heapq.merge(
        *[_events_for(interval) for interval in intervals],
        key=lambda item: (item[0], item[1]),
    )
    return list(merged)


def simulate_symbol(
    symbol: str,
    series: dict[str, list[dict[str, Any]]],
    config: Phase412Config,
    *,
    trade_start_ms: int | None = None,
    trade_end_ms: int | None = None,
) -> SimResult | None:
    """Run one variant on one market.

    Parameters
    ----------
    series
        ``{"1d": bars, "4h": bars, "1h": bars}`` loaded ascending by open time.
    trade_start_ms, trade_end_ms
        Half-open trading window ``[start, end)`` on base-bar open times.  Bars
        before ``trade_start_ms`` are still delivered to the strategy, so the
        indicator warm-up is genuine rather than skipped.  ``None`` means "from
        the first eligible bar" / "through the last bar".
    """
    if not series.get(config.base_interval):
        return None

    eligibility = eligible_start_ms(series, config)
    if eligibility is None:
        return None

    start = eligibility if trade_start_ms is None else max(trade_start_ms, eligibility)
    end = trade_end_ms

    base_bars = series[config.base_interval]
    if not base_bars:
        return None
    if end is None:
        end = int(base_bars[-1]["timestamp"]) + INTERVAL_MS[config.base_interval]
    if start >= end:
        return None

    strategy = TrendFollowingStrategy(config.strategy_config())
    feed = _merged_feed_events(series, config.feed_intervals, symbol)
    feed_head = 0

    slippage = SlippageModel(basis_points=config.slippage_bps)
    position_pct = min(config.max_position_pct, config.max_exposure_pct) / 100.0

    # Accounting model: ``cash`` holds realised equity only (initial equity,
    # minus fees, plus realised trade P&L).  Unrealised P&L is added on top to
    # obtain mark-to-market equity.  This is sign-correct for both directions.
    cash = config.initial_equity
    position: dict[str, Any] | None = None
    blocked_side: str | None = None
    target: str = "flat"
    final_bar: dict[str, Any] | None = None
    trades: list[dict[str, Any]] = []
    equity_curve: list[tuple[int, float]] = []

    counters = {
        "signal_count": 0,
        "long_signal_count": 0,
        "short_signal_count": 0,
        "flat_signal_count": 0,
        "bars_with_position": 0,
        "bars_total": 0,
        "liquidations": 0,
        "stop_exits": 0,
    }

    def close_position(
        bar: dict[str, Any],
        reason: str,
        bar_index: int,
        forced_px: float | None = None,
    ) -> None:
        nonlocal cash, position
        assert position is not None
        raw_px = float(bar["open"]) if forced_px is None else forced_px
        side_out = "sell" if position["side"] == "long" else "buy"
        exit_px = slippage.apply_slip(raw_px, side_out, position["qty"])
        notional_exit = exit_px * position["qty"]
        fee = notional_exit * config.taker_fee_bps / 10_000.0

        gross = (
            (exit_px - position["entry_px"]) * position["qty"]
            if position["side"] == "long"
            else (position["entry_px"] - exit_px) * position["qty"]
        )
        cash += gross - fee
        fees_total = position["entry_fee"] + fee
        trades.append(
            {
                "symbol": symbol,
                "side": position["side"],
                "entry_ts": position["entry_ts"],
                "exit_ts": int(bar["timestamp"]),
                "entry_px": round(position["entry_px"], 10),
                "exit_px": round(exit_px, 10),
                "qty": position["qty"],
                "notional_entry": position["notional_entry"],
                "notional_exit": notional_exit,
                "gross_pnl": gross,
                "fees": fees_total,
                "slippage_cost": position["entry_slip"]
                + abs((raw_px - exit_px) * position["qty"]),
                "net_pnl": gross - fees_total,
                "exit_reason": reason,
                "bars_held": max(1, bar_index - position["entry_bar"]),
            }
        )
        position = None

    for bar_index, bar in enumerate(base_bars):
        open_time = int(bar["timestamp"])
        bar_close_ms = open_time + INTERVAL_MS[config.base_interval]

        # --- deliver every bar that completed at or before this bar's open ---
        pending_signal = None
        fed_any = False
        while feed_head < len(feed) and feed[feed_head][0] <= open_time:
            _completion, _rank, event = feed[feed_head]
            pending_signal = strategy.on_market_event(event)
            fed_any = True
            feed_head += 1

        in_window = start <= open_time < end
        if not in_window:
            continue

        final_bar = bar
        counters["bars_total"] += 1

        # A decision is only refreshed when new information arrived; a bar gap
        # must not be interpreted as "the strategy went flat".
        if fed_any:
            if pending_signal is None:
                counters["flat_signal_count"] += 1
                if config.exit_on_no_signal:
                    target = "flat"
            else:
                target = pending_signal.direction
                counters["signal_count"] += 1
                if target == "long":
                    counters["long_signal_count"] += 1
                elif target == "short":
                    counters["short_signal_count"] += 1

        # --- apply the direction mask downstream of the strategy -------------
        direction = target
        if direction == "long" and not config.allow_long:
            direction = "flat"
        if direction == "short" and not config.allow_short:
            direction = "flat"
        if blocked_side is not None:
            if direction == blocked_side:
                direction = "flat"
            else:
                blocked_side = None

        current_side = position["side"] if position is not None else "flat"

        # --- target change: close, then reopen at this bar's open -------------
        if current_side != direction:
            if position is not None:
                close_position(bar, "target_change", bar_index)
            if direction != "flat":
                raw_px = float(bar["open"])
                side_in = "buy" if direction == "long" else "sell"
                notional_pre_slip = cash * position_pct
                qty_probe = notional_pre_slip / raw_px if raw_px > 0 else 0.0
                entry_px = slippage.apply_slip(raw_px, side_in, qty_probe)
                notional = qty_probe * entry_px
                if notional > 0 and entry_px > 0:
                    qty = notional_pre_slip / entry_px
                    notional = qty * entry_px
                    fee = notional * config.taker_fee_bps / 10_000.0
                    cash -= fee
                    position = {
                        "side": direction,
                        "qty": qty,
                        "entry_px": entry_px,
                        "entry_ts": open_time,
                        "entry_fee": fee,
                        "notional_entry": notional,
                        "entry_slip": abs((raw_px - entry_px) * qty),
                        "entry_bar": bar_index,
                    }

        # --- risk checks within this bar (no future information) --------------
        if position is not None:
            exit_px_forced: float | None = None
            is_liquidation = False
            if config.stop_loss_bps is not None:
                sl = config.stop_loss_bps / 10_000.0
                if position["side"] == "long":
                    stop_px = position["entry_px"] * (1.0 - sl)
                    if float(bar["low"]) <= stop_px:
                        exit_px_forced = min(float(bar["open"]), stop_px)
                else:
                    stop_px = position["entry_px"] * (1.0 + sl)
                    if float(bar["high"]) >= stop_px:
                        exit_px_forced = max(float(bar["open"]), stop_px)

            if exit_px_forced is None:
                liq_px = compute_liquidation_price(
                    notional=position["notional_entry"],
                    entry_px=position["entry_px"],
                    side=position["side"],
                    initial_margin_bps=config.initial_margin_bps,
                    maintenance_margin_bps=config.maintenance_margin_bps,
                )
                if liq_px is not None:
                    if position["side"] == "long" and float(bar["low"]) <= liq_px:
                        exit_px_forced = min(float(bar["open"]), liq_px)
                        is_liquidation = True
                    elif position["side"] == "short" and float(bar["high"]) >= liq_px:
                        exit_px_forced = max(float(bar["open"]), liq_px)
                        is_liquidation = True

            if exit_px_forced is not None:
                if is_liquidation:
                    counters["liquidations"] += 1
                    reason = "liquidation"
                else:
                    counters["stop_exits"] += 1
                    reason = "stop_loss"
                stopped_side = position["side"]
                close_position(bar, reason, bar_index, forced_px=exit_px_forced)
                blocked_side = stopped_side

        # --- mark to market at this bar's close ------------------------------
        close_px = float(bar["close"])
        if position is not None:
            counters["bars_with_position"] += 1
            unrealized = (
                (close_px - position["entry_px"]) * position["qty"]
                if position["side"] == "long"
                else (position["entry_px"] - close_px) * position["qty"]
            )
            equity = cash + unrealized
        else:
            equity = cash

        equity_curve.append((bar_close_ms, equity))

    # --- close any residual position at the last in-window close -------------
    if position is not None and final_bar is not None:
        last_close_bar = dict(final_bar)
        last_close_bar["open"] = float(final_bar["close"])
        close_position(
            last_close_bar,
            "end_of_window",
            counters["bars_total"] - 1,
        )
        if equity_curve:
            equity_curve[-1] = (equity_curve[-1][0], cash)

    final_equity = equity_curve[-1][1] if equity_curve else config.initial_equity

    result = SimResult(
        symbol=symbol,
        config_name=config.name,
        base_interval=config.base_interval,
        trade_start_ms=start,
        trade_end_ms=end,
        initial_equity=config.initial_equity,
        final_equity=final_equity,
        equity_curve=equity_curve,
        trades=trades,
        funding_applied=0.0,
        **counters,
    )
    result.metrics = compute_metrics(result)
    return result
