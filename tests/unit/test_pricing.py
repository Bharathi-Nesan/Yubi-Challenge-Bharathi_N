from datetime import date
from decimal import Decimal

import pytest

from bondengine.analytics import analytics, shock_scenarios
from bondengine.curve import YieldCurve
from bondengine.models import Bond, ConvergenceError, TermSheet
from bondengine.pricer import price_bond, price_from_curve, yield_from_price


def fixed_bond(
    coupon: str = "0.05",
    frequency: int = 2,
    maturity: date = date(2029, 1, 31),
    day_count: str = "30/360",
    business_day_convention: str = "Following",
) -> Bond:
    return Bond(
        "TEST",
        TermSheet(
            issue_date=date(2024, 1, 31),
            maturity_date=maturity,
            coupon_rate=Decimal(coupon),
            frequency=frequency,
            day_count=day_count,
            end_of_month=True,
            business_day_convention=business_day_convention,
        ),
    )


def test_price_round_trip_and_clean_dirty_identity() -> None:
    bond = fixed_bond()
    settlement = date(2025, 4, 15)
    original_yield = Decimal("0.0425")
    result = price_bond(bond, original_yield, settlement)
    assert result.dirty == result.clean + result.accrued
    solved = yield_from_price(bond, result.dirty, settlement)
    assert abs(solved - original_yield) < Decimal("1e-10")


def test_clean_price_yield_solve_and_ex_coupon_accrual() -> None:
    bond = Bond(
        "EX",
        TermSheet(
            date(2024, 1, 1),
            date(2025, 1, 1),
            Decimal("0.05"),
            frequency=1,
            day_count="ACT/365F",
            business_day_convention="Unadjusted",
            ex_coupon_days=7,
        ),
    )
    settlement = date(2024, 12, 26)
    result = price_bond(bond, Decimal("0.04"), settlement)
    assert result.accrued < 0
    assert result.clean > result.dirty
    solved = yield_from_price(bond, result.clean, settlement, clean=True)
    assert abs(solved - Decimal("0.04")) < Decimal("1e-10")


def test_par_on_coupon_date_when_coupon_equals_yield() -> None:
    bond = fixed_bond(
        coupon="0.05", maturity=date(2026, 1, 31), business_day_convention="Unadjusted"
    )
    result = price_bond(bond, Decimal("0.05"), date(2025, 1, 31))
    assert abs(result.dirty - bond.face) < Decimal("1e-11")
    assert result.accrued == 0


def test_zero_coupon_duration_is_time_to_maturity() -> None:
    bond = fixed_bond(coupon="0", frequency=0, maturity=date(2029, 1, 31))
    settlement = date(2024, 1, 31)
    risk = analytics(bond, Decimal("0.04"), settlement)
    assert abs(risk.macaulay_duration - Decimal("5")) < Decimal("1e-24")
    assert risk.convexity > 0


def test_yield_price_is_decreasing_and_risk_measures_positive() -> None:
    bond = fixed_bond()
    settlement = date(2024, 7, 31)
    lower = price_bond(bond, Decimal("0.03"), settlement).dirty
    higher = price_bond(bond, Decimal("0.04"), settlement).dirty
    assert lower > higher
    risk = analytics(bond, Decimal("0.04"), settlement)
    assert risk.modified_duration > 0
    assert risk.convexity > 0
    assert risk.dv01 > 0


def test_curve_prices_by_interpolated_zero_rates() -> None:
    bond = fixed_bond()
    curve = YieldCurve((Decimal("1"), Decimal("5")), (Decimal("0.03"), Decimal("0.04")))
    result = price_from_curve(bond, curve, date(2024, 1, 31))
    assert result.dirty > 0
    assert result.dirty == result.clean + result.accrued
    assert curve.zero_rate(Decimal("3")) == Decimal("0.035")


def test_newton_solver_falls_back_to_bisection() -> None:
    bond = fixed_bond(maturity=date(2074, 1, 31))
    settlement = date(2024, 1, 31)
    expected = Decimal("0.047")
    target = price_bond(bond, expected, settlement).dirty
    diagnostics: dict[str, int] = {}
    solved = yield_from_price(
        bond,
        target,
        settlement,
        initial_guess=Decimal("10"),
        max_iterations=1,
        diagnostics=diagnostics,
    )
    assert abs(solved - expected) < Decimal("1e-10")
    assert diagnostics["newton_iterations"] == 1
    assert diagnostics["bisection_iterations"] > 0


def test_invalid_newton_start_still_uses_bracketed_fallback() -> None:
    bond = fixed_bond(maturity=date(2027, 1, 31))
    settlement = date(2024, 1, 31)
    target = price_bond(bond, Decimal("0.03"), settlement).dirty
    diagnostics: dict[str, int] = {}
    solved = yield_from_price(
        bond,
        target,
        settlement,
        initial_guess=Decimal("-2"),
        diagnostics=diagnostics,
    )
    assert abs(solved - Decimal("0.03")) < Decimal("1e-10")
    assert diagnostics["newton_iterations"] == 1


def test_price_and_yield_solver_reject_invalid_numeric_inputs() -> None:
    bond = fixed_bond()
    settlement = date(2024, 1, 31)
    with pytest.raises(ValueError, match="yield_rate must be finite"):
        price_bond(bond, Decimal("NaN"), settlement)
    with pytest.raises(ValueError, match="greater than"):
        price_bond(bond, Decimal("-2"), settlement)
    with pytest.raises(ConvergenceError, match="finite and positive"):
        yield_from_price(bond, Decimal(0), settlement)
    with pytest.raises(ValueError, match="tolerance"):
        yield_from_price(bond, Decimal(100), settlement, tolerance=Decimal(0))


def test_clean_yield_solver_rejects_unattainable_target() -> None:
    bond = fixed_bond(maturity=date(2026, 1, 31))
    with pytest.raises(ConvergenceError, match="maximum price"):
        yield_from_price(bond, Decimal("1e100"), date(2024, 1, 31))


def test_shock_scenarios_include_exact_reprices() -> None:
    results = shock_scenarios(fixed_bond(), Decimal("0.04"), date(2024, 1, 31), (Decimal("0.001"),))
    assert len(results) == 2
    assert results[0].exact_price != results[0].first_order_price


def test_second_order_error_shrinks_with_shock_size() -> None:
    bond = fixed_bond()
    settlement = date(2024, 1, 31)
    large = shock_scenarios(bond, Decimal("0.04"), settlement, (Decimal("0.01"),))[0]
    small = shock_scenarios(bond, Decimal("0.04"), settlement, (Decimal("0.001"),))[0]
    assert abs(small.exact_price - small.second_order_price) < abs(
        large.exact_price - large.second_order_price
    )


def test_price_equals_discounted_cash_flow_sum() -> None:
    bond = fixed_bond(
        coupon="0.05",
        maturity=date(2026, 1, 31),
        business_day_convention="Unadjusted",
    )
    yield_rate = Decimal("0.05")
    result = price_bond(bond, yield_rate, date(2024, 1, 31))
    flows = [
        Decimal("2.5") / (Decimal("1.025") ** 1),
        Decimal("2.5") / (Decimal("1.025") ** 2),
        Decimal("2.5") / (Decimal("1.025") ** 3),
        Decimal("102.5") / (Decimal("1.025") ** 4),
    ]
    assert abs(result.dirty - sum(flows)) < Decimal("1e-10")
