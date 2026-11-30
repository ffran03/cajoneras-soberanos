"""Términos de los instrumentos y cronograma de flujos.

Todos los flujos se expresan por cada 100 VN originales y en la "unidad" del
instrumento:
- FIXED (tasa fija): pesos.
- CER: unidades reales (pesos de la fecha base); se ajustan por coeficiente CER.
- DL (dollar linked): dólares; se pagan en pesos al tipo de cambio A3500.
"""
from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from typing import Any, Iterable

from .daycount import SUPPORTED, year_fraction

FAMILIES = ("FIXED", "CER", "DL")
_EPS = 1e-9


@dataclass(frozen=True)
class Flow:
    date: date
    period_start: date
    interest: float
    amortization: float
    residual_before: float  # VN vigente (por 100 VN originales) antes del pago
    is_coupon_date: bool = True

    @property
    def total(self) -> float:
        return self.interest + self.amortization


@dataclass(frozen=True)
class Amortization:
    date: date
    pct: float  # % del VN original


def add_months(d: date, months: int, end_of_month: bool = False) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    last = _cal.monthrange(year, month)[1]
    return date(year, month, last if end_of_month else min(d.day, last))


def _is_end_of_month(d: date) -> bool:
    return d.day == _cal.monthrange(d.year, d.month)[1]


def coupon_dates(issue: date, maturity: date, frequency: int) -> list[date]:
    """Fechas de cupón generadas hacia atrás desde el vencimiento (excluye la emisión)."""
    if frequency <= 0:
        return []
    if 12 % frequency != 0:
        raise ValueError("La frecuencia de cupón debe dividir 12 (1, 2, 3, 4, 6 o 12)")
    step = 12 // frequency
    eom = _is_end_of_month(maturity)
    dates: list[date] = []
    k = 0
    while True:
        d = add_months(maturity, -k * step, eom)
        if d <= issue:
            break
        dates.append(d)
        k += 1
    return sorted(dates)


