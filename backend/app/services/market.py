"""Polling de puntas con reintentos, backoff y detección de datos desactualizados."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timezone
from typing import Callable

from ..config import now_ar
from ..finance.calendar_ar import BusinessCalendar

from ..finance.instruments import Instrument
from ..finance.orderbook import OrderBook
from ..providers.base import MarketDataProvider

log = logging.getLogger(__name__)

CLOSED_CHECK_SECONDS = 60.0


def parse_hours(text: str) -> tuple[dtime, dtime]:
    """'10:30-17:05' -> (10:30, 17:05)."""
    a, b = (part.strip() for part in text.split("-", 1))
    return dtime.fromisoformat(a), dtime.fromisoformat(b)


def market_session(calendar: BusinessCalendar, hours: tuple[dtime, dtime]) -> Callable[[], bool]:
    """Indica si ahora (hora argentina) es día hábil y está dentro del horario de mercado."""

    def is_open() -> bool:
        now = now_ar()
        return calendar.is_business_day(now.date()) and hours[0] <= now.time().replace(tzinfo=None) <= hours[1]

    return is_open


@dataclass
class BookEntry:
    book: OrderBook | None = None
    updated_at: datetime | None = None  # último dato bueno para este ticker
    error: str | None = None


@dataclass
class FeedStatus:
    last_attempt: datetime | None = None
    last_success: datetime | None = None
    last_error: str | None = None
    consecutive_failures: int = 0
    cycles: int = 0
    books: dict[str, BookEntry] = field(default_factory=dict)


class MarketService:
    def __init__(
        self,
        provider: MarketDataProvider,
        instruments: list[Instrument],
        refresh_seconds: float,
        stale_after: float,
        max_retries: int = 3,
        backoff: float = 0.5,
        session: Callable[[], bool] | None = None,
    ):
        self.provider = provider
        self.instruments = instruments
        self.auto = refresh_seconds > 0  # False = solo manual (botón)
        self.refresh_seconds: float | None = max(1.0, refresh_seconds) if self.auto else None
        self.stale_after = stale_after
        self.max_retries = max(0, max_retries)
        self.backoff = max(0.0, backoff)
        self.status = FeedStatus()
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._session = session  # None = consultar siempre (fuente simulada o POLL_OUTSIDE_HOURS)
        self._forced = False
        self._poll_lock = asyncio.Lock()  # un solo ciclo a la vez (automático o pedido con el botón)

    @property
    def market_open(self) -> bool:
        return True if self._session is None else self._session()

    def should_poll(self) -> bool:
        """Fuera de horario solo se consulta al arrancar (para mostrar el último estado) o a pedido."""
        return self._forced or self.status.cycles == 0 or (self.auto and self.market_open)

    async def poll_once(self) -> bool:
        """Un ciclo de actualización con hasta `max_retries` reintentos. True si hubo datos."""
        st = self.status
        st.last_attempt = datetime.now(timezone.utc)
        st.cycles += 1
        error: str | None = None
        for attempt in range(self.max_retries + 1):
            try:
                results = await self.provider.fetch_books(self.instruments)
            except Exception as exc:  # noqa: BLE001
                error = str(exc) or exc.__class__.__name__
                log.warning("Fuente %s, intento %d: %s", self.provider.name, attempt + 1, error)
                if attempt < self.max_retries:
                    await asyncio.sleep(self.backoff * (2**attempt))
                continue
            now = datetime.now(timezone.utc)
            ok = 0
            for ticker, res in results.items():
                entry = st.books.setdefault(ticker, BookEntry())
                if isinstance(res, Exception):
                    entry.error = str(res) or res.__class__.__name__
                else:
                    entry.book, entry.updated_at, entry.error = res, now, None
                    ok += 1
            if ok:
                st.last_success = now
                st.last_error = None if ok == len(results) else f"{len(results) - ok} instrumento(s) sin datos"
                st.consecutive_failures = 0
                return True
            error = "Ningún instrumento devolvió datos"
            if attempt < self.max_retries:
                await asyncio.sleep(self.backoff * (2**attempt))
        st.last_error = error
        st.consecutive_failures += 1
        return False

    def is_stale(self, ts: datetime | None = None) -> bool:
        if not self.auto or not self.market_open:
            return False  # modo manual o mercado cerrado: el dato no se espera que cambie solo
        ref = ts if ts is not None else self.status.last_success
        if ref is None:
            return True
        return (datetime.now(timezone.utc) - ref).total_seconds() > self.stale_after

    async def run(self) -> None:
        while True:
            if self.should_poll():
                self._forced = False
                started = time.monotonic()
                async with self._poll_lock:
                    await self.poll_once()
                elapsed = time.monotonic() - started
                if self.refresh_seconds is None:
                    delay = CLOSED_CHECK_SECONDS
                else:
                    # Tras fallas consecutivas se espera más (máx. 60 s) para no saturar la fuente.
                    penalty = min(60.0, self.refresh_seconds * (2 ** min(self.status.consecutive_failures, 3) - 1))
                    delay = max(0.5, self.refresh_seconds + penalty - elapsed)
            else:
                delay = CLOSED_CHECK_SECONDS
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def refresh_now(self) -> bool:
        """Consulta la fuente ya (también con el mercado cerrado) y espera el resultado.
        Si hay un ciclo en curso, espera a que termine y usa ese resultado."""
        if self._poll_lock.locked():
            async with self._poll_lock:
                return self.status.consecutive_failures == 0
        async with self._poll_lock:
            return await self.poll_once()

    def trigger(self) -> None:
        """Fuerza un refresco inmediato (también con el mercado cerrado)."""
        self._forced = True
        self._wake.set()

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="market-poll")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.provider.aclose()
