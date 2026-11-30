"""Calendario de días hábiles de mercado para Argentina.

Feriados nacionales calculados por regla (Ley 27.399):
- Inamovibles: 1/1, carnaval (lunes y martes), 24/3, 2/4, jueves y viernes santo,
  1/5, 25/5, 20/6, 9/7, 8/12, 25/12.
- Trasladables (17/6, 17/8, 12/10, 20/11): si caen martes o miércoles pasan al lunes
  anterior; si caen jueves o viernes, al lunes siguiente.

Los "días no laborables con fines turísticos" se fijan por decreto cada año y no
siguen una regla: se cargan como `add` en data/holidays_ar.json. Lo mismo para
corregir cualquier fecha (`remove`). Verificar siempre contra el calendario de BYMA.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Iterable

FIXED_HOLIDAYS = ((1, 1), (3, 24), (4, 2), (5, 1), (5, 25), (6, 20), (7, 9), (12, 8), (12, 25))
MOVABLE_HOLIDAYS = ((6, 17), (8, 17), (10, 12), (11, 20))


def easter_sunday(year: int) -> date:
    """Domingo de Pascua (algoritmo gregoriano anónimo / Meeus-Jones-Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _move_holiday(d: date) -> date:
    wd = d.weekday()  # lunes = 0
    if wd in (1, 2):  # martes, miércoles -> lunes anterior
        return d - timedelta(days=wd)
    if wd in (3, 4):  # jueves, viernes -> lunes siguiente
        return d + timedelta(days=7 - wd)
    return d


@lru_cache(maxsize=64)
def rule_holidays(year: int) -> frozenset[date]:
    days = {date(year, m, d) for m, d in FIXED_HOLIDAYS}
    easter = easter_sunday(year)
    days.update(
        {
            easter - timedelta(days=48),  # lunes de carnaval
            easter - timedelta(days=47),  # martes de carnaval
            easter - timedelta(days=3),  # jueves santo
            easter - timedelta(days=2),  # viernes santo
        }
    )
    days.update(_move_holiday(date(year, m, d)) for m, d in MOVABLE_HOLIDAYS)
    return frozenset(days)


class BusinessCalendar:
    def __init__(self, add: Iterable[date] = (), remove: Iterable[date] = ()):
        self._add = frozenset(add)
        self._remove = frozenset(remove)

    def is_holiday(self, d: date) -> bool:
        if d in self._remove:
            return False
        return d in self._add or d in rule_holidays(d.year)

    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and not self.is_holiday(d)

    def next_business_day(self, d: date) -> date:
        """`d` si es hábil; si no, el siguiente hábil."""
        while not self.is_business_day(d):
            d += timedelta(days=1)
        return d

    def add_business_days(self, d: date, n: int) -> date:
        """Suma (o resta, si n < 0) n días hábiles a d."""
        step = 1 if n >= 0 else -1
        remaining = abs(n)
        current = d
        while remaining > 0:
            current += timedelta(days=step)
            if self.is_business_day(current):
                remaining -= 1
        return current

    def settlement_date(self, trade_date: date, t_plus: int) -> date:
        """Fecha de liquidación T+n a partir de la fecha de concertación."""
        trade = self.next_business_day(trade_date)
        return self.add_business_days(trade, t_plus)
