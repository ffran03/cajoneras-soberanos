"""Rendimientos: TNA simple, TIR (XIRR) y conversiones.

Convención: el tiempo de cada flujo es t = días(liquidación, pago) / 365 (ACT/365) y la
TIR es una tasa efectiva anual: P = Σ CF_i / (1 + TIR)^t_i.

XIRR: Newton-Raphson con derivada analítica. Criterio de convergencia explícito:
|f(r)| <= 1e-10 · max(1, P) y |Δr| <= 1e-12, con un máximo de 100 iteraciones. Si Newton
no converge (derivada nula, salto fuera del dominio r > -1 o tope de iteraciones) se
resuelve por bisección sobre un intervalo que contenga la raíz, con la misma tolerancia.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Sequence

DAYS_IN_YEAR = 365.0
XIRR_TOL = 1e-10
XIRR_STEP_TOL = 1e-12
XIRR_MAX_ITER = 100


class YieldError(ValueError):
    """No se pudo calcular un rendimiento con los datos dados."""


@dataclass(frozen=True)
class TimedFlow:
    t: float  # años (ACT/365) desde la liquidación
    amount: float


def timed_flows(settle: date, flows: Sequence[tuple[date, float]]) -> list[TimedFlow]:
    return [TimedFlow((d - settle).days / DAYS_IN_YEAR, a) for d, a in flows if d > settle]


# ------------------------------------------------------------------- tasa simple
def tna_zero(final_value: float, price: float, days: int, base: float = 365.0) -> float:
    """TNA = ((VF / P) − 1) × base / días."""
    if price <= 0:
        raise YieldError("El precio debe ser positivo")
    if days <= 0:
        raise YieldError("Los días al vencimiento deben ser positivos")
    return (final_value / price - 1.0) * base / days


def price_from_tna_zero(final_value: float, tna: float, days: int, base: float = 365.0) -> float:
    denom = 1.0 + tna * days / base
    if denom <= 0:
        raise YieldError("TNA fuera de dominio")
    return final_value / denom


def tir_zero(final_value: float, price: float, days: int) -> float:
    """TIR efectiva anual de un cero cupón: (VF / P)^(365/días) − 1."""
    if price <= 0 or final_value <= 0:
        raise YieldError("Precio y valor final deben ser positivos")
    if days <= 0:
        raise YieldError("Los días al vencimiento deben ser positivos")
    return (final_value / price) ** (DAYS_IN_YEAR / days) - 1.0


# ----------------------------------------------------------------- conversiones
def tem_from_tir(tir: float) -> float:
    """Tasa efectiva mensual (mes de 30 días, ACT/365)."""
    return (1.0 + tir) ** (30.0 / DAYS_IN_YEAR) - 1.0


def tna_compounded_from_tir(tir: float, frequency: int) -> float:
    """TNA con capitalización `frequency` veces por año equivalente a la TIR."""
    if frequency <= 0:
        raise YieldError("Frecuencia inválida")
    return ((1.0 + tir) ** (1.0 / frequency) - 1.0) * frequency


def tna_simple_from_tir(tir: float, days: int) -> float:
    """TNA simple a `days` días equivalente a la TIR."""
    if days <= 0:
        raise YieldError("Los días deben ser positivos")
    return ((1.0 + tir) ** (days / DAYS_IN_YEAR) - 1.0) * DAYS_IN_YEAR / days


def tir_from_tna_simple(tna: float, days: int) -> float:
    return (1.0 + tna * days / DAYS_IN_YEAR) ** (DAYS_IN_YEAR / days) - 1.0


# ------------------------------------------------------------------------ XIRR
def xnpv(rate: float, flows: Sequence[TimedFlow]) -> float:
    if rate <= -1.0:
        raise YieldError("La tasa debe ser mayor a −100%")
    base = 1.0 + rate
    return sum(f.amount / base**f.t for f in flows)


def _dxnpv(rate: float, flows: Sequence[TimedFlow]) -> float:
    base = 1.0 + rate
    return sum(-f.t * f.amount / base ** (f.t + 1.0) for f in flows)


def xirr(flows: Sequence[TimedFlow], price: float, guess: float = 0.1) -> float:
    """TIR efectiva anual tal que Σ CF/(1+r)^t = price."""
    if price <= 0:
        raise YieldError("El precio debe ser positivo")
    flows = [f for f in flows if f.t > 0]
    if not flows:
        raise YieldError("No hay flujos futuros")
    if any(f.amount < 0 for f in flows):
        raise YieldError("Flujos negativos no soportados")
    if sum(f.amount for f in flows) <= 0:
        raise YieldError("Los flujos futuros suman cero")
    tol = XIRR_TOL * max(1.0, price)

    rate = guess
    for _ in range(XIRR_MAX_ITER):
        try:
            value = xnpv(rate, flows) - price
            deriv = _dxnpv(rate, flows)
        except (OverflowError, ZeroDivisionError, YieldError):
            break
        if abs(value) <= tol:
            return rate
        if deriv == 0 or not math.isfinite(deriv):
            break
        step = value / deriv
        new_rate = rate - step
        if new_rate <= -1.0 or not math.isfinite(new_rate):
            break
        if abs(step) <= XIRR_STEP_TOL and abs(xnpv(new_rate, flows) - price) <= tol:
            return new_rate
        rate = new_rate
    return _bisect(flows, price, tol)


def _bisect(flows: Sequence[TimedFlow], price: float, tol: float) -> float:
    # f(r) = NPV(r) − P es decreciente en r para flujos positivos.
    lo, hi = -0.99, 1.0
    f_lo = xnpv(lo, flows) - price
    while f_lo < 0 and lo > -0.999999:
        lo = -1.0 + (1.0 + lo) / 10.0
        f_lo = xnpv(lo, flows) - price
    f_hi = xnpv(hi, flows) - price
    while f_hi > 0 and hi < 1e6:
        hi *= 4.0
        f_hi = xnpv(hi, flows) - price
    if f_lo < 0 or f_hi > 0:
        raise YieldError("No se encontró una TIR que iguale el precio")
    for _ in range(300):
        mid = (lo + hi) / 2.0
        f_mid = xnpv(mid, flows) - price
        if abs(f_mid) <= tol or (hi - lo) / 2.0 <= XIRR_STEP_TOL:
            return mid
        if f_mid > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def price_from_tir(flows: Sequence[TimedFlow], tir: float) -> float:
    return xnpv(tir, flows)


def macaulay_duration(flows: Sequence[TimedFlow], tir: float) -> float:
    """Duration de Macaulay en años."""
    base = 1.0 + tir
    pv = [f.amount / base**f.t for f in flows]
    total = sum(pv)
    if total <= 0:
        raise YieldError("Valor presente no positivo")
    return sum(f.t * v for f, v in zip(flows, pv)) / total


def modified_duration(flows: Sequence[TimedFlow], tir: float) -> float:
    return macaulay_duration(flows, tir) / (1.0 + tir)
