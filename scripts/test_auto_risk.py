r"""The live engine sets each pair's risk itself (engine/auto_risk.py), and what
cannot be read never makes a trade bigger.

    .venv\Scripts\python.exe scripts\test_auto_risk.py

The real loop, gate, risk engine and starting record, against a stand-in
database. No broker, no network.
"""
from __future__ import annotations

import json
import logging
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pair_risk_test as tested                                                    # noqa: E402
from engine.auto_risk import RECORD_PATH, AutoRisk, load_start                      # noqa: E402
from engine.config import PluginConfig, Settings                                   # noqa: E402
from engine.core.models import AccountState, ClosedTradePnl, Direction, Signal, Timeframe  # noqa: E402
from engine import gating                                                           # noqa: E402
from engine.gating import parse_symbol_risk                                         # noqa: E402
from engine.loop import EngineLoop                                                  # noqa: E402
from engine.pair_risk import TOP_PCT                                                # noqa: E402
from engine.plugins.risk.default_risk_engine import DefaultRiskEngine               # noqa: E402
from engine.plugins.strategies.london_breakout_v1 import LondonBreakoutStrategy     # noqa: E402
from test_engine_rails import Broker                                                # noqa: E402

UTC = timezone.utc
NAME, LIVE, DEMO = "london_breakout_v1", "auto-risk-test", "demo-test"  # never a real account key
PAIRS = LondonBreakoutStrategy.instruments
UNTIL = datetime(2026, 12, 23, 13, tzinfo=UTC)
HAND_SET = {"USDCAD": 7, "NZDUSD": 6, "USDCHF": 6, "USDJPY": 6, "GBPJPY": 5, "EURJPY": 5, "CHFJPY": 5}
RESULTS: list[bool] = []
TMP = Path(tempfile.mkdtemp(prefix="auto-risk-"))


def check(label: str, got, want=True) -> None:
    ok = got == want
    RESULTS.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")


class Database:
    """PostgREST as the engine uses it: eq., gt., order, limit, offset."""

    def __init__(self, trades=(), row=None):
        self.tables = {
            "accounts": [{"key": LIVE, "label": "Live", "account_type": "live", "enabled": True},
                         {"key": DEMO, "label": "Demo", "account_type": "demo", "enabled": True}],
            "strategies": [{"name": NAME, "display_name": NAME, "readiness": "not_ready", "retired": False}],
            "strategy_accounts": [{"strategy_name": NAME, "account_key": key, "enabled": True, "live_override": key == LIVE,
                                   "risk_pct": 0.75, "symbol_risk_pct": dict(HAND_SET) if row is None else row} for key in (LIVE, DEMO)],
            "trades": [dict(t) for t in trades],
        }
        self.fail: set[str] = set()  # "select trades", "update strategy_accounts"
        self.asked = 0

    def _matching(self, table, filters):
        rows = self.tables.setdefault(table, [])
        for column, condition in filters.items():
            if column in ("select", "order", "limit", "offset"):
                continue
            how, value = condition.split(".", 1)
            if how == "eq":
                rows = [r for r in rows if str(r.get(column)) == value]
            else:
                assert how == "gt", condition
                rows = [r for r in rows if datetime.fromisoformat(r[column]) > datetime.fromisoformat(value)]
        return rows

    def select(self, table, filters):
        if f"select {table}" in self.fail:
            raise RuntimeError("503")
        self.asked += table == "trades"
        start = int(filters.get("offset", 0))
        return [dict(r) for r in self._matching(table, filters)[start : start + min(int(filters.get("limit", 1000)), 1000)]]

    def update(self, table, filters, patch):
        if f"update {table}" in self.fail:
            raise RuntimeError("503")
        for row in self._matching(table, filters):
            row.update(json.loads(json.dumps(patch)))

    def insert(self, table, rows, returning=False):
        self.tables.setdefault(table, []).extend(dict(r) for r in rows)
        return [{"id": 1}]

    def row(self, key=LIVE) -> dict:
        return next(r for r in self.tables["strategy_accounts"] if r["account_key"] == key)["symbol_risk_pct"]


def closed(symbol: str, day: int, r: float, account=LIVE, minutes=0, direction="LONG", risk=3.0, lots=0.02, **over) -> dict:
    opened = UNTIL + timedelta(days=day, minutes=minutes)
    return {"mt5_ticket": f"{symbol}-{day}-{account}", "strategy_name": NAME, "symbol": symbol, "direction": direction, "account_key": account,
            "status": "CLOSED", "opened_at": opened.isoformat(), "closed_at": (opened + timedelta(hours=3)).isoformat(),
            "entry_price": 1.1, "stop_loss": 1.099, "initial_stop_loss": 1.099, "realized_pnl": r * risk, "risk_amount": risk,
            "lot_size": lots, "void_reason": None, **over}


