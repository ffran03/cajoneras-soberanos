"""Catálogo automático de Docta y TC de los dollar linked.

Los datos de `data/docta_samples.json` son respuestas reales de Docta (01/12/2026): cashflow por
100 VN y calculadora con una TIR objetivo. Los tests de red usan transportes HTTP simulados.
"""
from __future__ import annotations

import dataclasses
import json
import time
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.finance import BusinessCalendar, instrument_from_dict
from app.finance.yields import price_from_tir, timed_flows
from app.main import create_app
from app.providers.docta import PRICER_ALIASES, DoctaClient, cashflow_table, pricer_fields
from app.services.docta_catalog import (
    DoctaCatalog,
    build_instrument,
    currency_duplicates,
    kind_for,
    lecap_final_value,
    months_30_360,
)
from app.services.docta_service import DoctaService
from app.services.reference import ReferenceService

DATA = json.loads((Path(__file__).parent / "data" / "docta_samples.json").read_text(encoding="utf-8"))
COLS = DATA["columns"]
TODAY = date(2026, 12, 1)
SETTLE = date(2026, 12, 2)


def sample(ticker: str) -> tuple[str, list[dict], dict]:
    s = DATA["samples"][ticker]
    return s["family"], [dict(zip(COLS, r)) for r in s.get("rows", [])], s.get("pricer", {})


def build(ticker: str, **kw) -> dict:
    family, rows, pricer = sample(ticker)
    return build_instrument(ticker, family, rows, pricer, TODAY, **kw)


def settings(**kw):
    base = dict(
        docta_client_id="id",
        docta_client_secret="sec",
        docta_base_url="https://docta.test",
        docta_request_spacing_seconds=0.0,
        reference_enabled=False,
        access_key="",
    )
    base.update(kw)
    return dataclasses.replace(get_settings(), **base)


# --------------------------------------------------------------------------- piezas puras
class TestHelpers:
    def test_meses_30_360(self):
        # 31/08/2026 → 29/01/2027: 5 meses − 1 día (el 31 cuenta como 30) = 4 + 29/30
        assert months_30_360(date(2026, 8, 31), date(2027, 1, 29)) == pytest.approx(4 + 29 / 30)
        assert months_30_360(date(2025, 1, 31), date(2027, 1, 15)) == pytest.approx(23.5)

    def test_vf_lecap_coincide_con_docta(self):
        """VF = 100·(1+TEM)^meses reproduce el cash_flow de Docta en las LECAP/BONCAP conocidas."""
        assert lecap_final_value(0.0225, date(2026, 8, 31), date(2027, 1, 29)) == pytest.approx(111.684903, abs=1e-4)
        assert lecap_final_value(0.0205, date(2025, 1, 31), date(2027, 1, 15)) == pytest.approx(161.1037734, abs=1e-4)

    def test_duplicados_por_moneda(self):
        items = [
            {"ticker": "DICP", "isin": "ARARGE03E121"},
            {"ticker": "DICPD", "isin": "ARARGE03E121"},
            {"ticker": "TX28", "isin": "ARARGE3209X6"},
            {"ticker": "S26F7", "isin": None},
        ]
        assert currency_duplicates(items) == {"DICPD"}

    def test_tipo(self):
        assert kind_for("S16F7", "FIXED", True) == "LECAP"
        assert kind_for("T30J7", "FIXED", True) == "BONCAP"
        assert kind_for("TY30P", "FIXED", False) == "BONTE"
        assert kind_for("X29E7", "CER", True) == "LECER"
        assert kind_for("DICP", "CER", False) == "DISCOUNT"
        assert kind_for("D12M7", "DL", True) == "LETRA DL"
        assert kind_for("TMVE8", "DL", True) == "BONO DL"

    def test_formatos_de_respuesta(self):
        compact = {"cashflow": {"columns": ["payment_date", "capital"], "rows": [["2028-01-01", 100], ["2027-01-01", 0]]}}
        api = {"data": [{"payment_date": "2028-01-01", "capital": 100}, {"payment_date": "2027-01-01", "capital": 0}]}
        for payload in (compact, api):
            assert [r["payment_date"] for r in cashflow_table(payload)] == ["2027-01-01", "2028-01-01"]
        assert pricer_fields({"data": {"tc_oficial": 1610}}) == {"tc_oficial": 1610}
        assert pricer_fields({"ticker": "X", "pricer": {"tea": 0.1}}) == {"tea": 0.1}
        assert pricer_fields({"tea": 0.1}) == {"tea": 0.1}

    def test_erratas_de_la_calculadora(self):
        """Respuesta real de la calculadora para TZXM7 (01/12/2026), con sus erratas."""
        raw = {"market_price": 235.34723255482754, "tv": 100.0, "accured_interest": 0.0,
               "settlment_date": "2026-12-02", "cer_settlment_date": 871.9574182104,
               "cer_issue_date": 361.31760345721, "uva_settlment_date": None, "tc_oficial": None, "tea": 0.08}
        f = pricer_fields(raw)
        assert f["settlement_date"] == "2026-12-02"
        assert f["cer_settlement_date"] == 871.9574182104
        assert f["accrued_interest"] == 0.0
        assert f["uva_settlement_date"] is None
        # Si viniera con el nombre correcto, ese gana.
        assert pricer_fields({"settlement_date": "2026-12-03", "settlment_date": "2026-12-02"})["settlement_date"] == "2026-12-03"


