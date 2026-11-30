import { useCallback, useEffect, useRef, useState } from "react";
import { fetchSnapshot } from "../lib/api";
import type { Params, Snapshot } from "../lib/types";

export interface SnapshotState {
  data: Snapshot | null;
  error: string | null;
  lastOk: number | null;
  loading: boolean;
  /** Datos viejos: el backend no actualiza la fuente, o el navegador no recibe respuestas. */
  stale: boolean;
  staleReason: string | null;
  refetch: () => void;
}

/**
 * Consulta /api/snapshot cada `intervalMs` y cuando cambian los parámetros (con 250 ms de
 * espera para no disparar un pedido por tecla). Conserva el último dato bueno ante errores.
 */
export function useSnapshot(params: Params, intervalMs: number): SnapshotState {
  const [data, setData] = useState<Snapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastOk, setLastOk] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [nonce, setNonce] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  const run = useCallback(async (p: Params) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    try {
      const snap = await fetchSnapshot(p, ctrl.signal);
      if (ctrl.signal.aborted) return;
      setData(snap);
      setError(null);
      setLastOk(Date.now());
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      setError((err as Error).message || "Error desconocido");
    } finally {
      if (abortRef.current === ctrl) setLoading(false);
    }
  }, []);

  // Cambio de parámetros: espera corta y consulta.
  useEffect(() => {
    const t = window.setTimeout(() => run(params), 250);
    return () => window.clearTimeout(t);
  }, [params, run, nonce]);

  // Refresco periódico.
  useEffect(() => {
    const id = window.setInterval(() => run(params), Math.max(1000, intervalMs));
    return () => window.clearInterval(id);
  }, [params, intervalMs, run]);

  // Reloj para evaluar la antigüedad del dato.
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => () => abortRef.current?.abort(), []);

  const staleAfter = Math.max(3 * intervalMs, (data?.feed.stale_after_seconds ?? 30) * 1000);
  let staleReason: string | null = null;
  if (!data) staleReason = error ? `Sin datos: ${error}` : null;
  else if (error) staleReason = `Sin respuesta del servidor: ${error}`;
  else if (lastOk && now - lastOk > staleAfter) staleReason = "El navegador no recibe datos nuevos";
  else if (data.feed.stale)
    staleReason = data.feed.error ? `La fuente no responde: ${data.feed.error}` : "La fuente no actualiza";

  return {
    data,
    error,
    lastOk,
    loading,
    stale: staleReason != null,
    staleReason,
    refetch: () => setNonce((n) => n + 1),
  };
}
