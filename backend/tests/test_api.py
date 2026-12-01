"""Tests de la API con la fuente simulada (sin red: referencias desde valores de respaldo)."""
from __future__ import annotations

import dataclasses
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp: Path = tmp_path_factory.mktemp("cache")
    s = dataclasses.replace(
        get_settings(),
        market_source="demo",
        reference_enabled=False,
        refresh_seconds=1,
        cache_dir=tmp,
        use_docta_flows=False,
        use_docta_catalog=False,
        docta_client_id="",
        docta_client_secret="",
        access_key="",  # independiente de la ACCESS_KEY que haya en backend/.env
        frontend_dist=tmp / "no-dist",
    )
    with TestClient(create_app(s)) as c:
        deadline = time.time() + 5
        while time.time() < deadline:
            if c.get("/api/snapshot").json()["feed"]["last_success"]:
                break
            time.sleep(0.05)
        yield c


def test_boton_actualizar(client):
    r = client.post("/api/refresh").json()
    assert r["ok"] is True and r["last_success"]


def test_health(client):
    assert client.get("/api/health").json()["ok"] is True


def test_config(client):
    cfg = client.get("/api/config").json()
    assert cfg["source"]["simulated"] is True
    assert "asesoramiento" in cfg["disclaimer"]
    assert cfg["defaults"]["target_nominal"] > 0


def test_snapshot_estructura(client):
    snap = client.get("/api/snapshot").json()
    assert snap["feed"]["source"] == "demo"
    rows = snap["instruments"]
    assert {r["family"] for r in rows} == {"FIXED", "CER", "DL"}
    for r in rows:
        assert r["book"] is not None, r["ticker"]
        assert r["primary_key"] in {"tna", "tir", "tir_real", "tir_usd"}
        if r["bid"] and r["ask"] and r["bid"].get("primary") is not None and r["ask"].get("primary") is not None:
            # Precio comprador menor ⇒ rendimiento comprador mayor
            assert r["bid"]["primary"] >= r["ask"]["primary"] - 1e-12
            assert r["spread_bps"] >= -1e-6
    fixed = {r["ticker"]: r for r in rows if r["family"] == "FIXED"}
    assert fixed["TY30P"]["primary_key"] == "tir" and fixed["TY30P"]["detail"]["accrued"] > 0
    assert fixed["S29E7"]["primary_key"] == "tna"


def test_ajuste_oficon(client):
    snap = client.get("/api/snapshot", params={"adj_pct": 0.5, "adj_side": "ask"}).json()
    for r in snap["instruments"]:
        adj = r["adjusted"]
        if not adj or adj.get("delta_bps") is None:
            continue
        assert adj["price"] == pytest.approx(adj["base_price"] * 1.005)
        assert adj["delta_bps"] < 0  # precio más alto ⇒ rendimiento más bajo


def test_volumen_en_caja(client):
    small = client.get("/api/snapshot", params={"target_nominal": 1}).json()
    for r in small["instruments"]:
        if r["buy"] and r["ask"]:
            assert r["buy"]["price"] == pytest.approx(r["ask"]["price"])
            assert r["buy"]["fill"]["levels"] == 1


def test_curvas(client):
    snap = client.get("/api/snapshot").json()
    assert snap["curves"]["FIXED"]["tna"] is not None
    assert snap["curves"]["DL"]["tir_usd"]["n"] >= 3


def test_validacion_parametros(client):
    assert client.get("/api/snapshot", params={"adj_side": "x"}).status_code == 422
    assert client.get("/api/snapshot", params={"target_nominal": -5}).status_code == 422


def test_instrumento_y_flujos(client):
    data = client.get("/api/instruments/TY30P").json()
    assert data["coupon_frequency"] == 2
    assert sum(f["amortization"] for f in data["flows"]) == pytest.approx(100.0)
    assert client.get("/api/instruments/NOEXISTE").status_code == 404


def test_validar_sin_docta(client):
    assert client.get("/api/validate/S29E7").status_code == 400


def test_clave_de_acceso(tmp_path):
    s = dataclasses.replace(
        get_settings(),
        market_source="demo",
        reference_enabled=False,
        cache_dir=tmp_path,
        use_docta_flows=False,
        docta_client_id="",
        docta_client_secret="",
        frontend_dist=tmp_path / "no-dist",
        access_key="secreta123",
    )
    with TestClient(create_app(s)) as c:
        assert c.get("/api/health").status_code == 200  # libre para chequeos del hosting
        assert c.get("/api/config").status_code == 401
        assert c.get("/api/config?clave=otra").status_code == 401
        r = c.get("/api/config?clave=secreta123", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/api/config"
        assert c.get("/api/config").status_code == 200  # la cookie quedó guardada


def test_modo_manual_no_consulta_solo():
    from app.providers.demo import DemoProvider
    from app.services.market import MarketService

    svc = MarketService(DemoProvider(lambda: None), [], refresh_seconds=0, stale_after=15)
    assert not svc.auto and svc.refresh_seconds is None
    assert svc.should_poll()  # al arrancar
    svc.status.cycles = 1
    assert not svc.should_poll() and not svc.is_stale()
    svc.trigger()
    assert svc.should_poll()  # botón
