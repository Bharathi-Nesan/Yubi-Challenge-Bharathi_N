import random
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from benchmarks.generate import random_bonds
from bondengine.analytics import analytics
from bondengine.models import Bond, TermSheet
from bondengine.pricer import price_bond, yield_from_price


def test_seeded_thousand_bond_pricing_invariants() -> None:
    bonds = random_bonds(1000, seed=8675309)
    rng = random.Random(20240517)
    for bond in bonds:
        rate = Decimal(rng.randrange(-100, 1501)) / Decimal(10000)
        result = price_bond(bond, rate, bond.terms.issue_date)
        assert result.dirty == result.clean + result.accrued
        recovered = yield_from_price(bond, result.dirty, bond.terms.issue_date)
        assert abs(recovered - rate) < Decimal("1e-10")
        risk = analytics(bond, rate, bond.terms.issue_date)
        assert risk.convexity > 0
        assert (
            price_bond(bond, rate + Decimal("0.0001"), bond.terms.issue_date).dirty < result.dirty
        )

        if bond.terms.frequency:
            settlement = bond.terms.issue_date + timedelta(days=30)
            accrued_result = price_bond(bond, rate, settlement)
            if bond.terms.coupon_rate == 0:
                assert accrued_result.accrued == 0
            else:
                assert (
                    Decimal(0)
                    <= accrued_result.accrued
                    < (bond.face * bond.terms.coupon_rate / bond.terms.frequency)
                )


@settings(max_examples=40, deadline=None, derandomize=True)
@given(
    coupon=st.decimals(min_value="0", max_value="0.12", places=4, allow_nan=False),
    years=st.integers(min_value=1, max_value=20),
    rate=st.decimals(min_value="-0.01", max_value="0.15", places=4, allow_nan=False),
    frequency=st.sampled_from([1, 2, 4, 12]),
)
def test_hypothesis_round_trip(coupon: Decimal, years: int, rate: Decimal, frequency: int) -> None:
    bond = Bond(
        "PROPERTY",
        TermSheet(
            date(2020, 1, 31),
            date(2020 + years, 1, 31),
            coupon,
            frequency=frequency,
            day_count="30/360",
            business_day_convention="Unadjusted",
        ),
    )
    result = price_bond(bond, rate, bond.terms.issue_date)
    solved = yield_from_price(bond, result.dirty, bond.terms.issue_date)
    assert abs(solved - rate) < Decimal("1e-10")
