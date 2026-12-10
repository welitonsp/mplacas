"""Request and response contracts for the provider connection HTTP API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mplacas.plants.schemas import ModuleTechnology

ConnectionStatus = Literal["SEM_CONEXAO", "CONECTADA", "FALHA"]


class ProviderAccountView(BaseModel):
    status: ConnectionStatus
    provider: str | None = None
    login_hint: str | None = None
    connected_at: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    devices_found: int | None = None


class PlantNow(BaseModel):
    provider: str
    # kWh desde a instalação e kW no momento da leitura; None = a marca não informou
    total_kwh: Decimal | None
    current_power_kw: Decimal | None
    read_at: datetime
    # True: a marca falhou agora e esta é a última leitura boa (até 24 h)
    stale: bool = False


class FirstConnectionResult(BaseModel):
    plant_id: uuid.UUID
    plant_name: str
    connection: ProviderAccountView
    # campo → "BRAND" (veio da marca) ou "ESTIMATE" (estimado); a tela pede conferência
    auto_filled: dict[str, str]


class PlantDraft(BaseModel):
    """A usina montada na prévia, ainda não salva. Valores como texto."""

    name: str
    installed_power_kwp: str | None
    latitude: str | None
    longitude: str | None
    city: str | None
    array_tilt_degrees: str | None
    array_azimuth_degrees: str | None
    module_technology: str | None


class ConnectPreview(BaseModel):
    provider: str
    devices_found: int
    plant: PlantDraft
    # campo → "BRAND" (veio da marca) | "ESTIMATE" (estimado)
    origins: dict[str, str]
    ticket: str
    expires_at: datetime


class PlantConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def _location_pair(self) -> PlantConfirmation:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude go together")
        return self
    installed_power_kwp: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=3)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90, max_digits=9, decimal_places=6)
    longitude: Decimal | None = Field(
        default=None, ge=-180, le=180, max_digits=9, decimal_places=6
    )
    array_tilt_degrees: Decimal | None = Field(
        default=None, ge=0, le=90, max_digits=5, decimal_places=2
    )
    array_azimuth_degrees: Decimal | None = Field(
        default=None, ge=0, lt=360, max_digits=5, decimal_places=2
    )
    module_technology: ModuleTechnology | None = None


class ConnectConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Sem limites aqui de propósito: erro de validação do pydantic repete o
    # valor recebido; tamanho e formato do bilhete são conferidos em open_ticket.
    ticket: str
    plant: PlantConfirmation


class ProfileRefreshResult(BaseModel):
    # campo → "BRAND" | "ESTIMATE" preenchido agora; vazio = nada novo
    auto_filled: dict[str, str]
    plant_name: str


class HistoryImportResult(BaseModel):
    start_date: date
    end_date: date
    # dias com produção recebidos da marca e quantos mudaram no banco
    days_received: int
    days_changed: int
    # False: a marca não libera o histórico desta conta; a produção diária vem
    # da leitura do total toda madrugada (ADR-098)
    history_available: bool = True
