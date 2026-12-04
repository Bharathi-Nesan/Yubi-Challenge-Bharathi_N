"""NumPy float64 batch pricing for high-throughput workloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import isfinite

import numpy as np
from numpy.typing import NDArray

from bondengine.calendar import BusinessCalendar
from bondengine.models import Bond
from bondengine.pricer import (
    _accrued_interest,
    _cashflow_amount,
    _periods_to_payment,
    _validate_remaining_cashflows,
    _validate_settlement,
    price_bond,
)
from bondengine.schedule import generate_schedule


@dataclass(frozen=True, slots=True)
class BatchPrice:
    identifier: str
    dirty: float
    clean: float
    accrued: float


@dataclass(frozen=True, slots=True)
class BatchError:
    identifier: str
    error: str


def price_batch(
    bonds: Sequence[Bond],
    yields: Mapping[str, Decimal],
    settlement_date: date,
    calendar: BusinessCalendar | None = None,
) -> tuple[list[BatchPrice], list[BatchError]]:
    """Price valid rows with padded NumPy cash-flow arrays; invalid rows are reported."""
    valid: list[tuple[Bond, float, list[tuple[float, float]], float, Decimal]] = []
    errors: list[BatchError] = []
    for bond in bonds:
        try:
            _validate_settlement(bond, settlement_date)
            rate = yields[bond.identifier]
            if not rate.is_finite():
                raise ValueError(f"yield for {bond.identifier} must be finite")
            flows = generate_schedule(bond, calendar)
            _validate_remaining_cashflows(flows, settlement_date)
            first_index = next(
                (index for index, item in enumerate(flows) if item.accrual_end > settlement_date),
                len(flows),
            )
            prefix_periods = [Decimal(0)]
            for item in flows:
                prefix_periods.append(
                    prefix_periods[-1] + item.accrual_fraction * max(bond.terms.frequency, 1)
                )
            rate_value = float(rate)
            if not isfinite(rate_value):
                raise ValueError(f"yield for {bond.identifier} exceeds float64 range")
            periods = []
            for index, flow in enumerate(flows):
                if flow.payment_date <= settlement_date:
                    continue
                amount = float(_cashflow_amount(bond, settlement_date, flow))
                period = float(
                    _periods_to_payment(
                        bond,
                        settlement_date,
                        flow,
                        flows,
                        index,
                        first_index,
                        prefix_periods,
                    )
                )
                if not isfinite(amount) or not isfinite(period):
                    raise ValueError(f"cash flow for {bond.identifier} exceeds float64 range")
                periods.append((amount, period))
            accrued = float(_accrued_interest(bond, settlement_date, flows))
            if not isfinite(accrued):
                raise ValueError(f"accrued interest for {bond.identifier} exceeds float64 range")
            valid.append((bond, rate_value, periods, accrued, rate))
        except (KeyError, ValueError, ArithmeticError) as exc:
            errors.append(BatchError(bond.identifier, str(exc)))

    if not valid:
        return [], errors
    width = max(len(item[2]) for item in valid)
    cashflows = np.zeros((len(valid), width), dtype=np.float64)
    periods_array = np.zeros((len(valid), width), dtype=np.float64)
    rates = np.empty(len(valid), dtype=np.float64)
    accrued_values = np.empty(len(valid), dtype=np.float64)
    for row, (_, row_rate, flow_periods, accrued, _) in enumerate(valid):
        rates[row] = row_rate
        accrued_values[row] = accrued
        for column, (amount, period) in enumerate(flow_periods):
            cashflows[row, column] = amount
            periods_array[row, column] = period
    frequencies = np.asarray(
        [max(item[0].terms.frequency, 1) for item in valid], dtype=np.float64
    )
    bases = 1.0 + rates / frequencies
    if np.any(bases <= 0):
        invalid_rows = np.flatnonzero(bases <= 0)
        for row in invalid_rows:
            errors.append(
                BatchError(valid[row][0].identifier, "yield must exceed negative coupon frequency")
            )
        keep = bases > 0
        valid = [item for index, item in enumerate(valid) if keep[index]]
        if not valid:
            return [], errors
        cashflows, periods_array, rates, accrued_values, frequencies, bases = (
            cashflows[keep],
            periods_array[keep],
            rates[keep],
            accrued_values[keep],
            frequencies[keep],
            bases[keep],
        )
    factors = np.power(bases[:, None], -periods_array)
    dirty_values: NDArray[np.float64] = np.asarray(
        np.sum(cashflows * factors, axis=1), dtype=np.float64
    )
    results: list[BatchPrice] = []
    for row, ((bond, _, _, _, original_rate), value, accrued_value) in enumerate(
        zip(valid, dirty_values, accrued_values, strict=True)
    ):
        batch_dirty = float(value)
        if not isfinite(batch_dirty):
            errors.append(BatchError(bond.identifier, "batch price exceeds float64 range"))
            continue
        error_budget = (
            np.finfo(np.float64).eps
            * float(np.sum(np.abs(cashflows[row] * factors[row])))
            * (width + 4)
        )
        if error_budget > 0.25e-9:
            reference = price_bond(bond, original_rate, settlement_date, calendar)
            final_dirty: float = float(reference.dirty)
            final_accrued = float(reference.accrued)
        else:
            final_dirty = batch_dirty
            final_accrued = float(accrued_value)
        if not isfinite(final_dirty) or not isfinite(final_accrued):
            errors.append(BatchError(bond.identifier, "reference price exceeds float64 range"))
            continue
        results.append(
            BatchPrice(
                identifier=bond.identifier,
                dirty=final_dirty,
                clean=float(final_dirty - final_accrued),
                accrued=final_accrued,
            )
        )
    return results, errors


def vectorized_discount(
    cashflows: NDArray[np.float64],
    periods: NDArray[np.float64],
    yields: NDArray[np.float64],
    frequency: int,
) -> NDArray[np.float64]:
    """Vectorized helper exposed for testing and benchmark diagnostics."""
    if frequency <= 0:
        raise ValueError("frequency must be positive")
    if cashflows.shape != periods.shape:
        raise ValueError("cashflows and periods must have the same shape")
    if np.any(1.0 + yields / frequency <= 0):
        raise ValueError("yield must exceed negative coupon frequency")
    result: NDArray[np.float64] = np.asarray(
        np.sum(cashflows * np.power(1.0 + yields[:, None] / frequency, -periods), axis=1),
        dtype=np.float64,
    )
    return result
