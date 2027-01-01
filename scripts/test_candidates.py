r"""The lab candidates trade what they say, see nothing they should not, and
cannot touch the live account or drown the demo one.

    .venv\Scripts\python.exe scripts\test_candidates.py

  each idea      fires on a chart drawn for it, and not on the same chart with
                 the one thing that matters taken away.
  symmetry       on a market and its mirror image every trade is the opposite.
  no foresight   on a market of pure chance none of them earns anything.
  the engine     live loads none; on the demo they are evaluated last, say
                 nothing on Telegram, buy no AI review, and close on time.
  the verdict    a real edge passes, luck does not, and everything tried counts.

Real strategies, the real backtest walk and the real loop. No broker, no
database, no network.
"""
from __future__ import annotations

import io
import logging
import sys
import types
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import backtest as bt                                                             # noqa: E402
import engine.loop as loop_mod                                                    # noqa: E402
import screen_candidates as screen                                                # noqa: E402
import test_engine_rails as rails                                                 # noqa: E402
from candidate_market import Replay, random_market                                # noqa: E402
from engine.config import PluginConfig, Settings                                  # noqa: E402
from engine.core.interfaces.strategy import StrategyContext, StrategyEvaluation   # noqa: E402
from engine.core.models import AccountState, Candle, Direction, NewsEvent, Signal, Timeframe  # noqa: E402
from engine.evaluator import ALMOST_READY, NOT_READY, READY, ReadinessEvaluator, load_screens  # noqa: E402
from engine.gating import Gate, StrategyGate                                      # noqa: E402
from engine.indicators import atr                                                # noqa: E402
from engine.loop import EngineLoop                                                # noqa: E402
from engine.market_hours import at_rollover, trading_hours_between                # noqa: E402
from engine.plugins.risk.default_risk_engine import DefaultRiskEngine             # noqa: E402
from engine.registry import lab_strategies, load_plugin                           # noqa: E402
from test_engine_rails import check                                               # noqa: E402

UTC, H1, H4, D1 = timezone.utc, Timeframe.H1, Timeframe.H4, Timeframe.D1
LONG, SHORT = Direction.LONG, Direction.SHORT
ACCOUNT = AccountState(balance=1000, equity=1000, margin_used=0, open_positions_count=0, daily_pnl=0,
                       consecutive_stop_losses_today=0)
DEMO = Settings(_env_file=None, test_mode=True, live_trading_enabled=False)
LIVE = Settings(_env_file=None, test_mode=False, live_trading_enabled=True)
CONFIG = PluginConfig.from_yaml(ROOT / "config" / "plugins.yaml")


# --- charts ------------------------------------------------------------------

def quiet(tf: Timeframe, last: datetime, count: int, size: float, price: float = 1.1050) -> list[Candle]:
    """`count` bars that go nowhere, in trading hours, the last one opening at `last`."""
    step, t, bars = timedelta(hours=bt.TF_HOURS[tf]), last, []
    while len(bars) < count:
        if trading_hours_between(t, t + timedelta(minutes=1)) > 0:
            bars.append(Candle("X", tf, t, price, price + size / 2, price - size / 2, price, 1.0))
        t -= step
    return bars[::-1]


def put(bars: list[Candle], i: int, **values) -> None:
    bars[i] = replace(bars[i], **values)


def chart(last: datetime, price: float = 1.1050) -> dict[Timeframe, list[Candle]]:
    """Hourly bars 10 pips tall, H4 bars 20, days 100 - all flat."""
    day_open = last.replace(hour=21) - timedelta(days=2 if last.hour < 21 else 1)  # summer: the day turns at 21:00 UTC
    return {H1: quiet(H1, last, 250, 0.0010, price), H4: quiet(H4, last, 249, 0.0020, price), D1: quiet(D1, day_open, 89, 0.0100, price)}


WEDNESDAY = datetime(2026, 6, 10, tzinfo=UTC)


def at(hour: int, day: datetime = WEDNESDAY) -> datetime:
    return day + timedelta(hours=hour)


def day_sweep(yes: bool):
    c = chart(at(10))
    put(c[H1], -1, low=1.0995, close=1.1010)
    if not yes:
        put(c[H1], -4, low=1.0998)  # the low was already swept this morning
    return "EURUSD", c


def round_number(yes: bool):
    c = chart(at(10))
    put(c[H1], -1, low=1.0999, close=1.1012)
    if not yes:
        put(c[H1], -20, low=1.0999)  # touched earlier in the day
    return "EURUSD", c