@dataclass
class Instrument:
    ticker: str
    family: str
    kind: str
    name: str
    issue_date: date
    maturity: date
    face_value: float = 100.0
    day_count: str = "ACT/365"
    settlement_days: int = 1
    coupon_rate: float = 0.0
    coupon_frequency: int = 0
    amortizations: tuple[Amortization, ...] = ()
    redemption: float | None = None
    cer_base: float | None = None
    cer_lag_bd: int = 10
    fx_lag_bd: int = 3
    price_quote_per: float = 100.0
    verified: bool = False
    source: str = ""
    notes: str = ""
    explicit_flows: tuple[Flow, ...] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.family not in FAMILIES:
            raise ValueError(f"{self.ticker}: familia inválida {self.family}")
        if self.day_count not in SUPPORTED:
            raise ValueError(f"{self.ticker}: convención de días inválida {self.day_count}")
        if self.maturity <= self.issue_date:
            raise ValueError(f"{self.ticker}: el vencimiento debe ser posterior a la emisión")
        if self.settlement_days not in (0, 1, 2):
            raise ValueError(f"{self.ticker}: liquidación debe ser T+0, T+1 o T+2")
        if self.family == "CER" and not self.cer_base:
            raise ValueError(f"{self.ticker}: un bono CER necesita cer_base")
        if self.price_quote_per <= 0:
            raise ValueError(f"{self.ticker}: price_quote_per debe ser positivo")
        if self.explicit_flows is None:
            total = sum(a.pct for a in self.amortizations)
            if self.amortizations and abs(total - 100.0) > 1e-6:
                raise ValueError(f"{self.ticker}: las amortizaciones suman {total}%, no 100%")
            if self.redemption is not None and self.coupon_frequency:
                raise ValueError(f"{self.ticker}: redemption solo aplica a instrumentos sin cupón")

    # ------------------------------------------------------------------ cronograma
    @property
    def _amortizations(self) -> tuple[Amortization, ...]:
        return self.amortizations or (Amortization(self.maturity, 100.0),)

    @cached_property
    def coupon_schedule(self) -> tuple[date, ...]:
        if self.explicit_flows is not None:
            return tuple(f.date for f in self.explicit_flows if f.interest > _EPS)
        return tuple(coupon_dates(self.issue_date, self.maturity, self.coupon_frequency))

    @cached_property
    def schedule(self) -> tuple[Flow, ...]:
        if self.explicit_flows is not None:
            return self.explicit_flows
        face = self.face_value
        amort_map: dict[date, float] = {}
        for a in self._amortizations:
            amort_map[a.date] = amort_map.get(a.date, 0.0) + a.pct * face / 100.0

        if self.coupon_frequency == 0:
            if self.redemption is not None:
                if len(amort_map) != 1 or self.maturity not in amort_map:
                    raise ValueError(f"{self.ticker}: redemption requiere amortización única al vencimiento")
                return (
                    Flow(self.maturity, self.issue_date, self.redemption - face, face, face, False),
                )
            flows, residual, prev = [], face, self.issue_date
            for d in sorted(amort_map):
                flows.append(Flow(d, prev, 0.0, amort_map[d], residual, False))
                residual -= amort_map[d]
                prev = d
            return tuple(flows)

        cpn = set(self.coupon_schedule)
        dates = sorted(cpn | set(amort_map))
        flows: list[Flow] = []
        residual, accum, prev, last_coupon = face, 0.0, self.issue_date, self.issue_date
        for d in dates:
            accum += residual * self.coupon_rate * year_fraction(prev, d, self.day_count)
            is_cpn = d in cpn
            am = amort_map.get(d, 0.0)
            interest = accum if is_cpn else 0.0
            flows.append(Flow(d, last_coupon, interest, am, residual, is_cpn))
            if is_cpn:
                accum, last_coupon = 0.0, d
            residual -= am
            prev = d
        return tuple(flows)

    @property
    def is_zero_coupon(self) -> bool:
        """Un único pago al vencimiento, sin intereses corridos separados del precio
        (LECAP, BONCAP capitalizable, Boncer cero cupón, letras DL)."""
        return len(self.schedule) == 1

    @property
    def coupon_frequency_effective(self) -> int:
        if self.coupon_frequency:
            return self.coupon_frequency
        if self.explicit_flows is not None and len(self.coupon_schedule) >= 2:
            gaps = [(b - a).days for a, b in zip(self.coupon_schedule, self.coupon_schedule[1:])]
            avg = sum(gaps) / len(gaps)
            return max(1, round(365 / avg))
        return 0

    # ------------------------------------------------------------------ consultas
    def future_flows(self, settle: date) -> list[Flow]:
        """Flujos que cobra quien compra con liquidación `settle` (fecha de pago > settle)."""
        return [f for f in self.schedule if f.date > settle]

    def residual_value(self, settle: date) -> float:
        """Valor residual por 100 VN originales a la fecha de liquidación."""
        paid = sum(f.amortization for f in self.schedule if f.date <= settle)
        return max(self.face_value - paid, 0.0)

    def accrued_interest(self, settle: date) -> float:
        """Intereses corridos (unidades del instrumento, por 100 VN originales)."""
        if self.is_zero_coupon or not self.coupon_schedule:
            return 0.0
        if settle <= self.issue_date or settle >= self.maturity:
            return 0.0
        if self.explicit_flows is not None:
            return self._accrued_explicit(settle)
        anchors = [self.issue_date, *self.coupon_schedule]
        last = max(d for d in anchors if d <= settle)
        if last == settle:
            return 0.0
        amort_dates = sorted({f.date for f in self.schedule if f.amortization > 0 and last < f.date < settle})
        bounds = [last, *amort_dates, settle]
        total = 0.0
        for a, b in zip(bounds, bounds[1:]):
            residual_after_a = self.face_value - sum(
                f.amortization for f in self.schedule if f.date <= a
            )
            total += residual_after_a * self.coupon_rate * year_fraction(a, b, self.day_count)
        return total

    def _accrued_explicit(self, settle: date) -> float:
        nxt = next((f for f in self.schedule if f.date > settle and f.interest > _EPS), None)
        if nxt is None:
            return 0.0
        prev_dates = [f.date for f in self.schedule if f.date <= settle and f.interest > _EPS]
        start = max(prev_dates) if prev_dates else nxt.period_start
        span = (nxt.date - start).days
        if span <= 0 or settle <= start:
            return 0.0
        return nxt.interest * (settle - start).days / span


# ---------------------------------------------------------------------- carga JSON
def _d(value: str) -> date:
    return date.fromisoformat(value)


def flows_from_rows(rows: Iterable[dict[str, Any]], issue: date, face: float = 100.0) -> tuple[Flow, ...]:
    """Construye flujos explícitos desde filas {date, interest, amortization}."""
    parsed = sorted(
        (
            (_d(r["date"]), float(r.get("interest", 0.0) or 0.0), float(r.get("amortization", 0.0) or 0.0))
            for r in rows
        ),
        key=lambda t: t[0],
    )
    flows: list[Flow] = []
    residual, prev = face, issue
    for d, interest, amort in parsed:
        flows.append(Flow(d, prev, interest, amort, residual, interest > _EPS))
        residual -= amort
        prev = d
    return tuple(flows)


