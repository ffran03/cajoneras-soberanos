import type { Family, MetricKey } from "./types";

const nf = (min: number, max = min) =>
  new Intl.NumberFormat("es-AR", { minimumFractionDigits: min, maximumFractionDigits: max });

const NF0 = nf(0);
const NF1 = nf(1);
const NF2 = nf(2);
const NF3 = nf(3);

export const dash = "—";

export function pct(x: number | null | undefined, digits = 2): string {
  if (x == null || !Number.isFinite(x)) return dash;
  return `${(digits === 1 ? NF1 : NF2).format(x * 100)}%`;
}

export function bps(x: number | null | undefined, signed = false): string {
  if (x == null || !Number.isFinite(x)) return dash;
  const s = NF1.format(Math.abs(x));
  const sign = signed ? (x > 0.05 ? "+" : x < -0.05 ? "−" : "") : x < 0 ? "−" : "";
  return `${sign}${s} pb`;
}

/** Precio con decimales según magnitud: 105,250 · 1.345,80 · 159.598 */
export function price(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return dash;
  if (x >= 10000) return NF0.format(x);
  if (x >= 1000) return NF2.format(x);
  return NF3.format(x);
}

export function num(x: number | null | undefined, digits = 2): string {
  if (x == null || !Number.isFinite(x)) return dash;
  return nf(digits).format(x);
}

/** Valor nominal compacto: 2.500.000 → 2,5 M · 300.000 → 300 mil */
export function vn(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return dash;
  const a = Math.abs(x);
  if (a >= 1e9) return `${NF2.format(x / 1e9)} MM`;
  if (a >= 1e6) return `${(a >= 1e8 ? NF0 : NF2).format(x / 1e6)} M`;
  if (a >= 1e4) return `${NF0.format(x / 1e3)} mil`;
  return NF0.format(x);
}

export function vnFull(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return dash;
  return NF0.format(x);
}

export function date(iso: string | null | undefined): string {
  if (!iso) return dash;
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${y}`;
}

/** dd/mm/aa: para tablas angostas. */
export function dateShort(iso: string | null | undefined): string {
  if (!iso) return dash;
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${y.slice(2)}`;
}

/** Saca el prefijo "Docta: " de los errores del backend (el contexto ya lo dice). */
export function doctaError(msg: string | null | undefined): string {
  return (msg ?? "").replace(/^Docta:\s*/, "");
}

export function time(iso: string | null | undefined): string {
  if (!iso) return dash;
  return new Date(iso).toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export const FAMILY_LABEL: Record<Family, string> = {
  FIXED: "Tasa fija",
  CER: "CER",
  DL: "Dollar linked",
};

export const FAMILY_TITLE: Record<Family, string> = {
  FIXED: "TASA FIJA",
  CER: "CER",
  DL: "DÓLAR LINKED",
};

export const METRIC_LABEL: Record<MetricKey, string> = {
  tna: "TNA",
  tir: "TIR",
  tem: "TEM",
  tir_real: "TIR real",
  tir_usd: "TIR USD",
  tna_proy_ars: "TNA proy.",
  tir_proy_ars: "TIR proy.",
};

export const METRIC_HELP: Record<MetricKey, string> = {
  tna: "Tasa nominal anual. Cero cupón: ((VF/P) − 1) × 365/días. Con cupones: TNA equivalente capitalizable a la frecuencia de cupón.",
  tir: "Tasa interna de retorno efectiva anual (XIRR, ACT/365) con flujos completos.",
  tem: "Tasa efectiva mensual equivalente (30 días).",
  tir_real: "TIR real: flujos en unidades CER contra el precio deflactado por el coeficiente CER a la liquidación.",
  tir_usd: "TIR en dólares: flujos en USD contra el precio convertido al tipo de cambio de referencia (A3500).",
  tna_proy_ars: "TNA en pesos con flujos proyectados según la inflación (CER) o devaluación (DL) supuestas.",
  tir_proy_ars: "TIR en pesos con flujos proyectados según la inflación (CER) o devaluación (DL) supuestas.",
};

/** Escala de días para la columna de plazo. */
export function days(x: number | null | undefined): string {
  if (x == null) return dash;
  return NF0.format(x);
}
