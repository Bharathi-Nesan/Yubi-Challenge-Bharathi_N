"""Strict, deterministic loaders and output writers."""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from bondengine.calendar import BusinessCalendar
from bondengine.models import Bond, InvalidTermSheetError, MarketData, MarketDataError, TermSheet


def _decimal(value: str, field: str) -> Decimal:
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a decimal number") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def load_bonds(path: str | Path) -> tuple[list[Bond], list[dict[str, str]]]:
    """Load valid CSV rows while preserving malformed rows in an error report."""
    bonds: list[Bond] = []
    errors: list[dict[str, str]] = []
    seen_identifiers: set[str] = set()
    with Path(path).open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        required = {"id", "issue_date", "maturity_date", "coupon_rate", "frequency"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"bond CSV missing columns: {', '.join(sorted(missing))}")
        for row_number, row in enumerate(reader, start=2):
            try:
                frequency = int(row["frequency"])
                bond = Bond(
                    identifier=row["id"].strip(),
                    face=_decimal(row.get("face") or "100", "face"),
                    terms=TermSheet(
                        issue_date=date.fromisoformat(row["issue_date"]),
                        maturity_date=date.fromisoformat(row["maturity_date"]),
                        coupon_rate=_decimal(row["coupon_rate"], "coupon_rate"),
                        frequency=frequency,
                        day_count=row.get("day_count") or "ACT/ACT-ICMA",
                        business_day_convention=row.get("business_day_convention") or "Following",
                        end_of_month=(row.get("end_of_month") or "false").strip().lower()
                        in {"true", "1", "yes"},
                        first_coupon_date=date.fromisoformat(row["first_coupon_date"])
                        if row.get("first_coupon_date")
                        else None,
                        last_coupon_date=date.fromisoformat(row["last_coupon_date"])
                        if row.get("last_coupon_date")
                        else None,
                        ex_coupon_days=int(row.get("ex_coupon_days") or "0"),
                    ),
                )
                if bond.identifier in seen_identifiers:
                    raise ValueError(f"duplicate bond identifier: {bond.identifier}")
                seen_identifiers.add(bond.identifier)
                bonds.append(bond)
            except (ValueError, TypeError, KeyError) as exc:
                errors.append({"row": str(row_number), "id": row.get("id", ""), "error": str(exc)})
    return bonds, errors


def load_market(path: str | Path, max_staleness_days: int = 7) -> MarketData:
    """Load market yields/curve and reject stale, non-finite, or malformed values."""
    try:
        payload: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
        as_of = date.fromisoformat(payload["as_of"])
        settlement = date.fromisoformat(payload["settlement_date"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise MarketDataError(f"invalid market data file: {exc}") from exc
    if (settlement - as_of).days > max_staleness_days:
        raise MarketDataError(
            f"market data is stale by {(settlement - as_of).days} days; "
            f"maximum is {max_staleness_days}"
        )
    flat = payload.get("flat_yields")
    flat_yields = None
    if flat is not None:
        if not isinstance(flat, dict):
            raise MarketDataError("flat_yields must be a JSON object")
        try:
            flat_yields = {
                str(key): _decimal(str(value), f"yield {key}") for key, value in flat.items()
            }
        except ValueError as exc:
            raise MarketDataError(str(exc)) from exc
    curve = payload.get("curve") or {}
    try:
        tenors = tuple(_decimal(str(value), "curve tenor") for value in curve.get("tenors", []))
        rates = tuple(_decimal(str(value), "curve rate") for value in curve.get("zero_rates", []))
    except (AttributeError, ValueError) as exc:
        raise MarketDataError(str(exc)) from exc
    try:
        return MarketData(as_of, settlement, flat_yields, tenors, rates)
    except (ValueError, InvalidTermSheetError) as exc:
        raise MarketDataError(str(exc)) from exc


def load_calendar(path: str | Path | None) -> BusinessCalendar:
    if path is None or not Path(path).exists():
        return BusinessCalendar()
    with Path(path).open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or "date" not in reader.fieldnames:
            raise ValueError("holiday CSV must contain a 'date' column")
        holidays = []
        for row_number, row in enumerate(reader, start=2):
            try:
                holidays.append(date.fromisoformat(row["date"]))
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"invalid holiday at row {row_number}: {exc}") from exc
    return BusinessCalendar(holidays)


def write_csv(
    path: str | Path, rows: Sequence[Mapping[str, object]], fieldnames: list[str]
) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: str | Path, payload: object) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
