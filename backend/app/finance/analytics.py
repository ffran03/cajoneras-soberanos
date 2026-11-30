"""Valuación de un instrumento a partir de un precio limpio cotizado.

Métricas (claves de `Valuation.metrics`, todas en decimales: 0,25 = 25%):
- tna            Tasa fija cero cupón: ((VF/P) − 1) × 365/días.
                 Tasa fija con cupones: TNA equivalente con capitalización igual a la
                 frecuencia de cupón: ((1+TIR)^(1/f) − 1) × f.
- tir            TIR efectiva anual (XIRR, ACT/365) en pesos (tasa fija).
- tem            Tasa efectiva mensual equivalente (30 días).
- tir_real       CER: TIR real sobre flujos en unidades CER y precio deflactado por el
                 coeficiente CER a la liquidación.
- tir_usd        DL: TIR en dólares sobre flujos en USD y precio convertido al TC de referencia.
- tir_proy_ars   CER/DL: TIR en pesos con flujos proyectados (inflación / devaluación supuestas).
- tna_proy_ars   CER/DL: TNA en pesos proyectada (cero cupón: simple al vencimiento;
                 con cupones: capitalizable a la frecuencia de cupón).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Sequence

from .calendar_ar import BusinessCalendar
from .indices import FxProjection, IndexSeries
from .instruments import Instrument
from .yields import (
    TimedFlow,
    YieldError,
    macaulay_duration,
    price_from_tna_zero,
    price_from_tir,
    tem_from_tir,
    timed_flows,
    tir_zero,
    tna_compounded_from_tir,
    tna_zero,
    xirr,
)

PRIMARY_KEY = {"FIXED": "tna", "CER": "tir_real", "DL": "tir_usd"}


@dataclass
class MarketContext:
    trade_date: date
    calendar: BusinessCalendar
    cer: IndexSeries | None = None
    fx: FxProjection | None = None


@dataclass
class Valuation:
    quote: float
    clean: float
    accrued: float
    dirty: float
    settle: date
    days: int
    metrics: dict[str, float]
    primary_key: str
    secondary_key: str | None
    duration: float | None
    residual: float
    technical_value: float
    parity: float | None
    cer_coef: float | None = None
    cer_ref_date: date | None = None
    cer_projected: bool = False
    fx_ref: float | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def primary(self) -> float:
        return self.metrics[self.primary_key]


@dataclass
class _Setup:
    settle: date
    days: int
    accrued_units: float
    residual: float
    unit_flows: list[TimedFlow]  # flujos en unidades del instrumento
    factor: float  # unidades → pesos a la liquidación (1, coef. CER o TC)
    cer_ref_date: date | None = None
    cer_projected: bool = False


def _setup(instr: Instrument, ctx: MarketContext) -> _Setup:
    settle = ctx.calendar.settlement_date(ctx.trade_date, instr.settlement_days)
    if settle >= instr.maturity:
        raise YieldError(f"{instr.ticker}: la liquidación ({settle}) no es anterior al vencimiento")
    flows = instr.future_flows(settle)
    if not flows:
        raise YieldError(f"{instr.ticker}: sin flujos futuros")
    unit_flows = timed_flows(settle, [(f.date, f.total) for f in flows])
    factor, ref_date, projected = 1.0, None, False
    if instr.family == "CER":
        if ctx.cer is None:
            raise YieldError("Falta la serie CER")
        ref_date = ctx.calendar.add_business_days(settle, -instr.cer_lag_bd)
        factor = ctx.cer.value(ref_date) / float(instr.cer_base)
        projected = ctx.cer.is_projected(ref_date)
    elif instr.family == "DL":
        if ctx.fx is None:
            raise YieldError("Falta el tipo de cambio de referencia")
        factor = ctx.fx.spot
    return _Setup(
        settle=settle,
        days=(instr.maturity - settle).days,
        accrued_units=instr.accrued_interest(settle),
        residual=instr.residual_value(settle),
        unit_flows=unit_flows,
        factor=factor,
        cer_ref_date=ref_date,
        cer_projected=projected,
    )


def _projected_ars_flows(instr: Instrument, ctx: MarketContext, settle: date) -> list[TimedFlow]:
    out: list[tuple[date, float]] = []
    for f in instr.future_flows(settle):
        if instr.family == "CER":
            ref = ctx.calendar.add_business_days(f.date, -instr.cer_lag_bd)
            out.append((f.date, f.total * ctx.cer.value(ref) / float(instr.cer_base)))
        else:
            ref = ctx.calendar.add_business_days(f.date, -instr.fx_lag_bd)
            out.append((f.date, f.total * ctx.fx.value(ref)))
    return timed_flows(settle, out)


def _frequency(instr: Instrument) -> int:
    return instr.coupon_frequency_effective or 2


def evaluate(instr: Instrument, quote: float, ctx: MarketContext) -> Valuation:
    """Valúa el instrumento para un precio limpio `quote` (por `price_quote_per` VN)."""
    if quote is None or not math.isfinite(quote) or quote <= 0:
        raise YieldError("Precio inválido")
    s = _setup(instr, ctx)
    clean = quote * 100.0 / instr.price_quote_per
    accrued = s.accrued_units * s.factor
    dirty = clean + accrued
    unit_price = dirty / s.factor  # precio sucio en unidades del instrumento
    metrics: dict[str, float] = {}
    notes: list[str] = []

    if instr.is_zero_coupon:
        vf = s.unit_flows[0].amount
        unit_tir = tir_zero(vf, unit_price, s.days)
    else:
        unit_tir = xirr(s.unit_flows, unit_price)

    if instr.family == "FIXED":
        metrics["tir"] = unit_tir
        metrics["tem"] = tem_from_tir(unit_tir)
        if instr.is_zero_coupon:
            metrics["tna"] = tna_zero(s.unit_flows[0].amount, dirty, s.days)
            primary, secondary = "tna", "tir"
        else:
            metrics["tna"] = tna_compounded_from_tir(unit_tir, _frequency(instr))
            primary, secondary = "tir", "tna"
    else:
        key = "tir_real" if instr.family == "CER" else "tir_usd"
        metrics[key] = unit_tir
        metrics["tem"] = tem_from_tir(unit_tir)
        ars_flows = _projected_ars_flows(instr, ctx, s.settle)
        if instr.is_zero_coupon:
            payoff = ars_flows[0].amount
            metrics["tna_proy_ars"] = tna_zero(payoff, dirty, s.days)
            metrics["tir_proy_ars"] = tir_zero(payoff, dirty, s.days)
        else:
            tir_ars = xirr(ars_flows, dirty)
            metrics["tir_proy_ars"] = tir_ars
            metrics["tna_proy_ars"] = tna_compounded_from_tir(tir_ars, _frequency(instr))
        primary, secondary = key, "tna_proy_ars"
        if s.cer_projected:
            notes.append("Coeficiente CER proyectado con la inflación supuesta")

    try:
        duration = macaulay_duration(s.unit_flows, unit_tir)
    except (YieldError, OverflowError, ZeroDivisionError):
        duration = None

    technical_value = _technical_value_units(instr, s) * s.factor
    return Valuation(
        quote=quote,
        clean=clean,
        accrued=accrued,
        dirty=dirty,
        settle=s.settle,
        days=s.days,
        metrics=metrics,
        primary_key=primary,
        secondary_key=secondary,
        duration=duration,
        residual=s.residual,
        technical_value=technical_value,
        parity=dirty / technical_value if technical_value > 0 else None,
        cer_coef=s.factor if instr.family == "CER" else None,
        cer_ref_date=s.cer_ref_date,
        cer_projected=s.cer_projected,
        fx_ref=s.factor if instr.family == "DL" else None,
        notes=notes,
    )


def _technical_value_units(instr: Instrument, s: _Setup) -> float:
    """Valor técnico en unidades del instrumento: residual + corridos.

    Cero cupón capitalizable (LECAP, BONCAP: un único pago con interés): el capital se
    acrecienta geométricamente entre emisión y vencimiento,
    VT = VN · (VF/VN)^(días transcurridos / días totales).
    """
    flow = instr.schedule[0]
    if instr.is_zero_coupon and flow.interest > 0 and flow.amortization > 0:
        total = (flow.date - instr.issue_date).days
        elapsed = min(max((s.settle - instr.issue_date).days, 0), total)
        return flow.amortization * (flow.total / flow.amortization) ** (elapsed / total)
    return s.residual + s.accrued_units


def quote_for_primary(instr: Instrument, primary_yield: float, ctx: MarketContext) -> float:
    """Inversa de `evaluate`: precio limpio cotizado para un rendimiento principal dado
    (TNA para tasa fija cero cupón, TIR para el resto)."""
    s = _setup(instr, ctx)
    if instr.family == "FIXED" and instr.is_zero_coupon:
        dirty = price_from_tna_zero(s.unit_flows[0].amount, primary_yield, s.days)
    else:
        dirty = price_from_tir(s.unit_flows, primary_yield) * s.factor
    clean = dirty - s.accrued_units * s.factor
    return clean * instr.price_quote_per / 100.0


def adjust_price(base_price: float, pct: float) -> float:
    """Precio de oficón: precio de referencia × (1 + pct/100). +0,50 sube el precio 0,50%."""
    return base_price * (1.0 + pct / 100.0)


@dataclass(frozen=True)
class LogFit:
    a: float
    b: float
    sigma: float
    n: int

    def at(self, days: float) -> float:
        return self.a + self.b * math.log(days)


def fit_log_curve(points: Sequence[tuple[float, float]]) -> LogFit | None:
    """Ajuste por mínimos cuadrados y = a + b·ln(días) con desvío de residuos (n−2 g.l.)."""
    pts = [(x, y) for x, y in points if x and x > 0 and y is not None and math.isfinite(y)]
    n = len(pts)
    if n < 3:
        return None
    xs = [math.log(x) for x, _ in pts]
    ys = [y for _, y in pts]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    ssr = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    sigma = math.sqrt(ssr / (n - 2)) if n > 2 else 0.0
    return LogFit(a=a, b=b, sigma=sigma, n=n)
