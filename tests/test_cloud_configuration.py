from __future__ import annotations

import pytest
from pydantic import ValidationError

from mplacas.core.config import Settings


def test_production_configuration_accepts_postgresql_and_operational_key() -> None:
    settings = Settings(
        _env_file=None,
        env="production",
        database_url="postgresql+asyncpg://user:secret@db.example/mplacas",
        operations_api_key="synthetic-key",
        port=8080,
    )

    assert settings.env == "production"
    assert settings.port == 8080
    assert "user:secret" not in repr(settings)
    assert settings.safe_summary()["database_backend"] == "postgresql"
    assert settings.safe_summary()["operational_auth_configured"] is True
    # NEPViewer, Open-Meteo (arquivo, previsão e satélite) e Banco Central.
    assert settings.safe_summary()["external_http_allowed_host_count"] == 5
    assert settings.climate_satellite_url == "https://satellite-api.open-meteo.com/v1/archive"


def test_production_rejects_sqlite() -> None:
    with pytest.raises(ValidationError, match="SQLite is not allowed"):
        Settings(
            _env_file=None,
            env="production",
            database_url="sqlite+aiosqlite:///./mplacas.db",
            operations_api_key="synthetic-key",
        )


def test_production_requires_operational_key() -> None:
    with pytest.raises(ValidationError, match="operational API key"):
        Settings(
            _env_file=None,
            env="production",
            database_url="postgresql+asyncpg://user@db.example/mplacas",
        )


def test_production_rejects_external_host_outside_allowlist() -> None:
    with pytest.raises(ValidationError, match="MPLACAS_CLIMATE_ARCHIVE_BASE_URL"):
        Settings(
            _env_file=None,
            env="production",
            database_url="postgresql+asyncpg://user@db.example/mplacas",
            operations_api_key="synthetic-key",
            climate_archive_base_url="https://unexpected.example/archive",
        )


def test_satellite_outside_allowlist_is_switched_off_not_fatal() -> None:
    settings = Settings(
        _env_file=None,
        env="production",
        database_url="postgresql+asyncpg://user@db.example/mplacas",
        operations_api_key="synthetic-key",
        external_http_allowed_hosts="api.nepviewer.net,archive-api.open-meteo.com",
    )
    assert settings.climate_satellite_url is None


def test_satellite_can_be_switched_off() -> None:
    settings = Settings(_env_file=None, climate_satellite_base_url=None)
    assert settings.climate_satellite_url is None


def test_production_rejects_non_https_external_url() -> None:
    with pytest.raises(ValidationError, match="MPLACAS_EXPLANATION_API_URL"):
        Settings(
            _env_file=None,
            env="production",
            database_url="postgresql+asyncpg://user@db.example/mplacas",
            operations_api_key="synthetic-key",
            external_http_allowed_hosts=(
                "api.nepviewer.net,archive-api.open-meteo.com,explain.example"
            ),
            explanation_api_url="http://explain.example/explain",
        )


def test_production_accepts_allowlisted_explanation_host() -> None:
    settings = Settings(
        _env_file=None,
        env="production",
        database_url="postgresql+asyncpg://user@db.example/mplacas",
        operations_api_key="synthetic-key",
        external_http_allowed_hosts=(
            "api.nepviewer.net,archive-api.open-meteo.com,explain.example"
        ),
        explanation_api_url="https://explain.example/explain",
    )

    assert settings.explanation_provider_configured is True


def test_port_must_be_valid() -> None:
    with pytest.raises(ValidationError, match="PORT"):
        Settings(_env_file=None, port=70000)


def test_development_and_test_allow_sqlite() -> None:
    development = Settings(_env_file=None, env="development")
    test = Settings(_env_file=None, env="test")

    assert development.env == "development"
    assert test.env == "test"
    assert development.safe_summary()["database_backend"] == "sqlite"


def test_outbox_policy_rejects_invalid_limits() -> None:
    with pytest.raises(ValidationError, match="outbox dispatch batch size"):
        Settings(_env_file=None, outbox_dispatch_batch_size=1001)

    with pytest.raises(ValidationError, match="outbox retry and lock values"):
        Settings(_env_file=None, outbox_max_attempts=0)


def test_tracing_configuration_requires_endpoint_and_valid_sample_rate() -> None:
    with pytest.raises(ValidationError, match="MPLACAS_OTLP_ENDPOINT"):
        Settings(_env_file=None, tracing_enabled=True)

    with pytest.raises(ValidationError, match="trace sample rate"):
        Settings(_env_file=None, trace_sample_rate=1.1)

    settings = Settings(
        _env_file=None,
        otlp_endpoint="https://otlp.example.com",
        tracing_enabled=True,
        trace_sample_rate=0.25,
    )

    assert settings.safe_summary()["tracing_enabled"] is True
    assert settings.safe_summary()["trace_sample_rate"] == 0.25


def test_metrics_configuration_requires_endpoint_and_valid_interval() -> None:
    with pytest.raises(ValidationError, match="MPLACAS_OTLP_ENDPOINT"):
        Settings(_env_file=None, metrics_enabled=True)
    with pytest.raises(ValidationError, match="metrics export interval"):
        Settings(_env_file=None, metrics_export_interval_seconds=5)
    with pytest.raises(ValidationError, match="metrics export interval"):
        Settings(_env_file=None, metrics_export_interval_seconds=4000)

    settings = Settings(
        _env_file=None,
        otlp_endpoint="https://otlp.example.com",
        metrics_enabled=True,
        metrics_export_interval_seconds=120,
    )
    assert settings.safe_summary()["metrics_enabled"] is True
    assert settings.safe_summary()["metrics_export_interval_seconds"] == 120
    assert "synthetic-project" not in repr(settings.safe_summary())
