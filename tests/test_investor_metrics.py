from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from mplacas.intelligence.investor_metrics import (
    InvestorPremises,
    add_months,
    annualize,
    income_tax_rate,
    months_between,
    project,
    realized_comparison,
    wire_b_share,
)

PREMISES = InvestorPremises(
    cdi_per_year=Decimal("0.1365"),
    ipca_per_year=Decimal("0.0458"),
    tariff_growth_per_year=Decimal("0.06"),
)


def _flat_cdi(start: str, months: int, rate: str = "1") -> dict[str, Decimal]:
    return {add_months(start, k): Decimal(rate) for k in range(1, months + 1)}


def test_month_helpers() -> None:
    assert add_months("2025-09", 4) == "2026-01"
    assert add_months("2026-01", -1) == "2025-12"
    assert months_between("2025-09", "2026-09") == 12


def test_income_tax_regressive_table() -> None:
    assert income_tax_rate(Decimal("180")) == Decimal("0.225")
    assert income_tax_rate(Decimal("181")) == Decimal("0.20")
    assert income_tax_rate(Decimal("720")) == Decimal("0.175")
    assert income_tax_rate(Decimal("721")) == Decimal("0.15")


def test_wire_b_schedule_follows_law_14300_and_assumes_full_from_2029() -> None:
    assert wire_b_share(2022) == Decimal("0")
    assert wire_b_share(2026) == Decimal("0.60")
    assert wire_b_share(2028) == Decimal("0.90")
    assert wire_b_share(2031) == Decimal("1.00")


def test_annualize_chains_monthly_rates_instead_of_summing() -> None:
    # 12 × 1% = 12% somando; encadeando = 12,68%.
    assert annualize([Decimal("1")] * 12).quantize(Decimal("0.0001")) == Decimal("0.1268")


def test_realized_cdi_path_is_net_of_regressive_income_tax() -> None:
    result = realized_comparison(
        investment_brl=Decimal("10000"),
        start_month="2025-09",
        savings_by_month={},
        cdi_by_month=_flat_cdi("2025-09", 12),
        as_of_month="2026-09",
    )
    assert result is not None
    # Bruto: 10.000 × 1,01^12 = 11.268,25; ganho 1.268,25; 12 meses ≈ 365 dias → 17,5%.
    assert result.cdi_path_net_brl == Decimal("11046.31")
    assert result.cdi_accumulated_percent == Decimal("12.68")


def test_realized_solar_path_grows_each_saving_from_its_own_month() -> None:
    result = realized_comparison(
        investment_brl=Decimal("10000"),
        start_month="2025-09",
        savings_by_month={"2026-08": Decimal("300"), "2026-09": Decimal("300")},
        cdi_by_month=_flat_cdi("2025-09", 12),
        as_of_month="2026-09",
    )
    assert result is not None
    # Agosto rende 1 mês (300 × 1,01 = 303; IR 22,5% sobre 3 → 302,33);
    # setembro entra no fim do mês, sem render: 300.
    assert result.solar_path_net_brl == Decimal("602.33")
    assert result.accumulated_savings_brl == Decimal("600.00")
    assert result.cycles_counted == 2


def test_realized_is_unavailable_when_a_cdi_month_is_missing() -> None:
    cdi = _flat_cdi("2025-09", 12)
    del cdi["2026-03"]
    assert (
        realized_comparison(
            investment_brl=Decimal("10000"),
            start_month="2025-09",
            savings_by_month={"2026-09": Decimal("300")},
            cdi_by_month=cdi,
            as_of_month="2026-09",
        )
        is None
    )


