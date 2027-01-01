r"""Rails added after the 2026-12-24 audit. Each was a way for the live engine to
do something nobody asked for, with nothing said.

    .venv\Scripts\python.exe scripts\test_engine_rails.py

  pause          was a flag in memory: any restart resumed live trading.
  close-all      flattened the account and left the engine armed.
  failed reads   MT5 returning None for positions or deals was read as "flat"
                 and "no losses today"; a pass could then trade on an empty book.
  reconcile      a position missing from one read was recorded CLOSED with no
                 result, permanently, even if it was still open.
  stale bar      after a restart the last closed bar was traded however old.
  guard 2        accounts.enabled was read once per process.
  silent edits   a change to live risk or to who may trade produced no message.

Everything runs through the real code (EngineLoop, StrategyGate, the MT5
adapter's own methods) against fakes. No broker, no database, no network.
"""
from __future__ import annotations

import logging
import re
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine.loop as loop_mod                                                      # noqa: E402
import engine.plugins.brokers.mt5_broker as broker_mod                              # noqa: E402
from engine.config import Settings                                                  # noqa: E402
from engine.core.interfaces.strategy import StrategyEvaluation                      # noqa: E402
from engine.core.models import (                                                    # noqa: E402
    AccountState, Candle, ClosedTradePnl, Direction, Position, PositionStatus, Signal, Timeframe,
)
from engine.evaluator import (                                                      # noqa: E402
    ALMOST_READY, NOT_READY, READY, ReadinessEvaluator, apply_screen, classify, load_screens,
)
from engine.gating import AccountInfo, Gate, StrategyGate, diff_gates               # noqa: E402
from engine.stats import TradeStats                                                 # noqa: E402
from engine.loop import EngineLoop                                                  # noqa: E402
from engine.plugins.brokers.mt5_broker import MT5BrokerAdapter, MT5ConnectionError, MT5OrderRefused  # noqa: E402
from engine.core.interfaces.broker import OrderRefused                              # noqa: E402
from engine.core.interfaces.market_data import MarketDataUnavailable                # noqa: E402
from engine.plugins.execution.default_execution_engine import DefaultExecutionEngine  # noqa: E402
from engine.plugins.risk.default_risk_engine import DefaultRiskEngine               # noqa: E402
from engine.sizing import SymbolLimits                                              # noqa: E402
from test_symbol_risk import FakeRegistry                                           # noqa: E402

UTC = timezone.utc


def check(label: str, got, want) -> bool:
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")
    return ok


def position(ticket: str, symbol="EURUSD", stop=1.0990) -> Position:
    return Position(id=ticket, symbol=symbol, direction=Direction.LONG, lot_size=0.01, entry_price=1.1000,
                    stop_loss=stop, take_profit=1.1015, status=PositionStatus.OPEN, opened_at=datetime.now(UTC))


class Broker:
    def __init__(self):
        self.positions: list[Position] = []
        self.fail_positions = False
        self.fail_positions_from_read: int | None = None  # fail from the Nth read on (1-based)
        self.position_reads = 0
        self.fail_close: set[str] = set()
        self.fail_close_once: set[str] = set()
        self.on_order = None  # called instead of filling: raise to fail the order
        self.orders = 0

    def get_account_state(self):
        return AccountState(balance=1000.0, equity=1000.0, margin_used=0.0, open_positions_count=len(self.positions),
                            daily_pnl=0.0, consecutive_stop_losses_today=0)

    def get_open_positions(self):
        self.position_reads += 1
        late = self.fail_positions_from_read is not None and self.position_reads >= self.fail_positions_from_read
        if self.fail_positions or late:
            raise MT5ConnectionError("positions_get() failed: [-10001] IPC send failed")
        return list(self.positions)

    def clock_is_provisional(self):
        return False

    def server_now(self):
        return None

    def get_symbol_limits(self, symbol):
        return SymbolLimits(volume_min=0.01, volume_max=100.0, volume_step=0.01, value_per_price_per_lot=100_000.0)

    def get_price_value_per_lot(self, symbol):
        return 100_000.0

    def calc_margin(self, symbol, direction, lots, price):
        return 1.0

    def market_entry_price(self, symbol, direction):
        return None

    def place_order(self, symbol, direction, lot_size, stop_loss, take_profit):
        if self.on_order is not None:
            self.on_order(symbol, lot_size, stop_loss)
        self.orders += 1
        made = position(str(9000 + self.orders), symbol, stop_loss)
        self.positions.append(made)
        return made

    def close_position(self, ticket):
        if ticket in self.fail_close:
            raise MT5ConnectionError("close refused: market closed (retcode 10018)")
        if ticket in self.fail_close_once:
            self.fail_close_once.discard(ticket)
            raise MT5ConnectionError("close refused: price changed (retcode 10020)")
        self.positions = [p for p in self.positions if p.id != ticket]

    def get_closed_position_breakdown(self, ticket):
        return None

    def disconnect(self):
        pass


