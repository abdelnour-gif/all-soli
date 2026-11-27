"""Calendar features relevant to Algerian retail (Ramadan, Eid, school year, weekend)."""
from __future__ import annotations

from datetime import date

import pandas as pd

# Approximate first and last day of Ramadan (may differ by a day from the official sighting).
RAMADAN = [
    (date(2023, 3, 23), date(2023, 4, 20)), (date(2024, 3, 11), date(2024, 4, 9)),
    (date(2025, 3, 1), date(2025, 3, 30)), (date(2026, 2, 18), date(2026, 3, 19)),
    (date(2027, 2, 8), date(2027, 3, 9)), (date(2028, 1, 28), date(2028, 2, 25)),
]


def calendar_features(days: pd.DatetimeIndex) -> pd.DataFrame:
    ram_progress = pd.Series(0.0, index=days)
    eid = pd.Series(0, index=days)
    for start, end in RAMADAN:
        s, e = pd.Timestamp(start), pd.Timestamp(end)
        mask = (days >= s) & (days <= e)
        ram_progress[mask] = ((days[mask] - s).days + 1) / ((e - s).days + 1)
        eid[(days > e) & (days <= e + pd.Timedelta(days=3))] = 1
    return pd.DataFrame({
        "dow": days.dayofweek, "dom": days.day, "month": days.month,
        "weekend": days.dayofweek.isin([4, 5]).astype(int),  # Friday/Saturday weekend in Algeria
        "ramadan": (ram_progress > 0).astype(int), "ramadan_progress": ram_progress.values,
        "eid": eid.values, "summer": days.month.isin([7, 8]).astype(int),
    }, index=days)


def is_ramadan(day) -> bool:
    day = pd.Timestamp(day).date()
    return any(s <= day <= e for s, e in RAMADAN)
