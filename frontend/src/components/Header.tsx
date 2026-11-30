import type { Theme } from "../hooks/useLocalStorage";
import * as f from "../lib/format";
import type { Snapshot } from "../lib/types";
import { Logo } from "./Logo";

interface Props {
  theme: Theme;
  onTheme: (t: Theme) => void;
  snapshot: Snapshot | null;
  stale: boolean;
  staleReason: string | null;
  lastOk: number | null;
  intervalSec: number;
  onInterval: (s: number) => void;
  onRefresh: () => void;
  refreshing: boolean;
  refreshError: string | null;
}

const INTERVALS = [5, 10, 30, 60];

export function Header(p: Props) {
  const feed = p.snapshot?.feed;
  const sourceName = feed ? (feed.simulated ? "SIMULADO" : feed.label) : "Conectando";
  const manual = !!feed?.manual;
  const closed = !!feed && !feed.simulated && feed.market_open === false && !p.stale;
  const stateClass = p.stale ? "status--stale" : manual || closed ? "status--closed" : "status--live";
  const stateText = p.stale
    ? "Datos desactualizados"
    : manual
      ? "Puntas del"
      : closed
        ? "Mercado cerrado · último dato"
        : "Actualizado";
  const usage = feed?.usage;
  const usageText = usage
    ? `${usage.provider}: ${f.num(usage.calls, 0)} de ${f.num(usage.free_calls_month, 0)} llamadas bonificadas en ${usage.month}`
    : "";
  return (
    <header className="app-header">
      <div className="app-header__row">
        <Logo variant={p.theme === "dark" ? "negativo" : "original"} className="app-header__logo" />
        <div className="app-header__title">
          <strong>Cajoneras de soberanos</strong>
          <span>Puntas y rendimientos · tasa fija, CER y dollar linked</span>
        </div>
        <div className="app-header__spacer" />
        <div className="header-actions">
          <span
            className={`status ${stateClass}`}
            role="status"
            title={[p.staleReason ?? feed?.label ?? "", usageText].filter(Boolean).join(" · ")}
          >
            <span className="status__dot" aria-hidden />
            <span className="status__source">{sourceName}</span>
            <span>
              {stateText} · {f.time(feed?.last_success ?? null)}
            </span>
          </span>
          {!manual && (
            <>
              <label className="sr-only" htmlFor="refresh-sel">
                Frecuencia de actualización
              </label>
              <select
                id="refresh-sel"
                className="select-compact"
                value={p.intervalSec}
                onChange={(e) => p.onInterval(Number(e.target.value))}
                title="Frecuencia de actualización de la pantalla"
              >
                {INTERVALS.map((s) => (
                  <option key={s} value={s}>
                    Cada {s} s
                  </option>
                ))}
              </select>
            </>
          )}
          <button
            className="icon-btn icon-btn--primary"
            onClick={p.onRefresh}
            disabled={p.refreshing}
            aria-busy={p.refreshing}
            title={p.refreshError ? `No se pudo actualizar: ${p.refreshError}` : "Pedir puntas a la fuente ahora"}
          >
            {p.refreshing ? "Actualizando…" : "Actualizar puntas"}
          </button>
          <button
            className="icon-btn"
            onClick={() => p.onTheme(p.theme === "dark" ? "light" : "dark")}
            aria-label={p.theme === "dark" ? "Usar modo claro" : "Usar modo oscuro"}
          >
            {p.theme === "dark" ? "Modo claro" : "Modo oscuro"}
          </button>
        </div>
      </div>
    </header>
  );
}

export function Disclaimer({ text }: { text: string }) {
  return (
    <div className="disclaimer" role="note">
      <div className="disclaimer__inner">
        <strong>Aviso</strong>
        <span>{text}</span>
      </div>
    </div>
  );
}
