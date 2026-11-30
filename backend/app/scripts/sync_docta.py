"""Sincroniza los flujos de fondos de cada instrumento desde Docta.

Uso (desde backend/ con el venv activo y DOCTA_CLIENT_ID / DOCTA_CLIENT_SECRET en .env):

    python -m app.scripts.sync_docta                 # todos los tickers de instruments.json
    python -m app.scripts.sync_docta T15E7 TZX27     # solo esos
    python -m app.scripts.sync_docta --catalog CER   # lista el catálogo de Docta por sub_asset_class

Escribe app/data/instruments.docta.json. Al iniciar, el backend usa esos flujos en lugar
del cronograma estimado (USE_DOCTA_FLOWS=true). El plan Basic de Docta permite 15
pedidos por día: el script corta al primer HTTP 429.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone

from ..config import get_settings
from ..providers.base import ProviderError
from ..providers.docta import DoctaClient, cashflow_rows


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tickers", nargs="*")
    parser.add_argument("--catalog", metavar="SUB_ASSET_CLASS", help="FIXED_RATE, CER, DOLLAR_LINKED, …")
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.docta_configured:
        print("Faltan DOCTA_CLIENT_ID y DOCTA_CLIENT_SECRET en backend/.env")
        return 2
    client = DoctaClient(settings)
    try:
        if args.catalog:
            for item in await client.catalog(args.catalog):
                print(f"{item.get('ticker'):<10} {item.get('sub_asset_class')}")
            return 0

        base = json.loads(settings.instruments_file.read_text(encoding="utf-8"))["instruments"]
        wanted = {t.upper() for t in args.tickers} or {i["ticker"].upper() for i in base}
        path = settings.docta_overlay_file
        overlay = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"instruments": {}}
        ok = 0
        for ticker in sorted(wanted):
            try:
                payload = await client.cashflow(ticker, nominal_units=100)
            except ProviderError as exc:
                print(f"{ticker:<8} ERROR  {exc}")
                if "HTTP 429" in str(exc):
                    print("Límite de pedidos de Docta alcanzado; se guarda lo obtenido.")
                    break
                continue
            rows = cashflow_rows(payload)
            if not rows:
                print(f"{ticker:<8} sin flujos")
                continue
            overlay["instruments"][ticker] = {
                "source": "Docta cashflow",
                "synced_at": datetime.now(timezone.utc).isoformat(),
                "subasset_class": (payload.get("metadata") or {}).get("subasset_class"),
                "flows": rows,
            }
            ok += 1
            total = sum(r["interest"] + r["amortization"] for r in rows)
            print(f"{ticker:<8} {len(rows):>3} flujos  total {total:,.4f} por 100 VN")
        overlay["synced_at"] = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(overlay, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"\n{ok} instrumento(s) sincronizados en {path}")
        return 0
    finally:
        await client.aclose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
