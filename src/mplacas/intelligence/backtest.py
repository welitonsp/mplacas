"""Retrospective validation of MPlacas estimates (INT-014).

Pure functions, no database. Three rules govern everything here:

1. Never invent a forecast. MPlacas does not persist forecasts, so a series
   exists only where the system has a method that can be replayed on the past
   using **only information available before the period** (a retrospective
   simulation), or where it compares a model against the bill of the same
   cycle (a model reconciliation, which is *not* a forecast). Anything else is
   reported as unavailable with its reason.
2. Never look ahead. Each prediction for day/cycle *t* reads only days/cycles
   strictly before *t*.
3. Never mix generation and injection. Solar production comes from the
   inverter; injection is the meter export on the bill; they are different
   quantities and different series.

Error convention: ``error = predicted - actual``. A positive bias means the
method overestimates.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from mplacas.intelligence.cycle_service import CycleEnergyReading, CycleInputs
from mplacas.intelligence.integrity import (
    assess_device_day,
    expected_devices,
    first_observed_days,
    usable_day_readings,
)
from mplacas.intelligence.investor_metrics import months_between
from mplacas.intelligence.production_estimate import reference_yield

BACKTEST_MODEL_VERSION = "INT_014_V1"
# Fewer periods than this make error statistics too noisy to read a tendency.
MINIMUM_VALID_PERIODS = 3
# |bias| below this share of the actual total is reported as balanced.
# Both thresholds are reading aids, not significance tests (ADR-103).
BALANCED_BIAS_PERCENT = Decimal("2")
# A cycle enters the production statistics only when at least this share of
# its days has both a prediction and a fully consolidated measurement.
MINIMUM_DAY_COVERAGE = Decimal("0.5")
# Same look-back as the ADR-082 estimator and the INT-002 device estimate.
PRODUCTION_REFERENCE_DAYS = 30
# Same window as the investor panel projection (ADR-079).
SAVINGS_REFERENCE_MONTHS = 12

_KWH = Decimal("0.001")
_BRL = Decimal("0.01")
_PERCENT = Decimal("0.01")


class SeriesNature(StrEnum):
    RETROSPECTIVE_SIMULATION = "RETROSPECTIVE_SIMULATION"
    MODEL_RECONCILIATION = "MODEL_RECONCILIATION"
    UNAVAILABLE = "UNAVAILABLE"


class Tendency(StrEnum):
    OVERESTIMATES = "OVERESTIMATES"
    UNDERESTIMATES = "UNDERESTIMATES"
    BALANCED = "BALANCED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class ExclusionReason(StrEnum):
    NO_PREDICTION = "NO_PREDICTION"
    NO_ACTUAL = "NO_ACTUAL"
    LOW_DAY_COVERAGE = "LOW_DAY_COVERAGE"
    COMMISSIONING_MONTH = "COMMISSIONING_MONTH"


@dataclass(frozen=True, slots=True)
class AccuracyMetrics:
    valid_periods: int
    mae: Decimal | None
    rmse: Decimal | None
    mape_percent: Decimal | None
    mape_zero_actual_excluded: int
    wape_percent: Decimal | None
    bias: Decimal | None
    bias_percent: Decimal | None
    tendency: Tendency


@dataclass(frozen=True, slots=True)
class BacktestPeriod:
    reference_month: str
    bill_id: uuid.UUID | None
    predicted: Decimal | None
    actual: Decimal | None
    included: bool
    exclusion_reason: ExclusionReason | None
    # How much of the cycle the comparison covers (production only).
    evaluated_days: int | None = None
    cycle_days: int | None = None
    # Number of earlier samples behind the prediction (days or cycles).
    reference_count: int | None = None
    # DQ-004 digest of the report the actual came from, when it has one.
    lineage_inputs_sha256: str | None = None

    @property
    def error(self) -> Decimal | None:
        if not self.included or self.predicted is None or self.actual is None:
            return None
        return self.predicted - self.actual

    @property
    def error_percent(self) -> Decimal | None:
        error = self.error
        if error is None or self.actual is None or self.actual == 0:
            return None
        return (error / abs(self.actual) * 100).quantize(_PERCENT, rounding=ROUND_HALF_UP)


def accuracy(periods: tuple[BacktestPeriod, ...], *, quantum: Decimal) -> AccuracyMetrics:
    """MAE, RMSE, MAPE, WAPE and bias over the included periods.

    MAPE skips periods whose actual is zero (reported as a count) instead of
    dividing by zero; WAPE and bias percent use the summed absolute actuals.
    """
    pairs = [
        (period.predicted, period.actual)
        for period in periods
        if period.included and period.predicted is not None and period.actual is not None
    ]
    count = len(pairs)
    if count == 0:
        return AccuracyMetrics(0, None, None, None, 0, None, None, None, Tendency.INSUFFICIENT_DATA)

    errors = [predicted - actual for predicted, actual in pairs]
    absolute_errors = [abs(error) for error in errors]
    total_actual = sum((abs(actual) for _, actual in pairs), Decimal("0"))
    nonzero = [(abs(e), abs(a)) for e, (_, a) in zip(errors, pairs, strict=True) if a != 0]

    def q(value: Decimal) -> Decimal:
        return value.quantize(quantum, rounding=ROUND_HALF_UP)

    def pct(value: Decimal) -> Decimal:
        return value.quantize(_PERCENT, rounding=ROUND_HALF_UP)

    mae = sum(absolute_errors, Decimal("0")) / count
    rmse = (sum((error * error for error in errors), Decimal("0")) / count).sqrt()
    bias = sum(errors, Decimal("0")) / count
    mape = (
        sum((error / actual for error, actual in nonzero), Decimal("0")) / len(nonzero) * 100
        if nonzero
        else None
    )
    wape = sum(absolute_errors, Decimal("0")) / total_actual * 100 if total_actual else None
    bias_percent = sum(errors, Decimal("0")) / total_actual * 100 if total_actual else None

    if count < MINIMUM_VALID_PERIODS or bias_percent is None:
        tendency = Tendency.INSUFFICIENT_DATA
    elif abs(bias_percent) < BALANCED_BIAS_PERCENT:
        tendency = Tendency.BALANCED
    elif bias_percent > 0:
        tendency = Tendency.OVERESTIMATES
    else:
        tendency = Tendency.UNDERESTIMATES

    return AccuracyMetrics(
        valid_periods=count,
        mae=q(mae),
        rmse=q(rmse),
        mape_percent=None if mape is None else pct(mape),
        mape_zero_actual_excluded=count - len(nonzero),
        wape_percent=None if wape is None else pct(wape),
        bias=q(bias),
        bias_percent=None if bias_percent is None else pct(bias_percent),
        tendency=tendency,
    )


def complete_daily_production(inputs: CycleInputs) -> dict[date, Decimal]:
    """kWh per day, only for days fully consolidated across the expected roster.

    Canonical INT-002/INT-003 rules: the device-day matrix decides
    completeness; duplicates, invalid values, UNAVAILABLE and out-of-roster
    readings never count; partial days are left out instead of being summed.
    Readings are grouped by day once, so the cost is linear in the readings.
    """
    first = first_observed_days(inputs.readings)
    by_day: dict[date, list[CycleEnergyReading]] = {}
    for reading in inputs.readings:
        by_day.setdefault(reading.production_date, []).append(reading)
    result: dict[date, Decimal] = {}
    for day in sorted(by_day):
        rows = by_day[day]
        matrix = assess_device_day(rows, first, day, inputs.operating_periods)
        if not matrix.fully_consolidated:
            continue
        roster = expected_devices(first, day, inputs.operating_periods)
        usable = usable_day_readings(rows, day=day, roster=roster)
        result[day] = sum((reading.energy_kwh for reading in usable), Decimal("0"))
    return result


def simulate_cycle_production(inputs: CycleInputs) -> BacktestPeriod:
    """Replay a causal variant of the ADR-082 estimator on one closed cycle.

    For each cycle day: prediction = that day's irradiation × the median
    kWh/(kWh/m²) of fully consolidated days in the previous
    ``PRODUCTION_REFERENCE_DAYS`` days (never the day itself or later). The
    irradiation is the observed value for the day: this validates the
    production model given the weather, not a weather forecast.

    Differences from the production estimator, on purpose: ADR-082 only fills
    days without a reading and takes its yield from measured days around the
    cycle (before *and after*); here every measured day is predicted and the
    yield is causal (earlier days only), so the error measured is the causal
    yield's, not the production estimate's. ADR-082's meter floor is not
    replayed (it needs the cycle's own bill).
    """
    bill = inputs.confirmed_bill.bill
    measured = complete_daily_production(inputs)
    irradiation = dict(inputs.irradiation)
    cycle_days = (bill.cycle_end - bill.cycle_start).days + 1
    predicted_total = Decimal("0")
    actual_total = Decimal("0")
    evaluated = 0
    reference_sizes: list[int] = []
    for offset in range(cycle_days):
        day = bill.cycle_start + timedelta(days=offset)
        if day not in measured or day not in irradiation:
            continue
        start = day - timedelta(days=PRODUCTION_REFERENCE_DAYS)
        reference = {d: kwh for d, kwh in measured.items() if start <= d < day}
        yield_ratio = reference_yield(reference, irradiation)
        if yield_ratio is None:
            continue
        predicted_total += yield_ratio * irradiation[day]
        actual_total += measured[day]
        evaluated += 1
        reference_sizes.append(len(reference))

    if evaluated == 0:
        return BacktestPeriod(
            reference_month=bill.reference_month,
            bill_id=inputs.confirmed_bill.id,
            predicted=None,
            actual=None,
            included=False,
            exclusion_reason=ExclusionReason.NO_PREDICTION,
            evaluated_days=0,
            cycle_days=cycle_days,
            reference_count=0,
        )
    covered = Decimal(evaluated) / Decimal(cycle_days) >= MINIMUM_DAY_COVERAGE
    return BacktestPeriod(
        reference_month=bill.reference_month,
        bill_id=inputs.confirmed_bill.id,
        predicted=predicted_total.quantize(_KWH, rounding=ROUND_HALF_UP),
        actual=actual_total.quantize(_KWH, rounding=ROUND_HALF_UP),
        included=covered,
        exclusion_reason=None if covered else ExclusionReason.LOW_DAY_COVERAGE,
        evaluated_days=evaluated,
        cycle_days=cycle_days,
        reference_count=min(reference_sizes),
    )


@dataclass(frozen=True, slots=True)
class RealizedSaving:
    reference_month: str
    bill_id: uuid.UUID
    value: Decimal | None
    counts: bool
    lineage_inputs_sha256: str | None = None


def simulate_savings(realized: tuple[RealizedSaving, ...]) -> tuple[BacktestPeriod, ...]:
    """Replay the starting average of the investor panel projection (ADR-079).

    The panel starts its projection from the average realized monthly savings
    of the 12 months ending at the last realized month. Here, the prediction
    for cycle *t* is that average over months strictly before *t* (a month
    with two reports counts once, the later one wins, as in the panel's
    per-month map), within 12 months of the latest of them. Omitted on
    purpose and documented: the one-month tariff growth (<1%) and, for GD II
    plants, the panel's normalisation of each month to the reference year's
    Fio B share. Realized values come from each month's latest report
    revision, which may have been recalculated after *t*.
    The commissioning month never counts, as in the panel.
    """
    ordered = sorted(realized, key=lambda item: item.reference_month)
    periods: list[BacktestPeriod] = []
    by_month: dict[str, RealizedSaving] = {}
    for item in ordered:
        by_month[item.reference_month] = item
    for item in ordered:
        usable_history = [
            h
            for month, h in sorted(by_month.items())
            if month < item.reference_month and h.counts and h.value is not None
        ]
        prediction: Decimal | None = None
        window: list[RealizedSaving] = []
        if usable_history:
            last = usable_history[-1].reference_month
            window = [
                h
                for h in usable_history
                if months_between(h.reference_month, last) < SAVINGS_REFERENCE_MONTHS
            ]
            prediction = (
                sum((h.value for h in window if h.value is not None), Decimal("0")) / len(window)
            ).quantize(_BRL, rounding=ROUND_HALF_UP)
        if not item.counts:
            reason: ExclusionReason | None = ExclusionReason.COMMISSIONING_MONTH
        elif item.value is None:
            reason = ExclusionReason.NO_ACTUAL
        elif prediction is None:
            reason = ExclusionReason.NO_PREDICTION
        else:
            reason = None
        periods.append(
            BacktestPeriod(
                reference_month=item.reference_month,
                bill_id=item.bill_id,
                predicted=prediction,
                actual=item.value,
                included=reason is None,
                exclusion_reason=reason,
                reference_count=len(window),
                lineage_inputs_sha256=item.lineage_inputs_sha256,
            )
        )
    return tuple(periods)
