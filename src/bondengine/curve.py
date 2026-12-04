"""Zero-rate curves with deterministic linear interpolation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from bondengine.models import MarketDataError


@dataclass(frozen=True, slots=True)
class YieldCurve:
    tenors: tuple[Decimal, ...]
    zero_rates: tuple[Decimal, ...]

    def __post_init__(self) -> None:
        if not self.tenors or len(self.tenors) != len(self.zero_rates):
            raise MarketDataError("curve must contain equal non-empty tenor and rate arrays")
        if any(not value.is_finite() for value in self.tenors + self.zero_rates):
            raise MarketDataError("curve values must be finite")
        if any(tenor <= 0 for tenor in self.tenors):
            raise MarketDataError("curve tenors must be positive")
        if any(left >= right for left, right in zip(self.tenors, self.tenors[1:], strict=False)):
            raise MarketDataError("curve tenors must be strictly increasing")

    def zero_rate(self, tenor: Decimal) -> Decimal:
        """Interpolate zero rates linearly; extrapolate flat beyond curve ends."""
        if tenor <= self.tenors[0]:
            return self.zero_rates[0]
        if tenor >= self.tenors[-1]:
            return self.zero_rates[-1]
        for index in range(1, len(self.tenors)):
            if tenor <= self.tenors[index]:
                t0, t1 = self.tenors[index - 1], self.tenors[index]
                r0, r1 = self.zero_rates[index - 1], self.zero_rates[index]
                weight = (tenor - t0) / (t1 - t0)
                return r0 + weight * (r1 - r0)
        raise MarketDataError(f"unable to interpolate tenor {tenor}")
