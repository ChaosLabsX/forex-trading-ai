import { useCallback, useState } from "react";
import { supabase } from "./supabase";
import { BACKTESTS } from "./backtests";
import { usePolling } from "./usePolling";
import type { Account, Readiness, Strategy, StrategyAccount, StrategyEvaluation, Trade } from "../types";

// Evaluations change every 30 min and trades close a few times a day; this
// used to re-pull up to 1,500 rows every 30s. Toggles still refresh at once
// (components call refresh() after a change).
const POLL_MS = 5 * 60_000;

const RANK: Record<Readiness, number> = { ready: 2, almost_ready: 1, not_ready: 0 };

/** The READY bar, mirrored from engine/config.py Settings.readiness_*. These are
 * duplicated here ONLY to render progress visuals; the evaluator remains the
 * sole authority that grants readiness, and its verdict_reason stays the
 * authoritative text. Keep in sync with the engine - but note the bar changes
 * rarely and on purpose ("the bar is the product", docs/strategy-lab.md), so
 * drift is unlikely. If they ever diverge, the engine wins. */
export const READINESS = {
  minTradesReady: 100, // readiness_min_trades_ready
  minTradesAlmost: 30, // readiness_min_trades_almost - first point a verdict appears
  minProfitFactor: 1.2, // readiness_min_profit_factor
  maxDrawdownR: 15, // readiness_max_drawdown_r
} as const;

export type Gate = { key: string; label: string; met: boolean };

/** The quality gates a strategy must clear to be READY, in the same order
 * engine/evaluator.py applies them. The trade-count minimum is shown
 * separately (as a progress bar) because it is the one that actually moves;
 * these are the pass/fail checks. A null field reads as "not met yet" rather
 * than a false pass - an unproven strategy must never look proven. */
export function readinessGates(e: StrategyEvaluation | null): Gate[] {
  const n = e?.trades_count ?? 0;
  const exp = e?.expectancy_r ?? null;
  const ciLow = e?.ci_low ?? null;
  const pf = e?.profit_factor ?? null;
  const dd = e?.max_drawdown_r ?? null;
  return [
    { key: "sample", label: `${READINESS.minTradesReady}+ trades`, met: n >= READINESS.minTradesReady },
    { key: "expectancy", label: "Expectancy > 0", met: exp !== null && exp > 0 },
    { key: "ci", label: "95% CI clears zero", met: ciLow !== null && ciLow > 0 },
    {
      key: "pf",
      label: `Profit factor ≥ ${READINESS.minProfitFactor}`,
      met: pf !== null && pf >= READINESS.minProfitFactor,
    },
    {
      key: "drawdown",
      label: `Drawdown ≤ ${READINESS.maxDrawdownR}R`,
      met: dd !== null && dd <= READINESS.maxDrawdownR,
    },
    // Since 2026-12-26 READY also needs a passed backtest (config/screens.yaml).
    { key: "screen", label: "Backtest passed", met: e !== null && BACKTESTS[e.strategy_name]?.passed === true },
  ];
}

export type ReadinessScore = {
  /** 0-100. Exact and reproducible: every gate carries an equal share, and only
   * the trade-count gate pays out partial credit. */
  pct: number;
  /** Gates currently met, out of all of them. */
  met: number;
  total: number;
  trades: number;
  tradesTarget: number;
  /** All gates met - i.e. this evaluation satisfies the READY bar. */
  complete: boolean;
};

/** How far along the READY ladder a strategy stands, as one number.
 *
 * Each gate in `readinessGates` is worth an equal share. The
 * SAMPLE gate earns partial credit for partial progress, because accumulating
 * trades is genuinely incremental. The QUALITY gates pay nothing until met:
 * a profit factor of 1.1 has not half-passed a 1.2 bar, and rendering it as
 * "half a gate" would read as "nearly there" for a strategy that may never
 * arrive. The whole point of this lab is that those are decided on merit,
 * not on waiting (see docs/strategy-lab.md).
 *
 * So this is a snapshot of gates cleared RIGHT NOW, not a loading bar. It moves
 * DOWN when new trades break a gate that was passing - which is the evaluator
 * working, and the UI says so rather than hiding it.
 *
 * 100% is reserved for "every gate met". Without that floor, 98 trades with all
 * quality gates passed rounds to 100% while the verdict still reads NOT
 * READY - a number contradicting the badge next to it. */
export function readinessScore(e: StrategyEvaluation | null): ReadinessScore {
  const gates = readinessGates(e);
  const trades = e?.trades_count ?? 0;
  const share = 100 / gates.length;
  const sampleFraction = Math.max(0, Math.min(1, trades / READINESS.minTradesReady));

  let raw = sampleFraction * share;
  for (const g of gates) if (g.key !== "sample" && g.met) raw += share;

  const complete = gates.every((g) => g.met);
  return {
    pct: complete ? 100 : Math.min(99, Math.round(raw)),
    met: gates.filter((g) => g.met).length,
    total: gates.length,
    trades,
    tradesTarget: READINESS.minTradesReady,
    complete,
  };
}

