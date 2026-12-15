from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord
from mplacas.reports.daily_digest import (
    DailyDigestDataNotFoundError,
    DailyDigestMetrics,
    gather_daily_digest_metrics,
    render_daily_digest,
    send_daily_digest,
)


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _set_fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db_session:
        yield db_session
    await engine.dispose()


async def _ensure_default_organization(session: AsyncSession) -> uuid.UUID:
    record = await session.get(OrganizationRecord, DEFAULT_ORGANIZATION_ID)
    if record is None:
        record = OrganizationRecord(
            id=DEFAULT_ORGANIZATION_ID, name="Default", slug="default", active=True
        )
        session.add(record)
        await session.flush()
    return record.id


async def _make_plant(session: AsyncSession) -> uuid.UUID:
    organization_id = await _ensure_default_organization(session)
    plant = Plant(name="Test Plant", organization_id=organization_id)
    session.add(plant)
    await session.flush()
    return plant.id


async def _make_device(session: AsyncSession, plant_id: uuid.UUID) -> uuid.UUID:
    device = Device(plant_id=plant_id, serial_number="SN001")
    session.add(device)
    await session.flush()
    return device.id


async def _add_energy(
    session: AsyncSession, device_id: uuid.UUID, production_date: date, energy_kwh: str
) -> None:
    session.add(
        DailyEnergy(
            device_id=device_id,
            production_date=production_date,
            energy_kwh=Decimal(energy_kwh),
            status=DataStatus.CONSOLIDATED,
        )
    )
    await session.flush()


async def _add_climate(
    session: AsyncSession,
    plant_id: uuid.UUID,
    observation_date: date,
    irradiation_kwh_m2: str | None,
    cloud_cover_percent: str | None = None,
) -> None:
    session.add(
        DailyClimateObservationRecord(
            plant_id=plant_id,
            observation_date=observation_date,
            irradiation_kwh_m2=(
                Decimal(irradiation_kwh_m2) if irradiation_kwh_m2 is not None else None
            ),
            cloud_cover_percent=(
                Decimal(cloud_cover_percent) if cloud_cover_percent is not None else None
            ),
            precipitation_mm=Decimal("0"),
            source="OPEN_METEO",
        )
    )
    await session.flush()


async def _add_confirmed_bill(
    session: AsyncSession, plant_id: uuid.UUID, credit_balance_kwh: str
) -> None:
    session.add(
        UtilityBillRecord(
            plant_id=plant_id,
            distributor="Enel",
            reference_month="2026-07",
            cycle_start=date(2026, 6, 15),
            cycle_end=date(2026, 7, 15),
            billed_days=30,
            imported_kwh=Decimal("100"),
            injected_kwh=Decimal("200"),
            compensated_kwh=Decimal("100"),
            credit_balance_kwh=Decimal(credit_balance_kwh),
            total_amount_brl=Decimal("50.00"),
            public_lighting_brl=Decimal("0"),
            status=BillStatus.CONFIRMED,
            source_hash=f"hash-{credit_balance_kwh}",
        )
    )
    await session.flush()


class RecordingProvider:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def send_message(self, text, *, parse_mode=None, reply_markup=None) -> None:
        self.calls.append({"text": text, "parse_mode": parse_mode, "reply_markup": reply_markup})


async def test_gather_metrics_raises_when_no_production(session: AsyncSession) -> None:
    plant_id = await _make_plant(session)
    await _make_device(session, plant_id)

    with pytest.raises(DailyDigestDataNotFoundError):
        await gather_daily_digest_metrics(
            session,
            plant_id=plant_id,
            target_date=date(2026, 7, 31),
            expected_daily_production_kwh=Decimal("18.7"),
        )


async def test_send_daily_digest_is_a_noop_without_production_data(
    session: AsyncSession,
) -> None:
    plant_id = await _make_plant(session)
    await _make_device(session, plant_id)
    provider = RecordingProvider()

    sent = await send_daily_digest(
        session,
        plant_id=plant_id,
        target_date=date(2026, 7, 31),
        expected_daily_production_kwh=Decimal("18.7"),
        provider=provider,
    )

    assert sent is False
    assert provider.calls == []


