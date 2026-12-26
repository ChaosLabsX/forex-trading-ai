r"""The daily loss cap binds BEFORE a trade is sized, and the live account has a
total loss budget.

    .venv\Scripts\python.exe scripts\test_risk_budget.py

Found 2026-12-24 in the live account's own records. The 3% daily cap read only
losses already realised, so it could refuse the trade AFTER the one that broke
it and nothing else. With per-pair risk at 5-7% and two positions allowed:

  2026-12-17 08:00  USDCHF LONG at 6% and CHFJPY SHORT at 5% opened on one bar,
                    both against the franc. Both stopped: -$81.69. The breaker
                    then printed "daily loss 15.41% >= cap 3.0%".
  2026-12-07 09:00  USDCAD SHORT at 7% stopped: -$60.72. It printed 11.39%.

The cap is now a budget: lost today + risk still open + this trade's risk must
fit inside it, and a trade that does not fit is sized down to what is left.
The same room is bounded by Settings.live_loss_budget_usd, the total the live
account may lose since go-live. And a live trade whose commission is 8% of its
risk or more is not taken (Settings.live_max_commission_pct).

Drives the real DefaultRiskEngine directly, and the real candle pass
(EngineLoop._refresh_market_data_and_evaluate) against a fake broker and a fake
Supabase, replaying both mornings. No broker, no database, no network.
"""
from __future__ import annotations

import logging
import random
import sys
import types
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import backtest as bt                                                               # noqa: E402

from engine.config import Settings                                                  # noqa: E402
from engine.core.interfaces.strategy import StrategyEvaluation                      # noqa: E402
from engine.core.models import (                                                    # noqa: E402
    AccountState, Candle, Direction, Position, PositionStatus, Signal, Timeframe,
)
from engine.gating import AccountInfo, Gate                                         # noqa: E402
from engine.loop import EngineLoop                                                  # noqa: E402
from engine.plugins.brokers import mt5_broker                                       # noqa: E402
from engine.plugins.execution.default_execution_engine import DefaultExecutionEngine  # noqa: E402
from engine.plugins.risk.default_risk_engine import DefaultRiskEngine               # noqa: E402
from engine.sizing import SymbolLimits, commission_share                            # noqa: E402

UTC = timezone.utc
VALUE = 100_000.0   # account currency per 1.0 of price, per lot
PIP10 = 0.0010      # a 10-pip stop: $1.00 at 0.01 lot, $100 a lot
LIMITS = SymbolLimits(volume_min=0.01, volume_max=100.0, volume_step=0.01, value_per_price_per_lot=VALUE)


def check(label: str, got, want) -> bool:
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")
    return ok


def live_settings(**over) -> Settings:
    base = dict(_env_file=None, test_mode=False, live_trading_enabled=True, default_risk_pct=0.75,
                max_risk_pct=7.0, max_margin_use_pct=100.0, max_concurrent_trades=2,
                max_daily_loss_pct=3.0, live_loss_budget_usd=200.0, max_signal_age_seconds=0,
                account_key="icmarkets-live")
    base.update(over)
    return Settings(**base)


class Broker:
    """Just what sizing asks a broker: contract specs, margin, the live price."""

    def __init__(self, live_price=None, limits=LIMITS):
        self.live_price = live_price
        self.limits = limits

    def clock_is_provisional(self):
        return False

    def server_now(self):
        return None

    def get_symbol_limits(self, symbol):
        return self.limits

    def calc_margin(self, symbol, direction, lots, price):
        return 1.0

    def market_entry_price(self, symbol, direction):
        return self.live_price


def state(equity=1000.0, balance=None, daily_pnl=0.0, losses=0, open_risk=0.0, lifetime=0.0) -> AccountState:
    return AccountState(balance=equity if balance is None else balance, equity=equity, margin_used=0.0,
                        open_positions_count=0, daily_pnl=daily_pnl, consecutive_stop_losses_today=losses,
                        open_risk=open_risk, lifetime_pnl=lifetime)


def long_signal(symbol="USDCAD", stop_distance=PIP10) -> Signal:
    return Signal("london_breakout_v1", symbol, Direction.LONG, Timeframe.H1, 1.1000, 1.1000 - stop_distance,
                  1.1000 + 1.5 * stop_distance, "break")