def test_projection_reproduces_the_documented_example() -> None:
    # Exemplo do documento de diagnóstico: R$ 20 mil, R$ 400/mês, tarifa +6%,
    # degradação 0,5%, sem Fio B (GD I). Premissas de custo conservadoras
    # (auditoria 2026-11-25): O&M 1% e inversor a 35% nos anos 12 e 24. Delta
    # frente às premissas antigas (O&M 0,5%, inversor 15% só no ano 12): TIR
    # 32,6% → 31,6%, payback simples 47 → 47 meses (a degradação passou a contar
    # só a partir do mês-âncora, o que compensa os custos novos), payback
    # contando o CDI 60 → 62 meses.
    result = project(
        investment_brl=Decimal("20000"),
        start_month="2025-09",
        commissioned_on=date(2022, 6, 1),
        savings_by_month={"2025-10": Decimal("400")},
        compensated_kwh_per_month=Decimal("221"),
        wire_b_tariff_brl_kwh=Decimal("0.175126"),
        wire_b_reference_year=2026,
        premises=PREMISES,
    )
    assert result is not None
    assert result.wire_b_applied is False  # GD I: fora da transição do Fio B
    assert result.irr_per_year is not None
    assert Decimal("0.31") < result.irr_per_year < Decimal("0.34")
    assert result.payback_simple_months == 47
    assert result.payback_discounted_months == 62
    assert result.payback_discounted_months is not None
    assert result.payback_discounted_months > result.payback_simple_months
    ten_years = next(p for p in result.patrimony if p.year == 10)
    # CDB comprado na ligação e resgatado em 10 anos: IR de 15% só sobre o
    # ganho, no resgate (não um desconto de 15% na taxa a cada ano).
    gross = Decimal("20000") * Decimal("1.1365") ** 10
    expected = gross - (gross - Decimal("20000")) * Decimal("0.15")
    assert abs(ten_years.cdi_path_brl - expected) < Decimal("0.05")
    assert ten_years.solar_path_brl > ten_years.cdi_path_brl


def test_wire_b_transition_lowers_the_return_for_gd_ii() -> None:
    common = dict(
        investment_brl=Decimal("11200"),
        start_month="2025-09",
        savings_by_month={"2026-09": Decimal("264")},
        compensated_kwh_per_month=Decimal("221"),
        wire_b_tariff_brl_kwh=Decimal("0.175126"),
        wire_b_reference_year=2026,
        premises=PREMISES,
    )
    gd_ii = project(commissioned_on=date(2025, 9, 1), **common)  # type: ignore[arg-type]
    gd_i = project(commissioned_on=date(2022, 9, 1), **common)  # type: ignore[arg-type]
    assert gd_ii is not None and gd_i is not None
    assert gd_ii.wire_b_applied is True
    assert gd_ii.irr_per_year is not None and gd_i.irr_per_year is not None
    assert gd_ii.irr_per_year < gd_i.irr_per_year
    assert gd_ii.lifetime_savings_brl < gd_i.lifetime_savings_brl


def test_projection_needs_at_least_one_real_saving() -> None:
    assert (
        project(
            investment_brl=Decimal("11200"),
            start_month="2025-09",
            commissioned_on=date(2025, 9, 1),
            savings_by_month={},
            compensated_kwh_per_month=None,
            wire_b_tariff_brl_kwh=None,
            wire_b_reference_year=None,
            premises=PREMISES,
        )
        is None
    )


def test_irr_is_none_when_the_plant_never_pays_back() -> None:
    result = project(
        investment_brl=Decimal("100000"),
        start_month="2025-09",
        commissioned_on=date(2025, 9, 1),
        savings_by_month={"2026-09": Decimal("5")},
        compensated_kwh_per_month=None,
        wire_b_tariff_brl_kwh=None,
        wire_b_reference_year=None,
        premises=PREMISES,
    )
    assert result is not None
    assert result.irr_per_year is None
    assert result.payback_simple_months is None
    assert result.npv_at_cdi_net_brl < 0


