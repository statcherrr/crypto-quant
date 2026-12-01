"""Regime detection engine for market condition classification.

This module implements the market regime detection engine as specified in
Phase 4.4.1. It classifies historical market conditions using strictly
point-in-time information and produces deterministic, auditable regime
classifications.

All inputs, calculations, and outputs respect point-in-time integrity:
- Only completed 4H candles with open_time_ms <= observation_ts_ms
- Universe snapshots with generated_at_ms <= observation_ts_ms
- No future data in normalization, thresholds, or weights
- Unknown/UNKNOWN returned when requirements cannot be satisfied

Typical usage:

    from regimes.config import RegimeConfig
    from regimes.classifier import classify_regime
    from regimes.features import compute_realized_volatility
    from regimes.models import RegimeCalibration
"""
