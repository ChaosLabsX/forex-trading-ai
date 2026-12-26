import { useMemo } from "react";
import type { Trade } from "../types";
import { fmtDateTime, fmtMoney, fmtPrice } from "../lib/format";
import { MIN_FOR_AVERAGE, bySymbol, rOf as rMultiple } from "../lib/risk";
import { useShowMore } from "../lib/useShowMore";

const INITIAL_ROWS = 10;
const STEP_ROWS = 25;

function tone(value: number | null): string {
  if (value === null) return "";
  return value > 0 ? "pnl-pos" : value < 0 ? "pnl-neg" : "";
}

/** Every closed position in the selected period, one row each.
 *
 * The summary above answers "how did the account do". This answers "which
 * trades did that", which is the only view that shows a total being carried by
 * one outlier - a thing this lab's own research log keeps finding.
 *
 * Deliberately NOT an exit-type column, tempting as it is: the engine records
 * entry but never the exit PRICE, so "stop" vs "target" could only be guessed
 * from the result. R already says it plainly - about -1.00R is a stop-out -
 * without inventing a label the data cannot support. */
export function PositionLog({ trades }: { trades: Trade[] }) {
  const { visible, shown, total, hasMore, showMore } = useShowMore(
    trades,
    INITIAL_ROWS,
    STEP_ROWS
  );
  const symbols = useMemo(() => bySymbol(trades), [trades]);

  if (total === 0) return null;

  return (
    <div className="pnl-log">
      <div className="pnl-log-head">
        <h3 className="pnl-log-title">Positions</h3>
        <span className="pnl-log-count">
          {shown} of {total}
        </span>
      </div>

      <div className="table-scroll">
        <table className="rtable">
          <thead>
            <tr>
              <th>Closed</th>
              <th>Symbol</th>
              <th>Side</th>
              <th>Lots</th>
              <th>Entry</th>
              <th>R</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((t) => {
              const pnl = t.realized_pnl;
              const r = rMultiple(t);
              return (
                <tr key={t.id}>
                  <td className="cell-time" data-label="Closed">
                    {t.closed_at ? fmtDateTime(t.closed_at) : "—"}
                  </td>
                  <td className="cell-sym" data-label="Symbol">
                    {t.symbol}
                  </td>
                  <td data-label="Side">
                    <span
                      className={`badge ${t.direction === "LONG" ? "badge-long" : "badge-short"}`}
                    >
                      {t.direction === "LONG" ? "▲ LONG" : "▼ SHORT"}
                    </span>
                  </td>
                  <td className="cell-num" data-label="Lots">
                    {t.lot_size}
                  </td>
                  <td className="cell-num" data-label="Entry">
                    {fmtPrice(t.entry_price)}
                  </td>
                  <td className={`cell-num ${tone(r)}`} data-label="R">
                    {r !== null ? `${r >= 0 ? "+" : ""}${r.toFixed(2)}R` : "—"}
                  </td>
                  <td className={`cell-num ${tone(pnl)}`} data-label="Result">
                    <strong>{pnl !== null ? fmtMoney(pnl) : "unknown"}</strong>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {hasMore && (
        <button className="btn btn-ghost btn-showmore" onClick={showMore}>
          Show more ({total - shown} more)
        </button>
      )}

      {symbols.length > 1 && (
        <>
          <div className="pnl-log-head pnl-log-head-sub">
            <h3 className="pnl-log-title">By symbol</h3>
            <span className="pnl-log-count">in name order, not by result</span>
          </div>
          <div className="table-scroll">
            <table className="rtable">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th>Trades</th>
                  <th>Risked</th>
                  <th>Net</th>
                  <th>Average R</th>
                  <th>95% range</th>
                </tr>
              </thead>
              <tbody>
                {symbols.map((s) => (
                  <tr key={s.symbol}>
                    <td className="cell-sym" data-label="Symbol">
                      {s.symbol}
                    </td>
                    <td className="cell-num" data-label="Trades">
                      {s.n}
                    </td>
                    <td className="cell-num" data-label="Risked">
                      ${s.risked.toFixed(2)}
                    </td>
                    <td className={`cell-num ${tone(s.net)}`} data-label="Net">
                      {fmtMoney(s.net)}
                    </td>
                    <td className="cell-num" data-label="Average R">
                      {s.meanR !== null ? `${s.meanR >= 0 ? "+" : ""}${s.meanR.toFixed(2)}R` : "—"}
                    </td>
                    <td className="cell-num" data-label="95% range">
                      {s.low !== null && s.high !== null ? `${s.low.toFixed(2)} to ${s.high.toFixed(2)}` : "too few to tell"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="pnl-note">
            Under {MIN_FOR_AVERAGE} trades a pair&apos;s result is chance: about half of all pairs show a
            profit after two to five trades of a strategy that loses. It is no reason to raise or
            lower a pair&apos;s risk.
          </p>
        </>
      )}
    </div>
  );
}
