import { useState } from "react";
import { useLocalStorage } from "../hooks/useLocalStorage";
import * as f from "../lib/format";
import type { Params, Reference, Side } from "../lib/types";
import { NumberInput } from "./NumberInput";

const SIDES: { key: Side; label: string }[] = [
  { key: "bid", label: "Compra" },
  { key: "ask", label: "Venta" },
  { key: "mid", label: "Punto medio" },
];

const fmtVN = (v: number) => f.vnFull(v);
const fmtPct = (v: number) => f.num(v, 2);
const fmtAdj = (v: number) => (v > 0 ? "+" : "") + fmtPct(v);
const fmtTc = (v: number) => f.num(v, 2);

function tcHint(manual: number | null, ref: Reference | null): string {
  const docta = ref?.tc_dl?.configured === "docta";
  if (manual) return `Valor manual · vacío para usar ${docta ? "el de Docta" : "el A3500 del BCRA"}`;
  if (!ref) return "Tipo de cambio de referencia";
  const tc = ref.tc_dl;
  if (tc?.source === "Docta") {
    return `El que usa la calculadora de Docta (${f.date(tc.date)})${tc.error ? " · no se pudo actualizar" : " · se actualiza solo"}`;
  }
  const base = `A3500 BCRA del ${f.date(ref.a3500.date)}`;
  return docta ? `${base} · Docta no respondió${tc?.error ? `: ${f.doctaError(tc.error)}` : ""}` : base;
}

interface Scenario {
  name: string;
  savedAt: string;
  params: Params;
}

interface Props {
  params: Params;
  onChange: (p: Params) => void;
  defaults: Params;
  reference: Reference | null;
}

export function Controls({ params, onChange, defaults, reference }: Props) {
  const set = <K extends keyof Params>(k: K, v: Params[K]) => onChange({ ...params, [k]: v });
  const implied = reference?.cer.implied_monthly;

  return (
    <section className="panel controls" aria-label="Parámetros de cálculo">
      <div className="field">
        <label className="field__label" htmlFor="p-nominal">
          Nominal objetivo
        </label>
        <div className="field__row">
          <NumberInput
            id="p-nominal"
            value={params.target_nominal}
            onChange={(v) => v && set("target_nominal", v)}
            format={fmtVN}
            min={1}
            describedBy="p-nominal-hint"
          />
          <span className="unit">VN</span>
        </div>
        <span className="field__hint" id="p-nominal-hint">
          Volumen en caja: se recorren las puntas hasta este nominal
        </span>
      </div>

      <span className="controls__divider" aria-hidden />

      <div className="field">
        <label className="field__label" htmlFor="p-adj">
          Ajuste de oficón
        </label>
        <div className="field__row">
          <NumberInput
            id="p-adj"
            value={params.adj_pct}
            onChange={(v) => set("adj_pct", v ?? 0)}
            format={fmtAdj}
            min={-50}
            max={50}
            className="input--s"
            live
          />
          <span className="unit">% sobre</span>
          <div className="segmented" role="group" aria-label="Precio de referencia del ajuste">
            {SIDES.map((s) => (
              <button
                key={s.key}
                type="button"
                aria-pressed={params.adj_side === s.key}
                onClick={() => set("adj_side", s.key)}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>
        <span className="field__hint">
          Precio ajustado = referencia × (1 + %). +0,20 sube el precio 0,20%. Se ve en las tablas y en el gráfico (rombo)
        </span>
      </div>

      <span className="controls__divider" aria-hidden />

      <div className="field">
        <label className="field__label" htmlFor="p-infl">
          Inflación mensual (CER)
        </label>
        <div className="field__row">
          <NumberInput
            id="p-infl"
            value={params.cer_infl}
            onChange={(v) => set("cer_infl", v ?? defaults.cer_infl)}
            format={fmtPct}
            min={-20}
            max={100}
            className="input--s"
            live
          />
          <span className="unit">%</span>
        </div>
        <span className="field__hint">
          {implied != null ? `Implícita en el CER publicado: ${f.pct(implied)}` : "Proyecta el CER no publicado"}
        </span>
      </div>

      <div className="field">
        <label className="field__label" htmlFor="p-dev">
          Devaluación mensual (DL)
        </label>
        <div className="field__row">
          <NumberInput
            id="p-dev"
            value={params.dl_dev}
            onChange={(v) => set("dl_dev", v ?? defaults.dl_dev)}
            format={fmtPct}
            min={-20}
            max={100}
            className="input--s"
            live
          />
          <span className="unit">%</span>
        </div>
        <span className="field__hint">Para la TNA proyectada en pesos</span>
      </div>

      <div className="field">
        <label className="field__label" htmlFor="p-tc">
          Tipo de cambio dollar linked
        </label>
        <div className="field__row">
          <NumberInput
            id="p-tc"
            value={params.tc}
            onChange={(v) => set("tc", v)}
            format={fmtTc}
            min={0.0001}
            allowEmpty
            placeholder={reference ? f.num(reference.tc_dl?.value ?? reference.a3500.value, 2) : "TC"}
          />
          <span className="unit">$/USD</span>
        </div>
        <span className="field__hint" title={reference?.tc_dl?.error ?? undefined}>
          {tcHint(params.tc, reference)}
        </span>
      </div>

      <span className="controls__divider" aria-hidden />

      <Scenarios params={params} onLoad={onChange} defaults={defaults} />
    </section>
  );
}

function Scenarios({ params, onLoad, defaults }: { params: Params; onLoad: (p: Params) => void; defaults: Params }) {
  const [list, setList] = useLocalStorage<Scenario[]>("cajoneras.scenarios", []);
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");

  function save() {
    const n = name.trim() || `Escenario ${list.length + 1}`;
    const next = [...list.filter((s) => s.name !== n), { name: n, savedAt: new Date().toISOString(), params }];
    setList(next);
    setSelected(n);
    setName("");
  }

  return (
    <div className="field">
      <span className="field__label">Escenarios guardados</span>
      <div className="scenarios">
        <label className="sr-only" htmlFor="sc-sel">
          Escenario
        </label>
        <select
          id="sc-sel"
          className="input"
          value={selected}
          onChange={(e) => {
            const s = list.find((x) => x.name === e.target.value);
            setSelected(e.target.value);
            if (s) onLoad({ ...defaults, ...s.params });
          }}
        >
          <option value="">{list.length ? "Elegir…" : "Sin escenarios"}</option>
          {list.map((s) => (
            <option key={s.name} value={s.name}>
              {s.name}
            </option>
          ))}
        </select>
        <label className="sr-only" htmlFor="sc-name">
          Nombre del escenario
        </label>
        <input
          id="sc-name"
          className="input"
          placeholder="Nombre"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()}
          maxLength={40}
        />
        <button className="btn btn--primary" type="button" onClick={save}>
          Guardar
        </button>
        <button
          className="btn"
          type="button"
          disabled={!selected}
          onClick={() => {
            setList(list.filter((s) => s.name !== selected));
            setSelected("");
          }}
        >
          Borrar
        </button>
        <button className="btn" type="button" onClick={() => onLoad(defaults)} title="Volver a los valores iniciales">
          Restablecer
        </button>
      </div>
      <span className="field__hint">Se guardan en este navegador</span>
    </div>
  );
}
