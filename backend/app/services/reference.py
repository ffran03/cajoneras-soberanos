"""Valores de referencia con caché en disco y respaldo.

- CER y A3500: BCRA.
- TC de los dollar linked: por defecto el `tc_oficial` que usa la calculadora de Docta
  (DL_FX_SOURCE=docta). Si Docta no respondió nunca, se usa el A3500 del BCRA.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ..config import Settings, now_ar
from ..finance.analytics import MarketContext
from ..finance.calendar_ar import BusinessCalendar
from ..finance.indices import FxProjection, IndexSeries
from ..providers.bcra import BcraClient

log = logging.getLogger(__name__)


@dataclass
class RefStatus:
    source: str  # "BCRA", "caché", "respaldo"
    fetched_at: datetime | None
    error: str | None


class ReferenceService:
    def __init__(self, settings: Settings, calendar: BusinessCalendar):
        self.s = settings
        self.calendar = calendar
        self.cache_file: Path = settings.cache_dir / "reference.json"
        self.cer_points: dict[date, float] = {settings.cer_fallback_date: settings.cer_fallback_value}
        self.fx_points: dict[date, float] = {settings.tc_fallback_date: settings.tc_fallback_value}
        self.status = RefStatus("respaldo", None, None)
        # TC de Docta: (fecha de operación, valor) y cuándo se obtuvo.
        self.docta_fx: tuple[date, float] | None = None
        self.docta_fx_at: datetime | None = None
        self.docta_fx_error: str | None = None
        self._load_cache()
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ caché
    def _load_cache(self) -> None:
        try:
            raw = json.loads(self.cache_file.read_text(encoding="utf-8"))
            cer = {date.fromisoformat(k): float(v) for k, v in raw["cer"].items()}
            fx = {date.fromisoformat(k): float(v) for k, v in raw["fx"].items()}
            if cer and fx:
                self.cer_points, self.fx_points = cer, fx
                fetched = raw.get("fetched_at")
                self.status = RefStatus("caché", datetime.fromisoformat(fetched) if fetched else None, None)
            dfx = raw.get("docta_fx")
            if dfx and dfx.get("value"):
                self.docta_fx = (date.fromisoformat(dfx["date"]), float(dfx["value"]))
                self.docta_fx_at = datetime.fromisoformat(dfx["fetched_at"]) if dfx.get("fetched_at") else None
        except FileNotFoundError:
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("No se pudo leer la caché de referencias: %s", exc)

    def _save_cache(self) -> None:
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(
                json.dumps(
                    {
                        "fetched_at": self.status.fetched_at.isoformat() if self.status.fetched_at else None,
                        "cer": {d.isoformat(): v for d, v in sorted(self.cer_points.items())},
                        "fx": {d.isoformat(): v for d, v in sorted(self.fx_points.items())},
                        "docta_fx": {
                            "date": self.docta_fx[0].isoformat(),
                            "value": self.docta_fx[1],
                            "fetched_at": self.docta_fx_at.isoformat() if self.docta_fx_at else None,
                        }
                        if self.docta_fx
                        else None,
                    },
                    indent=1,
                ),
                encoding="utf-8",
            )
        except OSError as exc:
            log.warning("No se pudo guardar la caché de referencias: %s", exc)

    # ------------------------------------------------------------------ refresco
    async def refresh(self) -> None:
        if not self.s.reference_enabled:
            return
        verify: str | bool = self.s.bcra_ca_bundle or True
        client = BcraClient(self.s.bcra_base_url, timeout=self.s.request_timeout_seconds, verify=verify)
        today = now_ar().date()
        try:
            cer = await client.series(self.s.bcra_cer_id, today - timedelta(days=120), today + timedelta(days=60))
            fx = await client.series(self.s.bcra_a3500_id, today - timedelta(days=30), today)
            self.cer_points, self.fx_points = cer, fx
            self.status = RefStatus("BCRA", datetime.now(timezone.utc), None)
            self._save_cache()
        except Exception as exc:  # noqa: BLE001
            self.status = RefStatus(self.status.source, self.status.fetched_at, str(exc))
            log.warning("Referencias BCRA: %s", exc)
        finally:
            await client.aclose()

    async def run(self) -> None:
        while True:
            await self.refresh()
            await asyncio.sleep(max(60.0, self.s.reference_refresh_minutes * 60))

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="reference-refresh")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # ------------------------------------------------------------------ TC de Docta
    def set_docta_fx(self, value: float, as_of: date) -> None:
        """Guarda el tc_oficial de la calculadora de Docta (fecha = día de operación)."""
        self.docta_fx = (as_of, float(value))
        self.docta_fx_at = datetime.now(timezone.utc)
        self.docta_fx_error = None
        self._save_cache()

    def set_docta_fx_error(self, error: str) -> None:
        self.docta_fx_error = error

    @property
    def use_docta_fx(self) -> bool:
        return self.s.dl_fx_source == "docta" and self.docta_fx is not None

    def dl_fx(self) -> tuple[date, float, str]:
        """TC de referencia de los dollar linked: (fecha, valor, fuente)."""
        if self.use_docta_fx:
            d, v = self.docta_fx  # type: ignore[misc]
            return d, v, "Docta"
        d, v = self.fx_last
        return d, v, f"A3500 {self.status.source}"

    # ------------------------------------------------------------------ consultas
    @property
    def fx_last(self) -> tuple[date, float]:
        d = max(self.fx_points)
        return d, self.fx_points[d]

    def cer_series(self, monthly_inflation: float) -> IndexSeries:
        return IndexSeries(dict(self.cer_points), monthly_growth=monthly_inflation, source=self.status.source)

    def context(
        self,
        trade_date: date | None = None,
        cer_monthly_inflation: float | None = None,
        dl_monthly_devaluation: float | None = None,
        tc_override: float | None = None,
    ) -> MarketContext:
        trade = self.calendar.next_business_day(trade_date or now_ar().date())
        infl = self.s.default_cer_monthly_inflation if cer_monthly_inflation is None else cer_monthly_inflation
        dev = self.s.default_dl_monthly_devaluation if dl_monthly_devaluation is None else dl_monthly_devaluation
        fx_date, fx_value, fx_source = self.dl_fx()
        if tc_override:
            fx_value, fx_date, fx_source = tc_override, max(fx_date, trade), "manual"
        return MarketContext(
            trade_date=trade,
            calendar=self.calendar,
            cer=self.cer_series(infl),
            fx=FxProjection(spot=fx_value, spot_date=fx_date, monthly_devaluation=dev, source=fx_source),
        )

    def describe(self) -> dict:
        cer = self.cer_series(self.s.default_cer_monthly_inflation)
        today = now_ar().date()
        fx_date, fx_value = self.fx_last
        dl_date, dl_value, dl_source = self.dl_fx()
        return {
            "source": self.status.source,
            "fetched_at": self.status.fetched_at.isoformat() if self.status.fetched_at else None,
            "error": self.status.error,
            "cer": {
                "today": cer.value(today),
                "today_date": today.isoformat(),
                "last_published_date": cer.last_date.isoformat(),
                "last_published_value": cer.last_value,
                "implied_monthly": cer.implied_monthly_growth(30),
            },
            "a3500": {"value": fx_value, "date": fx_date.isoformat()},
            "tc_dl": {
                "value": dl_value,
                "date": dl_date.isoformat(),
                "source": dl_source,
                "configured": self.s.dl_fx_source,
                "fetched_at": self.docta_fx_at.isoformat() if dl_source == "Docta" and self.docta_fx_at else None,
                "error": self.docta_fx_error,
            },
        }
