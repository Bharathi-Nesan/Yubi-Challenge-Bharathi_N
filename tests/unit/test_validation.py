import json
from datetime import date
from decimal import Decimal

import numpy as np
import pytest

from bondengine.batch import price_batch, vectorized_discount
from bondengine.calendar import BusinessCalendar
from bondengine.curve import YieldCurve
from bondengine.io import load_bonds, load_calendar, load_market, write_csv, write_json
from bondengine.models import (
    Bond,
    InvalidTermSheetError,
    MarketData,
    MarketDataError,
    TermSheet,
)


def valid_terms(**overrides: object) -> TermSheet:
    values: dict[str, object] = {
        "issue_date": date(2024, 1, 1),
        "maturity_date": date(2026, 1, 1),
        "coupon_rate": Decimal("0.04"),
    }
    values.update(overrides)
    return TermSheet(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"coupon_rate": Decimal("NaN")}, "finite"),
        ({"coupon_rate": Decimal("-0.01")}, "non-negative"),
        ({"frequency": 3}, "frequency"),
        ({"frequency": 0, "coupon_rate": Decimal("0.01")}, "zero-coupon"),
        ({"first_coupon_date": date(2024, 1, 1)}, "first_coupon_date"),
        ({"last_coupon_date": date(2026, 1, 1)}, "last_coupon_date"),
        (
            {"first_coupon_date": date(2024, 6, 1), "last_coupon_date": date(2024, 5, 1)},
            "precede",
        ),
        ({"ex_coupon_days": -1}, "ex_coupon_days"),
        ({"business_day_convention": "Bad Rule"}, "business-day"),
    ],
)
def test_invalid_term_sheet_fields(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(InvalidTermSheetError, match=message):
        valid_terms(**overrides)


def test_invalid_bond_identity_and_face() -> None:
    terms = valid_terms()
    with pytest.raises(InvalidTermSheetError, match="identifier"):
        Bond(" ", terms)
    with pytest.raises(InvalidTermSheetError, match="face must be finite"):
        Bond("X", terms, Decimal("Infinity"))
    with pytest.raises(InvalidTermSheetError, match="face must be positive"):
        Bond("X", terms, Decimal(0))


@pytest.mark.parametrize(
    ("tenors", "rates", "message"),
    [
        ((Decimal("1"),), (), "equal non-zero"),
        ((Decimal(0),), (Decimal("0.02"),), "positive"),
        ((Decimal("2"), Decimal("1")), (Decimal("0.02"), Decimal("0.03")), "increasing"),
        ((Decimal("NaN"),), (Decimal("0.02"),), "finite"),
    ],
)
def test_market_curve_validation(
    tenors: tuple[Decimal, ...], rates: tuple[Decimal, ...], message: str
) -> None:
    with pytest.raises(MarketDataError, match=message):
        MarketData(date(2024, 1, 1), date(2024, 1, 1), curve_tenors=tenors, curve_rates=rates)


def test_market_validation_rejects_flat_nonfinite_and_bad_dates() -> None:
    with pytest.raises(MarketDataError, match="cannot precede"):
        MarketData(date(2024, 1, 2), date(2024, 1, 1))
    with pytest.raises(MarketDataError, match="flat yields"):
        MarketData(
            date(2024, 1, 1),
            date(2024, 1, 1),
            flat_yields={"X": Decimal("Infinity")},
        )


def test_curve_interpolation_endpoint_extrapolation_and_invalid_curve() -> None:
    curve = YieldCurve((Decimal("1"), Decimal("3")), (Decimal("0.02"), Decimal("0.04")))
    assert curve.zero_rate(Decimal("0.5")) == Decimal("0.02")
    assert curve.zero_rate(Decimal("5")) == Decimal("0.04")
    with pytest.raises(MarketDataError, match="finite"):
        YieldCurve((Decimal("1"),), (Decimal("NaN"),))


def test_calendar_conventions_and_unknown_value() -> None:
    calendar = BusinessCalendar([date(2024, 5, 27)])
    assert calendar.adjust(date(2024, 5, 26), "Following") == date(2024, 5, 28)
    assert calendar.adjust(date(2024, 5, 26), "Preceding") == date(2024, 5, 24)
    assert calendar.adjust(date(2024, 5, 24), "Unadjusted") == date(2024, 5, 24)
    with pytest.raises(ValueError, match="unknown business-day"):
        calendar.adjust(date(2024, 5, 24), "Unknown")


def test_batch_empty_missing_yield_invalid_settlement_and_vector_errors() -> None:
    assert price_batch([], {}, date(2024, 1, 1)) == ([], [])
    bond = Bond("X", valid_terms())
    valid, errors = price_batch([bond], {}, date(2024, 2, 1))
    assert not valid and errors[0].identifier == "X"
    valid, errors = price_batch([bond], {"X": Decimal("0.04")}, date(2027, 1, 1))
    assert not valid and errors[0].identifier == "X"
    valid, errors = price_batch([bond], {"X": Decimal("-2")}, date(2024, 2, 1))
    assert not valid and errors[0].identifier == "X"
    with pytest.raises(ValueError, match="same shape"):
        vectorized_discount(np.ones((1, 2)), np.ones((1, 3)), np.array([0.03]), 2)
    with pytest.raises(ValueError, match="negative coupon frequency"):
        vectorized_discount(np.ones((1, 1)), np.ones((1, 1)), np.array([-2.0]), 2)
    assert (
        vectorized_discount(np.array([[10.0, 100.0]]), np.array([[1.0, 2.0]]), np.array([0.05]), 1)[
            0
        ]
        > 0
    )


def test_loaders_reject_bad_schema_values_and_files(tmp_path) -> None:
    missing_columns = tmp_path / "missing.csv"
    missing_columns.write_text("id,coupon_rate\nX,0.05\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing columns"):
        load_bonds(missing_columns)

    malformed_bond = tmp_path / "malformed.csv"
    malformed_bond.write_text(
        "id,issue_date,maturity_date,coupon_rate,frequency\nX,nope,2026-01-01,0.05,2\n",
        encoding="utf-8",
    )
    bonds, errors = load_bonds(malformed_bond)
    assert not bonds and len(errors) == 1

    market_path = tmp_path / "bad_market.json"
    market_path.write_text("{", encoding="utf-8")
    with pytest.raises(MarketDataError, match="invalid market"):
        load_market(market_path)

    market_path.write_text(
        json.dumps(
            {
                "as_of": "2024-01-01",
                "settlement_date": "2024-01-02",
                "flat_yields": {"X": "NaN"},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(MarketDataError, match="finite"):
        load_market(market_path)

    market_path.write_text(
        json.dumps(
            {
                "as_of": "2024-01-01",
                "settlement_date": "2024-01-02",
                "curve": {"tenors": ["1"], "zero_rates": []},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(MarketDataError, match="equal non-zero"):
        load_market(market_path)

    market_path.write_text(
        json.dumps(
            {
                "as_of": "2024-01-01",
                "settlement_date": "2024-01-02",
                "flat_yields": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(MarketDataError, match="JSON object"):
        load_market(market_path)


def test_calendar_loader_handles_missing_and_invalid_csv(tmp_path) -> None:
    assert load_calendar(None).is_business_day(date(2024, 1, 1))
    assert load_calendar(tmp_path / "absent.csv").is_business_day(date(2024, 1, 1))
    missing_header = tmp_path / "wrong.csv"
    missing_header.write_text("holiday\n2024-01-01\n", encoding="utf-8")
    with pytest.raises(ValueError, match="date.*column"):
        load_calendar(missing_header)
    invalid_date = tmp_path / "bad.csv"
    invalid_date.write_text("date\nnot-a-date\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid holiday"):
        load_calendar(invalid_date)


def test_csv_and_json_writers_create_parent_directories(tmp_path) -> None:
    csv_path = tmp_path / "nested" / "rows.csv"
    json_path = tmp_path / "nested" / "payload.json"
    write_csv(csv_path, [{"value": "ok"}], ["value"])
    write_json(json_path, {"status": "ok"})
    assert csv_path.read_text(encoding="utf-8").splitlines() == ["value", "ok"]
    assert json.loads(json_path.read_text(encoding="utf-8")) == {"status": "ok"}
