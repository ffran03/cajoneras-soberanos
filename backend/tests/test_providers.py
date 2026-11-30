"""Tests de fuentes de datos (con transportes HTTP simulados) y del servicio de polling."""
from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.finance import BusinessCalendar, FxProjection, IndexSeries, MarketContext, evaluate, instrument_from_dict
from app.finance.orderbook import OrderBook
from app.providers.base import ProviderError
from app.providers.bcra import BcraClient
from app.providers.demo import DemoProvider
from app.providers.docta import DoctaClient, cashflow_rows
from app.providers.iol import IolProvider, parse_depth
from app.providers.primary import PrimaryProvider, parse_marketdata
from app.services.market import MarketService

# Ejemplo de respuesta tomado de la documentación de Primary API (marketdata/get, depth=2).
PRIMARY_DOC_EXAMPLE = {
    "status": "OK",
    "marketData": {
        "SE": {"price": 180.3, "size": None, "date": 1669852800000},
        "LA": {"price": 179.85, "size": 4, "date": 1669995044232},
        "OF": [{"price": 179.8, "size": 1000}, {"price": 180.35, "size": 1000}],
        "OP": 180.35,
        "BI": [{"price": 179.75, "size": 275}, {"price": 178.95, "size": 514}],
    },
    "depth": 2,
    "aggregated": True,
}

LECAP = instrument_from_dict(
    {"ticker": "S29E7", "family": "FIXED", "issue_date": "2026-07-31", "maturity": "2027-01-29", "redemption": 112.616}
)


def settings(**kw):
    return dataclasses.replace(get_settings(), **kw)


