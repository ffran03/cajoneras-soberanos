"""Puntas SIMULADAS para usar la app sin credenciales de mercado.

Los precios se generan a partir de una curva de rendimientos de referencia por familia
(con desvíos propios de cada ticker y una caminata aleatoria con reversión a la media),
y se convierten a precio con el mismo módulo financiero que valúa las puntas reales.
La UI muestra siempre la leyenda "SIMULADO" cuando esta fuente está activa.
"""
from __future__ import annotations

import math
import random
import zlib
from datetime import datetime, timezone
from typing import Callable

from ..finance.analytics import MarketContext, quote_for_primary
from ..finance.instruments import Instrument
from ..finance.orderbook import Level, OrderBook


def _ref_yield(instr: Instrument, days: int) -> float:
    d = max(days, 7)
    if instr.family == "FIXED":
        if instr.is_zero_coupon:
            return 0.205 + 0.028 * math.log(d / 15)  # TNA
        return 0.300 + 0.012 * math.log(d / 365)  # TIR
    if instr.family == "CER":
        return -0.012 + 0.021 * math.log(d / 30)  # TIR real
    return 0.020 + 0.012 * math.log(d / 30)  # TIR en USD


_SIZE_BASE = {"FIXED": 2_500_000.0, "CER": 1_500_000.0, "DL": 300_000.0}
_SIZE_ROUND = {"FIXED": 1_000.0, "CER": 1_000.0, "DL": 100.0}


def _tick(price: float) -> float:
    return 10.0 ** (math.floor(math.log10(price)) - 5)


def _round(price: float, tick: float) -> float:
    return round(round(price / tick) * tick, 10)


class DemoProvider:
    name = "demo"
    label = "Datos simulados"
    simulated = True

    def __init__(self, ctx_factory: Callable[[], MarketContext], depth: int = 5, seed: int | None = None):
        self._ctx_factory = ctx_factory
        self._depth = max(1, depth)
        self._rng = random.Random(seed)
        self._drift: dict[str, float] = {}

    @staticmethod
    def _offset(ticker: str) -> float:
        h = zlib.crc32(ticker.encode()) / 0xFFFFFFFF
        return (h - 0.5) * 0.008  # ±40 pb propios de cada ticker

    def _book(self, instr: Instrument, ctx: MarketContext) -> OrderBook:
        rng = self._rng
        settle = ctx.calendar.settlement_date(ctx.trade_date, instr.settlement_days)
        days = (instr.maturity - settle).days
        drift = 0.85 * self._drift.get(instr.ticker, 0.0) + rng.gauss(0.0, 0.0004)
        self._drift[instr.ticker] = drift
        fair = _ref_yield(instr, days) + self._offset(instr.ticker) + drift
        mid = quote_for_primary(instr, fair, ctx)
        tick = _tick(mid)
        horizon = min(days / 365.0, 3.0) / 3.0
        half = mid * (0.0004 + 0.0008 * horizon) * (0.6 + rng.random())
        step = mid * 0.00035
        base, rounding = _SIZE_BASE[instr.family], _SIZE_ROUND[instr.family]

        def side(sign: int) -> list[Level]:
            n = self._depth if rng.random() > 0.12 else rng.randint(1, max(1, self._depth // 2))
            out, price = [], mid + sign * half
            for i in range(n):
                if i:
                    price += sign * step * (0.5 + rng.random())
                size = max(rounding, round(base * math.exp(rng.gauss(-0.4, 0.8)) / rounding) * rounding)
                out.append(Level(_round(price, tick), size))
            return out

        last_px = _round(mid * (1 + rng.gauss(0, 0.0004)), tick)
        last_size = max(rounding, round(base * 0.2 * rng.random() / rounding) * rounding)
        return OrderBook(
            bids=side(-1),
            asks=side(+1),
            timestamp=datetime.now(timezone.utc),
            last=Level(last_px, last_size),
        )

    async def fetch_books(self, instruments: list[Instrument]) -> dict[str, OrderBook | Exception]:
        ctx = self._ctx_factory()
        out: dict[str, OrderBook | Exception] = {}
        for instr in instruments:
            try:
                out[instr.ticker] = self._book(instr, ctx)
            except Exception as exc:  # noqa: BLE001
                out[instr.ticker] = exc
        return out

    async def aclose(self) -> None:
        return None