def test_long_horizon_cdi_benchmark_taxes_the_gain_at_redemption() -> None:
    # Regressão do achado P1 do reviewer: com CDI de 14% a.a. por 25 anos o CDB
    # rende 1 + 0,85 × (1,14^25 − 1) ≈ 22,7×, não 1,119^25 ≈ 16,6×.
    premises = InvestorPremises(
        cdi_per_year=Decimal("0.14"),
        ipca_per_year=Decimal("0.045"),
        tariff_growth_per_year=Decimal("0.045"),
    )
    result = project(
        investment_brl=Decimal("10000"),
        start_month="2025-09",
        commissioned_on=date(2025, 9, 1),
        savings_by_month={"2025-10": Decimal("200")},
        compensated_kwh_per_month=None,
        wire_b_tariff_brl_kwh=None,
        wire_b_reference_year=None,
        premises=premises,
    )
    assert result is not None
    final = result.patrimony[-1]
    expected_factor = 1 + Decimal("0.85") * (Decimal("1.14") ** 25 - 1)
    assert abs(final.cdi_path_brl / Decimal("10000") - expected_factor) < Decimal("0.01")
    # A taxa líquida efetiva é a que reproduz esse resgate em 25 anos.
    assert abs((1 + result.cdi_net_per_year) ** 25 - expected_factor) < Decimal("0.05")


def test_discounted_payback_is_where_the_patrimony_lines_cross() -> None:
    result = project(
        investment_brl=Decimal("11200"),
        start_month="2025-09",
        commissioned_on=date(2022, 9, 1),
        savings_by_month={"2026-09": Decimal("264")},
        compensated_kwh_per_month=None,
        wire_b_tariff_brl_kwh=None,
        wire_b_reference_year=None,
        premises=PREMISES,
    )
    assert result is not None and result.payback_discounted_months is not None
    year = result.payback_discounted_months / 12
    before = next(p for p in result.patrimony if p.year == int(year))
    after = next(p for p in result.patrimony if p.year == int(year) + 1)
    assert before.solar_path_brl < before.cdi_path_brl
    assert after.solar_path_brl >= after.cdi_path_brl


def test_realized_ignores_the_commissioning_month_bill() -> None:
    result = realized_comparison(
        investment_brl=Decimal("10000"),
        start_month="2025-09",
        savings_by_month={"2025-09": Decimal("100"), "2025-10": Decimal("300")},
        cdi_by_month=_flat_cdi("2025-09", 12),
        as_of_month="2026-09",
    )
    assert result is not None
    assert result.cycles_counted == 1
    assert result.accumulated_savings_brl == Decimal("300.00")


def test_npv_sign_matches_the_patrimony_lines_near_break_even() -> None:
    # Achado P2-A da re-revisão: com R$ 30 mil e economia de R$ 290/mês, o VPL a
    # taxa constante dava +R$ 912 enquanto o gráfico terminava com a usina
    # abaixo do CDI. Agora VPL, gráfico e payback contam a mesma história.
    premises = InvestorPremises(
        cdi_per_year=Decimal("0.14"),
        ipca_per_year=Decimal("0.045"),
        tariff_growth_per_year=Decimal("0.045"),
    )
    for monthly in ("250", "280", "290", "295", "320", "400"):
        savings = {add_months("2025-09", k): Decimal(monthly) for k in range(1, 13)}
        result = project(
            investment_brl=Decimal("30000"),
            start_month="2025-09",
            commissioned_on=date(2022, 9, 1),
            savings_by_month=savings,
            compensated_kwh_per_month=None,
            wire_b_tariff_brl_kwh=None,
            wire_b_reference_year=None,
            premises=premises,
        )
        assert result is not None
        final = result.patrimony[-1]
        gap = final.solar_path_brl - final.cdi_path_brl
        assert (result.npv_at_cdi_net_brl > 0) == (gap > 0), monthly
        assert (result.payback_discounted_months is not None) == (gap >= 0), monthly


def _basic_project(**overrides):  # type: ignore[no-untyped-def]
    args = dict(
        investment_brl=Decimal("20000"),
        start_month="2025-09",
        commissioned_on=date(2022, 6, 1),
        savings_by_month={"2025-10": Decimal("400")},
        compensated_kwh_per_month=None,
        wire_b_tariff_brl_kwh=None,
        wire_b_reference_year=None,
        premises=PREMISES,
    )
    args.update(overrides)
    return project(**args)


def test_default_premises_are_the_conservative_ones() -> None:
    assert PREMISES.om_per_year_fraction == Decimal("0.01")
    assert PREMISES.inverter_replacement_fraction == Decimal("0.35")
    assert PREMISES.inverter_replacement_years == (12, 24)
    assert PREMISES.inverter_replacement_year == 12


