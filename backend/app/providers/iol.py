"""Puntas desde la API de IOL Inversiones (InvertirOnline), vía REST.

Implementado según la documentación oficial (developers.iolinversiones.com, OpenAPI 1.0.0):
- Base: https://api.iolinversiones.com (sin prefijo de versión).
- Token: POST {base}/auth/token con JSON {"grant_type": "password", "username", "password"};
  renovación con {"grant_type": "refresh_token", "refresh_token"}. La respuesta viene en el
  sobre {meta, data, error}; data = {access_token, refresh_token, expires_in (segundos),
  expires_at, token_type}. El access token dura 15 minutos y el refresh token 30 días.
  Se envía como "Authorization: Bearer <access_token>".
- Puntas: GET {base}/broker/market-data/{symbol}/depth?market=BCBA&term=T1
  data = {symbol, market, settlement_term, bids: [{position, price, size}], asks: [...],
  lot_size, last_updated}. `term` admite solo "T0" y "T1".
- Errores: data null y error = {message, code, details}. 401: credenciales inválidas o token
  vencido. 404: símbolo o parámetros inexistentes.

No documentado (supuestos explicados en el README): cantidad de niveles del libro, unidad de
`size` (se asume valor nominal) y de `price` (se asume por 100 VN, como cotiza BYMA), formato
horario de `last_updated` y límites de pedidos.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from ..config import Settings, now_ar
from ..finance.instruments import Instrument
from ..finance.orderbook import Level, OrderBook
from .base import ProviderError

RENEW_MARGIN_SECONDS = 60  # renovar el token un minuto antes de que venza
DEFAULT_TOKEN_SECONDS = 900  # 15 minutos según la documentación


class IolProvider:
    name = "iol"
    simulated = False
    label = "IOL Inversiones"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        if not settings.iol_configured:
            raise ProviderError("Faltan IOL_USERNAME e IOL_PASSWORD")
        self.s = settings
        self.base = settings.iol_base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=settings.request_timeout_seconds)
        self._access: str | None = None
        self._refresh: str | None = None
        self._expires_at = 0.0  # reloj monotónico
        self._lock = asyncio.Lock()
        # Contador mensual de llamadas: IOL bonifica hasta IOL_FREE_CALLS_MONTH por mes.
        self._usage_file = settings.cache_dir / "iol_usage.json"
        self._usage = self._load_usage()

    # --- uso de la API -------------------------------------------------------------------
    def _load_usage(self) -> dict[str, Any]:
        month = now_ar().strftime("%Y-%m")
        try:
            data = json.loads(self._usage_file.read_text(encoding="utf-8"))
            if data.get("month") == month:
                return {"month": month, "calls": int(data.get("calls", 0))}
        except (OSError, ValueError):
            pass
        return {"month": month, "calls": 0}

    def _tick(self) -> None:
        month = now_ar().strftime("%Y-%m")
        if self._usage["month"] != month:
            self._usage = {"month": month, "calls": 0}
        self._usage["calls"] += 1

    def _save_usage(self) -> None:
        try:
            self._usage_file.parent.mkdir(parents=True, exist_ok=True)
            self._usage_file.write_text(json.dumps(self._usage), encoding="utf-8")
        except OSError:
            pass

    @property
    def usage(self) -> dict[str, Any]:
        return {**self._usage, "free_calls_month": self.s.iol_free_calls_month, "provider": "IOL"}

    # --- autenticación -----------------------------------------------------------------
    async def _token(self, force: bool = False) -> str:
        async with self._lock:
            if not force and self._access and time.monotonic() < self._expires_at - RENEW_MARGIN_SECONDS:
                return self._access
            if self._refresh:
                try:
                    return await self._grant({"grant_type": "refresh_token", "refresh_token": self._refresh})
                except ProviderError:
                    self._refresh = None  # refresh vencido o revocado: login completo
            return await self._grant(
                {"grant_type": "password", "username": self.s.iol_username, "password": self.s.iol_password}
            )

    async def _grant(self, body: dict[str, str]) -> str:
        self._tick()
        try:
            resp = await self._client.post(f"{self.base}/auth/token", json=body)
        except httpx.HTTPError as exc:
            raise ProviderError(f"IOL: no se pudo conectar para autenticar ({exc.__class__.__name__})") from exc
        data = _data(resp)
        token = data.get("access_token") if resp.status_code < 400 else None
        if not token:
            what = "renovación del token" if body["grant_type"] == "refresh_token" else "autenticación"
            raise ProviderError(f"IOL: {what} rechazada (HTTP {resp.status_code}{_error_text(resp)})")
        self._access = token
        self._refresh = data.get("refresh_token") or self._refresh
        ttl = data.get("expires_in")
        self._expires_at = time.monotonic() + (float(ttl) if isinstance(ttl, (int, float)) else DEFAULT_TOKEN_SECONDS)
        return token

    # --- puntas --------------------------------------------------------------------------
    def symbol_for(self, instr: Instrument) -> str:
        return self.s.iol_symbol_template.format(ticker=instr.ticker)

    def term_for(self, instr: Instrument) -> str:
        term = self.s.iol_settlement_terms.get(instr.settlement_days)
        if term is None:
            raise ProviderError(f"IOL: sin plazo configurado para T+{instr.settlement_days} (la API admite T0 y T1)")
        return term

    async def _get_book(self, instr: Instrument) -> OrderBook:
        symbol = self.symbol_for(instr)
        params = {"market": self.s.iol_market, "term": self.term_for(instr)}
        url = f"{self.base}/broker/market-data/{symbol}/depth"
        for attempt in (0, 1):
            token = await self._token(force=attempt == 1)
            self._tick()
            try:
                resp = await self._client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
            except httpx.HTTPError as exc:
                raise ProviderError(f"IOL: error de red ({exc.__class__.__name__})") from exc
            if resp.status_code == 401 and attempt == 0:
                continue
            if resp.status_code == 404:
                raise ProviderError(f"IOL: {symbol} no encontrado en {params['market']} {params['term']}")
            if resp.status_code == 429:
                raise ProviderError("IOL: límite de pedidos alcanzado (HTTP 429); subí el intervalo de refresco")
            if resp.status_code >= 400:
                raise ProviderError(f"IOL: HTTP {resp.status_code} para {symbol}{_error_text(resp)}")
            return parse_depth(resp.json(), symbol)
        raise ProviderError("IOL: token rechazado")

    async def fetch_books(self, instruments: list[Instrument]) -> dict[str, OrderBook | Exception]:
        sem = asyncio.Semaphore(max(1, self.s.iol_max_concurrency))

        async def one(instr: Instrument):
            async with sem:
                try:
                    return instr.ticker, await self._get_book(instr)
                except Exception as exc:  # noqa: BLE001 — se informa por ticker
                    return instr.ticker, exc

        out = dict(await asyncio.gather(*(one(i) for i in instruments)))
        self._save_usage()
        if instruments and all(isinstance(v, Exception) for v in out.values()):
            raise ProviderError(str(next(iter(out.values()))))
        return out

    async def aclose(self) -> None:
        await self._client.aclose()


def _data(resp: httpx.Response) -> dict[str, Any]:
    try:
        body = resp.json()
    except ValueError:
        return {}
    return (body.get("data") or {}) if isinstance(body, dict) else {}


def _error_text(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
    except (ValueError, AttributeError):
        return ""
    msg = err.get("message") if isinstance(err, dict) else None
    return f": {msg}" if msg else ""


def _levels(raw: Any) -> list[Level]:
    out: list[tuple[float, Level]] = []
    for i, x in enumerate(raw or []):
        if not isinstance(x, dict) or x.get("price") is None or x.get("size") is None:
            continue
        price, size = float(x["price"]), float(x["size"])
        if price > 0 and size > 0:
            out.append((float(x.get("position") or i), Level(price, size)))
    return [lvl for _, lvl in sorted(out, key=lambda t: t[0])]


def parse_depth(payload: dict, symbol: str) -> OrderBook:
    """Convierte la respuesta de /depth en OrderBook (el OrderBook ordena y agrega por precio)."""
    if not isinstance(payload, dict):
        raise ProviderError(f"IOL ({symbol}): respuesta inesperada")
    if payload.get("error"):
        err = payload["error"]
        raise ProviderError(f"IOL ({symbol}): {err.get('message') if isinstance(err, dict) else err}")
    data = payload.get("data") or {}
    return OrderBook(
        bids=_levels(data.get("bids")),
        asks=_levels(data.get("asks")),
        timestamp=datetime.now(timezone.utc),
        last=None,
    )