def squeeze(yes: bool):
    c = chart(at(10))
    put(c[H4], -1, close=1.1150, high=1.1155)
    if not yes:
        put(c[H4], -3, close=1.1150, high=1.1155)  # it opened up two bars ago
    return "EURUSD", c


def narrow_day(yes: bool):
    c = chart(at(10))
    put(c[D1], -1, high=1.1070, low=1.1030)
    put(c[H1], -1, close=1.1075, high=1.1076)
    if not yes:
        put(c[D1], -5, high=1.1060, low=1.1040)  # a narrower day this week
    return "EURUSD", c


def pullback(yes: bool):
    c = chart(at(10))
    for i in range(249):
        level = 1.0550 + 0.0002 * i if yes else 1.1548 - 0.0002 * i  # an uptrend, or the same dip in a downtrend
        put(c[H4], i, open=level, close=level, high=level + 0.001, low=level - 0.001)
    last = c[H4][-2].close - 0.0030
    put(c[H4], -1, close=last, low=last - 0.0005)
    return "EURUSD", c


def session(yes: bool):
    c = chart(at(11))
    for k in range(5):
        level = 1.1050 + (0.0012 if yes else 0.0005) * (k + 1)  # 60 pips of a 100-pip day, or 25
        put(c[H1], -5 + k, open=level - (0.0012 if yes else 0.0005), close=level, high=level + 0.0002, low=level - 0.0014)
    return "EURUSD", c


def asian(yes: bool):
    c = chart(at(1))
    for i in range(250):
        put(c[H1], i, close=1.1050 + (0.0001 if i % 2 else -0.0001))
    put(c[H1], -1, close=1.1020, low=1.1018)
    if not yes:
        put(c[H1], -2, close=1.1020, low=1.1018)  # already stretched an hour ago
    return "EURUSD", c


def weekend_gap(yes: bool):
    c = chart(datetime(2026, 6, 8, 0, tzinfo=UTC))  # Monday; the week opened Sunday 21:00
    for i in range(-4, 0):
        put(c[H1], i, open=1.1020, close=1.1020, high=1.1025, low=1.1015)
    if not yes:
        put(c[H1], -2, high=1.1051)  # filled by 23:00
    return "EURUSD", c


def engulfing(yes: bool):
    c = chart(at(10))
    put(c[H4], -2, open=1.1000, close=1.0980, high=1.1002, low=1.0975)
    put(c[H4], -1, open=1.0979, close=1.1005 if yes else 1.0995, high=1.1006, low=1.0974)  # takes it all back, or not
    return "EURUSD", c


def big_bar(yes: bool):
    c = chart(at(10))
    put(c[H1], -1, high=1.1090, low=1.1050, close=1.1088 if yes else 1.1070)
    return "EURUSD", c


def day_run(yes: bool):
    c = chart(at(7))
    for k, level in enumerate((1.1040, 1.1080, 1.1070, 1.1060, 1.1050, 1.1040)):
        put(c[D1], -6 + k, close=level)
    if not yes:
        put(c[D1], -6, close=1.1090)  # five in a row
    return "EURUSD", c


def cousins(yes: bool):
    c = chart(at(10))
    for i in range(249):
        put(c[H4], i, close=1.1050 + (0.0003 if i % 2 else -0.0003))
    put(c[H4], -1, close=1.1000 if yes else 1.1046, low=1.0995)
    return "AUDNZD", c


def friday(yes: bool):
    c = chart(datetime(2026, 6, 12, 13, tzinfo=UTC))
    put(c[H1], -1, close=1.0930 if yes else 1.1000, low=1.0925)  # 1.2 days' range down on the week, or half of one
    return "EURUSD", c


def exhaustion(yes: bool):
    c = chart(at(10))
    put(c[H1], -1, close=1.0945, low=1.0940)
    if not yes:
        put(c[H1], -3, close=1.0945, low=1.0940)  # got there two hours ago
    return "EURUSD", c


def value_gap(yes: bool):
    c = chart(at(12))
    put(c[H1], -6, open=1.1050, close=1.1078, high=1.1080, low=1.1050)      # the burst
    put(c[H1], -5, open=1.1078, close=1.1080, high=1.1085, low=1.1065)      # its low clears the bar before the burst
    for i in (-4, -3, -2):
        put(c[H1], i, open=1.1080, close=1.1080, high=1.1085, low=1.1070)
    if not yes:
        put(c[H1], -3, low=1.1060)  # came back once already
    put(c[H1], -1, open=1.1080, close=1.1068, high=1.1080, low=1.1060)
    return "EURUSD", c


