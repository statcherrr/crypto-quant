"""Typed market-data models.

These models are the contract between the connector, the data layer, and
future research code. They validate on construction, so a malformed
exchange payload fails loudly at the boundary instead of corrupting a
backtest months later.

Nothing here models orders, positions, or account state — Phase 1 has no
trading surface, and these models must not grow one.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Interval = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


class Candle(BaseModel):
    """One OHLCV bar, timestamps in epoch milliseconds UTC."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str = Field(..., min_length=1, description="Normalized symbol, e.g. BTC")
    interval: Interval = Field(..., description="Bar interval")
    timestamp: int = Field(..., gt=0, description="Bar open time, epoch ms UTC")
    open: float = Field(..., gt=0)
    high: float = Field(..., gt=0)
    low: float = Field(..., gt=0)
    close: float = Field(..., gt=0)
    volume: float = Field(..., ge=0, description="Base-asset volume")
    trades: int | None = Field(default=None, ge=0)
    source: str = Field(default="hyperliquid")
    ingested_at_ms: int | None = Field(
        default=None, description="When this row was received (provenance)"
    )

    @field_validator("symbol")
    @classmethod
    def _upper_symbol(cls, value: str) -> str:
        return value.strip().upper()

    @model_validator(mode="after")
    def _ohlc_consistent(self) -> Candle:
        if self.high < max(self.open, self.close):
            raise ValueError("high must be >= open and close")
        if self.low > min(self.open, self.close):
            raise ValueError("low must be <= open and close")
        if self.high < self.low:
            raise ValueError("high must be >= low")
        return self

    @property
    def is_up(self) -> bool:
        """True when the bar closed above its open."""
        return self.close > self.open

    @property
    def range(self) -> float:
        """High minus low."""
        return self.high - self.low

    @property
    def body_fraction(self) -> float:
        """Absolute body size as a fraction of the bar range (0 when flat)."""
        if self.high == self.low:
            return 0.0
        return abs(self.close - self.open) / (self.high - self.low)


class PerpMarket(BaseModel):
    """Perpetual market metadata from the ``meta`` endpoint."""

    model_config = ConfigDict(frozen=True, extra="allow")

    name: str = Field(..., min_length=1, description="Exchange symbol, e.g. BTC")
    sz_decimals: int = Field(default=0, ge=0, description="Size precision")
    max_leverage: int = Field(default=1, ge=1, description="Maximum leverage")
    only_isolated: bool = Field(
        default=False, description="Market permits isolated margin only"
    )


class AssetContext(BaseModel):
    """Per-market context from ``metaAndAssetCtxs``.

    All currency values arrive as strings to preserve precision; pydantic
    coerces them, and the raw strings are kept for audit. Field aliases mirror
    the exchange's camelCase payload, while both spellings are accepted.
    """

    model_config = ConfigDict(frozen=True, extra="allow", populate_by_name=True)

    funding: float | None = Field(
        default=None, alias="funding", description="Current funding rate"
    )
    open_interest: float = Field(
        default=0.0,
        ge=0,
        alias="openInterest",
        description="Open interest in base units",
    )
    prev_day_px: float | None = Field(
        default=None, alias="prevDayPx", description="Prior-day price"
    )
    day_notional_volume: float = Field(
        default=0.0,
        ge=0,
        alias="dayNtlVlm",
        description="Trailing 24h notional volume (USD)",
    )
    premium: float | None = None
    oracle_px: float | None = Field(
        default=None, alias="oraclePx", description="Oracle price"
    )
    mark_px: float | None = Field(
        default=None, alias="markPx", description="Mark price"
    )
    mid_px: float | None = Field(
        default=None, alias="midPx", description="Mid price"
    )
    impact_pxs: list[float] | None = Field(default=None, alias="impactPxs")
    day_base_volume: float | None = Field(
        default=None,
        ge=0,
        alias="dayBaseVlm",
        description="Trailing 24h volume in base units",
    )

    @field_validator(
        "funding",
        "open_interest",
        "prev_day_px",
        "day_notional_volume",
        "premium",
        "oracle_px",
        "mark_px",
        "mid_px",
        "day_base_volume",
        mode="before",
    )
    @classmethod
    def _coerce_numeric_string(cls, value: Any) -> Any:
        """Exchange numbers arrive as strings; empty strings mean 'missing'."""
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            try:
                return float(value)
            except ValueError:
                return None
        return value

    @field_validator("impact_pxs", mode="before")
    @classmethod
    def _coerce_impact_prices(cls, value: Any) -> Any:
        if isinstance(value, list):
            out: list[Any] = []
            for item in value:
                if isinstance(item, str):
                    try:
                        out.append(float(item))
                    except ValueError:
                        out.append(None)
                else:
                    out.append(item)
            return out
        return value


