from datetime import date
from decimal import Decimal

from bondengine.daycount import year_fraction


def test_isda_published_actual_actual_example() -> None:
    # ISDA, "Actual/Actual Day Count Fraction" (1999), 10% on GBP 10,000,
    # 1 July 2023–1 July 2024: (184/365 + 182/366) gives GBP 1,001.38.
    # https://www.isda.org/a/pIJEE/The-Actual-Actual-Day-Count-Fraction-1999.pdf
    fraction = year_fraction(date(2023, 7, 1), date(2024, 7, 1), "ACT/ACT-ISDA")
    interest = Decimal("10000") * Decimal("0.10") * fraction
    assert abs(interest - Decimal("1001.38")) < Decimal("0.01")
