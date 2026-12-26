r"""Exits by the clock (EngineLoop._close_due): a strategy says its trade's time
is up, and the engine closes it - paused or not, after a restart, and again
next minute if the broker says no.

    .venv\Scripts\python.exe scripts\test_timed_exit.py

The real loop on the fakes of test_engine_rails.py. No broker, no network.
"""
from __future__ import annotations

import logging
import sys
import types
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine.loop as loop_mod                                      # noqa: E402
from engine.core.interfaces.strategy import StrategyPlugin          # noqa: E402
from engine.core.models import Tick, Timeframe                      # noqa: E402
from engine.gating import Gate                                      # noqa: E402
from test_engine_rails import build, check, position                # noqa: E402

NAME = "london_breakout_v1"
DUE = "held one session"


def holding(*positions, due=lambda p: True, **over):
    """An engine whose strategy owns `positions` and wants out of the due ones."""
    loop, broker, supabase, sent, evaluated = build(live=False, symbols=("EURUSD", "GBPUSD"), **over)
    broker.positions = list(positions)
    supabase.trades = [{"mt5_ticket": p.id, "status": "OPEN", "strategy_name": NAME, "symbol": p.symbol}
                       for p in positions]
    asked = []

    def exit_reason(p, candles):
        asked.append((p.id, tuple(candles)))
        return DUE if due(p) else None
    loop._engine.strategies[0].exit_reason = exit_reason
    return loop, broker, supabase, sent, evaluated, asked


def main() -> int:
    logging.disable(logging.CRITICAL)
    passed = []

    def ok(label, got, want):
        passed.append(check(label, got, want))

    print("when it is due")
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"))
    loop._refresh_market_data_and_evaluate()
    ok("the position is closed, and its strategy was shown its symbol's candles",
       (broker.positions, asked), ([], [("1", loop_mod.CONTEXT_TIMEFRAMES)]))
    ok("nothing is opened in the same pass: its result is not in the limits yet", (broker.orders, evaluated), (0, []))
    supabase.trades[0]["status"] = "CLOSED"
    loop._refresh_market_data_and_evaluate()
    ok("the next pass trades as usual, the same symbol included", (broker.orders, evaluated), (2, ["EURUSD", "GBPUSD"]))

    print("when it is not")
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"), due=lambda p: False)
    loop._refresh_market_data_and_evaluate()
    ok("asked, and left alone", (len(asked), [p.id for p in broker.positions if p.id == "1"]), (1, ["1"]))
    ok("the rest of the pass goes on", evaluated, ["EURUSD", "GBPUSD"])

    print("what must not stop it")
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"))
    loop._paused = True
    loop._refresh_market_data_and_evaluate()
    ok("a pause: closed, and nothing opened", (broker.positions, broker.orders), ([], 0))
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"))
    loop._gate.gate = lambda known, force=False: Gate(frozenset(), {NAME: "disabled"}, None)
    loop._refresh_market_data_and_evaluate()
    ok("the strategy switched off while it holds: closed all the same", broker.positions, [])
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"))
    loop._ticket_owner = {}  # a fresh process: ownership comes from the trades table
    loop._refresh_market_data_and_evaluate()
    ok("a restart: closed on the first pass", broker.positions, [])

    print("what it must not touch")
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"), position("2", "GBPUSD"))
    supabase.trades[0]["strategy_name"] = "ema_trend_v1"
    supabase.trades.pop(1)
    loop._refresh_market_data_and_evaluate()
    ok("another strategy's position, and one opened by hand", (asked, sorted(p.id for p in broker.positions)[:2]), ([], ["1", "2"]))

    print("when the broker refuses")
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"))
    broker.fail_close = {"1"}
    loop._refresh_market_data_and_evaluate()
    ok("still held, still counted, no message yet - and other symbols still trade",
       ([p.id for p in broker.positions if p.id == "1"], [m for m in sent if "STILL OPEN" in m], evaluated), (["1"], [], ["EURUSD", "GBPUSD"]))
    limit = loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS
    loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS = 0
    try:
        loop._refresh_market_data_and_evaluate()
        loop._refresh_market_data_and_evaluate()
    finally:
        loop_mod.UNRESOLVED_CLOSE_ALERT_SECONDS = limit
    told = [m for m in sent if "STILL OPEN" in m]
    ok("still refused past the limit: said once, with what is due and why it failed",
       (len(told), DUE in told[0] if told else None, "market closed" in told[0] if told else None), (1, True, True))
    broker.fail_close = set()
    loop._refresh_market_data_and_evaluate()
    ok("accepted on a later pass: closed", [p.id for p in broker.positions if p.id == "1"], [])

    print("a strategy that cannot answer")
    loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"))

    def broken(p, candles):
        raise ValueError("bad session table")
    loop._engine.strategies[0].exit_reason = broken
    loop._refresh_market_data_and_evaluate()
    ok("the position stays behind its stop and the pass goes on", ([p.id for p in broker.positions if p.id == "1"], evaluated), (["1"], ["EURUSD", "GBPUSD"]))

    print("stops")

    def managed(allowed: bool, record_read: bool = True):
        loop, broker, supabase, sent, evaluated, asked = holding(position("1", "EURUSD"), due=lambda p: False)
        loop._engine.strategies[0].manage_stops = allowed
        loop._engine.market_data.get_latest_tick = lambda s: Tick(s, position("x").opened_at, 1.1012, 1.1012)
        broker.modify_position = lambda ticket, stop_loss=None, take_profit=None: replace(broker.positions[0], stop_loss=stop_loss)
        loop._ticket_owner, loop._owners_loaded = ({"1": NAME}, True) if record_read else ({}, False)
        moved = []
        loop._on_stop_moved = lambda before, after: moved.append(after.stop_loss)
        loop._manage_open_positions()
        return moved
    ok("a strategy that manages its own: its stop is not moved at +1.2R", managed(False), [])
    ok("...nor after a restart, before the record says whose position it is", managed(False, record_read=False), [])
    ok("every other: moved to entry, as before", managed(True), [1.1])
    ok("...after a restart too", managed(True, record_read=False), [1.1])

    print("the default")

    class Plain(StrategyPlugin):
        name, required_timeframes, instruments = "plain", (Timeframe.H1,), ("EURUSD",)

        def evaluate(self, context):
            raise NotImplementedError
    ok("a strategy that says nothing about exits has none, and its stops are managed",
       (Plain().exit_reason(position("1"), {}), Plain.manage_stops), (None, True))

    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