def decide(settings, account, risk_pct=None, signal=None, broker=None):
    engine = DefaultRiskEngine(settings)
    decision = engine.validate_signal(signal or long_signal(), account, [], broker or Broker(), risk_pct=risk_pct)
    lots = decision.order.lot_size if decision.order else None
    return decision.approved, lots, decision.reason


def at_risk(lots) -> float:
    return round(lots * PIP10 * VALUE, 2) if lots else 0.0


# ------------------------------------------------------------------ the pass


class PassBroker(Broker):
    def __init__(self, equity, balance=None, daily_pnl=0.0):
        super().__init__()
        self.equity, self.balance, self.daily_pnl = equity, equity if balance is None else balance, daily_pnl
        self.positions: list[Position] = []
        self._ticket = 5000
        self.value_reads = 0

    def get_account_state(self):
        return AccountState(balance=self.balance, equity=self.equity, margin_used=0.0,
                            open_positions_count=len(self.positions), daily_pnl=self.daily_pnl,
                            consecutive_stop_losses_today=0)

    def get_open_positions(self):
        return list(self.positions)

    def get_price_value_per_lot(self, symbol):
        self.value_reads += 1
        return VALUE

    def place_order(self, symbol, direction, lot_size, stop_loss, take_profit):
        self._ticket += 1
        position = Position(id=str(self._ticket), symbol=symbol, direction=direction, lot_size=lot_size,
                            entry_price=1.1000, stop_loss=stop_loss, take_profit=take_profit,
                            status=PositionStatus.OPEN, opened_at=datetime.now(UTC))
        self.positions.append(position)
        return position

    def get_closed_position_breakdown(self, ticket):
        return None


class Supabase:
    def __init__(self, closed_pnls=(), fail_closed_read=False):
        self.trades: list[dict] = [{"mt5_ticket": f"old{i}", "status": "CLOSED", "realized_pnl": p,
                                    "strategy_name": "london_breakout_v1"} for i, p in enumerate(closed_pnls)]
        self.fail_closed_read = fail_closed_read
        self.risk: list[tuple] = []
        self.closed_reads = 0
        self._signal_id = 0

    def insert(self, table, rows, returning=False):
        if table == "trades":
            self.trades.extend(dict(r) for r in rows)
        if table == "signals":
            self._signal_id += 1
            return [{"id": self._signal_id}]
        return None

    def select(self, table, filters):
        if table != "trades":
            return []
        status = filters.get("status", "").removeprefix("eq.")
        if status == "CLOSED":
            self.closed_reads += 1
            if self.fail_closed_read:
                raise RuntimeError("503 from the gateway")
        return [t for t in self.trades if t["status"] == status]

    def update(self, table, filters, patch):
        if table == "signals":
            self.risk.append((patch["risk_approved"], patch["risk_reason"]))


