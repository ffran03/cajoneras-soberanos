import { useEffect, useMemo, useRef } from "react";
import type { Theme } from "../hooks/useLocalStorage";
import { fitLog, metricOf, midMetric } from "../lib/curve";
import { cssVar, echarts } from "../lib/echarts";
import * as f from "../lib/format";
import type { MetricKey, Row } from "../lib/types";

interface Props {
  rows: Row[];
  metric: MetricKey;
  theme: Theme;
  logScale: boolean;
  dim: boolean;
  selected: string | null;
  onSelect: (ticker: string) => void;
  label: string;
}

interface Pt {
  row: Row;
  x: number;
  bid: number | null;
  ask: number | null;
  adj: number | null;
  mid: number | null;
}

/** Paso de grilla 1-2-2,5-5 × 10^n. */
function niceStep(raw: number): number {
  const exp = Math.pow(10, Math.floor(Math.log10(raw)));
  const m = raw / exp;
  const nice = m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10;
  return nice * exp;
}

function tooltipNode(pt: Pt, metricLabel: string): HTMLElement {
  const root = document.createElement("div");
  root.style.cssText = "font-family:Montserrat,system-ui,sans-serif;font-size:12px;min-width:190px";
  const title = document.createElement("div");
  title.style.cssText = "font-weight:800;font-size:13px;margin-bottom:2px";
  title.textContent = pt.row.ticker;
  const sub = document.createElement("div");
  sub.style.cssText = "opacity:.7;margin-bottom:6px";
  sub.textContent = `Vto. ${f.date(pt.row.maturity)} · ${f.days(pt.row.days)} días · ${metricLabel}`;
  root.append(title, sub);
  const lines: [string, string, number | null][] = [
    ["Compra", cssVar("--compra"), pt.bid],
    ["Venta", cssVar("--venta"), pt.ask],
    ["Ajustado", cssVar("--ajustado"), pt.adj],
  ];
  for (const [name, color, val] of lines) {
    const row = document.createElement("div");
    row.style.cssText = "display:flex;align-items:center;gap:8px;padding:1px 0";
    const key = document.createElement("span");
    key.style.cssText = `width:12px;height:2px;border-radius:1px;background:${color}`;
    const v = document.createElement("strong");
    v.style.cssText = "font-variant-numeric:tabular-nums;min-width:58px";
    v.textContent = f.pct(val);
    const n = document.createElement("span");
    n.style.opacity = "0.75";
    n.textContent = name;
    row.append(key, v, n);
    root.append(row);
  }
  if (pt.row.spread_bps != null) {
    const s = document.createElement("div");
    s.style.cssText = "margin-top:4px;opacity:.75";
    s.textContent = `Spread compra–venta: ${f.bps(pt.row.spread_bps)}`;
    root.append(s);
  }
  return root;
}

