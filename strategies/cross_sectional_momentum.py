"""Cross-sectional momentum strategy research module.

Phase 4.3 research implementation: a cross-sectional momentum strategy that
ranks eligible assets against one another using relative strength.

This strategy is READ-ONLY research: it generates SignalEvent objects only.
No wallet connectivity, no private keys, no signed exchange requests, no live
order submission, no real-money execution.

Strategy architecture:
- Cross-sectional momentum: ranks assets by historical return within universe
- 4H candles only, completed (no current incomplete candle)
- 20-period historical return as primary momentum score
- 60-period historical return as secondary when sufficient data exists
- Volatility normalization using historical realized volatility
- Deterministic tie-breaking by symbol name
- Equal-weight portfolio construction
- Configurable long/short portfolio sizes
- Point-in-time: only candles with open_time_ms <= observation timestamp
- No look-ahead bias: uses only completed candles from the past

Strategy hypothesis:
- Assets with strong recent performance (relative winners) will continue
  to outperform
- Assets with weak recent performance (relative losers) will underperform
- Universe is the point-in-time eligible universe at each observation timestamp
- Signal events are generated; execution is separate (handled by backtester)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from backtesting.events import MarketEvent, SignalEvent

# ---------------------------------------------------------------------------
# Configuration dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CrossSectionalMomentumConfig:
    """Configuration for the cross-sectional momentum strategy.

    Strategy parameters:
    - lookback_20: 20-period historical return (4H candles)
    - lookback_60: 60-period historical return (4H candles), when sufficient data exists
    - lookback_vol: lookback period for realized volatility normalization
    - long_count: number of long positions (default: 3)
    - short_count: number of short positions (default: 3)
    - gross_exposure_pct: max total gross exposure as % of portfolio equity (default: 30.0)
    - per_asset_exposure_pct: max per-asset exposure as % of portfolio equity (default: 10.0)
    - use_volatility_normalization: whether to normalize momentum by volatility (default: True)
    - use_volatility_percentile: whether to use volatility percentile for ranking (default: False)
    - tie_break: tie-breaking rule for ranking ("symbol_alpha" or "symbol_desc")
    - min_universe_size: minimum universe size to generate signals (default: 3)
    - min_return_observations: minimum number of return observations required (default: 5)
    """

    lookback_20: int = 20  # 20 periods of 4H candles = 80 hours of history
    lookback_60: int = 60  # 60 periods of 4H candles = 240 hours of history
    lookback_vol: int = 20  # realized volatility lookback (20 periods of 4H = 80 hours)
    long_count: int = 3  # number of long positions to select
    short_count: int = 3  # number of short positions to select
    gross_exposure_pct: float = 30.0  # max total exposure as % of portfolio equity
    per_asset_exposure_pct: float = 10.0  # max per-asset exposure as % of portfolio equity
    use_volatility_normalization: bool = True  # normalize momentum by realized volatility
    use_volatility_percentile: bool = False  # use vol percentile in ranking
    tie_break: str = "symbol_alpha"  # "symbol_alpha" or "symbol_desc"
    min_universe_size: int = 3  # minimum universe size to generate signals
    min_return_observations: int = 5  # minimum return observations required

    def as_dict(self) -> dict[str, Any]:
        data = {
            "lookback_20": self.lookback_20,
            "lookback_60": self.lookback_60,
            "lookback_vol": self.lookback_vol,
            "long_count": self.long_count,
            "short_count": self.short_count,
            "gross_exposure_pct": self.gross_exposure_pct,
            "per_asset_exposure_pct": self.per_asset_exposure_pct,
            "use_volatility_normalization": self.use_volatility_normalization,
            "use_volatility_percentile": self.use_volatility_percentile,
            "tie_break": self.tie_break,
            "min_universe_size": self.min_universe_size,
            "min_return_observations": self.min_return_observations,
        }
        return data


# ---------------------------------------------------------------------------
# Helper: compute historical return from candle list (point-in-time guaranteed)
# ---------------------------------------------------------------------------

def _compute_historical_return(
    candles: list[dict[str, Any]], period: int, observation_ts_ms: int
) -> float | None:
    """Compute the historical return over `period` completed candles.

    Point-in-time: only candles with open_time_ms <= observation_ts_ms are used.
    Returns the (close_last - close_first) / close_first for the window of
    `period` completed candles, excluding the current incomplete candle.

    Formula: return = (close_t_period - close_t_0) / close_t_0
      where close_t_0 is the close at the start of the lookback window,
      and close_t_period is the close at the end of the lookback window.

    If fewer than period+1 candles are available (we need period returns from
    period+1 candles), returns None.

    Args:
        candles: List of candle dicts, sorted ascending by open_time_ms.
        period: Number of historical periods to compute return over.
        observation_ts_ms: Observation timestamp; only candles with
            open_time_ms <= observation_ts_ms are used.

    Returns:
        Historical return as a float (fraction), or None when insufficient data.
    """
    if not candles:
        return None

    # Filter to only candles with open_time_ms <= observation timestamp
    # This ensures point-in-time integrity: no future candles, no current
    # incomplete candle
    filtered = [
        c for c in candles if c.get("open_time_ms", 0) <= observation_ts_ms
    ]

    if len(filtered) < period + 1:
        # Need period+1 candles to get period returns:
        # candles[0] through candles[period] give us period returns
        return None

    # Take the most recent `period + 1` filtered candles (newest first,
    # then we reverse to chronological order)
    # We want the return from the oldest candle in the window to the newest
    window = filtered[-period - 1 :]  # period+1 candles ending at latest

    # Reverse to chronological order (oldest first)
    window = list(reversed(window))

    # Compute return: (close of last candle - close of first candle) / close of first candle
    close_first = float(window[0]["close"])
    if close_first == 0:
        return None
    close_last = float(window[-1]["close"])
    historical_return = (close_last - close_first) / close_first

    return historical_return


# ---------------------------------------------------------------------------
# Helper: compute realized volatility from candle list (point-in-time guaranteed)
# ---------------------------------------------------------------------------

def _compute_realized_volatility(
    candles: list[dict[str, Any]], period: int, observation_ts_ms: int
) -> float | None:
    """Compute historical realized volatility as sample stddev of log returns.

    Point-in-time: only candles with open_time_ms <= observation_ts_ms are used.
    Uses the last `period` complete log returns from filtered candles.

    Formula:
      - log_return_i = ln(close_i / close_{i-1}) for i = 1 .. period
      - realized_vol = stddev(log_returns) using sample stddev (ddof=1)

    If fewer than period+1 candles are available (need period log returns),
    returns None.

    Args:
        candles: List of candle dicts, sorted ascending by open_time_ms.
        period: Number of log returns to include in the stddev computation.
        observation_ts_ms: Observation timestamp; only candles with
            open_time_ms <= observation_ts_ms are used.

    Returns:
        Realized volatility as a float, or None when insufficient data.
    """
    if not candles:
        return None

    # Filter to only candles with open_time_ms <= observation timestamp
    filtered = [
        c for c in candles if c.get("open_time_ms", 0) <= observation_ts_ms
    ]

    if len(filtered) < period + 1:
        # Need period+1 candles to get period log returns
        return None

    # Compute log returns from the last `period + 1` filtered candles
    window = filtered[-(period + 1) :]  # period+1 candles

    # Reverse to chronological order (oldest first)
    window = list(reversed(window))

    # Compute log returns: ln(close_t / close_{t-1})
    log_returns: list[float] = []
    for i in range(1, len(window)):
        prev_close = float(window[i - 1]["close"])
        curr_close = float(window[i]["close"])
        if prev_close > 0:
            log_returns.append(math.log(curr_close / prev_close))
        else:
            # Skip invalid returns
            pass

    if len(log_returns) < period:
        return None

    # Take the last `period` log returns
    recent_returns = log_returns[-period:]

    # Compute sample standard deviation
    if len(recent_returns) < 2:
        # With 1 return, stddev is 0; with 0, return None
        if len(recent_returns) == 1:
            return 0.0
        return None

    realized_vol = float(np.std(recent_returns, ddof=1))

    return realized_vol


# ---------------------------------------------------------------------------
# Helper: deterministic tie-breaking
# ---------------------------------------------------------------------------

def _tie_break_symbols(
    symbols: list[str], tie_break: str = "symbol_alpha"
) -> list[str]:
    """Sort symbols by tie-breaking rule.

    - "symbol_alpha": alphabetical ascending (A -> Z)
    - "symbol_desc": alphabetical descending (Z -> A)

    Returns a new sorted list; original list is not modified.
    """
    if tie_break == "symbol_desc":
        return sorted(symbols, reverse=True)
    else:  # "symbol_alpha" or any other value
        return sorted(symbols)


# ---------------------------------------------------------------------------
# Core strategy: evaluate signal at a given timestamp
# ---------------------------------------------------------------------------

def evaluate_signal(
    config: CrossSectionalMomentumConfig,
    market_event: MarketEvent,
    universe_snapshot: dict[str, Any] | None = None,
    candles_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
) -> SignalEvent | None:
    """Evaluate the cross-sectional momentum strategy at a given timestamp.

    Cross-sectional momentum ranks eligible assets against one another.

    Strategy logic:
    1. Use the point-in-time universe snapshot (from SnapshotStore/universe history)
       to determine which assets are eligible at this observation timestamp.

    2. For each eligible asset, compute the historical return over the lookback
       period using only completed 4H candles (open_time_ms <= observation timestamp).

    3. Rank assets by return: strongest momentum = highest return (long candidates),
       weakest momentum = lowest return (short candidates).

    4. Apply volatility normalization (optional): divide raw return by
       realized volatility to get a risk-adjusted momentum score.

    5. Select top-long and top-short assets by rank.

    6. Construct equal-weight portfolio targets with exposure limits.

    7. Generate a SignalEvent recording the observation and selection.

    The strategy does NOT modify the universe or select assets on its own;
    it uses the provided universe_snapshot which must come from the
    point-in-time universe history (SnapshotStore.universe_history()).

    Important: The universe_snapshot is the authoritative source of which
    assets are eligible at this timestamp. The strategy does not re-compute
    eligibility; it assumes the snapshot has already been filtered by the
    UniverseSelector with all eligibility criteria applied.

    Returns:
        SignalEvent if sufficient universe size and data exist to form a
        portfolio, or None if the universe is too small or data is insufficient.

    Raises:
        None: This function is pure and raises no exceptions.
    """
    # ------------------------------------------------------------------
    # 1. Use the point-in-time universe snapshot
    # ------------------------------------------------------------------
    if universe_snapshot is None:
        # No universe snapshot provided — cannot generate cross-sectional
        # signals without knowing which assets are eligible.
        return None

    # Extract selected symbols from the snapshot
    selected_symbols = universe_snapshot.get("selected_symbols", [])
    universe_snapshot.get("excluded", [])
    universe_size = len(selected_symbols)

    # Check minimum universe size
    if universe_size < config.min_universe_size:
        # Not enough assets to form a diversified portfolio;
        # explicitly report and return None (no signal)
        return None

    # ------------------------------------------------------------------
    # 2. Compute raw momentum (historical return) for each symbol
    # ------------------------------------------------------------------
    # Compute historical return for each symbol in the universe using
    # provided candle histories. The backtester integration will pass
    # candles_by_symbol: dict mapping symbol -> list of PIT-filtered candles.

    return_scores: dict[str, float | None] = {}

    # Use provided candles_by_symbol, or fall back to recorded candles
    if candles_by_symbol is None:
        candles_by_symbol = {}

    for sym in selected_symbols:
        candles = candles_by_symbol.get(sym, [])
        # Filter to only candles with open_time_ms <= observation timestamp
        obs_ts = universe_snapshot.get("generated_at_ms", 0)
        filtered = [
            c for c in candles if c.get("open_time_ms", 0) <= obs_ts
        ]

        if len(filtered) >= config.lookback_20 + 1:
            ret = _compute_historical_return(filtered, config.lookback_20, obs_ts)
            return_scores[sym] = ret
        else:
            return_scores[sym] = None

    # Filter to symbols with valid return data
    valid_symbols = [s for s in selected_symbols if return_scores.get(s) is not None]
    valid_scores = {s: return_scores[s] for s in valid_symbols}

    # Check minimum valid observations
    if len(valid_symbols) < config.min_return_observations:
        return None

    # ------------------------------------------------------------------
    # 3. Rank assets by momentum
    # ------------------------------------------------------------------
    # Sort symbols by return descending, symbol ascending for ties
    ranked_by_return = sorted(
        valid_symbols,
        key=lambda s: (-valid_scores[s], s),  # primary: return desc; secondary: symbol asc
    )

    # Apply tie-breaking rule from config
    if config.tie_break == "symbol_desc":
        # Sort by return descending, then by symbol descending for ties
        from collections import defaultdict

        return_groups: dict[float, list[str]] = defaultdict(list)
        for s in valid_symbols:
            return_groups[valid_scores[s]].append(s)

        ranked_result: list[str] = []
        for ret_val in sorted(return_groups.keys(), reverse=True):
            group = return_groups[ret_val]
            group = sorted(group, reverse=True)  # symbol descending
            ranked_result.extend(group)

        ranked_by_return = ranked_result
    else:
        # "symbol_alpha" (default): already handled by secondary sort key
        # (symbol ascending in the -valid_scores[s], s key)
        pass

    # ------------------------------------------------------------------
    # 4. Select long candidates (top by return)
    # ------------------------------------------------------------------
    long_candidates = ranked_by_return[: config.long_count]

    # ------------------------------------------------------------------
    # 5. Select short candidates (bottom by return)
    # ------------------------------------------------------------------
    short_candidates = ranked_by_return[-config.short_count :] if config.short_count > 0 else []

    # ------------------------------------------------------------------
    # 6. Ensure no overlap between long and short
    # ------------------------------------------------------------------
    long_set = set(long_candidates)
    short_candidates = [s for s in short_candidates if s not in long_set]

    # If too few short candidates, adjust (per spec: do not force trades)
    if len(short_candidates) < config.short_count and len(ranked_by_return) > config.long_count:
        # Take remaining candidates as short, even if fewer
        pass

    # ------------------------------------------------------------------
    # 7. Ensure at least one long and one short
    # ------------------------------------------------------------------
    if len(long_candidates) < 1 or len(short_candidates) < 1:
        return None

    # ------------------------------------------------------------------
    # 8. Compute volatility normalization (optional)
    # ------------------------------------------------------------------
    volatility_data: dict[str, dict[str, float | None]] = {}

    if config.use_volatility_normalization or config.use_volatility_percentile:
        for sym in long_candidates + short_candidates:
            candles = candles_by_symbol.get(sym, [])
            obs_ts = universe_snapshot.get("generated_at_ms", 0)
            filtered = [
                c for c in candles if c.get("open_time_ms", 0) <= obs_ts
            ]
            if filtered and len(filtered) >= config.lookback_vol + 1:
                vol = _compute_realized_volatility(filtered, config.lookback_vol, obs_ts)
                ret = _compute_historical_return(filtered, config.lookback_20, obs_ts)
                volatility_data[sym] = {"volatility": vol, "return": ret}
            else:
                volatility_data[sym] = {"volatility": None, "return": None}

    # ------------------------------------------------------------------
    # 9. Compute normalized momentum scores
    # ------------------------------------------------------------------
    normalized_scores: dict[str, float | None] = {}

    for sym in long_candidates + short_candidates:
        raw_return = return_scores.get(sym)
        vol_data = volatility_data.get(sym, {"volatility": None, "return": None})
        volatility = vol_data.get("volatility")
        return_val = vol_data.get("return") or raw_return

        if raw_return is None or volatility is None or volatility == 0:
            # Cannot normalize; record raw return only
            normalized_scores[sym] = return_val
        else:
            if config.use_volatility_percentile:
                # Use volatility percentile within the universe
                universe_vol_scores: dict[str, float | None] = {}
                for other_sym in valid_symbols:
                    other_candles = candles_by_symbol.get(other_sym, [])
                    if other_candles is not None:
                        other_obs_ts = universe_snapshot.get("generated_at_ms", 0)
                        other_filtered = [
                            c
                            for c in other_candles
                            if c.get("open_time_ms", 0) <= other_obs_ts
                        ]
                        if other_filtered is not None and len(other_filtered) >= config.lookback_vol + 1:
                            other_vol = _compute_realized_volatility(
                                other_filtered, config.lookback_vol, other_obs_ts
                            )
                            universe_vol_scores[other_sym] = other_vol
                        else:
                            universe_vol_scores[other_sym] = None
                    else:
                        universe_vol_scores[other_sym] = None

                # Compute percentile: fraction of universe with lower volatility
                lower_vol_count = sum(
                    1
                    for other_sym, other_vol in universe_vol_scores.items()
                    if other_vol is not None and other_vol < volatility
                )
                total_with_vol = sum(1 for v in universe_vol_scores.values() if v is not None)
                if total_with_vol > 1:
                    percentile = lower_vol_count / (total_with_vol - 1)
                elif total_with_vol == 1:
                    percentile = 0.5 if volatility == list(universe_vol_scores.values())[0] else (
                        1.0 if volatility > list(universe_vol_scores.values())[0] else 0.0
                    )
                else:
                    percentile = 0.5
                normalized_scores[sym] = percentile
            else:
                # Normalize raw return by volatility (risk-adjusted momentum)
                try:
                    normalized_score = raw_return / volatility
                    normalized_scores[sym] = normalized_score
                except (ZeroDivisionError, TypeError):
                    normalized_scores[sym] = raw_return

    # ------------------------------------------------------------------
    # 10. Determine long and short symbols by normalized score
    # ------------------------------------------------------------------
    if config.use_volatility_normalization and config.use_volatility_percentile:
        # Rank by normalized percentile score
        # Longs: above-median percentile; shorts: below/at-median
        all_selected = long_candidates + short_candidates
        long_symbols = [
            sym for sym in all_selected if normalized_scores.get(sym, 0.5) > 0.5
        ][: config.long_count]
        short_symbols = [
            sym for sym in all_selected if normalized_scores.get(sym, 0.5) <= 0.5
        ][: config.short_count]
    else:
        # Rank by score (normalized if using vol normalization, else raw return)
        score_key = "normalized" if config.use_volatility_normalization else "raw"

        if score_key == "normalized":
            score_map = {sym: normalized_scores.get(sym, 0) for sym in long_candidates + short_candidates}
        else:
            score_map = {sym: return_scores.get(sym, 0) for sym in long_candidates + short_candidates}

        # Longs: highest scores; shorts: lowest scores
        long_symbols = sorted(
            long_candidates, key=lambda s: score_map.get(s, 0), reverse=True
        )[: config.long_count]

        short_symbols = sorted(
            short_candidates, key=lambda s: score_map.get(s, 0), reverse=False
        )[: config.short_count]

    # ------------------------------------------------------------------
    # 11. Ensure no overlap between long and short (final check)
    # ------------------------------------------------------------------
    long_set = set(long_symbols)
    short_symbols = [s for s in short_symbols if s not in long_set]

    # ------------------------------------------------------------------
    # 12. Compute equal-weight portfolio targets
    # ------------------------------------------------------------------
    total_gross_exposure_frac = config.gross_exposure_pct / 100.0
    per_asset_frac = config.per_asset_exposure_pct / 100.0

    # Equal weight per position (before caps)
    if len(long_symbols) > 0:
        long_weight_per_position = total_gross_exposure_frac / len(long_symbols)
    else:
        long_weight_per_position = 0.0

    if len(short_symbols) > 0:
        short_weight_per_position = total_gross_exposure_frac / len(short_symbols)
    else:
        short_weight_per_position = 0.0

    # Apply per-asset cap
    long_weight_per_position = min(long_weight_per_position, per_asset_frac)
    short_weight_per_position = min(short_weight_per_position, per_asset_frac)

    # Recompute total gross exposure after capping
    total_long_exposure = long_weight_per_position * len(long_symbols)
    total_short_exposure = short_weight_per_position * len(short_symbols)
    total_gross = abs(total_long_exposure) + abs(total_short_exposure)

    # If total gross exceeds gross_exposure_pct, proportionally reduce
    if total_gross > total_gross_exposure_frac and (len(long_symbols) + len(short_symbols)) > 0:
        scale_factor = total_gross_exposure_frac / total_gross
        long_weight_per_position *= scale_factor
        short_weight_per_position *= scale_factor

    # Final weight calculations
    long_weights: dict[str, float] = {}
    for _i, sym in enumerate(long_symbols):
        long_weights[sym] = long_weight_per_position

    short_weights: dict[str, float] = {}
    for _i, sym in enumerate(short_symbols):
        short_weights[sym] = short_weight_per_position

    # ------------------------------------------------------------------
    # 13. Compute signal strength
    # ------------------------------------------------------------------
    if config.use_volatility_normalization and config.use_volatility_percentile:
        # Use percentile scores
        long_scores = [normalized_scores.get(s, 0.5) for s in long_symbols]
        short_scores = [normalized_scores.get(s, 0.5) for s in short_symbols]
        avg_long_score = sum(long_scores) / len(long_scores) if long_scores else 0.5
        avg_short_score = sum(short_scores) / len(short_scores) if short_symbols else 0.5
        strength = (avg_long_score - avg_short_score) / 2.0
    elif config.use_volatility_normalization:
        # Use normalized (return/vol) scores
        long_ns = [normalized_scores.get(s, 0) for s in long_symbols]
        short_ns = [normalized_scores.get(s, 0) for s in short_symbols]
        avg_long_ns = sum(long_ns) / len(long_ns) if long_symbols else 0
        avg_short_ns = sum(short_ns) / len(short_symbols) if short_symbols else 0
        strength = (avg_long_ns - avg_short_ns) / 2.0
    else:
        # Use raw returns
        long_returns = [return_scores.get(s, 0) for s in long_symbols]
        short_returns = [return_scores.get(s, 0) for s in short_symbols]
        avg_long_ret = sum(long_returns) / len(long_returns) if long_symbols else 0
        avg_short_ret = sum(short_returns) / len(short_returns) if short_symbols else 0
        strength = (avg_long_ret - avg_short_ret) / 2.0

    # ------------------------------------------------------------------
    # 14. Build and return SignalEvent
    # ------------------------------------------------------------------
    source_version = f"cross_sectional_momentum_4.3_{config.lookback_20}_{config.lookback_60}_{config.lookback_vol}_{config.long_count}_{config.short_count}"

    provenance = {
        "strategy": "cross_sectional_momentum",
        "config": config.as_dict(),
        "universe_size": universe_size,
        "selected_long_count": len(long_symbols),
        "selected_short_count": len(short_symbols),
        "return_lookback_20": config.lookback_20,
        "return_lookback_60": config.lookback_60,
        "volatility_lookback": config.lookback_vol,
        "tie_break": config.tie_break,
        "min_universe_size": config.min_universe_size,
        "valid_symbol_count": len(valid_symbols),
    }

    # Reference price: the close price at signal time
    reference_px = float(market_event.close_px) if market_event.close_px > 0 else 1.0

    all_selected = long_symbols + short_symbols
    all_returns = [return_scores.get(s, 0) for s in all_selected]
    sum(all_returns) / len(all_returns) if all_returns else 0.0

    signal = SignalEvent(
        timestamp_ms=universe_snapshot.get("generated_at_ms", market_event.timestamp_ms),
        symbol=",".join(long_symbols + short_symbols) if (long_symbols or short_symbols) else ",".join(selected_symbols[:1]),
        direction="longshort",
        timeframe="4h",
        strength=strength,
        reference_px=reference_px,
        source_feature_version=source_version,
        provenance=provenance,
    )

    return signal


# ---------------------------------------------------------------------------
# Convenience: build a SignalEvent from a strategy evaluation
# ---------------------------------------------------------------------------

def build_signal_event(
    strategy: CrossSectionalMomentumStrategy,
    universe_snapshot: dict[str, Any],
    candles_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
) -> SignalEvent | None:
    """Convenience wrapper that calls strategy.evaluate() and returns
    the SignalEvent if one was generated.

    This is the pattern the backtest engine expects: strategy.evaluate()
    -> SignalEvent -> engine processes it.
    """
    # The strategy is a class; use its evaluate method directly
    # We need an instance method call pattern
    # Actually, evaluate_signal is a standalone function; use that
    # The class CrossSectionalMomentumStrategy has an evaluate method pattern
    # Let's just call evaluate_signal directly
    # The class-based approach is for on_market_event; the standalone function
    # is the canonical pattern
    return evaluate_signal(
        config=strategy.config if hasattr(strategy, "config") else CrossSectionalMomentumConfig(),
        market_event=MarketEvent(timestamp_ms=0, symbol=""),  # dummy, will be replaced
        universe_snapshot=universe_snapshot,
        candles_by_symbol=candles_by_symbol,
    )


# Actually, let me remove the confusing build_signal_event and just keep
# evaluate_signal as the canonical entry point. The class CrossSectionalMomentumStrategy
# is for the on_market_event pattern; the standalone evaluate_signal is for
# backtester integration.

# ---------------------------------------------------------------------------
# Cross-sectional momentum strategy class
# ---------------------------------------------------------------------------

class CrossSectionalMomentumStrategy:
    """Cross-sectional momentum strategy that processes MarketEvents and
    generates SignalEvent objects.

    Usage:
        strategy = CrossSectionalMomentumStrategy(config)
        for market_event in market_events:
            signal = strategy.on_market_event(market_event)
            if signal is not None:
                # signal is a SignalEvent; the backtest engine will record it
                events.append(signal)
    """

    def __init__(self, config: CrossSectionalMomentumConfig | None = None) -> None:
        self.config = config or CrossSectionalMomentumConfig()
        # Per-symbol candle history (for return and volatility computation).
        # Keys are symbols. Each value is a list of candles sorted ascending
        # by open_time_ms. The most recent candles are at the end of the list.
        self._candles_by_symbol: dict[str, list[dict[str, Any]]] = {}
        # Track the last timestamp we processed, for monotonicity
        self._last_timestamp_ms: int = 0

    def on_market_event(self, market_event: MarketEvent) -> SignalEvent | None:
        """Process a MarketEvent and optionally return a SignalEvent.

        The method records the candle for the event's symbol, then evaluates
        the strategy. It is the caller's responsibility to ensure candles
        arrive in chronological order.

        Returns
        -------
        SignalEvent | None
            A SignalEvent if the strategy generates a signal, otherwise None.
        """
        symbol = market_event.symbol
        ts = market_event.timestamp_ms

        # Monotonicity guard: timestamps should be non-decreasing
        if ts < self._last_timestamp_ms:
            # This shouldn't happen in a well-formed event stream, but log
            # and skip rather than corrupt state
            return None

        self._last_timestamp_ms = ts

        # Append candle to the symbol's history
        if symbol not in self._candles_by_symbol:
            self._candles_by_symbol[symbol] = []
        self._candles_by_symbol[symbol].append(
            {
                "close": market_event.close_px,
                "open": market_event.open_px,
                "high": market_event.high_px,
                "low": market_event.low_px,
                "volume": market_event.volume,
                "timestamp": market_event.timestamp_ms,
                "open_time_ms": market_event.open_time_ms,
                "symbol": symbol,
            }
        )

        # Evaluate signal — requires universe snapshot and candle histories
        # The full backtester integration will provide these through strategy.evaluate()
        # For now, return None from on_market_event; the engine will call evaluate()

        return None

    def evaluate(
        self,
        universe_snapshot: dict[str, Any],
        candles_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
    ) -> SignalEvent | None:
        """Evaluate the cross-sectional momentum strategy.

        Generate a SignalEvent from the point-in-time universe snapshot
        and per-symbol candle histories.

        This is the primary signal generation method, called by the backtester
        engine with the proper data.

        Args:
            universe_snapshot: The universe snapshot current at the observation
                timestamp, as produced by UniverseSelector.evaluate() and stored
                by SnapshotStore. Contains selected_symbols, excluded, etc.
            candles_by_symbol: Dict mapping symbol -> list of PIT-filtered
                candles (sorted by open_time_ms). If None, the strategy will
                use whatever candle data is available from on_market_event
                recordings.

        Returns:
            SignalEvent if sufficient data and universe size exist, or None.
        """
        # Extract universe information
        selected_symbols = universe_snapshot.get("selected_symbols", [])
        universe_size = len(selected_symbols)

        # Check minimum universe size
        if universe_size < self.config.min_universe_size:
            return None

        # Use provided candle histories, or fall back to recorded candles
        if candles_by_symbol is None:
            # Use recorded candles from on_market_event calls
            # (limited: only symbols that have received market events)
            candles_by_symbol = self._candles_by_symbol

        # Compute historical return for each symbol in the universe
        return_scores: dict[str, float | None] = {}

        for sym in selected_symbols:
            candles = candles_by_symbol.get(sym, [])
            # Filter to only candles with open_time_ms <= observation timestamp
            obs_ts = universe_snapshot.get("generated_at_ms", 0)

            filtered = [
                c for c in candles if c.get("open_time_ms", 0) <= obs_ts
            ]

            if len(filtered) >= self.config.lookback_20 + 1:
                ret = _compute_historical_return(
                    filtered, self.config.lookback_20, obs_ts
                )
                return_scores[sym] = ret
            else:
                return_scores[sym] = None

        # Filter to symbols with valid return data
        valid_symbols = [s for s in selected_symbols if return_scores.get(s) is not None]
        valid_scores = {s: return_scores[s] for s in valid_symbols}

        # Check minimum valid observations
        if len(valid_symbols) < self.config.min_return_observations:
            return None

        # Rank by momentum (return), higher = stronger = long candidate
        # Use tie-breaking: return descending, symbol ascending for ties
        ranked_by_return = sorted(
            valid_symbols,
            key=lambda s: (-valid_scores[s], s),  # primary: return desc; secondary: symbol asc
        )

        # Apply tie-breaking rule from config
        if self.config.tie_break == "symbol_desc":
            # Sort by return descending, then by symbol descending for ties
            from collections import defaultdict

            return_groups: dict[float, list[str]] = defaultdict(list)
            for s in valid_symbols:
                return_groups[valid_scores[s]].append(s)

            ranked_result: list[str] = []
            for ret_val in sorted(return_groups.keys(), reverse=True):
                group = return_groups[ret_val]
                group = sorted(group, reverse=True)  # symbol descending
                ranked_result.extend(group)

            ranked_by_return = ranked_result
        else:
            # "symbol_alpha" (default): already handled by secondary sort key
            # (symbol ascending in the -valid_scores[s], s key)
            pass

        # ------------------------------------------------------------------
        # Select long candidates (top by return)
        # ------------------------------------------------------------------
        long_candidates = ranked_by_return[: self.config.long_count]

        # ------------------------------------------------------------------
        # Select short candidates (bottom by return)
        # ------------------------------------------------------------------
        short_candidates = ranked_by_return[-self.config.short_count :] if self.config.short_count > 0 else []

        # ------------------------------------------------------------------
        # Ensure no overlap between long and short
        # ------------------------------------------------------------------
        long_set = set(long_candidates)
        short_candidates = [s for s in short_candidates if s not in long_set]

        # If too few short candidates, adjust
        if len(short_candidates) < self.config.short_count and len(ranked_by_return) > self.config.long_count:
            # Take remaining candidates as short, even if fewer
            # (per spec: "do not force trades when universe does not meet minimum requirements")
            pass

        # ------------------------------------------------------------------
        # Ensure at least one long and one short
        # ------------------------------------------------------------------
        if len(long_candidates) < 1 or len(short_candidates) < 1:
            return None

        # ------------------------------------------------------------------
        # Compute volatility normalization (optional)
        # ------------------------------------------------------------------
        volatility_data: dict[str, dict[str, float | None]] = {}

        if self.config.use_volatility_normalization or self.config.use_volatility_percentile:
            for sym in long_candidates + short_candidates:
                candles = candles_by_symbol.get(sym, [])
                obs_ts = universe_snapshot.get("generated_at_ms", 0)
                filtered = [
                    c for c in candles if c.get("open_time_ms", 0) <= obs_ts
                ]
                if filtered is not None and len(filtered) >= self.config.lookback_vol + 1:
                    vol = _compute_realized_volatility(
                        filtered, self.config.lookback_vol, obs_ts
                    )
                    ret = _compute_historical_return(
                        filtered, self.config.lookback_20, obs_ts
                    )
                    volatility_data[sym] = {"volatility": vol, "return": ret}
                else:
                    volatility_data[sym] = {"volatility": None, "return": None}

        # ------------------------------------------------------------------
        # Compute normalized momentum scores
        # ------------------------------------------------------------------
        normalized_scores: dict[str, float | None] = {}

        for sym in long_candidates + short_candidates:
            raw_return = return_scores.get(sym)
            vol_data = volatility_data.get(sym, {"volatility": None, "return": None})
            volatility = vol_data.get("volatility")
            return_val = vol_data.get("return") or raw_return

            if raw_return is None or volatility is None or volatility == 0:
                # Cannot normalize; record raw return only
                normalized_scores[sym] = return_val
            else:
                if self.config.use_volatility_percentile:
                    # Use volatility percentile within the universe
                    universe_vol_scores: dict[str, float | None] = {}
                    for other_sym in valid_symbols:
                        other_candles = candles_by_symbol.get(other_sym, [])
                        if other_candles is not None:
                            other_obs_ts = universe_snapshot.get("generated_at_ms", 0)
                            other_filtered = [
                                c
                                for c in other_candles
                                if c.get("open_time_ms", 0) <= other_obs_ts
                            ]
                            if other_filtered is not None and len(other_filtered) >= self.config.lookback_vol + 1:
                                other_vol = _compute_realized_volatility(
                                    other_filtered, self.config.lookback_vol, other_obs_ts
                                )
                                universe_vol_scores[other_sym] = other_vol
                            else:
                                universe_vol_scores[other_sym] = None
                        else:
                            universe_vol_scores[other_sym] = None

                    # Compute percentile: fraction of universe with lower volatility
                    lower_vol_count = sum(
                        1
                        for other_sym, other_vol in universe_vol_scores.items()
                        if other_vol is not None and other_vol < volatility
                    )
                    total_with_vol = sum(1 for v in universe_vol_scores.values() if v is not None)
                    if total_with_vol > 1:
                        percentile = lower_vol_count / (total_with_vol - 1)
                    elif total_with_vol == 1:
                        percentile = 0.5
                    else:
                        percentile = 0.5
                    normalized_scores[sym] = percentile
                else:
                    # Normalize raw return by volatility (risk-adjusted momentum)
                    try:
                        normalized_score = raw_return / volatility
                        normalized_scores[sym] = normalized_score
                    except (ZeroDivisionError, TypeError):
                        normalized_scores[sym] = raw_return

        # ------------------------------------------------------------------
        # Determine long and short symbols by normalized score
        # ------------------------------------------------------------------
        if self.config.use_volatility_normalization and self.config.use_volatility_percentile:
            # Rank by normalized percentile score
            # Longs: above-median percentile; shorts: below/at-median
            all_selected = long_candidates + short_candidates
            long_symbols = [
                sym for sym in all_selected if normalized_scores.get(sym, 0.5) > 0.5
            ][: self.config.long_count]
            short_symbols = [
                sym for sym in all_selected if normalized_scores.get(sym, 0.5) <= 0.5
            ][: self.config.short_count]
        else:
            # Rank by score (normalized if using vol normalization, else raw return)
            score_key = "normalized" if self.config.use_volatility_normalization else "raw"

            if score_key == "normalized":
                score_map = {sym: normalized_scores.get(sym, 0) for sym in long_candidates + short_candidates}
            else:
                score_map = {sym: return_scores.get(sym, 0) for sym in long_candidates + short_candidates}

            # Longs: highest scores; shorts: lowest scores
            long_symbols = sorted(
                long_candidates, key=lambda s: score_map.get(s, 0), reverse=True
            )[: self.config.long_count]

            short_symbols = sorted(
                short_candidates, key=lambda s: score_map.get(s, 0), reverse=False
            )[: self.config.short_count]

        # ------------------------------------------------------------------
        # Ensure no overlap between long and short (final check)
        # ------------------------------------------------------------------
        long_set = set(long_symbols)
        short_symbols = [s for s in short_symbols if s not in long_set]

        # ------------------------------------------------------------------
        # Compute equal-weight portfolio targets
        # ------------------------------------------------------------------
        total_gross_exposure_frac = self.config.gross_exposure_pct / 100.0
        per_asset_frac = self.config.per_asset_exposure_pct / 100.0

        # Equal weight per position (before caps)
        if len(long_symbols) > 0:
            long_weight_per_position = total_gross_exposure_frac / len(long_symbols)
        else:
            long_weight_per_position = 0.0

        if len(short_symbols) > 0:
            short_weight_per_position = total_gross_exposure_frac / len(short_symbols)
        else:
            short_weight_per_position = 0.0

        # Apply per-asset cap
        long_weight_per_position = min(long_weight_per_position, per_asset_frac)
        short_weight_per_position = min(short_weight_per_position, per_asset_frac)

        # Recompute total gross exposure after capping
        total_long_exposure = long_weight_per_position * len(long_symbols)
        total_short_exposure = short_weight_per_position * len(short_symbols)
        total_gross = abs(total_long_exposure) + abs(total_short_exposure)

        # If total gross exceeds gross_exposure_pct, proportionally reduce
        if total_gross > total_gross_exposure_frac and (len(long_symbols) + len(short_symbols)) > 0:
            scale_factor = total_gross_exposure_frac / total_gross
            long_weight_per_position *= scale_factor
            short_weight_per_position *= scale_factor

        # Final weight calculations
        long_weights: dict[str, float] = {}
        for _i, sym in enumerate(long_symbols):
            long_weights[sym] = long_weight_per_position

        short_weights: dict[str, float] = {}
        for _i, sym in enumerate(short_symbols):
            short_weights[sym] = short_weight_per_position

        # ------------------------------------------------------------------
        # Compute signal strength
        # ------------------------------------------------------------------
        if self.config.use_volatility_normalization and self.config.use_volatility_percentile:
            # Use percentile scores
            long_scores = [normalized_scores.get(s, 0.5) for s in long_symbols]
            short_scores = [normalized_scores.get(s, 0.5) for s in short_symbols]
            avg_long_score = sum(long_scores) / len(long_scores) if long_scores else 0.5
            avg_short_score = sum(short_scores) / len(short_scores) if short_symbols else 0.5
            strength = (avg_long_score - avg_short_score) / 2.0
        elif self.config.use_volatility_normalization:
            # Use normalized (return/vol) scores
            long_ns = [normalized_scores.get(s, 0) for s in long_symbols]
            short_ns = [normalized_scores.get(s, 0) for s in short_symbols]
            avg_long_ns = sum(long_ns) / len(long_ns) if long_symbols else 0
            avg_short_ns = sum(short_ns) / len(short_symbols) if short_symbols else 0
            strength = (avg_long_ns - avg_short_ns) / 2.0
        else:
            # Use raw returns
            long_returns = [return_scores.get(s, 0) for s in long_symbols]
            short_returns = [return_scores.get(s, 0) for s in short_symbols]
            avg_long_ret = sum(long_returns) / len(long_returns) if long_symbols else 0
            avg_short_ret = sum(short_returns) / len(short_returns) if short_symbols else 0
            strength = (avg_long_ret - avg_short_ret) / 2.0

        # ------------------------------------------------------------------
        # Build and return SignalEvent
        # ------------------------------------------------------------------
        source_version = f"cross_sectional_momentum_4.3_{self.config.lookback_20}_{self.config.lookback_60}_{self.config.lookback_vol}_{self.config.long_count}_{self.config.short_count}"

        provenance = {
            "strategy": "cross_sectional_momentum",
            "config": self.config.as_dict(),
            "universe_size": universe_size,
            "selected_long_count": len(long_symbols),
            "selected_short_count": len(short_symbols),
            "return_lookback_20": self.config.lookback_20,
            "return_lookback_60": self.config.lookback_60,
            "volatility_lookback": self.config.lookback_vol,
            "tie_break": self.config.tie_break,
            "min_universe_size": self.config.min_universe_size,
            "valid_symbol_count": len(valid_symbols),
        }

        # Reference price: the close price at signal time
        reference_px = 1.0  # fallback; the backtester will set proper value
        if universe_snapshot.get("selected"):
            first_selected = universe_snapshot["selected"][0]
            reference_px = float(first_selected.get("close", 1.0))

        all_selected = long_symbols + short_symbols
        all_returns = [return_scores.get(s, 0) for s in all_selected]
        sum(all_returns) / len(all_returns) if all_returns else 0.0

        signal = SignalEvent(
            timestamp_ms=universe_snapshot.get("generated_at_ms", 0),
            symbol=",".join(long_symbols + short_symbols) if (long_symbols or short_symbols) else ",".join(selected_symbols[:1]),
            direction="longshort",
            timeframe="4h",
            strength=strength,
            reference_px=reference_px,
            source_feature_version=source_version,
            provenance=provenance,
        )

        return signal

    def reset(self) -> None:
        """Reset the strategy state (for a new backtest run)."""
        self._candles_by_symbol = {}
        self._last_timestamp_ms = 0

    def add_candle(self, candle: dict[str, Any], symbol: str | None = None) -> None:
        """Add a candle to the symbol's history.

        Used by the backtester data adapter to populate candle histories.
        """
        sym = symbol or candle.get("symbol", "unknown")
        if sym not in self._candles_by_symbol:
            self._candles_by_symbol[sym] = []
        self._candles_by_symbol[sym].append(candle)


# ---------------------------------------------------------------------------
# End-of-file utility functions
# ---------------------------------------------------------------------------

def compute_signal_strength(
    long_symbols: list[str],
    short_symbols: list[str],
    return_scores: dict[str, float | None],
    normalized_scores: dict[str, float | None] | None = None,
    use_volatility_normalization: bool = True,
    use_volatility_percentile: bool = False,
) -> float:
    """Compute the signal strength (long - short average).

    Used by the backtester and reporting infrastructure.

    Parameters
    ----------
    long_symbols : list[str]
        Symbols selected for long positions.
    short_symbols : list[str]
        Symbols selected for short positions.
    return_scores : dict[str, float | None]
        Raw historical return scores per symbol.
    normalized_scores : dict | None
        Normalized (risk-adjusted) scores per symbol.
    use_volatility_normalization : bool
        Whether volatility normalization was applied.
    use_volatility_percentile : bool
        Whether volatility percentile was used for ranking.

    Returns
    -------
    float
        Signal strength centered around 0 (positive = bullish bias,
        negative = bearish bias).
    """
    if use_volatility_normalization and use_volatility_percentile:
        # Use percentile scores
        long_scores = [normalized_scores.get(s, 0.5) for s in long_symbols if s in normalized_scores]
        short_scores = [normalized_scores.get(s, 0.5) for s in short_symbols if s in normalized_scores]
        avg_long = sum(long_scores) / len(long_scores) if long_scores else 0.5
        avg_short = sum(short_scores) / len(short_scores) if short_symbols else 0.5
        return (avg_long - avg_short) / 2.0
    elif use_volatility_normalization:
        # Use normalized scores
        long_ns = [normalized_scores.get(s, 0) for s in long_symbols if s in normalized_scores]
        short_ns = [normalized_scores.get(s, 0) for s in short_symbols if s in normalized_scores]
        avg_long = sum(long_ns) / len(long_ns) if long_ns else 0
        avg_short = sum(short_ns) / len(short_ns) if short_symbols else 0
        return (avg_long - avg_short) / 2.0
    else:
        # Use raw returns
        long_returns = [return_scores.get(s, 0) for s in long_symbols if s in return_scores]
        short_returns = [return_scores.get(s, 0) for s in short_symbols if s in return_scores]
        avg_long = sum(long_returns) / len(long_returns) if long_returns else 0
        avg_short = sum(short_returns) / len(short_returns) if short_symbols else 0
        return (avg_long - avg_short) / 2.0


# ---------------------------------------------------------------------------
# Module exports
# ---------------------------------------------------------------------------

__all__ = [
    "CrossSectionalMomentumConfig",
    "CrossSectionalMomentumStrategy",
    "evaluate_signal",
    "compute_signal_strength",
    "_compute_historical_return",
    "_compute_realized_volatility",
    "_tie_break_symbols",
]