def instrument_from_dict(raw: dict[str, Any], overlay: dict[str, Any] | None = None) -> Instrument:
    """Construye el instrumento desde instruments.json.

    `overlay` son los flujos sincronizados de Docta. Se usan solo si confirman la estructura
    estimada (mismo vencimiento y totales de interés y amortización dentro del 2%): en ese caso
    aportan las fechas de pago ajustadas por días hábiles. Si difieren, se mantiene el
    cronograma estimado y la diferencia queda en `notes` para revisarla.
    """
    issue = _d(raw["issue_date"])
    face = float(raw.get("face_value", 100.0))
    known = {
        "ticker", "family", "kind", "name", "issue_date", "maturity", "face_value", "day_count",
        "settlement_days", "coupon_rate", "coupon_frequency", "amortizations", "redemption",
        "cer_base", "cer_lag_bd", "fx_lag_bd", "price_quote_per", "verified", "source", "notes", "flows",
    }
    instr = Instrument(
        ticker=raw["ticker"].upper(),
        family=raw["family"],
        kind=raw.get("kind", ""),
        name=raw.get("name", raw["ticker"]),
        issue_date=issue,
        maturity=_d(raw["maturity"]),
        face_value=face,
        day_count=raw.get("day_count", "ACT/365"),
        settlement_days=int(raw.get("settlement_days", 1)),
        coupon_rate=float(raw.get("coupon_rate", 0.0)),
        coupon_frequency=int(raw.get("coupon_frequency", 0)),
        amortizations=tuple(
            Amortization(_d(a["date"]), float(a["pct"])) for a in raw.get("amortizations", [])
        ),
        redemption=raw.get("redemption"),
        cer_base=raw.get("cer_base"),
        cer_lag_bd=int(raw.get("cer_lag_bd", 10)),
        fx_lag_bd=int(raw.get("fx_lag_bd", 3)),
        price_quote_per=float(raw.get("price_quote_per", 100.0)),
        verified=bool(raw.get("verified", False)),
        source=raw.get("source", ""),
        notes=raw.get("notes", ""),
        explicit_flows=flows_from_rows(raw["flows"], issue, face) if raw.get("flows") else None,
        extra={k: v for k, v in raw.items() if k not in known},
    )
    if not (overlay and overlay.get("flows")):
        return instr

    docta = flows_from_rows(overlay["flows"], issue, face)
    problem = overlay_discrepancy(instr.schedule, docta)
    synced = str(overlay.get("synced_at", ""))[:10]
    if problem:
        instr.extra["docta_check"] = {"ok": False, "detail": problem, "synced_at": synced}
        if not instr.verified:  # términos ya verificados por otra vía: la diferencia queda solo en extra
            instr.notes = f"{instr.notes} Docta ({synced}) no coincide: {problem}. Se mantiene el cronograma estimado.".strip()
        return instr

    instr.explicit_flows = docta
    instr.source = overlay.get("source", "Docta cashflow")
    instr.extra["docta_check"] = {"ok": True, "synced_at": synced}
    if instr.verified:
        pass  # términos ya verificados: las notas del archivo explican la fuente
    elif instr.family == "CER":
        instr.notes = f"Flujos confirmados con Docta ({synced}). El CER base sigue estimado: verificarlo con el prospecto."
    else:
        instr.verified = True
        instr.notes = f"Flujos confirmados con Docta ({synced})."
    instr.__dict__.pop("schedule", None)  # descarta el cronograma estimado ya calculado
    return instr


def overlay_discrepancy(estimated: tuple[Flow, ...], docta: tuple[Flow, ...], tol: float = 0.02) -> str | None:
    """Compara el cronograma estimado con el de Docta. Devuelve la diferencia o None si coinciden.

    Coinciden si el último pago cae a ±5 días (ajuste por día hábil) y los totales de interés y
    de amortización difieren menos que `tol` relativo (o 0,05 por 100 VN en valores chicos).
    """
    if not docta:
        return "sin flujos"
    gap = abs((docta[-1].date - estimated[-1].date).days)
    if gap > 5:
        return f"vencimiento {docta[-1].date:%d/%m/%Y} vs {estimated[-1].date:%d/%m/%Y} estimado"
    for label, attr in (("interés", "interest"), ("amortización", "amortization")):
        a = sum(getattr(f, attr) for f in estimated)
        b = sum(getattr(f, attr) for f in docta)
        if abs(a - b) > max(tol * max(abs(a), abs(b)), 0.05):
            return f"{label} total {b:.2f} vs {a:.2f} estimado por 100 VN"
    return None
