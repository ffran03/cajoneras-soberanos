"""Arma la respuesta de /api/snapshot: puntas + rendimientos + ajuste de oficón + curvas."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from ..finance.analytics import MarketContext, Valuation, adjust_price, evaluate, fit_log_curve
from ..finance.instruments import Instrument
from ..finance.orderbook import OrderBook, walk_book
from ..finance.yields import YieldError
from .market import MarketService

Side = Literal["bid", "ask", "mid"]

CURVE_METRICS = {"FIXED": ("tna",), "CER": ("tir_real", "tna_proy_ars"), "DL": ("tir_usd", "tna_proy_ars")}


@dataclass(frozen=True)
class SnapshotParams:
    target_nominal: float
    adj_pct: float
    adj_side: Side
    cer_monthly_inflation: float
    dl_monthly_devaluation: float
    tc_override: float | None = None


def _clean(x: Any) -> Any:
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    return x


def _valuation_dict(v: Valuation) -> dict[str, Any]:
    return {
        "price": v.quote,
        "clean": v.clean,
        "accrued": v.accrued,
        "dirty": v.dirty,
        "primary": _clean(v.primary),
        "secondary": _clean(v.metrics.get(v.secondary_key)) if v.secondary_key else None,
        "metrics": {k: _clean(val) for k, val in v.metrics.items()},
        "duration": _clean(v.duration),
    }


def _point(instr: Instrument, price: float | None, ctx: MarketContext) -> tuple[dict | None, Valuation | None]:
    if price is None:
        return None, None
    try:
        v = evaluate(instr, price, ctx)
    except (YieldError, ValueError, OverflowError, ZeroDivisionError) as exc:
        return {"price": price, "error": str(exc)}, None
    return _valuation_dict(v), v


def _bps(a: dict | None, b: dict | None) -> float | None:
    if not a or not b or a.get("primary") is None or b.get("primary") is None:
        return None
    return (a["primary"] - b["primary"]) * 1e4


PARITY_RANGE = (0.4, 2.5)


def price_warning(instr: Instrument, parity: float | None) -> str | None:
    """Aviso si el precio no es coherente con el valor técnico (unidad de cotización o términos)."""
    if parity is None or PARITY_RANGE[0] <= parity <= PARITY_RANGE[1]:
        return None
    return (
        f"El precio equivale a {parity:.2f} veces el valor técnico. Revisá la unidad de cotización "
        f"(se asume precio por {instr.price_quote_per:g} VN) o los términos del bono."
    )


def analyze_instrument(
    instr: Instrument,
    book: OrderBook | None,
    ctx: MarketContext,
    params: SnapshotParams,
) -> dict[str, Any]:
    settle = ctx.calendar.settlement_date(ctx.trade_date, instr.settlement_days)
    days = (instr.maturity - settle).days
    out: dict[str, Any] = {
        "ticker": instr.ticker,
        "family": instr.family,
        "kind": instr.kind,
        "name": instr.name,
        "maturity": instr.maturity.isoformat(),
        "settlement_days": instr.settlement_days,
        "settle": settle.isoformat(),
        "days": days,
        "verified": instr.verified,
        "terms_source": instr.source,
        "notes": instr.notes,
        "zero_coupon": instr.is_zero_coupon,
        "price_quote_per": instr.price_quote_per,
        "primary_key": None,
        "secondary_key": None,
        "book": None,
        "totals": {"bid": 0.0, "ask": 0.0, "total": 0.0},
        "bid": None, "ask": None, "mid": None, "buy": None, "sell": None,
        "spread_bps": None,
        "adjusted": None,
        "detail": None,
        "warning": None,
    }
    if book is None:
        return out

    out["book"] = {
        "bids": [[lvl.price, lvl.size] for lvl in book.bids],
        "asks": [[lvl.price, lvl.size] for lvl in book.asks],
        "last": [book.last.price, book.last.size] if book.last else None,
        "crossed": book.crossed,
    }
    out["totals"] = {"bid": book.bid_size, "ask": book.ask_size, "total": book.bid_size + book.ask_size}

    bb, ba = book.best_bid, book.best_ask
    bid, v_bid = _point(instr, bb.price if bb else None, ctx)
    ask, v_ask = _point(instr, ba.price if ba else None, ctx)
    mid, v_mid = _point(instr, book.mid, ctx)
    if bid is not None and bb:
        bid["size"] = bb.size
    if ask is not None and ba:
        ask["size"] = ba.size
    out.update(bid=bid, ask=ask, mid=mid)

    # Volumen en caja: comprar recorre asks; vender recorre bids.
    for key, levels in (("buy", book.asks), ("sell", book.bids)):
        fill = walk_book(levels, params.target_nominal)
        if fill is None:
            continue
        pt, _ = _point(instr, fill.avg_price, ctx)
        if pt is not None:
            pt["fill"] = {
                "filled": fill.filled,
                "target": fill.target,
                "levels": fill.levels_used,
                "complete": fill.complete,
            }
        out[key] = pt

    ref = next((v for v in (v_mid, v_bid, v_ask) if v is not None), None)
    if ref is not None:
        out["primary_key"], out["secondary_key"] = ref.primary_key, ref.secondary_key
        out["detail"] = {
            "settle": ref.settle.isoformat(),
            "accrued": ref.accrued,
            "residual": ref.residual,
            "technical_value": ref.technical_value,
            "parity": _clean(ref.parity),
            "duration": _clean(ref.duration),
            "cer_coef": ref.cer_coef,
            "cer_ref_date": ref.cer_ref_date.isoformat() if ref.cer_ref_date else None,
            "cer_projected": ref.cer_projected,
            "fx_ref": ref.fx_ref,
            "notes": ref.notes,
        }
    out["spread_bps"] = _bps(bid, ask)
    out["warning"] = price_warning(instr, ref.parity if ref is not None else None)

    # Ajuste de oficón
    base_by_side = {"bid": (bid, bb.price if bb else None), "ask": (ask, ba.price if ba else None), "mid": (mid, book.mid)}
    side = params.adj_side
    base_pt, base_price = base_by_side[side]
    used_side = side
    if base_price is None:
        for alt in ("mid", "bid", "ask"):
            if base_by_side[alt][1] is not None:
                base_pt, base_price = base_by_side[alt]
                used_side = alt
                break
    if base_price is not None:
        adj_price = adjust_price(base_price, params.adj_pct)
        adj_pt, _ = _point(instr, adj_price, ctx)
        out["adjusted"] = {
            "side": used_side,
            "requested_side": side,
            "pct": params.adj_pct,
            "base_price": base_price,
            "base_primary": base_pt.get("primary") if base_pt else None,
            **(adj_pt or {}),
            "delta_bps": _bps(adj_pt, base_pt),
        }
    return out


def build_curves(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    curves: dict[str, dict[str, Any]] = {}
    for family, keys in CURVE_METRICS.items():
        fam_rows = [r for r in rows if r["family"] == family]
        curves[family] = {}
        for key in keys:
            pts = []
            for r in fam_rows:
                src = r.get("mid") or r.get("bid") or r.get("ask")
                if src and src.get("metrics") and src["metrics"].get(key) is not None and r["days"] > 0:
                    pts.append((float(r["days"]), src["metrics"][key]))
            fit = fit_log_curve(pts)
            curves[family][key] = (
                {"a": fit.a, "b": fit.b, "sigma": fit.sigma, "n": fit.n,
                 "x_min": min(p[0] for p in pts), "x_max": max(p[0] for p in pts)}
                if fit
                else None
            )
    return curves


def build_snapshot(
    market: MarketService,
    instruments: list[Instrument],
    ctx: MarketContext,
    params: SnapshotParams,
) -> dict[str, Any]:
    rows = []
    for instr in instruments:
        entry = market.status.books.get(instr.ticker)
        book = entry.book if entry else None
        row = analyze_instrument(instr, book, ctx, params)
        row["updated_at"] = entry.updated_at.isoformat() if entry and entry.updated_at else None
        row["stale"] = market.is_stale(entry.updated_at if entry else None)
        row["feed_error"] = entry.error if entry else None
        rows.append(row)
    st = market.status
    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "trade_date": ctx.trade_date.isoformat(),
        "feed": {
            "source": market.provider.name,
            "label": market.provider.label,
            "simulated": market.provider.simulated,
            "last_success": st.last_success.isoformat() if st.last_success else None,
            "last_attempt": st.last_attempt.isoformat() if st.last_attempt else None,
            "error": st.last_error,
            "consecutive_failures": st.consecutive_failures,
            "stale": market.is_stale(),
            "refresh_seconds": market.refresh_seconds,
            "stale_after_seconds": market.stale_after,
            "market_open": market.market_open,
            "manual": not market.auto,
            "usage": getattr(market.provider, "usage", None),
        },
        "params": {
            "target_nominal": params.target_nominal,
            "adj_pct": params.adj_pct,
            "adj_side": params.adj_side,
            "cer_monthly_inflation": params.cer_monthly_inflation,
            "dl_monthly_devaluation": params.dl_monthly_devaluation,
            "tc": ctx.fx.spot if ctx.fx else None,
            "tc_date": ctx.fx.spot_date.isoformat() if ctx.fx else None,
            "tc_overridden": params.tc_override is not None,
            "tc_source": ctx.fx.source if ctx.fx else None,
        },
        "instruments": rows,
        "curves": build_curves(rows),
    }
