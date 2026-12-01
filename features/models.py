"""Typed feature models with full metadata.

Every feature class documents:
- Definition
- Formula
- Required inputs (symbol, interval, candles, universe snapshot, etc.)
- Timeframe / lookback period
- Warm-up requirement
- Missing-data behavior
- Known limitations
- Feature version (for downstream pinning)

All models are frozen BaseModel with extra=\"forbid\" so downstream code cannot
silently add fields.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Enums and small models shared across feature families
# ---------------------------------------------------------------------------

class FeatureVersion(BaseModel):
    """Immutable version stamp for a feature family."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    family: Literal[
        "returns",
        "trend",
        "volatility",
        "volume",
        "funding",
        "cross_sectional",
    ]
    major: int
    minor: int
    patch: int
    notes: str = ""

    def bump_patch(self) -> FeatureVersion:
        return FeatureVersion(
            family=self.family,
            major=self.major,
            minor=self.minor,
            patch=self.patch + 1,
            notes=self.notes,
        )

    def __str__(self) -> str:
        return f"{self.family}.{self.major}.{self.minor}.{self.patch}"


class FeatureContext(BaseModel):
    """Immutable snapshot of everything a feature needs at computation time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str = Field(
        ..., min_length=1, description="Normalized symbol, e.g. BTC"
    )
    interval: str = Field(..., description="Bar interval")
    observation_timestamp_ms: int = Field(
        ...,
        gt=0,
        description="Timestamp at which the feature is evaluated (epoch ms UTC)",
    )
    candle_timestamp_ms: int = Field(
        ...,
        gt=0,
        description="Open time of the candle the feature uses, epoch ms UTC",
    )
    lookback_start_ms: int | None = Field(
        default=None,
        ge=0,
        description="Earliest timestamp allowed in lookback (may be None for unbounded)",
    )
    universe_symbols: list[str] | None = Field(
        default=None,
        description=
        "Symbols of the universe that was current at observation_timestamp_ms; "
        "if None, no cross-sectional normalisation is applied",
    )
    data_provenance: dict[str, Any] = Field(
        default_factory=dict,
        description="Provenance dict passed through from the dataset builder",
    )


# ---------------------------------------------------------------------------
# Base feature model — every feature family returns this shape
# ---------------------------------------------------------------------------

class ComputedFeature(BaseModel):
    """Result of computing one feature at one point in time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    feature_name: str = Field(
        ..., min_length=1, description="Human-readable feature name"
    )
    feature_version: FeatureVersion = Field(
        ..., description="Version stamp"
    )
    value: float | None = Field(
        default=None,
        description="Computed value (None when missing / insufficient data)",
    )
    missing_reason: str | None = Field(
        default=None,
        description="Why the value is missing (e.g. 'insufficient_history')",
    )
    requires_warmup: bool = Field(
        default=False,
        description="True if the feature needs a warm-up period before it is valid",
    )
    cross_sectional_rank: float | None = Field(
        default=None,
        description="Rank among universe at this timestamp (1 = most liquid / most volatile etc)",
    )
    cross_sectional_universe_size: int | None = Field(
        default=None,
        description="Number of markets in the universe at this timestamp",
    )
    provenance: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional computation metadata",
    )


# ---------------------------------------------------------------------------
# Feature availability convention
# ---------------------------------------------------------------------------

# A feature value of None does NOT mean "zero" — it means "insufficient data".
# Downstream code must treat None as unknown and either drop the row, flag it,
# or impute using a method documented for that feature.


# ---------------------------------------------------------------------------
# Feature metadata aggregator
# ---------------------------------------------------------------------------

# When the dataset builder registers a feature, it records metadata so the
# research reports can surface definitions without needing to parse code.

FeatureMeta = dict[str, Any]


# ---------------------------------------------------------------------------
# Allowed intervals (must match data/SUPPORTED_INTERVALS)
# ---------------------------------------------------------------------------

SupportedInterval = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


# ---------------------------------------------------------------------------

__all__ = [
    "FeatureVersion",
    "FeatureContext",
    "ComputedFeature",
    "FeatureMeta",
    "SupportedInterval",
    "FeatureAvailability",
]


# ---------------------------------------------------------------------------
# Feature availability model
# ---------------------------------------------------------------------------

class FeatureAvailability(BaseModel):
    """Indicates whether a feature is available at a given timestamp."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    feature_name: str
    available: bool | None = None
    missing_reason: str | None = None
    warmup_complete: bool | None = None

    @property
    def is_unknown(self) -> bool:
        """True when value would be None for reasons other than insufficient data."""
        return self.available is None


# ---------------------------------------------------------------------------
# Feature registry type
# ---------------------------------------------------------------------------

FeatureRegistry = dict[str, FeatureMeta]


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------

__all__ = [
    "FeatureVersion",
    "FeatureContext",
    "ComputedFeature",
    "FeatureMeta",
    "SupportedInterval",
    "FeatureAvailability",
    "FeatureRegistry",
]