class TestPrimary:
    def test_parse_ejemplo_documentacion(self):
        book = parse_marketdata(PRIMARY_DOC_EXAMPLE, "DLR/DIC23")
        assert [l.price for l in book.bids] == [179.75, 178.95]
        assert [l.size for l in book.asks] == [1000, 1000]
        assert book.last.price == 179.85

    def test_parse_error(self):
        with pytest.raises(ProviderError, match="doesn't exist"):
            parse_marketdata({"status": "ERROR", "description": "Product X:ROFX doesn't exist", "message": None}, "X")

    def test_parse_sin_puntas(self):
        book = parse_marketdata({"status": "OK", "marketData": {"BI": None, "OF": [], "LA": None}}, "X")
        assert book.bids == [] and book.asks == [] and book.last is None

    async def test_flujo_token_y_marketdata(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/auth/getToken":
                assert request.headers["X-Username"] == "u" and request.headers["X-Password"] == "p"
                return httpx.Response(200, headers={"X-Auth-Token": "tok"})
            assert request.headers["X-Auth-Token"] == "tok"
            seen.update(dict(request.url.params))
            return httpx.Response(200, json=PRIMARY_DOC_EXAMPLE)

        s = settings(primary_username="u", primary_password="p", primary_base_url="https://primary.test")
        prov = PrimaryProvider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        books = await prov.fetch_books([LECAP])
        assert isinstance(books["S29E7"], OrderBook)
        assert seen["symbol"] == "MERV - XMEV - S29E7 - 24hs"
        assert seen["entries"] == "BI,OF,LA" and seen["marketId"] == "ROFX"
        await prov.aclose()

    async def test_reautentica_ante_401(self):
        calls = {"auth": 0, "md": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/auth/getToken":
                calls["auth"] += 1
                return httpx.Response(200, headers={"X-Auth-Token": f"t{calls['auth']}"})
            calls["md"] += 1
            if request.headers["X-Auth-Token"] == "t1":
                return httpx.Response(401)
            return httpx.Response(200, json=PRIMARY_DOC_EXAMPLE)

        s = settings(primary_username="u", primary_password="p", primary_base_url="https://primary.test")
        prov = PrimaryProvider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        books = await prov.fetch_books([LECAP])
        assert isinstance(books["S29E7"], OrderBook) and calls["auth"] == 2
        await prov.aclose()

    async def test_credenciales_rechazadas(self):
        def handler(request):
            return httpx.Response(401)

        s = settings(primary_username="u", primary_password="mal", primary_base_url="https://primary.test")
        prov = PrimaryProvider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        with pytest.raises(ProviderError, match="autenticación"):
            await prov.fetch_books([LECAP])
        await prov.aclose()



def iol_env(data=None, error=None, status=200):
    """Sobre {meta, data, error} documentado por la API de IOL."""
    meta = {"method": "GET", "path": "/", "status_code": status, "timestamp": "2026-11-30T13:00:00Z", "trace_id": "t"}
    return {"meta": meta, "data": data, "error": error}


IOL_DEPTH = {
    "symbol": "S29E7", "market": "BCBA", "settlement_term": "T1", "lot_size": 1, "last_updated": "2026-11-30T10:00:00",
    "bids": [{"price": 108.10, "size": 200000, "position": 2}, {"price": 108.20, "size": 500000, "position": 1}],
    "asks": [{"price": 108.40, "size": 300000, "position": 1}, {"price": 108.55, "size": 1000000, "position": 2}],
}


def iol_settings(**kw):
    import tempfile
    from pathlib import Path

    kw.setdefault("cache_dir", Path(tempfile.mkdtemp()))
    return settings(iol_username="u", iol_password="p", iol_base_url="https://iol.test", **kw)


class TestIol:
    def test_parse_depth(self):
        book = parse_depth(iol_env(IOL_DEPTH), "S29E7")
        assert book.best_bid.price == 108.20 and book.best_ask.price == 108.40
        assert [l.size for l in book.bids] == [500000, 200000]

    def test_parse_error_envelope(self):
        with pytest.raises(ProviderError, match="Símbolo inválido"):
            parse_depth(iol_env(None, {"message": "Símbolo inválido", "code": "X", "details": None}), "ZZ")

    async def test_login_y_depth(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/auth/token":
                seen["login"] = json.loads(request.content)
                return httpx.Response(200, json=iol_env({"access_token": "A1", "refresh_token": "R1", "expires_in": 900,
                                                         "expires_at": "2026-11-30T13:15:00Z", "token_type": "bearer"}))
            seen["path"] = request.url.path
            seen["params"] = dict(request.url.params)
            seen["auth"] = request.headers["Authorization"]
            return httpx.Response(200, json=iol_env(IOL_DEPTH))

        prov = IolProvider(iol_settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        books = await prov.fetch_books([LECAP])
        assert isinstance(books["S29E7"], OrderBook)
        assert seen["path"] == "/broker/market-data/S29E7/depth"
        assert seen["params"] == {"market": "BCBA", "term": "T1"}
        assert seen["auth"] == "Bearer A1"
        assert prov.usage["calls"] == 2  # login + depth
        assert (prov.s.cache_dir / "iol_usage.json").exists()
        assert seen["login"] == {"grant_type": "password", "username": "u", "password": "p"}
        await prov.aclose()

    async def test_401_renueva_con_refresh_token(self):
        grants = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/auth/token":
                body = json.loads(request.content)
                grants.append(body["grant_type"])
                tok = "A1" if body["grant_type"] == "password" else "A2"
                return httpx.Response(200, json=iol_env({"access_token": tok, "refresh_token": "R", "expires_in": 900}))
            if request.headers["Authorization"] == "Bearer A1":
                return httpx.Response(401, json=iol_env(None, {"message": "token expired"}, 401))
            return httpx.Response(200, json=iol_env(IOL_DEPTH))

        prov = IolProvider(iol_settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        books = await prov.fetch_books([LECAP])
        assert isinstance(books["S29E7"], OrderBook)
        assert grants == ["password", "refresh_token"]
        await prov.aclose()

    async def test_404_por_ticker_no_corta_el_resto(self):
        otro = instrument_from_dict({"ticker": "ZZZ9", "family": "FIXED", "issue_date": "2026-07-31", "maturity": "2027-01-29", "redemption": 110})

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/auth/token":
                return httpx.Response(200, json=iol_env({"access_token": "A", "refresh_token": "R", "expires_in": 900}))
            if "ZZZ9" in request.url.path:
                return httpx.Response(404, json=iol_env(None, {"message": "Not found"}, 404))
            return httpx.Response(200, json=iol_env(IOL_DEPTH))

        prov = IolProvider(iol_settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        books = await prov.fetch_books([LECAP, otro])
        assert isinstance(books["S29E7"], OrderBook)
        assert isinstance(books["ZZZ9"], ProviderError) and "no encontrado" in str(books["ZZZ9"])
        await prov.aclose()

    async def test_credenciales_invalidas(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json=iol_env(None, {"message": "Invalid credentials"}, 401))

        prov = IolProvider(iol_settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        with pytest.raises(ProviderError, match="autenticación rechazada"):
            await prov.fetch_books([LECAP])
        await prov.aclose()

    def test_t2_no_soportado(self):
        t2 = instrument_from_dict({"ticker": "X", "family": "FIXED", "issue_date": "2026-01-01", "maturity": "2027-01-01",
                                   "redemption": 120, "settlement_days": 2})
        prov = IolProvider(iol_settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
        with pytest.raises(ProviderError, match="T0 y T1"):
            prov.term_for(t2)


class TestDocta:
    async def test_token_y_pricer(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/auth/token":
                body = httpx.Request("POST", "x", content=request.content).read()
                assert b"client_credentials" in body
                return httpx.Response(200, json={"access_token": "abc", "token_type": "bearer", "expires_in": 3600})
            assert request.headers["Authorization"] == "Bearer abc"
            assert request.url.path == "/api/v1/analytics/bonds/pricer"
            return httpx.Response(200, json={"tir": 0.25, "accured_interest": 0.0})

        s = settings(docta_client_id="id", docta_client_secret="sec", docta_base_url="https://docta.test")
        c = DoctaClient(s, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        out = await c.pricer("S29E7", 105.0, 1, date(2026, 11, 30))
        assert out["tir"] == 0.25
        await c.aclose()

    def test_cashflow_rows(self):
        payload = {
            "ticker": "X",
            "data": [
                {"payment_date": "2027-05-30", "capital": 0, "interest_amount": 14.75},
                {"payment_date": "2026-11-30", "capital": 0, "interest_amount": 14.75},
                {"payment_date": "2030-05-30", "capital": 100, "interest_amount": 14.75},
            ],
        }
        rows = cashflow_rows(payload)
        assert [r["date"] for r in rows] == ["2026-11-30", "2027-05-30", "2030-05-30"]
        assert rows[-1]["amortization"] == 100

    def test_overlay_flujos_explicitos(self):
        raw = {
            "ticker": "TY", "family": "FIXED", "issue_date": "2026-05-30", "maturity": "2027-05-30",
            "coupon_rate": 0.295, "coupon_frequency": 2, "day_count": "30/360",
        }
        overlay = {"flows": [{"date": "2026-11-30", "interest": 14.75}, {"date": "2027-05-30", "interest": 14.75, "amortization": 100}]}
        ins = instrument_from_dict(raw, overlay)
        assert not ins.is_zero_coupon and ins.source == "Docta cashflow"
        # 1/12/2026: 1 día sobre 181 del período 30/11 → 30/5
        assert ins.accrued_interest(date(2026, 12, 1)) == pytest.approx(14.75 / 181)
        assert ins.verified

    def test_overlay_rechazado_si_no_coincide(self):
        """Docta informa 100 por 100 VN en una LECAP (sin el interés capitalizado): se conserva el VF."""
        raw = {"ticker": "S29E7", "family": "FIXED", "issue_date": "2026-07-31", "maturity": "2027-01-29", "redemption": 112.616}
        overlay = {"flows": [{"date": "2027-01-29", "amortization": 100}], "synced_at": "2026-11-30T10:00:00Z"}
        ins = instrument_from_dict(raw, overlay)
        assert ins.schedule[-1].total == pytest.approx(112.616)
        assert ins.source != "Docta cashflow" and not ins.verified
        assert "no coincide" in ins.notes


class TestBcra:
    async def test_series(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path.endswith("/monetarias/30")
            return httpx.Response(
                200,
                json={
                    "status": 200,
                    "metadata": {"resultset": {"count": 2, "offset": 0, "limit": 1000}},
                    "results": [{"idVariable": 30, "detalle": [
                        {"fecha": "2026-11-30", "valor": 880.21885037502},
                        {"fecha": "2026-11-29", "valor": 879.58058605346},
                    ]}],
                },
            )

        c = BcraClient("https://bcra.test/estadisticas/v4.0", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        s = await c.series(30, date(2026, 11, 1), date(2026, 11, 30))
        assert s[date(2026, 11, 30)] == pytest.approx(880.21885037502)
        await c.aclose()


def _ctx():
    trade = date(2026, 11, 30)
    return MarketContext(
        trade_date=trade,
        calendar=BusinessCalendar(),
        cer=IndexSeries({trade: 880.0}, 0.02),
        fx=FxProjection(1600.0, trade, 0.015),
    )


class TestDemo:
    async def test_libros_coherentes(self):
        prov = DemoProvider(_ctx, depth=5, seed=7)
        books = await prov.fetch_books([LECAP])
        book = books["S29E7"]
        assert book.bids and book.asks
        assert book.best_bid.price < book.best_ask.price
        assert all(l.size > 0 for l in book.bids + book.asks)
        tna = evaluate(LECAP, book.mid, _ctx()).primary
        assert 0.15 < tna < 0.35


class FlakyProvider:
    name, label, simulated = "flaky", "flaky", True

    def __init__(self, failures: int):
        self.failures = failures
        self.calls = 0

    async def fetch_books(self, instruments):
        self.calls += 1
        if self.calls <= self.failures:
            raise ProviderError("caído")
        return {i.ticker: OrderBook() for i in instruments}

    async def aclose(self):
        pass


class TestMarketService:
    async def test_reintenta_y_recupera(self):
        prov = FlakyProvider(failures=2)
        svc = MarketService(prov, [LECAP], refresh_seconds=10, stale_after=30, max_retries=3, backoff=0)
        assert await svc.poll_once()
        assert prov.calls == 3 and svc.status.last_error is None
        assert not svc.is_stale()

    async def test_agota_reintentos(self):
        prov = FlakyProvider(failures=10)
        svc = MarketService(prov, [LECAP], refresh_seconds=10, stale_after=30, max_retries=2, backoff=0)
        assert not await svc.poll_once()
        assert prov.calls == 3 and svc.status.consecutive_failures == 1
        assert svc.status.last_error == "caído"
        assert svc.is_stale()  # nunca hubo datos

    async def test_desactualizado(self):
        prov = FlakyProvider(failures=0)
        svc = MarketService(prov, [LECAP], refresh_seconds=1, stale_after=5, max_retries=0, backoff=0)
        await svc.poll_once()
        svc.status.last_success = datetime.now(timezone.utc) - timedelta(seconds=6)
        assert svc.is_stale()


class TestHorarioDeMercado:
    def _svc(self, open_now: bool):
        prov = DemoProvider(lambda: None)
        return MarketService(prov, [], refresh_seconds=10, stale_after=30, session=lambda: open_now)

    def test_cerrado_no_consulta_salvo_al_inicio_o_a_pedido(self):
        svc = self._svc(False)
        assert svc.should_poll()  # primer ciclo: muestra el último estado
        svc.status.cycles = 1
        assert not svc.should_poll()
        svc.trigger()
        assert svc.should_poll()

    def test_cerrado_no_marca_desactualizado(self):
        svc = self._svc(False)
        assert not svc.is_stale(datetime.now(timezone.utc) - timedelta(hours=20))

    def test_abierto_consulta_y_detecta_desactualizado(self):
        svc = self._svc(True)
        svc.status.cycles = 5
        assert svc.should_poll()
        assert svc.is_stale(datetime.now(timezone.utc) - timedelta(minutes=5))

    def test_parse_hours(self):
        from datetime import time as dtime

        from app.services.market import parse_hours

        assert parse_hours("10:30-17:05") == (dtime(10, 30), dtime(17, 5))
