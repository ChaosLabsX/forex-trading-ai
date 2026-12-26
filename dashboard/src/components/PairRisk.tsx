import type { StrategyAccount } from "../types";
import { fmtAgo, fmtStrategyName } from "../lib/format";
import { pairRisks, type PairRisk as Pair } from "../lib/risk";

const signed = (v: number) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(3)}R`;

function detail(p: Pair): string {
  if (p.record === null) return `${p.symbol}: set by hand`;
  const { trades, wins, average, expected } = p.record;
  if (!trades || average === null || expected === null) return `${p.symbol}: no trades yet, so the smallest risk`;
  return `${p.symbol}: won ${wins} of ${trades}. Lately ${signed(average)} a trade; ${signed(expected)} expected, after allowing for luck`;
}

/** What each pair's next live trade may risk, and the record behind it. The
 * engine works these out (engine/auto_risk.py); this only shows them. In name
 * order like every list of pairs here: best first would read as "these work". */
export function PairRisk({ links, liveKey }: { links: StrategyAccount[]; liveKey: string }) {
  const shown = links
    .filter((l) => l.account_key === liveKey && l.enabled)
    .map((link) => ({ link, ...pairRisks(link) }))
    .filter(({ pairs }) => pairs.length > 0);
  if (shown.length === 0) return null;

  return (
    <section className="section" aria-label="Risk of the next trade, by pair">
      <div className="section-head">
        <h2 className="section-title">Risk of the next trade</h2>
        <span className="section-meta">% of the account, by pair</span>
      </div>
      {shown.map(({ link, pairs, at }) => {
        const own = link.risk_pct;
        const scale = Math.max(own ?? 0, ...pairs.map((p) => p.pct));
        return (
          <div className="card" key={link.strategy_name}>
            <h3 className="evidence-name">
              {fmtStrategyName(link.strategy_name)}
              <span className="pairs-source">{at ? `automatic · last changed ${fmtAgo(at)}` : "set by hand"}</span>
            </h3>
            <ul className="pairs">
              {pairs.map((p) => (
                <li key={p.symbol} title={detail(p)}>
                  <strong>{p.symbol}</strong>
                  <strong>{p.pct.toFixed(2)}%</strong>
                  <span className="pairs-track">
                    <span style={{ width: `${(100 * p.pct) / scale}%` }} />
                  </span>
                  {p.record && (
                    <span className="pairs-record">
                      {p.record.trades
                        ? `won ${Math.round((100 * p.record.wins) / p.record.trades)}% of ${p.record.trades.toLocaleString("en-US")}`
                        : "no trades yet"}
                    </span>
                  )}
                </li>
              ))}
            </ul>
            <p className="evidence-read">
              {at
                ? "Set by each pair's own record: its trades in the 16-year backtest and every real one since, live or demo. " +
                  "A win moves a pair up, a loss moves it down, and a short record counts for little. " +
                  (own !== null ? `More than ${own}% is only for a pair that has proven it makes money, over at least 100 trades. ` : "") +
                  "The steps are small on purpose: over 4,054 past trades, how a pair had been doing did not tell how its next trade would end."
                : own !== null && `Every other pair risks ${own}%.`}
            </p>
          </div>
        );
      })}
    </section>
  );
}
