from datetime import date
from decimal import Decimal

import pytest

from bondengine.calendar import BusinessCalendar
from bondengine.daycount import year_fraction
from bondengine.models import Bond, InvalidTermSheetError, TermSheet
from bondengine.pricer import price_bond, yield_from_price
from bondengine.schedule import generate_schedule


def test_february_end_us_30_360_rule() -> None:
    assert year_fraction(date(2024, 2, 29), date(2024, 3, 31), "30/360") == Decimal(30) / 360
    assert year_fraction(date(2024, 2, 29), date(2024, 3, 31), "30E/360") == Decimal(31) / 360


def test_leap_day_eom_schedule_is_stable() -> None:
    bond = Bond(
        "LEAP",
        TermSheet(
            date(2024, 2, 29),
            date(2026, 2, 28),
            Decimal("0.04"),
            frequency=2,
            day_count="ACT/ACT-ICMA",
            end_of_month=True,
            business_day_convention="Unadjusted",
        ),
    )
    flows = generate_schedule(bond)
    assert flows[0].accrual_start == date(2024, 2, 29)
    assert flows[0].accrual_end == date(2024, 8, 31)
    assert flows[-1].payment_date == date(2026, 2, 28)


def test_odd_last_coupon_is_respected() -> None:
    bond = Bond(
        "ODD",
        TermSheet(
            date(2024, 1, 1),
            date(2026, 10, 1),
            Decimal("0.06"),
            frequency=2,
            last_coupon_date=date(2026, 7, 1),
            business_day_convention="Unadjusted",
        ),
    )
    flows = generate_schedule(bond)
    assert flows[-2].accrual_end == date(2026, 7, 1)
    assert flows[-1].accrual_start == date(2026, 7, 1)
    assert flows[-1].principal == Decimal("100")


def test_long_first_stub_splits_act_act_icma_reference_periods() -> None:
    bond = Bond(
        "LONGSTUB",
        TermSheet(
            date(2023, 7, 31),
            date(2026, 7, 31),
            Decimal("0.06"),
            frequency=2,
            day_count="ACT/ACT-ICMA",
            first_coupon_date=date(2024, 7, 31),
            end_of_month=True,
            business_day_convention="Unadjusted",
        ),
    )
    flows = generate_schedule(bond)
    assert flows[0].accrual_end == date(2024, 7, 31)
    assert flows[0].accrual_fraction == Decimal("1")
    assert len({flow.accrual_end for flow in flows}) == len(flows)


def test_modified_following_crosses_month_backwards() -> None:
    calendar = BusinessCalendar([date(2024, 3, 29)])
    assert calendar.adjust(date(2024, 3, 31), "Modified Following") == date(2024, 3, 28)


@pytest.mark.parametrize("rate", [Decimal("-0.01"), Decimal("0"), Decimal("1.5")])
def test_negative_zero_and_high_yields_are_supported(rate: Decimal) -> None:
    bond = Bond(
        "RATE",
        TermSheet(date(2024, 1, 1), date(2025, 1, 1), Decimal("0.5"), frequency=2),
    )
    result = price_bond(bond, rate, date(2024, 1, 1))
    assert result.dirty > 0
    recovered = yield_from_price(bond, result.dirty, date(2024, 1, 1))
    assert abs(recovered - rate) < Decimal("1e-10")


def test_one_day_before_maturity_and_100_year_bond() -> None:
    short = Bond(
        "SHORT",
        TermSheet(date(2024, 1, 1), date(2025, 1, 1), Decimal("0.03"), frequency=1),
    )
    assert price_bond(short, Decimal("0.03"), date(2024, 12, 31)).dirty > 0
    long = Bond(
        "LONG",
        TermSheet(date(2024, 1, 1), date(2124, 1, 1), Decimal("0.04"), frequency=2),
    )
    assert price_bond(long, Decimal("0.04"), date(2024, 1, 1)).dirty > 0


def test_settlement_after_preceding_adjusted_redemption_is_rejected() -> None:
    bond = Bond(
        "PREPAID",
        TermSheet(
            date(2024, 1, 1),
            date(2025, 1, 5),
            Decimal(0),
            frequency=0,
            business_day_convention="Preceding",
        ),
    )
    with pytest.raises(ValueError, match="final adjusted payment"):
        price_bond(bond, Decimal("0.02"), date(2025, 1, 4))


def test_invalid_settlement_and_convention_raise_domain_error() -> None:
    with pytest.raises(InvalidTermSheetError, match="settlement_date"):
        price_bond(
            Bond("X", TermSheet(date(2024, 1, 1), date(2025, 1, 1), Decimal("0.02"))),
            Decimal("0.02"),
            date(2025, 1, 1),
        )
    with pytest.raises(InvalidTermSheetError, match="unknown day-count"):
        TermSheet(date(2024, 1, 1), date(2025, 1, 1), Decimal("0.02"), day_count="invalid")
