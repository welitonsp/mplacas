from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mplacas.db.base import Base
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID
from mplacas.organizations.db_models import OrganizationRecord as OrganizationRecord


def _default_organization_id() -> uuid.UUID:
    return DEFAULT_ORGANIZATION_ID


class DataStatus(str, enum.Enum):
    PROVISIONAL = "PROVISIONAL"
    CONSOLIDATED = "CONSOLIDATED"
    INCOMPLETE = "INCOMPLETE"
    UNAVAILABLE = "UNAVAILABLE"


class Plant(Base):
    __tablename__ = "plants"
    __table_args__ = (
        CheckConstraint(
            "installed_power_kwp IS NULL OR installed_power_kwp > 0",
            name="ck_plants_installed_power_positive",
        ),
        CheckConstraint(
            "ac_capacity_kw IS NULL OR ac_capacity_kw > 0",
            name="ck_plants_ac_capacity_positive",
        ),
        CheckConstraint(
            "array_tilt_degrees IS NULL OR "
            "(array_tilt_degrees >= 0 AND array_tilt_degrees <= 90)",
            name="ck_plants_array_tilt_range",
        ),
        CheckConstraint(
            "array_azimuth_degrees IS NULL OR "
            "(array_azimuth_degrees >= 0 AND array_azimuth_degrees < 360)",
            name="ck_plants_array_azimuth_range",
        ),
        CheckConstraint(
            "module_technology IS NULL OR module_technology IN "
            "('MONOCRYSTALLINE_SILICON', 'POLYCRYSTALLINE_SILICON', "
            "'THIN_FILM', 'OTHER')",
            name="ck_plants_module_technology",
        ),
        CheckConstraint(
            "investment_amount_brl IS NULL OR investment_amount_brl > 0",
            name="ck_plants_investment_amount_positive",
        ),
        CheckConstraint(
            "expansion_proposal_brl IS NULL OR expansion_proposal_brl > 0",
            name="ck_plants_expansion_proposal_positive",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        default=_default_organization_id,
    )
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64), default="America/Sao_Paulo")
    installed_power_kwp: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 3), nullable=True
    )
    ac_capacity_kw: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    array_tilt_degrees: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    array_azimuth_degrees: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    module_technology: Mapped[str | None] = mapped_column(String(40), nullable=True)
    commissioned_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    investment_amount_brl: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    investment_recorded_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Proposta de ampliação (ADR-089, etapa 2): valor total informado pelo dono
    # e se ela inclui inversor novo. Quem informou fica na auditoria.
    expansion_proposal_brl: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    expansion_proposal_includes_inverter: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    expansion_proposal_recorded_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # ADR-093 § 7: campos que o sistema preencheu sozinho na conexão, com a
    # origem — ``BRAND`` (veio do app da marca) ou ``ESTIMATE`` (estimado, ex.:
    # inclinação ≈ latitude). Quando o dono edita o campo, a marca some: o
    # valor passa a ser dele. ``None`` = nada preenchido automaticamente.
    auto_filled: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    devices: Mapped[list[Device]] = relationship(
        back_populates="plant", cascade="all, delete-orphan"
    )


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        UniqueConstraint("provider", "serial_number"),
        CheckConstraint(
            "dc_capacity_kwp IS NULL OR dc_capacity_kwp > 0",
            name="ck_devices_dc_capacity_positive",
        ),
        CheckConstraint(
            "ac_capacity_kw IS NULL OR ac_capacity_kw > 0",
            name="ck_devices_ac_capacity_positive",
        ),
        CheckConstraint(
            "retired_on IS NULL OR (active_from IS NOT NULL AND retired_on > active_from)",
            name="ck_devices_operating_period",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plants.id", ondelete="CASCADE"),
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(40), default="NEPVIEWER")
    serial_number: Mapped[str] = mapped_column(String(120))
    # Explicit verified operating dates, not database registration timestamps.
    active_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    retired_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    dc_capacity_kwp: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    ac_capacity_kw: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    plant: Mapped[Plant] = relationship(back_populates="devices")
    daily_energy: Mapped[list[DailyEnergy]] = relationship(
        back_populates="device", cascade="all, delete-orphan"
    )