class Supabase:
    def __init__(self, open_rows=(), pending=()):
        self.trades = [dict(r) for r in open_rows]
        self.pending = [dict(r) for r in pending]
        self.fail_trade_insert = False
        self.lose_insert_answer = False  # the row is written, and the reply never arrives
        self.fail_open_read = 0          # fail this many reads of the OPEN trades
        self.heartbeats = 0
        self.updates: list[tuple] = []
        self.risk: list[tuple] = []
        self.fail_already_traded = False
        self._signal_id = 0

    def insert(self, table, rows, returning=False):
        if table == "engine_heartbeats":
            self.heartbeats += 1
        if table == "trades":
            if self.fail_trade_insert:
                raise RuntimeError("permission denied: the database is read-only")
            self.trades.extend(dict(r) for r in rows)
            if self.lose_insert_answer:
                raise RuntimeError("504 from the gateway")
        if table == "signals":
            self._signal_id += 1
            return [{"id": self._signal_id}]
        return None

    def select(self, table, filters):
        if table == "commands":
            return [c for c in self.pending if c["status"] == "pending"]
        if table == "trades" and "mt5_ticket" in filters:
            return [t for t in self.trades if f"eq.{t['mt5_ticket']}" == filters["mt5_ticket"]]
        if table == "trades" and filters.get("status") == "eq.OPEN" and self.fail_open_read:
            self.fail_open_read -= 1
            raise RuntimeError("503 from the gateway")
        if table == "trades" and "opened_at" in filters:  # "was this bar already traded?"
            if self.fail_already_traded:
                raise RuntimeError("503 from the gateway")
            since = datetime.fromisoformat(filters["opened_at"].removeprefix("gte."))
            return [t for t in self.trades if t.get("opened_at") and t["symbol"] == filters["symbol"].removeprefix("eq.")
                    and datetime.fromisoformat(t["opened_at"]) >= since]
        if table == "trades":
            status = filters.get("status", "").removeprefix("eq.")
            return [t for t in self.trades if t.get("status") == status]
        return []

    def update(self, table, filters, patch):
        self.updates.append((table, dict(filters), dict(patch)))
        if table == "signals":
            self.risk.append((patch.get("risk_approved"), patch.get("risk_reason")))
        if table == "commands":
            for c in self.pending:
                if f"eq.{c['id']}" == filters.get("id"):
                    c.update(patch)
        if table == "trades":
            ticket = filters["mt5_ticket"].removeprefix("eq.")
            for t in self.trades:
                if t["mt5_ticket"] == ticket:
                    t.update(patch)


def build(bar_closed_ago: timedelta = timedelta(seconds=5), live=True, pause_file: Path | None = None,
          symbols=("EURUSD",), **over):
    """A real EngineLoop on fakes, with one strategy that fires on every symbol
    every bar unless it holds it already. Returns (loop, broker, supabase, sent, evaluated)."""
    settings = Settings(**{**dict(_env_file=None, test_mode=not live, live_trading_enabled=live, default_risk_pct=0.75,
                                  max_risk_pct=7.0, max_margin_use_pct=100.0, max_concurrent_trades=2,
                                  account_key="rails-test"), **over})
    broker, supabase, sent, evaluated = Broker(), Supabase(), [], []
    bar = datetime.now(UTC) - bar_closed_ago - timedelta(hours=1)  # a bar is stamped with its open

    def evaluate(ctx):
        evaluated.append(ctx.symbol)
        if any(p.symbol == ctx.symbol for p in ctx.open_positions):
            return StrategyEvaluation(None, "position already open for this symbol")
        return StrategyEvaluation(
            Signal("london_breakout_v1", ctx.symbol, Direction.LONG, Timeframe.H1, 1.1000, 1.0990, 1.1015, "break"), "break")

    strategy = types.SimpleNamespace(name="london_breakout_v1", instruments=tuple(symbols),
                                     required_timeframes=(Timeframe.H1,), evaluate=evaluate)
    market_data = types.SimpleNamespace(
        get_candles=lambda symbol, tf, count: [Candle(symbol, tf, bar, 1.1, 1.1, 1.1, 1.1, 1),
                                               Candle(symbol, tf, bar + timedelta(hours=1), 1.1, 1.1, 1.1, 1.1, 1)],
        get_history=lambda symbol, tf, count: [])
    loop = EngineLoop.__new__(EngineLoop)
    loop._engine = types.SimpleNamespace(
        strategies=[strategy], broker=broker, market_data=market_data, news_provider=None,
        risk_engine=DefaultRiskEngine(settings), execution_engine=DefaultExecutionEngine(settings),
        notifications=[types.SimpleNamespace(notify=lambda event: sent.append(event.message))], ai_provider=None)
    loop._supabase, loop._settings, loop._account_key = supabase, settings, settings.account_key
    loop._gate = types.SimpleNamespace(
        gate=lambda known, force=False: Gate(frozenset({"london_breakout_v1"}), {}, None),
        risk_pct_for=lambda name, symbol=None: 0.75,
        account=lambda: AccountInfo(settings.account_key, "x", "live" if live else "demo", True),
        sync_strategies=lambda known, about=None: None)
    loop._instruments = tuple(symbols)
    loop._unavailable_instruments, loop._market_data_block, loop._last_persisted_bar = set(), None, {}
    loop._logged_blocks, loop._last_evaluated_bar, loop._ticket_owner = {}, {}, {}
    loop._opened_this_pass, loop._pending_reviews = [], []
    loop._last_heartbeat = 0.0
    loop._connected = True
    loop._pause_file = pause_file
    return loop, broker, supabase, sent, evaluated


def start_and_stop(loop) -> None:
    """The real run_forever up to its first tick."""
    def stop():
        raise KeyboardInterrupt
    loop._tick = stop
    loop.run_forever()


