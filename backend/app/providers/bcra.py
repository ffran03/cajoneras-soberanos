"""Series oficiales del BCRA (API Estadísticas Monetarias v4.0).

GET {base}/monetarias/{idVariable}?desde=YYYY-MM-DD&hasta=YYYY-MM-DD[&limit&offset]
Respuesta: {"status":200,"metadata":{"resultset":{"count","offset","limit"}},
            "results":[{"idVariable":N,"detalle":[{"fecha":"YYYY-MM-DD","valor":float}]}]}
Variables usadas: 30 = CER (base 2/2/2002 = 1), 5 = Tipo de cambio mayorista de referencia
(Com. A 3500). El BCRA publica el CER por adelantado (hasta el día 6 del mes siguiente).
"""
from __future__ import annotations

from datetime import date

import httpx

from .base import ProviderError

PAGE = 1000


class BcraClient:
    def __init__(self, base_url: str, timeout: float = 10.0, verify: str | bool = True,
                 client: httpx.AsyncClient | None = None):
        self.base = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=timeout, verify=verify)

    async def series(self, variable_id: int, desde: date, hasta: date) -> dict[date, float]:
        out: dict[date, float] = {}
        offset = 0
        while True:
            params = {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "limit": PAGE, "offset": offset}
            try:
                resp = await self._client.get(f"{self.base}/monetarias/{variable_id}", params=params)
            except httpx.HTTPError as exc:
                raise ProviderError(f"BCRA: error de red ({exc.__class__.__name__})") from exc
            if resp.status_code >= 400:
                raise ProviderError(f"BCRA: HTTP {resp.status_code} para la variable {variable_id}")
            payload = resp.json()
            results = payload.get("results") or []
            detail = results[0].get("detalle", []) if results else []
            for row in detail:
                if row.get("valor") is not None:
                    out[date.fromisoformat(row["fecha"])] = float(row["valor"])
            count = ((payload.get("metadata") or {}).get("resultset") or {}).get("count", len(detail))
            offset += PAGE
            if not detail or offset >= count:
                break
        if not out:
            raise ProviderError(f"BCRA: la variable {variable_id} no devolvió datos en el rango")
        return out

    async def aclose(self) -> None:
        await self._client.aclose()