def test_two_inverter_replacements_cost_more_than_one_or_none() -> None:
    def irr(years: tuple[int, ...]) -> Decimal:
        premises = replace(PREMISES, inverter_replacement_years=years)
        result = _basic_project(premises=premises)
        assert result is not None and result.irr_per_year is not None
        return result.irr_per_year

    assert irr((12, 24)) < irr((12,)) < irr(())


def test_real_patrimony_is_the_nominal_one_deflated_by_the_ipca_premise() -> None:
    result = _basic_project()
    assert result is not None
    deflator = (1 + PREMISES.ipca_per_year) ** 25
    last = result.patrimony[-1]
    assert abs(last.solar_path_real_brl - last.solar_path_brl / deflator) < Decimal("0.02")
    assert abs(last.cdi_path_real_brl - last.cdi_path_brl / deflator) < Decimal("0.02")
    assert last.solar_path_real_brl < last.solar_path_brl
    first = result.patrimony[0]  # ano 0: sem inflação acumulada
    assert first.cdi_path_real_brl == first.cdi_path_brl == Decimal("20000.00")


def test_baseline_uses_only_the_trailing_twelve_months() -> None:
    savings = {add_months("2025-09", k): Decimal("100") for k in range(1, 9)}
    savings.update({add_months("2025-09", k): Decimal("200") for k in range(9, 21)})
    result = _basic_project(savings_by_month=savings)
    assert result is not None
    assert result.baseline_cycles == 12
    assert result.baseline_monthly_savings_brl == Decimal("200.00")  # não 160
    # 12 × 200 ÷ 20.000 = 12% do investimento por ano.
    assert result.annual_saving_over_investment == Decimal("0.1200")


def test_baseline_with_fewer_than_twelve_months_reports_how_many() -> None:
    savings = {"2025-10": Decimal("300"), "2025-12": Decimal("100")}  # com buraco
    result = _basic_project(savings_by_month=savings)
    assert result is not None
    assert result.baseline_cycles == 2
    assert result.baseline_monthly_savings_brl == Decimal("200.00")
    # Média × 12 ÷ investimento (anualizada, pois faltam meses): 2.400 ÷ 20.000.
    assert result.annual_saving_over_investment == Decimal("0.1200")


def test_wire_b_baseline_is_normalized_to_the_reference_year_share() -> None:
    # Janela de 2025-10 a 2026-09: 3 meses em 2025 (Fio B 45%) e 9 em 2026 (60%).
    # Cada mês de 2025 é levado à parcela de 2026 antes da média: a economia de
    # partida fica abaixo da média simples, sem contar o aumento duas vezes.
    savings = {add_months("2025-09", k): Decimal("264") for k in range(1, 13)}
    common = dict(
        savings_by_month=savings,
        compensated_kwh_per_month=Decimal("221"),
        wire_b_tariff_brl_kwh=Decimal("0.175126"),
        wire_b_reference_year=2026,
        commissioned_on=date(2025, 9, 1),
    )
    result = _basic_project(**common)
    assert result is not None and result.wire_b_applied
    # 3 meses × 221 kWh × (0,175126 ÷ 0,60) × (0,60 − 0,45) = R$ 29,03 a menos no total.
    expected = Decimal("264") - Decimal("221") * (
        Decimal("0.175126") / Decimal("0.60")
    ) * Decimal("0.15") * 3 / 12
    assert abs(result.baseline_monthly_savings_brl - expected) < Decimal("0.01")
    # A reta "o que realmente foi economizado" não é normalizada:
    assert result.annual_saving_over_investment == Decimal("0.1584")  # 264×12÷20.000


def test_irr_spread_over_cdi_is_computed_from_the_displayed_rates() -> None:
    result = _basic_project()
    assert result is not None and result.irr_per_year is not None
    assert result.irr_spread_over_cdi_per_year == result.irr_per_year - result.cdi_net_per_year
    never = _basic_project(
        investment_brl=Decimal("100000"), savings_by_month={"2025-10": Decimal("5")}
    )
    assert never is not None and never.irr_spread_over_cdi_per_year is None