CHARTS = {
    "day_sweep_fade_v1": day_sweep, "round_number_fade_v1": round_number, "squeeze_break_v1": squeeze,
    "narrow_day_break_v1": narrow_day, "trend_pullback_v1": pullback, "session_momentum_v1": session,
    "asian_fade_v1": asian, "weekend_gap_fade_v1": weekend_gap, "engulfing_turn_v1": engulfing,
    "big_bar_follow_v1": big_bar, "day_run_fade_v1": day_run, "cousin_fade_v1": cousins,
    "friday_unwind_v1": friday, "range_exhaustion_v1": exhaustion, "fair_value_gap_v1": value_gap,
}


def ask(key: str, symbol: str, bars: dict, news=()) -> StrategyEvaluation:
    return load_plugin("strategy", key, DEMO).evaluate(StrategyContext(symbol, bars, ACCOUNT, [], tuple(news)))


def mirrored(bars: dict) -> dict:
    """The same market upside down, about 1.10."""
    return {tf: [replace(b, open=2.2 - b.open, high=2.2 - b.low, low=2.2 - b.high, close=2.2 - b.close) for b in rows]
            for tf, rows in bars.items()}


# --- the fifteen --------------------------------------------------------------

def each_idea(passed: list) -> None:
    print("each idea fires on its own chart, both ways up, and not without its reason")
    passed.append(check("there is a chart for every candidate", sorted(CHARTS), sorted(CONFIG.lab_strategies)))
    for key, draw in CHARTS.items():
        symbol, bars = draw(True)
        long, short, no = ask(key, symbol, bars), ask(key, symbol, mirrored(bars)), ask(key, *draw(False))
        got = tuple(e.signal.direction if e.signal else e.reason for e in (long, short)) + (no.signal is None,)
        ok = check(key, got, (LONG, SHORT, True))
        if ok:
            s, strategy = long.signal, load_plugin("strategy", key, DEMO)
            risk, usual = s.entry_price - s.stop_loss, atr(bars[strategy.risk_timeframe], 14)
            ok = check("   stop 1.5 ATR of its own timeframe, target 1.5 times that",
                       (round(risk / usual, 6), round((s.take_profit - s.entry_price) / risk, 6)), (1.5, 1.5))
        passed.append(ok)

    event = NewsEvent(time=at(11), currency="USD", impact="high", title="CPI") if "title" in NewsEvent.__annotations__ else None
    if event:
        passed.append(check("they stand aside for the calendar", ask("day_sweep_fade_v1", *day_sweep(True), news=[event]).signal, None))
        passed.append(check("...except the one that trades what the news did",
                            ask("big_bar_follow_v1", *big_bar(True), news=[event]).signal is not None, True))
    symbol, bars = squeeze(True)
    late = {**bars, H4: [replace(b, time=b.time + timedelta(hours=7)) for b in bars[H4]]}  # closes 21:00 UTC
    passed.append(check("no signal on a bar that closes at the rollover", ask("squeeze_break_v1", symbol, late).signal, None))


def walk(key: str, market: dict) -> list:
    with redirect_stdout(io.StringIO()):
        return bt.run_backtest_for_symbol(load_plugin("strategy", key, DEMO), Replay(market), "EURGBP", bt.StopManager(DEMO))


