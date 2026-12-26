r"""Does a pair's past say anything about its next trade - and so about how much
that trade should risk? Registered in docs/research-log.md on 2026-12-27.

    .venv\Scripts\python.exe scripts\pair_risk_test.py --facts   # what was known as each trade fired (reads MT5 history)
    .venv\Scripts\python.exe scripts\pair_risk_test.py           # THE test - run it once
    .venv\Scripts\python.exe scripts\pair_risk_test.py --write   # the record the live engine starts from

Three ways to say what the next trade will make, each from trades that had ended
before it opened, all turned into a stake by the same line (engine/pair_risk.py):

  last 20     the owner's rule, taken literally: the pair's last twenty trades
  record      the pair's whole record, read by engine/pair_risk.py
  each trade  the learned filter of 2026-12-08 (nine facts about the trade, the
              same model, refitted every January), given the pair's record too

What is judged is R made per unit of risk: a rule that knows something puts more
on the trades that go on to do better. Betting less is not knowing something, so
each rule is compared with the same money spread evenly.

The trades are scripts/replay_limits.py's (--collect), less those whose
commission is 8% of their risk or more, which live refuses.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import replay_limits as rl                                                        # noqa: E402
from engine.pair_risk import TOP_PCT, Tally, ceiling_pct, outlook, risk_pct       # noqa: E402

# --- fixed by the registration ---------------------------------------------
FLOOR, BASE, TOP = 0.40, rl.BASE, TOP_PCT  # % of the account: the least, the strategy's own, the most a proven pair may earn
FEE_LIMIT = 0.08                       # live_max_commission_pct
LAST = 20                              # trades in the owner's rule
MIN_TRAIN = 1_000                      # earlier trades before a year is judged
RULES = ("last 20", "record", "each trade")
SHARE = 0.05 / len(RULES)              # three rules share the usual 5%
FACTS = rl.FOLDER / "facts"
RECORD = ROOT / "config" / "pair_record.json"


# --- the facts --------------------------------------------------------------

def collect(only: set[str]) -> int:
    """What the learned filter looks at, for every saved trade: the strategy is
    shown the same bars again and must give the same signal."""
    import backtest as bt
    from engine.core.interfaces.strategy import StrategyContext
    from engine.core.models import Direction, Timeframe
    from engine.plugins.brokers.mt5_broker import MT5BrokerAdapter
    from engine.plugins.market_data.mt5_market_data import MT5MarketDataProvider
    from engine.registry import load_plugin
    from learned_filter import FEATURES, signal_features

    settings = rl.Settings()
    strategy, broker = load_plugin("strategy", rl.STRATEGY, settings), MT5BrokerAdapter(settings)
    broker.connect()  # attaches to whatever terminal is open; reads only
    md = MT5MarketDataProvider(settings)
    bt.confirm_clock(md)
    FACTS.mkdir(parents=True, exist_ok=True)
    h1 = Timeframe.H1
    for path in sorted(rl.FOLDER.glob("*.json")):
        symbol = path.stem
        if only and symbol not in only:
            continue
        bars = md.get_history(symbol, h1, 99_999)[:-1]
        place = {b.time: i for i, b in enumerate(bars)}
        costs, facts = bt.resolve_costs(symbol), {}
        for t in json.loads(path.read_text(encoding="utf-8"))["trades"]:
            i = place[datetime.fromisoformat(t["signal"])]
            window = bars[i - bt.WINDOW[h1] : i + 1]
            signal = strategy.evaluate(StrategyContext(symbol, {h1: window}, bt.PLACEHOLDER_ACCOUNT, [], ())).signal
            if signal is None or (signal.direction == Direction.LONG) != t["long"] or signal.stop_loss != t["stop"]:
                raise SystemExit(f"STOP: {symbol} {t['signal']}: the strategy no longer gives the saved signal")
            known = signal_features(window, signal)
            known["cost_r"] = bt.cost_in_r(costs, known["_risk"])
            facts[t["signal"]] = [known[name] for name in FEATURES]
        (FACTS / path.name).write_text(json.dumps(facts), encoding="utf-8")
        print(f"{symbol}: {len(facts)} trades", flush=True)
    return 0


# --- the three rules ---------------------------------------------------------

@dataclass(frozen=True)
class Known:
    """What could be known about a trade as it opened."""
    wins: int | None       # of the pair's last LAST trades; None before it has that many
    last20: float | None   # R: that win rate, at the average win and the average other result so far
    record: float | None   # R: engine/pair_risk.py
    ceiling: float         # % the pair's record allows


def walk(trades: list[rl.Trade]) -> tuple[list[Known], dict[str, Tally]]:
    """Each trade (in order of opening) against the trades that had ended before
    it, and the book once all of them have."""
    book: dict[str, Tally] = defaultdict(Tally)
    recent: dict[str, deque] = defaultdict(lambda: deque(maxlen=LAST))
    made = {True: [0, 0.0], False: [0, 0.0]}  # winners and the rest: how many, R in all
    to_end = deque(sorted(trades, key=lambda t: t.ended))

    def settle(until: datetime | None) -> None:
        while to_end and (until is None or to_end[0].ended < until):
            t = to_end.popleft()
            book[t.symbol].add(t.ended, t.net)
            recent[t.symbol].append(t.net > 0)
            made[t.net > 0][0] += 1
            made[t.net > 0][1] += t.net

    out = []
    for t in trades:
        settle(t.opened)
        look = outlook(book, t.symbol, t.opened)
        last, wins, count = recent[t.symbol], None, made[True][0] + made[False][0]
        guess = (made[True][1] + made[False][1]) / count if count else None  # the average trade, until the pair has twenty
        if len(last) == LAST:
            wins = sum(last)
            rate = wins / LAST
            guess = rate * made[True][1] / made[True][0] + (1 - rate) * made[False][1] / made[False][0]
        out.append(Known(wins, guess, look.expected, ceiling_pct(look, BASE, TOP)))
    settle(None)
    return out, dict(book)


def first_year(trades: list[rl.Trade], embargo: timedelta) -> int:
    for year in range(trades[0].opened.year, trades[-1].opened.year + 1):
        if sum(t.opened < datetime(year, 1, 1, tzinfo=timezone.utc) - embargo for t in trades) >= MIN_TRAIN:
            return year
    raise SystemExit(f"fewer than {MIN_TRAIN} trades")


def each_trade(trades: list[rl.Trade], facts: np.ndarray, known: list[Known]) -> np.ndarray:
    """The learned filter's walk-forward, unchanged but for a tenth fact: what
    the pair's record says. NaN for the years before it has enough to learn from."""
    from learned_filter import EMBARGO, fit, predict

    X = np.column_stack([facts, [k.record if k.record is not None else 0.0 for k in known]])
    y = np.array([t.net for t in trades])
    out = np.full(len(trades), np.nan)
    for year in range(first_year(trades, EMBARGO), trades[-1].opened.year + 1):
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        past = np.array([t.opened < start - EMBARGO for t in trades])
        this = np.array([t.opened.year == year for t in trades])
        if this.any():
            out[this] = predict(fit(X[past], y[past]), X[this])
    return out


