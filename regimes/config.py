"""Regime detection configuration.

All parameters are fixed (not optimized during Phase 4.4.2). This module
defines the configuration that governs how regime classifications are
computed, including lookback periods, EMA settings, component weights,
classification thresholds, and minimum sample requirements.

No parameter optimization occurs during any phase — all values are fixed
at implementation time.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# Use absolute import from project root; ensure cwd is project root
# (when running pytest from project root, or python3 from project root)
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if _PROJECT_ROOT not in os.sys.path:
    os.sys.path.insert(0, _PROJECT_ROOT)



@dataclass(frozen=True)
class RegimeConfig:
    """Frozen configuration for regime detection engine.

    All fields are set at initialization and never optimized during
    evaluation. This ensures reproducibility and PIT integrity.
    """

    # === Lookback Periods ===
    # Candle lookbacks for rolling computations (in 4H candle counts)
    trend_lookback: int = 60        # 60 × 4H = 240 hours for trend calculations
    vol_lookback: int = 20          # 20 × 4H = 80 hours for realized volatility
    breadth_lookback: int = 60      # 60 × 4H for market breadth

    # === EMA Settings ===
    ema_trend_period: int = 20      # EMA period for trend component (4H)
    ema_vol_period: int = 20        # EMA period for vol component (4H)
    ema_alpha_trend: float = field(
        default=None,  # computed as 2 / (period + 1)
    )
    ema_alpha_vol: float = field(
        default=None,  # computed as 2 / (period + 1)
    )

    # === Component Weights (fixed after calibration) ===
    # Default weights before calibration; calibrated on training partition only
    w_trend: float = 1.0 / 3.0
    w_vol: float = 1.0 / 3.0
    w_cross: float = 1.0 / 3.0

    # === Classification Thresholds (calibrated on training, frozen before eval) ===
    # These are calibrated once on T_train and never adjusted during
    # validation or test. Report exact calibrated values.
    threshold_very_low: float = -0.5
    threshold_low: float = -0.2
    threshold_mid: float = 0.2
    threshold_high: float = 0.5

    # === Minimum Sample Requirements ===
    min_training_obs: int = 100      # minimum observations for T_train calibration
    min_validation_obs: int = 50     # minimum for validation
    min_test_obs: int = 50           # minimum for test partition
    min_per_regime: int = 10         # minimum observations per regime for analysis

    # === UNKNOWN Return Conditions ===
    # If input completeness < minimum_completeness, classify as UNKNOWN
    minimum_completeness: float = 0.75
    # If volatility percentile has fewer than K prior observations, return UNKNOWN
    min_vol_percentile_k: int = 5

    # === Timeframe Settings ===
    # Initial regime engine uses 4H only; 1H excluded to reduce complexity
    primary_timeframe: str = "4h"
    confirmation_timeframe: str = "1d"   # 1D confirmation for regime status
    exclude_1h: bool = True              # initial engine excludes 1H data

    # === PIT Enforcement ===
    # Strict point-in-time enforcement
    enforce_pit: bool = True
    # If any PIT check fails, classification = UNKNOWN
    pit_failure_mode: str = "UNKNOWN"  # return UNKNOWN, not error/substitute

    # === Feature Names (must match features/ module output) ===
    feature_trend_input: str = "trend_strength"
    feature_vol_input: str = "realized_volatility"
    feature_cross_input: str = "market_breadth"

    def __post_init__(self) -> None:
        """Compute derived fields after initialization."""
        # Compute EMA alphas if not explicitly set
        if self.ema_alpha_trend is None:
            object.__setattr__(self, "ema_alpha_trend", 2.0 / (self.ema_trend_period + 1))
        if self.ema_alpha_vol is None:
            object.__setattr__(self, "ema_alpha_vol", 2.0 / (self.ema_vol_period + 1))

        # Validate weight constraint
        total = self.w_trend + self.w_vol + self.w_cross
        if abs(total - 1.0) > 1e-10:
            raise ValueError(
                f"Component weights must sum to 1.0, got {total}"
            )

        # Validate threshold ordering
        if not (
            self.threshold_very_low
            < self.threshold_low
            < self.threshold_mid
            < self.threshold_high
        ):
            raise ValueError(
                "Thresholds must satisfy: "
                f"threshold_very_low ({self.threshold_very_low}) < "
                f"threshold_low ({self.threshold_low}) < "
                f"threshold_mid ({self.threshold_mid}) < "
                f"threshold_high ({self.threshold_high})"
            )

        # Validate minimum completeness
        if not (0.0 < self.minimum_completeness <= 1.0):
            raise ValueError(
                f"minimum_completeness must be in (0, 1], got {self.minimum_completeness}"
            )

    def weight_renormalize(
        self,
        weights_to_keep: dict[str, float],
        weights_to_zero: list[str],
    ) -> dict[str, float]:
        """Renormalize weights after setting some to zero (component incompatibility).

        When a component score is None (insufficient data), its weight is set to 0
        and remaining weights are renormalized to sum to 1.

        Parameters
        ----------
        weights_to_keep : dict[str, float]
            Current weights to preserve (e.g., {"w_trend": 1/3, "w_vol": 1/3})
        weights_to_zero : List[str]
            Names of weights to set to zero (e.g., ["w_cross"])

        Returns
        -------
        dict[str, float]
            Renormalized weights summing to 1.0
        """
        # Start with the base weights, zero out the specified ones
        new_weights = dict(self.__dict__)
        for w_name in weights_to_zero:
            if w_name in new_weights:
                new_weights[w_name] = 0.0

        # Extract the three component weights
        wt = new_weights.get("w_trend", 0.0)
        wv = new_weights.get("w_vol", 0.0)
        wc = new_weights.get("w_cross", 0.0)

        total = wt + wv + wc
        if total == 0:
            # All zero — shouldn't happen if weights_to_zero < 3, but handle gracefully
            return {"w_trend": 1.0 / 3.0, "w_vol": 1.0 / 3.0, "w_cross": 1.0 / 3.0}

        # Renormalize
        result = {}
        if wt > 0:
            result["w_trend"] = wt / total
        else:
            result["w_trend"] = 0.0
        if wv > 0:
            result["w_vol"] = wv / total
        else:
            result["w_vol"] = 0.0
        if wc > 0:
            result["w_cross"] = wc / total
        else:
            result["w_cross"] = 0.0

        # Verify sum
        assert abs(sum(result.values()) - 1.0) < 1e-10, (
            f"Renormalized weights sum to {sum(result.values())}, expected 1.0"
        )
        return result