class LiquidityMetrics(BaseModel):
    """Scored liquidity row used by universe selection.

    ``components`` holds the normalized 0..1 sub-scores so a reviewer can
    see exactly why a market ranked where it did.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    rank: int | None = Field(default=None, ge=1)
    liquidity_score: float = Field(..., ge=0.0, le=1.0)
    components: dict[str, float] = Field(default_factory=dict)
    volume_24h_usd: float = Field(..., ge=0)
    volume_used_for_score_usd: float | None = Field(default=None, ge=0)
    volume_baseline_usd: float | None = Field(default=None, ge=0)
    volume_spike_discounted: bool = False
    open_interest_usd: float = Field(..., ge=0)
    open_interest_base: float | None = Field(default=None, ge=0)
    spread_ratio: float = Field(..., ge=0)
    spread_source: str = Field(default="measured")
    mark_px: float | None = None
    mid_px: float | None = None
    sz_decimals: int | None = Field(default=None, ge=0)
    max_leverage: int | None = Field(default=None, ge=1)

    @field_validator("symbol")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.strip().upper()


class Exclusion(BaseModel):
    """Why a market was left out of the universe."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    stage: Literal[
        "discovery", "eligibility", "data_quality", "candidate_pool", "spread", "ranking"
    ]
    reason: str


class UniverseSnapshot(BaseModel):
    """Immutable, auditable record of one universe selection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = "1.0"
    snapshot_id: str
    universe_size: int = Field(..., ge=1)
    generated_at_ms: int = Field(..., gt=0)
    generated_at_utc: str
    total_markets_discovered: int = Field(..., ge=0)
    eligible_after_filters: int = Field(..., ge=0)
    candidate_pool_size: int = Field(..., ge=0)
    selected: list[LiquidityMetrics] = Field(default_factory=list)
    selected_symbols: list[str] = Field(default_factory=list)
    excluded: list[Exclusion] = Field(default_factory=list)
    excluded_count: int = Field(..., ge=0)
    selector_config: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)


class BookLevel(BaseModel):
    """One price level of an L2 book snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    px: float = Field(..., gt=0)
    sz: float = Field(..., ge=0)
    n: int | None = Field(default=None, ge=0)


class OrderBook(BaseModel):
    """Top-of-book snapshot with derived spread."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    coin: str
    time: int | None = None
    bids: list[BookLevel] = Field(default_factory=list)
    asks: list[BookLevel] = Field(default_factory=list)

    @property
    def best_bid(self) -> float | None:
        """Highest bid price, or None when the bid side is empty."""
        return max((level.px for level in self.bids), default=None)

    @property
    def best_ask(self) -> float | None:
        """Lowest ask price, or None when the ask side is empty."""
        return min((level.px for level in self.asks), default=None)

    @property
    def mid(self) -> float | None:
        """Mid price, or None when either side is empty."""
        bid, ask = self.best_bid, self.best_ask
        if bid is None or ask is None:
            return None
        return (bid + ask) / 2

    @property
    def spread_ratio(self) -> float | None:
        """Relative bid/ask spread, or None when it cannot be measured."""
        bid, ask, mid = self.best_bid, self.best_ask, self.mid
        if bid is None or ask is None or not mid:
            return None
        return (ask - bid) / mid


class DataProvenance(BaseModel):
    """Where a stored dataset came from and when."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(default="hyperliquid")
    endpoint: str = Field(default="/info")
    retrieved_at_ms: int
    first_bar_ms: int | None = None
    last_bar_ms: int | None = None
    interval: Interval
    record_count: int = Field(..., ge=0)
    rejected_count: int = Field(default=0, ge=0)
    schema_version: str = "1.0"


__all__ = [
    "Candle",
    "PerpMarket",
    "AssetContext",
    "LiquidityMetrics",
    "Exclusion",
    "UniverseSnapshot",
    "BookLevel",
    "OrderBook",
    "DataProvenance",
    "Interval",
]