def starting_record(averages: dict[str, float], trades=300) -> Path:
    """Pairs that made these averages over `trades` results of +1.4R and -1R."""
    pairs = {}
    for symbol, mean in averages.items():
        wins = round(trades * (1 + mean) / 2.4)
        pairs[symbol] = {"trades": trades, "wins": wins, "weight": trades, "weight_sq": trades,
                         "total": wins * 1.4 - (trades - wins), "squares": wins * 1.96 + trades - wins, "at": UNTIL.isoformat()}
    path = TMP / f"record-{len(list(TMP.iterdir()))}.json"
    path.write_text(json.dumps({"strategy": NAME, "until": UNTIL.isoformat(), "fee_per_lot": 7.0, "fee_limit": 0.08, "pairs": pairs}), encoding="utf-8")
    return path


def settings(**over) -> Settings:
    return Settings(_env_file=None, **{**dict(test_mode=False, live_trading_enabled=True, account_key=LIVE), **over})


NOW = UNTIL + timedelta(days=60)
EVEN = starting_record({s: -0.05 for s in PAIRS})


def risks(trades=(), path=EVEN, base=0.75, database=None) -> dict[str, float]:
    auto = AutoRisk(database or Database(trades), settings(), path)
    auto.refresh(NAME, PAIRS, base, NOW)
    return auto.risks(NAME)


def engine(database, path=EVEN, **over):
    """A real EngineLoop on the live account, and what it sent to Telegram."""
    sent: list[str] = []
    s = settings(**over)
    parts = types.SimpleNamespace(
        strategies=[types.SimpleNamespace(name=NAME, instruments=PAIRS, required_timeframes=(Timeframe.H1,))],
        broker=Broker(), risk_engine=DefaultRiskEngine(s), execution_engine=None, market_data=None, ai_provider=None, news_provider=None,
        notifications=[types.SimpleNamespace(notify=lambda event: sent.append(event.message))])
    loop = EngineLoop(parts, database, s)
    loop._pause_file = None
    if loop._auto_risk is not None:
        loop._auto_risk = AutoRisk(database, s, path)
    return loop, sent


def start(loop) -> None:
    """run_forever up to its first tick."""
    def stop():
        raise KeyboardInterrupt
    loop._tick = stop
    loop.run_forever()


def asked_risk(loop, symbol: str) -> str:
    """The real route from signal to size; the reason names the % it was sized at."""
    signal = Signal(NAME, symbol, Direction.LONG, Timeframe.H1, 1.1000, 1.0990, 1.1015, "t")
    account = AccountState(balance=2000.0, equity=2000.0, margin_used=0.0, open_positions_count=0, daily_pnl=0.0, consecutive_stop_losses_today=0)
    return loop._route_through_risk_engine(NAME, signal, account, [])[1].split(" of ")[0]