async def test_gather_metrics_full_scenario(session: AsyncSession) -> None:
    plant_id = await _make_plant(session)
    device_id = await _make_device(session, plant_id)
    target = date(2026, 7, 31)

    # Baseline history to establish a rendimento median (~4.0).
    for day in range(1, 31):
        history_date = date(2026, 7, day)
        await _add_energy(session, device_id, history_date, "20.0")
        await _add_climate(session, plant_id, history_date, "5.0", "10")

    await _add_energy(session, device_id, target, "21.5")
    await _add_climate(session, plant_id, target, "5.24", "10")
    await _add_confirmed_bill(session, plant_id, "8")

    metrics = await gather_daily_digest_metrics(
        session,
        plant_id=plant_id,
        target_date=target,
        expected_daily_production_kwh=Decimal("18.7"),
    )

    assert metrics.production_kwh == Decimal("21.5")
    assert metrics.irradiation_kwh_m2 == Decimal("5.24")
    assert metrics.rendimento is not None
    assert metrics.rendimento_median == Decimal("4.0")
    assert metrics.month_total_kwh == Decimal("621.5")
    assert metrics.month_days == 31
    assert metrics.credit_balance_kwh == Decimal("8")


def _metrics(**overrides) -> DailyDigestMetrics:
    values: dict = dict(
        plant_id=uuid.uuid4(),
        target_date=date(2026, 7, 31),
        production_kwh=Decimal("21.5"),
        expected_daily_production_kwh=Decimal("18.7"),
        irradiation_kwh_m2=Decimal("5.24"),
        cloud_cover_percent=Decimal("10"),
        rendimento=Decimal("4.10"),
        rendimento_median=Decimal("3.9"),
        month_total_kwh=Decimal("577"),
        month_days=31,
        credit_balance_kwh=Decimal("8"),
        plant_name="Usina Teste",
        credit_reference_month="2026-07",
    )
    values.update(overrides)
    return DailyDigestMetrics(**values)


def test_render_good_day_matches_the_message_standard() -> None:
    content = render_daily_digest(_metrics())

    assert content.text == (
        "☀️ <b>Ontem: 21,5 kWh gerados</b>\n"
        "Usina Teste · sexta, 31/07/2026\n"
        "\n"
        "115% do esperado para o dia (18,7 kWh).\n"
        "Tempo: dia claro.\n"
        "Aproveitamento do sol: acima do normal.\n"
        "\n"
        "Julho até agora: 577 kWh em 31 dias.\n"
        "Créditos acumulados: 8 kWh (conta de julho/2026)."
    )
    assert content.reply_markup == {
        "inline_keyboard": [
            [{"text": "Abrir painel", "url": "https://mplacas-frontend.pages.dev/dashboard"}]
        ]
    }


def test_render_cloudy_day_says_the_weather_explains_the_drop() -> None:
    # Dados reais de 12/12/2026 da usina do Weliton: 15,9 kWh, céu 99% coberto,
    # esperado 17,3 kWh (4,68 kWp x 7,407 x 0,4985) e aproveitamento normal.
    content = render_daily_digest(
        _metrics(
            target_date=date(2026, 12, 12),
            production_kwh=Decimal("15.9"),
            expected_daily_production_kwh=Decimal("17.280"),
            irradiation_kwh_m2=Decimal("4.392"),
            cloud_cover_percent=Decimal("99"),
            rendimento=Decimal("15.9") / Decimal("4.392"),
            rendimento_median=Decimal("3.50"),
            month_total_kwh=Decimal("203.7"),
            month_days=12,
            credit_balance_kwh=Decimal("84"),
            plant_name="Usina Weliton",
            credit_reference_month="2026-11",
        )
    )

    assert content.text == (
        "☀️ <b>Ontem: 15,9 kWh gerados</b>\n"
        "Usina Weliton · sábado, 12/12/2026\n"
        "\n"
        "92% do esperado para o dia (17,3 kWh).\n"
        "Dia nublado: pouco sol explica a diferença.\n"
        "Aproveitamento do sol: dentro do normal.\n"
        "\n"
        "Dezembro até agora: 204 kWh em 12 dias.\n"
        "Créditos acumulados: 84 kWh (conta de novembro/2026)."
    )
    assert "Próximo passo" not in content.text


