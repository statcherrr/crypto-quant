"""Configuration validation tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from config import (
    DataConfig,
    ExchangeConfig,
    Settings,
    StorageConfig,
    UniverseConfig,
    ensure_data_dirs,
)

FORBIDDEN_NAME_FRAGMENTS = (
    "private_key",
    "privatekey",
    "secret",
    "seed",
    "mnemonic",
    "passphrase",
    "api_key",
    "apikey",
    "signature",
    "wallet",
    "password",
    "credential",
)


def _field_names(model_cls) -> list[str]:
    """All declared field names of a pydantic model."""
    return list(model_cls.model_fields)


# ---------------------------------------------------------------- defaults


def test_defaults_are_read_only_research():
    settings = Settings()
    assert settings.mode == "research"
    assert settings.exchange.name == "hyperliquid"
    assert settings.exchange.testnet is False
    assert settings.storage.backend == "sqlite"
    assert settings.universe.size == 10


def test_default_timeframes_cover_research_needs():
    data = DataConfig()
    assert {"1h", "4h", "1d"}.issubset(set(data.eligible_timeframes))
    assert set(data.eligible_timeframes).issubset(
        set(data.refresh_intervals_seconds)
    )


# ---------------------------------------------------------------- credentials


@pytest.mark.parametrize(
    "model_cls",
    [Settings, ExchangeConfig, DataConfig, UniverseConfig, StorageConfig],
)
def test_no_credential_fields_exist(model_cls):
    """Phase 1 must have no field that could hold a secret."""
    for name in _field_names(model_cls):
        lowered = name.lower()
        for fragment in FORBIDDEN_NAME_FRAGMENTS:
            assert fragment not in lowered, (
                f"{model_cls.__name__}.{name} looks like a credential field; "
                "Phase 1 must stay secret-free"
            )


# ---------------------------------------------------------------- validation


def test_universe_size_bounds():
    with pytest.raises(ValidationError):
        UniverseConfig(size=0)
    with pytest.raises(ValidationError):
        UniverseConfig(size=51)
    assert UniverseConfig(size=15).size == 15


def test_weights_must_sum_to_one():
    with pytest.raises(ValidationError, match="sum to 1.0"):
        UniverseConfig(weights={"volume": 0.5, "open_interest": 0.5, "spread": 0.5})


def test_weights_must_have_expected_keys():
    with pytest.raises(ValidationError):
        UniverseConfig(weights={"volume": 1.0})


def test_weights_must_be_non_negative():
    with pytest.raises(ValidationError, match="non-negative"):
        UniverseConfig(weights={"volume": -0.1, "open_interest": 0.6, "spread": 0.5})


def test_unsupported_timeframe_rejected():
    with pytest.raises(ValidationError, match="unsupported timeframes"):
        DataConfig(eligible_timeframes=["1h", "4h", "1d", "7h"])


def test_missing_required_timeframe_rejected():
    with pytest.raises(ValidationError, match="missing required timeframes"):
        DataConfig(eligible_timeframes=["1h", "4h"])


def test_refresh_interval_required_for_each_timeframe():
    with pytest.raises(ValidationError, match="refresh_intervals_seconds"):
        DataConfig(
            eligible_timeframes=["1h", "4h", "1d"],
            refresh_intervals_seconds={"1h": 3600},
        )


def test_spread_ratio_bounds():
    with pytest.raises(ValidationError):
        UniverseConfig(max_spread_ratio=2.0)


def test_storage_backend_literal():
    with pytest.raises(ValidationError):
        StorageConfig(backend="postgres")


def test_mode_rejects_live_trading():
    with pytest.raises(ValidationError):
        Settings(mode="live")


def test_unknown_setting_forbidden():
    with pytest.raises(ValidationError):
        Settings(unexpected_option=True)


def test_testnet_flag_rewrites_base_url():
    exchange = ExchangeConfig(testnet=True)
    assert "testnet" in exchange.base_url


def test_base_url_must_be_https():
    with pytest.raises(ValidationError, match="https"):
        Settings(
            exchange=ExchangeConfig(base_url="http://api.hyperliquid.xyz")
        )


def test_load_settings_applies_overrides():
    from config import load_settings

    settings = load_settings(universe={"size": 5})
    assert settings.universe.size == 5
    assert settings.universe.min_volume_24h_usd > 0


def test_ensure_data_dirs_creates_paths(tmp_path):
    settings = Settings(
        storage=StorageConfig(
            database_path=str(tmp_path / "db" / "market.db"),
            snapshot_dir=str(tmp_path / "snaps"),
            export_dir=str(tmp_path / "exports"),
        )
    )
    ensure_data_dirs(settings)
    assert (tmp_path / "db").is_dir()
    assert (tmp_path / "snaps").is_dir()
    assert (tmp_path / "exports").is_dir()