# --------------------------------------------------------------------------- armado
class TestBuild:
    def test_lecap_verificada(self):
        raw = build("S29E7")
        assert raw["verified"] and raw["kind"] == "LECAP"
        assert raw["redemption"] == pytest.approx(111.684903)
        assert instrument_from_dict(raw).is_zero_coupon

    def test_lecap_nueva_con_vf_mal_calculado_en_docta(self):
        """S16F7: Docta informa 100,464444 (interés simple), con TEM 2,2% capitalizada da 105,67."""
        raw = build("S16F7")
        assert not raw["verified"]
        assert raw["redemption"] == pytest.approx(lecap_final_value(0.022, date(2026, 11, 30), date(2027, 2, 16)))
        assert "TEM" in raw["notes"]

    def test_dual_con_calculadora_distinta_al_cashflow(self):
        raw = build("TTD26")
        assert not raw["verified"] and raw["kind"] == "DUAL"
        assert raw["redemption"] == pytest.approx(180.90344797)
        assert "No coincide con la calculadora" in raw["notes"]

    def test_boncer_cero_cupon(self):
        raw = build("TXMJ8")
        assert raw["verified"] and raw["cer_base"] == pytest.approx(758.11795391868)
        assert raw["flows"] == [{"date": "2028-06-30", "interest": 0.0, "amortization": 100.0}]

    def test_tx28_interes_sobre_saldo_residual(self):
        """`interest_amount` calcula el cupón sobre el 100% del VN; el ajustado sobre el residual.
        Cupón del 10/05/2027: 40 de residual × 2,25% × 0,4986 años ≈ 0,4488."""
        raw = build("TX28")
        assert raw["verified"]
        flow = next(f for f in raw["flows"] if f["date"] == "2027-05-10")
        assert flow["interest"] == pytest.approx(17.344877876779783 / (386.50063644838957 / 10))
        assert flow["interest"] == pytest.approx(0.4488, abs=1e-3)
        ins = instrument_from_dict(raw)
        assert ins.residual_value(SETTLE) == pytest.approx(40.0)

    def test_dicp_factor_de_capitalizacion(self):
        """Docta valúa DICP con los flujos del cashflow × 1,2692 (capitalización hasta 2013).
        Con una sola TIR queda sin verificar; con dos y el mismo factor se aplica."""
        assert not build("DICP")["verified"]
        alt = {"market_price": 49467.77532962161, "settlement_date": "2026-12-02",
               "cer_settlement_date": 871.32514441879, "cer_issue_date": 1.45506393984, "tea": 0.12}
        raw = build("DICP", pricer_alt=alt)
        assert raw["verified"], raw["notes"]
        assert raw["face_value"] == pytest.approx(126.92, abs=0.01)
        ins = instrument_from_dict(raw)
        _, _, pricer = sample("DICP")
        coef = pricer["cer_settlement_date"] / pricer["cer_issue_date"]
        flows = [(f.date, f.total) for f in ins.future_flows(SETTLE)]
        ours = price_from_tir(timed_flows(SETTLE, flows), 0.08) * coef
        assert ours == pytest.approx(pricer["market_price"], rel=0.005)

    def test_dicp_factor_inconsistente_no_se_aplica(self):
        alt = {"market_price": 30000.0, "settlement_date": "2026-12-02",
               "cer_settlement_date": 871.32514441879, "cer_issue_date": 1.45506393984, "tea": 0.12}
        assert not build("DICP", pricer_alt=alt)["verified"]

    def test_dollar_linked(self):
        raw = build("TMVE8")
        assert raw["verified"] and raw["kind"] == "BONO DL"
        assert raw["flows"][0]["amortization"] == 100


