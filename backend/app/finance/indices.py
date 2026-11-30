"""Índices de referencia: serie CER y proyección de tipo de cambio.

- CER: serie diaria publicada por el BCRA. Para fechas posteriores al último dato se
  proyecta con una inflación mensual supuesta: CER(d) = CER(último) · (1+π)^(días/30,4167).
  Para fechas intermedias sin dato se usa el último valor conocido anterior.
- Tipo de cambio (A3500): TC(d) = TC_ref · (1+δ)^(días desde la fecha de referencia/30,4167)
  con una devaluación mensual supuesta δ; para fechas ≤ referencia se usa TC_ref.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from datetime import date

MONTH_DAYS = 365.0 / 12.0


@dataclass
class IndexSeries:
    points: dict[date, float]
    monthly_growth: float = 0.0
    source: str = ""
    _dates: list[date] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.points = {d: float(v) for d, v in self.points.items() if v is not None and v > 0}
        if not self.points:
            raise ValueError("La serie del índice está vacía")
        self._dates = sorted(self.points)

    @property
    def first_date(self) -> date:
        return self._dates[0]

    @property
    def last_date(self) -> date:
        return self._dates[-1]

    @property
    def last_value(self) -> float:
        return self.points[self.last_date]

    def is_projected(self, d: date) -> bool:
        return d > self.last_date

    def value(self, d: date) -> float:
        if d in self.points:
            return self.points[d]
        g = 1.0 + self.monthly_growth
        if d > self.last_date:
            return self.last_value * g ** ((d - self.last_date).days / MONTH_DAYS)
        if d < self.first_date:
            return self.points[self.first_date] / g ** ((self.first_date - d).days / MONTH_DAYS)
        i = bisect.bisect_right(self._dates, d) - 1
        return self.points[self._dates[i]]

    def implied_monthly_growth(self, window_days: int = 30) -> float | None:
        """Variación mensual implícita en los últimos `window_days` días publicados."""
        start = self.last_date.toordinal() - window_days
        earlier = [d for d in self._dates if d.toordinal() <= start]
        if not earlier:
            return None
        d0 = earlier[-1]
        days = (self.last_date - d0).days
        if days <= 0:
            return None
        return (self.last_value / self.points[d0]) ** (MONTH_DAYS / days) - 1.0


@dataclass(frozen=True)
class FxProjection:
    spot: float
    spot_date: date
    monthly_devaluation: float = 0.0
    source: str = ""

    def value(self, d: date) -> float:
        if d <= self.spot_date:
            return self.spot
        return self.spot * (1.0 + self.monthly_devaluation) ** ((d - self.spot_date).days / MONTH_DAYS)
