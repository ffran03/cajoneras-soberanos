import { useEffect, useRef, useState } from "react";
import { fetchInstrument, validateWithDocta } from "../lib/api";
import * as f from "../lib/format";
import type { InstrumentTerms, MetricKey, Point, Row } from "../lib/types";
import { OrderBookLadder } from "./OrderBookLadder";

interface Props {
  row: Row;
  target: number;
  doctaEnabled: boolean;
  onClose: () => void;
}

const KEYS_BY_FAMILY: Record<Row["family"], MetricKey[]> = {
  FIXED: ["tna", "tir", "tem"],
  CER: ["tir_real", "tna_proy_ars", "tir_proy_ars"],
  DL: ["tir_usd", "tna_proy_ars", "tir_proy_ars"],
};

export function DetailDrawer({ row, target, doctaEnabled, onClose }: Props) {
  const [terms, setTerms] = useState<InstrumentTerms | null>(null);
  const [termsError, setTermsError] = useState<string | null>(null);
  const [validation, setValidation] = useState<{ loading: boolean; data?: Record<string, unknown>; error?: string }>({
    loading: false,
  });
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    setTerms(null);
    setTermsError(null);
    setValidation({ loading: false });
    fetchInstrument(row.ticker, ctrl.signal)
      .then(setTerms)
      .catch((e) => e.name !== "AbortError" && setTermsError(e.message));
    return () => ctrl.abort();
  }, [row.ticker]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const keys = KEYS_BY_FAMILY[row.family];
  const d = row.detail;
  const points: [string, Point | null][] = [
    ["Compra", row.bid],
    ["Venta", row.ask],
    ["Punto medio", row.mid],
    [`Vender ${f.vn(target)}`, row.sell],
    [`Comprar ${f.vn(target)}`, row.buy],
    ["Ajustado", row.adjusted],
  ];

  async function runValidation() {
    setValidation({ loading: true });
    try {
      setValidation({ loading: false, data: await validateWithDocta(row.ticker, "mid") });
    } catch (e) {
      setValidation({ loading: false, error: (e as Error).message });
    }
  }

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
        <div className="drawer__head">
          <div style={{ flex: 1 }}>
            <h2 id="drawer-title">{row.ticker}</h2>
            <p>
              {row.name} · {f.FAMILY_LABEL[row.family]} · vence {f.date(row.maturity)}
            </p>
          </div>
          <button ref={closeRef} className="btn" onClick={onClose}>
            Cerrar
          </button>
        </div>
        <div className="drawer__body">
          {!row.verified && (
            <div className="note note--warn">
              <strong>Términos sin verificar.</strong> {row.notes || "Contrastar con el prospecto."} Los
              rendimientos dependen de estos términos; sincronizá los flujos con Docta o corregí{" "}
              <code>instruments.json</code>.
            </div>
          )}

          {row.warning && (
            <div className="note note--warn">
              <strong>Revisar precio.</strong> {row.warning}
            </div>
          )}
          {!row.book && row.feed_error && (
            <div className="note note--warn">
              <strong>Sin puntas.</strong> {row.feed_error}
            </div>
          )}

          <div>
            <h3>Cajonera</h3>
            <OrderBookLadder row={row} target={target} depth={10} />
          </div>

          <div>
            <h3>Rendimientos</h3>
            <div className="table-wrap">
              <table className="table mini-table">
                <thead>
                  <tr>
                    <th className="left">Precio</th>
                    <th>Limpio</th>
                    {keys.map((k) => (
                      <th key={k} title={f.METRIC_HELP[k]}>
                        {f.METRIC_LABEL[k]}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {points.map(([label, p]) => (
                    <tr key={label} style={{ cursor: "default" }}>
                      <td className="left">{label}</td>
                      <td className="strong">{f.price(p?.price)}</td>
                      {keys.map((k) => (
                        <td key={k}>{f.pct(p?.metrics?.[k])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {row.adjusted && (
              <p className="field__hint" style={{ marginTop: 6 }}>
                Ajuste {row.adjusted.pct > 0 ? "+" : ""}
                {f.num(row.adjusted.pct, 2)}% sobre {row.adjusted.side === "bid" ? "compra" : row.adjusted.side === "ask" ? "venta" : "punto medio"}{" "}
                ({f.price(row.adjusted.base_price)}): {f.bps(row.adjusted.delta_bps, true)} contra el rendimiento sin
                ajuste.
                {row.adjusted.side !== row.adjusted.requested_side && " Se usó otra punta porque falta la pedida."}
              </p>
            )}
          </div>

          {d && (
            <div>
              <h3>Liquidación y valor técnico (punto medio)</h3>
              <dl className="kv">
                <div>
                  <dt>Liquidación</dt>
                  <dd>
                    {f.date(d.settle)} (T+{row.settlement_days})
                  </dd>
                </div>
                <div>
                  <dt>Días al vencimiento</dt>
                  <dd>{f.days(row.days)}</dd>
                </div>
                <div>
                  <dt>Intereses corridos</dt>
                  <dd>{f.num(d.accrued, 4)}</dd>
                </div>
                <div>
                  <dt>Precio sucio</dt>
                  <dd>{f.price(row.mid?.dirty)}</dd>
                </div>
                <div>
                  <dt>Valor residual</dt>
                  <dd>{f.num(d.residual, 2)}%</dd>
                </div>
                <div>
                  <dt>Valor técnico</dt>
                  <dd>{f.price(d.technical_value)}</dd>
                </div>
                <div>
                  <dt>Paridad</dt>
                  <dd>{f.pct(d.parity)}</dd>
                </div>
                <div>
                  <dt>Duration</dt>
                  <dd>{d.duration != null ? `${f.num(d.duration, 2)} años` : f.dash}</dd>
                </div>
                {d.cer_coef != null && (
                  <div>
                    <dt>Coeficiente CER</dt>
                    <dd title={`CER del ${f.date(d.cer_ref_date)} / CER base`}>
                      {f.num(d.cer_coef, 4)}
                      {d.cer_projected ? " (proy.)" : ""}
                    </dd>
                  </div>
                )}
                {d.fx_ref != null && (
                  <div>
                    <dt>TC de referencia</dt>
                    <dd>{f.num(d.fx_ref, 2)}</dd>
                  </div>
                )}
              </dl>
              <p className="field__hint" style={{ marginTop: 6 }}>
                Precios por {f.num(row.price_quote_per, 0)} VN. Corridos, sucio y valor técnico en pesos por 100 VN.
              </p>
            </div>
          )}

          <div>
            <h3>Términos y flujos</h3>
            {termsError && <div className="note note--warn">No se pudieron cargar los términos: {termsError}</div>}
            {terms && (
              <>
                <dl className="kv">
                  <div>
                    <dt>Emisión</dt>
                    <dd>{f.date(terms.issue_date)}</dd>
                  </div>
                  <div>
                    <dt>Convención</dt>
                    <dd>{terms.day_count}</dd>
                  </div>
                  <div>
                    <dt>Cupón</dt>
                    <dd>
                      {terms.coupon_rate
                        ? `${f.pct(terms.coupon_rate)} · ${terms.coupon_frequency} por año`
                        : terms.zero_coupon
                          ? "Cero cupón"
                          : "Según flujos"}
                    </dd>
                  </div>
                  <div>
                    <dt>{terms.family === "CER" ? "CER base" : "Valor final"}</dt>
                    <dd>
                      {terms.family === "CER"
                        ? f.num(terms.cer_base, 4)
                        : terms.redemption
                          ? f.num(terms.redemption, 3)
                          : f.num(terms.face_value, 0)}
                    </dd>
                  </div>
                  <div>
                    <dt>Fuente de términos</dt>
                    <dd>{terms.source || f.dash}</dd>
                  </div>
                  <div>
                    <dt>Unidad de flujos</dt>
                    <dd>{terms.family === "FIXED" ? "Pesos" : terms.family === "CER" ? "Unidades CER" : "USD"}</dd>
                  </div>
                </dl>
                <div className="table-wrap" style={{ marginTop: 10, maxHeight: 260 }}>
                  <table className="table mini-table">
                    <thead>
                      <tr>
                        <th className="left">Fecha</th>
                        <th>Interés</th>
                        <th>Amortización</th>
                        <th>Total</th>
                        <th>Residual</th>
                      </tr>
                    </thead>
                    <tbody>
                      {terms.flows?.map((fl) => (
                        <tr key={fl.date} style={{ cursor: "default", opacity: fl.future ? 1 : 0.45 }}>
                          <td className="left">{f.date(fl.date)}</td>
                          <td>{f.num(fl.interest, 4)}</td>
                          <td>{f.num(fl.amortization, 2)}</td>
                          <td className="strong">{f.num(fl.total, 4)}</td>
                          <td>{f.num(fl.residual_before, 2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="field__hint" style={{ marginTop: 6 }}>
                  Por 100 VN originales. En gris, flujos ya pagados a la fecha de liquidación.
                </p>
              </>
            )}
          </div>

          <div>
            <h3>Validación con Docta</h3>
            {doctaEnabled ? (
              <>
                <button className="btn" onClick={runValidation} disabled={validation.loading}>
                  {validation.loading ? "Consultando…" : "Comparar con la calculadora de Docta"}
                </button>
                {validation.error && <div className="note note--warn" style={{ marginTop: 8 }}>{validation.error}</div>}
                {validation.data && <DoctaCompare data={validation.data} />}
              </>
            ) : (
              <p className="field__hint">
                Configurá DOCTA_CLIENT_ID y DOCTA_CLIENT_SECRET para comparar estos cálculos con la calculadora de
                Docta.
              </p>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}

function DoctaCompare({ data }: { data: Record<string, unknown> }) {
  const ours = data.ours as { dirty: number; accrued: number; metrics: Record<string, number> };
  const theirs = data.docta as Record<string, number | null>;
  const rows: [string, number | null | undefined, number | null | undefined, "pct" | "num"][] = [
    ["Precio sucio", ours.dirty, theirs.dirty_price, "num"],
    ["Intereses corridos", ours.accrued, theirs.accured_interest, "num"],
    ["TIR", ours.metrics.tir ?? ours.metrics.tir_real ?? ours.metrics.tir_usd, theirs.tir, "pct"],
    ["TNA", ours.metrics.tna, theirs.tna, "pct"],
    ["TEM", ours.metrics.tem, theirs.tem, "pct"],
  ];
  return (
    <div className="table-wrap" style={{ marginTop: 10 }}>
      <table className="table mini-table">
        <thead>
          <tr>
            <th className="left">Medida</th>
            <th>Esta app</th>
            <th>Docta</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, a, b, kind]) => (
            <tr key={label} style={{ cursor: "default" }}>
              <td className="left">{label}</td>
              <td>{kind === "pct" ? f.pct(a) : f.num(a, 4)}</td>
              <td>{kind === "pct" ? f.pct(b) : f.num(b, 4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="field__hint" style={{ padding: "6px 12px" }}>
        {String(data.note ?? "")}
      </p>
    </div>
  );
}