def test_render_unexplained_drop_is_attention_with_next_step() -> None:
    content = render_daily_digest(
        _metrics(
            production_kwh=Decimal("12.0"),
            cloud_cover_percent=Decimal("10"),
            rendimento=Decimal("2.3"),
            rendimento_median=Decimal("4.0"),
        )
    )

    assert content.text == (
        "🟡 <b>Ontem: 12,0 kWh, abaixo do esperado</b>\n"
        "Usina Teste · sexta, 31/07/2026\n"
        "\n"
        "64% do esperado para o dia (18,7 kWh).\n"
        "Dia claro, mas o tempo não explica a queda.\n"
        "Aproveitamento do sol: abaixo do normal.\n"
        "\n"
        "Julho até agora: 577 kWh em 31 dias.\n"
        "Créditos acumulados: 8 kWh (conta de julho/2026).\n"
        "\n"
        "<b>Próximo passo:</b> Se a queda se repetir hoje, confira no painel se o "
        "inversor está ligado e conectado."
    )


def test_render_omits_comparison_when_expected_production_is_unavailable() -> None:
    content = render_daily_digest(_metrics(expected_daily_production_kwh=None))

    assert "do esperado" not in content.text
    assert content.text.startswith("☀️ <b>Ontem: 21,5 kWh gerados</b>")


async def test_render_omits_sun_and_rendimento_when_irradiation_missing() -> None:
    content = render_daily_digest(
        _metrics(
            irradiation_kwh_m2=None,
            cloud_cover_percent=None,
            rendimento=None,
            rendimento_median=None,
        )
    )

    assert "Tempo" not in content.text
    assert "Aproveitamento" not in content.text
    assert "<b>Ontem: 21,5 kWh gerados</b>" in content.text
    assert "Julho até agora: 577 kWh em 31 dias." in content.text


async def test_render_omits_month_and_credit_lines_when_absent() -> None:
    content = render_daily_digest(
        _metrics(month_total_kwh=None, month_days=None, credit_balance_kwh=None)
    )

    assert "até agora" not in content.text
    assert "Créditos" not in content.text


def test_render_escapes_html_special_characters_in_dynamic_text() -> None:
    dangerous = "<script>alert(1)</script> & <b>bold</b>"
    with (
        patch("mplacas.reports.daily_digest._climate_label", return_value=dangerous),
        patch("mplacas.reports.daily_digest._rendimento_label", return_value=dangerous),
    ):
        content = render_daily_digest(_metrics(plant_name=dangerous))

    assert "<script>" not in content.text
    assert "<b>bold</b>" not in content.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;bold&lt;/b&gt;" in content.text


async def test_send_daily_digest_delivers_html_message_with_url_button(
    session: AsyncSession,
) -> None:
    plant_id = await _make_plant(session)
    device_id = await _make_device(session, plant_id)
    target = date(2026, 7, 31)
    await _add_energy(session, device_id, target, "21.5")
    provider = RecordingProvider()

    sent = await send_daily_digest(
        session,
        plant_id=plant_id,
        target_date=target,
        expected_daily_production_kwh=Decimal("18.7"),
        provider=provider,
    )

    assert sent is True
    assert len(provider.calls) == 1
    call = provider.calls[0]
    assert call["parse_mode"] == "HTML"
    assert call["reply_markup"]["inline_keyboard"][0][0]["url"] == (
        "https://mplacas-frontend.pages.dev/dashboard"
    )
    assert "<b>Ontem: 21,5 kWh gerados</b>" in call["text"]
    assert "Test Plant · sexta, 31/07/2026" in call["text"]


# --- Comparação entre inversores (ADR-106) -------------------------------------

_STRONG_ID = uuid.UUID("00000000-0000-0000-0000-00000000000a")
_WEAK_ID = uuid.UUID("00000000-0000-0000-0000-00000000000b")


