import * as f from "../lib/format";
import type { Family } from "../lib/types";

export interface FilterState {
  family: Family | "ALL";
  from: string; // ISO yyyy-mm-dd o ""
  to: string;
  search: string;
}

export const EMPTY_FILTERS: FilterState = { family: "ALL", from: "", to: "", search: "" };

const OPTIONS: (Family | "ALL")[] = ["ALL", "FIXED", "CER", "DL"];

export function Filters({ value, onChange }: { value: FilterState; onChange: (v: FilterState) => void }) {
  const set = <K extends keyof FilterState>(k: K, v: FilterState[K]) => onChange({ ...value, [k]: v });
  const active = value.family !== "ALL" || value.from || value.to || value.search;
  return (
    <div className="toolbar" role="search" aria-label="Filtros">
      <div className="field">
        <span className="field__label">Familia</span>
        <div className="segmented" role="group" aria-label="Familia">
          {OPTIONS.map((o) => (
            <button key={o} type="button" aria-pressed={value.family === o} onClick={() => set("family", o)}>
              {o === "ALL" ? "Todas" : f.FAMILY_LABEL[o]}
            </button>
          ))}
        </div>
      </div>
      <div className="field">
        <span className="field__label">Vencimiento</span>
        <div className="field__row">
          <label className="sr-only" htmlFor="f-from">
            Desde
          </label>
          <input id="f-from" className="input" type="date" value={value.from} onChange={(e) => set("from", e.target.value)} />
          <span className="unit">a</span>
          <label className="sr-only" htmlFor="f-to">
            Hasta
          </label>
          <input id="f-to" className="input" type="date" value={value.to} onChange={(e) => set("to", e.target.value)} />
        </div>
      </div>
      <div className="field">
        <label className="field__label" htmlFor="f-search">
          Ticker
        </label>
        <input
          id="f-search"
          className="input"
          placeholder="Buscar"
          value={value.search}
          onChange={(e) => set("search", e.target.value)}
        />
      </div>
      {active && (
        <button className="link-btn" type="button" onClick={() => onChange(EMPTY_FILTERS)}>
          Quitar filtros
        </button>
      )}
    </div>
  );
}