def main() -> int:
    logging.disable(logging.CRITICAL)
    passed = []
    tmp = Path(tempfile.mkdtemp(prefix="rails-"))

    print("a pause survives a restart")
    pause_file = tmp / "pause-rails-test.json"
    loop, broker, supabase, sent, evaluated = build(pause_file=pause_file)
    passed.append(check("no pause file yet: starts running", loop._load_pause(), (False, "")))
    supabase.pending.append({"id": 1, "command_type": "pause", "status": "pending"})
    loop._process_commands()
    passed.append(check("a dashboard pause is obeyed, and written down", (loop._paused, pause_file.exists()), (True, True)))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("paused: nothing is evaluated, nothing is opened", (evaluated, broker.orders), ([], 0)))

    loop, broker, supabase, sent, evaluated = build(pause_file=pause_file)  # the restart: a fresh process
    start_and_stop(loop)
    passed.append(check("after the restart the engine is STILL paused (it used to resume)", loop._paused, True))
    passed.append(check("...and ENGINE STARTED says so", any("PAUSED - kept from before the restart" in m for m in sent), True))
    passed.append(check("...and states the limits in force on a live account",
                        any("limits: cap 2 open  ·  max risk 7%/trade  ·  daily budget 3%  ·  loss budget $200"
                            "  ·  commission under 8% of risk" in m for m in sent), True))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("...and still opens nothing", broker.orders, 0))
    supabase.pending.append({"id": 2, "command_type": "resume", "status": "pending"})
    loop._process_commands()
    loop, broker, supabase, sent, evaluated = build(pause_file=pause_file)
    start_and_stop(loop)
    passed.append(check("resume is remembered the same way: the next restart starts running", loop._paused, False))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("...and trades", broker.orders, 1))
    pause_file.write_text("{not json", encoding="utf-8")
    passed.append(check("an unreadable pause file means PAUSED, never 'resume'", loop._load_pause()[0], True))
    loop, *_ = build(pause_file=None)
    loop._save_pause(True, "x")
    passed.append(check("a bare test loop (no pause file) writes nothing a real engine could obey",
                        list(tmp.glob("pause-*.json")), [pause_file]))

    print("\nemergency close-all gets out and stays out")
    pause_file2 = tmp / "pause-close.json"
    loop, broker, supabase, sent, evaluated = build(pause_file=pause_file2)
    loop_mod.CLOSE_ALL_RETRY_SECONDS = 0
    broker.positions = [position("1", "EURUSD"), position("2", "GBPUSD"), position("3", "USDJPY")]
    broker.fail_close = {"2"}
    broker.fail_close_once = {"3"}
    loop._emergency_close_all()
    passed.append(check("the engine is paused, on disk too", (loop._paused, loop._load_pause()[0]), (True, True)))
    passed.append(check("one closed, one closed on the second try, one refused every time: only that one is open",
                        [p.id for p in broker.positions], ["2"]))
    passed.append(check("the result is reported, naming what did NOT close",
                        (any("closed 2 position(s). Engine is PAUSED" in m for m in sent),
                         any("NOT CLOSED: GBPUSD #2" in m for m in sent)), (True, True)))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the next bar's signal does not reopen anything", broker.orders, 0))
    loop, broker, supabase, sent, evaluated = build()
    broker.positions, broker.fail_positions = [position("5", "EURUSD")], True
    supabase.pending.append({"id": 9, "command_type": "emergency_close_all", "status": "pending"})
    loop._process_commands()
    loop._process_commands()
    passed.append(check("MT5 will not list the positions: paused, told once, and the command stays pending",
                        (loop._paused, len([m for m in sent if "NOT finished: MT5 is not returning the open positions" in m]),
                         supabase.pending[0]["status"]), (True, 1, "pending")))
    broker.fail_positions = False
    loop._process_commands()
    passed.append(check("...so it runs as soon as MT5 answers (it used to report 'closing 0 positions' and stop)",
                        (broker.positions, supabase.pending[0]["status"]), ([], "processed")))

    loop, broker, supabase, sent, evaluated = build()
    supabase.trades = [{"mt5_ticket": "5", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "EURUSD"}]
    supabase.pending.append({"id": 11, "command_type": "emergency_close_all", "status": "pending"})
    loop._process_commands()
    loop._process_commands()
    passed.append(check("MT5 lists nothing while EURUSD is open on record: not 'closed 0 position(s)', but NOT finished, once",
                        ([m for m in sent if "closed 0" in m], len([m for m in sent if "NOT finished: MT5 does not list EURUSD #5" in m]),
                         supabase.pending[0]["status"]), ([], 1, "pending")))
    broker.positions = [position("5", "EURUSD")]
    broker.get_closed_position_breakdown = lambda ticket: None if any(p.id == ticket for p in broker.positions) else \
        ClosedTradePnl(-1.0, -0.07, 0.0)
    loop._process_commands()
    passed.append(check("...listed at last: closed, reported, done",
                        (broker.positions, any("closed 1 position(s)" in m for m in sent), supabase.pending[0]["status"]),
                        ([], True, "processed")))
    loop, broker, supabase, sent, evaluated = build()
    supabase.trades = [{"mt5_ticket": "5", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "EURUSD"}]
    supabase.pending.append({"id": 12, "command_type": "emergency_close_all", "status": "pending"})
    loop._process_commands()
    loop._close_all["since"] -= loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS + 1
    loop._process_commands()
    passed.append(check("...never listed: after ten minutes it stops and names what it could not confirm",
                        (any("NOT CONFIRMED: EURUSD #5" in m for m in sent), supabase.pending[0]["status"]), (True, "processed")))
    loop, broker, supabase, sent, evaluated = build()
    def shut():
        raise MarketDataUnavailable("the broker's clock cannot be measured yet.")
    broker.get_open_positions = shut
    loop._emergency_close_all()
    passed.append(check("the market is shut: it says nothing was closed AND that the engine is now paused, and the dashboard hears",
                        (loop._paused, any("did NOT run" in m and "PAUSED" in m for m in sent), supabase.heartbeats),
                        (True, True, 1)))

    print("\nan order's answer: a definite no, or an unknown")
    mt5_mod = broker_mod.mt5
    keep = {name: getattr(mt5_mod, name) for name in ("symbol_info_tick", "order_send", "last_error")}
    sender = MT5BrokerAdapter.__new__(MT5BrokerAdapter)
    def outcome(result):
        mt5_mod.order_send = lambda request: result
        try:
            sender.place_order("EURUSD", Direction.LONG, 0.01, 1.09, 1.12)
        except Exception as exc:
            return "refused" if isinstance(exc, OrderRefused) else "unknown"
    try:
        mt5_mod.symbol_info_tick = lambda symbol: types.SimpleNamespace(ask=1.1, bid=1.1)
        mt5_mod.last_error = lambda: (-10005, "IPC timeout")
        answers = {code: outcome(types.SimpleNamespace(retcode=code, comment="", price=0, order=1)) for code in
                   (10006, 10014, 10016, 10018, 10019, 10008, 10010, 10011, 10012, 10031)}
        passed.append(check("rejected, bad volume, bad stops, market closed, no money: a definite no",
                            {answers[c] for c in (10006, 10014, 10016, 10018, 10019)}, {"refused"}))
        passed.append(check("placed, partly filled, processing error, timed out, connection lost, or no answer: unknown",
                            {answers[c] for c in (10008, 10010, 10011, 10012, 10031)} | {outcome(None)}, {"unknown"}))
        mt5_mod.symbol_info_tick = lambda symbol: None
        passed.append(check("no price to send with: nothing was sent, a definite no", outcome(None), "refused"))
    finally:
        for name, fn in keep.items():
            setattr(mt5_mod, name, fn)

    print("\nan MT5 read that FAILED is not an empty answer")
    mt5 = broker_mod.mt5
    saved = {name: getattr(mt5, name) for name in ("positions_get", "history_deals_get", "last_error")}
    adapter = MT5BrokerAdapter.__new__(MT5BrokerAdapter)
    adapter._to_utc = lambda t: datetime.fromtimestamp(t, UTC)

    def raised(fn):
        try:
            return fn()
        except MT5ConnectionError as exc:
            return f"raised: {exc}"

    try:
        mt5.positions_get = lambda *a, **k: None
        mt5.last_error = lambda: (-10001, "IPC send failed")
        passed.append(check("positions_get() -> None after an IPC stall: raises (was: 'no positions')",
                            raised(adapter.get_open_positions), "raised: positions_get() failed: [-10001] IPC send failed"))
        mt5.last_error = lambda: (1, "Success")
        passed.append(check("None with MT5 reporting success: genuinely empty", raised(adapter.get_open_positions), []))
        mt5.positions_get = lambda *a, **k: ()
        passed.append(check("an empty tuple: no positions", raised(adapter.get_open_positions), []))

        mt5.history_deals_get = lambda *a, **k: None
        mt5.last_error = lambda: (-10005, "IPC timeout")
        passed.append(check("history_deals_get() -> None after a timeout: raises (was: 'no losses today')",
                            raised(adapter._daily_stats), "raised: history_deals_get() failed: [-10005] IPC timeout"))
        mt5.last_error = lambda: (-4, "Not found")
        passed.append(check("None with 'not found': no deals today", raised(adapter._daily_stats), (0.0, 0)))
        mt5.history_deals_get = lambda *a, **k: ()
        passed.append(check("an empty tuple: no deals today", raised(adapter._daily_stats), (0.0, 0)))
        now_ts = datetime.now(UTC).timestamp()
        loss = types.SimpleNamespace(entry=mt5.DEAL_ENTRY_OUT, time=now_ts, profit=-5.0, swap=0.0, commission=-0.2)
        mt5.history_deals_get = lambda *a, **k: (loss, loss)
        passed.append(check("real deals still count: two losses, -$10.40", raised(adapter._daily_stats), (-10.4, 2)))
        # USDCHF, 2026-12-17: gross -42.39, commission -1.51 on the way in and again on the way out = -45.41
        way_in = types.SimpleNamespace(entry=0, time=now_ts, profit=0.0, swap=0.0, commission=-1.51, position_id=77)
        way_out = types.SimpleNamespace(entry=mt5.DEAL_ENTRY_OUT, time=now_ts, profit=-42.39, swap=0.0,
                                        commission=-1.51, position_id=77)
        still_open = types.SimpleNamespace(entry=0, time=now_ts, profit=0.0, swap=0.0, commission=-0.5, position_id=78)
        deposit = types.SimpleNamespace(entry=0, time=now_ts, profit=330.0, swap=0.0, commission=0.0, position_id=0)
        mt5.history_deals_get = lambda *a, **k: (way_in, way_out, still_open, deposit)
        pnl, losses = raised(adapter._daily_stats)
        passed.append(check("both sides of the commission count (-$45.41, was -$43.90); a deposit and an open trade do not",
                            (round(pnl, 2), losses), (-45.41, 1)))
    finally:
        for name, fn in saved.items():
            setattr(mt5, name, fn)

    print("\na pass that cannot read the book does not trade on an empty one")
    loop, broker, supabase, sent, evaluated = build(max_concurrent_trades=1)
    broker.positions = [position("41", "GBPUSD")]
    supabase.trades = [{"mt5_ticket": "41", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "GBPUSD"}]
    broker.fail_positions = True  # account state reads; the position list does not
    loop._refresh_market_data_and_evaluate()
    passed.append(check("nothing evaluated, no order sent", (evaluated, broker.orders), ([], 0)))
    passed.append(check("the open trade row is untouched (it used to be written CLOSED with no result)",
                        (supabase.trades[0]["status"], supabase.updates), ("OPEN", [])))
    is_open = loop_mod.market_hours.is_open
    try:
        loop_mod.market_hours.is_open = lambda now: False
        for _ in range(loop_mod.SNAPSHOT_FAILURE_ALERT_PASSES + 2):
            loop._refresh_market_data_and_evaluate()
        passed.append(check("while the market is shut: logged, no Telegram (the owner's rule for outages)",
                            [m for m in sent if "ACCOUNT UNREADABLE" in m], []))
        loop_mod.market_hours.is_open = lambda now: True
        for _ in range(3):
            loop._refresh_market_data_and_evaluate()
        passed.append(check("still failing once it opens: Telegram is told once - not every pass",
                            len([m for m in sent if "ACCOUNT UNREADABLE" in m]), 1))
    finally:
        loop_mod.market_hours.is_open = is_open
    broker.fail_positions = False
    loop._last_evaluated_bar = {}
    loop._refresh_market_data_and_evaluate()
    passed.append(check("when the read comes back: said once, and the bar is evaluated",
                        (len([m for m in sent if "ACCOUNT READABLE AGAIN" in m]), evaluated), (1, ["EURUSD"])))
    passed.append(check("...against the real book: the open position fills the cap of 1, so no order",
                        (broker.orders, supabase.risk[-1]), (0, (False, "max concurrent trades reached (1)"))))

    loop, broker, supabase, sent, evaluated = build()
    broker.fail_positions_from_read = 2  # the pass's snapshot reads; the read just before the order does not
    crashed = None
    try:
        loop._refresh_market_data_and_evaluate()
    except Exception as exc:
        crashed = exc
    passed.append(check("the read fails between the snapshot and the order: the pass survives (it would have "
                        "ended the process)", type(crashed).__name__, "NoneType"))
    passed.append(check("...no order is sent blind, and the signal row says the trade does not exist",
                        (broker.orders, "ORDER NOT PLACED: positions could not be read" in supabase.risk[-1][1]),
                        (0, True)))
    passed.append(check("...and Telegram is told", any("positions could not be read just before the order" in m
                                                       for m in sent), True))

    print("\nan order that failed may have filled: it is looked for, not forgotten")
    loop, broker, supabase, sent, evaluated = build()
    def fills_but_times_out(symbol, lots, stop):
        broker.positions.append(position("9100", symbol, stop))
        broker.positions[-1].lot_size = 0.04  # and only in part: 0.04 of 0.07 lots
        broker.fail_positions = True          # and MT5 then stops answering
        raise MT5ConnectionError("order returned nothing from MT5: [-10005] IPC timeout")
    broker.on_order = fills_but_times_out
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the alert says UNCERTAIN and that it MAY have filled, not REJECTED",
                        [m.splitlines()[0] for m in sent if "it MAY have filled" in m], ["⚠️ ORDER UNCERTAIN  ·  EURUSD LONG"]))
    passed.append(check("...no trades row yet", supabase.trades, []))
    broker.on_order, broker.fail_positions = None, False
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the next pass finds it, records it at its real size, and gives it its owner",
                        ([(t["mt5_ticket"], t["lot_size"], t["signal_id"]) for t in supabase.trades],
                         loop._ticket_owner.get("9100")), ([("9100", 0.04, 1)], "london_breakout_v1")))
    passed.append(check("...says so, and does not also call it a stranger's",
                        (len([m for m in sent if "had filled - recovered as ticket 9100" in m]),
                         [m for m in sent if "NOT THE ENGINE'S" in m]), (1, [])))
    loop, broker, supabase, sent, evaluated = build()
    def refused(symbol, lots, stop):
        raise MT5OrderRefused("order refused: not enough money (retcode 10019)")
    broker.on_order = refused
    loop._refresh_market_data_and_evaluate()
    passed.append(check("a definite refusal: reported as one, and not looked for",
                        ([m.splitlines()[0] for m in sent if "not enough money" in m], loop._unconfirmed_orders),
                        (["⚠️ ORDER REJECTED  ·  EURUSD LONG"], ())))
    broker.positions = [position("6001", "EURUSD")]  # the owner now opens the same trade by hand
    loop._refresh_market_data_and_evaluate()
    passed.append(check("...so the same trade opened by hand a minute later stays the owner's",
                        (supabase.trades, len([m for m in sent if "NOT THE ENGINE'S  ·  EURUSD" in m])), ([], 1)))

    print("\nafter an order with an unknown outcome, nothing else opens until the book is read again")
    loop, broker, supabase, sent, evaluated = build(symbols=("USDCHF", "CHFJPY", "EURGBP"))
    def times_out_and_fills(symbol, lots, stop):
        broker.on_order = None
        broker.hidden = position("9200", symbol, stop)  # filled, and not listed yet
        raise MT5ConnectionError("order returned nothing from MT5: [-10005] IPC timeout")
    broker.on_order = times_out_and_fills
    loop._refresh_market_data_and_evaluate()
    passed.append(check("USDCHF times out: CHFJPY and EURGBP are left for the next pass (they used to be traded on the "
                        "same bar, past the cap and the budget)", (evaluated, broker.orders), (["USDCHF"], 0)))
    broker.positions.append(broker.hidden)
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the next pass finds the fill first, then fills the cap of 2 - and no further",
                        ([p.symbol for p in broker.positions], supabase.risk[-1]),
                        (["USDCHF", "CHFJPY"], (False, "max concurrent trades reached (2)"))))

    print("\nMT5 lists nothing while the record has a trade open: that is not a flat account")
    loop, broker, supabase, sent, evaluated = build(symbols=("USDCAD", "EURUSD"))
    held = position("71", "USDCAD")
    supabase.trades = [{"mt5_ticket": "71", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "USDCAD"}]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("an empty list with success (a terminal still syncing): the pass trades nothing",
                        (evaluated, broker.orders), ([], 0)))
    broker.positions = [held]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("listed again: USDCAD is not doubled, EURUSD trades, and the ticket is no longer in doubt",
                        ([p.symbol for p in broker.positions], loop._unresolved_closes), (["USDCAD", "EURUSD"], {})))
    limit = loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS
    loop, broker, supabase, sent, evaluated = build()
    supabase.trades = [{"mt5_ticket": "71", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "USDCAD"}]
    loop._refresh_market_data_and_evaluate()
    loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS = 0
    try:
        loop._refresh_market_data_and_evaluate()
    finally:
        loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS = limit
    passed.append(check("one lost row does not stop the account for good: after ten minutes and an alert it trades",
                        broker.orders, 1))

    print("\na trade whose row could not be written is still the engine's")
    loop, broker, supabase, sent, evaluated = build(symbols=("USDCHF", "CHFJPY"), max_concurrent_trades=1)
    supabase.fail_trade_insert = True
    loop._refresh_market_data_and_evaluate()
    passed.append(check("opened, not saved: said so, and it promises only what is true",
                        any("NOT RECORDED  ·  USDCHF" in m and "tries again every minute" in m for m in sent), True))
    loop._last_evaluated_bar = {}
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the next pass still counts it against the cap of 1, and does not call it a stranger's",
                        (broker.orders, [m for m in sent if "NOT THE ENGINE'S" in m]), (1, [])))
    passed.append(check("...and the loss budget knows the record is incomplete", loop._lifetime_pnl(), None))
    supabase.fail_trade_insert = False
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the database takes writes again: saved once, and said",
                        ([t["symbol"] for t in supabase.trades], loop._unsaved_trades,
                         len([m for m in sent if "RECORDED  ·  USDCHF" in m and m.startswith("✅")])), (["USDCHF"], {}, 1)))
    loop, broker, supabase, sent, evaluated = build()
    supabase.lose_insert_answer = True
    loop._refresh_market_data_and_evaluate()
    supabase.lose_insert_answer = False
    loop._refresh_market_data_and_evaluate()
    passed.append(check("a write that landed but was never confirmed is not written twice",
                        (len(supabase.trades), loop._unsaved_trades), (1, {})))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=2))
    broker.positions = [position("88", "EURUSD")]  # opened on this bar; its row was never written; then a restart
    loop._refresh_market_data_and_evaluate()
    passed.append(check("...and a restart does not enter that bar again: the position itself is the evidence",
                        (broker.orders, supabase.risk[0][1]),
                        (0, "a position opened on this bar is already at the broker (ticket 88)")))

    print("\nthe first pass after a start knows whose positions are open, or does not trade")
    loop, broker, supabase, sent, evaluated = build(symbols=("USDCAD", "EURUSD"))
    broker.positions = [position("71", "USDCAD")]
    supabase.trades = [{"mt5_ticket": "71", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "USDCAD"}]
    supabase.fail_open_read = 2  # both reads of the first pass
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the trades table cannot be read on the first pass: nothing is evaluated", evaluated, []))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("a minute later it can: USDCAD is known to be held, EURUSD trades",
                        [p.symbol for p in broker.positions], ["USDCAD", "EURUSD"]))
    loop, broker, supabase, sent, evaluated = build(live=True)
    broker.positions = [position("555", "XAUUSD")]
    loop._refresh_market_data_and_evaluate()
    loop._refresh_market_data_and_evaluate()
    passed.append(check("a live position with no trades row (opened by hand): said once, not every minute",
                        len([m for m in sent if "NOT THE ENGINE'S  ·  XAUUSD LONG" in m]), 1))
    loop, broker, supabase, sent, evaluated = build(live=False)
    broker.positions = [position("555", "XAUUSD")]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("...and never on the lab", [m for m in sent if "NOT THE ENGINE'S" in m], []))
    loop, broker, supabase, sent, evaluated = build(live=True)
    broker.positions = [position("556", "XAUUSD", stop=None)]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("one with NO stop: says the engine will open nothing until it has one - and that is what happens",
                        (any("NO STOP" in m and "opens nothing until" in m for m in sent), broker.orders), (True, 0)))

    print("\na trade is closed only on a closing deal")
    row = {"mt5_ticket": "77", "status": "OPEN", "strategy_name": "london_breakout_v1", "symbol": "GBPUSD",
           "direction": "LONG", "entry_price": 1.3, "initial_stop_loss": 1.299, "stop_loss": 1.299,
           "opened_at": (datetime.now(UTC) - timedelta(minutes=20)).isoformat()}
    loop, broker, supabase, sent, evaluated = build()
    supabase.trades = [dict(row)]
    loop._account_label = lambda: "LIVE"
    loop._reconcile_closed_trades(open_positions=[])
    passed.append(check("gone from the position list, no closing deal: the row stays OPEN, nothing is written",
                        (supabase.trades[0]["status"], supabase.updates), ("OPEN", [])))
    alert_after = loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS
    loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS = 0
    # On a clock that has not moved since the row was first seen: Windows' moves
    # in 15ms steps on Python 3.12, which is how GitHub found this and this
    # machine (3.13) did not.
    real_clock, seen_at = loop_mod.time.monotonic, loop._unresolved_closes["77"]
    loop_mod.time.monotonic = lambda: seen_at
    try:
        loop._reconcile_closed_trades(open_positions=[])
        loop._reconcile_closed_trades(open_positions=[])
    finally:
        loop_mod.time.monotonic = real_clock
        loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS = alert_after
    passed.append(check("still unresolved past the limit: one alert, not one per pass",
                        len([m for m in sent if "CLOSE NOT CONFIRMED  ·  GBPUSD" in m]), 1))
    broker.get_closed_position_breakdown = lambda ticket: ClosedTradePnl(
        -3.55, -0.36, 0.0, exit_price=1.299, exit_how="sl", exit_time=datetime.now(UTC))
    loop._reconcile_closed_trades(open_positions=[])
    passed.append(check("the deal arrives: closed with its real result",
                        (supabase.trades[0]["status"], round(supabase.trades[0]["realized_pnl"], 2)), ("CLOSED", -3.91)))
    passed.append(check("...and it is no longer tracked as unresolved", loop._unresolved_closes, {}))

    print("\na signal is acted on within minutes of its bar closing, or not at all")
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(seconds=8))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("8 seconds after the close (the normal case): traded", broker.orders, 1))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=4))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("4 minutes after (one or two missed passes): still traded", broker.orders, 1))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=41))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("41 minutes after (a restart mid-hour): NOT traded", broker.orders, 0))
    passed.append(check("...recorded as fired and refused, with the reason",
                        (supabase.risk[0][0], supabase.risk[0][1].startswith("stale signal: its bar closed 41 min ago")),
                        (False, True)))
    passed.append(check("...and no AI review is queued for a trade that will not exist", loop._pending_reviews, []))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=41), live=False)
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the lab is held to it too (the criterion is the clock, not the outcome)", broker.orders, 0))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=41), max_signal_age_seconds=0)
    loop._refresh_market_data_and_evaluate()
    passed.append(check("switched off (0): the old behaviour", broker.orders, 1))

    for hours, name in ((1, "an hour ahead (a missed clock change)"), (31, "31 hours ahead (September 2026)")):
        loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(hours=-hours))
        loop._refresh_market_data_and_evaluate()
        passed.append(check(f"a broker clock {name}: bars from the future are not traded",
                            (broker.orders, supabase.risk[0][1].startswith("broker clock looks wrong")), (0, True)))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(hours=1, seconds=5))
    loop._refresh_market_data_and_evaluate()
    passed.append(check("a broker clock an hour behind: its bars look stale, so they are not traded either", broker.orders, 0))

    print("\na restart does not trade the same bar twice")
    just_now = (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
    closed_row = {"mt5_ticket": "88", "status": "CLOSED", "symbol": "EURUSD", "strategy_name": "london_breakout_v1",
                  "opened_at": just_now, "realized_pnl": -5.0}
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=2))
    supabase.trades = [dict(closed_row)]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("opened on this bar and already stopped out, then a restart: not entered again",
                        (broker.orders, supabase.risk[0][1]),
                        (0, "already traded on this bar before the restart (ticket 88)")))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=2))
    supabase.trades = [{**closed_row, "opened_at": (datetime.now(UTC) - timedelta(hours=1, minutes=1)).isoformat()}]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the last trade was on an earlier bar: this one is traded", broker.orders, 1))
    loop, broker, supabase, sent, evaluated = build(bar_closed_ago=timedelta(minutes=2))
    supabase.fail_already_traded = True
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the table cannot be read just after a start: not traded on a guess", broker.orders, 0))

    print("\nguard 2 (accounts.enabled) binds on a running engine")
    settings = Settings(_env_file=None, live_trading_enabled=True, account_key="icmarkets-live")
    registry = FakeRegistry()
    gate = StrategyGate(registry, settings)
    known = ["london_breakout_v1"]
    passed.append(check("enabled: the strategy is eligible", gate.gate(known, force=True).eligible,
                        frozenset({"london_breakout_v1"})))
    registry.tables["accounts"][0]["enabled"] = False
    blocked = gate.gate(known, force=True)
    passed.append(check("accounts.enabled set to false: blocked on the next read, no restart",
                        (blocked.eligible, blocked.account_block), (frozenset(), "account 'icmarkets-live' is disabled")))
    registry.tables["accounts"][0]["enabled"] = True
    passed.append(check("...and re-enabling works the same way", gate.gate(known, force=True).account_block, None))
    original = registry.select
    registry.select = lambda table, filters: (_ for _ in ()).throw(RuntimeError("503")) if table == "accounts" \
        else original(table, filters)
    passed.append(check("the accounts row cannot be read: everything blocked, not 'assume enabled'",
                        "refusing to trade blind" in (gate.gate(known, force=True).account_block or ""), True))
    registry.select = original

    print("\na change to who may trade, or how much, is announced")
    registry = FakeRegistry()
    gate = StrategyGate(registry, settings)
    gate.gate(known, force=True)
    passed.append(check("the first read announces nothing", gate.pop_changes(), []))
    gate.gate(known, force=True)
    passed.append(check("an unchanged read announces nothing", gate.pop_changes(), []))
    registry.tables["strategy_accounts"][0]["symbol_risk_pct"] = {"USDCAD": 7, "NZDUSD": 6}
    gate.gate(known, force=True)
    passed.append(check("per-pair risk raised (the 2026-11-19 edit): one line per pair",
                        gate.pop_changes(), ["london_breakout_v1: NZDUSD risk strategy default -> 6%",
                                             "london_breakout_v1: USDCAD risk strategy default -> 7%"]))
    passed.append(check("...and each change is reported once", gate.pop_changes(), []))
    registry.tables["strategy_accounts"][0]["risk_pct"] = 0.75
    registry.tables["strategy_accounts"][0]["symbol_risk_pct"] = {"NZDUSD": 6}
    gate.gate(known, force=True)
    passed.append(check("risk lowered and a pair removed",
                        gate.pop_changes(), ["london_breakout_v1: risk 2% -> 0.75%",
                                             "london_breakout_v1: USDCAD risk 7% -> strategy default"]))
    registry.tables["strategy_accounts"][0]["enabled"] = False
    gate.gate(known, force=True)
    passed.append(check("switched off", gate.pop_changes(),
                        ["london_breakout_v1: no longer trades here (disabled (manual toggle off))"]))
    registry.tables["strategy_accounts"][0]["enabled"] = True
    gate.gate(known, force=True)
    passed.append(check("switched on", gate.pop_changes(), ["london_breakout_v1: NOW ELIGIBLE to trade here"]))
    registry.tables["strategy_accounts"][0]["symbol_risk_pct"] = {"NZDUSD": 6, "USDCAD": 7}
    gate.gate(known, force=True)
    gate.pop_changes()
    reads = registry.select
    for broken in ("accounts", "strategy_accounts"):
        registry.select = lambda table, filters, broken=broken: (
            (_ for _ in ()).throw(RuntimeError("503")) if table == broken else reads(table, filters))
        blocked = gate.gate(known, force=True)
        registry.select = reads
        gate.gate(known, force=True)
        passed.append(check(f"Supabase down for one read of {broken}: blocked meanwhile, and NOTHING announced "
                            "(it used to read as ten changes to live risk, twice)",
                            (blocked.eligible, blocked.readable, gate.pop_changes()), (frozenset(), False, [])))
    registry.tables["accounts"][0]["enabled"] = False
    gate.gate(known, force=True)
    passed.append(check("the account switched off: one line, not one per setting",
                        gate.pop_changes(), ["account: account 'icmarkets-live' is disabled"]))
    registry.tables["strategy_accounts"][0]["risk_pct"] = 2.0
    gate.gate(known, force=True)
    registry.tables["accounts"][0]["enabled"] = True
    gate.gate(known, force=True)
    passed.append(check("switched back on: says so, and reports the risk edited while it was off",
                        gate.pop_changes(), ["account: no longer blocked", "london_breakout_v1: risk 0.75% -> 2%"]))
    first = StrategyGate(registry, settings)
    registry.select = lambda table, filters: (_ for _ in ()).throw(RuntimeError("503"))
    first.gate(known, force=True)
    registry.select = reads
    first.gate(known, force=True)
    passed.append(check("Supabase down at start-up: its first good read is not a list of changes", first.pop_changes(), []))
    passed.append(check("diff_gates is pure: identical gates differ in nothing",
                        diff_gates(Gate(frozenset({"a"}), {}, None, {"a": 1.0}, {"a": {"X": 2.0}}),
                                   Gate(frozenset({"a"}), {}, None, {"a": 1.0}, {"a": {"X": 2.0}})), []))

    loop, broker, supabase, sent, evaluated = build()
    loop._gate.pop_changes = lambda: ["london_breakout_v1: USDCAD risk 0.75% -> 7%"]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the live engine sends it to Telegram",
                        [m for m in sent if "SETTINGS CHANGED" in m],
                        ["⚙️ SETTINGS CHANGED\nLIVE\nlondon_breakout_v1: USDCAD risk 0.75% -> 7%"]))
    loop, broker, supabase, sent, evaluated = build(live=False)
    loop._gate.pop_changes = lambda: ["ema_trend_v1: no longer trades here (retired)"]
    loop._refresh_market_data_and_evaluate()
    passed.append(check("the lab logs it and stays quiet (its toggles move no money)",
                        [m for m in sent if "SETTINGS CHANGED" in m], []))

    print("\nREADY needs a passed backtest screen as well as the demo verdict")
    lucky = TradeStats(trades_count=120, wins=60, losses=60, win_rate=50.0, expectancy_r=0.30, ci_low=0.05,
                       ci_high=0.55, profit_factor=1.6, avg_win_r=1.4, avg_loss_r=-1.1, max_drawdown_r=6.0,
                       longest_loss_streak=5, total_net_pnl=36.0)
    verdict, reason = classify(lucky, Settings(_env_file=None))
    passed.append(check("120 demo trades with a CI above zero: READY on the demo evidence alone", verdict, READY))
    screens = load_screens()
    capped, why = apply_screen(verdict, reason, screens.get("london_breakout_v1"))
    passed.append(check("london_breakout_v1's backtest failed: capped at 'almost ready', and it says why",
                        (capped, "this strategy's FAILED (research-log 2026-12-26" in why), (ALMOST_READY, True)))
    passed.append(check("a strategy never screened is capped too",
                        apply_screen(verdict, reason, screens.get("ema_trend_v1"))[0], ALMOST_READY))
    passed.append(check("...as is one with no entry at all", apply_screen(verdict, reason, None)[0], ALMOST_READY))
    passed.append(check("a passed screen lets the demo verdict stand",
                        apply_screen(verdict, reason, {"status": "passed", "ref": "x"}), (READY, reason)))
    passed.append(check("it can only lower: a passed screen promotes nothing by itself",
                        (apply_screen(NOT_READY, "r", {"status": "passed"}), apply_screen(ALMOST_READY, "r", None)),
                        ((NOT_READY, "r"), (ALMOST_READY, "r"))))
    passed.append(check("no strategy is recorded as passed today (nothing has passed a screen)",
                        [name for name, entry in screens.items() if entry.get("status") == "passed"], []))
    passed.append(check("a missing screens file means nothing has passed", load_screens(tmp / "absent.yaml"), {}))
    source = (Path(__file__).resolve().parent.parent / "dashboard/src/lib/backtests.ts")
    if source.exists():  # the dashboard explains READY from its own copy
        shown = dict(re.findall(r"^  (\w+): \{ passed: (true|false),", source.read_text(encoding="utf-8"), re.M))
        passed.append(check("the dashboard's copy lists strategies, and agrees with config/screens.yaml on each",
                            (len(shown) > 0, {n: v for n, v in shown.items()
                                              if (v == "true") != (screens.get(n, {}).get("status") == "passed")}),
                            (True, {})))

    class Lab:
        def select(self, table, filters):
            if table == "trades":
                return [{"realized_pnl": 3.0 if i % 2 else -1.0, "risk_amount": 1.0, "void_reason": None}
                        for i in range(120)]
            return []

    evaluation = ReadinessEvaluator(Lab(), Settings(_env_file=None))._evaluate("london_breakout_v1", "icmarkets-demo")
    passed.append(check("through the real evaluator: a READY-grade demo record for london_breakout_v1 is 'almost ready'",
                        (evaluation.verdict, evaluation.stats.ci_low > 0), (ALMOST_READY, True)))

    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
