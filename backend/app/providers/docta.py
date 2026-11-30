"""Cliente de la API de Bonos de Docta (https://docs.docta.com.ar).

Solo se usan endpoints documentados:
- POST /api/v1/auth/token                      OAuth2 client_credentials (JSON).
- GET  /api/v1/bonds/instruments               catálogo (sub_asset_class, limit, cursor).
- GET  /api/v1/bonds/analytics/{symbol}/cashflow?nominal_units=100   flujos.
- GET  /api/v1/bonds/yields/{symbol}/intraday  rendimientos intradiarios (demora ~20 min).
- POST /api/v1/analytics/bonds/pricer          calculadora (validación cruzada).

Docta NO publica puntas, precios de mercado ni volumen de bonos ("En bonos no hay precios
de mercado, OHLC ni volumen operado"), por eso no es fuente de la cajonera.
Los nombres de campo se respetan tal cual figuran en la documentación, incluidas sus
erratas (`accured_interest`, `settlment_date`).
"""
from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Any

import httpx

from ..config import Settings
from .base import ProviderError


class DoctaClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        if not settings.docta_configured:
            raise ProviderError("Faltan DOCTA_CLIENT_ID y DOCTA_CLIENT_SECRET")
        self.s = settings
        self.base = settings.docta_base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=settings.request_timeout_seconds)
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def _auth(self, force: bool = False) -> str:
        async with self._lock:
            if self._token and not force and time.monotonic() < self._expires_at - 60:
                return self._token
            body = {
                "grant_type": "client_credentials",
                "client_id": self.s.docta_client_id,
                "client_secret": self.s.docta_client_secret,
            }
            if self.s.docta_scope:
                body["scope"] = self.s.docta_scope
            path = self.s.docta_token_path if self.s.docta_token_path.startswith("/") else "/" + self.s.docta_token_path
            try:
                resp = await self._client.post(f"{self.base}{path}", json=body)
            except httpx.HTTPError as exc:
                raise ProviderError(f"Docta: no se pudo conectar ({exc.__class__.__name__})") from exc
            if resp.status_code >= 400:
                raise ProviderError(f"Docta: autenticación rechazada — {_problem(resp)}")
            data = resp.json()
            self._token = data["access_token"]
            self._expires_at = time.monotonic() + float(data.get("expires_in", 3600))
            return self._token

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        for attempt in (0, 1, 2):
            token = await self._auth(force=attempt == 1)
            try:
                resp = await self._client.request(
                    method, f"{self.base}{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs
                )
            except httpx.HTTPError as exc:
                raise ProviderError(f"Docta: error de red ({exc.__class__.__name__})") from exc
            if resp.status_code == 401 and attempt == 0:
                continue
            if resp.status_code == 429 and attempt < 2:
                await asyncio.sleep(2.0 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                raise ProviderError(f"Docta: HTTP {resp.status_code} en {path} — {_problem(resp)}")
            return resp.json()
        raise ProviderError("Docta: no se pudo completar el pedido")

    # ------------------------------------------------------------------ endpoints
    async def catalog(self, sub_asset_class: str | None = None, limit: int = 50) -> list[dict]:
        items: list[dict] = []
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"limit": limit}
            if sub_asset_class:
                params["sub_asset_class"] = sub_asset_class
            if cursor:
                params["cursor"] = cursor
            data = await self._request("GET", "/api/v1/bonds/instruments", params=params)
            items.extend(data.get("data", []))
            pag = data.get("pagination") or {}
            cursor = pag.get("next_cursor")
            if not pag.get("has_next") or not cursor:
                return items

    async def cashflow(self, symbol: str, nominal_units: int = 100) -> dict:
        return await self._request(
            "GET", f"/api/v1/bonds/analytics/{symbol}/cashflow", params={"nominal_units": nominal_units}
        )

    async def intraday_yields(self, symbol: str) -> dict:
        return await self._request("GET", f"/api/v1/bonds/yields/{symbol}/intraday")

    async def pricer(self, ticker: str, dirty_price: float, settlement_days: int, operation_date: date) -> dict:
        code = self.s.docta_settlement_codes.get(settlement_days)
        if code is None:
            raise ProviderError(f"Docta: sin código de liquidación para T+{settlement_days}")
        body = {
            "ticker": ticker,
            "target": "price",
            "value": round(dirty_price, 6),
            "settlement_entry": code,
            "operation_date": operation_date.isoformat(),
        }
        return await self._request("POST", "/api/v1/analytics/bonds/pricer", json=body)

    async def aclose(self) -> None:
        await self._client.aclose()


def _problem(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    if isinstance(body, dict):
        return str(body.get("detail") or body.get("title") or body)[:200]
    return str(body)[:200]


def cashflow_rows(payload: dict) -> list[dict]:
    """Convierte la respuesta de /cashflow (por 100 VN) a filas {date, interest, amortization}.

    Usa `interest_amount` y `capital` (sin ajustar). Para CER se asume que están en unidades
    de VN original (los ajustados son `adj_interest_amount` / `adj_capital`); la
    documentación no lo explicita.
    """
    rows = []
    for item in payload.get("data", []):
        rows.append(
            {
                "date": item["payment_date"],
                "interest": float(item.get("interest_amount") or 0.0),
                "amortization": float(item.get("capital") or 0.0),
            }
        )
    return sorted(rows, key=lambda r: r["date"])