# --- the judgement -----------------------------------------------------------

def gain(stake: np.ndarray, net: np.ndarray) -> float:
    """R made per unit of risk, less what the same risk spread evenly makes."""
    return float((stake * net).sum() / stake.sum() - net.mean())


def judge(stake: np.ndarray, net: np.ndarray, months: np.ndarray, resamples: int = 10_000) -> dict:
    """The gain, its range (three rules sharing 5%) with whole months drawn
    again and again, both halves, and whether it passes."""
    _, month = np.unique(months, return_inverse=True)
    sums = [np.bincount(month, v) for v in (stake * net, stake, net, np.ones(len(net)))]
    pick = np.random.default_rng(20261226).integers(0, len(sums[0]), (resamples, len(sums[0])))
    made, staked, total, count = (s[pick].sum(axis=1) for s in sums)
    lo, hi = np.percentile(made / staked - total / count, (100 * SHARE / 2, 100 * (1 - SHARE / 2)))
    half = len(net) // 2
    halves = gain(stake[:half], net[:half]), gain(stake[half:], net[half:])
    return dict(gain=gain(stake, net), lo=lo, hi=hi, halves=halves, passed=bool(lo > 0 and min(halves) > 0))


def choose(verdicts: dict[str, dict]) -> str:
    """The passing rule that gains most; the pair's record if none passes."""
    passing = [name for name in RULES if verdicts[name]["passed"]]
    return max(passing, key=lambda name: verdicts[name]["gain"]) if passing else "record"


