"""Holiday calendars and business-day adjustment."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta


class BusinessCalendar:
    """Weekend calendar with an optional set of holidays."""

    def __init__(self, holidays: Iterable[date] = ()) -> None:
        self.holidays = frozenset(holidays)

    def is_business_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self.holidays

    def adjust(self, day: date, convention: str = "Following") -> date:
        if convention not in {"Following", "Modified Following", "Preceding", "Unadjusted"}:
            raise ValueError(f"unknown business-day convention: {convention}")
        if convention == "Unadjusted" or self.is_business_day(day):
            return day
        if convention == "Preceding":
            step = -1
            while not self.is_business_day(day):
                day += timedelta(days=step)
            return day
        original_month = day.month
        adjusted = day
        while not self.is_business_day(adjusted):
            adjusted += timedelta(days=1)
        if convention == "Modified Following" and adjusted.month != original_month:
            adjusted = day
            while not self.is_business_day(adjusted):
                adjusted -= timedelta(days=1)
        return adjusted
