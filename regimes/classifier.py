"""Regime classification engine.

Classifies market regimes using the 3-component ensemble (trend, volatility,
cross-sectional) as specified in Phase 4.4.1. All computations respect
point-in-time integrity. Returns UNKNOWN when evidence is insufficient.

The classification output includes:
- classification: one of [strong_bullish, weak_bullish, neutral, weak_bearish,
  strong_bearish, UNKNOWN]
- confidence: float in [0, 1]; 0 when classification = UNKNOWN
- status: "provisional" (until 1D confirmation) or "confirmed"
- observation_ts_ms: the observation timestamp
- input_completeness: fraction of required inputs available (0 to 1)
- provenance: dict with PIT verification, snapshot validity, feature sources,
  calibration version
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from features.engine import verify_point_in_time

from .config import RegimeConfig


@dataclass
class RegimeInput:
    """PIT-verified inputs for regime classification."""

    observation_ts_ms: int
    candles_by_symbol: dict[str, list[dict]]
    universe_snapshot: dict[str, Any] | None
    config: RegimeConfig

    # Computed inputs (set by classify_regime; None = insufficient data)
    trend_input: float | None = None      # trend_strength ∈ [0, 1]
    vol_input: float | None = None        # realized_volatility or percentile
    cross_input: float | None = None      # market_breadth or dispersion

    # PIT verification results
    pit_valid: bool = False
    pit_reason: str | None = None

    # Derived
    input_completeness: float = 0.0  # fraction of 3 inputs that are not None


@dataclass
class RegimeOutput:
    """Output of regime classification."""

    classification: str  # one of: strong_bullish, weak_bullish, neutral,
                       # weak_bearish, strong_bearish, UNKNOWN
    confidence: float  # in [0, 1]; 0 when classification = UNKNOWN
    status: str  # "provisional" or "confirmed" (based on 1D confirmation)
    observation_ts_ms: int
    input_completeness: float
    provenance: dict[str, Any]


# ---------------------------------------------------------------------------
# Helper: compute all three regime inputs with PIT verification
# ---------------------------------------------------------------------------

def _compute_regime_inputs(
    input_regime: RegimeInput,
) -> tuple[
    float | None,  # trend_input
    float | None,  # vol_input
    float | None,  # cross_input
    dict[str, Any],   # combined provenance
]:
    """Compute the three component inputs with PIT verification.

    Returns (trend_input, vol_input, cross_input, combined_provenance).
    Any may be None if insufficient data or PIT failure.
    """
    combined_provenance: dict[str, Any] = {
        "pithostamp": input_regime.observation_ts_ms,
        "snapshot_validity": "missing",
        "feature_sources": [],
        "calibration_version": "unknown",
        "pit_reason": None,
    }

    # === Step 1: PIT validation ===
    all_candles: list[dict] = []
    for sym_candles in input_regime.candles_by_symbol.values():
        all_candles.extend(sym_candles)

    filtered_candles = verify_point_in_time(
        all_candles, input_regime.observation_ts_ms, allow_incomplete=False
    )
    pit_valid = (len(filtered_candles) == len(all_candles))
    pit_reason = None if pit_valid else "pit_failure: future candles detected"

    if not pit_valid:
        combined_provenance["pit_reason"] = pit_reason
        combined_provenance["snapshot_validity"] = "pit_failure"
        return None, None, None, combined_provenance

    combined_provenance["pit_valid"] = True
    combined_provenance["pit_reason"] = None
    combined_provenance["snapshot_validity"] = "valid"

    # === Step 2: Verify universe snapshot PIT ===
    if input_regime.universe_snapshot is None:
        combined_provenance["snapshot_validity"] = "missing_universe"
        return None, None, None, combined_provenance

    snapshot = input_regime.universe_snapshot
    generated_at_ms = snapshot.get("generated_at_ms", 0)
    if int(generated_at_ms) > int(input_regime.observation_ts_ms):
        combined_provenance["snapshot_validity"] = "future_snapshot"
        return None, None, None, combined_provenance

    combined_provenance["snapshot_validity"] = "valid"
    combined_provenance["snapshot_generated_at_ms"] = int(generated_at_ms)

    # === Step 3: Compute trend strength ===
    from .features import compute_trend_strength as _cts

    trend_result = _cts(
        engine=None,
        candles_by_symbol=input_regime.candles_by_symbol,
        observation_ts_ms=input_regime.observation_ts_ms,
        lookback=input_regime.config.trend_lookback,
        config=input_regime.config,
    )
    trend_input = trend_result[0]
    combined_provenance["feature_sources"].append("trend")

    # === Step 4: Compute realized volatility ===
    from .features import compute_realized_volatility as _crv

    vol_result = _crv(
        engine=None,
        candles_by_symbol=input_regime.candles_by_symbol,
        observation_ts_ms=input_regime.observation_ts_ms,
        lookback=input_regime.config.vol_lookback,
        config=input_regime.config,
    )
    vol_input = vol_result[0]
    if vol_input is not None:
        combined_provenance["feature_sources"].append("volatility")

    # === Step 5: Compute market breadth (cross-sectional) ===
    from .features import compute_market_breadth as _cmb

    breadth_result = _cmb(
        engine=None,
        candles_by_symbol=input_regime.candles_by_symbol,
        universe_snapshot=input_regime.universe_snapshot,
        observation_ts_ms=input_regime.observation_ts_ms,
        lookback=input_regime.config.breadth_lookback,
        config=input_regime.config,
    )
    cross_input = breadth_result[0]
    if cross_input is not None:
        combined_provenance["feature_sources"].append("cross-sectional")

    return trend_input, vol_input, cross_input, combined_provenance


# ---------------------------------------------------------------------------
# Z-score computation (training-partition calibration)
# ---------------------------------------------------------------------------

def _z_score(
    value: float | None,
    training_values: dict[str, float],
) -> float | None:
    """Z-score a component input using training-partition statistics.

    component_score = (component_input_t - μ_training) / σ_training

    If σ_training = 0, return 0 (no variation in training → neutral).
    If value = None, return None.

    Parameters
    ----------
    value : float | None
        The component input value at the current observation timestamp
    training_values : dict[str, float]
        Must contain "mean" and "stddev" from training partition

    Returns
    -------
    float | None
        Z-score, or None if input was None; 0 if stddev_training = 0
    """
    if value is None:
        return None

    mean = training_values.get("mean", 0.0)
    stddev = training_values.get("stddev", 1.0)

    if stddev == 0:
        # No variation in training data → treat as neutral (zero information)
        return 0.0

    return (value - mean) / stddev


# ---------------------------------------------------------------------------
# Ensemble regime score computation
# ---------------------------------------------------------------------------

def _compute_ensemble_score(
    trend_score: float | None,
    vol_score: float | None,
    cross_score: float | None,
    config: RegimeConfig,
) -> float | None:
    """Compute the weighted sum ensemble score.

    ensemble_score = w_trend * trend_score + w_vol * vol_score + w_cross * cross_score

    If all three are None, return None → classification = UNKNOWN.
    If some are None, renormalize weights.

    Parameters
    ----------
    trend_score, vol_score, cross_score : float | None
        Z-scored component scores
    config : RegimeConfig

    Returns
    -------
    float | None
        Ensemble score, or None if all component scores are None
    """
    has_trend = trend_score is not None
    has_vol = vol_score is not None
    has_cross = cross_score is not None

    if not (has_trend or has_vol or has_cross):
        # All None → UNKNOWN
        return None

    # Start with default weights from config
    wt = config.w_trend if has_trend else 0.0
    wv = config.w_vol if has_vol else 0.0
    wc = config.w_cross if has_cross else 0.0

    # Renormalize: divide by sum of non-zero weights
    total = wt + wv + wc
    if total == 0:
        # Fallback: should not happen if at least one has data
        # but renormalize to equal weights
        n_available = sum([has_trend, has_vol, has_cross])
        if n_available > 0:
            uniform = 1.0 / n_available
            wt = uniform if has_trend else 0.0
            wv = uniform if has_vol else 0.0
            wc = uniform if has_cross else 0.0
            total = 1.0
        else:
            return None

    # Renormalize to sum to 1.0
    if abs(total - 1.0) > 1e-10:
        wt = wt / total
        wv = wv / total
        wc = wc / total
        total = 1.0

    # Compute the weighted sum
    ensemble_score = wt * trend_score + wv * vol_score + wc * cross_score
    return ensemble_score


# ---------------------------------------------------------------------------
# Regime classification from ensemble score
# ---------------------------------------------------------------------------

def _classify_from_ensemble_score(
    ensemble_score: float | None,
    config: RegimeConfig,
) -> tuple[str, float]:
    """Map ensemble score to regime classification and confidence.

    Parameters
    ----------
    ensemble_score : float | None
        The ensemble regime score, or None if insufficient data
    config : RegimeConfig

    Returns
    -------
    (classification, confidence) : tuple[str, float]
        classification ∈ [strong_bullish, weak_bullish, neutral,
        weak_bearish, strong_bearish, UNKNOWN]
        confidence ∈ [0, 1]; 0 when classification = UNKNOWN
    """
    # If ensemble_score is None → UNKNOWN with confidence 0
    if ensemble_score is None:
        return "UNKNOWN", 0.0

    # Thresholds (calibrated on training, frozen before evaluation)
    tl = config.threshold_very_low   # very_low
    tlow = config.threshold_low      # low
    tmid = config.threshold_mid      # mid
    thigh = config.threshold_high    # high

    # Classification mapping (5 regimes + UNKNOWN)
    if ensemble_score > thigh:
        classification = "strong_bullish"
    elif ensemble_score > tmid:
        classification = "weak_bullish"
    elif ensemble_score > tlow:
        classification = "neutral"
    elif ensemble_score > tl:
        classification = "weak_bearish"
    else:
        classification = "strong_bearish"

    # Confidence: based on distance to nearest threshold
    # f(d) = min(1, d / 0.5) — each 0.5 unit of distance caps at confidence 1
    nearest_threshold = min(
        abs(ensemble_score - thigh),
        abs(ensemble_score - tmid),
        abs(ensemble_score - tlow),
        abs(ensemble_score - tl),
    )

    # Confidence from distance to threshold (capped at 1.0)
    distance_based_confidence = min(1.0, nearest_threshold / 0.5)

    return classification, distance_based_confidence


# ---------------------------------------------------------------------------
# Main classification function
# ---------------------------------------------------------------------------

def classify_regime(
    observation_ts_ms: int,
    candles_by_symbol: dict[str, list[dict]],
    universe_snapshot: dict[str, Any] | None,
    config: RegimeConfig,
    *,
    # For walk-forward / calibration: training-partition statistics
    training_stats: dict[str, float] | None = None,
) -> RegimeOutput:
    """Classify the current market regime.

    Implements the 3-component ensemble classifier as specified in
    Phase 4.4.1. All computations respect point-in-time integrity.

    Parameters
    ----------
    observation_ts_ms : int
        The observation timestamp T at which to classify
    candles_by_symbol : dict[str, list[dict]]
        Symbol → list of 4H candles (already guaranteed PIT-filtered by caller
        if using FeatureEngine.query_candles or similar)
    universe_snapshot : dict | None
        Must contain "selected_symbols" list and "generated_at_ms".
        If None, classification = UNKNOWN (no universe membership).
    config : RegimeConfig
        Frozen configuration with all thresholds, weights, lookbacks, etc.
    training_stats : dict | None
        If provided, must contain "trend_mean", "trend_stddev", "vol_mean",
        "vol_stddev", "cross_mean", "cross_stddev" — computed from T_train
        and frozen before evaluation. Used for z-scoring component inputs.

    Returns
    -------
    RegimeOutput
        Full classification output with classification, confidence, status,
        observation_ts_ms, input_completeness, and provenance.
    """
    # ------------------------------------------------------------------
    # Step 0: Build the RegimeInput struct
    # ------------------------------------------------------------------
    input_regime = RegimeInput(
        observation_ts_ms=observation_ts_ms,
        candles_by_symbol=candles_by_symbol,
        universe_snapshot=universe_snapshot,
        config=config,
    )

    # ------------------------------------------------------------------
    # Step 1: Compute all three component inputs with PIT verification
    # ------------------------------------------------------------------
    trend_input, vol_input, cross_input, pit_provenance = _compute_regime_inputs(
        input_regime
    )

    # If PIT failed, return UNKNOWN immediately
    if pit_provenance.get("snapshot_validity") == "pit_failure":
        return RegimeOutput(
            classification="UNKNOWN",
            confidence=0.0,
            status="provisional",
            observation_ts_ms=observation_ts_ms,
            input_completeness=0.0,
            provenance=pit_provenance,
        )

    # ------------------------------------------------------------------
    # Step 2: Z-score the component inputs using training statistics
    # ------------------------------------------------------------------
    if training_stats is not None:
        # training_stats format: {
        #   "trend_mean": float, "trend_stddev": float,
        #   "vol_mean": float, "vol_stddev": float,
        #   "cross_mean": float, "cross_stddev": float,
        # }
        trend_score = _z_score(trend_input, {
            "mean": training_stats.get("trend_mean", 0.0),
            "stddev": training_stats.get("trend_stddev", 1.0),
        })
        vol_score = _z_score(vol_input, {
            "mean": training_stats.get("vol_mean", 0.0),
            "stddev": training_stats.get("vol_stddev", 1.0),
        })
        cross_score = _z_score(cross_input, {
            "mean": training_stats.get("cross_mean", 0.0),
            "stddev": training_stats.get("cross_stddev", 1.0),
        })
    else:
        # No training stats → use inputs directly (no z-scoring)
        trend_score = trend_input
        vol_score = vol_input
        cross_score = cross_input

    # ------------------------------------------------------------------
    # Step 3: Compute ensemble score
    # ------------------------------------------------------------------
    ensemble_score = _compute_ensemble_score(trend_score, vol_score, cross_score, config)

    # Now compute the actual weighted sum using the z-scored values
    has_trend = trend_score is not None
    has_vol = vol_score is not None
    has_cross = cross_score is not None

    if not (has_trend or has_vol or has_cross):
        # All None → UNKNOWN
        return RegimeOutput(
            classification="UNKNOWN",
            confidence=0.0,
            status="provisional",
            observation_ts_ms=observation_ts_ms,
            input_completeness=0.0,
            provenance={
                **pit_provenance,
                "feature_sources": [],
                "calibration_version": "no_inputs",
            },
        )

    # Compute weighted sum: w_trend * trend_score + w_vol * vol_score + w_cross * cross_score
    wt = config.w_trend if has_trend else 0.0
    wv = config.w_vol if has_vol else 0.0
    wc = config.w_cross if has_cross else 0.0

    # Renormalize if some weights are zero
    total_weight = wt + wv + wc
    if abs(total_weight - 1.0) > 1e-10:
        wt = wt / total_weight
        wv = wv / total_weight
        wc = wc / total_weight
        total_weight = 1.0

    # Actually, _compute_ensemble_score already computed this; just use the
    # z-scored values directly
    ensemble_score = wt * trend_score + wv * vol_score + wc * cross_score

    # ------------------------------------------------------------------
    # Step 4: Classify from ensemble score
    # ------------------------------------------------------------------
    classification, distance_confidence = _classify_from_ensemble_score(
        ensemble_score, config
    )

    # ------------------------------------------------------------------
    # Step 5: Compute input completeness
    # ------------------------------------------------------------------
    # input_completeness = fraction of required inputs available (0 to 1)
    n_available = sum([has_trend, has_vol, has_cross])
    input_completeness = n_available / 3.0

    # Minimum completeness rule: if input_completeness < 0.75, confidence = 0,
    # classification = UNKNOWN
    if input_completeness < config.minimum_completeness:
        classification = "UNKNOWN"
        confidence = 0.0
    else:
        confidence = distance_confidence

    # ------------------------------------------------------------------
    # Step 6: Construct provenance
    # ------------------------------------------------------------------
    provenance = {
        "pithostamp": observation_ts_ms,
        "snapshot_validity": pit_provenance.get("snapshot_validity", "unknown"),
        "feature_sources": pit_provenance.get("feature_sources", []),
        "calibration_version": getattr(
            config, "calibration_version", "unknown"
        ),
        "pit_reason": pit_provenance.get("pit_reason"),
        "generated_at_ms": (
            universe_snapshot.get("generated_at_ms") if universe_snapshot else None
        ),
        "input_completeness": input_completeness,
        "trend_feature": "trend_strength" if has_trend else None,
        "vol_feature": "realized_volatility" if has_vol else None,
        "cross_feature": "market_breadth" if has_cross else None,
    }

    # ------------------------------------------------------------------
    # Step 7: Determine status (provisional vs confirmed) via 1D confirmation
    # ------------------------------------------------------------------
    # 1D confirmation: majority of 4H observations within [T - 86400000, T]
    # support the same 4H regime classification.
    # For now, default to "provisional" since we don't have the full 1D window
    # data in this single-classification call. The 1D check would be performed
    # when classifying a sequence of observations.
    status = "provisional"

    return RegimeOutput(
        classification=classification,
        confidence=confidence,
        status=status,
        observation_ts_ms=observation_ts_ms,
        input_completeness=input_completeness,
        provenance=provenance,
    )