def symmetry_and_foresight(passed: list) -> None:
    print("\non a market of pure chance")
    bt.resolve_costs = lambda symbol, hours=None: bt.SymbolCosts(0.00001, 100_000.0, 0.0, 0.00001, True)
    markets = [random_market("EURGBP", 110, seed) for seed in range(2)]
    flipped = [mirrored(m) for m in markets]
    uneven, traded, pooled, late = [], 0, [], []
    for key in CONFIG.lab_strategies:
        strategy = load_plugin("strategy", key, DEMO)
        trades = [t for m in markets for t in walk(key, m)]
        opposite = [t for m in flipped for t in walk(key, m)]
        traded += len(trades) > 0
        same = len(trades) == len(opposite) and all(
            a.entry_time == b.entry_time and a.direction != b.direction and abs(a.gross_r - b.gross_r) < 1e-6
            for a, b in zip(trades, opposite))
        if not same:
            uneven.append(key)
        pooled += [t.gross_r for t in trades]
        if strategy.max_hold_hours:
            longest = max(trading_hours_between(t.entry_time, t.exit_time) for t in trades)  # signal bar to last bar held
            if longest != strategy.max_hold_hours:
                late.append((key, longest))
    gross = np.array(pooled)
    t = gross.mean() / (gross.std() / np.sqrt(len(gross)))
    passed.append(check("all fifteen trade on it", traded, 15))
    passed.append(check("upside down, every trade is the opposite one and ends the same", uneven, []))
    passed.append(check(f"{len(gross):,} trades earn nothing before costs ({gross.mean():+.3f}R, t {t:+.1f})", abs(t) < 3.5, True))
    passed.append(check("a time limit is the same number of hours in the backtest", late, []))


# --- the engine ---------------------------------------------------------------

def stub(name: str, seen: list, fires=True, symbols=("EURUSD",), **more):
    def evaluate(ctx):
        seen.append((name, ctx.symbol))
        if not fires or any(p.symbol == ctx.symbol for p in ctx.open_positions):
            return StrategyEvaluation(None, "nothing here")
        return StrategyEvaluation(Signal(name, ctx.symbol, LONG, H1, 1.1000, 1.0990, 1.1015, "x"), "x")
    return types.SimpleNamespace(**{**dict(name=name, instruments=tuple(symbols), required_timeframes=(H1,), evaluate=evaluate,
                                           candidate=False, max_hold_hours=None, description=None), **more})


def lab_loop(strategies, symbols, live=False):
    loop, broker, db, sent, _ = rails.build(live=live, symbols=symbols)
    loop._engine.strategies = strategies
    loop._candidates = frozenset(s.name for s in strategies if s.candidate)
    loop._gate.gate = lambda known, force=False: Gate(frozenset(known), {}, None)
    select = db.select
    db.select = lambda table, filters: [r for r in select(table, filters)  # the fake ignores this filter; PostgREST does not
                                        if "strategy_name" not in filters or f"eq.{r.get('strategy_name')}" == filters["strategy_name"]]
    return loop, broker, db, sent


class Clock(datetime):
    instant = WEDNESDAY

    @classmethod
    def now(cls, tz=None):
        return cls.instant


