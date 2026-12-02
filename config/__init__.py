"""Validated application configuration for the Hyperliquid quant system.

Phase 1 is strictly READ-ONLY. This configuration deliberately contains
no fields for private keys, seed phrases, wallet addresses, API trading
credentials, or account management. If such a field were needed, its
absence here is the safety boundary, not an oversight.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SUPPORTED_INTERVALS = ["1m", "5m", "15m", "1h", "4h", "1d"]
REQUIRED_INTERVALS = ["1h", "4h", "1d"]


class ExchangeConfig(BaseModel):
    """Exchange environment configuration (public market data only)."""

    name: Literal["hyperliquid"] = Field(
        default="hyperliquid", description="Exchange identifier"
    )
    environment: Literal["paper", "live"] = Field(
        default="paper",
        description="Operating mode label. Phase 1 only ever reads public data.",
    )
    testnet: bool = Field(
        default=False, description="Use the Hyperliquid testnet base URL"
    )
    base_url: str = Field(
        default="https://api.hyperliquid.xyz",
        description="Public API host. Only the /info endpoint is ever called.",
    )
    timeout_seconds: float = Field(
        default=15.0, gt=0, le=120, description="Per-request HTTP timeout"
    )
    max_retries: int = Field(
        default=4, ge=0, le=10, description="Retry attempts for failed requests"
    )
    backoff_base_seconds: float = Field(
        default=0.5, gt=0, le=30, description="Base for exponential backoff"
    )
    max_backoff_seconds: float = Field(
        default=8.0, gt=0, le=120, description="Backoff ceiling"
    )
    rate_limit_weight_per_minute: int = Field(
        default=1200, gt=0, description="Documented per-IP weight budget"
    )

    @model_validator(mode="after")
    def _testnet_url_matches_flag(self) -> ExchangeConfig:
        if self.testnet and "testnet" not in self.base_url:
            object.__setattr__(
                self, "base_url", "https://api.hyperliquid-testnet.xyz"
            )
        return self


class DataConfig(BaseModel):
    """Data refresh and ingestion configuration."""

    refresh_intervals_seconds: dict[str, int] = Field(
        default_factory=lambda: {"1h": 3600, "4h": 14400, "1d": 86400},
        description="Seconds between refreshes per timeframe",
    )
    eligible_timeframes: list[str] = Field(
        default_factory=lambda: list(REQUIRED_INTERVALS),
        description="Timeframes the system will ingest and store",
    )
    candle_page_size: int = Field(
        default=500,
        ge=1,
        le=5000,
        description="Candles requested per call (API returns max 500 per range)",
    )
    max_candles_per_request: int = Field(
        default=5000,
        ge=1,
        le=5000,
        description="Documented cap: only the most recent 5000 candles exist",
    )
    stale_data_max_age_seconds: int = Field(
        default=3600, gt=0, description="Age after which data is flagged stale"
    )

    @field_validator("eligible_timeframes")
    @classmethod
    def _valid_timeframes(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("eligible_timeframes cannot be empty")
        unknown = [t for t in v if t not in SUPPORTED_INTERVALS]
        if unknown:
            raise ValueError(
                f"unsupported timeframes {unknown}; supported: {SUPPORTED_INTERVALS}"
            )
        missing = [t for t in REQUIRED_INTERVALS if t not in v]
        if missing:
            raise ValueError(
                f"missing required timeframes {missing} (1H/4H/1D needed for research)"
            )
        return v

    @model_validator(mode="after")
    def _refresh_keys(self) -> DataConfig:
        for tf in self.eligible_timeframes:
            if tf not in self.refresh_intervals_seconds:
                raise ValueError(
                    f"refresh_intervals_seconds missing entry for timeframe {tf}"
                )
            if self.refresh_intervals_seconds[tf] <= 0:
                raise ValueError(f"refresh interval for {tf} must be positive")
        return self


class UniverseConfig(BaseModel):
    """Dynamic universe selection configuration."""

    size: int = Field(default=10, ge=1, le=50, description="Markets in the universe")
    recalc_interval_seconds: int = Field(
        default=3600, gt=0, description="How often the universe is recalculated"
    )
    min_volume_24h_usd: float = Field(
        default=5_000_000.0, ge=0, description="Minimum 24h notional volume"
    )
    min_open_interest_usd: float = Field(
        default=1_000_000.0, ge=0, description="Minimum open interest in USD"
    )
    max_spread_ratio: float = Field(
        default=0.01,
        ge=0,
        le=1,
        description="Maximum acceptable relative bid/ask spread (0.01 = 1%)",
    )
    require_order_book: bool = Field(
        default=True,
        description="Require a live L2 book snapshot for spread measurement",
    )
    volume_spike_lookback_days: int = Field(
        default=3,
        ge=1,
        description="Days of context used to discount one-off volume spikes",
    )
    volume_spike_multiple: float = Field(
        default=3.0,
        gt=0,
        description="Rank volume as spike-discounted if > multiple x baseline",
    )
    weights: dict[str, float] = Field(
        default_factory=lambda: {"volume": 0.45, "open_interest": 0.35, "spread": 0.20},
        description="Weights for the composite liquidity score",
    )
    snapshot_dir: str = Field(
        default="var/universe_snapshots",
        description="Directory for auditable universe snapshots (local dev only; stored in DB in production)",
    )

    @field_validator("weights")
    @classmethod
    def _weights_valid(cls, v: dict[str, float]) -> dict[str, float]:
        expected = {"volume", "open_interest", "spread"}
        if set(v) != expected:
            raise ValueError(f"weights must have exactly the keys {sorted(expected)}")
        if any(w < 0 for w in v.values()):
            raise ValueError("weights must be non-negative")
        total = sum(v.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"weights must sum to 1.0 (got {total})")
        return v


class StorageConfig(BaseModel):
    """Persistence configuration.

    Production: set DATABASE_URL (PostgreSQL connection string) or
    HLQ_STORAGE__DATABASE_URL. Local development: use database_path
    (SQLite file).
    """

    backend: Literal["sqlite", "json", "postgres"] = Field(
        default="sqlite",
        description="sqlite (local dev) or postgres (production)",
    )
    database_path: str = Field(
        default="var/market_data.db", description="SQLite database file path (local dev)"
    )
    database_url: str | None = Field(
        default=None,
        description="PostgreSQL connection string (production). Set via DATABASE_URL or HLQ_STORAGE__DATABASE_URL.",
    )
    snapshot_dir: str = Field(
        default="var/universe_snapshots",
        description="Universe snapshot directory (local dev only; Supabase stores snapshots in production)",
    )
    export_dir: str = Field(
        default="var/exports",
        description="JSON export directory (local dev only; not available on Render Free)",
    )

    @model_validator(mode="after")
    def _require_url_for_postgres(self) -> StorageConfig:
        """If backend is postgres, database_url must be set."""
        if self.backend == "postgres" and not self.database_url:
            raise ValueError("database_url is required when backend is 'postgres'")
        return self


class LoggingConfig(BaseModel):
    """Structured logging configuration."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", description="Root logging level"
    )
    json_logs: bool = Field(default=False, description="Emit JSON-formatted log lines")


