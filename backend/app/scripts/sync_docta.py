"""Sincroniza los flujos de fondos de cada instrumento desde Docta.

Uso (desde backend/ con el venv activo y DOCTA_CLIENT_ID / DOCTA_CLIENT_SECRET en .env):

    python -m app.scripts.sync_docta                 # todos los tickers de instruments.json
    python -m app.scripts.sync_docta T15E7 TZX27     # solo esos
    python -m app.scripts.sync_docta --catalog CER   # lista el catálogo de Docta por sub_asset_class
    python -m app.scripts.sync_docta --catalogo      # baja TODOS los de tasa fija, CER y DL
    python -m app.scripts.sync_docta --catalogo --forzar   # ...y vuelve a pedir los ya guardados

--catalogo escribe app/data/instruments.catalog.json (lo mismo que hace la app sola al arrancar
y una vez por día). Conviene subirlo al repositorio para que el servidor no tenga que pedirlo
en cada arranque.

Sin --catalogo, escribe app/data/instruments.docta.json. Al iniciar, el backend usa esos flujos en lugar
del cronograma estimado (USE_DOCTA_FLOWS=true). El plan Basic de Docta permite 15
pedidos por día: el script corta al primer HTTP 429.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone

from ..config import get_settings, now_ar
from ..finance.calendar_ar import BusinessCalendar
from ..providers.base import ProviderError
from ..providers.docta import DoctaClient, cashflow_rows
from ..services.docta_catalog import DoctaCatalog


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tickers", nargs="*")
    parser.add_argument("--catalog", metavar="SUB_ASSET_CLASS", help="FIXED_RATE, CER, DOLLAR_LINKED, …")
    parser.add_argument("--catalogo", action="store_true", help="sincroniza todos los instrumentos de Docta")
    parser.add_argument("--forzar", action="store_true", help="con --catalogo: vuelve a pedir los ya guardados")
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

        if args.catalogo:
            base = json.loads(settings.instruments_file.read_text(encoding="utf-8"))["instruments"]
            curated = {i["ticker"].upper() for i in base}
            catalog = DoctaCatalog(settings.docta_catalog_file, spacing=settings.docta_request_spacing_seconds)
            today = BusinessCalendar().next_business_day(now_ar().date())
            res = await catalog.sync(client, today, curated=curated, force=args.forzar)
            for ticker in sorted(res.added + res.updated):
                entry = catalog.entries[ticker]
                if entry.get("skip"):
                    print(f"{ticker:<8} omitido: {entry['skip']}")
                    continue
                d = entry.get("definition") or {}
                flag = "ok" if d.get("verified") else "!"
                print(f"{ticker:<8} {d.get('family', ''):<6} {d.get('kind', ''):<10} {flag:<3} {d.get('notes', '')[:110]}")
            for ticker, err in sorted(res.errors.items()):
                print(f"{ticker:<8} ERROR  {err}")
            for ticker, why in sorted(res.skipped.items()):
                print(f"{ticker:<8} omitido: {why}")
            print(f"\n{res.summary()} → {settings.docta_catalog_file}")
            if res.fx:
                print(f"TC dollar linked de Docta (tc_oficial): {res.fx:,.4f}")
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
