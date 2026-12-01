"""Tareas contra Docta: TC de los dollar linked y catálogo automático de instrumentos.

- TC: el `tc_oficial` de la calculadora de Docta (una consulta con un DL cualquiera). Se pide al
  arrancar, cada DOCTA_FX_REFRESH_MINUTES y con el botón "Actualizar puntas".
- Catálogo: al arrancar y cada DOCTA_CATALOG_REFRESH_HOURS se baja la lista de tasa fija, CER y
  dollar linked; solo se piden los flujos de los tickers nuevos (ver docta_catalog.py).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable

from ..config import Settings, now_ar
from ..providers.base import ProviderError
from ..providers.docta import DoctaClient, pricer_fields
from .docta_catalog import DoctaCatalog, SyncResult
from .reference import ReferenceService

log = logging.getLogger(__name__)


class DoctaService:
    def __init__(
        self,
        settings: Settings,
        reference: ReferenceService,
        catalog: DoctaCatalog | None,
        curated: set[str],
        dl_tickers: Callable[[], list[str]],
        on_catalog_change: Callable[[], None],
        client: DoctaClient | None = None,
    ):
        self.s = settings
        self.reference = reference
        self.catalog = catalog
        self.curated = curated
        self.dl_tickers = dl_tickers
        self.on_catalog_change = on_catalog_change
        self.client = client or DoctaClient(settings)
        self.catalog_error: str | None = None
        self._task: asyncio.Task | None = None
        self._fx_lock = asyncio.Lock()

    @property
    def fx_enabled(self) -> bool:
        return self.s.dl_fx_source == "docta"

    # ------------------------------------------------------------------ TC
    async def refresh_fx(self) -> bool:
        """Pide a la calculadora de Docta el TC que usa para los dollar linked."""
        if not self.fx_enabled:
            return False
        async with self._fx_lock:
            tickers = self.dl_tickers()
            if not tickers:
                self.reference.set_docta_fx_error("No hay dollar linked activos para consultar el TC")
                return False
            trade = self.reference.calendar.next_business_day(now_ar().date())
            last_error = "Docta no informó tc_oficial"
            for ticker in tickers[:3]:  # si un ticker falla, se prueba con otro
                try:
                    raw = await self.client.pricer(ticker, 0.05, 1, trade, target="tir")
                except ProviderError as exc:
                    last_error = str(exc)
                    if "autenticación" in last_error or "conectar" in last_error:
                        break  # credenciales o red: otro ticker daría lo mismo
                    continue
                tc = pricer_fields(raw).get("tc_oficial")
                try:
                    value = float(tc)
                except (TypeError, ValueError):
                    continue
                if value > 0:
                    self.reference.set_docta_fx(value, trade)
                    log.info("TC dollar linked de Docta: %.4f (%s)", value, ticker)
                    return True
            self.reference.set_docta_fx_error(last_error)
            log.warning("TC de Docta: %s", last_error)
            return False

    # ------------------------------------------------------------------ catálogo
    async def sync_catalog(self, force: bool = False) -> SyncResult | None:
        if self.catalog is None:
            return None
        today = self.reference.calendar.next_business_day(now_ar().date())
        try:
            res = await self.catalog.sync(self.client, today, curated=self.curated, force=force)
        except ProviderError as exc:
            self.catalog_error = self.catalog.last_error = str(exc)
            log.warning("Catálogo de Docta: %s", exc)
            return None
        self.catalog_error = None
        if res.fx and self.fx_enabled:
            self.reference.set_docta_fx(res.fx, today)
        if res.added or res.updated:
            self.on_catalog_change()
        return res

    # ------------------------------------------------------------------ ciclo
    async def startup(self) -> SyncResult | None:
        await self.refresh_fx()
        if self.catalog is not None and (self.catalog.due() or not self.catalog.entries):
            return await self.sync_catalog()
        return None

    async def run(self) -> None:
        period = max(60.0, self.s.docta_fx_refresh_minutes * 60)
        while True:
            await asyncio.sleep(period)
            try:
                await self.refresh_fx()
                if self.catalog is not None and self.catalog.due():
                    await self.sync_catalog()
            except Exception as exc:  # noqa: BLE001 - el ciclo no debe morir
                log.warning("Docta: %s", exc)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="docta-refresh")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.client.aclose()

    def describe(self) -> dict:
        out = {"fx_source": self.s.dl_fx_source, "catalog": None, "catalog_error": self.catalog_error}
        if self.catalog is not None:
            out["catalog"] = self.catalog.describe()
        return out
