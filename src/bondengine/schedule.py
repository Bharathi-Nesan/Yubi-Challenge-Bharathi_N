"""Backward-generated coupon schedules."""

from __future__ import annotations

import calendar as month_calendar
from datetime import date
from decimal import Decimal

from bondengine.calendar import BusinessCalendar
from bondengine.daycount import year_fraction
from bondengine.models import Bond, CashFlow, InvalidTermSheetError


def _add_months(day: date, months: int, eom: bool) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    month += 1
    last = month_calendar.monthrange(year, month)[1]
    target_day = (
        last
        if eom and day.day == month_calendar.monthrange(day.year, day.month)[1]
        else min(day.day, last)
    )
    return date(year, month, target_day)


def coupon_dates(bond: Bond) -> list[date]:
    """Return unadjusted coupon dates generated backward from maturity."""
    terms = bond.terms
    if terms.frequency == 0:
        return [terms.maturity_date]
    step = 12 // terms.frequency
    dates = [terms.maturity_date]
    cursor = terms.maturity_date
    if terms.last_coupon_date is not None:
        dates.append(terms.last_coupon_date)
        cursor = terms.last_coupon_date
    while True:
        previous = _add_months(cursor, -step, terms.end_of_month)
        if terms.first_coupon_date is not None and previous <= terms.first_coupon_date:
            if dates[-1] != terms.first_coupon_date:
                dates.append(terms.first_coupon_date)
            break
        if previous <= terms.issue_date:
            break
        dates.append(previous)
        cursor = previous
    dates.reverse()
    return dates


def generate_schedule(bond: Bond, calendar: BusinessCalendar | None = None) -> list[CashFlow]:
    """Build coupon/principal cash flows; accrual dates remain unadjusted."""
    terms = bond.terms
    calendar = calendar or BusinessCalendar()
    dates = coupon_dates(bond)
    if dates[0] != terms.issue_date and terms.frequency:
        dates.insert(0, terms.issue_date)
    flows: list[CashFlow] = []
    for index, end in enumerate(dates[1:] if terms.frequency else dates):
        start = dates[index] if terms.frequency else terms.issue_date
        reference_start, reference_end = start, end
        if terms.frequency and terms.day_count.upper().replace(" ", "") in {
            "ACT/ACT-ICMA",
            "ACT/ACT(ICMA)",
        }:
            step = 12 // terms.frequency
            if start == terms.issue_date and start != _add_months(end, -step, terms.end_of_month):
                reference_start = _add_months(end, -step, terms.end_of_month)
            elif end == terms.maturity_date and terms.last_coupon_date is not None:
                reference_end = _add_months(start, step, terms.end_of_month)
        fraction = year_fraction(
            start, end, terms.day_count, reference_start, reference_end, max(terms.frequency, 1)
        )
        coupon = bond.face * terms.coupon_rate * fraction
        principal = bond.face if end == terms.maturity_date else Decimal(0)
        payment = calendar.adjust(end, terms.business_day_convention)
        flows.append(CashFlow(payment, start, end, fraction, coupon, principal))
    if not flows:
        raise InvalidTermSheetError("schedule did not produce a valid maturity cash flow")
    return flows
