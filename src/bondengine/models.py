"""Typed domain models and validation for fixed-rate bonds."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bondengine.daycount import normalize_convention


class BondEngineError(Exception):
    """Base class for expected bond-engine failures."""


class InvalidTermSheetError(BondEngineError, ValueError):
    """Raised when a bond's terms are inconsistent or unsupported."""


class MarketDataError(BondEngineError, ValueError):
    """Raised when market data is missing, stale, or invalid."""


class ConvergenceError(BondEngineError, ArithmeticError):
    """Raised when a numerical solve cannot meet its tolerance."""


@dataclass(frozen=True, slots=True)
class TermSheet:
    issue_date: date
    maturity_date: date
    coupon_rate: Decimal
    frequency: int = 2
    day_count: str = "ACT/ACT-ICMA"
    business_day_convention: str = "Following"
    end_of_month: bool = False
    first_coupon_date: date | None = None
    last_coupon_date: date | None = None
    ex_coupon_days: int = 0

    def __post_init__(self) -> None:
        if not self.coupon_rate.is_finite():
            raise InvalidTermSheetError("coupon_rate must be finite")
        if self.maturity_date <= self.issue_date:
            raise InvalidTermSheetError("maturity_date must be after issue_date")
        if self.coupon_rate < 0:
            raise InvalidTermSheetError("coupon_rate must be non-negative")
        if self.frequency not in (0, 1, 2, 4, 12):
            raise InvalidTermSheetError("frequency must be 0, 1, 2, 4, or 12")
        if self.frequency == 0 and self.coupon_rate != 0:
            raise InvalidTermSheetError("zero-coupon frequency requires coupon_rate=0")
        if self.first_coupon_date is not None and not (
            self.issue_date < self.first_coupon_date < self.maturity_date
        ):
            raise InvalidTermSheetError("first_coupon_date must be within bond life")
        if self.last_coupon_date is not None and not (
            self.issue_date < self.last_coupon_date < self.maturity_date
        ):
            raise InvalidTermSheetError("last_coupon_date must be within bond life")
        if (
            self.first_coupon_date is not None
            and self.last_coupon_date is not None
            and self.first_coupon_date >= self.last_coupon_date
        ):
            raise InvalidTermSheetError("first_coupon_date must precede last_coupon_date")
        if self.ex_coupon_days < 0:
            raise InvalidTermSheetError("ex_coupon_days must be non-negative")
        try:
            normalize_convention(self.day_count)
        except ValueError as exc:
            raise InvalidTermSheetError(str(exc)) from exc
        if self.business_day_convention not in {
            "Following",
            "Modified Following",
            "Preceding",
            "Unadjusted",
        }:
            raise InvalidTermSheetError(
                f"unknown business-day convention: {self.business_day_convention}"
            )


@dataclass(frozen=True, slots=True)
class Bond:
    identifier: str
    terms: TermSheet
    face: Decimal = Decimal("100")

    def __post_init__(self) -> None:
        if not self.face.is_finite():
            raise InvalidTermSheetError("face must be finite")
        if not self.identifier.strip():
            raise InvalidTermSheetError("identifier must not be empty")
        if self.face <= 0:
            raise InvalidTermSheetError("face must be positive")


@dataclass(frozen=True, slots=True)
class CashFlow:
    payment_date: date
    accrual_start: date
    accrual_end: date
    accrual_fraction: Decimal
    coupon_amount: Decimal
    principal: Decimal

    @property
    def amount(self) -> Decimal:
        return self.coupon_amount + self.principal


@dataclass(frozen=True, slots=True)
class MarketData:
    as_of: date
    settlement_date: date
    flat_yields: Mapping[str, Decimal] | None = None
    curve_tenors: tuple[Decimal, ...] = ()
    curve_rates: tuple[Decimal, ...] = ()

    def __post_init__(self) -> None:
        if self.settlement_date < self.as_of:
            raise MarketDataError("settlement_date cannot precede market as_of date")
        if self.curve_tenors or self.curve_rates:
            if len(self.curve_tenors) != len(self.curve_rates) or not self.curve_tenors:
                raise MarketDataError("curve tenors and rates must have equal non-zero lengths")
            if any(not value.is_finite() for value in self.curve_tenors + self.curve_rates):
                raise MarketDataError("curve values must be finite")
            if any(t <= 0 for t in self.curve_tenors):
                raise MarketDataError("curve tenors must be positive")
            if any(a >= b for a, b in zip(self.curve_tenors, self.curve_tenors[1:], strict=False)):
                raise MarketDataError("curve tenors must be strictly increasing")
        if self.flat_yields and any(not value.is_finite() for value in self.flat_yields.values()):
            raise MarketDataError("flat yields must be finite")
