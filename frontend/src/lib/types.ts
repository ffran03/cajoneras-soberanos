export type Family = "FIXED" | "CER" | "DL";
export type Side = "bid" | "ask" | "mid";
export type MetricKey = "tna" | "tir" | "tem" | "tir_real" | "tir_usd" | "tna_proy_ars" | "tir_proy_ars";

export interface Fill {
  filled: number;
  target: number;
  levels: number;
  complete: boolean;
}

export interface Point {
  price: number;
  clean?: number;
  accrued?: number;
  dirty?: number;
  primary?: number | null;
  secondary?: number | null;
  metrics?: Partial<Record<MetricKey, number | null>>;
  duration?: number | null;
  size?: number;
  fill?: Fill;
  error?: string;
}

export interface Adjusted extends Point {
  side: Side;
  requested_side: Side;
  pct: number;
  base_price: number;
  base_primary: number | null;
  delta_bps: number | null;
}

export interface Detail {
  settle: string;
  accrued: number;
  residual: number;
  technical_value: number;
  parity: number | null;
  duration: number | null;
  cer_coef: number | null;
  cer_ref_date: string | null;
  cer_projected: boolean;
  fx_ref: number | null;
  notes: string[];
}

export interface Row {
  ticker: string;
  family: Family;
  kind: string;
  name: string;
  maturity: string;
  settlement_days: number;
  settle: string;
  days: number;
  verified: boolean;
  terms_source: string;
  notes: string;
  zero_coupon: boolean;
  price_quote_per: number;
  primary_key: MetricKey | null;
  secondary_key: MetricKey | null;
  book: { bids: [number, number][]; asks: [number, number][]; last: [number, number] | null; crossed: boolean } | null;
  totals: { bid: number; ask: number; total: number };
  bid: Point | null;
  ask: Point | null;
  mid: Point | null;
  buy: Point | null;
  sell: Point | null;
  spread_bps: number | null;
  adjusted: Adjusted | null;
  detail: Detail | null;
  /** Precio incoherente con el valor técnico (unidad de cotización o términos). */
  warning: string | null;
  updated_at: string | null;
  stale: boolean;
  feed_error: string | null;
}

export interface CurveFit {
  a: number;
  b: number;
  sigma: number;
  n: number;
  x_min: number;
  x_max: number;
}

export interface Reference {
  source: string;
  fetched_at: string | null;
  error: string | null;
  cer: {
    today: number;
    today_date: string;
    last_published_date: string;
    last_published_value: number;
    implied_monthly: number | null;
  };
  a3500: { value: number; date: string };
  /** TC de los dollar linked: el de la calculadora de Docta, o el A3500 si Docta no respondió. */
  tc_dl: {
    value: number;
    date: string;
    source: string;
    configured: string;
    fetched_at: string | null;
    error: string | null;
  };
}

export interface Snapshot {
  as_of: string;
  trade_date: string;
  disclaimer: string;
  feed: {
    source: string;
    label: string;
    simulated: boolean;
    last_success: string | null;
    last_attempt: string | null;
    error: string | null;
    consecutive_failures: number;
    stale: boolean;
    /** null = solo manual (botón "Actualizar puntas"). */
    refresh_seconds: number | null;
    stale_after_seconds: number;
    manual: boolean;
    /** false fuera del horario de mercado (la fuente real no se consulta). */
    market_open: boolean;
    usage: { provider: string; month: string; calls: number; free_calls_month: number } | null;
  };
  params: {
    target_nominal: number;
    adj_pct: number;
    adj_side: Side;
    cer_monthly_inflation: number;
    dl_monthly_devaluation: number;
    tc: number | null;
    tc_date: string | null;
    tc_overridden: boolean;
    /** "Docta", "manual" o "A3500 …". */
    tc_source: string | null;
  };
  instruments: Row[];
  curves: Record<Family, Partial<Record<MetricKey, CurveFit | null>>>;
  reference: Reference;
}

export interface AppConfig {
  disclaimer: string;
  refresh_seconds: number;
  stale_after_seconds: number;
  book_depth: number;
  defaults: { target_nominal: number; adj_pct: number; adj_side: Side; cer_infl: number; dl_dev: number };
  source: { name: string; label: string; simulated: boolean };
  docta_configured: boolean;
  docta: {
    fx_source: string;
    catalog: {
      synced_at: string | null;
      instruments: number;
      unverified: number;
      errors: Record<string, string>;
      last_error: string | null;
    } | null;
    catalog_error: string | null;
  } | null;
  instrument_count: number;
  reference: Reference;
}

/** Parámetros que el usuario controla (porcentajes en %, no en decimales). */
export interface Params {
  target_nominal: number;
  adj_pct: number;
  adj_side: Side;
  cer_infl: number;
  dl_dev: number;
  tc: number | null;
}

export interface Flow {
  date: string;
  interest: number;
  amortization: number;
  total: number;
  residual_before: number;
  future: boolean;
}

export interface InstrumentTerms {
  ticker: string;
  family: Family;
  kind: string;
  name: string;
  issue_date: string;
  maturity: string;
  face_value: number;
  day_count: string;
  settlement_days: number;
  coupon_rate: number;
  coupon_frequency: number;
  redemption: number | null;
  cer_base: number | null;
  price_quote_per: number;
  zero_coupon: boolean;
  verified: boolean;
  source: string;
  notes: string;
  settle?: string;
  flows?: Flow[];
}
