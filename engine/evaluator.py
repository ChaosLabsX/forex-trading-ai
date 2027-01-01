"""Objective readiness verdicts for every strategy, from real closed trades.

The rule that matters: a strategy is READY only when a bootstrap 95% confidence
interval on its expectancy sits *entirely above zero* on a large-enough sample.
A flattering point estimate on 12 trades is noise, and this refuses to call it
anything else. The same evaluation runs continuously, so a strategy that decays
loses its Ready status automatically - promotion is not permanent.

Verdicts are always derived from the DEMO lab's trades. Live results are still
evaluated and stored for display, but never feed the verdict: judging a strategy
by the account it was allowed onto would be circular.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from engine import stats as stats_mod
from engine.config import Settings
from engine.stats import TradeStats
from engine.supabase_client import SupabaseClient

logger = logging.getLogger("engine.evaluator")

NOT_READY = "not_ready"
ALMOST_READY = "almost_ready"
READY = "ready"

PAGE_ROWS = 1000  # PostgREST's own ceiling on one answer


@dataclass(frozen=True)
class Evaluation:
    strategy_name: str
    account_key: str
    stats: TradeStats
    verdict: str
    reason: str


def classify(stats: TradeStats, settings: Settings) -> tuple[str, str]:
    """Verdict + a reason a human can act on. Ordered so the *binding*
    constraint is always what gets reported."""
    n = stats.trades_count
    min_a = settings.readiness_min_trades_almost
    min_r = settings.readiness_min_trades_ready

    if n < min_a:
        return NOT_READY, (
            f"only {n} closed trades with recorded risk - need at least {min_a} "
            f"before any verdict is statistically meaningful"
        )

    drawdown = stats.max_drawdown_r or 0.0
    if drawdown > settings.readiness_max_drawdown_r:
        return NOT_READY, (
            f"max drawdown {drawdown:.1f}R exceeds the {settings.readiness_max_drawdown_r:.0f}R limit"
        )

    expectancy = stats.expectancy_r or 0.0
    low, high = stats.ci_low, stats.ci_high
    ci_text = f"95% CI [{low:+.3f}, {high:+.3f}]" if low is not None else "CI unavailable"

    if expectancy <= 0:
        return NOT_READY, (
            f"expectancy {expectancy:+.3f}R/trade is not positive over {n} trades ({ci_text})"
        )

    proven = low is not None and low > 0
    enough = n >= min_r
    profit_factor = stats.profit_factor
    pf_ok = profit_factor is None or profit_factor >= settings.readiness_min_profit_factor
    pf_text = f"{profit_factor:.2f}" if profit_factor is not None else "n/a"

    if proven and enough and pf_ok:
        return READY, (
            f"{n} trades, expectancy {expectancy:+.3f}R, {ci_text} entirely above zero, "
            f"profit factor {pf_text}"
        )

    missing = []
    if not enough:
        missing.append(f"{n}/{min_r} trades")
    if not proven:
        missing.append(f"{ci_text} still includes zero")
    if not pf_ok:
        missing.append(f"profit factor {pf_text} < {settings.readiness_min_profit_factor}")
    return ALMOST_READY, f"expectancy {expectancy:+.3f}R is positive but " + "; ".join(missing)


SCREENS_PATH = Path(__file__).resolve().parent.parent / "config" / "screens.yaml"
SCREEN_PASSED = "passed"


def load_screens(path: Path = SCREENS_PATH) -> dict[str, dict]:
    """strategy name -> {"status", "ref"} from config/screens.yaml.

    Unreadable or missing means "nothing has passed", which is the safe
    reading: READY then cannot be granted until the file is back."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        screens = data.get("screens") or {}
        return {str(name): dict(entry or {}) for name, entry in screens.items()}
    except Exception:
        logger.exception("could not read %s - no strategy can be READY until it is readable", path)
        return {}


def apply_screen(verdict: str, reason: str, screen: dict | None) -> tuple[str, str]:
    """READY needs a passed backtest screen as well as the demo verdict.

    The demo lab can only say what a hundred or so recent trades did. A
    backtest of thousands that FAILED is far stronger evidence, and until
    2026-12-26 nothing let it speak: the verdict read demo trades alone. This
    caps READY at "almost ready" unless config/screens.yaml records a passed,
    pre-registered screen for the strategy. It only ever lowers a verdict - a
    passed screen promotes nothing by itself - so the bar is raised, never
    lowered. Verdicts below READY are returned untouched."""
    if verdict != READY:
        return verdict, reason
    status = str((screen or {}).get("status") or "none").lower()
    if status == SCREEN_PASSED:
        return verdict, reason
    ref = str((screen or {}).get("ref") or "no entry in config/screens.yaml")
    what = "FAILED" if status == "failed" else "has not been passed"
    return ALMOST_READY, (
        f"{reason} - but READY also needs a passed backtest screen, and this strategy's {what} ({ref})"
    )