def run_morning(signals: dict, risk: dict, equity: float, balance=None, daily_pnl=0.0, supabase=None,
                existing: list[Position] | None = None, **settings_over):
    """One real candle pass in which every symbol of `signals` fires
    ({symbol: Direction}); `risk` is symbol_risk_pct. Returns (broker, supabase)."""
    settings = live_settings(**settings_over)
    broker, supabase = PassBroker(equity, balance, daily_pnl), supabase or Supabase()
    broker.positions.extend(existing or [])
    bar = datetime(2026, 12, 17, 7, 0, tzinfo=UTC)

    def evaluate(ctx):
        direction = signals[ctx.symbol]
        sign = 1.0 if direction == Direction.LONG else -1.0
        return StrategyEvaluation(
            Signal("london_breakout_v1", ctx.symbol, direction, Timeframe.H1, 1.1000, 1.1000 - sign * PIP10,
                   1.1000 + sign * 1.5 * PIP10, "break"), "break")

    strategy = types.SimpleNamespace(name="london_breakout_v1", instruments=tuple(signals),
                                     required_timeframes=(Timeframe.H1,), evaluate=evaluate)
    market_data = types.SimpleNamespace(get_candles=lambda symbol, tf, count: [
        Candle(symbol, tf, bar, 1.1, 1.1, 1.1, 1.1, 1), Candle(symbol, tf, bar + timedelta(hours=1), 1.1, 1.1, 1.1, 1.1, 1)])
    loop = EngineLoop.__new__(EngineLoop)
    loop._engine = types.SimpleNamespace(
        strategies=[strategy], broker=broker, market_data=market_data, news_provider=None,
        risk_engine=DefaultRiskEngine(settings), execution_engine=DefaultExecutionEngine(settings),
        notifications=[], ai_provider=None)
    loop._supabase, loop._settings, loop._account_key = supabase, settings, settings.account_key
    is_live = settings.live_trading_enabled
    loop._gate = types.SimpleNamespace(
        gate=lambda known, force=False: Gate(frozenset({"london_breakout_v1"}), {}, None),
        risk_pct_for=lambda name, symbol=None: risk.get(symbol, 0.75),
        account=lambda: AccountInfo(settings.account_key, "x", "live" if is_live else "demo", True))
    loop._instruments = tuple(signals)
    loop._unavailable_instruments, loop._market_data_block, loop._last_persisted_bar = set(), None, {}
    loop._logged_blocks, loop._last_evaluated_bar, loop._ticket_owner = {}, {}, {}
    loop._opened_this_pass, loop._pending_reviews = [], []
    loop._refresh_market_data_and_evaluate()
    return broker, supabase


