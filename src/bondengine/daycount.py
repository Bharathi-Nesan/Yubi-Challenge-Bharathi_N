"""Day-count convention registry and implementations."""

from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date
from decimal import Decimal

DayCount = Callable[..., Decimal]
REGISTRY: dict[str, DayCount] = {}


def register(name: str) -> Callable[[DayCount], DayCount]:
    """Register a convention by its canonical display name."""

    def decorator(function: DayCount) -> DayCount:
        REGISTRY[name.upper()] = function
        return function

    return decorator


@register("30/360")
def thirty_360_us(start: date, end: date) -> Decimal:
    start_last_february = start.month == 2 and start.day == calendar.monthrange(start.year, 2)[1]
    end_last_february = end.month == 2 and end.day == calendar.monthrange(end.year, 2)[1]
    d1 = 30 if start_last_february else min(start.day, 30)
    d2 = end.day
    if start_last_february and end_last_february:
        d2 = 30
    elif d2 == 31 and d1 == 30:
        d2 = 30
    return Decimal(360 * (end.year - start.year) + 30 * (end.month - start.month) + d2 - d1) / 360


@register("30E/360")
def thirty_e_360(start: date, end: date) -> Decimal:
    d1, d2 = min(start.day, 30), min(end.day, 30)
    days = 360 * (end.year - start.year) + 30 * (end.month - start.month) + d2 - d1
    return Decimal(days) / 360


@register("ACT/360")
def act_360(start: date, end: date) -> Decimal:
    return Decimal((end - start).days) / 360


@register("ACT/365F")
def act_365f(start: date, end: date) -> Decimal:
    return Decimal((end - start).days) / 365


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


@register("ACT/ACT-ISDA")
def act_act_isda(start: date, end: date) -> Decimal:
    if end < start:
        return -act_act_isda(end, start)
    if start == end:
        return Decimal(0)
    total = Decimal(0)
    cursor = start
    while cursor.year < end.year:
        year_end = date(cursor.year + 1, 1, 1)
        total += Decimal((year_end - cursor).days) / (366 if _is_leap(cursor.year) else 365)
        cursor = year_end
    total += Decimal((end - cursor).days) / (366 if _is_leap(cursor.year) else 365)
    return total


def _shift_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    last_day = calendar.monthrange(year, month)[1]
    source_is_eom = day.day == calendar.monthrange(day.year, day.month)[1]
    target_day = last_day if source_is_eom else min(day.day, last_day)
    return date(year, month, target_day)


@register("ACT/ACT-ICMA")
def act_act_icma(
    start: date,
    end: date,
    reference_start: date | None = None,
    reference_end: date | None = None,
    frequency: int = 2,
) -> Decimal:
    """Actual/Actual ICMA using the supplied regular reference period."""
    if end < start:
        return -act_act_icma(end, start, reference_start, reference_end, frequency)
    if start == end:
        return Decimal(0)
    if frequency <= 0:
        raise ValueError("ACT/ACT-ICMA requires a positive coupon frequency")
    reference_start = reference_start or start
    reference_end = reference_end or end
    if reference_end <= reference_start:
        raise ValueError("ACT/ACT-ICMA reference period must be positive")
    months = 12 // frequency
    while start < reference_start:
        reference_end = reference_start
        reference_start = _shift_months(reference_start, -months)
    while start >= reference_end:
        reference_start = reference_end
        reference_end = _shift_months(reference_end, months)
    total = Decimal(0)
    cursor = start
    while cursor < end:
        if cursor >= reference_end:
            reference_start = reference_end
            reference_end = _shift_months(reference_end, months)
        period_days = Decimal((reference_end - reference_start).days)
        segment_end = min(end, reference_end)
        total += Decimal((segment_end - cursor).days) / (period_days * frequency)
        cursor = segment_end
    return total


def year_fraction(
    start: date,
    end: date,
    convention: str,
    reference_start: date | None = None,
    reference_end: date | None = None,
    frequency: int = 2,
) -> Decimal:
    """Return a signed year fraction using a registered convention."""
    key = normalize_convention(convention)
    try:
        fn = REGISTRY[key]
    except KeyError as exc:
        raise ValueError(f"unknown day-count convention: {convention}") from exc
    if key == "ACT/ACT-ICMA":
        return act_act_icma(start, end, reference_start, reference_end, frequency)
    return fn(start, end)


def normalize_convention(convention: str) -> str:
    """Resolve standard display-name aliases to a registered key."""
    key = convention.upper().replace(" (US/BOND BASIS)", "")
    aliases = {
        "30/360-US": "30/360",
        "30/360-BOND BASIS": "30/360",
        "ACT/ACT (ICMA)": "ACT/ACT-ICMA",
        "ACT/ACT(ICMA)": "ACT/ACT-ICMA",
        "ACT/ACT (ISDA)": "ACT/ACT-ISDA",
        "ACT/ACT(ISDA)": "ACT/ACT-ISDA",
    }
    key = aliases.get(key, key)
    if key not in REGISTRY:
        raise ValueError(f"unknown day-count convention: {convention}")
    return key