class ReadinessEvaluator:
    """Recomputes every strategy's stats and verdict from Supabase.

    `on_change` is called with (strategy_row, previous, evaluation) whenever a
    verdict actually moves, so the caller can notify - the evaluator itself
    stays free of notification concerns."""

    def __init__(self, supabase: SupabaseClient, settings: Settings) -> None:
        self._supabase = supabase
        self._settings = settings
        # Read once per process: a screen result changes with a commit and a
        # restart, never under a running engine.
        self._screens = load_screens()

    def run(self, on_change=None) -> list[Evaluation]:
        try:
            accounts = self._supabase.select("accounts", {})
            strategies = self._supabase.select("strategies", {})
        except Exception:
            logger.exception("evaluator could not read registries")
            return []

        results: list[Evaluation] = []
        for account in accounts:
            for strategy in strategies:
                evaluation = self._evaluate(strategy["name"], account["key"])
                if evaluation is None:
                    continue
                if account["account_type"] == "live" and not evaluation.stats.trades_count:
                    continue  # never traded there: a snapshot of nothing, every 30 minutes
                results.append(evaluation)
                self._persist_snapshot(evaluation)
                # Only the lab's verdict is authoritative.
                if account["account_type"] == "demo":
                    self._apply_verdict(strategy, evaluation, on_change)
        return results

    def _evaluate(self, strategy_name: str, account_key: str) -> Evaluation | None:
        try:
            rows: list[dict] = []
            while True:  # a page is at most 1,000 rows, and says nothing when it cuts
                page = self._supabase.select(
                    "trades",
                    {
                        "status": "eq.CLOSED",
                        "strategy_name": f"eq.{strategy_name}",
                        "account_key": f"eq.{account_key}",
                        # Only what the loop below reads. Every closed trade is
                        # re-read every 30 minutes; with all ~20 columns that was
                        # ~0.5 MB a run, ~0.8 GB a month of the free plan's egress.
                        "select": "realized_pnl,risk_amount,void_reason",
                        "order": "closed_at.asc,id.asc",
                        "limit": str(PAGE_ROWS),
                        "offset": str(len(rows)),
                    },
                )
                rows += page
                if len(page) < PAGE_ROWS:
                    break
        except Exception:
            logger.exception("failed to load trades for %s/%s", strategy_name, account_key)
            return None

        r_values: list[float] = []
        net = 0.0
        for row in rows:
            # Voided trades have an untrustworthy recorded outcome (see migration
            # 0013). Excluding them is the point - counting them would poison the
            # verdict with a number nobody believes.
            if row.get("void_reason"):
                continue
            pnl = row.get("realized_pnl")
            risk = row.get("risk_amount")
            if pnl is None:
                continue
            net += float(pnl)
            # Trades opened before risk_amount existed can't be expressed in R
            # and are excluded rather than guessed at.
            if risk:
                r_values.append(float(pnl) / float(risk))

        computed = stats_mod.compute(r_values, net)
        verdict, reason = classify(computed, self._settings)
        verdict, reason = apply_screen(verdict, reason, self._screens.get(strategy_name))
        return Evaluation(strategy_name, account_key, computed, verdict, reason)

    def _persist_snapshot(self, evaluation: Evaluation) -> None:
        s = evaluation.stats
        try:
            self._supabase.insert(
                "strategy_evaluations",
                [
                    {
                        "strategy_name": evaluation.strategy_name,
                        "account_key": evaluation.account_key,
                        "trades_count": s.trades_count,
                        "wins": s.wins,
                        "losses": s.losses,
                        "win_rate": s.win_rate,
                        "expectancy_r": s.expectancy_r,
                        "ci_low": s.ci_low,
                        "ci_high": s.ci_high,
                        "profit_factor": s.profit_factor,
                        "avg_win_r": s.avg_win_r,
                        "avg_loss_r": s.avg_loss_r,
                        "max_drawdown_r": s.max_drawdown_r,
                        "longest_loss_streak": s.longest_loss_streak,
                        "total_net_pnl": s.total_net_pnl,
                        "verdict": evaluation.verdict,
                        "verdict_reason": evaluation.reason,
                    }
                ],
            )
        except Exception:
            logger.exception("failed to store evaluation snapshot for %s", evaluation.strategy_name)

    def _apply_verdict(self, strategy: dict, evaluation: Evaluation, on_change) -> None:
        # Write when the verdict OR its reason moved; announce only on the verdict.
        #
        # This used to return early whenever the verdict was unchanged, which
        # froze `readiness_reason` at whatever it said the moment the verdict last
        # flipped. The reason carries the live trade count, so the dashboard sat on
        # "30/100 trades" while the evaluation snapshots had climbed to 43/100 -
        # the one number a reader checks to see whether anything is progressing,
        # stale precisely because nothing had changed *category*.
        #
        # on_change still fires only for a real promotion/demotion, so this does
        # not add Telegram traffic. The reason string only moves when a trade
        # closes, so it does not add meaningful write volume either.
        previous = strategy.get("readiness")
        verdict_changed = previous != evaluation.verdict
        reason_changed = strategy.get("readiness_reason") != evaluation.reason
        if not verdict_changed and not reason_changed:
            return
        try:
            self._supabase.update(
                "strategies",
                {"name": f"eq.{evaluation.strategy_name}"},
                {
                    "readiness": evaluation.verdict,
                    "readiness_reason": evaluation.reason,
                    "readiness_updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        except Exception:
            logger.exception("failed to update readiness for %s", evaluation.strategy_name)
            return

        if not verdict_changed:
            return  # reason refreshed in place; not a promotion or a demotion

        logger.info(
            "READINESS CHANGED: %s %s -> %s (%s)",
            evaluation.strategy_name, previous, evaluation.verdict, evaluation.reason,
        )
        if on_change is not None:
            try:
                on_change(strategy, previous, evaluation)
            except Exception:
                logger.exception("readiness change handler failed")
