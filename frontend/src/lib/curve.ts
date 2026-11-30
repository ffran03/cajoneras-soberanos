import type { MetricKey, Point, Row } from "./types";

export interface LogFit {
  a: number;
  b: number;
  sigma: number;
  n: number;
}

/** Mínimos cuadrados y = a + b·ln(x); σ = desvío de residuos con n − 2 grados de libertad. */
export function fitLog(points: [number, number][]): LogFit | null {
  const pts = points.filter(([x, y]) => x > 0 && Number.isFinite(y));
  const n = pts.length;
  if (n < 3) return null;
  const xs = pts.map(([x]) => Math.log(x));
  const ys = pts.map(([, y]) => y);
  const mx = xs.reduce((s, v) => s + v, 0) / n;
  const my = ys.reduce((s, v) => s + v, 0) / n;
  const sxx = xs.reduce((s, v) => s + (v - mx) ** 2, 0);
  if (sxx === 0) return null;
  const b = xs.reduce((s, v, i) => s + (v - mx) * (ys[i] - my), 0) / sxx;
  const a = my - b * mx;
  const ssr = xs.reduce((s, v, i) => s + (ys[i] - (a + b * v)) ** 2, 0);
  return { a, b, sigma: Math.sqrt(ssr / (n - 2)), n };
}

export function metricOf(p: Point | null | undefined, key: MetricKey): number | null {
  const v = p?.metrics?.[key];
  return v == null || !Number.isFinite(v) ? null : v;
}

/** Rendimiento de referencia para ubicar la curva: medio; si falta, promedio o la punta disponible. */
export function midMetric(r: Row, key: MetricKey): number | null {
  const m = metricOf(r.mid, key);
  if (m != null) return m;
  const b = metricOf(r.bid, key);
  const a = metricOf(r.ask, key);
  if (b != null && a != null) return (a + b) / 2;
  return b ?? a;
}

/** Métrica de la curva para cada familia. */
export function curveMetric(family: Row["family"], dlMetric: MetricKey): MetricKey {
  if (family === "FIXED") return "tna";
  if (family === "CER") return "tir_real";
  return dlMetric;
}