def run() -> int:
    trades, limits = rl.read()
    trades = [t for t in trades if t.commission < FEE_LIMIT]
    known, book = walk(trades)
    facts = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in FACTS.glob("*.json")}
    learned = each_trade(trades, np.array([facts[t.symbol][(t.opened - timedelta(hours=1)).isoformat()] for t in trades]), known)

    in_test = ~np.isnan(learned)
    net = np.array([t.net for t in trades])
    expects = {"last 20": [k.last20 for k in known], "record": [k.record for k in known],
               "each trade": [None if np.isnan(v) else float(v) for v in learned]}
    stake = {name: np.array([risk_pct(e, FLOOR, BASE) for e in expects[name]]) for name in RULES}
    months = np.array([f"{t.opened:%Y-%m}" for t in trades])[in_test]
    judged = [t for t, ok in zip(trades, in_test) if ok]
    print(f"{rl.STRATEGY}: {len(trades)} trades live would take, {trades[0].opened:%Y-%m} to {trades[-1].opened:%Y-%m}; "
          f"judged on the {len(judged)} from {judged[0].opened:%Y-%m}, {net[in_test].mean():+.3f}R each when staked evenly")

    print(f"\nR made per unit of risk, above staking evenly ({FLOOR:.2f}% to {BASE:.2f}% a trade; range holds three rules to 5% in all)")
    verdicts = {name: judge(stake[name][in_test], net[in_test], months) for name in RULES}
    for name, v in verdicts.items():
        s = stake[name][in_test]
        print(f"  {name:11} {v['gain']:+.4f}R  [{v['lo']:+.4f}, {v['hi']:+.4f}]  halves {v['halves'][0]:+.4f} / {v['halves'][1]:+.4f}"
              f"   average stake {s.mean():.2f}%   {'PASS' if v['passed'] else 'FAIL'}")
    print(f"  built: {choose(verdicts)}")

    ceiling = np.array([k.ceiling for k in known])
    raised = in_test & (ceiling > BASE)
    print(f"\npairs that had proven themselves (at least 100 trades, average above zero beyond chance): {raised.sum()} trades", end="")
    if raised.any():
        print(f", {net[raised].mean():+.3f}R each, on " + ", ".join(f"{s} {n}" for s, n in Counter(t.symbol for t, on in zip(trades, raised) if on).most_common()), end="")
    print(f"\n  more than {BASE}% for a proven pair: {'kept' if not raised.any() or net[raised].mean() > 0 else 'dropped'}")

    print("\nthe next trade, by how many of the pair's last 20 won")
    wins = np.array([-1 if k.wins is None else k.wins for k in known])
    for label, chosen in (("5 or fewer", (wins >= 0) & (wins <= 5)), ("6 or 7", (wins >= 6) & (wins <= 7)), ("8 or more", wins >= 8)):
        chosen = chosen & in_test
        se = net[chosen].std() / np.sqrt(chosen.sum())
        print(f"  {label:11} {chosen.sum():5} trades   {np.mean(net[chosen] > 0):.1%} won   {net[chosen].mean():+.3f}R +/- {1.96 * se:.3f}")

    print("\nas each pair stands now")
    now = max(t.ended for t in trades)
    for symbol in sorted(book, key=lambda s: -(outlook(book, s, now).expected or 0)):
        look = outlook(book, symbol, now)
        top = ceiling_pct(look, BASE, TOP)
        print(f"  {symbol}  {look.trades:5} trades  {look.wins / look.trades:4.0%} won  {look.average:+.3f}R lately  expected {look.expected:+.3f}R  "
              f"-> {risk_pct(look.expected, FLOOR, top):.2f}%")

    def staking(values) -> rl.RiskOf:
        asked = dict(zip(trades, values))
        return lambda t: float(asked[t])

    engine = rl.DefaultRiskEngine(rl.live())
    literal = [BASE if k.wins is None else FLOOR + (TOP - FLOOR) * min(1.0, max(0.0, (k.wins / LAST - 0.20) / 0.40)) for k in known]
    rows = [("set by hand: 5-7% on seven pairs, 0.75% on the rest", engine, rl.by_pair(rl.PER_PAIR)),
            ("0.75% on every trade", engine, rl.by_pair({})),
            ("0.40% on every trade", engine, lambda t: FLOOR),
            ("last 20: 0.40% at 20% won, up to 3% at 60% won", engine, staking(literal)),
            *((f"{name}: 0.40% to 0.75%", engine, staking(stake[name])) for name in RULES)]
    if raised.any():
        rows.append(("record, and more for a proven pair", engine,
                     staking([risk_pct(k.record, FLOOR, k.ceiling) for k in known])))
    rl.print_years(trades, limits, rows, since=judged[0].opened.replace(day=1, hour=0))
    return 0


def write() -> int:
    """The record every pair starts from on live: the same trades, added up."""
    from engine.plugins.brokers.mt5_broker import COMMISSION_PER_LOT_ROUNDTURN

    trades, _ = rl.read()
    _, book = walk([t for t in trades if t.commission < FEE_LIMIT])
    until = max(t.ended for t in trades) + timedelta(hours=1)
    pairs = {s: {k: (v.isoformat() if isinstance(v, datetime) else round(v, 6)) for k, v in asdict(book[s]).items()} for s in sorted(book)}
    RECORD.write_text(json.dumps({"strategy": rl.STRATEGY, "until": until.isoformat(), "fee_per_lot": COMMISSION_PER_LOT_ROUNDTURN,
                                  "fee_limit": FEE_LIMIT, "pairs": pairs}, indent=1) + "\n", encoding="utf-8")
    print(f"{RECORD.relative_to(ROOT)}: {len(pairs)} pairs, {sum(p['trades'] for p in pairs.values())} trades up to {until:%Y-%m-%d %H:%M} UTC")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--facts", action="store_true")
    p.add_argument("--only", type=lambda x: set(x.split(",")), default=set(), metavar="SYM,SYM")
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    raise SystemExit(collect(a.only) if a.facts else write() if a.write else run())
