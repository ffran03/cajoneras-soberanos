"""Catálogo automático de instrumentos desde Docta: tasa fija, CER y dollar linked.

Por cada ticker del catálogo de Docta (`/bonds/instruments`) se piden dos cosas:

1. El cashflow (`/bonds/analytics/{ticker}/cashflow?nominal_units=100`).
2. La calculadora (`/analytics/bonds/pricer`) con una TIR fija, que devuelve el precio sucio,
   la liquidación y los valores de referencia que usa Docta: `cer_issue_date` y
   `cer_settlement_date` en CER, `tc_oficial` en dollar linked.

Cómo se leen los flujos (por 100 VN):

- Amortización: `capital` (sin ajustar).
- Interés, tasa fija: `adj_interest_amount`. En las LECAP y BONCAP es el interés capitalizado
  (VF − 100); `interest_amount` viene en 0.
- Interés, CER y DL (flujos futuros): `adj_interest_amount / coeficiente`. `interest_amount`
  calcula el cupón sobre el 100% del VN aun después de amortizar (TX28, DICP), mientras que el
  ajustado usa el saldo residual. El coeficiente es `adj_capital / capital` de los flujos futuros.
- LECAP y BONCAP: además se recalcula el VF con la TEM (`interest_rate`) capitalizada por meses
  30/360 desde la emisión: VF = 100 · (1 + TEM)^meses. Si el `cash_flow` de Docta no coincide
  (pasa con las LECAP recién emitidas), se usa el VF de la TEM y el bono queda marcado.

Control: con los flujos armados se recalcula el precio a la TIR enviada y se compara con el
precio de la calculadora de Docta. Si la diferencia supera `PRICE_TOLERANCE`, el bono queda
sin verificar ("!") y la diferencia aparece en sus notas.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..finance.instruments import Instrument, instrument_from_dict
from ..finance.yields import YieldError, price_from_tir, timed_flows
from ..providers.base import ProviderError
from ..providers.docta import DoctaClient, cashflow_table, pricer_fields

log = logging.getLogger(__name__)

DOCTA_CLASSES: dict[str, str] = {"FIXED_RATE": "FIXED", "CER": "CER", "DOLLAR_LINKED": "DL"}
# TIR que se manda a la calculadora para obtener un precio de control.
PRICER_TIR: dict[str, float] = {"FIXED": 0.30, "CER": 0.08, "DL": 0.08}
# Docta cuenta el plazo desde la concertación y nosotros desde la liquidación: un día de
# diferencia mueve el precio menos de 0,1% a tasas normales. Por encima de esto, no coincide.
PRICE_TOLERANCE = 0.005
TEM_TOLERANCE = 0.001
# Segunda TIR para confirmar que la diferencia con Docta es un factor constante (capitalización).
PRICER_TIR_ALT = 0.12
SCALE_CONSISTENCY = 0.002
# Un bono sin verificar se vuelve a pedir pasados estos días (por si Docta corrige el dato).
RETRY_UNVERIFIED_DAYS = 3


class CatalogError(ValueError):
    """No se pudo armar el instrumento con los datos de Docta."""


def _num(x: Any) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def _opt(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _date(x: Any) -> date | None:
    try:
        return date.fromisoformat(str(x)[:10])
    except (TypeError, ValueError):
        return None


def months_30_360(start: date, end: date) -> float:
    """Meses entre dos fechas con la convención 30E/360 (día 31 → 30)."""
    d1, d2 = min(start.day, 30), min(end.day, 30)
    return (end.year - start.year) * 12 + (end.month - start.month) + (d2 - d1) / 30.0


def lecap_final_value(tem: float, issue: date, maturity: date, face: float = 100.0) -> float:
    """Valor final de una LECAP o BONCAP: VN · (1 + TEM)^meses (30/360 desde la emisión)."""
    return face * (1.0 + tem) ** months_30_360(issue, maturity)


def kind_for(ticker: str, family: str, zero_coupon: bool) -> str:
    t = ticker.upper()
    if family == "FIXED":
        if t.startswith("TTD"):
            return "DUAL"
        if t.startswith("S"):
            return "LECAP"
        return "BONCAP" if zero_coupon else "BONTE"
    if family == "CER":
        if t.startswith("X"):
            return "LECER"
        if t.startswith(("DIC", "DIP")):
            return "DISCOUNT"
        if t.startswith(("PAR", "PAP")):
            return "PAR"
        if t.startswith("CUAP"):
            return "CUASIPAR"
        return "BONCER"
    return "LETRA DL" if t.startswith("D") else "BONO DL"


def currency_duplicates(items: list[dict]) -> set[str]:
    """Tickers que repiten el ISIN de otro con un sufijo de moneda (DICPD = DICP en dólares)."""
    by_isin: dict[str, set[str]] = {}
    for it in items:
        if it.get("isin") and it.get("ticker"):
            by_isin.setdefault(str(it["isin"]), set()).add(str(it["ticker"]).upper())
    dup: set[str] = set()
    for tickers in by_isin.values():
        for t in tickers:
            if t[-1] in ("D", "C") and t[:-1] in tickers:
                dup.add(t)
    return dup


def _index_factor(family: str, pricer: dict) -> float | None:
    if family == "CER":
        num, den = _opt(pricer.get("cer_settlement_date")), _opt(pricer.get("cer_issue_date"))
        return num / den if num and den else None
    if family == "DL":
        return _opt(pricer.get("tc_oficial"))
    return 1.0


def build_instrument(
    ticker: str,
    family: str,
    rows: list[dict],
    pricer: dict,
    today: date,
    pricer_alt: dict | None = None,
) -> dict:
    """Arma la definición del instrumento (formato de instruments.json) con los datos de Docta.

    `rows` son las filas del cashflow y `pricer` la respuesta de la calculadora pedida con
    TIR = PRICER_TIR[family]. Devuelve el dict listo para `instrument_from_dict`, con
    `verified` según el control contra la calculadora y la explicación en `notes`.

    `pricer_alt` (otra TIR) se usa solo en bonos CER con cupones cuyo precio difiere del de
    Docta en un factor mayor a 1 (Discount y Cuasipar: el cashflow no incluye la capitalización
    de intereses). Si el factor es el mismo a las dos TIR, se aplica a todos los flujos.
    """
    ticker = ticker.upper()
    if family not in PRICER_TIR:
        raise CatalogError(f"familia {family} no soportada")
    flows_raw = [r for r in rows if _date(r.get("payment_date"))]
    if not flows_raw:
        raise CatalogError("Docta no devolvió flujos")
    flows_raw.sort(key=lambda r: _date(r["payment_date"]))
    maturity = _date(flows_raw[-1]["payment_date"])
    issues = [d for d in (_date(r.get("issue_date")) for r in flows_raw) if d]
    issue = min(issues) if issues else None
    notes: list[str] = []
    if issue is None or issue >= maturity:
        issue = maturity - timedelta(days=365)
        notes.append("Fecha de emisión estimada (Docta no la informa): solo afecta el valor técnico.")

    settle = _date(pricer.get("settlement_date")) or today
    raw: dict[str, Any] = {
        "ticker": ticker,
        "family": family,
        "issue_date": issue.isoformat(),
        "maturity": maturity.isoformat(),
        "day_count": "ACT/365",
        "settlement_days": 1,
        "price_quote_per": 100,
        "source": "Docta (catálogo automático)",
    }
    if family == "CER":
        base = _opt(pricer.get("cer_issue_date"))
        if not base:
            raise CatalogError("la calculadora de Docta no informó el CER base (cer_issue_date)")
        raw["cer_base"] = base

    # Coeficiente de ajuste de los flujos futuros (CER o TC), para pasar de valores ajustados a VN.
    future_factor = None
    if family != "FIXED":
        for r in flows_raw:
            cap, adj_cap = _num(r.get("capital")), _opt(r.get("adj_capital"))
            if _date(r["payment_date"]) > settle and cap > 0 and adj_cap:
                future_factor = adj_cap / cap
                break
        future_factor = future_factor or _index_factor(family, pricer)

    flows: list[dict[str, Any]] = []
    for r in flows_raw:
        pay = _date(r["payment_date"])
        amort = _num(r.get("capital"))
        adj_int = _opt(r.get("adj_interest_amount"))
        if family == "FIXED":
            interest = adj_int if adj_int is not None else _num(r.get("interest_amount"))
        elif pay > settle and adj_int is not None and future_factor:
            interest = adj_int / future_factor
        else:
            interest = _num(r.get("interest_amount"))
        flows.append({"date": pay.isoformat(), "interest": round(interest, 10), "amortization": amort})

    total_amort = sum(f["amortization"] for f in flows)
    if total_amort <= 0:
        raise CatalogError("los flujos de Docta no tienen amortización")
    zero_coupon = len(flows) == 1
    verified = True

    if family == "FIXED" and zero_coupon:
        face = flows[0]["amortization"]
        vf = face + flows[0]["interest"]
        tem = _opt(flows_raw[0].get("interest_rate")) or 0.0
        if 0 < tem < 0.2 and issues:
            vf_tem = lecap_final_value(tem, issue, maturity, face)
            if abs(vf / vf_tem - 1) > TEM_TOLERANCE:
                notes.append(
                    f"Docta informa un valor final de {vf:.6f}, pero con la TEM de {tem:.2%} capitalizada desde "
                    f"la emisión da {vf_tem:.6f}: se usa este último. Verificar con el prospecto."
                )
                vf, verified = vf_tem, False
        raw["redemption"] = round(vf * 100.0 / face, 8)
    else:
        raw["flows"] = flows

    raw["kind"] = kind_for(ticker, family, zero_coupon)
    raw["name"] = f"{raw['kind']} vto. {maturity:%d/%m/%Y}"

    instr = instrument_from_dict(raw)
    problem = pricer_discrepancy(instr, family, pricer)
    if problem and pricer_alt is not None and capitalization_candidate(instr, family, pricer):
        k1, k2 = price_ratio(instr, family, pricer), price_ratio(instr, family, pricer_alt)
        if k1 and k2 and abs(k1 / k2 - 1.0) <= SCALE_CONSISTENCY:
            raw["flows"] = [
                {**f, "interest": round(f["interest"] * k1, 10), "amortization": round(f["amortization"] * k1, 10)}
                for f in flows
            ]
            # Las amortizaciones suman 100·k: ese es el VN de referencia del bono capitalizado.
            raw["face_value"] = round(100.0 * k1, 10)
            t1, t2 = _opt(pricer.get("tea")) or 0.0, _opt(pricer_alt.get("tea")) or 0.0
            notes.append(
                f"Docta valúa este bono con un factor {k1:.4f} sobre los flujos de su cashflow (capitalización de "
                f"intereses): se aplicó y el precio coincide con su calculadora a TIR {t1:.0%} y {t2:.0%}."
            )
            problem = None
    if problem:
        verified = False
        notes.append(f"No coincide con la calculadora de Docta: {problem}.")
    elif verified:
        notes.insert(0, "Flujos y referencias de Docta; precio verificado contra su calculadora.")
    raw["verified"] = verified
    raw["notes"] = " ".join(notes)
    return raw


def _price_pair(instr: Instrument, family: str, pricer: dict) -> tuple[float, float, float] | str:
    """(TIR, precio de nuestros flujos, precio de Docta) en unidades del bono, o el motivo del error."""
    tir = _opt(pricer.get("tea"))
    if tir is None:
        tir = _opt(pricer.get("tir"))
    price = _opt(pricer.get("market_price"))
    settle = _date(pricer.get("settlement_date"))
    factor = _index_factor(family, pricer)
    if tir is None or not price or settle is None or not factor:
        return "la calculadora no devolvió precio, TIR o referencias"
    flows = [(f.date, f.total) for f in instr.future_flows(settle)]
    if not flows:
        return "sin flujos futuros"
    try:
        ours = price_from_tir(timed_flows(settle, flows), tir)
    except (YieldError, OverflowError, ZeroDivisionError) as exc:
        return str(exc)
    return tir, ours, price / factor


def pricer_discrepancy(instr: Instrument, family: str, pricer: dict, tol: float = PRICE_TOLERANCE) -> str | None:
    """Compara el precio de nuestros flujos a la TIR de Docta con el precio de su calculadora."""
    pair = _price_pair(instr, family, pricer)
    if isinstance(pair, str):
        return pair
    tir, ours, theirs = pair
    diff = ours / theirs - 1.0
    if abs(diff) <= tol:
        return None
    return f"a TIR {tir:.2%} da {theirs:.4f} y nuestros flujos {ours:.4f} por 100 VN ({diff:+.2%})"


def price_ratio(instr: Instrument, family: str, pricer: dict) -> float | None:
    """Precio de Docta / precio de nuestros flujos, a la misma TIR."""
    pair = _price_pair(instr, family, pricer)
    if isinstance(pair, str) or pair[1] <= 0:
        return None
    return pair[2] / pair[1]


def capitalization_candidate(instr: Instrument, family: str, pricer: dict) -> bool:
    """Bono CER con cupones cuyo precio en Docta es el nuestro por un factor entre 1 y 2
    (intereses capitalizados que el cashflow no muestra). La capitalización solo agrega VN."""
    if family != "CER" or instr.is_zero_coupon:
        return False
    k = price_ratio(instr, family, pricer)
    return k is not None and 1.0 + PRICE_TOLERANCE < k < 2.0


# --------------------------------------------------------------------------- servicio
@dataclass
class SyncResult:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    requests: int = 0
    fx: float | None = None

    def summary(self) -> str:
        return (
            f"{len(self.added)} nuevos, {len(self.updated)} actualizados, {len(self.errors)} con error, "
            f"{len(self.skipped)} omitidos ({self.requests} pedidos a Docta)"
        )


class DoctaCatalog:
    """Instrumentos de Docta guardados en `path` (JSON) y su sincronización incremental.

    Solo se piden los tickers que faltan, los que dieron error y los no verificados con más de
    RETRY_UNVERIFIED_DAYS días. La lista del catálogo se vuelve a pedir cada `refresh_hours`.
    """

    def __init__(self, path: Path, refresh_hours: float = 24.0, spacing: float = 0.3):
        self.path = path
        self.refresh_hours = refresh_hours
        self.spacing = max(0.0, spacing)
        self.entries: dict[str, dict[str, Any]] = {}
        self.synced_at: datetime | None = None
        self.last_error: str | None = None
        self.last_result: SyncResult | None = None
        self._lock = asyncio.Lock()
        self._load()

    # ------------------------------------------------------------------ archivo
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("Catálogo de Docta ilegible (%s): %s", self.path, exc)
            return
        self.entries = {k.upper(): v for k, v in (raw.get("instruments") or {}).items()}
        try:
            self.synced_at = datetime.fromisoformat(raw["synced_at"]) if raw.get("synced_at") else None
        except ValueError:
            self.synced_at = None

    def _save(self) -> None:
        body = {
            "readme": (
                "Generado por la app desde la API de Docta (catálogo, cashflow y calculadora). "
                "Se actualiza solo; los instrumentos de instruments.json tienen prioridad."
            ),
            "synced_at": self.synced_at.isoformat() if self.synced_at else None,
            "instruments": dict(sorted(self.entries.items())),
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log.warning("No se pudo guardar el catálogo de Docta: %s", exc)

    # ------------------------------------------------------------------ consultas
    def definitions(self, exclude: set[str] = frozenset()) -> list[dict]:
        """Definiciones válidas (sin errores ni omitidos), sin los tickers de `exclude`."""
        out = []
        for ticker, e in sorted(self.entries.items()):
            if ticker in exclude or not e.get("definition"):
                continue
            out.append(e["definition"])
        return out

    def due(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        return self.synced_at is None or now - self.synced_at > timedelta(hours=self.refresh_hours)

    def _needs_fetch(self, ticker: str, now: datetime, force: bool) -> bool:
        e = self.entries.get(ticker)
        if force or e is None or e.get("error"):
            return True
        if e.get("skip"):
            return False
        d = e.get("definition") or {}
        if not d.get("verified", False):
            try:
                age = now - datetime.fromisoformat(e["synced_at"])
            except (KeyError, ValueError):
                return True
            return age > timedelta(days=RETRY_UNVERIFIED_DAYS)
        return False

    # ------------------------------------------------------------------ sincronización
    async def sync(
        self,
        client: DoctaClient,
        today: date,
        curated: set[str] = frozenset(),
        force: bool = False,
        settlement_days: int = 1,
    ) -> SyncResult:
        async with self._lock:
            res = SyncResult()
            now = datetime.now(timezone.utc)
            catalog: list[tuple[str, str, dict]] = []
            for cls, family in DOCTA_CLASSES.items():
                items = await client.catalog(cls, limit=500)
                res.requests += 1
                catalog.extend((str(it.get("ticker", "")).upper(), family, it) for it in items if it.get("ticker"))
            dups = currency_duplicates([it for _, _, it in catalog])

            for ticker, family, _ in catalog:
                if ticker in curated:
                    continue
                if ticker in dups:
                    res.skipped[ticker] = "misma emisión que otro ticker en otra moneda"
                    continue
                if not self._needs_fetch(ticker, now, force):
                    continue
                try:
                    entry, n = await self._fetch(client, ticker, family, today, settlement_days, res)
                except ProviderError as exc:
                    msg = str(exc)
                    res.errors[ticker] = msg
                    prev = self.entries.get(ticker, {})
                    self.entries[ticker] = {**prev, "error": msg, "synced_at": now.isoformat()}
                    if "HTTP 429" in msg:
                        log.warning("Docta: límite de pedidos alcanzado; el resto queda para la próxima")
                        break
                    continue
                res.requests += n
                (res.updated if ticker in self.entries else res.added).append(ticker)
                self.entries[ticker] = entry

            self.synced_at = now
            self.last_error = None
            self.last_result = res
            self._save()
            log.info("Catálogo de Docta: %s", res.summary())
            return res

    async def _fetch(
        self, client: DoctaClient, ticker: str, family: str, today: date, settlement_days: int, res: SyncResult
    ) -> tuple[dict, int]:
        now = datetime.now(timezone.utc).isoformat()
        cf = await client.cashflow(ticker, nominal_units=100)
        await asyncio.sleep(self.spacing)
        rows = cashflow_table(cf)
        last = max((_date(r.get("payment_date")) for r in rows), default=None, key=lambda d: d or date.min)
        if last is None:
            return {"family": family, "error": "Docta no devolvió flujos", "synced_at": now}, 1
        if last <= today:
            return {"family": family, "skip": "vencido", "maturity": last.isoformat(), "synced_at": now}, 1
        raw_pricer = await client.pricer(ticker, PRICER_TIR[family], settlement_days, today, target="tir")
        await asyncio.sleep(self.spacing)
        pricer = pricer_fields(raw_pricer)
        if family == "DL" and _opt(pricer.get("tc_oficial")):
            res.fx = _opt(pricer.get("tc_oficial"))
        n = 2
        try:
            definition = build_instrument(ticker, family, rows, pricer, today)
            if not definition["verified"] and capitalization_candidate(instrument_from_dict(definition), family, pricer):
                alt = await client.pricer(ticker, PRICER_TIR_ALT, settlement_days, today, target="tir")
                await asyncio.sleep(self.spacing)
                n += 1
                definition = build_instrument(ticker, family, rows, pricer, today, pricer_alt=pricer_fields(alt))
            instrument_from_dict(definition)  # valida que el motor lo acepte
        except (CatalogError, ValueError, YieldError) as exc:
            return {"family": family, "error": str(exc), "synced_at": now}, n
        return {"family": family, "synced_at": now, "definition": definition}, n

    def describe(self) -> dict:
        ok = sum(1 for e in self.entries.values() if e.get("definition"))
        unverified = sum(1 for e in self.entries.values() if (e.get("definition") or {}).get("verified") is False)
        errors = {t: e["error"] for t, e in self.entries.items() if e.get("error")}
        return {
            "synced_at": self.synced_at.isoformat() if self.synced_at else None,
            "instruments": ok,
            "unverified": unverified,
            "errors": errors,
            "last_error": self.last_error,
        }
