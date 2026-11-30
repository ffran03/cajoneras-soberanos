"""Cajonera (order book) y precio promedio ponderado por volumen.

`size` es valor nominal (VN). Para comprar se recorren las puntas vendedoras (asks, de
menor a mayor precio); para vender, las compradoras (bids, de mayor a menor).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Sequence


@dataclass(frozen=True)
class Level:
    price: float
    size: float


@dataclass
class OrderBook:
    bids: list[Level] = field(default_factory=list)
    asks: list[Level] = field(default_factory=list)
    timestamp: datetime | None = None
    last: Level | None = None

    def __post_init__(self) -> None:
        self.bids = normalize(self.bids, descending=True)
        self.asks = normalize(self.asks, descending=False)

    @property
    def best_bid(self) -> Level | None:
        return self.bids[0] if self.bids else None

    @property
    def best_ask(self) -> Level | None:
        return self.asks[0] if self.asks else None

    @property
    def mid(self) -> float | None:
        if self.best_bid and self.best_ask:
            return (self.best_bid.price + self.best_ask.price) / 2.0
        return None

    @property
    def bid_size(self) -> float:
        return sum(level.size for level in self.bids)

    @property
    def ask_size(self) -> float:
        return sum(level.size for level in self.asks)

    @property
    def crossed(self) -> bool:
        return bool(self.best_bid and self.best_ask and self.best_bid.price >= self.best_ask.price)


def normalize(levels: Iterable[Level], descending: bool) -> list[Level]:
    """Descarta niveles inválidos, agrega precios repetidos y ordena."""
    agg: dict[float, float] = {}
    for lvl in levels:
        if lvl.price is None or lvl.size is None:
            continue
        if lvl.price <= 0 or lvl.size <= 0:
            continue
        agg[lvl.price] = agg.get(lvl.price, 0.0) + lvl.size
    return [Level(p, s) for p, s in sorted(agg.items(), key=lambda kv: kv[0], reverse=descending)]


@dataclass(frozen=True)
class Fill:
    avg_price: float
    filled: float
    target: float
    levels_used: int
    complete: bool

    @property
    def fill_ratio(self) -> float:
        return self.filled / self.target if self.target else 0.0


def walk_book(levels: Sequence[Level], target_nominal: float) -> Fill | None:
    """Precio promedio ponderado al recorrer `levels` hasta `target_nominal` VN.

    Si la profundidad no alcanza, devuelve el promedio de lo disponible con
    `complete=False`. Devuelve None si no hay niveles o el objetivo no es positivo.
    """
    if target_nominal <= 0 or not levels:
        return None
    remaining = target_nominal
    notional = 0.0
    used = 0
    for lvl in levels:
        take = min(lvl.size, remaining)
        notional += take * lvl.price
        remaining -= take
        used += 1
        if remaining <= 1e-9:
            break
    filled = target_nominal - max(remaining, 0.0)
    return Fill(
        avg_price=notional / filled,
        filled=filled,
        target=target_nominal,
        levels_used=used,
        complete=remaining <= 1e-9,
    )
