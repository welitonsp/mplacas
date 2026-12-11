"""DQ-004: report lineage in the CSV, XLSX and PDF exports."""

from __future__ import annotations

import io
import uuid
import zipfile
from dataclasses import replace

from pypdf import PdfReader

from mplacas.reports.contract import (
    MonthlyEnergyReport,
    ReportCycleLineage,
    ReportLineage,
    ReportMetric,
)
from mplacas.reports.exporters import build_monthly_report_pdf, build_monthly_report_xlsx
from mplacas.reports.lineage_codec import lineage_rows
from mplacas.reports.serialization import monthly_report_to_csv

DIGEST = "ab" * 32
CYCLE_DIGEST = "cd" * 32
CURRENT_BILL = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
PREVIOUS_BILL = uuid.UUID("00000000-0000-0000-0000-0000000000a2")


def _report(*, with_previous: bool = True) -> MonthlyEnergyReport:
    metric = ReportMetric(
        key="cycle_production_kwh",
        label="Produção do ciclo",
        value="610.000",
        unit="kWh",
        nature="MEASURED",
        source="DAILY_ENERGY",
    )
    cycle = ReportCycleLineage(
        bill_id=CURRENT_BILL,
        inputs_sha256=CYCLE_DIGEST,
        window_readings=92,
        reading_sources=(("NEPVIEWER_V2", 90), ("UNKNOWN", 2)),
        window_irradiation_days=91,
        irradiation_sources=("OPEN_METEO",),
        full_tariff_brl_kwh="0.891810",
        operating_periods=1,
    )
    return MonthlyEnergyReport(
        schema_version="1.0",
        calculation_version="0.5.0",
        plant_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        bill_id=CURRENT_BILL,
        reference_month="2026-09",
        status="healthy",
        headline="Operação normal.",
        metrics=(metric,),
        quality=(),
        diagnostics=(),
        priority_actions=(),
        trend=None,
        lineage=ReportLineage(
            lineage_version="DQ_004_V1",
            inputs_sha256=DIGEST,
            quality_contract_version="INT_003_V1",
            current_cycle=cycle,
            previous_cycle=(
                replace(cycle, bill_id=PREVIOUS_BILL, full_tariff_brl_kwh=None)
                if with_previous
                else None
            ),
        ),
    )


def _rows(report: MonthlyEnergyReport) -> dict[str, str]:
    assert report.lineage is not None
    return {key: value for key, _, value in lineage_rows(report.lineage)}


def test_rows_keep_stored_values_and_name_every_field() -> None:
    rows = _rows(_report())

    assert rows["inputs_sha256"] == DIGEST
    assert rows["current_cycle.inputs_sha256"] == CYCLE_DIGEST
    assert rows["current_cycle.reading_source.NEPVIEWER_V2"] == "90"
    assert rows["current_cycle.reading_source.UNKNOWN"] == "2"
    assert rows["previous_cycle.bill_id"] == str(PREVIOUS_BILL)
    assert rows["previous_cycle.full_tariff_brl_kwh"] == "(indisponível)"


def test_first_cycle_says_there_is_no_previous_one() -> None:
    rows = _rows(_report(with_previous=False))

    assert rows["previous_cycle.bill_id"] == "(sem ciclo anterior)"
    assert "previous_cycle.inputs_sha256" not in rows


def test_csv_appends_lineage_rows_and_old_reports_are_unchanged() -> None:
    report = _report()
    without = replace(report, lineage=None)

    with_csv = monthly_report_to_csv(report)
    old_csv = monthly_report_to_csv(without)

    assert ",lineage," not in old_csv
    # Lineage rows come strictly after everything an older export had.
    assert with_csv.startswith(old_csv)
    added = with_csv[len(old_csv) :].splitlines()
    assert len(added) == len(_rows(report))
    assert added[1].startswith(f"lineage,inputs_sha256,Digest das entradas (SHA-256),{DIGEST},")
    assert all(",LINEAGE,MPLACAS_REPORT,2026-09," in line for line in added)


def _xlsx_strings(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return archive.read("xl/sharedStrings.xml").decode("utf-8")


def test_xlsx_lists_lineage_in_the_metadata_sheet_only_when_present() -> None:
    with_lineage = _xlsx_strings(build_monthly_report_xlsx(_report()))
    without = _xlsx_strings(build_monthly_report_xlsx(replace(_report(), lineage=None)))

    assert "Linhagem das entradas (DQ-004)" in with_lineage
    assert DIGEST in with_lineage  # full value, copyable
    assert "current_cycle.reading_source.NEPVIEWER_V2" in with_lineage
    assert "Linhagem" not in without
    assert DIGEST not in without


def _pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)


def test_pdf_audit_annex_shows_lineage_only_when_present() -> None:
    with_lineage = _pdf_text(build_monthly_report_pdf(_report()))
    without = _pdf_text(build_monthly_report_pdf(replace(_report(), lineage=None)))

    assert "Linhagem das entradas" in with_lineage
    # Digest split in two halves inside the cell; both halves present.
    assert DIGEST[:32] in with_lineage and DIGEST[32:] in with_lineage
    assert str(PREVIOUS_BILL) in with_lineage
    assert "Linhagem" not in without


def test_first_cycle_exports_say_there_is_no_previous_cycle() -> None:
    report = _report(with_previous=False)

    assert "(sem ciclo anterior)" in _xlsx_strings(build_monthly_report_xlsx(report))
    assert "(sem ciclo anterior)" in _pdf_text(build_monthly_report_pdf(report))
    assert (
        "previous_cycle.bill_id,Ciclo anterior: fatura,(sem ciclo anterior)"
        in monthly_report_to_csv(report)
    )


def test_provider_source_with_markup_is_escaped_not_interpreted() -> None:
    """A provider-supplied source name never breaks the PDF markup nor turns
    into a formula: it sits inside the key/label, never at the start of a
    cell, and the XLSX writer stores strings as text."""
    report = _report()
    assert report.lineage is not None
    hostile = replace(
        report,
        lineage=replace(
            report.lineage,
            current_cycle=replace(
                report.lineage.current_cycle, reading_sources=(("=CMD()<b>&x", 3),)
            ),
        ),
    )

    pdf = _pdf_text(build_monthly_report_pdf(hostile))
    csv_text = monthly_report_to_csv(hostile)
    xlsx = _xlsx_strings(build_monthly_report_xlsx(hostile))

    assert "=CMD()<b>&x" in pdf  # rendered literally, markup escaped
    assert "lineage,current_cycle.reading_source.=CMD()<b>&x," in csv_text
    assert not any(line.split(",")[1].startswith("=") for line in csv_text.splitlines()[1:])
    assert "current_cycle.reading_source.=CMD()&lt;b&gt;&amp;x" in xlsx
