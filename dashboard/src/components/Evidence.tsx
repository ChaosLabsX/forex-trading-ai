import type { StrategyAccount, StrategyEvaluation } from "../types";
import { BACKTESTS } from "../lib/backtests";
import { fmtStrategyName } from "../lib/format";
import { readTogether, type Estimate } from "../lib/risk";
import { latestEvaluation } from "../lib/useStrategyLab";

type Row = { label: string; note: string; estimate: Estimate | null };

function fromEvaluation(e: StrategyEvaluation | null): Estimate | null {
  if (!e || e.expectancy_r === null) return null;
  return { n: e.trades_count, mean: e.expectancy_r, low: e.ci_low, high: e.ci_high };
}

const signed = (v: number) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(3)}`;

/** Live, demo and backtest for whatever trades real money, on ONE scale. The
 * live page used to show a single estimate: the demo's, unlabelled, which was
 * the only positive one of the three. */
export function Evidence({
  links, evaluations, liveKey, labKey,
}: { links: StrategyAccount[]; evaluations: StrategyEvaluation[]; liveKey: string; labKey: string | null }) {
  const names = links.filter((l) => l.account_key === liveKey && l.enabled).map((l) => l.strategy_name);
  if (names.length === 0) return null;

  return (
    <section className="section" aria-label="Evidence">
      <div className="section-head">
        <h2 className="section-title">Does it work?</h2>
        <span className="section-meta">average result per trade, as a multiple of its risk</span>
      </div>
      {names.map((name) => {
        const backtest = BACKTESTS[name] ?? null;
        const rows: Row[] = [
          { label: "Live", note: "real money", estimate: fromEvaluation(latestEvaluation(evaluations, name, liveKey)) },
          { label: "Demo lab", note: "same signals", estimate: labKey ? fromEvaluation(latestEvaluation(evaluations, name, labKey)) : null },
          { label: "Backtest", note: backtest?.period ?? "none on record", estimate: backtest },
        ];
        const bound = 1.1 * Math.max(0.1, ...rows.flatMap(({ estimate: e }) => (e ? [e.mean, e.low ?? 0, e.high ?? 0] : [])).map(Math.abs));
        const x = (v: number) => ((v + bound) / (2 * bound)) * 100;
        return (
          <div className="card" key={name}>
            <h3 className="evidence-name">{fmtStrategyName(name)}</h3>
            {rows.map(({ label, note, estimate: e }) => {
              const tone = !e || e.low === null || e.high === null ? "none" : e.low > 0 ? "pos" : e.high < 0 ? "neg" : "mid";
              return (
                <div className="evidence-row" key={label}>
                  <div className="evidence-label">
                    <strong>{label}</strong>
                    <span>{e ? `${e.n.toLocaleString("en-US")} trades · ${note}` : note}</span>
                  </div>
                  <div
                    className="evidence-track"
                    role="img"
                    aria-label={e && e.low !== null && e.high !== null
                      ? `${label}: ${signed(e.mean)}R, 95% range ${signed(e.low)} to ${signed(e.high)}`
                      : `${label}: no range yet`}
                  >
                    <span className="evidence-zero" style={{ left: "50%" }} />
                    {e && e.low !== null && e.high !== null && (
                      <span className={`evidence-bar ${tone}`} style={{ left: `${x(e.low)}%`, width: `${x(e.high) - x(e.low)}%` }} />
                    )}
                    {e && <span className="evidence-mean" style={{ left: `${x(e.mean)}%` }} />}
                  </div>
                  <div className="evidence-value">
                    <strong>{e ? `${signed(e.mean)}R` : "—"}</strong>
                    <span>{e && e.low !== null && e.high !== null ? `${signed(e.low)} to ${signed(e.high)}` : ""}</span>
                  </div>
                </div>
              );
            })}
            <p className="evidence-read">{readTogether(rows[0].estimate, rows[2].estimate)}</p>
          </div>
        );
      })}
    </section>
  );
}
