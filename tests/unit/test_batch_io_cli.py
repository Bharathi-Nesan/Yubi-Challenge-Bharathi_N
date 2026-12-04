import csv
import json
from datetime import date
from decimal import Decimal

import pytest

from bondengine.batch import price_batch
from bondengine.cli import run_price
from bondengine.io import load_bonds, load_calendar, load_market
from bondengine.models import Bond, MarketDataError, TermSheet
from bondengine.pricer import price_bond


def simple_bond(identifier: str = "B1") -> Bond:
    return Bond(
        identifier,
        TermSheet(
            issue_date=date(2024, 1, 1),
            maturity_date=date(2026, 1, 1),
            coupon_rate=Decimal("0.04"),
            frequency=2,
            day_count="30/360",
            business_day_convention="Unadjusted",
        ),
    )


def test_batch_matches_decimal_scalar_path() -> None:
    bonds = [simple_bond("B1"), simple_bond("B2")]
    rates = {"B1": Decimal("0.035"), "B2": Decimal("0.05")}
    batch, errors = price_batch(bonds, rates, date(2024, 3, 1))
    assert not errors
    for bond, item in zip(bonds, batch, strict=True):
        scalar = price_bond(bond, rates[bond.identifier], date(2024, 3, 1))
        assert abs(Decimal(str(item.dirty)) - scalar.dirty) <= Decimal("1e-9")


def test_batch_uses_decimal_guard_for_large_notional() -> None:
    bond = simple_bond()
    large = Bond(bond.identifier, bond.terms, face=Decimal("1000000"))
    rate = Decimal("0.035")
    batch, errors = price_batch([large], {large.identifier: rate}, date(2024, 3, 1))
    scalar = price_bond(large, rate, date(2024, 3, 1))
    assert not errors
    assert abs(Decimal(str(batch[0].dirty)) - scalar.dirty) <= Decimal("1e-9")


def test_batch_reports_bad_rows_without_losing_valid_bond() -> None:
    valid = simple_bond()
    invalid = Bond(
        "BAD",
        TermSheet(date(2024, 1, 1), date(2026, 1, 1), Decimal("0.04")),
    )
    results, errors = price_batch(
        [valid, invalid], {"B1": Decimal("0.04"), "BAD": Decimal("-2")}, date(2024, 2, 1)
    )
    assert [item.identifier for item in results] == ["B1"]
    assert [item.identifier for item in errors] == ["BAD"]


def test_csv_loader_skips_and_reports_invalid_row(tmp_path) -> None:
    path = tmp_path / "bonds.csv"
    path.write_text(
        "id,issue_date,maturity_date,coupon_rate,frequency\n"
        "GOOD,2024-01-01,2026-01-01,0.04,2\n"
        "BAD,2025-01-01,2024-01-01,0.04,2\n",
        encoding="utf-8",
    )
    bonds, errors = load_bonds(path)
    assert [bond.identifier for bond in bonds] == ["GOOD"]
    assert len(errors) == 1
    assert errors[0]["row"] == "3"


def test_csv_loader_rejects_duplicate_identifiers(tmp_path) -> None:
    path = tmp_path / "duplicate.csv"
    path.write_text(
        "id,issue_date,maturity_date,coupon_rate,frequency\n"
        "SAME,2024-01-01,2026-01-01,0.04,2\n"
        "SAME,2024-01-01,2027-01-01,0.05,2\n",
        encoding="utf-8",
    )
    bonds, errors = load_bonds(path)
    assert len(bonds) == 1
    assert "duplicate bond identifier" in errors[0]["error"]


def test_market_loader_rejects_stale_data(tmp_path) -> None:
    path = tmp_path / "market.json"
    path.write_text(
        json.dumps({"as_of": "2024-01-01", "settlement_date": "2024-01-20", "flat_yields": {}}),
        encoding="utf-8",
    )
    with pytest.raises(MarketDataError, match="stale"):
        load_market(path)


def test_holiday_csv_is_loaded(tmp_path) -> None:
    path = tmp_path / "holidays.csv"
    path.write_text("date,name\n2024-01-01,Holiday\n", encoding="utf-8")
    assert not load_calendar(path).is_business_day(date(2024, 1, 1))


def test_cli_writes_price_schedules_scenarios_and_summary(tmp_path) -> None:
    bonds_path = tmp_path / "bonds.csv"
    bonds_path.write_text(
        "id,issue_date,maturity_date,coupon_rate,frequency,day_count,business_day_convention\n"
        "B1,2024-01-01,2026-01-01,0.04,2,30/360,Unadjusted\n",
        encoding="utf-8",
    )
    market_path = tmp_path / "market.json"
    market_path.write_text(
        json.dumps(
            {
                "as_of": "2024-01-01",
                "settlement_date": "2024-01-02",
                "flat_yields": {"B1": "0.035"},
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "out"
    assert run_price(bonds_path, market_path, output) == 0
    with (output / "scenarios.csv").open(newline="", encoding="utf-8") as file:
        assert len(list(csv.DictReader(file))) == 6
    for name in ("results.csv", "cash_flows.csv", "summary.json", "errors.csv"):
        assert (output / name).exists()
