"""Decimal reference pricing, accrued interest, and yield solving."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from bondengine.calendar import BusinessCalendar
from bondengine.curve import YieldCurve
from bondengine.daycount import year_fraction
from bondengine.models import Bond, CashFlow, ConvergenceError, InvalidTermSheetError
from bondengine.schedule import generate_schedule

DEFAULT_TOLERANCE = Decimal("1e-12")
_EPSILON = Decimal("1e-18")
_MONEY_QUANTUM = Decimal("0.000000000001")


@dataclass(frozen=True, slots=True)
class PriceResult:
    dirty: Decimal
    clean: Decimal
    accrued: Decimal


def _validate_settlement(bond: Bond, settlement: date) -> None:
    if not bond.terms.issue_date <= settlement < bond.terms.maturity_date:
        raise InvalidTermSheetError("settlement_date must be within [issue_date, maturity_date)")


def _validate_remaining_cashflows(flows: list[CashFlow], settlement: date) -> None:
    if not any(flow.payment_date > settlement for flow in flows):
        raise InvalidTermSheetError(
            "settlement_date is on or after the final adjusted payment date"
        )


def _accrued_interest(bond: Bond, settlement: date, flows: list[CashFlow]) -> Decimal:
    if bond.terms.frequency == 0:
        return Decimal(0)
    for flow in flows:
        if flow.accrual_start <= settlement < flow.accrual_end:
            elapsed = year_fraction(
                flow.accrual_start,
                settlement,
                bond.terms.day_count,
                flow.accrual_start,
                flow.accrual_end,
                bond.terms.frequency,
            )
            accrued = bond.face * bond.terms.coupon_rate * elapsed
            if (
                bond.terms.ex_coupon_days
                and 0 <= (flow.payment_date - settlement).days < bond.terms.ex_coupon_days
            ):
                accrued -= flow.coupon_amount
            return accrued
    return Decimal(0)


def _cashflow_amount(bond: Bond, settlement: date, flow: CashFlow) -> Decimal:
    if (
        bond.terms.ex_coupon_days
        and 0 <= (flow.payment_date - settlement).days < bond.terms.ex_coupon_days
    ):
        return flow.principal
    return flow.amount


def _periods_to_payment(
    bond: Bond,
    settlement: date,
    flow: CashFlow,
    flows: list[CashFlow] | None = None,
    target_index: int | None = None,
    first_index: int | None = None,
    prefix_periods: list[Decimal] | None = None,
) -> Decimal:
    """Measure remaining time in coupon periods, including irregular stub fractions."""
    schedule = flows or generate_schedule(bond)
    if target_index is None:
        target_index = schedule.index(flow)
    frequency = max(bond.terms.frequency, 1)
    if first_index is None:
        first_index = next(
            (index for index, item in enumerate(schedule) if item.accrual_end > settlement),
            len(schedule),
        )
    if first_index > target_index:
        return Decimal(0)
    first = schedule[first_index]
    fraction = year_fraction(
        settlement,
        first.accrual_end,
        bond.terms.day_count,
        first.accrual_start,
        first.accrual_end,
        frequency,
    )
    periods = fraction * frequency
    if prefix_periods is None:
        for item in schedule[first_index + 1 : target_index + 1]:
            periods += item.accrual_fraction * frequency
    else:
        periods += prefix_periods[target_index + 1] - prefix_periods[first_index + 1]
    if flow.payment_date != flow.accrual_end:
        periods += (
            year_fraction(flow.accrual_end, flow.payment_date, bond.terms.day_count) * frequency
        )
    return periods


def _discount(amount: Decimal, rate: Decimal, frequency: int, periods: Decimal) -> Decimal:
    compounding = Decimal(frequency)
    base = Decimal(1) + rate / compounding
    if base <= 0:
        raise ValueError(f"yield {rate} must be greater than {-compounding}")
    return amount / (base**periods)


def price_bond(
    bond: Bond,
    yield_rate: Decimal,
    settlement_date: date | None = None,
    calendar: BusinessCalendar | None = None,
) -> PriceResult:
    """Price a fixed-rate bond at a nominal annual yield compounded by coupon frequency."""
    if not yield_rate.is_finite():
        raise ValueError("yield_rate must be finite")
    settlement = settlement_date or bond.terms.issue_date
    _validate_settlement(bond, settlement)
    flows = generate_schedule(bond, calendar)
    _validate_remaining_cashflows(flows, settlement)
    with localcontext() as context:
        context.prec = 34
        dirty = _dirty_price(bond, yield_rate, settlement, flows)
        accrued = _accrued_interest(bond, settlement, flows)
        dirty = dirty.quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_EVEN)
        accrued = accrued.quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_EVEN)
        return PriceResult(dirty=dirty, clean=dirty - accrued, accrued=accrued)


def _dirty_price(
    bond: Bond, yield_rate: Decimal, settlement: date, flows: list[CashFlow]
) -> Decimal:
    frequency = max(bond.terms.frequency, 1)
    first_index = next(
        (index for index, item in enumerate(flows) if item.accrual_end > settlement), len(flows)
    )
    prefix_periods = [Decimal(0)]
    for item in flows:
        prefix_periods.append(prefix_periods[-1] + item.accrual_fraction * frequency)
    with localcontext() as context:
        context.prec = 34
        return sum(
            (
                _discount(
                    _cashflow_amount(bond, settlement, flow),
                    yield_rate,
                    frequency,
                    _periods_to_payment(
                        bond, settlement, flow, flows, index, first_index, prefix_periods
                    ),
                )
                for index, flow in enumerate(flows)
                if flow.payment_date > settlement
            ),
            Decimal(0),
        )


def price_from_curve(
    bond: Bond,
    curve: YieldCurve,
    settlement_date: date,
    calendar: BusinessCalendar | None = None,
) -> PriceResult:
    """Discount each remaining flow using the interpolated zero rate at its tenor."""
    _validate_settlement(bond, settlement_date)
    flows = generate_schedule(bond, calendar)
    _validate_remaining_cashflows(flows, settlement_date)
    frequency = max(bond.terms.frequency, 1)
    dirty = Decimal(0)
    for flow in flows:
        if flow.payment_date <= settlement_date:
            continue
        tenor = year_fraction(settlement_date, flow.payment_date, "ACT/365F")
        rate = curve.zero_rate(tenor)
        dirty += _discount(
            _cashflow_amount(bond, settlement_date, flow), rate, frequency, tenor * frequency
        )
    accrued = _accrued_interest(bond, settlement_date, flows)
    dirty = dirty.quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_EVEN)
    accrued = accrued.quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_EVEN)
    return PriceResult(dirty=dirty, clean=dirty - accrued, accrued=accrued)


def _dirty_derivative(
    bond: Bond,
    rate: Decimal,
    settlement: date,
    calendar: BusinessCalendar | None,
    flows: list[CashFlow] | None = None,
) -> Decimal:
    flows = flows or generate_schedule(bond, calendar)
    frequency = max(bond.terms.frequency, 1)
    base = Decimal(1) + rate / frequency
    if base <= 0:
        return Decimal(0)
    first_index = next(
        (index for index, item in enumerate(flows) if item.accrual_end > settlement), len(flows)
    )
    prefix_periods = [Decimal(0)]
    for item in flows:
        prefix_periods.append(prefix_periods[-1] + item.accrual_fraction * frequency)
    derivative = Decimal(0)
    for index, flow in enumerate(flows):
        if flow.payment_date <= settlement:
            continue
        periods = _periods_to_payment(
            bond, settlement, flow, flows, index, first_index, prefix_periods
        )
        present_value = _discount(
            _cashflow_amount(bond, settlement, flow), rate, frequency, periods
        )
        derivative -= present_value * periods / (frequency * base)
    return derivative


def yield_from_price(
    bond: Bond,
    target_price: Decimal,
    settlement_date: date,
    clean: bool = False,
    initial_guess: Decimal = Decimal("0.05"),
    tolerance: Decimal = DEFAULT_TOLERANCE,
    max_iterations: int = 100,
    calendar: BusinessCalendar | None = None,
    diagnostics: dict[str, int] | None = None,
) -> Decimal:
    """Solve yield using Newton-Raphson, then a monotone bracketed bisection fallback."""
    _validate_settlement(bond, settlement_date)
    if not target_price.is_finite() or target_price <= 0:
        raise ConvergenceError("target price must be finite and positive")
    if not initial_guess.is_finite():
        raise ValueError("initial_guess must be finite")
    if not tolerance.is_finite() or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive")
    flows = generate_schedule(bond, calendar)
    _validate_remaining_cashflows(flows, settlement_date)
    accrued = _accrued_interest(bond, settlement_date, flows)
    target_dirty = target_price + accrued if clean else target_price

    def residual(rate: Decimal) -> Decimal:
        return _dirty_price(bond, rate, settlement_date, flows) - target_dirty

    rate = initial_guess
    newton_iterations = 0
    for _ in range(max_iterations):
        newton_iterations += 1
        try:
            value = residual(rate)
        except (ValueError, ArithmeticError):
            break
        if abs(value) <= tolerance:
            if diagnostics is not None:
                diagnostics["newton_iterations"] = newton_iterations - 1
                diagnostics["bisection_iterations"] = 0
            return rate
        try:
            derivative = _dirty_derivative(bond, rate, settlement_date, calendar, flows)
        except (ValueError, ArithmeticError):
            break
        if derivative == 0:
            break
        candidate = rate - value / derivative
        if candidate <= Decimal(-max(bond.terms.frequency, 1)) + _EPSILON:
            break
        rate = candidate

    frequency = Decimal(max(bond.terms.frequency, 1))
    low = -frequency + Decimal("1e-16")
    high = max(Decimal("1"), initial_guess, rate)
    try:
        low_value = residual(low)
        high_value = residual(high)
    except (ValueError, ArithmeticError) as exc:
        raise ConvergenceError(f"unable to evaluate yield bracket: {exc}") from exc
    for _ in range(128):
        if high_value <= 0:
            break
        high = high * 2 + 1
        try:
            high_value = residual(high)
        except (ValueError, ArithmeticError) as exc:
            raise ConvergenceError(f"unable to evaluate yield bracket: {exc}") from exc
    else:
        raise ConvergenceError("could not bracket target yield above")
    if low_value < 0:
        raise ConvergenceError("target price exceeds the maximum price in the valid yield domain")
    for bisection_iterations in range(1, max(256, max_iterations * 4) + 1):
        midpoint = (low + high) / 2
        try:
            value = residual(midpoint)
        except (ValueError, ArithmeticError) as exc:
            raise ConvergenceError(f"unable to evaluate yield midpoint: {exc}") from exc
        if abs(value) <= tolerance or high - low <= tolerance:
            if diagnostics is not None:
                diagnostics["newton_iterations"] = newton_iterations
                diagnostics["bisection_iterations"] = bisection_iterations
            return midpoint
        if value > 0:
            low = midpoint
        else:
            high = midpoint
    raise ConvergenceError(
        f"yield solve did not converge within {max_iterations} Newton iterations"
    )
