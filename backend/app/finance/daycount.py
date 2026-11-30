"""Convenciones de conteo de días.

- ACT/365: días calendario / 365 (convención de mercado local para TNA y TIR).
- ACT/360: días calendario / 360.
- 30/360: 30E/360 (europea): cada mes cuenta 30 días; el día 31 se lleva a 30.
"""
from __future__ import annotations

from datetime import date

ACT_365 = "ACT/365"
ACT_360 = "ACT/360"
THIRTY_360 = "30/360"

SUPPORTED = (ACT_365, ACT_360, THIRTY_360)


def days_actual(d1: date, d2: date) -> int:
    return (d2 - d1).days


def days_30e_360(d1: date, d2: date) -> int:
    day1 = min(d1.day, 30)
    day2 = min(d2.day, 30)
    return 360 * (d2.year - d1.year) + 30 * (d2.month - d1.month) + (day2 - day1)


def day_count(d1: date, d2: date, basis: str) -> int:
    if basis == THIRTY_360:
        return days_30e_360(d1, d2)
    if basis in (ACT_365, ACT_360):
        return days_actual(d1, d2)
    raise ValueError(f"Convención de días no soportada: {basis}")


def year_fraction(d1: date, d2: date, basis: str) -> float:
    if basis == ACT_365:
        return days_actual(d1, d2) / 365.0
    if basis == ACT_360:
        return days_actual(d1, d2) / 360.0
    if basis == THIRTY_360:
        return days_30e_360(d1, d2) / 360.0
    raise ValueError(f"Convención de días no soportada: {basis}")
