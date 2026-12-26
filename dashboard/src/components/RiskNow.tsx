import type { Trade } from "../types";
import { fmtMoney } from "../lib/format";
import { currencyRisk, openRisk, sample, stakes, today } from "../lib/risk";

const DAYS_30 = 30 * 86_400_000;
const usd = (value: number) => `$${value.toFixed(2)}`;

/** What the live account can lose from here, before anything about what it has
 * made. Until 2026-12-26 this page said "Open trades 2 - USDCHF, CHFJPY" while
 * $74 rode on one currency, and nowhere showed that stakes ran from $5 to $57. */
export function RiskNow({ open, closed, loading }: { open: Trade[]; closed: Trade[]; loading: boolean }) {
  const risk = openRisk(open);
  const top = currencyRisk(open)[0];
  const now = new Date();
  const day = today(closed, now);
  const stake = stakes([...open, ...closed], new Date(now.getTime() - DAYS_30));
  const all = sample(closed);
  const wait = loading && closed.length === 0;

  return (
    <section className="section" aria-label="Risk now">
      <div className="section-head">
        <h2 className="section-title">Risk now</h2>
        <span className="section-meta">what the account can lose from here</span>
      </div>
      <div className="tiles tiles-wrap">
        <div className="tile">
          <div className="tile-label">At risk now</div>
          <div className="tile-value">{risk.unknown ? "Unknown" : usd(risk.total)}</div>
          <div className="tile-sub">
            {open.length === 0
              ? "Nothing open"
              : risk.unknown
                ? `${risk.unknown} open trade${risk.unknown === 1 ? " has" : "s have"} no stop on record`
                : <>{open.length} open · biggest currency bet{" "}
                    <span className="nowrap">{top ? `${top.currency} ${fmtMoney(top.amount)}` : "none"}</span></>}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Today (UTC)</div>
          <div className={`tile-value ${day.net < 0 ? "pnl-neg" : day.net > 0 ? "pnl-pos" : ""}`}>
            {wait ? "—" : fmtMoney(day.net)}
          </div>
          <div className="tile-sub">
            {day.trades === 0
              ? "No trades closed today"
              : `${day.trades} closed · ${day.lossesInARow} loss${day.lossesInARow === 1 ? "" : "es"} in a row`}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Stake per trade, 30 days</div>
          <div className="tile-value">{stake ? `${usd(stake.min)} – ${usd(stake.max)}` : "—"}</div>
          <div className="tile-sub">
            {stake
              ? `Typical ${usd(stake.typical)}` +
                (stake.max >= 2 * stake.typical ? ` · the largest is ${(stake.max / stake.typical).toFixed(0)}x that` : "")
              : "No trades in 30 days"}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Since go-live</div>
          <div className={`tile-value ${all.net < 0 ? "pnl-neg" : all.net > 0 ? "pnl-pos" : ""}`}>
            {wait ? "—" : fmtMoney(all.net)}
          </div>
          <div className="tile-sub">
            {all.n} trades{all.meanR !== null ? ` · ${all.meanR >= 0 ? "+" : "−"}${Math.abs(all.meanR).toFixed(3)}R each` : ""}
          </div>
        </div>
      </div>
    </section>
  );
}
