import { useMemo, useState } from "react";
import * as f from "../lib/format";
import type { Params, Row } from "../lib/types";

type SortKey =
  | "ticker" | "maturity" | "days" | "bidQ" | "bid" | "ask" | "askQ" | "vol"
  | "yBid" | "yAsk" | "spread" | "yBuy" | "ySell" | "adjP" | "adjY" | "adjD";

const FAMILY_ORDER = { FIXED: 0, CER: 1, DL: 2 } as const;

function sortValue(r: Row, k: SortKey): number | string | null {
  switch (k) {
    case "ticker": return r.ticker;
    case "maturity": return r.maturity;
    case "days": return r.days;
    case "bidQ": return r.bid?.size ?? null;
    case "bid": return r.bid?.price ?? null;
    case "ask": return r.ask?.price ?? null;
    case "askQ": return r.ask?.size ?? null;
    case "vol": return r.totals.total;
    case "yBid": return r.bid?.primary ?? null;
    case "yAsk": return r.ask?.primary ?? null;
    case "spread": return r.spread_bps;
    case "yBuy": return r.buy?.primary ?? null;
    case "ySell": return r.sell?.primary ?? null;
    case "adjP": return r.adjusted?.price ?? null;
    case "adjY": return r.adjusted?.primary ?? null;
    case "adjD": return r.adjusted?.delta_bps ?? null;
  }
}

const SIDE_LABEL = { bid: "compra", ask: "venta", mid: "punto medio" } as const;

interface Props {
  rows: Row[];
  params: Params;
  selected: string | null;
  onSelect: (t: string) => void;
}

export function InstrumentTable({ rows, params, selected, onSelect }: Props) {
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 } | null>(null);

  const sorted = useMemo(() => {
    const base = [...rows].sort(
      (a, b) => FAMILY_ORDER[a.family] - FAMILY_ORDER[b.family] || a.days - b.days,
    );
    if (!sort) return base;
    return base.sort((a, b) => {
      const va = sortValue(a, sort.key);
      const vb = sortValue(b, sort.key);
      if (va == null && vb == null) return 0;
      if (va == null) return 1; // vacíos siempre al final
      if (vb == null) return -1;
      return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
    });
  }, [rows, sort]);

  const th = (key: SortKey, label: string, cls = "", title?: string) => {
    const active = sort?.key === key;
    const ariaSort = active ? (sort!.dir === 1 ? "ascending" : "descending") : "none";
    return (
      <th className={cls} aria-sort={ariaSort} title={title}>
        <button
          type="button"
          onClick={() =>
            setSort((s) => (s?.key === key ? (s.dir === 1 ? { key, dir: -1 } : null) : { key, dir: 1 }))
          }
        >
          {label}
          <span className="sort" aria-hidden>
            {active ? (sort!.dir === 1 ? "▲" : "▼") : ""}
          </span>
        </button>
      </th>
    );
  };

  const adjLabel = `${params.adj_pct > 0 ? "+" : ""}${f.num(params.adj_pct, 2)}% s/ ${SIDE_LABEL[params.adj_side]}`;

  if (!rows.length) {
    return (
      <div className="panel empty-state">
        <strong>No hay instrumentos para estos filtros</strong>
        Ampliá el rango de vencimientos o elegí otra familia.
      </div>
    );
  }

  return (
    <div className="table-wrap" style={{ maxHeight: "72vh" }}>
      <table className="table">
        <thead>
          <tr className="table__groups">
            <th className="left" colSpan={3}>Instrumento</th>
            <th className="group-start" colSpan={2}>Punta compradora</th>
            <th className="group-start" colSpan={2}>Punta vendedora</th>
            <th className="group-start" colSpan={1}>Volumen</th>
            <th className="group-start" colSpan={3}>Rendimiento (mejor punta)</th>
            <th className="group-start" colSpan={2}>En caja · {f.vn(params.target_nominal)} VN</th>
            <th className="group-start" colSpan={3}>Oficón · {adjLabel}</th>
          </tr>
          <tr>
            {th("ticker", "Ticker", "left")}
            {th("maturity", "Vencimiento", "left")}
            {th("days", "Días", "", "Días al vencimiento desde la liquidación")}
            {th("bidQ", "Cant.", "group-start")}
            {th("bid", "Precio")}
            {th("ask", "Precio", "group-start")}
            {th("askQ", "Cant.")}
            {th("vol", "Total VN", "group-start", "Suma de cantidades en todas las puntas visibles")}
            {th("yBid", "Compra", "group-start")}
            {th("yAsk", "Venta")}
            {th("spread", "Spread", "", "Rendimiento compra − rendimiento venta, en puntos básicos")}
            {th("ySell", "Vender", "group-start", "Rendimiento al precio promedio de vender el nominal objetivo (recorre compras)")}
            {th("yBuy", "Comprar", "", "Rendimiento al precio promedio de comprar el nominal objetivo (recorre ventas)")}
            {th("adjP", "Precio aj.", "group-start")}
            {th("adjY", "Rend. aj.")}
            {th("adjD", "Δ vs base", "", "Rendimiento ajustado − rendimiento sin ajuste, en puntos básicos")}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => {
            const metric = r.primary_key ? f.METRIC_LABEL[r.primary_key] : "";
            const partial = (p: Row["buy"]) => p?.fill && !p.fill.complete;
            return (
              <tr
                key={r.ticker}
                aria-selected={selected === r.ticker}
                onClick={() => onSelect(r.ticker)}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(r.ticker)}
                tabIndex={0}
              >
                <td className="left">
                  <span className="ticker">{r.ticker}</span>
                  {metric && (
                    <span className="tag tag--metric" title={r.primary_key ? f.METRIC_HELP[r.primary_key] : ""}>
                      {metric}
                    </span>
                  )}
                  {!r.verified && (
                    <span className="tag tag--flag" title={r.notes || "Términos estimados: verificar con el prospecto"} aria-label="Términos sin verificar">
                      !
                    </span>
                  )}
                  {r.stale && r.book && <span className="tag tag--warn">dato viejo</span>}
                  {r.warning && (
                    <span className="tag tag--warn" title={r.warning}>
                      revisar precio
                    </span>
                  )}
                  {!r.book && r.feed_error && (
                    <span className="tag tag--warn" title={r.feed_error}>
                      sin puntas
                    </span>
                  )}
                </td>
                <td className="left">{f.date(r.maturity)}</td>
                <td>{f.days(r.days)}</td>
                <td className="group-start">{f.vn(r.bid?.size)}</td>
                <td className="strong">{f.price(r.bid?.price)}</td>
                <td className="group-start strong">{f.price(r.ask?.price)}</td>
                <td>{f.vn(r.ask?.size)}</td>
                <td className="group-start">{f.vn(r.totals.total)}</td>
                <td className="group-start strong">{f.pct(r.bid?.primary)}</td>
                <td className="strong">{f.pct(r.ask?.primary)}</td>
                <td>{f.bps(r.spread_bps)}</td>
                <td className="group-start">
                  {f.pct(r.sell?.primary)}
                  {partial(r.sell) && <span className="cell-sub">parcial</span>}
                </td>
                <td>
                  {f.pct(r.buy?.primary)}
                  {partial(r.buy) && <span className="cell-sub">parcial</span>}
                </td>
                <td className="group-start">{f.price(r.adjusted?.price)}</td>
                <td className="strong">{f.pct(r.adjusted?.primary)}</td>
                <td>{f.bps(r.adjusted?.delta_bps, true)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
