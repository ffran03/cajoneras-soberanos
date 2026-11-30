"""Puntas desde Primary API (Matba Rofex), vía REST.

Implementado según "Documentación Primary API" (apihub.primary.com.ar/assets/docs/Primary-API.pdf):
- Token: POST {base}/auth/getToken con headers X-Username y X-Password; el token vuelve en
  el header de respuesta X-Auth-Token y dura 24 hs.
- Market data: GET {base}/rest/marketdata/get?marketId=ROFX&symbol=...&entries=BI,OF,LA&depth=N
  Respuesta: {"status":"OK","marketData":{"BI":[{"price","size"}],"OF":[...],"LA":{...}},"depth":N}
- Errores: {"status":"ERROR","description":"...","message":...}
- Los instrumentos de BYMA usan marketId ROFX y símbolos del tipo "MERV - XMEV - AL30 - CI".
  El sufijo para T+1 ("24hs") no figura en el documento: es configurable.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

import httpx

from ..config import Settings
from ..finance.instruments import Instrument
from ..finance.orderbook import Level, OrderBook
from .base import ProviderError

TOKEN_TTL_SECONDS = 23 * 3600  # la documentación indica 24 hs; renovamos antes


class PrimaryProvider:
    name = "primary"
    simulated = False

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        if not settings.primary_configured:
            raise ProviderError("Faltan PRIMARY_USERNAME y PRIMARY_PASSWORD")
        self.s = settings
        self.base = settings.primary_base_url.rstrip("/")
        self.label = f"Primary API ({self.base.split('//')[-1]})"
        self._client = client or httpx.AsyncClient(timeout=settings.request_timeout_seconds)
        self._token: str | None = None
        self._token_at = 0.0
        self._lock = asyncio.Lock()

    def symbol_for(self, instr: Instrument) -> str:
        code = self.s.primary_settlement_codes.get(instr.settlement_days)
        if code is None:
            raise ProviderError(f"Sin código de liquidación para T+{instr.settlement_days}")
        return self.s.primary_symbol_template.format(ticker=instr.ticker, settlement=code)

    async def _authenticate(self, force: bool = False) -> str:
        async with self._lock:
            fresh = self._token and (time.monotonic() - self._token_at) < TOKEN_TTL_SECONDS
            if fresh and not force:
                return self._token  # type: ignore[return-value]
            try:
                resp = await self._client.post(
                    f"{self.base}/auth/getToken",
                    headers={"X-Username": self.s.primary_username, "X-Password": self.s.primary_password},
                )
            except httpx.HTTPError as exc:
                raise ProviderError(f"Primary: no se pudo conectar para autenticar ({exc.__class__.__name__})") from exc
            token = resp.headers.get("X-Auth-Token")
            if resp.status_code >= 400 or not token:
                raise ProviderError(f"Primary: autenticación rechazada (HTTP {resp.status_code})")
            self._token, self._token_at = token, time.monotonic()
            return token

    async def _get_book(self, instr: Instrument) -> OrderBook:
        params = {
            "marketId": self.s.primary_market_id,
            "symbol": self.symbol_for(instr),
            "entries": "BI,OF,LA",
            "depth": str(self.s.book_depth),
        }
        for attempt in (0, 1):
            token = await self._authenticate(force=attempt == 1)
            try:
                resp = await self._client.get(
                    f"{self.base}/rest/marketdata/get", params=params, headers={"X-Auth-Token": token}
                )
            except httpx.HTTPError as exc:
                raise ProviderError(f"Primary: error de red ({exc.__class__.__name__})") from exc
            if resp.status_code == 401 and attempt == 0:
                continue
            if resp.status_code >= 400:
                raise ProviderError(f"Primary: HTTP {resp.status_code} para {params['symbol']}")
            return parse_marketdata(resp.json(), params["symbol"])
        raise ProviderError("Primary: token rechazado")

    async def fetch_books(self, instruments: list[Instrument]) -> dict[str, OrderBook | Exception]:
        sem = asyncio.Semaphore(max(1, self.s.primary_max_concurrency))

        async def one(instr: Instrument):
            async with sem:
                try:
                    return instr.ticker, await self._get_book(instr)
                except Exception as exc:  # noqa: BLE001 — se informa por ticker
                    return instr.ticker, exc

        results = await asyncio.gather(*(one(i) for i in instruments))
        out = dict(results)
        if instruments and all(isinstance(v, Exception) for v in out.values()):
            first = next(iter(out.values()))
            raise ProviderError(str(first))
        return out

    async def aclose(self) -> None:
        await self._client.aclose()


def _levels(raw) -> list[Level]:
    if not raw:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    return [Level(float(x["price"]), float(x["size"])) for x in raw if x and x.get("price") is not None and x.get("size") is not None]


def parse_marketdata(payload: dict, symbol: str) -> OrderBook:
    if payload.get("status") != "OK":
        detail = payload.get("description") or payload.get("message") or "respuesta sin estado OK"
        raise ProviderError(f"Primary ({symbol}): {detail}")
    md = payload.get("marketData") or {}
    last = None
    la = md.get("LA")
    if isinstance(la, dict) and la.get("price") is not None:
        last = Level(float(la["price"]), float(la.get("size") or 0.0))
    return OrderBook(
        bids=_levels(md.get("BI")),
        asks=_levels(md.get("OF")),
        timestamp=datetime.now(timezone.utc),
        last=last,
    )