export function YieldChart({ rows, metric, theme, logScale, dim, selected, onSelect, label }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  const pts: Pt[] = useMemo(
    () =>
      rows
        .filter((r) => r.days > 0)
        .map((r) => ({
          row: r,
          x: r.days,
          bid: metricOf(r.bid, metric),
          ask: metricOf(r.ask, metric),
          adj: metricOf(r.adjusted, metric),
          mid: midMetric(r, metric),
        }))
        .filter((p) => p.bid != null || p.ask != null || p.mid != null),
    [rows, metric],
  );

  useEffect(() => {
    if (!el.current) return;
    const inst = echarts.init(el.current, undefined, { renderer: "svg" });
    chart.current = inst;
    inst.on("click", (params) => {
      const data = params.data as { ticker?: string } | undefined;
      if (data?.ticker) onSelectRef.current(data.ticker);
    });
    const ro = new ResizeObserver(() => inst.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      inst.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const inst = chart.current;
    if (!inst) return;
    const ink = cssVar("--ink");
    const ink2 = cssVar("--ink-2");
    const ink3 = cssVar("--ink-3");
    const line = cssVar("--line");
    const lineStrong = cssVar("--line-strong");
    const surface = cssVar("--surface");
    const cCompra = cssVar("--compra");
    const cVenta = cssVar("--venta");
    const cAjuste = cssVar("--ajustado");
    const cFit = cssVar("--fit");
    const cWash = cssVar("--fit-wash");
    const cStem = cssVar("--stem");

    const fit = fitLog(pts.filter((p) => p.mid != null).map((p) => [p.x, p.mid as number]));
    const xs = pts.map((p) => p.x);
    const xMin = Math.min(...xs);
    const xMax = Math.max(...xs);
    const curve: [number, number][] = [];
    const upper: [number, number][] = [];
    const lower: [number, number][] = [];
    if (fit && xs.length) {
      const start = Math.max(1, xMin * 0.85);
      const end = xMax * 1.04;
      const N = 80;
      for (let i = 0; i <= N; i++) {
        const x = logScale ? start * Math.pow(end / start, i / N) : start + ((end - start) * i) / N;
        const y = fit.a + fit.b * Math.log(x);
        curve.push([x, y]);
        upper.push([x, y + fit.sigma]);
        lower.push([x, y - fit.sigma]);
      }
    }
    const band = fit && fit.sigma > 0 ? [...upper, ...lower.reverse()] : [];

    const ys: number[] = [];
    pts.forEach((p) => [p.bid, p.ask, p.adj, p.mid].forEach((v) => v != null && ys.push(v)));
    const sigma = fit?.sigma ?? 0;
    curve.forEach(([, y]) => ys.push(y - sigma, y + sigma));
    const yLo = Math.min(...ys);
    const yHi = Math.max(...ys);
    const pad = Math.max((yHi - yLo) * 0.08, 0.001);
    const step = niceStep((yHi - yLo + 2 * pad) / 5);
    const yMin = Math.floor((yLo - pad) / step) * step;
    const yMax = Math.ceil((yHi + pad) / step) * step;
    const stepPct = Math.round(step * 100 * 1000) / 1000;
    const yDecimals = Number.isInteger(stepPct) ? 0 : Number.isInteger(stepPct * 10) ? 1 : 2;

    const dot = (color: string, size = 9) => ({
      color,
      borderColor: surface,
      borderWidth: 2,
      opacity: 1,
      shadowBlur: 0,
      symbolSize: size,
    });

    const scatter = (name: string, key: "bid" | "ask" | "adj", color: string, symbol: string, size: number) => ({
      name,
      type: "scatter" as const,
      symbol,
      symbolSize: size,
      z: key === "adj" ? 6 : 5,
      itemStyle: dot(color, size),
      emphasis: { scale: 1.35 },
      data: pts
        .filter((p) => p[key] != null)
        .map((p) => ({
          value: [p.x, p[key]],
          ticker: p.row.ticker,
          itemStyle: selected && selected !== p.row.ticker ? { opacity: 0.35 } : undefined,
        })),
      tooltip: {
        formatter: (params: { dataIndex: number }) => {
          const list = pts.filter((p) => p[key] != null);
          return tooltipNode(list[params.dataIndex], label);
        },
      },
    });

    inst.setOption(
      {
        animation: false,
        textStyle: { fontFamily: "Montserrat, system-ui, sans-serif" },
        grid: { left: 52, right: 22, top: 20, bottom: 42 },
        tooltip: {
          trigger: "item",
          backgroundColor: surface,
          borderColor: lineStrong,
          borderWidth: 1,
          textStyle: { color: ink },
          extraCssText: "box-shadow:0 8px 24px rgba(0,0,0,.18);border-radius:8px;padding:10px 12px;",
        },
        xAxis: {
          type: logScale ? "log" : "value",
          logBase: 10,
          min: logScale ? Math.max(1, Math.floor(xMin * 0.7)) : 0,
          max: logScale ? Math.ceil(xMax * 1.3) : undefined,
          name: "Plazo (días)",
          nameLocation: "middle",
          nameGap: 28,
          nameTextStyle: { color: ink2, fontSize: 11, fontWeight: 600 },
          axisLine: { lineStyle: { color: lineStrong } },
          axisTick: { show: false },
          axisLabel: {
            color: ink3,
            fontSize: 11,
            formatter: (v: number) => f.days(v),
            showMinLabel: !logScale,
            showMaxLabel: !logScale,
          },
          minorTick: { show: logScale, splitNumber: 9, length: 3, lineStyle: { color: lineStrong } },
          splitLine: { show: false },
        },
        yAxis: {
          type: "value",
          min: yMin,
          max: yMax,
          interval: step,
          axisLine: { show: false },
          axisTick: { show: false },
          axisLabel: {
            color: ink3,
            fontSize: 11,
            formatter: (v: number) => `${f.num(v * 100, yDecimals)}%`,
          },
          splitLine: { lineStyle: { color: line, width: 1 } },
        },
        series: [
          {
            name: "Curva ±1σ",
            type: "custom",
            silent: true,
            z: 1,
            data: band.length ? [0] : [],
            renderItem: (_params: unknown, api: { coord: (v: number[]) => number[] }) => ({
              type: "polygon",
              shape: { points: band.map((p) => api.coord(p)) },
              style: { fill: cWash },
            }),
            tooltip: { show: false },
          },
          {
            name: "Curva ajustada",
            type: "line",
            data: curve,
            symbol: "none",
            silent: true,
            z: 3,
            lineStyle: { color: cFit, width: 2, cap: "round", join: "round" },
            tooltip: { show: false },
          },
          {
            name: "Spread",
            type: "custom",
            silent: true,
            z: 4,
            data: pts.filter((p) => p.bid != null && p.ask != null).map((p) => [p.x, p.bid, p.ask]),
            renderItem: (_params: unknown, api: { value: (i: number) => number; coord: (v: number[]) => number[] }) => {
              const a = api.coord([api.value(0), api.value(1)]);
              const b = api.coord([api.value(0), api.value(2)]);
              return {
                type: "line",
                shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] },
                style: { stroke: cStem, lineWidth: 2, lineCap: "round" },
              };
            },
            tooltip: { show: false },
          },
          scatter("Venta", "ask", cVenta, "circle", 9),
          scatter("Compra", "bid", cCompra, "circle", 9),
          scatter("Ajustado", "adj", cAjuste, "diamond", 12),
          {
            name: "Tickers",
            type: "scatter",
            symbolSize: 26,
            z: 7,
            itemStyle: { color: "rgba(0,0,0,0)" },
            emphasis: { scale: false, itemStyle: { color: "rgba(0,0,0,0)" } },
            data: pts.map((p) => {
              const top = Math.max(...[p.bid, p.ask, p.adj, p.mid].filter((v): v is number => v != null));
              return {
                value: [p.x, top],
                ticker: p.row.ticker,
                label: {
                  show: true,
                  formatter: p.row.ticker,
                  position: "top",
                  distance: 2,
                  color: selected === p.row.ticker ? ink : ink2,
                  fontWeight: selected === p.row.ticker ? 800 : 700,
                  fontSize: 11,
                  textBorderColor: surface,
                  textBorderWidth: 3,
                },
              };
            }),
            labelLayout: { hideOverlap: true },
            tooltip: { formatter: (params: { dataIndex: number }) => tooltipNode(pts[params.dataIndex], label) },
          },
        ],
      },
      { notMerge: true },
    );
  }, [pts, theme, logScale, selected, label]);

  return (
    <div
      ref={el}
      className={`chart ${dim ? "chart--dim" : ""}`}
      role="img"
      aria-label={`Curva de rendimientos (${label}) con puntas de compra, venta y precio ajustado. Los valores están en la tabla.`}
    />
  );
}
