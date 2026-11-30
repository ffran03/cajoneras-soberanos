import type { AppConfig, InstrumentTerms, Params, Snapshot } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
  }
}

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(url, { signal, headers: { Accept: "application/json" } });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError("No hay conexión con el servidor de la app.");
  }
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* respuesta sin JSON */
    }
    throw new ApiError(detail, resp.status);
  }
  return (await resp.json()) as T;
}

export function fetchConfig(signal?: AbortSignal) {
  return getJson<AppConfig>("/api/config", signal);
}

export function fetchSnapshot(p: Params, signal?: AbortSignal) {
  const q = new URLSearchParams({
    target_nominal: String(p.target_nominal),
    adj_pct: String(p.adj_pct),
    adj_side: p.adj_side,
    cer_infl: String(p.cer_infl),
    dl_dev: String(p.dl_dev),
  });
  if (p.tc) q.set("tc", String(p.tc));
  return getJson<Snapshot>(`/api/snapshot?${q}`, signal);
}

export function fetchInstrument(ticker: string, signal?: AbortSignal) {
  return getJson<InstrumentTerms>(`/api/instruments/${encodeURIComponent(ticker)}`, signal);
}

export function validateWithDocta(ticker: string, side: "bid" | "ask" | "mid") {
  return getJson<Record<string, unknown>>(`/api/validate/${encodeURIComponent(ticker)}?side=${side}`);
}

export interface RefreshResult {
  ok: boolean;
  error: string | null;
  last_success: string | null;
}

/** Pide puntas a la fuente en el momento y espera la respuesta. */
export async function requestRefresh(): Promise<RefreshResult> {
  try {
    const resp = await fetch("/api/refresh", { method: "POST" });
    if (!resp.ok) return { ok: false, error: `HTTP ${resp.status}`, last_success: null };
    return (await resp.json()) as RefreshResult;
  } catch (err) {
    return { ok: false, error: (err as Error).message || "Sin conexión con el servidor", last_success: null };
  }
}
