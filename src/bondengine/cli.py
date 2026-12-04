"""Command-line entry point for sample and batch pricing."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

from bondengine.analytics import analytics, shock_scenarios
from bondengine.batch import price_batch
from bondengine.calendar import BusinessCalendar
from bondengine.curve import YieldCurve
from bondengine.io import load_bonds, load_calendar, load_market, write_csv, write_json
from bondengine.models import Bond, MarketDataError
from bondengine.pricer import PriceResult, price_bond, price_from_curve, yield_from_price
from bondengine.schedule import generate_schedule

_MONEY_QUANTUM = Decimal("0.000000000001")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bondengine")
    commands = parser.add_subparsers(dest="command", required=True)
    price = commands.add_parser("price", help="price bonds and write reports")
    price.add_argument("--bonds", required=True, type=Path)
    price.add_argument("--market", required=True, type=Path)
    price.add_argument("--out", required=True, type=Path)
    price.add_argument("--holidays", type=Path, default=Path("data/holidays.csv"))
    return parser


def _row_for_result(
    bond: Bond,
    result: PriceResult,
    yield_rate: Decimal,
    settlement: date,
    calendar: BusinessCalendar,
) -> dict[str, object]:
    risk = analytics(bond, yield_rate, settlement, calendar)
    return {
        "id": bond.identifier,
        "clean": str(result.clean),
        "dirty": str(result.dirty),
        "accrued": str(result.accrued),
        "yield": str(yield_rate),
        "macaulay_duration": str(risk.macaulay_duration),
        "modified_duration": str(risk.modified_duration),
        "convexity": str(risk.convexity),
        "dv01": str(risk.dv01),
        "elasticity": str(risk.elasticity),
    }


def run_price(
    bonds_path: Path, market_path: Path, output_dir: Path, holiday_path: Path | None = None
) -> int:
    bonds, errors = load_bonds(bonds_path)
    market = load_market(market_path)
    calendar = load_calendar(holiday_path)
    settlement = market.settlement_date
    yields = market.flat_yields or {}
    batch_bonds = [bond for bond in bonds if bond.identifier in yields]
    batch_results, batch_errors = price_batch(batch_bonds, yields, settlement, calendar)
    errors.extend({"row": "", "id": item.identifier, "error": item.error} for item in batch_errors)
    batch_error_ids = {item.identifier for item in batch_errors}
    batch_by_id = {item.identifier: item for item in batch_results}
    curve = YieldCurve(market.curve_tenors, market.curve_rates) if market.curve_tenors else None
    result_rows: list[dict[str, object]] = []
    schedule_rows: list[dict[str, str]] = []
    scenario_rows: list[dict[str, str]] = []
    for bond in bonds:
        if bond.identifier in batch_error_ids:
            continue
        try:
            if bond.identifier in yields:
                if bond.identifier not in batch_by_id:
                    raise MarketDataError(f"invalid flat yield for bond {bond.identifier}")
                batch = batch_by_id[bond.identifier]
                accrued = price_bond(bond, yields[bond.identifier], settlement, calendar).accrued
                dirty = Decimal(str(batch.dirty)).quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_EVEN)
                result = PriceResult(
                    dirty=dirty,
                    clean=dirty - accrued,
                    accrued=accrued,
                )
                yield_rate = yields[bond.identifier]
            elif curve is not None:
                result = price_from_curve(bond, curve, settlement, calendar)
                yield_rate = yield_from_price(bond, result.dirty, settlement, calendar=calendar)
            else:
                raise MarketDataError(f"no flat yield or curve rate for bond {bond.identifier}")
            result_rows.append(_row_for_result(bond, result, yield_rate, settlement, calendar))
            for scenario in shock_scenarios(bond, yield_rate, settlement, calendar=calendar):
                scenario_rows.append(
                    {
                        "id": bond.identifier,
                        "shock": str(scenario.shock),
                        "exact_price": str(scenario.exact_price),
                        "first_order_price": str(scenario.first_order_price),
                        "second_order_price": str(scenario.second_order_price),
                    }
                )
            for flow in generate_schedule(bond, calendar):
                schedule_rows.append(
                    {
                        "id": bond.identifier,
                        "payment_date": flow.payment_date.isoformat(),
                        "accrual_start": flow.accrual_start.isoformat(),
                        "accrual_end": flow.accrual_end.isoformat(),
                        "accrual_fraction": str(flow.accrual_fraction),
                        "coupon_amount": str(flow.coupon_amount),
                        "principal": str(flow.principal),
                    }
                )
        except (ValueError, ArithmeticError, MarketDataError) as exc:
            errors.append({"row": "", "id": bond.identifier, "error": str(exc)})

    fields = [
        "id",
        "clean",
        "dirty",
        "accrued",
        "yield",
        "macaulay_duration",
        "modified_duration",
        "convexity",
        "dv01",
        "elasticity",
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "results.csv", result_rows, fields)
    write_csv(
        output_dir / "cash_flows.csv",
        schedule_rows,
        [
            "id",
            "payment_date",
            "accrual_start",
            "accrual_end",
            "accrual_fraction",
            "coupon_amount",
            "principal",
        ],
    )
    write_csv(
        output_dir / "scenarios.csv",
        scenario_rows,
        ["id", "shock", "exact_price", "first_order_price", "second_order_price"],
    )
    write_csv(output_dir / "errors.csv", errors, ["row", "id", "error"])
    write_json(
        output_dir / "summary.json",
        {
            "bonds_loaded": len(bonds),
            "bonds_priced": len(result_rows),
            "errors": len(errors),
            "settlement_date": settlement.isoformat(),
            "total_dirty_value": str(
                sum((Decimal(str(row["dirty"])) for row in result_rows), Decimal(0))
            ),
        },
    )
    print(
        f"Priced {len(result_rows)}/{len(bonds)} bonds; {len(errors)} errors. "
        f"Results: {output_dir.resolve()}"
    )
    return 0 if not errors else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "price":
        try:
            return run_price(args.bonds, args.market, args.out, args.holidays)
        except (OSError, ValueError, MarketDataError) as exc:
            print(f"bondengine: {exc}", file=sys.stderr)
            return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
