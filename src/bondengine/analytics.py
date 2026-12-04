"""Rate-risk measures and exact/approximated yield-shock scenarios."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bondengine.calendar import BusinessCalendar
from bondengine.models import Bond
from bondengine.pricer import _cashflow_amount, _discount, _periods_to_payment, price_bond
from bondengine.schedule import generate_schedule


@dataclass(frozen=True, slots=True)
class RiskMeasures:
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal
    elasticity: Decimal


@dataclass(frozen=True, slots=True)
class ShockScenario:
    shock: Decimal
    exact_price: Decimal
    first_order_price: Decimal
    second_order_price: Decimal


def analytics(
    bond: Bond, yield_rate: Decimal, settlement_date: date, calendar: BusinessCalendar | None = None
) -> RiskMeasures:
    result = price_bond(bond, yield_rate, settlement_date, calendar)
    frequency = Decimal(max(bond.terms.frequency, 1))
    base = Decimal(1) + yield_rate / frequency
    pv_time = Decimal(0)
    convexity_numerator = Decimal(0)
    present_value_total = Decimal(0)
    flows = generate_schedule(bond, calendar)
    first_index = next(
        (index for index, item in enumerate(flows) if item.accrual_end > settlement_date),
        len(flows),
    )
    prefix_periods = [Decimal(0)]
    for item in flows:
        prefix_periods.append(prefix_periods[-1] + item.accrual_fraction * int(frequency))
    for index, flow in enumerate(flows):
        if flow.payment_date <= settlement_date:
            continue
        periods = _periods_to_payment(
            bond, settlement_date, flow, flows, index, first_index, prefix_periods
        )
        pv = _discount(
            _cashflow_amount(bond, settlement_date, flow),
            yield_rate,
            int(frequency),
            periods,
        )
        time = periods / frequency
        present_value_total += pv
        pv_time += time * pv
        convexity_numerator += time * (time + Decimal(1) / frequency) * pv / (base * base)
    macaulay = pv_time / present_value_total
    modified = macaulay / base
    convexity = convexity_numerator / present_value_total
    elasticity = -modified * yield_rate
    return RiskMeasures(
        macaulay_duration=macaulay,
        modified_duration=modified,
        convexity=convexity,
        dv01=modified * result.dirty * Decimal("0.0001"),
        elasticity=elasticity,
    )


def shock_scenarios(
    bond: Bond,
    yield_rate: Decimal,
    settlement_date: date,
    shocks: tuple[Decimal, ...] = (Decimal("0.0001"), Decimal("0.001"), Decimal("0.01")),
    calendar: BusinessCalendar | None = None,
) -> list[ShockScenario]:
    base_price = price_bond(bond, yield_rate, settlement_date, calendar).dirty
    risk = analytics(bond, yield_rate, settlement_date, calendar)
    scenarios: list[ShockScenario] = []
    for shock in shocks:
        for signed_shock in (shock, -shock):
            exact = price_bond(bond, yield_rate + signed_shock, settlement_date, calendar).dirty
            first = base_price * (1 - risk.modified_duration * signed_shock)
            second = base_price * (
                1
                - risk.modified_duration * signed_shock
                + risk.convexity * signed_shock * signed_shock / 2
            )
            scenarios.append(ShockScenario(signed_shock, exact, first, second))
    return scenarios
