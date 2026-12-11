"""JSON codec of the report lineage block (DQ-004).

Kept apart from ``serialization.py`` and ``snapshot.py`` so those stay focused
(``test_module_boundaries``). Depends only on the report contract.
"""

from __future__ import annotations

import uuid

from mplacas.reports.contract import ReportCycleLineage, ReportLineage


def _serialize_cycle(cycle: ReportCycleLineage) -> dict[str, object]:
    return {
        "bill_id": str(cycle.bill_id),
        "inputs_sha256": cycle.inputs_sha256,
        "window_readings": cycle.window_readings,
        "reading_sources": [[source, count] for source, count in cycle.reading_sources],
        "window_irradiation_days": cycle.window_irradiation_days,
        "irradiation_sources": list(cycle.irradiation_sources),
        "full_tariff_brl_kwh": cycle.full_tariff_brl_kwh,
        "operating_periods": cycle.operating_periods,
    }


def serialize_lineage(lineage: ReportLineage) -> dict[str, object]:
    return {
        "lineage_version": lineage.lineage_version,
        "inputs_sha256": lineage.inputs_sha256,
        "quality_contract_version": lineage.quality_contract_version,
        "current_cycle": _serialize_cycle(lineage.current_cycle),
        "previous_cycle": (
            None
            if lineage.previous_cycle is None
            else _serialize_cycle(lineage.previous_cycle)
        ),
    }


def _int(item: dict[str, object], key: str) -> int:
    value = item[key]
    # bool is an int subclass; a counter is never true/false.
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"lineage {key} must be an integer")
    return value


def _list(item: dict[str, object], key: str) -> list[object]:
    value = item[key]
    if not isinstance(value, list):
        raise TypeError(f"lineage {key} must be a list")
    return value


def _deserialize_cycle(item: object) -> ReportCycleLineage:
    if not isinstance(item, dict):
        raise TypeError("lineage cycle must be an object")
    tariff = item["full_tariff_brl_kwh"]
    if tariff is not None and not isinstance(tariff, str):
        raise TypeError("lineage tariff must be text")
    sources: list[tuple[str, int]] = []
    for entry in _list(item, "reading_sources"):
        if not isinstance(entry, list) or len(entry) != 2:
            raise TypeError("lineage reading source must be a [source, count] pair")
        sources.append((str(entry[0]), _int({"count": entry[1]}, "count")))
    return ReportCycleLineage(
        bill_id=uuid.UUID(str(item["bill_id"])),
        inputs_sha256=str(item["inputs_sha256"]),
        window_readings=_int(item, "window_readings"),
        reading_sources=tuple(sources),
        window_irradiation_days=_int(item, "window_irradiation_days"),
        irradiation_sources=tuple(str(source) for source in _list(item, "irradiation_sources")),
        full_tariff_brl_kwh=tariff,
        operating_periods=_int(item, "operating_periods"),
    )


def deserialize_lineage(item: object) -> ReportLineage | None:
    # Snapshots written before DQ-004 have no lineage key at all.
    if item is None:
        return None
    if not isinstance(item, dict):
        raise TypeError("lineage must be an object")
    previous = item["previous_cycle"]
    return ReportLineage(
        lineage_version=str(item["lineage_version"]),
        inputs_sha256=str(item["inputs_sha256"]),
        quality_contract_version=str(item["quality_contract_version"]),
        current_cycle=_deserialize_cycle(item["current_cycle"]),
        previous_cycle=None if previous is None else _deserialize_cycle(previous),
    )