def main() -> int:
    logging.disable(logging.CRITICAL)
    passed = []
    s = live_settings()

    print("an ordinary trade is untouched")
    ok, lots, reason = decide(s, state(equity=1000.0), risk_pct=0.75)
    passed.append(check("0.75% of $1,000 on a 10-pip stop: 0.07 lots, sized as before",
                        (ok, lots, reason), (True, 0.07, "risking 0.75% of $1,000.00 ($7.00) at 0.07 lots")))

    print("\nthe budget caps what one trade can risk")
    ok, lots, reason = decide(s, state(equity=1000.0), risk_pct=7.0)
    passed.append(check("a 7% request under a 3% budget: sized DOWN to 3% (0.30 lots, $30), not refused",
                        (ok, lots, at_risk(lots)), (True, 0.30, 30.0)))
    passed.append(check("...and the reason says which limit did it",
                        reason, "daily risk budget 3% ($30.00): $0.00 lost today + $0.00 open leaves $30.00 - "
                                "sized down from 0.7 to 0.3 lots ($30.00 at risk)"))

    print("\nrisk already open and money already lost both count")
    ok, lots, _ = decide(s, state(equity=1000.0, open_risk=25.0), risk_pct=7.0)
    passed.append(check("$25 already open: $5 left of $30, so 0.05 lots", (ok, lots), (True, 0.05)))
    ok, lots, _ = decide(s, state(equity=990.0, daily_pnl=-10.0, open_risk=12.0), risk_pct=7.0)
    passed.append(check("$10 lost today + $12 open: $8 left of $30 (capital = equity + today's loss)",
                        (ok, lots), (True, 0.08)))
    ok, lots, reason = decide(s, state(equity=1000.0, open_risk=29.5), risk_pct=0.75)
    passed.append(check("50 cents left cannot buy the minimum lot: refused, and it says so",
                        (ok, lots, "less than the minimum lot" in reason), (False, None, True)))
    ok, lots, reason = decide(s, state(equity=1000.0, open_risk=30.0), risk_pct=0.75)
    passed.append(check("budget fully used by open risk: refused",
                        (ok, "nothing left, no new trade" in reason), (False, True)))
    ok, _, reason = decide(s, state(equity=968.0, daily_pnl=-32.0), risk_pct=0.75)
    passed.append(check("3%+ already realised: the existing breaker still answers first",
                        (ok, reason.startswith("circuit breaker: daily loss")), (False, True)))

    print("\nbroker credit and floating profit are not staked")
    ok, lots, _ = decide(s, state(equity=760.0, balance=590.0), risk_pct=7.0)
    passed.append(check("equity $760 with balance $590: the 3% is of $590 (0.17 lots, $17), not of $760",
                        (ok, lots), (True, 0.17)))

    ok, lots, reason = decide(s, state(equity=1000.0, balance=700.0), risk_pct=0.75)
    passed.append(check("...and so is the trade's own size: 0.75% of the $700 that is really there",
                        (ok, lots, reason), (True, 0.05, "risking 0.75% of $700.00 ($5.00) at 0.05 lots")))
    ok, lots, _ = decide(s, state(equity=700.0, balance=1000.0), risk_pct=0.75)
    passed.append(check("under water on an open trade: sized on the $700 of equity, not the balance", (ok, lots), (True, 0.05)))

    print("\nunknowns refuse - they are never read as zero")
    ok, _, reason = decide(s, state(open_risk=None), risk_pct=0.75)
    passed.append(check("open risk unknown: no trade", (ok, reason.startswith("risk budget: the risk already open")),
                        (False, True)))
    ok, _, reason = decide(s, state(lifetime=None), risk_pct=0.75)
    passed.append(check("live record unreadable: no trade", (ok, reason.startswith("live loss budget: the live record")),
                        (False, True)))

    print("\nthe live loss budget ($200 since go-live)")
    ok, lots, _ = decide(s, state(equity=1000.0, lifetime=-66.0), risk_pct=0.75)
    passed.append(check("-$66 so far (today's figure): $134 of room, an ordinary trade is untouched",
                        (ok, lots), (True, 0.07)))
    ok, lots, reason = decide(s, state(equity=1000.0, lifetime=-196.0), risk_pct=0.75)
    passed.append(check("-$196 so far: $4 left, so 0.04 lots instead of 0.07",
                        (ok, lots, reason.startswith("live loss budget $200.00: -196.00 since go-live")),
                        (True, 0.04, True)))
    ok, _, reason = decide(s, state(equity=1000.0, lifetime=-200.5), risk_pct=0.75)
    passed.append(check("-$200.50: nothing new opens, and the message says how to continue",
                        (ok, reason.endswith("raise LIVE_LOSS_BUDGET_USD in .env.live to continue")), (False, True)))
    ok, lots, _ = decide(s, state(equity=1000.0, lifetime=+50.0, open_risk=0.0), risk_pct=7.0)
    passed.append(check("in profit by $50: the total budget is not what binds (daily 3% does)",
                        (ok, lots), (True, 0.30)))
    ok, lots, _ = decide(live_settings(live_loss_budget_usd=0), state(lifetime=None), risk_pct=0.75)
    passed.append(check("budget switched off (0): an unread record no longer matters", (ok, lots), (True, 0.07)))
    ok, lots, _ = decide(live_settings(max_daily_loss_pct=0, live_loss_budget_usd=0), state(open_risk=None), risk_pct=7.0)
    passed.append(check("both limits off: sizing exactly as before the change (7% = 0.70 lots)", (ok, lots), (True, 0.70)))

    print("\na trade the commission has all but decided is not taken")
    fx = Broker(limits=replace(LIMITS, commission_per_lot=7.0))
    nine, eight = long_signal(stop_distance=0.0009), long_signal(stop_distance=0.0008)
    ok, lots, _ = decide(s, state(), risk_pct=0.75, signal=nine, broker=fx)
    passed.append(check("$7 a lot on a 9-pip stop is 7.8% of the risk: taken, sized as ever", (ok, lots), (True, 0.08)))
    ok, lots, reason = decide(s, state(), risk_pct=0.75, signal=eight, broker=fx)
    passed.append(check("on an 8-pip stop it is 8.8%: refused, and the message says why", (ok, lots, reason),
                        (False, None, "commission would be 8.8% of what this trade risks (limit 8%) - the stop is too tight for the fee")))
    ok, lots, _ = decide(s, state(), risk_pct=0.75, signal=eight)
    passed.append(check("an index pays none, so its stop may be as tight", (ok, lots), (True, 0.09)))
    ok, lots, _ = decide(live_settings(live_max_commission_pct=0), state(), risk_pct=0.75, signal=eight, broker=fx)
    passed.append(check("set to 0 it is off", (ok, lots), (True, 0.09)))
    ok, lots, _ = decide(live_settings(test_mode=True, live_trading_enabled=False), state(), signal=eight, broker=fx)
    passed.append(check("the lab still takes every trade", (ok, lots), (True, 0.01)))
    costs = bt.SymbolCosts(0.0, VALUE, 0.0, 0.00001, True, commission_per_lot=7.0)
    passed.append(check("it is the figure the backtest split its 16 years by",
                        round(commission_share(1.1000, 1.0992, fx.limits), 9), round(bt.commission_in_r(costs, 0.0008), 9)))
    told = {}
    info = mt5_broker.mt5.symbol_info
    try:
        for path in ("Forex\\Majors\\EURUSD", "Indices\\Indices Spot\\US500"):
            mt5_broker.mt5.symbol_info = lambda _, path=path: types.SimpleNamespace(
                path=path, trade_tick_size=0.00001, point=0.00001, trade_tick_value=1.0, volume_min=0.01, volume_max=1.0, volume_step=0.01)
            told[path.split("\\")[0]] = mt5_broker.MT5BrokerAdapter.get_symbol_limits(None, "X").commission_per_lot
    finally:
        mt5_broker.mt5.symbol_info = info
    passed.append(check("the real broker plugin says $7 for a currency and nothing for an index", told, {"Forex": 7.0, "Indices": 0.0}))

    print("\nthe lab is never touched")
    lab = live_settings(live_trading_enabled=False)
    ok, lots, reason = decide(lab, state(open_risk=None, lifetime=None), risk_pct=7.0)
    passed.append(check("live trading off: no budget, 7% sizes 0.70 lots", (ok, lots), (True, 0.70)))

    print("\nit can only ever shrink a position (2,000 random cases, with a live price that has moved)")
    rng = random.Random(20261226)
    worse = 0
    over = 0
    for _ in range(2000):
        equity = rng.uniform(150, 5000)
        account = state(equity=equity, balance=equity * rng.uniform(0.6, 1.1), daily_pnl=-rng.uniform(0, equity * 0.025),
                        open_risk=rng.uniform(0, equity * 0.04), lifetime=-rng.uniform(0, 199))
        pct = rng.choice((0.25, 0.75, 2.0, 5.0, 6.0, 7.0))
        distance = rng.uniform(0.0004, 0.0040)
        broker = Broker(live_price=1.1000 + rng.uniform(-0.3, 0.6) * distance)
        signal = long_signal(stop_distance=distance)
        free = live_settings(max_daily_loss_pct=0, live_loss_budget_usd=0)
        _, lots_free, _ = decide(free, account, pct, signal, broker)
        ok, lots_now, _ = decide(s, account, pct, signal, broker)
        if lots_now is not None and (lots_free is None or lots_now > lots_free):
            worse += 1
        if lots_now is not None:
            room, _, _ = DefaultRiskEngine(s)._risk_room(account)
            widest = max(distance, abs(broker.live_price - signal.stop_loss))
            if lots_now * widest * VALUE > room + 1e-6:
                over += 1
    passed.append(check("never more lots than without the budget", worse, 0))
    passed.append(check("never more at risk than the room left, even on the wider live stop", over, 0))

    print("\n2026-12-17 08:00 replayed: USDCHF LONG 6% + CHFJPY SHORT 5% on one bar, equity $763.90")
    morning = {"USDCHF": Direction.LONG, "CHFJPY": Direction.SHORT}
    risk = {"USDCHF": 6.0, "CHFJPY": 5.0}
    broker, supabase = run_morning(morning, risk, equity=763.90, max_daily_loss_pct=0, live_loss_budget_usd=0)
    before = [(p.symbol, at_risk(p.lot_size)) for p in broker.positions]
    passed.append(check("without the budget (as it traded): $45 + $38 = 10.9% of the account on one bar",
                        before, [("USDCHF", 45.0), ("CHFJPY", 38.0)]))
    broker, supabase = run_morning(morning, risk, equity=763.90)
    passed.append(check("with it: USDCHF is sized to 3% ($22), and CHFJPY - the same bet on the franc - is refused",
                        [(p.symbol, at_risk(p.lot_size)) for p in broker.positions], [("USDCHF", 22.0)]))
    passed.append(check("...the second signal SAW the first one's risk (same pass), and said so",
                        (supabase.risk[1][0], "$22.00 open leaves $0.92" in supabase.risk[1][1]), (False, True)))
    worst = sum(at_risk(p.lot_size) for p in broker.positions) * 1.105  # measured -1.105R per stop-out
    passed.append(check("worst case for the bar: about 3.2% of the account, was 12%", round(worst / 763.90 * 100, 1), 3.2))

    print("\n2026-12-07 09:00 replayed: GBPUSD LONG 0.75% + USDCAD SHORT 7%, equity $818.50")
    broker, supabase = run_morning({"GBPUSD": Direction.LONG, "USDCAD": Direction.SHORT}, {"USDCAD": 7.0}, equity=818.50)
    passed.append(check("GBPUSD at 0.75% is untouched ($6); USDCAD gets what is left of 3% ($18, was $57)",
                        [(p.symbol, at_risk(p.lot_size)) for p in broker.positions], [("GBPUSD", 6.0), ("USDCAD", 18.0)]))

    print("\npositions the engine does not own still count")
    manual = Position(id="777", symbol="XAUUSD", direction=Direction.LONG, lot_size=0.10, entry_price=1.1000,
                      stop_loss=1.0990, take_profit=None, status=PositionStatus.OPEN, opened_at=datetime.now(UTC))
    broker, supabase = run_morning({"EURUSD": Direction.LONG}, {}, equity=1000.0, existing=[manual])
    passed.append(check("a manual position risking $10: the engine's 0.75% trade ($7) still fits in $30",
                        [at_risk(p.lot_size) for p in broker.positions if p.id != "777"], [7.0]))
    naked = Position(id="778", symbol="XAUUSD", direction=Direction.LONG, lot_size=0.10, entry_price=1.1000,
                     stop_loss=None, take_profit=None, status=PositionStatus.OPEN, opened_at=datetime.now(UTC))
    broker, supabase = run_morning({"EURUSD": Direction.LONG}, {}, equity=1000.0, existing=[naked])
    passed.append(check("a position with NO stop: open risk is unknown, so nothing is added to it",
                        (len(broker.positions), supabase.risk[0][0]), (1, False)))
    safe = Position(id="779", symbol="EURGBP", direction=Direction.SHORT, lot_size=0.50, entry_price=1.1000,
                    stop_loss=1.1000, take_profit=None, status=PositionStatus.OPEN, opened_at=datetime.now(UTC))
    broker, supabase = run_morning({"EURUSD": Direction.LONG}, {"EURUSD": 7.0}, equity=1000.0, existing=[safe])
    passed.append(check("a position whose stop is at entry risks nothing: the full $30 is available",
                        [at_risk(p.lot_size) for p in broker.positions if p.id != "779"], [30.0]))

    print("\nthe live record feeds the total budget")
    broker, supabase = run_morning({"EURUSD": Direction.LONG}, {}, equity=1000.0,
                                   supabase=Supabase(closed_pnls=[-100.0, 20.0, -116.5]))
    passed.append(check("closed trades sum to -$196.50: $3.50 left, so 0.03 lots (was 0.07)",
                        [p.lot_size for p in broker.positions], [0.03]))
    broker, supabase = run_morning({"EURUSD": Direction.LONG}, {}, equity=1000.0,
                                   supabase=Supabase(fail_closed_read=True))
    passed.append(check("the record cannot be read: refused, never assumed to be zero",
                        (len(broker.positions), supabase.risk[0][0], "refusing to trade blind" in supabase.risk[0][1]),
                        (0, False, True)))

    print("\nthe demo lab pays nothing for any of it")
    broker, supabase = run_morning({"EURUSD": Direction.LONG, "GBPUSD": Direction.LONG}, {"EURUSD": 7.0}, equity=1000.0,
                                   live_trading_enabled=False, test_mode=True, max_concurrent_trades=4)
    passed.append(check("TEST_MODE: both signals traded at the broker minimum, as before",
                        [p.lot_size for p in broker.positions], [0.01, 0.01]))
    passed.append(check("...with no read of the live record (0 requests)", supabase.closed_reads, 0))

    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