export type VerdictEta = { perDay: number; days: number };

const DAY_MS = 86_400_000;
/** Rate window: recent enough to reflect the CURRENT trade rate (a config
 * change like widening the instrument list changes the rate overnight), long
 * enough to smooth the weekend, when FX markets close and every strategy's
 * rate legitimately drops to zero. */
const ETA_WINDOW_DAYS = 7;

/** Projects when a strategy reaches the 100-trade minimum, from its recent
 * counted-trade rate. Counts exactly what the evaluator counts (closed, real
 * P&L, recorded risk, not voided) so the projection can't drift from the
 * number it projects. Returns null rather than guessing when: the minimum is
 * already met, there's nothing to extrapolate from, or nothing closed in the
 * window (a stalled strategy gets no ETA - extrapolating stale data would
 * promise a verdict that isn't coming).
 *
 * This is an ETA to the SAMPLE gate only, deliberately. The other gates
 * are quality tests the strategy passes or fails on its merits - projecting
 * "READY in N days" would imply the verdict is a matter of waiting, which is
 * exactly the misread this dashboard exists to prevent. */
export function verdictEta(
  closedTrades: LabTrade[],
  strategyName: string,
  accountKey: string,
  countedSoFar: number
): VerdictEta | null {
  if (countedSoFar >= READINESS.minTradesReady) return null;
  const counted = closedTrades.filter(
    (t) =>
      t.strategy_name === strategyName &&
      t.account_key === accountKey &&
      t.closed_at !== null &&
      t.realized_pnl !== null &&
      t.risk_amount !== null &&
      t.risk_amount !== 0 &&
      !t.void_reason
  );
  if (counted.length === 0) return null;
  const now = Date.now();
  const windowStart = now - ETA_WINDOW_DAYS * DAY_MS;
  const recent = counted.filter((t) => new Date(t.closed_at as string).getTime() >= windowStart);
  if (recent.length === 0) return null;
  const firstTs = Math.min(...counted.map((t) => new Date(t.closed_at as string).getTime()));
  // A lab younger than the window divides by its actual age, floored so a
  // burst of trades in the first hour doesn't extrapolate to an absurd rate.
  const spanDays = Math.max((now - Math.max(firstTs, windowStart)) / DAY_MS, 0.25);
  const perDay = recent.length / spanDays;
  return { perDay, days: (READINESS.minTradesReady - countedSoFar) / perDay };
}

export function fmtEta(eta: VerdictEta): string {
  const rate = eta.perDay >= 10 ? eta.perDay.toFixed(0) : eta.perDay.toFixed(1);
  const days = eta.days > 365 ? ">1y" : eta.days < 1 ? "<1d" : `~${Math.round(eta.days)}d`;
  return `~${rate}/day · ${days} to ${READINESS.minTradesReady}`;
}

/** What the lab reads of a closed trade: enough for the equity curves and the ETA. */
export type LabTrade = Pick<
  Trade,
  "strategy_name" | "account_key" | "closed_at" | "realized_pnl" | "risk_amount" | "void_reason"
>;

const PAGE = 1000; // the database hands over no more than this at once
const MAX_PAGES = 10;

/** Closed trades on every account, newest first, all pages of them. One page
 * was enough until the demo ran fifteen more strategies: they close ~200 trades
 * a week between them, so within weeks the older curves would have lost their
 * start and the live account its trades. */
async function labTrades(): Promise<{ data: LabTrade[]; error: unknown }> {
  const data: LabTrade[] = [];
  for (let page = 0; page < MAX_PAGES; page++) {
    const answer = await supabase
      .from("trades")
      .select("strategy_name, account_key, closed_at, realized_pnl, risk_amount, void_reason")
      .eq("status", "CLOSED")
      .order("closed_at", { ascending: false })
      .order("id")
      .range(page * PAGE, (page + 1) * PAGE - 1);
    if (answer.error) return { data, error: answer.error };
    data.push(...(answer.data as LabTrade[]));
    if (answer.data.length < PAGE) break;
  }
  return { data, error: null };
}

/** Strategy-lab data: registries + the latest evaluation snapshot per
 * (strategy, account). Kept separate from useDashboardData so the lab can poll
 * on its own, slower cadence - evaluations only change every 30 min. */