def engine_handling(passed: list) -> None:
    print("\nthe live engine never has them; the demo engine keeps them quiet")
    passed.append(check("live loads none", lab_strategies(CONFIG, LIVE), []))
    passed.append(check("...even with its first guard off", lab_strategies(CONFIG, LIVE.model_copy(update={"live_trading_enabled": False})), []))
    passed.append(check("...or in test mode by mistake", lab_strategies(CONFIG, LIVE.model_copy(update={"test_mode": True})), []))
    passed.append(check("the demo loads all fifteen", lab_strategies(CONFIG, DEMO), CONFIG.lab_strategies))
    passed.append(check("none is also in the list both engines load", set(CONFIG.strategies) & set(CONFIG.lab_strategies), set()))
    plugins = [load_plugin("strategy", key, DEMO) for key in CONFIG.lab_strategies]
    passed.append(check("each is marked a candidate, goes by its key, and says what it does",
                        [p.name for p in plugins if p.candidate and p.description], CONFIG.lab_strategies))
    real = EngineLoop(types.SimpleNamespace(strategies=plugins), rails.Supabase(), DEMO)
    passed.append(check("the real loop knows them, and which close on time",
                        (len(real._candidates), real._hold_limits),
                        (15, {"session_momentum_v1": 6, "asian_fade_v1": 6, "weekend_gap_fade_v1": 20, "day_run_fade_v1": 120, "friday_unwind_v1": 6})))

    pairs = ("EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD")
    seen: list = []
    loop, broker, db, sent = lab_loop([stub("cand", seen, symbols=pairs, candidate=True), stub("main", seen, symbols=pairs)], pairs)
    rows: list = []
    insert = db.insert
    db.insert = lambda table, new, returning=False: (rows.extend((table, r["strategy_name"]) for r in new if "strategy_name" in r),
                                                     insert(table, new, returning))[1]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("evaluated after every other strategy's orders, on every symbol", [n for n, _ in seen], ["main"] * 5 + ["cand"] * 5))
    passed.append(check("the ordinary cap of 2 holds for the other; a candidate takes every signal",
                        (rows.count(("trades", "main")), rows.count(("trades", "cand"))), (2, 5)))
    passed.append(check("not a word on Telegram about a candidate", ([m for m in sent if "cand" in m], len(sent) > 0), ([], True)))
    passed.append(check("no AI review is bought for one", {s.strategy_name for _, s, _ in loop._pending_reviews}, {"main"}))

    seen, rows2 = [], []
    loop, broker, db, sent = lab_loop([stub("cand", seen, fires=False, candidate=True), stub("main", seen, fires=False)], ("EURUSD",))
    db.insert = lambda table, new, returning=False: (rows2.extend(r["strategy_name"] for r in new), [{"id": 1}])[1]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("an hour with no signal is stored for the other, not for a candidate", rows2, ["main"]))

    signal = Signal("cand", "EURUSD", LONG, H1, 1.1000, 1.0990, 1.1015, "x")
    held = [rails.position(str(i), s) for i, s in enumerate(("GBPUSD", "USDJPY"))]
    live2 = Settings(_env_file=None, test_mode=False, live_trading_enabled=True, max_concurrent_trades=2, default_risk_pct=0.5)
    decision = DefaultRiskEngine(live2).validate_signal(signal, ACCOUNT, held, rails.Broker(), max_open=20)
    passed.append(check("on live the cap is the cap, whatever is asked for", (decision.approved, "max concurrent" in decision.reason), (False, True)))

    print("\na time limit closes the trade, and only that trade")
    loop, broker, db, sent = lab_loop([stub("cand", [], candidate=True, max_hold_hours=6), stub("main", [])], ("EURUSD",))
    loop._hold_limits = {"cand": 6}
    loop._engine.market_data.get_latest_tick = lambda symbol: types.SimpleNamespace(bid=1.1, ask=1.1)
    opened = at(8)
    broker.positions = [replace(rails.position("1"), opened_at=opened), replace(rails.position("2"), opened_at=opened)]
    loop._ticket_owner = {"1": "cand", "2": "main"}
    loop_mod.datetime, kept = Clock, loop_mod.datetime
    try:
        Clock.instant = opened + timedelta(hours=5, minutes=59)
        loop._manage_open_positions()
        passed.append(check("not a minute early", [p.id for p in broker.positions], ["1", "2"]))
        Clock.instant, broker.fail_close_once = opened + timedelta(hours=6), {"1"}
        loop._manage_open_positions()
        loop._manage_open_positions()
        passed.append(check("refused by the broker: left open, and not hammered", [p.id for p in broker.positions], ["1", "2"]))
        loop._expiry_retry_at["1"] = 0.0  # a minute later
        loop._manage_open_positions()
        passed.append(check("then closed; a strategy with no limit keeps its trade", [p.id for p in broker.positions], ["2"]))
    finally:
        loop_mod.datetime = kept

    told: list = []
    loop, *_ = lab_loop([stub("cand", [], candidate=True), stub("main", [])], ("EURUSD",))
    loop_mod.format_readiness_change, kept = (lambda s, p, e: told.append((s["name"], p, e.verdict)) or "x"), loop_mod.format_readiness_change
    try:
        for name, before, after in (("cand", NOT_READY, ALMOST_READY), ("main", NOT_READY, ALMOST_READY), ("cand", ALMOST_READY, READY)):
            loop._on_readiness_change({"name": name}, before, types.SimpleNamespace(verdict=after))
    finally:
        loop_mod.format_readiness_change = kept
    passed.append(check("Telegram hears of a candidate only if it becomes READY",
                        told, [("main", NOT_READY, ALMOST_READY), ("cand", ALMOST_READY, READY)]))


