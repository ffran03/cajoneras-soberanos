"""Valores de referencia (CER y A3500) desde el BCRA, con caché en disco y respaldo."""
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
                self.status = RefStatus("caché", datetime.fromisoformat(raw["fetched_at"]), None)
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
        fx_date, fx_value = self.fx_last
        if tc_override:
            fx_value, fx_date = tc_override, max(fx_date, trade)
        return MarketContext(
            trade_date=trade,
            calendar=self.calendar,
            cer=self.cer_series(infl),
            fx=FxProjection(spot=fx_value, spot_date=fx_date, monthly_devaluation=dev, source=self.status.source),
        )

    def describe(self) -> dict:
        cer = self.cer_series(self.s.default_cer_monthly_inflation)
        today = now_ar().date()
        fx_date, fx_value = self.fx_last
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
        }
