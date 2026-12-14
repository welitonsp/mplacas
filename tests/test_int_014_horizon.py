"""Horizonte de 12 meses da previsão (INT-014, etapa 5). Só dados sintéticos."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from mplacas.intelligence.forecast import (
    HORIZON_ASSUMPTIONS,
    HORIZON_CYCLES,
    HORIZON_MODEL_VERSION,
    BillingContext,
    ForecastInputs,
    PastCycle,
    export_fraction_by_month,
    forecast_horizon,
    forecast_next_bill,
)
from mplacas.intelligence.forecast_router import serialize_forecast
from mplacas.intelligence.investor_metrics import add_months, wire_b_share

D = Decimal
SUN = D("5")
YIELD = D("6")


def _cycles(
    count: int,
    *,
    last_month: str = "2026-11",
    last_end: date = date(2026, 11, 20),
    imported: Decimal = D("300"),
    exported: Decimal = D("540"),
    produced: Decimal | None = D("900"),
) -> tuple[PastCycle, ...]:
    cycles: list[PastCycle] = []
    end = last_end
    month = last_month
    for _ in range(count):
        start = end - timedelta(days=29)
        cycles.append(
            PastCycle(
                reference_month=month,
                cycle_start=start,
                cycle_end=end,
                imported_kwh=imported,
                meter_export_kwh=exported,
                production_kwh=produced,
            )
        )
        end = start - timedelta(days=1)
        month = add_months(month, -1)
    return tuple(reversed(cycles))


def _billing(**overrides: object) -> BillingContext:
    values: dict[str, object] = {
        "reference_month": "2026-11",
        "credit_balance_kwh": D("1000"),
        "credits_expiring_30d_kwh": D("0"),
        "savings_tariff_brl_kwh": D("1.00"),
        "wire_b_tariff_brl_kwh": D("0.20"),
        "public_lighting_brl": D("30.00"),
        "generation_share_percent": D("100"),
    }
    values.update(overrides)
    return BillingContext(**values)  # type: ignore[arg-type]


def _sun(day: date) -> Decimal:
    return SUN


def _inputs(today: date = date(2026, 12, 12), *, sun=_sun, **overrides: object) -> ForecastInputs:
    first = date(today.year - 3, 1, 1)
    observed = {
        first + timedelta(days=i): sun(first + timedelta(days=i))
        for i in range((today - first).days)
    }
    produced = {
        day: value * YIELD for day, value in observed.items() if day >= today - timedelta(days=70)
    }
    values: dict[str, object] = {
        "today": today,
        "cycles": _cycles(15),
        "billing": _billing(),
        "measured_production": produced,
        "consolidated_production": produced,
        "observed_irradiation": observed,
        "forecast_irradiation": {},
    }
    values.update(overrides)
    return ForecastInputs(**values)  # type: ignore[arg-type]


def _horizon(inputs: ForecastInputs, **kwargs: object):  # type: ignore[no-untyped-def]
    next_bill = forecast_next_bill(inputs)
    assert next_bill.available, next_bill.unavailable_reasons
    return next_bill, forecast_horizon(inputs, next_bill, **kwargs)  # type: ignore[arg-type]


def test_horizon_chains_twelve_cycles_from_the_next_bill() -> None:
    next_bill, horizon = _horizon(_inputs())

    assert horizon.available, horizon.unavailable_reasons
    assert horizon.model_version == HORIZON_MODEL_VERSION
    assert len(horizon.cycles) == HORIZON_CYCLES == 12
    first = horizon.cycles[0]
    assert first.is_next_bill
    assert first.reference_month == next_bill.reference_month == "2026-12"
    assert first.likely == next_bill.likely
    months = [cycle.reference_month for cycle in horizon.cycles]
    assert months == [add_months("2026-12", i) for i in range(12)]
    for before, after in zip(horizon.cycles, horizon.cycles[1:], strict=False):
        assert after.cycle_start == before.expected_reading_date + timedelta(days=1)
        assert after.cycle_days == 30
        assert not after.is_next_bill
        # Saldo de um ciclo vira o saldo inicial do seguinte.
        assert after.likely.credit_balance_end_kwh == (
            before.likely.credit_balance_end_kwh
            + after.likely.injected_kwh
            - after.likely.compensated_kwh
        )
    later = horizon.cycles[5]
    # 30 dias × 5 kWh/m² × 6 = 900 produzidos; 60 % enviados; 300 da rede.
    assert later.likely.production_kwh == D("900.000")
    assert later.export_method == "SAME_MONTH_LAST_YEAR"
    assert later.export_fraction == D("0.6000")
    assert later.likely.injected_kwh == D("540.000")
    assert later.likely.grid_consumption_kwh == D("300.000")
    assert later.consumption_method == "SEASONAL_WITH_TREND"
    likely = horizon.likely
    assert likely is not None
    assert likely.production_kwh == D("10800.000")
    assert likely.shortfall_kwh == D("0.000")
    assert likely.first_shortfall_month is None
    # 1000 + 12 × 240 que sobram por ciclo.
    assert likely.credit_balance_end_kwh == D("3880.000")
    assert likely.lowest_credit_balance_month == "2026-12"
    assert horizon.assumptions == HORIZON_ASSUMPTIONS


def test_horizon_bill_follows_the_wire_b_transition() -> None:
    _, horizon = _horizon(_inputs())
    likely = horizon.likely
    assert likely is not None
    # Dez/2026 com o Fio B da fatura; de jan/2027 em diante, ajustado pela parcela.
    adjusted = D("0.20") / wire_b_share(2026) * wire_b_share(2027)
    per_cycle_2027 = (D("300") * adjusted + D("30.00")).quantize(D("0.01"))
    assert horizon.cycles[1].likely.bill_estimate_brl == per_cycle_2027
    assert likely.bill_estimate_brl == D("90.00") + 11 * per_cycle_2027
    assert "WIRE_B_SHARE_ADJUSTED" in horizon.warnings


def test_horizon_finds_the_month_credits_run_out() -> None:
    inputs = _inputs(
        cycles=_cycles(15, imported=D("460"), exported=D("360")),
        billing=_billing(credit_balance_kwh=D("1000")),
    )
    _, horizon = _horizon(inputs)
    likely = horizon.likely
    assert likely is not None
    # Sobra −100 kWh por ciclo: o saldo de 1000 zera no 10º ciclo.
    ends = [cycle.likely.credit_balance_end_kwh for cycle in horizon.cycles]
    assert ends[:3] == [D("900.000"), D("800.000"), D("700.000")]
    assert ends[9] == D("0.000")
    assert likely.first_shortfall_month == "2027-10"
    assert likely.lowest_credit_balance_kwh == D("0.000")
    assert likely.lowest_credit_balance_month == "2027-09"
    assert likely.shortfall_kwh == D("200.000")
    # Na falta, a conta cobra a tarifa cheia sobre o que faltou.
    short = horizon.cycles[10].likely
    assert short.shortfall_kwh == D("100.000")
    assert short.bill_estimate_brl is not None and short.bill_estimate_brl > D("100")


def test_export_fraction_comes_from_the_same_month_last_year() -> None:
    cycles = list(_cycles(14))
    march = next(i for i, c in enumerate(cycles) if c.reference_month == "2026-03")
    cycles[march] = replace(cycles[march], meter_export_kwh=D("720"))
    june = next(i for i, c in enumerate(cycles) if c.reference_month == "2026-06")
    cycles[june] = replace(cycles[june], production_kwh=None)
    _, horizon = _horizon(_inputs(cycles=tuple(cycles)))

    by_month = {cycle.reference_month: cycle for cycle in horizon.cycles}
    assert by_month["2027-03"].export_fraction == D("0.8000")
    assert by_month["2027-03"].export_method == "SAME_MONTH_LAST_YEAR"
    assert by_month["2027-03"].likely.injected_kwh == D("720.000")
    # Ciclo do ano anterior com produção estimada: a fração dos ciclos recentes.
    assert by_month["2027-06"].export_method == "RECENT_CYCLES"
    assert by_month["2027-06"].export_fraction == D("0.6000")
    assert "EXPORT_FRACTION_NOT_SEASONAL" in horizon.warnings


def test_export_fraction_by_month_skips_unmeasured_cycles() -> None:
    cycles = _cycles(3)
    cycles = (replace(cycles[0], production_kwh=None), *cycles[1:])
    fractions = export_fraction_by_month(cycles)
    assert set(fractions) == {"2026-10", "2026-11"}
    assert fractions["2026-11"] == D("0.6000")


def test_explicit_history_feeds_the_seasonal_fraction() -> None:
    measured = _cycles(14)
    # A próxima fatura vê só os ciclos recentes medidos; o horizonte, todos.
    recent_only = tuple(
        cycle if i >= len(measured) - 6 else replace(cycle, production_kwh=None)
        for i, cycle in enumerate(measured)
    )
    inputs = _inputs(cycles=recent_only)
    _, without = _horizon(inputs)
    _, with_history = _horizon(inputs, cycles=measured)
    assert without.cycles[3].export_method == "RECENT_CYCLES"
    assert with_history.cycles[3].export_method == "SAME_MONTH_LAST_YEAR"


def test_scenarios_stay_ordered_in_every_cycle() -> None:
    def sun(day: date) -> Decimal:
        return D(3 + (day.toordinal() * 7) % 5)

    cycles = tuple(
        replace(cycle, imported_kwh=D(250 + (i * 37) % 120)) for i, cycle in enumerate(_cycles(14))
    )
    _, horizon = _horizon(_inputs(sun=sun, cycles=cycles))
    for cycle in horizon.cycles:
        assert (
            cycle.pessimistic.credit_balance_end_kwh
            <= cycle.likely.credit_balance_end_kwh
            <= cycle.optimistic.credit_balance_end_kwh
        )
        assert cycle.pessimistic.production_kwh <= cycle.optimistic.production_kwh
    assert horizon.pessimistic is not None and horizon.optimistic is not None
    assert horizon.pessimistic.production_kwh <= horizon.optimistic.production_kwh


def test_horizon_unavailable_without_next_bill() -> None:
    inputs = _inputs(cycles=_cycles(2))
    next_bill = forecast_next_bill(inputs)
    horizon = forecast_horizon(inputs, next_bill)
    assert not horizon.available
    assert horizon.unavailable_reasons == ("NEXT_BILL_UNAVAILABLE",)
    assert horizon.cycles == ()


def test_horizon_needs_the_normal_of_each_period() -> None:
    today = date(2026, 12, 12)
    observed = {today - timedelta(days=i): SUN for i in range(1, 80)}
    produced = {day: value * YIELD for day, value in observed.items()}
    inputs = _inputs(
        observed_irradiation=observed,
        measured_production=produced,
        consolidated_production=produced,
    )
    next_bill = forecast_next_bill(inputs)
    # A próxima fatura ainda sai (últimos 30 dias); 12 meses, não.
    assert next_bill.available
    horizon = forecast_horizon(inputs, next_bill)
    assert horizon.unavailable_reasons == ("CLIMATOLOGY_INSUFFICIENT",)


def test_low_grid_consumption_warns_about_the_minimum_bill() -> None:
    _, horizon = _horizon(_inputs(cycles=_cycles(14, imported=D("60"))))
    assert "MINIMUM_BILLING_MAY_APPLY" in horizon.warnings


def test_without_year_ago_bills_consumption_is_not_seasonal() -> None:
    _, horizon = _horizon(_inputs(cycles=_cycles(4)))
    assert horizon.available
    assert horizon.cycles[1].consumption_method == "RECENT_AVERAGE"
    assert "CONSUMPTION_NOT_SEASONAL" in horizon.warnings
    assert "EXPORT_FRACTION_NOT_SEASONAL" in horizon.warnings


def test_bill_is_left_out_after_the_wire_b_transition() -> None:
    today = date(2028, 6, 12)
    inputs = _inputs(
        today,
        cycles=_cycles(14, last_month="2028-05", last_end=date(2028, 5, 20)),
        billing=_billing(reference_month="2028-05"),
    )
    _, horizon = _horizon(inputs)
    assert horizon.available
    by_month = {cycle.reference_month: cycle for cycle in horizon.cycles}
    assert by_month["2028-07"].likely.bill_estimate_brl is not None
    # Depois de 2028 não há regra para a parcela do Fio B: sem valor em reais.
    assert by_month["2029-02"].likely.bill_estimate_brl is None
    assert by_month["2029-02"].likely.credit_balance_end_kwh > 0
    likely = horizon.likely
    assert likely is not None and likely.bill_estimate_brl is None
    assert "BILL_ESTIMATE_INCOMPLETE" in horizon.warnings


def test_payload_carries_the_horizon() -> None:
    inputs = _inputs()
    next_bill, horizon = _horizon(inputs)
    payload = serialize_forecast(replace(next_bill, horizon=horizon))
    block = payload["horizon"]
    assert isinstance(block, dict)
    assert block["model_version"] == HORIZON_MODEL_VERSION
    assert block["nature"] == "ESTIMATED"
    assert len(block["cycles"]) == 12
    assert block["cycles"][0]["is_next_bill"] is True
    assert block["cycles"][5]["scenarios"]["likely"]["production_kwh"] == "900.000"
    assert block["totals"]["likely"]["credit_balance_end_kwh"] == "3880.000"
    assert block["totals"]["likely"]["first_shortfall_month"] is None
    assert block["assumptions"] == list(HORIZON_ASSUMPTIONS)
    # Sem horizonte calculado, a chave existe e vem vazia.
    assert serialize_forecast(next_bill)["horizon"] is None
