"""Daily production digest — an informational message, not an alert.

Unlike `mplacas.alerts`, which exists to flag problems that require action
and is deliberately filtered by `minimum_severity`, the daily digest always
tells the user how yesterday went, even when everything was normal. It is
built and sent on its own path so it never gets caught by the alert
severity filter.

The module lives under `mplacas.reports` (not `mplacas.alerts`) because it
is not an alert: it has no severity, no fingerprint-based deduplication and
no "recommended action" — it is a periodic summary of already-computed
production data, which is what the rest of the `reports` package is about.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.alerts.telegram import TelegramAlertProvider
from mplacas.billing.read_repository import ConfirmedBillReadRepository
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.dayahead.estimate import DayForecast
from mplacas.dayahead.messages import digest_line as forecast_digest_line
from mplacas.dayahead.service import OutlookFetcher, forecast_for
from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.models import DailyEnergy, Device, Plant
from mplacas.db.quality import usable_energy_predicates
from mplacas.devices.comparison import (
    CHANGE_IMPROVED,
    CHANGE_STABLE,
    CHANGE_WORSENED,
    RECENT_DAYS,
    DeviceComparison,
    InverterComparison,
    gather_inverter_comparison,
)
from mplacas.maintenance.effect import AFTER_DAYS as MAINTENANCE_AFTER_DAYS
from mplacas.maintenance.messages import effect_sentence, entry_heading
from mplacas.maintenance.service import MaintenanceEntry, list_maintenance
from mplacas.soiling.estimate import SoilingStatus
from mplacas.soiling.messages import digest_line as soiling_digest_line
from mplacas.soiling.service import assess_plant_soiling
from mplacas.messaging.format import (
    Notification,
    Tone,
    format_kwh,
    format_percent,
    format_reference_month,
    format_weekday_date,
    month_name,
)

logger = logging.getLogger(__name__)

DASHBOARD_URL = "https://mplacas-frontend.pages.dev/dashboard"

#: How many days before the target date are used to establish a "normal"
#: rendimento (production per unit of irradiation) baseline.
RENDIMENTO_LOOKBACK_DAYS = 30

#: Abaixo deste percentual do esperado o resumo passa a explicar a diferença
#: (pouco sol) ou a pedir atenção (desempenho caiu sem o tempo explicar).
_BELOW_EXPECTED_PERCENT = Decimal(95)


class DailyDigestDataNotFoundError(LookupError):
    """There is no production data yet for the requested day."""


@dataclass(frozen=True, slots=True)
class DailyDigestMetrics:
    """Pure data assembled for a single day, before any rendering."""

    plant_id: uuid.UUID
    target_date: date
    production_kwh: Decimal
    #: Mesma produção esperada que as telas mostram (ADR-068); `None` quando a
    #: usina ainda não tem uma expectativa defensável — aí a linha some.
    expected_daily_production_kwh: Decimal | None
    irradiation_kwh_m2: Decimal | None
    cloud_cover_percent: Decimal | None
    rendimento: Decimal | None
    rendimento_median: Decimal | None
    month_total_kwh: Decimal | None
    month_days: int | None
    credit_balance_kwh: Decimal | None
    plant_name: str = "Sua usina"
    credit_reference_month: str | None = None
    #: Razão entre os inversores nos últimos dias (ADR-106). `None` ou
    #: indisponível: a linha some.
    inverter_comparison: InverterComparison | None = None
    #: A mesma comparação uma semana antes. Serve só para saber se uma
    #: mudança é nova (pede atenção) ou já vinha da semana anterior (só
    #: informa), para o resumo não repetir o mesmo aviso por dois meses.
    inverter_comparison_week_before: InverterComparison | None = None
    #: Manutenções cuja semana depois terminou neste dia (ADR-107): o resumo
    #: conta o antes e depois uma vez, no dia em que o resultado fica pronto.
    maintenance_results: tuple[MaintenanceEntry, ...] = ()
    #: Estimativa de sujeira (ADR-108). A linha só aparece nos marcos de
    #: dias sem chuva forte (30, 60, 90…), para não repetir todo dia.
    soiling: SoilingStatus | None = None
    #: Previsão de produção para o dia em que o resumo chega (ADR-109).
    #: Sem previsão do tempo, a linha some.
    today_forecast: DayForecast | None = None


@dataclass(frozen=True, slots=True)
class DailyDigestContent:
    """A ready-to-send Telegram message: HTML text plus an inline keyboard."""

    text: str
    reply_markup: dict[str, Any]


async def gather_daily_digest_metrics(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    target_date: date,
    expected_daily_production_kwh: Decimal | None,
    outlook: OutlookFetcher | None = None,
) -> DailyDigestMetrics:
    """Load everything needed to render the digest for `target_date`.

    Raises `DailyDigestDataNotFoundError` when there is no production
    recorded for the target date — sending a "0 kWh" message in that case
    would misrepresent a data gap as an actual zero-production day.
    """
    production = await _sum_energy(session, plant_id=plant_id, start=target_date, end=target_date)
    if production is None:
        raise DailyDigestDataNotFoundError(
            f"no daily_energy recorded for plant {plant_id} on {target_date.isoformat()}"
        )

    climate = await session.scalar(
        select(DailyClimateObservationRecord)
        .where(
            DailyClimateObservationRecord.plant_id == plant_id,
            DailyClimateObservationRecord.observation_date == target_date,
        )
        .limit(1)
    )
    irradiation = climate.irradiation_kwh_m2 if climate is not None else None
    if not is_nonnegative_finite(irradiation):
        irradiation = None
    cloud_cover = climate.cloud_cover_percent if climate is not None else None
    if cloud_cover is not None and (not is_nonnegative_finite(cloud_cover) or cloud_cover > 100):
        cloud_cover = None

    rendimento = None
    rendimento_median = None
    if irradiation is not None and irradiation > 0:
        rendimento = production / irradiation
        rendimento_median = await _rendimento_median(session, plant_id=plant_id, before=target_date)

    month_start = target_date.replace(day=1)
    month_total = await _sum_energy(session, plant_id=plant_id, start=month_start, end=target_date)
    month_days = target_date.day if month_total is not None else None

    latest_bill = await ConfirmedBillReadRepository(session).latest(plant_id=plant_id)
    credit_balance = latest_bill.bill.credit_balance_kwh if latest_bill is not None else None
    credit_reference_month = (
        latest_bill.bill.reference_month
        if latest_bill is not None and credit_balance is not None
        else None
    )
    plant_name = await session.scalar(select(Plant.name).where(Plant.id == plant_id))

    inverter_comparison = await gather_inverter_comparison(
        session, plant_id=plant_id, end_date=target_date
    )
    week_before = None
    if inverter_comparison.changed():
        week_before = await gather_inverter_comparison(
            session, plant_id=plant_id, end_date=target_date - timedelta(days=RECENT_DAYS)
        )

    maintenance_results = await list_maintenance(
        session,
        plant_id=plant_id,
        last_complete_day=target_date,
        occurred_on=target_date - timedelta(days=MAINTENANCE_AFTER_DAYS),
    )
    soiling = await assess_plant_soiling(
        session, plant_id=plant_id, last_complete_day=target_date
    )
    today_forecast = None
    if outlook is not None:
        # O resumo de um dia chega na manhã seguinte: a previsão é desse dia.
        arrival = target_date + timedelta(days=1)
        result = await forecast_for(
            session,
            plant_id=plant_id,
            day=arrival,
            today=arrival,
            last_complete_day=target_date,
            fetcher=outlook,
        )
        today_forecast = result.forecast

    return DailyDigestMetrics(
        plant_id=plant_id,
        target_date=target_date,
        production_kwh=production,
        expected_daily_production_kwh=expected_daily_production_kwh,
        irradiation_kwh_m2=irradiation,
        cloud_cover_percent=cloud_cover,
        rendimento=rendimento,
        rendimento_median=rendimento_median,
        month_total_kwh=month_total,
        month_days=month_days,
        credit_balance_kwh=credit_balance,
        plant_name=(plant_name or "").strip() or "Sua usina",
        credit_reference_month=credit_reference_month,
        inverter_comparison=inverter_comparison,
        inverter_comparison_week_before=week_before,
        maintenance_results=tuple(maintenance_results),
        soiling=soiling,
        today_forecast=today_forecast,
    )


async def _sum_energy(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> Decimal | None:
    total = await session.scalar(
        select(func.sum(DailyEnergy.energy_kwh))
        .join(Device, DailyEnergy.device_id == Device.id)
        .where(
            Device.plant_id == plant_id,
            DailyEnergy.production_date >= start,
            DailyEnergy.production_date <= end,
            *usable_energy_predicates(),
        )
    )
    return total


async def _rendimento_median(
    session: AsyncSession, *, plant_id: uuid.UUID, before: date
) -> Decimal | None:
    """Median historical production-per-irradiation over the lookback window.

    The target day itself is excluded so it is compared against a baseline
    it did not contribute to.
    """
    start = before - timedelta(days=RENDIMENTO_LOOKBACK_DAYS)
    end = before - timedelta(days=1)
    if end < start:
        return None

    energy_rows = (
        await session.execute(
            select(DailyEnergy.production_date, func.sum(DailyEnergy.energy_kwh))
            .join(Device, DailyEnergy.device_id == Device.id)
            .where(
                Device.plant_id == plant_id,
                DailyEnergy.production_date >= start,
                DailyEnergy.production_date <= end,
                *usable_energy_predicates(consolidated_only=True),
            )
            .group_by(DailyEnergy.production_date)
        )
    ).all()
    if not energy_rows:
        return None
    energy_by_day = {row[0]: row[1] for row in energy_rows}

    climate_rows = (
        await session.scalars(
            select(DailyClimateObservationRecord).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date >= start,
                DailyClimateObservationRecord.observation_date <= end,
            )
        )
    ).all()

    ratios: list[Decimal] = []
    for climate in climate_rows:
        production = energy_by_day.get(climate.observation_date)
        irradiation = climate.irradiation_kwh_m2
        if (
            production is None
            or not is_nonnegative_finite(production)
            or irradiation is None
            or not is_nonnegative_finite(irradiation)
            or irradiation <= 0
        ):
            continue
        ratios.append(production / irradiation)

    if not ratios:
        return None
    return median(ratios)


def render_daily_digest(metrics: DailyDigestMetrics) -> DailyDigestContent:
    """Render `metrics` no padrão de mensagens do Mplacas, sem I/O.

    Forma (ver `mplacas.messaging.format`): título com o número do dia,
    usina e data, fatos em frases curtas, próximo passo só quando a produção
    ficou abaixo do normal sem o tempo explicar.
    """
    percent: Decimal | None = None
    expected = metrics.expected_daily_production_kwh
    if expected is not None and expected > 0:
        percent = metrics.production_kwh / expected * Decimal(100)

    rendimento_label = (
        _rendimento_label(metrics.rendimento, metrics.rendimento_median)
        if metrics.rendimento is not None
        else None
    )
    below_expected = percent is not None and percent < _BELOW_EXPECTED_PERCENT
    # Atenção só quando o desempenho caiu E a produção ficou abaixo do
    # esperado: um dia de pouco sol com desempenho normal é tempo, não defeito.
    attention = below_expected and rendimento_label == "abaixo do normal"
    weather_explains = below_expected and rendimento_label in (
        "dentro do normal",
        "acima do normal",
    )

    inverter_lines, new_inverter_drops = _inverter_lines(
        metrics.inverter_comparison, metrics.inverter_comparison_week_before
    )

    production = format_kwh(metrics.production_kwh)
    if attention or new_inverter_drops:
        tone = Tone.ATENCAO
        title = (
            f"Ontem: {production}, abaixo do esperado"
            if attention
            else f"Ontem: {production} gerados"
        )
    else:
        tone = Tone.RESUMO
        title = f"Ontem: {production} gerados"
    context = f"{metrics.plant_name} · {format_weekday_date(metrics.target_date)}"

    facts: list[str] = []
    if percent is not None and expected is not None:
        facts.append(f"{format_percent(percent)} do esperado para o dia ({format_kwh(expected)}).")

    climate_label = _climate_label(metrics.cloud_cover_percent)
    if weather_explains:
        sky = f"{climate_label.capitalize()}: " if climate_label else ""
        facts.append(f"{sky}pouco sol explica a diferença.")
    elif attention:
        if climate_label:
            facts.append(f"{climate_label.capitalize()}, mas o tempo não explica a queda.")
        else:
            facts.append("O tempo não explica a queda.")
    elif climate_label:
        facts.append(f"Tempo: {climate_label}.")

    if rendimento_label is not None:
        facts.append(f"Aproveitamento do sol: {rendimento_label}.")

    facts.extend(inverter_lines)

    totals: list[str] = []
    if metrics.month_total_kwh is not None and metrics.month_days is not None:
        month = month_name(metrics.target_date.month).capitalize()
        days = "1 dia" if metrics.month_days == 1 else f"{metrics.month_days} dias"
        totals.append(f"{month} até agora: {format_kwh(metrics.month_total_kwh, 0)} em {days}.")
    if metrics.credit_balance_kwh is not None:
        line = f"Créditos acumulados: {format_kwh(metrics.credit_balance_kwh, 0)}"
        if metrics.credit_reference_month:
            line += f" (conta de {format_reference_month(metrics.credit_reference_month)})"
        totals.append(line + ".")

    maintenance = tuple(
        f"{entry_heading(entry)}: {effect_sentence(entry.effect)}"
        for entry in metrics.maintenance_results
    )
    soiling_line = soiling_digest_line(metrics.soiling) if metrics.soiling is not None else None
    soiling = (soiling_line,) if soiling_line else ()
    forecast = (
        (forecast_digest_line(metrics.today_forecast),)
        if metrics.today_forecast is not None
        else ()
    )
    extra_blocks = tuple(
        block for block in (maintenance, soiling, forecast, tuple(totals)) if block
    )

    notification = Notification(
        tone=tone,
        title=title,
        context=context,
        facts=tuple(facts),
        extra_blocks=extra_blocks,
        next_step=_next_step(attention=attention, new_inverter_drops=new_inverter_drops),
        button_label="Abrir painel",
        button_url=DASHBOARD_URL,
    )
    reply_markup = notification.reply_markup()
    assert reply_markup is not None
    return DailyDigestContent(text=notification.render(), reply_markup=reply_markup)


async def send_daily_digest(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    target_date: date,
    expected_daily_production_kwh: Decimal | None,
    provider: TelegramAlertProvider,
    outlook: OutlookFetcher | None = None,
) -> bool:
    """Build and send the daily digest. Returns False (no-op) when there is no data yet."""
    try:
        metrics = await gather_daily_digest_metrics(
            session,
            plant_id=plant_id,
            target_date=target_date,
            expected_daily_production_kwh=expected_daily_production_kwh,
            outlook=outlook,
        )
    except DailyDigestDataNotFoundError:
        logger.info(
            "daily_digest_no_data",
            extra={"plant_id": str(plant_id), "target_date": target_date.isoformat()},
        )
        return False

    content = render_daily_digest(metrics)
    await provider.send_message(
        content.text,
        parse_mode="HTML",
        reply_markup=content.reply_markup,
    )
    logger.info(
        "daily_digest_sent",
        extra={"plant_id": str(plant_id), "target_date": target_date.isoformat()},
    )
    return True


def _next_step(*, attention: bool, new_inverter_drops: tuple[DeviceComparison, ...]) -> str | None:
    steps: list[str] = []
    if attention:
        steps.append(
            "Se a queda se repetir hoje, confira no painel se o inversor está ligado e conectado."
        )
    if new_inverter_drops:
        serials = " e ".join(item.serial_number for item in new_inverter_drops)
        steps.append(
            f"Vale olhar o inversor {serials} ou falar com a instaladora: ele passou a "
            "gerar menos em relação ao outro, e o tempo não explica."
        )
    return " ".join(steps) or None


def _inverter_lines(
    comparison: InverterComparison | None, week_before: InverterComparison | None
) -> tuple[list[str], tuple[DeviceComparison, ...]]:
    """Uma frase por inversor comparado (ADR-106) e os que pioraram agora.

    Uma piora só pede atenção na primeira semana: se a comparação de uma
    semana antes já mostrava a mesma piora, o resumo só informa.
    """
    if comparison is None or not comparison.available:
        return [], ()
    reference = comparison.reference_serial_number
    already_worse = {
        item.device_id
        for item in (week_before.comparisons if week_before is not None else ())
        if item.change_status == CHANGE_WORSENED
    }
    lines: list[str] = []
    new_drops: list[DeviceComparison] = []
    days = comparison.recent_days
    for item in comparison.comparisons:
        if item.recent_ratio_percent is None or item.usual_ratio_percent is None:
            continue
        recent = format_percent(item.recent_ratio_percent)
        usual = format_percent(item.usual_ratio_percent)
        if item.change_status == CHANGE_WORSENED:
            if item.device_id in already_worse:
                lines.append(
                    f"Inversores: o {item.serial_number} segue em {recent} do {reference} "
                    f"nos últimos {days} dias; antes da queda fazia {usual} em dias de sol "
                    "parecido."
                )
            else:
                new_drops.append(item)
                lines.append(
                    f"Inversores: o {item.serial_number} caiu para {recent} do {reference} "
                    f"nos últimos {days} dias; em dias de sol parecido fazia {usual}."
                )
        elif item.change_status == CHANGE_IMPROVED:
            lines.append(
                f"Inversores: o {item.serial_number} subiu para {recent} do {reference} "
                f"nos últimos {days} dias; em dias de sol parecido fazia {usual}."
            )
        elif item.change_status == CHANGE_STABLE:
            lines.append(
                f"Inversores: o {item.serial_number} gerou {recent} do {reference} "
                f"nos últimos {days} dias (normal em dias de sol parecido: {usual})."
            )
    return lines, tuple(new_drops)


def _climate_label(cloud_cover_percent: Decimal | None) -> str | None:
    if cloud_cover_percent is None:
        return None
    if cloud_cover_percent <= 20:
        return "dia claro"
    if cloud_cover_percent <= 60:
        return "parcialmente nublado"
    return "dia nublado"


def _rendimento_label(rendimento: Decimal, rendimento_median: Decimal | None) -> str | None:
    if rendimento_median is None or rendimento_median <= 0:
        return None
    relative = rendimento / rendimento_median
    if relative >= Decimal("1.05"):
        return "acima do normal"
    if relative <= Decimal("0.95"):
        return "abaixo do normal"
    return "dentro do normal"