def test_inverter_cost_at_month_144_is_35_percent_of_investment_inflated_by_ipca() -> None:
    # Com e sem a troca (só o ano 12), os fluxos são iguais em todos os meses
    # menos no 144; lá a diferença é exatamente o custo absoluto do inversor.
    with_inverter = _basic_project(premises=replace(PREMISES, inverter_replacement_years=(12,)))
    without = _basic_project(premises=replace(PREMISES, inverter_replacement_years=()))
    assert with_inverter is not None and without is not None
    expected = Decimal("0.35") * Decimal("20000") * (Decimal("1") + PREMISES.ipca_per_year) ** 12
    assert abs(without.cash_flows[144] - with_inverter.cash_flows[144] - expected) < Decimal("1e-9")
    assert without.cash_flows[143] == with_inverter.cash_flows[143]
    assert without.cash_flows[145] == with_inverter.cash_flows[145]


def test_real_series_is_deflated_from_today_not_from_commissioning() -> None:
    # 24 meses depois da ligação: o patrimônio do ano 2 já está em reais de hoje
    # (real = nominal); o do ano 0 vale mais em reais de hoje que o nominal.
    result = _basic_project(months_elapsed=24)
    assert result is not None
    by_year = {p.year: p for p in result.patrimony}
    assert by_year[2].solar_path_real_brl == by_year[2].solar_path_brl
    assert by_year[2].cdi_path_real_brl == by_year[2].cdi_path_brl
    inflation = Decimal("1") + PREMISES.ipca_per_year
    assert abs(by_year[0].cdi_path_real_brl - Decimal("20000") * inflation**2) < Decimal("0.02")
    deflator = inflation ** (Decimal(25 * 12 - 24) / 12)
    last = by_year[25]
    assert abs(last.solar_path_real_brl - last.solar_path_brl / deflator) < Decimal("0.02")


def test_degradation_starts_at_the_anchor_month() -> None:
    # Sem reajuste de tarifa e sem Fio B, a economia do mês seguinte à âncora é
    # a de partida × (1 − d)^(1/12), não × (1 − d)^(k/12) desde a ligação.
    premises = replace(PREMISES, tariff_growth_per_year=Decimal("0"))
    savings = {add_months("2025-09", k): Decimal("100") for k in range(1, 25)}
    result = _basic_project(savings_by_month=savings, premises=premises)
    assert result is not None
    # 24 meses reais (2.400) + 276 projetados: 100 × (1 − d)^(j/12), j = 1..276,
    # contados a partir da âncora (mês 24), não da ligação.
    d = Decimal("1") - premises.degradation_per_year
    expected = sum((Decimal("100") * d ** (Decimal(j) / 12) for j in range(1, 277)), Decimal("0"))
    assert abs(result.lifetime_savings_brl - Decimal("2400") - expected) < Decimal("0.02")


def test_rounding_is_half_up_on_four_decimals() -> None:
    # 0,12345 deve virar 0,1235 (e não 0,1234 do arredondamento do banqueiro).
    from mplacas.intelligence.investor_metrics import _q4

    assert _q4(Decimal("0.12345")) == Decimal("0.1235")
    assert _q4(Decimal("0.12355")) == Decimal("0.1236")


def test_simple_payback_uses_the_definitive_crossing_like_the_cdi_one() -> None:
    # F-04: R$ 230/mês sem reajuste cruzam o investimento no mês 98, mas a troca
    # do inversor no mês 144 joga o acumulado de volta para baixo; o payback
    # simples é o cruzamento que se sustenta até o fim do horizonte.
    flat = replace(PREMISES, tariff_growth_per_year=Decimal("0"))
    result = _basic_project(premises=flat, savings_by_month={"2025-10": Decimal("230")})
    assert result is not None
    assert result.payback_simple_months == 161
    # Com R$ 200/mês o acumulado termina negativo (segunda troca no ano 24):
    # não há payback, embora o primeiro cruzamento acontecesse no mês 115.
    short = _basic_project(premises=flat, savings_by_month={"2025-10": Decimal("200")})
    assert short is not None
    assert short.payback_simple_months is None