def _comparison(status: str, recent: str, usual: str):
    from mplacas.devices.comparison import DeviceComparison, InverterComparison

    return InverterComparison(
        end_date=date(2026, 7, 31),
        unavailable_reason=None,
        reference_device_id=_STRONG_ID,
        reference_serial_number="86c41950",
        comparisons=(
            DeviceComparison(
                device_id=_WEAK_ID,
                serial_number="86c41d70",
                recent_ratio_percent=Decimal(recent),
                usual_ratio_percent=Decimal(usual),
                change_points=Decimal(recent) - Decimal(usual),
                change_status=status,
                recent_days_used=7,
                unavailable_reason=None,
            ),
        ),
    )


def test_render_stable_inverter_ratio_is_one_informative_line() -> None:
    content = render_daily_digest(
        _metrics(inverter_comparison=_comparison("STABLE", "65.9", "67.5"))
    )

    assert content.text.startswith("☀️ <b>Ontem: 21,5 kWh gerados</b>")
    assert (
        "Aproveitamento do sol: acima do normal.\n"
        "Inversores: o 86c41d70 gerou 66% do 86c41950 nos últimos 7 dias "
        "(normal em dias de sol parecido: 68%).\n"
    ) in content.text
    assert "Próximo passo" not in content.text


def test_render_new_inverter_drop_asks_for_attention() -> None:
    content = render_daily_digest(
        _metrics(inverter_comparison=_comparison("WORSENED", "55.0", "75.0"))
    )

    assert content.text.startswith("🟡 <b>Ontem: 21,5 kWh gerados</b>")
    assert (
        "Inversores: o 86c41d70 caiu para 55% do 86c41950 nos últimos 7 dias; "
        "em dias de sol parecido fazia 75%."
    ) in content.text
    assert content.text.endswith(
        "<b>Próximo passo:</b> Vale olhar o inversor 86c41d70 ou falar com a "
        "instaladora: ele passou a gerar menos em relação ao outro, e o tempo não explica."
    )


def test_render_ongoing_inverter_drop_only_informs() -> None:
    # A semana anterior já mostrava a mesma queda: o resumo não repete o aviso.
    content = render_daily_digest(
        _metrics(
            inverter_comparison=_comparison("WORSENED", "55.0", "75.0"),
            inverter_comparison_week_before=_comparison("WORSENED", "56.0", "75.0"),
        )
    )

    assert content.text.startswith("☀️ <b>Ontem: 21,5 kWh gerados</b>")
    assert (
        "Inversores: o 86c41d70 segue em 55% do 86c41950 nos últimos 7 dias; "
        "antes da queda fazia 75% em dias de sol parecido."
    ) in content.text
    assert "Próximo passo" not in content.text


def test_render_inverter_recovery_is_good_news() -> None:
    content = render_daily_digest(
        _metrics(inverter_comparison=_comparison("IMPROVED", "73.0", "45.0"))
    )

    assert content.text.startswith("☀️ <b>Ontem: 21,5 kWh gerados</b>")
    assert (
        "Inversores: o 86c41d70 subiu para 73% do 86c41950 nos últimos 7 dias; "
        "em dias de sol parecido fazia 45%."
    ) in content.text


def test_render_production_drop_and_inverter_drop_keep_both_steps() -> None:
    content = render_daily_digest(
        _metrics(
            production_kwh=Decimal("12.0"),
            rendimento=Decimal("2.3"),
            rendimento_median=Decimal("4.0"),
            inverter_comparison=_comparison("WORSENED", "55.0", "75.0"),
        )
    )

    assert content.text.startswith("🟡 <b>Ontem: 12,0 kWh, abaixo do esperado</b>")
    assert content.text.endswith(
        "<b>Próximo passo:</b> Se a queda se repetir hoje, confira no painel se o "
        "inversor está ligado e conectado. Vale olhar o inversor 86c41d70 ou falar com "
        "a instaladora: ele passou a gerar menos em relação ao outro, e o tempo não explica."
    )


def test_render_skips_unavailable_inverter_comparison() -> None:
    from mplacas.devices.comparison import InverterComparison

    content = render_daily_digest(
        _metrics(
            inverter_comparison=InverterComparison(
                end_date=date(2026, 7, 31),
                unavailable_reason="SINGLE_DEVICE",
                reference_device_id=None,
                reference_serial_number=None,
                comparisons=(),
            )
        )
    )

    assert "Inversores" not in content.text