class DeviceCapacityEvidence(Base):
    """Verified maximum AC output over an explicit, finite local-date interval."""

    __tablename__ = "device_capacity_evidence"
    __table_args__ = (
        UniqueConstraint("device_id", "valid_from", name="uq_device_capacity_evidence_start"),
        CheckConstraint("valid_until > valid_from", name="ck_device_capacity_evidence_interval"),
        CheckConstraint(
            "max_ac_output_kw > 0 AND max_ac_output_kw <= 9999999.999",
            name="ck_device_capacity_evidence_power",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    max_ac_output_kw: Mapped[Decimal] = mapped_column(Numeric(10, 3))
    timezone: Mapped[str] = mapped_column(String(64))
    evidence_ref: Mapped[str] = mapped_column(String(200))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DeviceDcCapacityChange(Base):
    """Troca da potência DC de um inversor, a partir de um dia (só acrescenta).

    O valor novo vale a partir de ``changed_on`` (data local da usina); antes
    dele vale ``previous_dc_capacity_kwp``. Linhas nunca são reescritas.
    """

    __tablename__ = "device_dc_capacity_changes"
    __table_args__ = (
        Index("ix_device_dc_capacity_changes_device_day", "device_id", "changed_on"),
        CheckConstraint(
            "previous_dc_capacity_kwp IS NULL OR previous_dc_capacity_kwp > 0",
            name="ck_device_dc_capacity_changes_previous_positive",
        ),
        CheckConstraint(
            "new_dc_capacity_kwp IS NULL OR new_dc_capacity_kwp > 0",
            name="ck_device_dc_capacity_changes_new_positive",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    changed_on: Mapped[date] = mapped_column(Date)
    previous_dc_capacity_kwp: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 3), nullable=True
    )
    new_dc_capacity_kwp: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MaintenanceEvent(Base):
    """Uma limpeza, visita técnica ou outra manutenção da usina (ADR-107).

    Registrada pelo dono (Telegram ou API). ``occurred_on`` é a data local da
    usina em que a manutenção aconteceu; o efeito na produção é calculado na
    leitura (``mplacas.maintenance.effect``), nunca guardado.
    """

    __tablename__ = "maintenance_events"
    __table_args__ = (
        Index("ix_maintenance_events_plant_day", "plant_id", "occurred_on"),
        CheckConstraint(
            "kind IN ('CLEANING', 'TECHNICIAN_VISIT', 'OTHER')",
            name="ck_maintenance_events_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plants.id", ondelete="CASCADE"))
    occurred_on: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(280), nullable=True)
    source: Mapped[str] = mapped_column(String(20))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DeviceDayCurve(Base):
    """Curva de potência de um inversor num dia, a cada ~5 minutos (item 3).

    ``points`` guarda ``[minuto_do_dia, watts]`` no horário local da usina, já
    convertidos para potência em watts. ``reported_as`` diz como a marca mandou
    (potência em W ou kW, ou energia acumulada) e ``curve_kwh`` é a energia que
    a curva soma, conferida contra a produção do dia antes de gravar.
    """

    __tablename__ = "device_day_curves"
    __table_args__ = (
        UniqueConstraint("device_id", "curve_date", name="uq_device_day_curves_device_date"),
        CheckConstraint(
            "reported_as IN ('POWER_W', 'POWER_KW', 'CUMULATIVE_KWH', 'CUMULATIVE_WH')",
            name="ck_device_day_curves_reported_as",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    curve_date: Mapped[date] = mapped_column(Date)
    points: Mapped[list[list[int]]] = mapped_column(JSON)
    reported_as: Mapped[str] = mapped_column(String(20))
    curve_kwh: Mapped[Decimal] = mapped_column(Numeric(10, 3))
    source: Mapped[str] = mapped_column(String(40))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DailyEnergy(Base):
    __tablename__ = "daily_energy"
    __table_args__ = (
        UniqueConstraint("device_id", "production_date"),
        Index("ix_daily_energy_date_device", "production_date", "device_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE")
    )
    production_date: Mapped[date] = mapped_column(Date)
    energy_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    status: Mapped[DataStatus] = mapped_column(
        Enum(DataStatus), default=DataStatus.PROVISIONAL
    )
    source: Mapped[str] = mapped_column(String(40), default="NEPVIEWER_V2")
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    device: Mapped[Device] = relationship(back_populates="daily_energy")
    versions: Mapped[list[DailyEnergyVersion]] = relationship(
        back_populates="daily_energy", cascade="all, delete-orphan"
    )


class MeterReading(Base):
    """Total acumulado de um aparelho lido na marca numa madrugada (ADR-098).

    Para contas cujo token só lê a lista de usinas: a diferença entre duas
    noites seguidas é a produção do dia anterior.
    """

    __tablename__ = "meter_readings"
    __table_args__ = (
        UniqueConstraint("device_id", "reading_date", name="uq_meter_readings_device_date"),
        CheckConstraint("total_kwh >= 0", name="ck_meter_readings_total_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plants.id", ondelete="CASCADE"), index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    reading_date: Mapped[date] = mapped_column(Date)
    total_kwh: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    source: Mapped[str] = mapped_column(String(40))
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class NextBillForecastSnapshot(Base):
    """Previsão da próxima fatura guardada pelo job diário (INT-014, etapa 6).

    Uma linha por usina e dia, nunca reescrita: a primeira gravação do dia
    vale. Serve para comparar, quando a fatura chegar, o que foi previsto com
    o que veio (ADR-104).
    """

    __tablename__ = "next_bill_forecast_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "plant_id", "forecast_date", name="uq_next_bill_forecast_snapshots_plant_date"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plants.id", ondelete="CASCADE"), index=True
    )
    forecast_date: Mapped[date] = mapped_column(Date)
    model_version: Mapped[str] = mapped_column(String(40))
    available: Mapped[bool] = mapped_column(Boolean)
    reference_month: Mapped[str | None] = mapped_column(String(7), nullable=True)
    cycle_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_reading_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    likely_production_kwh: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 3), nullable=True
    )
    likely_credit_balance_end_kwh: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 3), nullable=True
    )
    likely_bill_estimate_brl: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DailyEnergyVersion(Base):
    __tablename__ = "daily_energy_versions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    daily_energy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("daily_energy.id", ondelete="CASCADE"),
        index=True,
    )
    energy_kwh: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    status: Mapped[DataStatus] = mapped_column(Enum(DataStatus))
    # Unknown for legacy versions; never infer the historical source.
    source: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    daily_energy: Mapped[DailyEnergy] = relationship(back_populates="versions")