# --------------------------------------------------------------------------- sincronización
def as_api(pricer: dict) -> dict:
    """La calculadora real devuelve `settlment_date`, `cer_settlment_date` y `accured_interest`
    (con erratas); las muestras se guardaron con los nombres corregidos."""
    typos = {v: k for k, v in PRICER_ALIASES.items()}
    return {typos.get(k, k): v for k, v in pricer.items()}


def docta_transport(calls: list[str]) -> httpx.MockTransport:
    """Simula la API de Docta con las muestras reales (formato `data` de la API)."""
    catalog = {
        "FIXED_RATE": [{"ticker": "S29E7", "isin": "AR0048313164"}, {"ticker": "S30N6", "isin": None},
                       {"ticker": "TTD26", "isin": "AR0021930364"}],
        "CER": [{"ticker": "TXMJ8", "isin": "AR0603123321"}, {"ticker": "DICP", "isin": "ARARGE03E121"},
                {"ticker": "DICPD", "isin": "ARARGE03E121"}],
        "DOLLAR_LINKED": [{"ticker": "TMVE8", "isin": "AR0821229090"}],
    }
    expired = [{"issue_date": "2026-06-30", "payment_date": "2026-11-30", "capital": 100}]
    dicp_alt = {"market_price": 49467.77532962161, "settlement_date": "2026-12-02",
                "cer_settlement_date": 871.32514441879, "cer_issue_date": 1.45506393984, "tea": 0.12}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(path)
        if path == "/api/v1/auth/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if path == "/api/v1/bonds/instruments":
            cls = request.url.params["sub_asset_class"]
            return httpx.Response(200, json={"data": catalog[cls], "pagination": {"has_next": False}})
        if path.endswith("/cashflow"):
            ticker = path.split("/")[-2]
            if ticker == "S30N6":
                return httpx.Response(200, json={"data": expired})
            _, rows, _ = sample(ticker)
            return httpx.Response(200, json={"data": rows, "metadata": {}})
        if path == "/api/v1/analytics/bonds/pricer":
            body = json.loads(request.content)
            assert body["target"] == "tir" and body["settlement_entry"] == "24hs"
            if body["ticker"] == "DICP" and abs(body["value"] - 0.12) < 1e-9:
                return httpx.Response(200, json=as_api(dicp_alt))
            ticker = "D15E7" if body["ticker"] not in DATA["samples"] else body["ticker"]
            return httpx.Response(200, json=as_api(sample(ticker)[2]))
        return httpx.Response(404, json={"detail": "no existe"})

    return httpx.MockTransport(handler)


