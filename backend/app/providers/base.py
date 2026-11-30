"""Interfaz común de las fuentes de puntas."""
from __future__ import annotations

from typing import Protocol

from ..finance.instruments import Instrument
from ..finance.orderbook import OrderBook


class ProviderError(Exception):
    """Error de una fuente de datos externa (mensaje apto para mostrar en la UI)."""


class MarketDataProvider(Protocol):
    name: str  # identificador corto: "demo", "primary"
    label: str  # texto para la UI
    simulated: bool

    async def fetch_books(self, instruments: list[Instrument]) -> dict[str, OrderBook | Exception]:
        """Devuelve la cajonera de cada ticker, o la excepción si ese ticker falló."""
        ...

    async def aclose(self) -> None: ...
