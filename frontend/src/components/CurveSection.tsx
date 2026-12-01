import { useState } from "react";
import type { Theme } from "../hooks/useLocalStorage";
import { curveMetric, metricOf, midMetric } from "../lib/curve";
import * as f from "../lib/format";
import type { Family, MetricKey, Params, Row } from "../lib/types";
import { YieldChart } from "./YieldChart";

const SUBTITLE: Record<Family, string> = {
  FIXED: "LECAP, BONCAP y BONTE",
  CER: "BONCER, LECER y bonos CER",
  DL: "Letras y bonos dollar linked",
};

const FAM_VAR: Record<Family, string> = { FIXED: "var(--fam-fixed)", CER: "var(--fam-cer)", DL: "var(--fam-dl)" };

const SIDE_SHORT = { bid: "compra", ask: "venta", mid: "medio" } as const;

interface Props {
  family: Family;
  rows: Row[];
  params: Params;
  theme: Theme;
  dim: boolean;
  selected: string | null;
  onSelect: (t: string) => void;
}

function metricNote(family: Family, metric: MetricKey): string {
  if (family === "FIXED") return "TNA en pesos (bonos con cupón: TNA equivalente)";
  if (family === "CER") return "TIR real";
  return metric === "tir_usd" ? "TIR en dólares" : "TNA proyectada en pesos (devaluación supuesta)";
}

export function CurveSection({ family, rows, params, theme, dim, selected, onSelect }: Props) {
  const adjOn = params.adj_pct !== 0;
  const adjText = `${params.adj_pct > 0 ? "+" : ""}${f.num(params.adj_pct, 2)}% s/ ${SIDE_SHORT[params.adj_side]}`;
  const [dlMetric, setDlMetric] = useState<MetricKey>("tir_usd");
  const sorted = [...rows].sort((a, b) => a.days - b.days);
  const spanRatio = sorted.length ? Math.max(...sorted.map((r) => r.days)) / Math.max(1, Math.min(...sorted.map((r) => r.days))) : 1;
  // Sin elección del usuario: log si los plazos son muy dispares (p. ej. letras de 15 días y un bono 2030).
  const [scale, setScale] = useState<"auto" | "linear" | "log">("auto");
  const logScale = scale === "log" || (scale === "auto" && spanRatio > 20);
  const metric = curveMetric(family, dlMetric);
  const label = f.METRIC_LABEL[metric];
  const unverified = sorted.filter((r) => !r.verified).length;

  return (
    <section className="family" style={{ ["--fam" as string]: FAM_VAR[family] }} aria-labelledby={`fam-${family}`}>
      <div className="family__head">
        <h2 className="family__title" id={`fam-${family}`}>
          {f.FAMILY_TITLE[family]}
        </h2>
        <span className="family__sub">
          · {SUBTITLE[family]} · {metricNote(family, metric)}
        </span>
      </div>
      <div className={`family__grid${adjOn ? " family__grid--adj" : ""}`}>
        <div className="panel chart-card">
          <div className="chart-card__bar">
            <div className="legend" aria-label="Referencias del gráfico">
              <span className="legend__item">
                <span className="legend__dot" style={{ background: "var(--compra)" }} /> Compra
              </span>
              <span className="legend__item">
                <span className="legend__dot" style={{ background: "var(--venta)" }} /> Venta
              </span>
              <span className="legend__item">
                <span className="legend__diamond" style={{ background: "var(--ajustado)" }} /> Precio ajustado
              </span>
              <span className="legend__item">
                <span className="legend__line" style={{ background: "var(--fit)" }} /> Curva log. (punto medio)
              </span>
              <span className="legend__item">
                <span className="legend__band" style={{ background: "var(--fit-wash)", outline: "1px solid var(--line)" }} />
                ±1σ
              </span>
            </div>
            <div className="field__row">
              {family === "DL" && (
                <div className="segmented" role="group" aria-label="Métrica de la curva dollar linked">
                  <button type="button" aria-pressed={dlMetric === "tir_usd"} onClick={() => setDlMetric("tir_usd")}>
                    TIR USD
                  </button>
                  <button
                    type="button"
                    aria-pressed={dlMetric === "tna_proy_ars"}
                    onClick={() => setDlMetric("tna_proy_ars")}
                  >
                    TNA pesos proy.
                  </button>
                </div>
              )}
              <div className="segmented" role="group" aria-label="Escala del plazo">
                <button type="button" aria-pressed={!logScale} onClick={() => setScale("linear")}>
                  Lineal
                </button>
                <button type="button" aria-pressed={logScale} onClick={() => setScale("log")}>
                  Log
                </button>
              </div>
            </div>
          </div>
          {sorted.length ? (
            <YieldChart
              rows={sorted}
              metric={metric}
              theme={theme}
              logScale={logScale}
              dim={dim}
              selected={selected}
              onSelect={onSelect}
              label={label}
            />
          ) : (
            <div className="chart-empty">No hay instrumentos de esta familia con los filtros actuales.</div>
          )}
        </div>
        <div className="table-wrap">
          <table className={`table mini-table${adjOn ? " mini-table--adj" : ""}`}>
            <thead>
              {adjOn && (
                <tr className="table__groups">
                  <th className="left" colSpan={3}>
                    Punto medio
                  </th>
                  <th className="group-start" colSpan={2}>
                    Oficón {adjText}
                  </th>
                  <th />
                </tr>
              )}
              <tr>
                <th className="left">Ticker</th>
                <th className="left">{adjOn ? "Vto." : "Vencimiento"}</th>
                <th title={f.METRIC_HELP[metric]}>{label}</th>
                {adjOn && (
                  <>
                    <th className="group-start" title="Precio de referencia × (1 + ajuste)">
                      Precio aj.
                    </th>
                    <th title={`${label} al precio ajustado`}>{label} aj.</th>
                  </>
                )}
                <th title="Spread compra − venta">Spread</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((r) => (
                <tr
                  key={r.ticker}
                  aria-selected={selected === r.ticker}
                  onClick={() => onSelect(r.ticker)}
                  onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(r.ticker)}
                  tabIndex={0}
                >
                  <td className="left">
                    <span className="ticker">{r.ticker}</span>
                    {family === "FIXED" && !r.zero_coupon && <span className="tag">TNA eq.</span>}
                  </td>
                  <td className="left">{adjOn ? f.dateShort(r.maturity) : f.date(r.maturity)}</td>
                  <td className="strong">{f.pct(midMetric(r, metric))}</td>
                  {adjOn && (
                    <>
                      <td className="group-start">{f.price(r.adjusted?.price)}</td>
                      <td className="strong adj-cell">{f.pct(metricOf(r.adjusted, metric))}</td>
                    </>
                  )}
                  <td className="muted">{f.bps(r.spread_bps)}</td>
                </tr>
              ))}
              {!sorted.length && (
                <tr>
                  <td colSpan={adjOn ? 6 : 4} className="left muted">
                    Sin instrumentos
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          {unverified > 0 && (
            <p className="field__hint" style={{ padding: "8px 12px", margin: 0, borderTop: "1px solid var(--line)" }}>
              {unverified === sorted.length ? "Todos los" : `${unverified} de ${sorted.length}`} instrumentos con términos
              estimados (sin verificar contra prospecto). Ver detalle de cada bono.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
