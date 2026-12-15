"""Database-backed operations behind the Telegram webhook.

``telegram.service`` validates the raw update (no I/O). This module owns what
needs the database: resolving which organization owns a chat, which user may
talk to the bot for it, the ``/usinas`` and ``/usina <nome>`` commands, and
registering a parsed bill as pending review. The router keeps the HTTP
concerns: webhook secret, settings, session/tenant context, the Telegram
client, PDF extraction and status codes.

Every query is scoped by ``organization_id`` in the ``WHERE`` clause, on top
of the RLS context the caller applies to the session.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.models import UtilityBill
from mplacas.billing.repository import UtilityBillRepository
from mplacas.core.plant_time import plant_local_today
from mplacas.core.tenancy import _infer_single_plant_for_organization_in_session
from mplacas.dayahead.messages import COMMANDS_HELP as DAYAHEAD_COMMANDS_HELP
from mplacas.dayahead.messages import month_message, today_message, tomorrow_message
from mplacas.dayahead.service import (
    LiveReader,
    OutlookFetcher,
    forecast_for,
    month_projection,
)
from mplacas.db.models import Plant
from mplacas.maintenance.messages import COMMANDS_HELP as MAINTENANCE_COMMANDS_HELP
from mplacas.maintenance.messages import list_message, recorded_message
from mplacas.maintenance.service import (
    KIND_CLEANING,
    KIND_LABELS,
    KIND_OTHER,
    KIND_TECHNICIAN_VISIT,
    SOURCE_TELEGRAM,
    InvalidMaintenanceDateError,
    delete_latest_maintenance,
    list_maintenance,
    record_maintenance,
    split_date_and_note,
)
from mplacas.messaging.format import format_date, format_reference_month
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.pvgis.messages import COMMAND_HELP as PVGIS_COMMAND_HELP
from mplacas.pvgis.messages import comparison_message as pvgis_comparison_message
from mplacas.pvgis.messages import unavailable_message as pvgis_unavailable_message
from mplacas.pvgis.service import (
    PvgisFetcher,
    month_expectation,
    plant_system,
    pvgis_comparison,
)
from mplacas.recap.messages import (
    RECORDS_COMMAND_HELP,
    WEEK_COMMAND_HELP,
    no_data_message,
    records_message,
    weekly_message,
)
from mplacas.recap.service import build_records, build_weekly_recap, last_closed_week_end
from mplacas.soiling.messages import COMMAND_HELP as SOILING_COMMAND_HELP
from mplacas.soiling.messages import status_message as soiling_status_message
from mplacas.soiling.service import assess_plant_soiling

_COMMAND_LIST = (
    "/usinas — lista as usinas da sua conta\n"
    "/usina nome — escolhe a usina das próximas faturas\n"
    f"{DAYAHEAD_COMMANDS_HELP}\n"
    f"{SOILING_COMMAND_HELP}\n"
    f"{PVGIS_COMMAND_HELP}\n"
    f"{WEEK_COMMAND_HELP}\n"
    f"{RECORDS_COMMAND_HELP}\n"
    f"{MAINTENANCE_COMMANDS_HELP}\n"
    "\n"
    "Para lançar uma fatura, envie o PDF aqui."
)

_MAINTENANCE_KINDS = {
    "/limpeza": KIND_CLEANING,
    "/visita": KIND_TECHNICIAN_VISIT,
    "/manutencao": KIND_OTHER,
    "/manutenção": KIND_OTHER,
}
_MAINTENANCE_LIST_COMMANDS = ("/manutencoes", "/manutenções")
_PLANT_NOT_CHOSEN_MESSAGE = (
    "Não sei de qual usina é essa manutenção. Envie /usina e o nome da usina, "
    "e depois mande o comando de novo."
)

COMMAND_HELP_MESSAGE = f"Não reconheci esse comando.\n\n{_COMMAND_LIST}"

WELCOME_MESSAGE = (
    "Olá! Por aqui chegam o resumo diário e os avisos da sua usina.\n\n"
    f"{_COMMAND_LIST}"
)

BILL_NOT_READ_MESSAGE = (
    "Não consegui ler esta fatura.\n\n"
    "Envie o PDF original baixado do site ou do app da distribuidora, sem foto "
    "nem print. Se continuar sem funcionar, fale com o suporte do Mplacas."
)

TEXT_NOT_UNDERSTOOD_MESSAGE = (
    "Não entendi esta mensagem.\n\n"
    "Para lançar uma fatura, envie o PDF aqui. Para ver os comandos, envie /ajuda."
)


class UnlinkedTelegramChatError(LookupError):
    """No organization links this Telegram ``chat_id``."""


@dataclass(frozen=True, slots=True)
class PendingBillReceipt:
    reference_month: str
    plant_name: str


def pending_bill_message(reference_month: str, plant_name: str) -> str:
    return (
        f"📄 Fatura de {format_reference_month(reference_month)} recebida\n"
        f"Usina: {plant_name}\n\n"
        "Ela passa por uma conferência antes de entrar nos números do painel.\n\n"
        "Usina errada? Envie /usina e o nome da usina certa, e mande a fatura de novo."
    )


def format_plant_list_message(
    plants: list[tuple[uuid.UUID, str]], default_plant_id: uuid.UUID | None
) -> str:
    if not plants:
        return "Sua conta ainda não tem nenhuma usina cadastrada."
    lines = ["Usinas da sua conta:"]
    for plant_id, name in plants:
        suffix = " (ativa)" if plant_id == default_plant_id else ""
        lines.append(f"• {name}{suffix}")
    lines.append("")
    lines.append(f"Para trocar, envie /usina e o nome. Exemplo: /usina {plants[-1][1]}")
    return "\n".join(lines)


class TelegramBotService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        outlook: OutlookFetcher | None = None,
        live_reader: LiveReader | None = None,
        pvgis: PvgisFetcher | None = None,
    ) -> None:
        self._session = session
        # Previsão do tempo e leitura ao vivo da NEPViewer (ADR-109). Sem elas,
        # /hoje, /amanha e /mes respondem que a previsão não está disponível.
        self._outlook = outlook
        self._live_reader = live_reader
        # Segunda opinião do PVGIS (ADR-110): /pvgis e a linha do /mes.
        self._pvgis = pvgis

    async def resolve_organization(self, chat_id: int) -> uuid.UUID:
        """Resolve the organization that owns a given Telegram ``chat_id``.

        Each organization links exactly one Telegram chat via
        ``OrganizationRecord.telegram_chat_id`` (see ADR/PR-6 of the
        multi-tenancy plan). Messages from an unrecognized chat are rejected
        outright — there is no global fallback plant/organization anymore.
        """
        organization_id = (
            await self._session.execute(
                select(OrganizationRecord.id).where(
                    OrganizationRecord.telegram_chat_id == chat_id
                )
            )
        ).scalar_one_or_none()
        if organization_id is None:
            raise UnlinkedTelegramChatError(chat_id)
        return organization_id

    async def allowed_user_id(self, organization_id: uuid.UUID) -> int | None:
        """Fetch the organization's own ``telegram_allowed_user_id``.

        Returns ``None`` if the organization hasn't configured one yet — the
        caller must fail closed in that case (see ``telegram_webhook``'s
        comment on why the process-wide ``MPLACAS_TELEGRAM_ALLOWED_USER_ID``
        setting is never used as a runtime fallback).
        """
        return (
            await self._session.execute(
                select(OrganizationRecord.telegram_allowed_user_id).where(
                    OrganizationRecord.id == organization_id
                )
            )
        ).scalar_one_or_none()

    async def resolve_bill_plant(self, organization_id: uuid.UUID) -> uuid.UUID:
        """Infer the single plant a bill from this organization belongs to.

        Reuses ``core.tenancy``'s organization-scoped plant inference (same
        409 semantics as ``resolve_admin_plant`` when the organization has
        zero or more than one plant and no default), against this service's
        session — no second connection per webhook request.
        """
        return await _infer_single_plant_for_organization_in_session(
            self._session, organization_id
        )

    async def register_pending_bill(
        self,
        organization_id: uuid.UUID,
        bill: UtilityBill,
        *,
        source_text: str,
    ) -> PendingBillReceipt:
        """Persist a parsed bill as pending human review (no commit)."""
        plant_id = await self.resolve_bill_plant(organization_id)
        plant_name = await self._plant_name(plant_id)
        record = await UtilityBillRepository(self._session).create_pending(
            bill,
            plant_id=plant_id,
            source_text=source_text,
        )
        return PendingBillReceipt(
            reference_month=record.reference_month, plant_name=plant_name
        )

    async def handle_command(self, organization_id: uuid.UUID, command_text: str) -> str:
        """Dispatch a Telegram command (``/usinas``, ``/usina <nome>``, ...).

        Unknown commands return help text rather than raising — the webhook
        keeps responding 202 regardless of whether the command was recognized
        (see ADR-069 § E.5).
        """
        parts = command_text.strip().split(maxsplit=1)
        command = parts[0].lower() if parts else ""
        argument = parts[1].strip() if len(parts) > 1 else ""

        if command in ("/start", "/ajuda", "/help"):
            return WELCOME_MESSAGE

        if command in ("/usinas", "/usina") and not argument:
            plants = await self._list_plants(organization_id)
            default_plant_id = await self._default_plant_id(organization_id)
            return format_plant_list_message(plants, default_plant_id)

        if command == "/usina":
            return await self._switch_default_plant(organization_id, argument)

        if command in _MAINTENANCE_KINDS:
            return await self._record_maintenance(
                organization_id, _MAINTENANCE_KINDS[command], argument
            )

        if command in _MAINTENANCE_LIST_COMMANDS:
            return await self._list_maintenance(organization_id)

        if command == "/desfazer":
            return await self._undo_maintenance(organization_id)

        if command == "/sujeira":
            return await self._soiling(organization_id)

        if command == "/pvgis":
            return await self._pvgis_comparison(organization_id)
        if command in ("/semana", "/recordes"):
            return await self._recap(organization_id, command)
        if command in ("/hoje", "/amanha", "/amanhã", "/mes", "/mês"):
            return await self._dayahead(organization_id, command)

        return COMMAND_HELP_MESSAGE

    async def _maintenance_plant(self, organization_id: uuid.UUID) -> tuple[uuid.UUID, date] | None:
        """A usina ativa e o dia de hoje no fuso dela; ``None`` se não há uma só."""
        try:
            plant_id = await self.resolve_bill_plant(organization_id)
        except HTTPException:
            return None
        plant = await self._session.get(Plant, plant_id)
        today = plant_local_today(plant.timezone if plant is not None else None)
        return plant_id, today

    async def _record_maintenance(
        self, organization_id: uuid.UUID, kind: str, argument: str
    ) -> str:
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return _PLANT_NOT_CHOSEN_MESSAGE
        plant_id, today = resolved
        try:
            occurred_on, note = split_date_and_note(argument, today=today)
        except InvalidMaintenanceDateError:
            return (
                "Não entendi a data. Use dia/mês, como 10/12, ou dia/mês/ano, como "
                "10/12/2025. A data não pode ser depois de hoje."
            )
        event = await record_maintenance(
            self._session,
            plant_id=plant_id,
            occurred_on=occurred_on,
            kind=kind,
            note=note,
            source=SOURCE_TELEGRAM,
        )
        entries = await list_maintenance(
            self._session,
            plant_id=plant_id,
            last_complete_day=today - timedelta(days=1),
            occurred_on=occurred_on,
        )
        entry = next((item for item in entries if item.id == event.id), None)
        if entry is None:  # pragma: no cover - acabou de ser gravada na mesma sessão
            return f"{KIND_LABELS[kind]} de {format_date(occurred_on)} registrada."
        return recorded_message(entry)

    async def _list_maintenance(self, organization_id: uuid.UUID) -> str:
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return _PLANT_NOT_CHOSEN_MESSAGE
        plant_id, today = resolved
        entries = await list_maintenance(
            self._session,
            plant_id=plant_id,
            last_complete_day=today - timedelta(days=1),
            limit=5,
        )
        return list_message(entries)

    async def _undo_maintenance(self, organization_id: uuid.UUID) -> str:
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return _PLANT_NOT_CHOSEN_MESSAGE
        plant_id, _today = resolved
        removed = await delete_latest_maintenance(self._session, plant_id=plant_id)
        if removed is None:
            return "Não há manutenção registrada para apagar."
        label = KIND_LABELS.get(removed.kind, "Manutenção").lower()
        return f"Apaguei a {label} de {format_date(removed.occurred_on)}."

    async def _soiling(self, organization_id: uuid.UUID) -> str:
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return (
                "Não sei de qual usina você quer saber. Envie /usina e o nome da usina, "
                "e depois mande /sujeira de novo."
            )
        plant_id, today = resolved
        status = await assess_plant_soiling(
            self._session,
            plant_id=plant_id,
            last_complete_day=today - timedelta(days=1),
            today=today,
        )
        return soiling_status_message(status)

    async def _pvgis_comparison(self, organization_id: uuid.UUID) -> str:
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return (
                "Não sei de qual usina você quer saber. Envie /usina e o nome da usina, "
                "e depois mande /pvgis de novo."
            )
        plant_id, today = resolved
        comparison, status = await pvgis_comparison(
            self._session, plant_id=plant_id, today=today, fetcher=self._pvgis
        )
        plant = await self._session.get(Plant, plant_id)
        system = plant_system(plant) if plant is not None else None
        if comparison is None or system is None:
            return pvgis_unavailable_message(status)
        return pvgis_comparison_message(comparison, system, current_month=today.month)

    async def _recap(self, organization_id: uuid.UUID, command: str) -> str:
        """Resumo da última semana fechada ou os recordes da usina (ADR-111)."""
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return (
                "Não sei de qual usina você quer saber. Envie /usina e o nome da usina, "
                f"e depois mande {command} de novo."
            )
        plant_id, today = resolved
        if command == "/recordes":
            records = await build_records(
                self._session, plant_id=plant_id, end=today - timedelta(days=1)
            )
            return records_message(records)
        recap = await build_weekly_recap(
            self._session, plant_id=plant_id, week_end=last_closed_week_end(today)
        )
        return weekly_message(recap) if recap is not None else no_data_message()

    async def _dayahead(self, organization_id: uuid.UUID, command: str) -> str:
        resolved = await self._maintenance_plant(organization_id)
        if resolved is None:
            return (
                "Não sei de qual usina você quer saber. Envie /usina e o nome da usina, "
                f"e depois mande {command} de novo."
            )
        plant_id, today = resolved
        yesterday = today - timedelta(days=1)
        if command in ("/mes", "/mês"):
            projection, status = await month_projection(
                self._session, plant_id=plant_id, today=today, fetcher=self._outlook
            )
            expected = await month_expectation(
                self._session, plant_id=plant_id, month=today.month, fetcher=self._pvgis
            )
            return month_message(today, projection, status, pvgis_expected_kwh=expected)
        day = today if command == "/hoje" else today + timedelta(days=1)
        outlook = await forecast_for(
            self._session,
            plant_id=plant_id,
            day=day,
            today=today,
            last_complete_day=yesterday,
            fetcher=self._outlook,
        )
        if command != "/hoje":
            return tomorrow_message(day, outlook)
        live = (
            await self._live_reader(self._session, plant_id)
            if self._live_reader is not None
            else None
        )
        return today_message(today, live, outlook)

    async def find_plants_by_name(
        self, organization_id: uuid.UUID, name: str
    ) -> list[tuple[uuid.UUID, str]]:
        """Resolve ``name`` against the organization's plants.

        Case-insensitive exact match takes precedence over a case-insensitive
        prefix match (``ILIKE`` anchored at the start). Returns the exact
        match alone when exactly one exists; otherwise returns every prefix
        candidate (zero, one, or many), leaving ambiguity/absence handling to
        the caller.
        """
        clean_name = name.strip()

        exact_result = await self._session.execute(
            select(Plant.id, Plant.name).where(
                Plant.organization_id == organization_id,
                func.lower(Plant.name) == clean_name.lower(),
            )
        )
        exact = [(row[0], row[1]) for row in exact_result]
        if len(exact) == 1:
            return exact

        escaped = clean_name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        prefix_result = await self._session.execute(
            select(Plant.id, Plant.name)
            .where(
                Plant.organization_id == organization_id,
                Plant.name.ilike(f"{escaped}%", escape="\\"),
            )
            .order_by(Plant.name, Plant.id)
        )
        return [(row[0], row[1]) for row in prefix_result]

    async def _switch_default_plant(self, organization_id: uuid.UUID, name: str) -> str:
        candidates = await self.find_plants_by_name(organization_id, name)
        if not candidates:
            return "Não encontrei essa usina. Envie /usinas para ver a lista."
        if len(candidates) > 1:
            names = ", ".join(candidate_name for _, candidate_name in candidates)
            return (
                "Encontrei mais de uma usina com esse nome: "
                f"{names}. Envie /usina com o nome completo para escolher."
            )
        plant_id, plant_name = candidates[0]
        organization = await self._session.get(OrganizationRecord, organization_id)
        if organization is not None:
            organization.default_plant_id = plant_id
            await self._session.flush()
        return f"Usina ativa agora: {plant_name}. As próximas faturas serão lançadas nela."

    async def _list_plants(self, organization_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
        result = await self._session.execute(
            select(Plant.id, Plant.name)
            .where(Plant.organization_id == organization_id)
            .order_by(Plant.name, Plant.id)
        )
        return [(row[0], row[1]) for row in result]

    async def _default_plant_id(self, organization_id: uuid.UUID) -> uuid.UUID | None:
        return (
            await self._session.execute(
                select(OrganizationRecord.default_plant_id).where(
                    OrganizationRecord.id == organization_id
                )
            )
        ).scalar_one_or_none()

    async def _plant_name(self, plant_id: uuid.UUID) -> str:
        """Fetch a plant's ``name`` for use in human-facing messages.

        Falls back to a generic label rather than raising if the row somehow
        vanished between resolution and this lookup — the bill is written
        against ``plant_id`` regardless, so the confirmation must not fail.
        """
        name = (
            await self._session.execute(select(Plant.name).where(Plant.id == plant_id))
        ).scalar_one_or_none()
        return name or "usina"
