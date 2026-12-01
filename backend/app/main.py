"""API FastAPI: cajoneras de bonos soberanos y rendimientos calculados desde las puntas."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import secrets
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .finance.calendar_ar import BusinessCalendar
from .finance.instruments import Instrument, instrument_from_dict
from .finance.yields import YieldError
from .finance.analytics import evaluate
from .providers.base import MarketDataProvider, ProviderError
from .providers.demo import DemoProvider
from .providers.docta import DoctaClient
from .providers.iol import IolProvider
from .providers.primary import PrimaryProvider
from .services.docta_catalog import DoctaCatalog
from .services.docta_service import DoctaService
from .services.market import MarketService, market_session, parse_hours
from .services.reference import ReferenceService
from .services.snapshot import SnapshotParams, build_snapshot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("cajoneras")

DISCLAIMER = (
    "Los datos pueden tener demora. Los cálculos son orientativos y no constituyen "
    "asesoramiento financiero ni una recomendación de inversión."
)


# --------------------------------------------------------------------------- carga
def load_calendar(path: Path) -> BusinessCalendar:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return BusinessCalendar()
    return BusinessCalendar(
        add=[date.fromisoformat(d) for d in raw.get("add", [])],
        remove=[date.fromisoformat(d) for d in raw.get("remove", [])],
    )


def curated_tickers(settings: Settings) -> set[str]:
    """Tickers de instruments.json (también los deshabilitados): tienen prioridad sobre Docta."""
    raw = json.loads(settings.instruments_file.read_text(encoding="utf-8"))
    return {item["ticker"].upper() for item in raw["instruments"]}


def load_instruments(settings: Settings, catalog: DoctaCatalog | None = None) -> list[Instrument]:
    """instruments.json (con los flujos de Docta si confirman la estructura) más los instrumentos
    del catálogo automático de Docta que no estén en ese archivo."""
    raw = json.loads(settings.instruments_file.read_text(encoding="utf-8"))
    overlay: dict = {}
    if settings.use_docta_flows and settings.docta_overlay_file.exists():
        overlay = json.loads(settings.docta_overlay_file.read_text(encoding="utf-8")).get("instruments", {})
    out = []
    for item in raw["instruments"]:
        if item.get("enabled", True) is False:
            continue
        out.append(instrument_from_dict(item, overlay.get(item["ticker"].upper())))
    if catalog is not None:
        for item in catalog.definitions(exclude={item["ticker"].upper() for item in raw["instruments"]}):
            try:
                out.append(instrument_from_dict(item))
            except (ValueError, KeyError) as exc:
                log.warning("Catálogo de Docta: %s descartado (%s)", item.get("ticker"), exc)
    return out


@dataclass
class AppState:
    settings: Settings
    calendar: BusinessCalendar
    instruments: list[Instrument]
    reference: ReferenceService
    market: MarketService
    catalog: DoctaCatalog | None = None
    docta: DoctaService | None = None

    def reload_instruments(self) -> None:
        """Vuelve a armar la lista (p. ej. tras sumar instrumentos del catálogo de Docta)."""
        self.instruments = load_instruments(self.settings, self.catalog)
        if self.market is not None:
            self.market.instruments = self.active_instruments()

    def dl_tickers(self) -> list[str]:
        """Dollar linked activos, del más corto al más largo (para pedir el TC a Docta)."""
        return [i.ticker for i in sorted(self.active_instruments(), key=lambda i: i.maturity) if i.family == "DL"]

    def instrument(self, ticker: str) -> Instrument:
        for i in self.instruments:
            if i.ticker == ticker.upper():
                return i
        raise HTTPException(404, f"Ticker desconocido: {ticker}")

    def active_instruments(self) -> list[Instrument]:
        """Excluye los que ya vencieron a la fecha de liquidación."""
        ctx = self.reference.context()
        return [
            i for i in self.instruments
            if ctx.calendar.settlement_date(ctx.trade_date, i.settlement_days) < i.maturity
        ]


def build_provider(settings: Settings, reference: ReferenceService) -> MarketDataProvider:
    """Fuente de puntas según MARKET_SOURCE. Sin credenciales cae en datos simulados (con aviso)."""
    missing = ""
    if settings.market_source == "iol":
        if settings.iol_configured:
            return IolProvider(settings)
        missing = "faltan IOL_USERNAME e IOL_PASSWORD en backend/.env"
    elif settings.market_source == "primary":
        if settings.primary_configured:
            return PrimaryProvider(settings)
        missing = "faltan PRIMARY_USERNAME y PRIMARY_PASSWORD en backend/.env"
    elif settings.market_source != "demo":
        missing = f"MARKET_SOURCE={settings.market_source} no reconocido"
    demo = DemoProvider(lambda: reference.context(), depth=settings.book_depth)
    if missing:
        log.warning("Se usan puntas simuladas: %s", missing)
        demo.label = f"Datos simulados ({missing})"
    return demo


ACCESS_COOKIE = "cajoneras_acceso"
ACCESS_DENIED_HTML = """<!doctype html><html lang="es-AR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Acceso restringido</title>
<body style="font-family:system-ui,sans-serif;max-width:32rem;margin:15vh auto;padding:0 1rem;color:#07205d">
<h1 style="font-size:1.3rem">Acceso restringido</h1>
<p>Abrí la app con el link completo, el que termina en <code>?clave=…</code>.
Después de entrar una vez, este navegador la recuerda.</p></body></html>"""


def install_access_guard(app: FastAPI, key: str) -> None:
    """Solo deja pasar a quien abrió el link con ?clave=<ACCESS_KEY> (queda guardada en una cookie)."""

    @app.middleware("http")
    async def access_guard(request: Request, call_next):
        if request.url.path == "/api/health":
            return await call_next(request)
        cookie = request.cookies.get(ACCESS_COOKIE, "")
        if cookie and secrets.compare_digest(cookie, key):
            return await call_next(request)
        given = request.query_params.get("clave", "")
        if given and secrets.compare_digest(given, key):
            rest = [(k, v) for k, v in request.query_params.multi_items() if k != "clave"]
            location = request.url.path + (f"?{urlencode(rest)}" if rest else "")
            resp = RedirectResponse(location, status_code=303)
            https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
            resp.set_cookie(ACCESS_COOKIE, key, max_age=365 * 24 * 3600, httponly=True, samesite="lax", secure=https)
            return resp
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Acceso restringido: falta la clave"}, status_code=401)
        return HTMLResponse(ACCESS_DENIED_HTML, status_code=401)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        calendar = load_calendar(settings.holidays_file)
        catalog = (
            DoctaCatalog(
                settings.docta_catalog_file,
                refresh_hours=settings.docta_catalog_refresh_hours,
                spacing=settings.docta_request_spacing_seconds,
            )
            if settings.use_docta_catalog
            else None
        )
        instruments = load_instruments(settings, catalog)
        reference = ReferenceService(settings, calendar)
        provider = build_provider(settings, reference)
        state = AppState(settings, calendar, instruments, reference, None, catalog)  # type: ignore[arg-type]
        market = MarketService(
            provider,
            state.active_instruments(),
            refresh_seconds=settings.refresh_seconds,
            stale_after=settings.stale_after,
            max_retries=settings.max_retries,
            backoff=settings.retry_backoff_seconds,
            session=None
            if provider.simulated or settings.poll_outside_hours
            else market_session(calendar, parse_hours(settings.market_hours)),
        )
        state.market = market
        app.state.cj = state
        reference.start()
        market.start()
        log.info("Fuente de puntas: %s · %d instrumentos", provider.label, len(market.instruments))

        boot: asyncio.Task | None = None
        if settings.docta_configured:
            state.docta = DoctaService(
                settings,
                reference,
                catalog,
                curated=curated_tickers(settings),
                dl_tickers=state.dl_tickers,
                on_catalog_change=state.reload_instruments,
            )

            async def docta_boot() -> None:
                """TC y catálogo de Docta sin demorar el arranque. Si el catálogo suma
                instrumentos, se piden sus puntas una vez (sigue siendo parte del arranque)."""
                before = {i.ticker for i in market.instruments}
                try:
                    await state.docta.startup()
                except Exception as exc:  # noqa: BLE001
                    log.warning("Docta al arrancar: %s", exc)
                if {i.ticker for i in market.instruments} - before:
                    log.info("Docta sumó instrumentos: %d en total", len(market.instruments))
                    await market.refresh_now()
                state.docta.start()

            boot = asyncio.create_task(docta_boot(), name="docta-boot")
        try:
            yield
        finally:
            if boot is not None and not boot.done():
                boot.cancel()
            if state.docta is not None:
                await state.docta.stop()
            await market.stop()
            await reference.stop()

    app = FastAPI(title="Cajoneras · Soberanos AR", version="1.0.0", lifespan=lifespan)
    if settings.access_key:
        install_access_guard(app, settings.access_key)

    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"], allow_headers=["*"]
    )

    def st() -> AppState:
        return app.state.cj

    @app.get("/api/health")
    async def health():
        s = st()
        return {"ok": True, "source": s.market.provider.name, "stale": s.market.is_stale()}

    @app.get("/api/config")
    async def config():
        s = st()
        return {
            "disclaimer": DISCLAIMER,
            "refresh_seconds": settings.refresh_seconds,
            "stale_after_seconds": settings.stale_after,
            "book_depth": settings.book_depth,
            "defaults": {
                "target_nominal": settings.default_target_nominal,
                "adj_pct": 0.0,
                "adj_side": "mid",
                "cer_infl": settings.default_cer_monthly_inflation * 100,
                "dl_dev": settings.default_dl_monthly_devaluation * 100,
            },
            "source": {
                "name": s.market.provider.name,
                "label": s.market.provider.label,
                "simulated": s.market.provider.simulated,
            },
            "docta_configured": settings.docta_configured,
            "docta": s.docta.describe() if s.docta else None,
            "instrument_count": len(s.market.instruments),
            "reference": s.reference.describe(),
        }

    @app.get("/api/snapshot")
    async def snapshot(
        target_nominal: float = Query(None, gt=0, le=1e12, description="Nominal objetivo (VN)"),
        adj_pct: float = Query(0.0, ge=-50, le=50, description="Ajuste de oficón en %"),
        adj_side: Literal["bid", "ask", "mid"] = Query("mid"),
        cer_infl: float = Query(None, ge=-20, le=100, description="Inflación mensual supuesta en %"),
        dl_dev: float = Query(None, ge=-20, le=100, description="Devaluación mensual supuesta en %"),
        tc: float = Query(None, gt=0, description="TC de referencia (A3500); vacío = último BCRA"),
    ):
        s = st()
        infl = settings.default_cer_monthly_inflation if cer_infl is None else cer_infl / 100
        dev = settings.default_dl_monthly_devaluation if dl_dev is None else dl_dev / 100
        ctx = s.reference.context(cer_monthly_inflation=infl, dl_monthly_devaluation=dev, tc_override=tc)
        params = SnapshotParams(
            target_nominal=target_nominal or settings.default_target_nominal,
            adj_pct=adj_pct,
            adj_side=adj_side,
            cer_monthly_inflation=infl,
            dl_monthly_devaluation=dev,
            tc_override=tc,
        )
        snap = build_snapshot(s.market, s.market.instruments, ctx, params)
        snap["reference"] = s.reference.describe()
        snap["disclaimer"] = DISCLAIMER
        return snap

    @app.post("/api/refresh")
    async def refresh():
        """Consulta la fuente de puntas en el momento (botón 'Actualizar puntas').
        También actualiza el TC de los dollar linked desde Docta."""
        s = st()
        market = s.market
        if s.docta is not None:
            ok, _ = await asyncio.gather(market.refresh_now(), s.docta.refresh_fx())
        else:
            ok = await market.refresh_now()
        return {
            "ok": ok,
            "error": market.status.last_error,
            "last_success": market.status.last_success.isoformat() if market.status.last_success else None,
        }

    @app.post("/api/docta/sync")
    async def docta_sync(force: bool = False):
        """Vuelve a pedir el catálogo de Docta (force=true: también los instrumentos ya guardados)."""
        s = st()
        if s.docta is None:
            raise HTTPException(400, "Docta no está configurado (DOCTA_CLIENT_ID / DOCTA_CLIENT_SECRET)")
        res = await s.docta.sync_catalog(force=force)
        if res is None:
            raise HTTPException(502, s.docta.catalog_error or "No se pudo sincronizar el catálogo de Docta")
        return {
            "summary": res.summary(),
            "added": res.added,
            "updated": res.updated,
            "errors": res.errors,
            "skipped": res.skipped,
            "instrument_count": len(s.market.instruments),
        }

    @app.get("/api/instruments")
    async def instruments():
        return [_terms(i) for i in st().instruments]

    @app.get("/api/instruments/{ticker}")
    async def instrument(ticker: str):
        s = st()
        i = s.instrument(ticker)
        ctx = s.reference.context()
        settle = ctx.calendar.settlement_date(ctx.trade_date, i.settlement_days)
        data = _terms(i)
        data["settle"] = settle.isoformat()
        data["flows"] = [
            {
                "date": f.date.isoformat(),
                "interest": f.interest,
                "amortization": f.amortization,
                "total": f.total,
                "residual_before": f.residual_before,
                "future": f.date > settle,
            }
            for f in i.schedule
        ]
        return data

    @app.get("/api/validate/{ticker}")
    async def validate(ticker: str, side: Literal["bid", "ask", "mid"] = "mid"):
        """Compara nuestro cálculo con la calculadora de Docta para el mismo precio sucio."""
        s = st()
        if not settings.docta_configured:
            raise HTTPException(400, "Docta no está configurado (DOCTA_CLIENT_ID / DOCTA_CLIENT_SECRET)")
        instr = s.instrument(ticker)
        entry = s.market.status.books.get(instr.ticker)
        book = entry.book if entry else None
        price = None
        if book:
            price = {"bid": book.best_bid.price if book.best_bid else None,
                     "ask": book.best_ask.price if book.best_ask else None,
                     "mid": book.mid}[side]
        if price is None:
            raise HTTPException(409, f"Sin precio {side} para {instr.ticker}")
        ctx = s.reference.context()
        try:
            ours = evaluate(instr, price, ctx)
        except YieldError as exc:
            raise HTTPException(422, str(exc)) from exc
        client = DoctaClient(settings)
        try:
            theirs = await client.pricer(instr.ticker, ours.dirty, instr.settlement_days, ctx.trade_date)
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc
        finally:
            await client.aclose()
        return {
            "ticker": instr.ticker,
            "side": side,
            "price": price,
            "ours": {"dirty": ours.dirty, "accrued": ours.accrued, "settle": ours.settle.isoformat(),
                     "metrics": ours.metrics, "primary_key": ours.primary_key},
            "docta": theirs,
            "note": "Docta: tir/tna en decimales. Su TNA puede usar otra convención que la nuestra.",
        }

    # ------------------------------------------------------------- frontend build
    dist = settings.frontend_dist
    if dist.exists() and (dist / "index.html").exists():
        if (dist / "assets").exists():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


def _terms(i: Instrument) -> dict:
    return {
        "ticker": i.ticker,
        "family": i.family,
        "kind": i.kind,
        "name": i.name,
        "issue_date": i.issue_date.isoformat(),
        "maturity": i.maturity.isoformat(),
        "face_value": i.face_value,
        "day_count": i.day_count,
        "settlement_days": i.settlement_days,
        "coupon_rate": i.coupon_rate,
        "coupon_frequency": i.coupon_frequency_effective,
        "redemption": i.redemption,
        "cer_base": i.cer_base,
        "cer_lag_bd": i.cer_lag_bd,
        "fx_lag_bd": i.fx_lag_bd,
        "price_quote_per": i.price_quote_per,
        "zero_coupon": i.is_zero_coupon,
        "verified": i.verified,
        "source": i.source,
        "notes": i.notes,
        "explicit_flows": i.explicit_flows is not None,
    }


app = create_app()
