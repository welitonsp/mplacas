"""Input lineage of a monthly report (DQ-004).

A snapshot already proves its own payload did not change (``payload_sha256``).
This module records *which inputs* produced it: the exact cycle inputs the
calculation read, digested the same way as the dashboard cache key, plus
legible counters. Nothing here is a timestamp, so rebuilding a report from
unchanged inputs yields the same lineage and the same payload checksum.
"""

from __future__ import annotations

from collections import Counter

from mplacas.data_quality import QUALITY_CONTRACT_VERSION
from mplacas.intelligence.cycle_service import CycleInputs
from mplacas.intelligence.dashboard_cache import fingerprint_loaded_cycles
from mplacas.reports.contract import ReportCycleLineage, ReportLineage

LINEAGE_VERSION = "DQ_004_V1"
UNKNOWN_SOURCE = "UNKNOWN"


def cycle_lineage(inputs: CycleInputs) -> ReportCycleLineage:
    sources = Counter(reading.source or UNKNOWN_SOURCE for reading in inputs.readings)
    irradiation_sources = sorted(
        {source for _, day_sources in inputs.irradiation_sources for source in day_sources}
    )
    return ReportCycleLineage(
        bill_id=inputs.confirmed_bill.id,
        inputs_sha256=fingerprint_loaded_cycles((inputs,)),
        window_readings=len(inputs.readings),
        reading_sources=tuple(sorted(sources.items())),
        window_irradiation_days=len(inputs.irradiation),
        irradiation_sources=tuple(irradiation_sources),
        full_tariff_brl_kwh=None if inputs.full_tariff is None else str(inputs.full_tariff),
        operating_periods=len(inputs.operating_periods),
    )


def report_lineage(current: CycleInputs, previous: CycleInputs | None) -> ReportLineage:
    loaded = (current,) if previous is None else (current, previous)
    return ReportLineage(
        lineage_version=LINEAGE_VERSION,
        inputs_sha256=fingerprint_loaded_cycles(loaded),
        quality_contract_version=QUALITY_CONTRACT_VERSION,
        current_cycle=cycle_lineage(current),
        previous_cycle=None if previous is None else cycle_lineage(previous),
    )
