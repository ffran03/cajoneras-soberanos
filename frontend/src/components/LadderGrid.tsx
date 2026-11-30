import * as f from "../lib/format";
import type { Row } from "../lib/types";
import { OrderBookLadder } from "./OrderBookLadder";

interface Props {
  rows: Row[];
  target: number;
  onSelect: (t: string) => void;
}

export function LadderGrid({ rows, target, onSelect }: Props) {
  if (!rows.length) {
    return (
      <div className="panel empty-state" style={{ marginTop: 16 }}>
        <strong>No hay instrumentos para estos filtros</strong>
        Ampliá el rango de vencimientos o elegí otra familia.
      </div>
    );
  }
  return (
    <div className="ladder-grid">
      {rows.map((r) => {
        const metric = r.primary_key ? f.METRIC_LABEL[r.primary_key] : "";
        return (
          <div
            key={r.ticker}
            className="panel ladder-card"
            role="button"
            tabIndex={0}
            onClick={() => onSelect(r.ticker)}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(r.ticker)}
            aria-label={`Abrir detalle de ${r.ticker}`}
          >
            <div className="ladder-card__head">
              <span>
                <span className="ticker">{r.ticker}</span>
                <span className="tag">{f.FAMILY_LABEL[r.family]}</span>
                {!r.verified && (
                  <span className="tag tag--flag" title={r.notes || "Términos estimados"} aria-label="Términos sin verificar">
                    !
                  </span>
                )}
              </span>
              <span className="ladder-card__yield num">
                {metric} <strong>{f.pct(r.bid?.primary)}</strong> / <strong>{f.pct(r.ask?.primary)}</strong>
              </span>
            </div>
            <OrderBookLadder row={r} target={target} compact />
          </div>
        );
      })}
    </div>
  );
}