export function useStrategyLab() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [links, setLinks] = useState<StrategyAccount[]>([]);
  const [evaluations, setEvaluations] = useState<StrategyEvaluation[]>([]);
  const [closedTrades, setClosedTrades] = useState<LabTrade[]>([]);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    const [acc, strat, link, evals, trades] = await Promise.all([
      supabase.from("accounts").select("*").order("account_type"),
      supabase.from("strategies").select("*").order("name"),
      supabase.from("strategy_accounts").select("*"),
      // Newest first; we reduce to the latest per (strategy, account) below.
      supabase
        .from("strategy_evaluations")
        .select("*")
        .order("computed_at", { ascending: false })
        // Only the newest row per (strategy, account) is used, and every 30-min
        // run writes one for each - about 20 rows a run today. 100 is ample.
        .limit(100),
      labTrades(),
    ]);
    // A failed read keeps the last good state: empty lists here would state
    // outright that no strategy can trade live.
    if ([acc, strat, link, evals, trades].some((r) => r.error)) {
      setLoading(false);
      return;
    }
    setAccounts(acc.data ?? []);
    setStrategies(strat.data ?? []);
    setLinks(link.data ?? []);
    setEvaluations(evals.data ?? []);
    setClosedTrades(trades.data);
    setLoading(false);
  }, []);

  usePolling(refresh, POLL_MS);

  return { accounts, strategies, links, evaluations, closedTrades, loading, refresh };
}

/** Latest snapshot per (strategy, account). `evaluations` must be newest-first. */
export function latestEvaluation(
  evaluations: StrategyEvaluation[],
  strategyName: string,
  accountKey: string
): StrategyEvaluation | null {
  return (
    evaluations.find((e) => e.strategy_name === strategyName && e.account_key === accountKey) ?? null
  );
}

/** Whether a strategy can place real orders on the live account, and on whose
 * authority. Mirrors engine/gating.py:_compute - the ENGINE is the authority
 * here; this exists so the UI reads the same inputs instead of restating the
 * rule from memory.
 *
 * Guard 4 is satisfied by a READY verdict OR an explicit live_override, and
 * omitting the second half is not a cosmetic slip: it makes the dashboard
 * report that no real order can be placed while one is being sized. */
export type LiveState = "off" | "blocked" | "armed" | "override";

export function liveState(strategy: Strategy, link: StrategyAccount | null): LiveState {
  if (link === null || !link.enabled) return "off";
  if (strategy.retired) return "blocked";
  if (strategy.readiness === "ready") return "armed";
  return link.live_override ? "override" : "blocked";
}

/** "on (override)" rather than a bare "on": the distinction between a strategy
 * that earned its place and one a human decided to run unproven is the whole
 * point of live_override, and the label is where it is read most often. */
export const LIVE_STATE_LABEL: Record<LiveState, string> = {
  off: "off",
  blocked: "on (blocked)",
  armed: "on",
  override: "on (override)",
};

export function linkFor(
  links: StrategyAccount[],
  strategyName: string,
  accountKey: string
): StrategyAccount | null {
  return links.find((l) => l.strategy_name === strategyName && l.account_key === accountKey) ?? null;
}

/** Ranking: readiness first, then how strong the *proven* edge is (CI lower
 * bound - the honest measure, not the flattering point estimate), then sample
 * size as the tiebreak.
 *
 * Shared by the lab table and the stat tiles so "which strategy is leading" can
 * never mean two different things on one screen. */
export function rankStrategies(
  strategies: Strategy[],
  evaluations: StrategyEvaluation[],
  accountKey: string
): Strategy[] {
  const score = (s: Strategy): number[] => {
    const e = latestEvaluation(evaluations, s.name, accountKey);
    return [
      RANK[s.readiness] ?? 0,
      e?.ci_low ?? -99,
      e?.expectancy_r ?? -99,
      e?.trades_count ?? 0,
    ];
  };
  return [...strategies].sort((a, b) => {
    const sa = score(a);
    const sb = score(b);
    for (let i = 0; i < sa.length; i++) if (sb[i] !== sa[i]) return sb[i] - sa[i];
    return a.name.localeCompare(b.name);
  });
}

/** Realized R per closed trade, oldest first. Trades without a recorded
 * risk_amount predate risk capture and can't be expressed in R, so they're
 * skipped rather than guessed at. */
export function rSeries(trades: LabTrade[], strategyName: string, accountKey: string): number[] {
  return trades
    .filter(
      (t) =>
        t.strategy_name === strategyName &&
        t.account_key === accountKey &&
        t.realized_pnl !== null &&
        t.risk_amount !== null &&
        t.risk_amount !== 0
    )
    // The fetch is newest-first, but a
    // cumulative equity curve must run oldest -> newest. filter() returns a
    // fresh array, so reversing it here is safe and doesn't touch the caller's.
    .reverse()
    .map((t) => (t.realized_pnl as number) / (t.risk_amount as number));
}

export async function setStrategyEnabled(id: number, enabled: boolean) {
  return supabase
    .from("strategy_accounts")
    .update({ enabled, updated_at: new Date().toISOString() })
    .eq("id", id);
}

export async function setLiveOverride(id: number, live_override: boolean) {
  return supabase
    .from("strategy_accounts")
    .update({ live_override, updated_at: new Date().toISOString() })
    .eq("id", id);
}
