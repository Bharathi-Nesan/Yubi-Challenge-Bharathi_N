"""Seeded, non-sample-specific random bond generation for tests and benchmarks."""

from __future__ import annotations

import calendar
import random
from datetime import date
from decimal import Decimal

from bondengine.models import Bond, TermSheet


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    end = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, end))


def random_bonds(count: int, seed: int = 1729) -> list[Bond]:
    """Create reproducible terms across frequencies, dates, and supported conventions."""
    rng = random.Random(seed)
    conventions = ["30/360", "30E/360", "ACT/360", "ACT/365F", "ACT/ACT-ISDA", "ACT/ACT-ICMA"]
    frequencies = [0, 1, 2, 4, 12]
    bonds: list[Bond] = []
    for index in range(count):
        issue = date(2020, 1, 31)
        frequency = rng.choice(frequencies)
        years = rng.randint(1, 5)
        maturity = _add_months(issue, years * 12)
        coupon = (
            Decimal("0") if frequency == 0 else Decimal(rng.randrange(0, 1201)) / Decimal(10000)
        )
        bonds.append(
            Bond(
                f"R{index:06d}",
                TermSheet(
                    issue_date=issue,
                    maturity_date=maturity,
                    coupon_rate=coupon,
                    frequency=frequency,
                    day_count=rng.choice(conventions),
                    business_day_convention="Unadjusted",
                    end_of_month=True,
                ),
                face=Decimal(rng.choice([100, 1000])),
            )
        )
    return bonds
