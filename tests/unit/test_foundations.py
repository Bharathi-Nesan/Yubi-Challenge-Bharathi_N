from datetime import date
from decimal import Decimal

import pytest

from bondengine.calendar import BusinessCalendar
from bondengine.daycount import year_fraction
from bondengine.models import Bond, InvalidTermSheetError, TermSheet
from bondengine.schedule import generate_schedule


def make_bond(**overrides: object) -> Bond:
    values = {
        "issue_date": date(2024, 1, 31),
        "maturity_date": date(2025, 1, 31),
        "coupon_rate": Decimal("0.06"),
        "frequency": 2,
        "day_count": "ACT/360",
        "end_of_month": True,
    }
    values.update(overrides)
    return Bond("TEST", TermSheet(**values))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("30/360", Decimal(1)),
        ("30E/360", Decimal(1)),
        ("ACT/360", Decimal(366) / Decimal(360)),
        ("ACT/365F", Decimal(366) / Decimal(365)),
    ],
)
def test_day_count_values(name: str, expected: Decimal) -> None:
    assert year_fraction(date(2024, 1, 1), date(2025, 1, 1), name) == expected


def test_act_act_isda_splits_leap_years() -> None:
    # ISDA, "Actual/Actual Day Count Fraction" (1999), example: 184/365 + 182/366.
    # https://www.isda.org/a/pIJEE/The-Actual-Actual-Day-Count-Fraction-1999.pdf
    result = year_fraction(date(2023, 7, 1), date(2024, 7, 1), "ACT/ACT-ISDA")
    assert result == Decimal(184) / 365 + Decimal(182) / 366


def test_act_act_icma_regular_semiannual_period_is_half_year() -> None:
    assert year_fraction(
        date(2024, 1, 31),
        date(2024, 7, 31),
        "ACT/ACT (ICMA)",
        date(2024, 1, 31),
        date(2024, 7, 31),
        2,
    ) == Decimal("0.5")


def test_convention_registry_accepts_extensions() -> None:
    from bondengine.daycount import register

    @register("TEST-DAYS")
    def test_days(start: date, end: date) -> Decimal:
        return Decimal((end - start).days)

    assert year_fraction(date(2024, 1, 1), date(2024, 1, 3), "TEST-DAYS") == 2


def test_unknown_day_count_fails_explicitly() -> None:
    with pytest.raises(ValueError, match="unknown day-count"):
        year_fraction(date(2024, 1, 1), date(2024, 2, 1), "UNKNOWN")


def test_modified_following_does_not_cross_month() -> None:
    calendar = BusinessCalendar([date(2024, 3, 29)])
    assert calendar.adjust(date(2024, 3, 31), "Modified Following") == date(2024, 3, 28)


def test_schedule_is_generated_backward_and_pays_principal_at_maturity() -> None:
    flows = generate_schedule(make_bond())
    assert [(flow.accrual_start, flow.accrual_end) for flow in flows] == [
        (date(2024, 1, 31), date(2024, 7, 31)),
        (date(2024, 7, 31), date(2025, 1, 31)),
    ]
    assert flows[-1].principal == Decimal("100")


def test_invalid_terms_are_rejected() -> None:
    with pytest.raises(InvalidTermSheetError, match="maturity_date"):
        TermSheet(date(2024, 1, 1), date(2024, 1, 1), Decimal("0.05"))
