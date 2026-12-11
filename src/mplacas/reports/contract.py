from __future__ import annotations

import uuid
from dataclasses import dataclass

REPORT_SCHEMA_VERSION = "1.0"


@dataclass(frozen=True, slots=True)
class ReportMetric:
    key: str
    label: str
    value: str
    unit: str | None
    nature: str
    source: str


@dataclass(frozen=True, slots=True)
class ReportDiagnostic:
    code: str
    severity: str
    message: str
    recommended_action: str


@dataclass(frozen=True, slots=True)
class ReportTrendMetric:
    key: str
    label: str
    absolute_delta: str
    unit: str
    percent_delta: str | None
    direction: str


@dataclass(frozen=True, slots=True)
class MonthlyReportTrend:
    current_reference_month: str
    previous_reference_month: str
    metrics: tuple[ReportTrendMetric, ...]
    diagnostics: tuple[ReportDiagnostic, ...]


@dataclass(frozen=True, slots=True)
class ReportCycleLineage:
    """Identity of the inputs of one cycle used by a report (DQ-004).

    ``inputs_sha256`` is the same digest the dashboard cache uses for that
    cycle, so it changes whenever any value the calculation read changes.
    The counters only make the digest legible; they are not a second source.
    ``window_*`` counters cover the whole reference window the calculation
    reads (cycle ± ``REFERENCE_WINDOW_DAYS``), not only the billed cycle.
    Digests are comparable only between reports of the same lineage version:
    the digest covers every ``CycleInputs`` field, so changing that shape
    requires a new ``LINEAGE_VERSION``.
    """

    bill_id: uuid.UUID
    inputs_sha256: str
    window_readings: int
    reading_sources: tuple[tuple[str, int], ...]
    window_irradiation_days: int
    irradiation_sources: tuple[str, ...]
    full_tariff_brl_kwh: str | None
    operating_periods: int


@dataclass(frozen=True, slots=True)
class ReportLineage:
    lineage_version: str
    inputs_sha256: str
    quality_contract_version: str
    current_cycle: ReportCycleLineage
    previous_cycle: ReportCycleLineage | None


@dataclass(frozen=True, slots=True)
class MonthlyEnergyReport:
    schema_version: str
    calculation_version: str
    plant_id: uuid.UUID
    bill_id: uuid.UUID
    reference_month: str
    status: str
    headline: str
    metrics: tuple[ReportMetric, ...]
    quality: tuple[ReportMetric, ...]
    diagnostics: tuple[ReportDiagnostic, ...]
    priority_actions: tuple[str, ...]
    trend: MonthlyReportTrend | None
    # DQ-004: only reports built from a confirmed bill carry it. Snapshots
    # written before it existed have no such key and stay byte-identical.
    lineage: ReportLineage | None = None