class TestSync:
    async def test_sync_incremental(self, tmp_path):
        calls: list[str] = []
        client = DoctaClient(settings(), client=httpx.AsyncClient(transport=docta_transport(calls)))
        cat = DoctaCatalog(tmp_path / "catalog.json", spacing=0)
        res = await cat.sync(client, TODAY, curated={"S29E7"})
        assert sorted(res.added) == ["DICP", "S30N6", "TMVE8", "TTD26", "TXMJ8"]
        assert res.skipped == {"DICPD": "misma emisión que otro ticker en otra moneda"}
        assert res.fx == 1610
        assert cat.entries["S30N6"]["skip"] == "vencido"
        defs = {d["ticker"]: d for d in cat.definitions()}
        assert set(defs) == {"DICP", "TMVE8", "TTD26", "TXMJ8"}
        assert defs["DICP"]["verified"]  # calibrado con la segunda TIR
        assert defs["TXMJ8"]["verified"] and defs["TMVE8"]["verified"]
        assert not any("S29E7" in c for c in calls)  # el curado no se pide

        # Se guardó en disco y otra instancia lo lee.
        assert {d["ticker"] for d in DoctaCatalog(tmp_path / "catalog.json").definitions()} == set(defs)

        # Segunda pasada: solo el catálogo (3 pedidos) y el no verificado reciente no se repite.
        calls.clear()
        res2 = await cat.sync(client, TODAY, curated={"S29E7"})
        assert res2.added == [] and res2.updated == []
        assert [c for c in calls if c != "/api/v1/auth/token"] == ["/api/v1/bonds/instruments"] * 3
        await client.aclose()

    async def test_tc_de_docta(self, tmp_path):
        calls: list[str] = []
        s = settings(cache_dir=tmp_path)
        ref = ReferenceService(s, BusinessCalendar())
        client = DoctaClient(s, client=httpx.AsyncClient(transport=docta_transport(calls)))
        svc = DoctaService(s, ref, None, set(), dl_tickers=lambda: ["D15E7"], on_catalog_change=lambda: None,
                           client=client)
        assert await svc.refresh_fx()
        ctx = ref.context()
        assert ctx.fx.spot == 1610 and ctx.fx.source == "Docta"
        assert ref.describe()["tc_dl"]["source"] == "Docta"
        assert ref.context(tc_override=1700).fx.source == "manual"
        # Queda en la caché para el próximo arranque.
        assert ReferenceService(s, BusinessCalendar()).dl_fx()[1:] == (1610, "Docta")
        # Con DL_FX_SOURCE=bcra se usa el A3500.
        ref_bcra = ReferenceService(dataclasses.replace(s, dl_fx_source="bcra"), BusinessCalendar())
        assert ref_bcra.dl_fx()[2].startswith("A3500")
        await svc.stop()

    async def test_tc_de_docta_con_error(self, tmp_path):
        s = settings(cache_dir=tmp_path)
        ref = ReferenceService(s, BusinessCalendar())

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"detail": "Invalid client credentials"})

        client = DoctaClient(s, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        svc = DoctaService(s, ref, None, set(), dl_tickers=lambda: ["D15E7"], on_catalog_change=lambda: None,
                           client=client)
        assert not await svc.refresh_fx()
        assert "Invalid client credentials" in ref.describe()["tc_dl"]["error"]
        assert ref.dl_fx()[2].startswith("A3500")  # sin dato de Docta sigue el BCRA
        await svc.stop()


def test_api_suma_el_catalogo(tmp_path):
    """Con el catálogo guardado, la app muestra esos instrumentos aunque Docta no esté configurado."""
    raws = [build("TXMJ8"), build("TMVE8"), build("S29E7")]  # S29E7 ya está curado: no se duplica
    (tmp_path / "catalog.json").write_text(
        json.dumps({"synced_at": None, "instruments": {r["ticker"]: {"definition": r} for r in raws}}),
        encoding="utf-8",
    )
    s = settings(
        market_source="demo",
        refresh_seconds=1,
        cache_dir=tmp_path,
        use_docta_flows=False,
        docta_client_id="",
        docta_client_secret="",
        docta_catalog_file=tmp_path / "catalog.json",
        frontend_dist=tmp_path / "no-dist",
    )
    with TestClient(create_app(s)) as c:
        deadline = time.time() + 5
        while time.time() < deadline and not c.get("/api/snapshot").json()["feed"]["last_success"]:
            time.sleep(0.05)
        rows = c.get("/api/snapshot").json()["instruments"]
        tickers = [r["ticker"] for r in rows]
        assert "TXMJ8" in tickers and "TMVE8" in tickers
        assert tickers.count("S29E7") == 1
        txmj8 = next(r for r in rows if r["ticker"] == "TXMJ8")
        assert txmj8["family"] == "CER" and txmj8["book"] is not None and txmj8["verified"]
        assert c.get("/api/config").json()["instrument_count"] == len(rows)
