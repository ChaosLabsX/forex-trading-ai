r"""How a pair's record becomes the risk of its next trade (engine/pair_risk.py),
and the test that judged it (scripts/pair_risk_test.py). Made-up trades only.

    .venv\Scripts\python.exe scripts\test_pair_risk.py
"""
from __future__ import annotations

import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pair_risk_test as t                                                         # noqa: E402
from engine.pair_risk import HALF_LIFE, Tally, ceiling_pct, outlook, risk_pct      # noqa: E402

RESULTS: list[bool] = []
START = datetime(2020, 1, 6, 8, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def check(label: str, got, want=True) -> None:
    ok = got == want
    RESULTS.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")


def near(a, b, by=1e-9) -> bool:
    return a is not None and b is not None and abs(a - b) <= by


def tally(results, start=START, every=HOUR) -> Tally:
    out = Tally()
    for i, r in enumerate(results):
        out.add(start + i * every, r)
    return out


def typical(n: int, wins_in_100: int) -> list[float]:
    """n results that win +1.4R or lose 1R, evenly mixed."""
    won = lambda i: (i * wins_in_100) % 100 < wins_in_100  # noqa: E731
    return [1.4 if won(i) else -1.0 for i in range(n)]


def trade(symbol: str, opened: datetime, net: float, hours: int = 1) -> t.rl.Trade:
    return t.rl.Trade(opened, opened + (hours - 1) * HOUR, symbol, True, 1.1, 1.099, net, 0.05)


def world(edge: dict[str, float], per_pair: int, seed: int) -> list:
    """Trades that win +1.4R or lose 1R, each pair with its own true average."""
    rng, out = random.Random(seed), []
    for k, (symbol, mean) in enumerate(edge.items()):
        for i in range(per_pair):
            won = rng.random() < (1 + mean) / 2.4
            out.append(trade(symbol, START + timedelta(days=i, hours=k), 1.4 if won else -1.0))
    return sorted(out, key=lambda x: x.opened)


def main() -> int:
    print("a pair's trades, added up")
    two = Tally()
    two.add(START, -1.0)
    two.add(START + HALF_LIFE, 1.4)
    check("three years old counts half", near(two.weight, 1.5) and near(two.total, 1.4 - 0.5))
    late = Tally()
    late.add(START + HALF_LIFE, 1.4)
    late.add(START, -1.0)
    check("reported in the wrong order: the same", (round(late.weight, 9), round(late.total, 9), late.at), (1.5, 0.9, two.at))
    check("wins are trades that made money", (two.trades, two.wins), (2, 1))

    print("what to expect of its next trade")
    end = START + timedelta(days=60)
    check("nothing closed anywhere: nothing expected", outlook({}, "EURUSD", end).expected, None)
    book = {"GBPUSD": tally(typical(1000, 38))}
    everyone = outlook(book, "GBPUSD", end)
    check("a pair with no trades: what the others make", near(outlook(book, "EURUSD", end).expected, everyone.average))
    n = round(everyone.variance / 0.05**2)
    twin = {"GBPUSD": tally(typical(50_000, 38)), "EURUSD": tally(typical(n, 45))}
    look, others = outlook(twin, "EURUSD", START + timedelta(hours=50_000)), outlook(twin, "GBPUSD", START + timedelta(hours=50_000))
    check(f"after {n} trades its own record weighs as much as everyone's", 500 < n < 600 and near(look.expected, (look.average + others.average) / 2, 0.003))

    base = {"GBPUSD": tally(typical(1000, 38)), "EURUSD": tally(typical(150, 38))}

    def next_risk(*results) -> float:
        own = tally(typical(150, 38))
        for i, r in enumerate(results):
            own.add(START + timedelta(days=10, hours=i), r)
        return risk_pct(outlook({**base, "EURUSD": own}, "EURUSD", end).expected, 0.40, 0.75)

    check("a win raises the next trade's risk, a loss lowers it", next_risk(1.4) > next_risk() > next_risk(-1.0))
    check("...and a streak of five does more than one", next_risk(*[1.4] * 5) > next_risk(1.4) and next_risk(*[-1.0] * 5) < next_risk(-1.0))
    check("...but five wins move it by under a tenth of a percent", 0.0 < next_risk(*[1.4] * 5) - next_risk() < 0.10)

    print("the stake")
    check("-0.10R or worse: the floor", (risk_pct(-0.10, 0.4, 0.75), risk_pct(-0.5, 0.4, 0.75)), (0.4, 0.4))
    check("break-even or better: the strategy's own", (round(risk_pct(0.0, 0.4, 0.75), 9), round(risk_pct(0.3, 0.4, 0.75), 9)), (0.75, 0.75))
    check("half way: half way", near(risk_pct(-0.05, 0.4, 0.75), 0.575))
    check("nothing known: the floor", risk_pct(None, 0.4, 0.75), 0.4)
    check("a strategy set below the floor stays there", (risk_pct(None, 0.4, 0.2), risk_pct(0.1, 0.4, 0.2)), (0.2, 0.2))

    print("more than the strategy's own risk has to be proven")

    def ceiling(results) -> float:
        return round(ceiling_pct(outlook({"GBPUSD": tally(typical(3000, 38)), "EURUSD": tally(results)}, "EURUSD", end + timedelta(days=90)), 0.75, 3.0), 2)

    check("ninety-nine trades, two in three won: not yet", ceiling(typical(99, 66)), 0.75)
    check("the hundredth: it may risk more, up to the 3%", ceiling(typical(100, 66)), 3.0)
    check("a hundred and fifty, one in two won: chance could do that", ceiling(typical(150, 45)), 0.75)
    check("a thousand at a true +0.15R: more, by what is sure", 0.75 < ceiling(typical(1000, 48)) < 3.0)
    check("a pair that loses never", ceiling(typical(1000, 38)), 0.75)

    print("the walk: nothing is known before it has happened")
    trades = world({"EURUSD": -0.05, "GBPUSD": -0.05}, 60, seed=1)
    known, _ = t.walk(trades)
    cut = 70
    changed = trades[:cut] + [trade(x.symbol, x.opened, -x.net) for x in trades[cut:]]
    again, _ = t.walk(changed)
    check("other results later change nothing earlier", again[: cut + 1] == known[: cut + 1])
    check("...and do change what comes after", again[cut + 5 :] != known[cut + 5 :])
    slow = [trade("EURUSD", START, 1.4, hours=30), trade("EURUSD", START + 24 * HOUR, 1.4), trade("EURUSD", START + 48 * HOUR, 1.4)]
    seen, book = t.walk(slow)
    check("a trade still open is not counted; once over it is", (seen[1].record, near(seen[2].record, 1.4), book["EURUSD"].trades), (None, True, 3))
    run = [trade("EURUSD", START + i * 24 * HOUR, 1.4 if i % 3 == 0 else -1.0) for i in range(30)]
    seen, _ = t.walk(run)
    check("the last twenty are the last twenty", (seen[19].wins, seen[20].wins, seen[21].wins, seen[25].wins), (None, 7, 6, 7))
    check("...as R: 6 in 20 at +1.4 and 14 at -1", near(seen[21].last20, 0.3 * 1.4 - 0.7))

    print("the judgement")
    rng = np.random.default_rng(3)
    months = np.repeat(np.arange(120), 30)
    good = rng.random(3600) < 0.5
    net = np.where(rng.random(3600) < np.where(good, 0.45, 0.30), 1.4, -1.0)
    check("staking more on the better half gains", t.judge(np.where(good, 0.75, 0.40), net, months)["passed"])
    check("staking more on the worse half does not", t.judge(np.where(good, 0.40, 0.75), net, months)["passed"], False)
    even = t.judge(np.full(3600, 0.4), net, months)
    check("betting less, but evenly, gains nothing", (round(even["gain"], 12), even["passed"]), (0.0, False))
    check("the best that passed is built", t.choose({n: dict(passed=p, gain=g) for n, p, g in zip(t.RULES, (True, False, True), (0.01, 0.09, 0.02))}), "each trade")
    check("none passed: the pair's record", t.choose({n: dict(passed=False, gain=1.0) for n in t.RULES}), "record")

    print("pairs that truly differ are told apart")
    real = world({f"P{i:02}": m for i, m in enumerate((-0.25, -0.20, -0.15, 0.10, 0.15, 0.20))}, 700, seed=5)
    known, _ = t.walk(real)
    stake = np.array([risk_pct(k.record, t.FLOOR, t.BASE) for k in known])
    verdict = t.judge(stake[1000:], np.array([x.net for x in real])[1000:], np.array([f"{x.opened:%Y-%m}" for x in real])[1000:])
    check("the record passes there", verdict["passed"])

    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