def main() -> int:
    logging.disable(logging.CRITICAL)

    print("the committed starting record")
    kept = load_start(RECORD_PATH)
    check("belongs to a strategy that is loaded", kept.strategy in PluginConfig.from_yaml(RECORD_PATH.parent / "plugins.yaml").strategies)
    check("covers every pair it trades", set(kept.book), set(PAIRS))
    check("is the 5,540 trades that were tested", sum(t.trades for t in kept.book.values()), 5540)
    now_set = risks(path=RECORD_PATH)
    check("puts every pair between the smallest risk and the strategy's own", (min(now_set.values()) >= 0.40, max(now_set.values()) <= 0.75), (True, True))
    check("the engine's limits are the tested ones", (Settings(_env_file=None).live_min_risk_pct, 0.75, TOP_PCT), (tested.FLOOR, tested.BASE, tested.TOP))

    print("wins raise it, losses lower it")
    even = risks()
    won = risks([closed("USDCHF", d, 1.4) for d in range(1, 11)])
    lost = risks([closed("USDCHF", d, -1.0) for d in range(1, 11)])
    check("ten wins up, ten losses down", lost["USDCHF"] < even["USDCHF"] < won["USDCHF"])
    check("another pair hardly notices", max(abs(won["EURUSD"] - even["EURUSD"]), abs(lost["EURUSD"] - even["EURUSD"])) < 0.011)
    check("99 good trades: the strategy's own risk, whatever that is", [risks(path=starting_record({"USDCHF": 0.3}, 99), base=b)["USDCHF"] for b in (0.75, 0.6, 0.2)], [0.75, 0.6, 0.2])
    check("a pair that loses a lot: the smallest", risks(path=starting_record({"USDCHF": 0.1, "EURUSD": -0.4}, 5000))["EURUSD"], 0.4)
    best = risks(path=starting_record({"USDCHF": 0.25, **{s: -0.05 for s in PAIRS if s != "USDCHF"}}, 800))
    check("a pair that has proven itself goes above it, never past 3%", (0.75 < best["USDCHF"] <= 3.0, max(v for s, v in best.items() if s != "USDCHF") <= 0.75), (True, True))

    print("which trades count")
    ten = [closed("USDCHF", d, -1.0) for d in range(1, 11)]
    twins = [closed("USDCHF", d, -0.9, account=DEMO, minutes=1) for d in range(1, 11)]
    check("the demo's copy of a live trade does not count twice", risks(twins + ten), lost)
    check("the demo's own trades count", risks([dict(t, account_key=DEMO) for t in ten]), lost)
    check("the same pair again the same day is another trade", risks(ten + [closed("USDCHF", d, -1.0, account=DEMO, minutes=60) for d in range(1, 11)])["USDCHF"] < lost["USDCHF"])
    for label, over in (("already in the starting record", dict(opened_at=(UNTIL - timedelta(hours=1)).isoformat())), ("voided", dict(void_reason="repaired")),
                        ("without a recorded risk", dict(risk_amount=None)), ("without a result", dict(realized_pnl=None)),
                        ("a fee of 8% or more, which live refuses", dict(lot_size=0.04))):
        check(f"not counted: {label}", risks([{**t, **over} for t in ten]), even)
    many = Database([closed("USDCHF", 1, 1.4 if i % 3 == 0 else -1.0, minutes=i) for i in range(2300)])
    auto = AutoRisk(many, settings(), EVEN)
    auto.refresh(NAME, PAIRS, 0.75, NOW)
    check("all of them, past the database's 1,000 a page", (auto._looks[NAME]["USDCHF"].trades, many.asked), (2600, 3))

    print("what cannot be read never makes a trade bigger")
    down = Database(ten)
    down.fail = {"select trades"}
    check("no trades to read at the start: the starting record", risks(database=down), even)
    check("a row that makes no sense: the starting record, and the engine still starts", risks(ten + [closed("USDCHF", 11, -1.0, closed_at="yesterday")]), even)
    auto = AutoRisk(database := Database(ten), settings(), EVEN)
    auto.refresh(NAME, PAIRS, 0.75, NOW)
    database.fail = {"select trades"}
    auto.refresh(NAME, PAIRS, 0.75, NOW + timedelta(hours=1))
    check("...later: the last numbers", auto.risks(NAME), lost)
    absent = AutoRisk(Database(), settings(), TMP / "absent.json")
    check("before anything is known: the smallest risk", absent.risk_pct(NAME, "USDCHF"), 0.40)
    absent.refresh(NAME, PAIRS, 0.75, NOW)
    check("no record and no trades: the smallest risk everywhere", set(absent.risks(NAME).values()), {0.40})
    warned, gating.logger = [], types.SimpleNamespace(warning=lambda *a: warned.append(a[0]), exception=lambda *a: None, info=lambda *a: None)
    check("the notes beside the numbers are not risks, nor a warning every 30 seconds",
          (parse_symbol_risk({"USDCHF": 0.41, "_record": {"USDCHF": {}}, "_at": "x"}, NAME), warned), ({"USDCHF": 0.41}, []))

    print("on the live engine")
    database = Database(ten)
    loop, sent = engine(database)
    start(loop)
    stored = database.row()
    check("the start replaces the risks set by hand", ({k: v for k, v in stored.items() if not k.startswith("_")}, stored["_record"]["USDCHF"]["trades"]), (lost, 310))
    check("...and says what is in force, once", (sum("each pair's record sets its risk, now" in m and f"{lost['USDCHF']:.2f}% (USDCHF)" in m for m in sent),
                                                 any("SETTINGS CHANGED" in m for m in sent)), (1, False))
    check("the demo's row is not touched", database.row(DEMO), HAND_SET)
    check("a signal is sized at its pair's risk", (asked_risk(loop, "USDCHF"), asked_risk(loop, "EURUSD")), (f"risking {lost['USDCHF']:.2f}%", f"risking {lost['EURUSD']:.2f}%"))
    database.tables["trades"] += [closed("USDCHF", d, -1.0, account=DEMO) for d in range(20, 40)]
    check("...worked out again just before, from what has closed since", float(asked_risk(loop, "USDCHF").split()[1][:-1]) < lost["USDCHF"])

    database.tables["trades"].append(closed("EURUSD", 50, 0, status="OPEN", closed_at=None, realized_pnl=None, mt5_ticket="77"))
    loop._engine.broker.get_closed_position_breakdown = lambda ticket: ClosedTradePnl(gross_profit=-2.9, commission=-0.1, swap=0.0)
    was = loop._auto_risk.risk_pct(NAME, "EURUSD")
    loop._reconcile_closed_trades(open_positions=[])
    after = loop._auto_risk.risk_pct(NAME, "EURUSD")
    told = next(m for m in sent if "LOSS" in m).splitlines()[-1]
    check("a loss closes: its pair's next risk is lower, stored, and on the alert",
          (after < was, database.row()["EURUSD"], told), (True, after, f"next EURUSD trade risks {after:.2f}%, down from {was:.2f}%"))

    sent.clear()
    database.tables["strategy_accounts"][0]["symbol_risk_pct"] = {"USDCAD": 7}
    loop._gate.gate([NAME], force=True)
    loop._announce_gate_changes()
    check("a risk set by hand is put back, and that is said", (database.row()["USDCAD"], sum("USDCAD risk" in m and "set back to what each pair's record gives" in m for m in sent)),
          (loop._auto_risk.risk_pct(NAME, "USDCAD"), 1))
    sent.clear()
    loop._gate.gate([NAME], force=True)
    loop._announce_gate_changes()
    check("...once", sent, [])
    database.tables["strategy_accounts"][0]["symbol_risk_pct"] = {"USDCAD": 7}
    loop._gate.gate([NAME], force=True)
    used = asked_risk(loop, "USDCAD")  # a signal comes before the edit has been announced
    loop._announce_gate_changes()
    check("...also when a trade is sized first: never at 7%, and the message still says it was put back",
          (used, sum("-> 7%" in m and "set back to what each pair's record gives" in m for m in sent)), (f"risking {loop._auto_risk.risk_pct(NAME, 'USDCAD'):.2f}%", 1))
    sent.clear()
    database.tables["strategy_accounts"][0]["risk_pct"] = 0.5
    loop._gate.gate([NAME], force=True)
    loop._announce_gate_changes()
    check("the strategy's own risk lowered by hand: obeyed at once, no pair above it, nothing 'set back'",
          (max(v for k, v in database.row().items() if not k.startswith("_")) <= 0.5, sum("risk 0.75% -> 0.5%" in m for m in sent), any("set back" in m for m in sent)), (True, 1, False))

    database = Database(ten)
    database.fail = {"update strategy_accounts"}
    loop, sent = engine(database)
    start(loop)
    check("the numbers cannot be stored: trades are sized by them all the same", asked_risk(loop, "USDCHF"), f"risking {lost['USDCHF']:.2f}%")
    database.fail = set()
    asked_risk(loop, "EURUSD")
    database.tables["strategy_accounts"][0]["risk_pct"] = 0.7  # something to announce
    loop._gate.gate([NAME], force=True)
    loop._announce_gate_changes()
    check("...and they are stored once they can be, which is not a hand edit", (database.row()["USDCHF"] < 0.75, "_at" in database.row(), any("set back" in m for m in sent)), (True, True, False))

    print("switched off, or on the lab")
    database = Database(ten, row={"USDCHF": 2})
    loop, sent = engine(database, live_auto_pair_risk=False)
    start(loop)
    check("LIVE_AUTO_PAIR_RISK=false: the row is used as it was set", (asked_risk(loop, "USDCHF"), asked_risk(loop, "EURUSD"), database.row()),
          ("risking 2.00%", "risking 0.75%", {"USDCHF": 2}))
    loop, sent = engine(database, account_key=DEMO, live_trading_enabled=False)
    start(loop)
    check("the demo engine sets nothing", (loop._auto_risk, database.row(DEMO)), (None, {"USDCHF": 2}))
    loop, sent = engine(database, account_key=DEMO, live_trading_enabled=True)  # the switch put in .env, which both engines read
    start(loop)
    check("...even with the live switch on", (loop._risk_pct_for(NAME, "USDCHF"), database.row(DEMO)), (2.0, {"USDCHF": 2}))

    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
