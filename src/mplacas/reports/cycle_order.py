"""Ordem dos snapshots mensais pelo ciclo que vale por mês (INT-AUD-2026-12, F-10)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import asc, desc

from mplacas.billing.db_models import UtilityBillRecord
from mplacas.reports.db_models import MonthlyReportSnapshotRecord


def cycle_order(*, newest_first: bool) -> tuple[Any, ...]:
    """Ordem do "ciclo que vale por mês" (INT-AUD-2026-12, F-10).

    Dentro do mês de referência, a fatura que entrou por último no sistema é o
    refaturamento que vale (``utility_bills.created_at``), com o id da fatura
    como desempate determinístico. A hora em que o snapshot foi gravado não
    decide: refazer o relatório de uma fatura antiga não a torna mais nova que
    a fatura que a substituiu. A data de emissão da fatura não é guardada, por
    isso a entrada no sistema é o critério. A gravação do snapshot e o id dele
    só entram como último recurso, para um snapshot sem fatura (a chave
    estrangeira impede isso em produção) e para a ordem ser sempre a mesma.
    """
    columns: tuple[Any, ...] = (
        MonthlyReportSnapshotRecord.reference_month,
        UtilityBillRecord.created_at,
        UtilityBillRecord.id,
        MonthlyReportSnapshotRecord.created_at,
        MonthlyReportSnapshotRecord.id,
    )
    if newest_first:
        return tuple(desc(column).nulls_last() for column in columns)
    return tuple(asc(column).nulls_first() for column in columns)
