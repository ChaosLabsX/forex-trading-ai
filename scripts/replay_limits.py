r"""What the live account's limits do to the live strategy's trades.

    .venv\Scripts\python.exe scripts\replay_limits.py --collect    # its backtest trades, all years (read-only; several can run at once with --only)
    .venv\Scripts\python.exe scripts\replay_limits.py              # the replay

Every trade goes through the real DefaultRiskEngine - sizing, the daily budget,
the loss budget, the commission limit - on an account that starts where the live
one stands, with a stand-in broker that knows only contract sizes. A year is
started in every month of the backtest, so the answer is a range, not a story.

It cannot make the strategy better than its trades. It shows how much of what
they lose reaches the account. Left out: margin refusals, and a stop already
moved to entry is still counted as risk until the trade ends, so the daily
budget is a little stricter here than in the engine.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from engine.config import Settings                                                 # noqa: E402
from engine.core.models import AccountState, Direction, Position, PositionStatus, Signal, Timeframe  # noqa: E402
from engine.plugins.risk.default_risk_engine import DefaultRiskEngine              # noqa: E402
from engine.sizing import SymbolLimits                                             # noqa: E402

STRATEGY = "london_breakout_v1"
FOLDER = ROOT / "data" / "replay"
CAPITAL, LOST_SO_FAR = 585.0, -66.0  # the live account, 2026-12-23
PER_PAIR = {"USDCAD": 7.0, "NZDUSD": 6.0, "USDCHF": 6.0, "USDJPY": 6.0, "GBPJPY": 5.0, "EURJPY": 5.0, "CHFJPY": 5.0}  # migration 0018
BASE = 0.75
RiskOf = Callable[["Trade"], float]  # what a trade asks to risk, in % of the account


def by_pair(rows: dict[str, float]) -> RiskOf:
    return lambda t: rows.get(t.symbol, BASE)


# --- the trades ------------------------------------------------------------

def collect(only: set[str]) -> int:
    import backtest as bt
    from engine.plugins.brokers.mt5_broker import MT5BrokerAdapter
    from engine.plugins.market_data.mt5_market_data import MT5MarketDataProvider
    from engine.registry import load_plugin

    settings = Settings()
    strategy, manager = load_plugin("strategy", STRATEGY, settings), bt.StopManager(settings)
    broker = MT5BrokerAdapter(settings)
    broker.connect()  # attaches to whatever terminal is open; reads only
    md = MT5MarketDataProvider(settings)
    bt.confirm_clock(md)
    bt.HISTORY_OVERRIDE = 99999
    FOLDER.mkdir(parents=True, exist_ok=True)
    for symbol in strategy.instruments:
        path = FOLDER / f"{symbol}.json"
        if (only and symbol not in only) or path.exists():
            continue
        trades = [dict(signal=t.entry_time.isoformat(), ended=t.exit_time.isoformat(), long=t.direction == Direction.LONG,
                       entry=t.entry_price, stop=t.stop_loss, net=t.net_r, commission=t.commission_r)
                  for t in bt.run_backtest_for_symbol(strategy, md, symbol, manager)]
        path.write_text(json.dumps({"order": strategy.instruments.index(symbol), "limits": asdict(broker.get_symbol_limits(symbol)),
                                    "trades": trades}), encoding="utf-8")
        print(f"{symbol}: {len(trades)} trades", flush=True)
    return 0


@dataclass(frozen=True)
class Trade:
    opened: datetime
    ended: datetime  # the bar it ended in
    symbol: str
    long: bool
    entry: float
    stop: float
    net: float       # R, after costs
    commission: float


def read() -> tuple[list[Trade], dict[str, SymbolLimits]]:
    found, limits = [], {}
    for path in FOLDER.glob("*.json"):
        kept = json.loads(path.read_text(encoding="utf-8"))
        limits[path.stem] = SymbolLimits(**kept["limits"])
        for t in kept["trades"]:
            opened = datetime.fromisoformat(t["signal"]) + timedelta(hours=1)
            found.append((opened, kept["order"], Trade(opened, datetime.fromisoformat(t["ended"]), path.stem, t["long"],
                                                       t["entry"], t["stop"], t["net"], t["commission"])))
    return [t for *_, t in sorted(found, key=lambda x: x[:2])], limits


# --- the account -----------------------------------------------------------

class RealisedOnly(DefaultRiskEngine):
    """The daily cap as it was until 2026-12-26: it reads what is already lost."""

    def _risk_room(self, account_state):
        return None, "", None


class StandIn:
    def __init__(self, limits):
        self.limits = limits

    def clock_is_provisional(self):
        return False

    def server_now(self):
        return None

    def get_symbol_limits(self, symbol):
        return self.limits[symbol]

    def market_entry_price(self, symbol, direction):
        return None

    def calc_margin(self, symbol, direction, lots, price):
        return 0.0


@dataclass
class Year:
    trades: int
    result: float
    worst_day: float     # % of the account that morning
    stopped: bool        # by the loss budget


def replay(trades: list[Trade], limits: dict, engine: DefaultRiskEngine, risk_of: RiskOf) -> Year:
    broker = StandIn(limits)
    balance, total, count, day, today, streak = CAPITAL, 0.0, 0, None, 0.0, 0
    morning, worst, stopped = CAPITAL, 0.0, False
    still_open: list[tuple[Trade, float, Position]] = []

    def settle(until: datetime | None) -> None:
        nonlocal balance, total, today, streak, day, morning, worst
        for item in sorted(still_open, key=lambda x: x[0].ended):
            t, at_risk, _ = item
            if until is not None and t.ended >= until:
                continue
            roll(t.ended)
            pnl = at_risk * t.net
            balance, total, today = balance + pnl, total + pnl, today + pnl
            streak = streak + 1 if pnl < 0 else 0
            worst = min(worst, today / morning * 100)
            still_open.remove(item)

    def roll(at: datetime) -> None:
        nonlocal day, today, streak, morning
        broker_day = (at + timedelta(hours=3)).date()
        if broker_day != day:
            day, today, streak, morning = broker_day, 0.0, 0, balance

    for t in trades:
        settle(t.opened)
        roll(t.opened)
        side = Direction.LONG if t.long else Direction.SHORT
        decision = engine.validate_signal(
            Signal(STRATEGY, t.symbol, side, Timeframe.H1, t.entry, t.stop, None, ""),
            AccountState(balance=balance, equity=balance, margin_used=0.0, open_positions_count=len(still_open), daily_pnl=today,
                         consecutive_stop_losses_today=streak, open_risk=sum(r for _, r, _ in still_open), lifetime_pnl=LOST_SO_FAR + total),
            [p for *_, p in still_open], broker, risk_pct=risk_of(t))
        if not decision.approved:
            stopped = stopped or decision.reason.startswith("live loss budget")
            continue
        lots, count = decision.order.lot_size, count + 1
        still_open.append((t, lots * abs(t.entry - t.stop) * limits[t.symbol].value_per_price_per_lot,
                           Position("x", t.symbol, side, lots, t.entry, t.stop, None, PositionStatus.OPEN, t.opened)))
    settle(None)
    return Year(count, total, worst, stopped)


def live(**over) -> Settings:
    return Settings(_env_file=None, **{**dict(test_mode=False, live_trading_enabled=True, max_concurrent_trades=2), **over})


RULES = [
    ("the rules until 2026-12-26", RealisedOnly(live(live_max_commission_pct=0)), by_pair(PER_PAIR)),
    ("+ 3% a day, checked before each trade; $200 in all", DefaultRiskEngine(live(live_max_commission_pct=0)), by_pair(PER_PAIR)),
    ("+ no trade whose commission is 8% of its risk", DefaultRiskEngine(live()), by_pair(PER_PAIR)),
    ("+ the seven pairs at 0.75% like the rest", DefaultRiskEngine(live()), by_pair({})),
]


def print_years(trades: list[Trade], limits: dict, rules: list, since: datetime | None = None) -> None:
    """A year from CAPITAL under each (name, engine, risk_of), started in every
    month the trades cover (from `since` on)."""
    first, last = max(trades[0].opened, since or trades[0].opened), trades[-1].opened
    starts = [datetime(y, m, 1, tzinfo=first.tzinfo) for y in range(first.year, last.year + 1) for m in range(1, 13)]
    starts = [s for s in starts if s >= first and s + timedelta(days=365) <= last]
    print(f"\na year from ${CAPITAL:,.0f}, started in each of {len(starts)} months ({starts[0]:%Y-%m} to {starts[-1]:%Y-%m})")
    print(f"{'':52} trades   middle result      nineteen in twenty fall in    years up   worst day (middle, worst)   hit the $200")
    for name, engine, risk_of in rules:
        years = [replay([t for t in trades if s <= t.opened < s + timedelta(days=365)], limits, engine, risk_of) for s in starts]
        r = np.array([y.result for y in years])
        w = np.array([y.worst_day for y in years])
        lo, mid, hi = np.percentile(r, (2.5, 50, 97.5))
        print(f"  {name:50} {np.median([y.trades for y in years]):6.0f}   {mid:+8.0f} ({mid / CAPITAL:+.0%})   {lo:+8.0f} to {hi:+6.0f}"
              f"          {np.mean(r > 0):6.0%}     {np.median(w):6.1f}%  {w.min():6.1f}%            {np.mean([y.stopped for y in years]):4.0%}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--collect", action="store_true")
    p.add_argument("--only", type=lambda x: set(x.split(",")), default=set(), metavar="SYM,SYM")
    a = p.parse_args()
    if a.collect:
        return collect(a.only)

    trades, limits = read()
    net, fee = np.array([t.net for t in trades]), np.array([t.commission for t in trades])
    print(f"{STRATEGY}: {len(trades)} trades on {len(limits)} pairs, {trades[0].opened:%Y-%m} to {trades[-1].opened:%Y-%m}, "
          f"{net.mean():+.3f}R each after costs")
    late = np.array([t.opened.year == trades[-1].opened.year for t in trades])
    for label, chosen in (("commission under 8% of the risk", fee < 0.08), ("8% or more", fee >= 0.08)):
        print(f"    {label:32} {chosen.sum():5} trades ({chosen.mean():.0%}; {chosen[late].mean():.0%} of this year's)  {net[chosen].mean():+.3f}R each  "
              f"{net[chosen].sum() / net.sum():.0%} of all that was lost")

    print_years(trades, limits, RULES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
