import { useEffect, useRef, useState } from "react";

/** Interpreta números escritos en formato argentino ("1.000.000", "0,5") o con punto decimal. */
export function parseNumber(raw: string): number | null {
  let s = raw.trim().replace(/\s/g, "").replace(/%$/, "");
  if (!s) return null;
  if (s.includes(",")) s = s.replace(/\./g, "").replace(",", ".");
  else if ((s.match(/\./g) ?? []).length > 1) s = s.replace(/\./g, "");
  // "1.500" se lee como mil quinientos (separador de miles es-AR); "0.5" como decimal.
  else if (/^[-+]?\d{1,3}\.\d{3}$/.test(s)) s = s.replace(".", "");
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

interface Props {
  id: string;
  value: number | null;
  onChange: (v: number | null) => void;
  format: (v: number) => string;
  min?: number;
  max?: number;
  allowEmpty?: boolean;
  placeholder?: string;
  className?: string;
  describedBy?: string;
  /** Aplica el valor mientras se escribe (con una pausa corta), sin esperar Enter ni salir del campo. */
  live?: boolean;
}

const LIVE_DELAY_MS = 400;

/** Campo numérico: se edita como texto y se confirma con Enter o al salir del campo
 * (o mientras se escribe, con `live`). */
export function NumberInput(p: Props) {
  const [text, setText] = useState(p.value == null ? "" : p.format(p.value));
  const [invalid, setInvalid] = useState(false);
  const focused = useRef(false);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    if (!focused.current) setText(p.value == null ? "" : p.format(p.value));
  }, [p.value, p.format]);

  useEffect(() => () => clearTimer(), []);

  function clearTimer() {
    if (timer.current != null) window.clearTimeout(timer.current);
    timer.current = null;
  }

  const inRange = (n: number) => (p.min == null || n >= p.min) && (p.max == null || n <= p.max);

  function scheduleLive(raw: string) {
    if (!p.live) return;
    clearTimer();
    timer.current = window.setTimeout(() => {
      timer.current = null;
      const n = parseNumber(raw);
      if (n == null || !inRange(n)) return; // valor a medio escribir: se valida al confirmar
      setInvalid(false);
      if (n !== p.value) p.onChange(n);
    }, LIVE_DELAY_MS);
  }

  function commit() {
    clearTimer();
    const n = parseNumber(text);
    if (n == null) {
      if (p.allowEmpty) {
        setInvalid(false);
        p.onChange(null);
        return;
      }
      setInvalid(true);
      return;
    }
    if (!inRange(n)) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    p.onChange(n);
    setText(p.format(n));
  }

  return (
    <input
      id={p.id}
      className={`input ${p.className ?? ""} ${invalid ? "input--invalid" : ""}`}
      inputMode="decimal"
      value={text}
      placeholder={p.placeholder}
      aria-invalid={invalid}
      aria-describedby={p.describedBy}
      onFocus={() => (focused.current = true)}
      onBlur={() => {
        focused.current = false;
        commit();
      }}
      onChange={(e) => {
        setText(e.target.value);
        scheduleLive(e.target.value);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
        if (e.key === "Escape") {
          clearTimer();
          setText(p.value == null ? "" : p.format(p.value));
        }
      }}
    />
  );
}
