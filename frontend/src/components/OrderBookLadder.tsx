import * as f from "../lib/format";
import type { Row } from "../lib/types";

interface Props {
  row: Row;
  target: number;
  depth?: number;
  compact?: boolean;
}

/** Cuánto de cada nivel se consume al recorrer la cajonera hasta `target` VN. */
function consumption(levels: [number, number][], target: number): number[] {
  let remaining = target;
  return levels.map(([, q]) => {
    const take = Math.max(0, Math.min(q, remaining));
    remaining -= take;
    return take;
  });
}

export function OrderBookLadder({ row, target, depth = 5, compact = false }: Props) {
  const book = row.book;
  if (!book) {
    return <div className="ladder__empty">Sin puntas{row.feed_error ? `: ${row.feed_error}` : ""}</div>;
  }
  const bids = book.bids.slice(0, depth);
  const asks = book.asks.slice(0, depth);
  const n = Math.max(bids.length, asks.length, 1);
  const maxQ = Math.max(1, ...bids.map(([, q]) => q), ...asks.map(([, q]) => q));
  const usedBid = consumption(bids, target);
  const usedAsk = consumption(asks, target);
  const metric = row.primary_key ? f.METRIC_LABEL[row.primary_key] : "Rend.";

  return (
    <div className={`ladder ${compact ? "ladder--compact" : ""}`}>
      <div className="ladder__head" aria-hidden>
        <span>Cant. compra</span>
        <span className="ladder__price">Compra</span>
        <span className="ladder__price ladder__price--ask">Venta</span>
        <span>Cant. venta</span>
      </div>
      <table className="sr-only">
        <caption>Cajonera de {row.ticker}</caption>
        <thead>
          <tr>
            <th>Cantidad compra</th>
            <th>Precio compra</th>
            <th>Precio venta</th>
            <th>Cantidad venta</th>
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: n }, (_, i) => (
            <tr key={i}>
              <td>{bids[i] ? f.vnFull(bids[i][1]) : ""}</td>
              <td>{bids[i] ? f.price(bids[i][0]) : ""}</td>
              <td>{asks[i] ? f.price(asks[i][0]) : ""}</td>
              <td>{asks[i] ? f.vnFull(asks[i][1]) : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div aria-hidden>
        {Array.from({ length: n }, (_, i) => {
          const b = bids[i];
          const a = asks[i];
          return (
            <div className="ladder__row" key={i}>
              <div className="ladder__qty ladder__qty--bid">
                {b && (
                  <>
                    <span className="ladder__bar" style={{ width: `${(b[1] / maxQ) * 100}%` }} />
                    <span className="ladder__fill" style={{ width: `${(usedBid[i] / maxQ) * 100}%` }} />
                    <span className="ladder__qty-label">
                      {f.vn(b[1])}
                    </span>
                  </>
                )}
              </div>
              <span className="ladder__price">{b ? f.price(b[0]) : "—"}</span>
              <span className="ladder__price ladder__price--ask">{a ? f.price(a[0]) : "—"}</span>
              <div className="ladder__qty ladder__qty--ask">
                {a && (
                  <>
                    <span className="ladder__bar" style={{ width: `${(a[1] / maxQ) * 100}%` }} />
                    <span className="ladder__fill" style={{ width: `${(usedAsk[i] / maxQ) * 100}%` }} />
                    <span className="ladder__qty-label">
                      {f.vn(a[1])}
                    </span>
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <div className="ladder__foot">
        <span>
          Vender {f.vn(target)}:{" "}
          <strong className="num">{row.sell ? f.price(row.sell.price) : "—"}</strong>
          {row.sell?.primary != null && <> · {metric} {f.pct(row.sell.primary)}</>}
          {row.sell?.fill && !row.sell.fill.complete && (
            <> · parcial {f.num((row.sell.fill.filled / row.sell.fill.target) * 100, 0)}%</>
          )}
        </span>
        <span>
          Comprar {f.vn(target)}:{" "}
          <strong className="num">{row.buy ? f.price(row.buy.price) : "—"}</strong>
          {row.buy?.primary != null && <> · {metric} {f.pct(row.buy.primary)}</>}
          {row.buy?.fill && !row.buy.fill.complete && (
            <> · parcial {f.num((row.buy.fill.filled / row.buy.fill.target) * 100, 0)}%</>
          )}
        </span>
        {!compact && book.last && (
          <span>
            Último: <strong className="num">{f.price(book.last[0])}</strong> ({f.vn(book.last[1])} VN)
          </span>
        )}
      </div>
    </div>
  );
}