class Settings(BaseSettings):
    """Top-level validated settings."""

    model_config = SettingsConfigDict(
        env_prefix="HLQ_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="forbid",
    )

    mode: Literal["research", "paper"] = Field(
        default="research", description="Phase 1 operating mode"
    )
    exchange: ExchangeConfig = Field(default_factory=ExchangeConfig)
    data: DataConfig = Field(default_factory=DataConfig)
    universe: UniverseConfig = Field(default_factory=UniverseConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @model_validator(mode="after")
    def _read_only_guard(self) -> Settings:
        # Phase 1 must never run in a mode that implies live execution.
        if self.mode not in ("research", "paper"):
            raise ValueError("Phase 1 supports only 'research' or 'paper' modes")
        if not self.exchange.base_url.startswith("https://"):
            raise ValueError("base_url must use https")
        return self


def load_settings(**overrides) -> Settings:
    """Load settings from environment/.env, applying explicit overrides.

    Args:
        **overrides: Nested field overrides, e.g. universe={"size": 5}.

    Returns:
        Validated Settings instance.
    """
    if not overrides:
        return Settings()
    return Settings(**overrides)


def _detect_backend(settings: Settings) -> Literal["sqlite", "postgres"]:
    """Detect which backend to use based on configuration.

    Production: DATABASE_URL or HLQ_STORAGE__DATABASE_URL set → postgres.
    Local dev: neither set → sqlite (default).
    """
    db_url = settings.storage.database_url
    if db_url:
        return "postgres"
    # Check DATABASE_URL (Render sets this directly, not under HLQ_ prefix)
    raw_db_url = os.environ.get("DATABASE_URL")
    if raw_db_url:
        return "postgres"
    hlq_db_url = os.environ.get("HLQ_STORAGE__DATABASE_URL")
    if hlq_db_url:
        return "postgres"
    return "sqlite"


def ensure_data_dirs(settings: Settings) -> None:
    """Create the local data directories referenced by settings (SQLite only).

    In production (PostgreSQL / Render), no local data directories are needed.
    In local dev (SQLite), all three directories are created.
    """
    if _detect_backend(settings) == "sqlite":
        paths = [
            Path(settings.storage.database_path).parent,
            Path(settings.storage.snapshot_dir),
            Path(settings.storage.export_dir),
        ]
        for path in paths:
            os.makedirs(path, exist_ok=True)


def get_store(settings: Settings):
    """Return a data store instance (SQLite or PostgreSQL) based on settings."""
    backend = _detect_backend(settings)
    if backend == "postgres":
        from data.postgres import PostgresStore
        return PostgresStore(settings.storage.database_url)  # type: ignore
    from data import DataStore
    return DataStore(settings.storage.database_path)  # type: ignore


__all__ = [
    "Settings",
    "ExchangeConfig",
    "DataConfig",
    "UniverseConfig",
    "StorageConfig",
    "LoggingConfig",
    "load_settings",
    "ensure_data_dirs",
    "get_store",
    "SUPPORTED_INTERVALS",
    "REQUIRED_INTERVALS",
]
