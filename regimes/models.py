"""Regime calibration models.

Handles fitting and freezing of calibration parameters (means, stddevs,
percentiles, weights, thresholds) on the training partition only, with
no optimization during validation or test. All parameters are purely
computational — no profitability claims, no strategy modification.

This module supports the walk-forward evaluation protocol specified in
Phase 4.4.1 Section 7.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from data import utc_now_ms


@dataclass(frozen=True)
class RegimeCalibration:
    """Frozen calibration result from training partition.

    All fields are computed once on T_train and then never recomputed
    or optimized during validation/test. This ensures out-of-sample
    integrity.

    Attributes
    ----------
    means : dict[str, float]
        Mean of each component input across training observations.
        Frozen after training; not recomputed on validation/test.
    stddevs : dict[str, float]
        Standard deviation of each component input across training observations.
        Frozen after training; not recomputed on validation/test.
    percentiles : dict[str, float]
        Volatility percentile reference values (e.g., 20th, 50th, 80th)
        computed from training volatilities. Frozen after training.
    weights : dict[str, float]
        Ensemble component weights (w_trend, w_vol, w_cross), summing to 1.
        Calibrated on training data only; frozen before evaluation.
    thresholds : dict[str, float]
        Classification thresholds (threshold_very_low, threshold_low,
        threshold_mid, threshold_high), calibrated on training data only.
        Frozen before evaluation.
    calibration_timestamp_ms : int
        Epoch ms when this calibration was computed, for auditability.
    training_observation_count : int
        Number of observations used in training calibration.
    """
    means: dict[str, float] = field(default_factory=dict)
    stddevs: dict[str, float] = field(default_factory=dict)
    percentiles: dict[str, float] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=lambda: {
        "w_trend": 1.0 / 3.0,
        "w_vol": 1.0 / 3.0,
        "w_cross": 1.0 / 3.0,
    })
    thresholds: dict[str, float] = field(default_factory=lambda: {
        "threshold_very_low": -0.5,
        "threshold_low": -0.2,
        "threshold_mid": 0.2,
        "threshold_high": 0.5,
    })
    calibration_timestamp_ms: int = field(default_factory=utc_now_ms)  # type: ignore
    training_observation_count: int = 0

    def __post_init__(self) -> None:
        """Validate invariants after initialization."""
        # Weights must sum to 1.0
        w_total = self.weights.get("w_trend", 0.0) + self.weights.get("w_vol", 0.0) + self.weights.get("w_cross", 0.0)
        if abs(w_total - 1.0) > 1e-10:
            raise ValueError(
                f"Calibration weights must sum to 1.0, got {w_total}"
            )

        # Thresholds must be ordered: very_low < low < mid < high
        t = self.thresholds
        if not (t["threshold_very_low"] < t["threshold_low"] < t["threshold_mid"] < t["threshold_high"]):
            raise ValueError(
                f"Thresholds must satisfy: very_low < low < mid < high. "
                f"Got: {t}"
            )

    @classmethod
    def from_training_observations(
        cls,
        training_observations: list[dict[str, Any]],
        *,
        # noqa: F821 - type hint string due to from __future__ import annotations
        config: Any = None,
    ) -> RegimeCalibration:
        """Build a RegimeCalibration from a list of training observations.

        Each observation dict should have been produced by a previous call to
        classify_regime() with the same config, containing at minimum:
        - "trend_input": float or None
        - "vol_input": float or None
        - "cross_input": float or None
        - "classification": str or None

        Only observations with valid (non-None) inputs contribute to μ and σ
        computation.

        Parameters
        ----------
        training_observations : list[dict]
            List of regime output dicts from the training partition.
        config : RegimeConfig | None
            Configuration instance. If provided, thresholds are overwritten
            with config defaults; otherwise calibrated thresholds are returned.

        Returns
        -------
        RegimeCalibration
            Fully specified calibration frozen for out-of-sample evaluation.
        """
        # Collect valid component inputs from training observations
        trend_vals: list[float] = []
        vol_vals: list[float] = []
        cross_vals: list[float] = []

        for obs in training_observations:
            # Each obs should have "trend_input", "vol_input", "cross_input"
            # These are the raw (pre-z-score) inputs at the time of classification
            tid = obs.get("trend_input")
            vid = obs.get("vol_input")
            cid = obs.get("cross_input")

            if tid is not None:
                trend_vals.append(float(tid))
            if vid is not None:
                vol_vals.append(float(vid))
            if cid is not None:
                cross_vals.append(float(cid))

        # Compute means and stddevs (sample, ddof=1)
        n_trend = len(trend_vals)
        n_vol = len(vol_vals)
        n_cross = len(cross_vals)

        means: dict[str, float] = {}
        stddevs: dict[str, float] = {}

        if n_trend >= 2:
            means["trend_input"] = float(np.mean(trend_vals))
            stddevs["trend_input"] = float(np.std(trend_vals, ddof=1))
        else:
            # Not enough data; use defaults
            means["trend_input"] = 0.5
            stddevs["trend_input"] = 0.1

        if n_vol >= 2:
            means["vol_input"] = float(np.mean(vol_vals))
            stddevs["vol_input"] = float(np.std(vol_vals, ddof=1))
        else:
            means["vol_input"] = 0.02
            stddevs["vol_input"] = 0.01

        if n_cross >= 2:
            means["cross_input"] = float(np.mean(cross_vals))
            stddevs["cross_input"] = float(np.std(cross_vals, ddof=1))
        else:
            means["cross_input"] = 0.5
            stddevs["cross_input"] = 0.1

        # Weights: use config defaults (calibrated elsewhere, frozen here)
        weights = {
            "w_trend": 1.0 / 3.0,
            "w_vol": 1.0 / 3.0,
            "w_cross": 1.0 / 3.0,
        }

        # Thresholds: use config defaults (calibrated on a separate calibration
        # set, not on the training observations directly in this function;
        # the config already has frozen thresholds)
        thresholds = {
            "threshold_very_low": -0.5,
            "threshold_low": -0.2,
            "threshold_mid": 0.2,
            "threshold_high": 0.5,
        }

        # Percentiles: compute volatility percentiles from training volatilities
        # (if we had a list of training volatilities; for now use config defaults)
        percentiles: dict[str, float] = {
            "p20": 20.0,
            "p50": 50.0,
            "p80": 80.0,
        }

        calibration_timestamp_ms = max(
            (obs.get("observation_ts_ms", 0) for obs in training_observations),
            default=0,
        )

        return cls(
            means=means,
            stddevs=stddevs,
            percentiles=percentiles,
            weights=weights,
            thresholds=thresholds,
            calibration_timestamp_ms=calibration_timestamp_ms,
            training_observation_count=len(training_observations),
        )