def clock_and_registry(passed: list) -> None:
    print("\ntrading hours, and what the database is told")
    friday15 = datetime(2026, 6, 12, 15, tzinfo=UTC)
    passed.append(check("Friday 15:00 to Monday 15:00 is 24 trading hours", trading_hours_between(friday15, friday15 + timedelta(days=3)), 24.0))
    passed.append(check("five trading days from a Wednesday end the next Wednesday", trading_hours_between(at(8), at(8) + timedelta(days=7)), 120.0))
    spring = datetime(2026, 3, 6, 21, tzinfo=UTC)  # the clocks change that weekend: it is an hour shorter
    passed.append(check("...and over the weekend the clocks change", trading_hours_between(spring, spring + timedelta(days=3)), 25.0))
    saturday = datetime(2026, 6, 13, 12, tzinfo=UTC)
    passed.append(check("a closed market has no hours", trading_hours_between(saturday, saturday + timedelta(hours=10)), 0.0))
    passed.append(check("the rollover is 17:00 in New York, summer and winter",
                        [at_rollover(datetime(2026, m, 10, h, 0, tzinfo=UTC)) for m, h in ((6, 21), (6, 22), (1, 22), (1, 21))],
                        [True, False, True, False]))

    stored: list = []
    gate = StrategyGate(types.SimpleNamespace(
        select=lambda table, filters: [dict(key="a", label="A", account_type="demo", enabled=True)] if table == "accounts" else [],
        insert=lambda table, rows: stored.extend((table, r) for r in rows)), Settings(_env_file=None, account_key="a"))
    gate.sync_strategies(["one", "two"], {"one": "what it does"})
    passed.append(check("a new strategy registers with its description",
                        [r for t, r in stored if t == "strategies"],
                        [{"name": "one", "display_name": "one", "description": "what it does"}, {"name": "two", "display_name": "two"}]))

    trades = [dict(realized_pnl=1.0, risk_amount=1.0, void_reason=None)] * 2300

    def select(table, filters):
        if table == "accounts":
            return [dict(key="demo", account_type="demo"), dict(key="live", account_type="live")]
        if table == "strategies":
            return [dict(name="busy", readiness=ALMOST_READY, readiness_reason="")]
        rows = trades if filters["account_key"] == "eq.demo" else []
        return rows[int(filters["offset"]) :][: int(filters["limit"])]

    snapshots: list = []
    results = ReadinessEvaluator(types.SimpleNamespace(select=select, update=lambda *a: None, insert=lambda table, rows: snapshots.extend(rows)),
                                 DEMO).run()
    passed.append(check("a strategy is graded on all its trades, not the first thousand", [r.stats.trades_count for r in results], [2300]))
    passed.append(check("no snapshot of an account it never traded on", [s["account_key"] for s in snapshots], ["demo"]))


def the_verdict(passed: list) -> None:
    print("\nthe verdict on all of them together")
    rng = np.random.default_rng(7)

    def record(edge: float, n=3000) -> list[dict]:
        days = np.sort(rng.integers(0, 5000, n))
        return [dict(at=int(1.3e9 + d * 86400), gross=float(g), cost=0.07) for d, g in zip(days, rng.normal(edge, 1.1, n))]

    found = {f"luck{i}": record(0.07) for i in range(14)}  # break-even after costs
    verdicts = screen.judge_all({**found, "real": record(0.25)})
    passed.append(check("a real edge passes, fourteen break-even ones do not", [v.key for v in verdicts if not v.fails()], ["real"]))
    thin = screen.judge_all({"thin": record(0.095, 40_000)})[0]
    passed.append(check("an edge that half as much cost again would eat does not pass", thin.fails(), ["loses if costs are half as high again"]))
    alone = screen.judge_all({"a": record(0.13)})[0]
    rng = np.random.default_rng(7)
    record(0.07)  # keep the stream apart from the one above
    many = screen.judge_all({"a": record(0.13), **{f"silent{i}": [] for i in range(14)}})[0]
    passed.append(check("the bar counts everything tried, even what never traded", round(many.adjusted_p / many.net.p, 3) if many.net.p * 15 < 1 else 15.0, 15.0))
    passed.append(check("...and one tried alone is not corrected", alone.adjusted_p, alone.net.p))

    day = 86400
    daily, hourly = np.arange(0, 900 * day, day), np.arange(900 * day, 1800 * day, 3600)
    passed.append(check("daily bars stamped H1 are cut, real hourly ones are not",
                        (screen.hourly_from(np.concatenate([daily, hourly])) / day, screen.hourly_from(hourly) / day), (900.0, 900.0)))

    screens = load_screens()
    passed.append(check("none is marked passed without a verdict on file",
                        [k for k in CONFIG.lab_strategies if screens.get(k, {}).get("status") == "passed" and not screens[k].get("ref")], []))


def main() -> int:
    logging.disable(logging.CRITICAL)
    passed: list = []
    each_idea(passed)
    symmetry_and_foresight(passed)
    engine_handling(passed)
    clock_and_registry(passed)
    the_verdict(passed)
    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
