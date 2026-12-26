r"""The bookkeeping of scripts/replay_limits.py, on trades whose money can be
worked out by hand. The risk engine it drives is the real one. No market data.

    .venv\Scripts\python.exe scripts\test_replay_limits.py
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay_limits as r  # noqa: E402

logging.disable(logging.CRITICAL)
RESULTS: list[bool] = []
MONDAY = datetime(2026, 1, 5, 8, tzinfo=timezone.utc)
# $1 a pip at 0.01 lots, and a 10-pip stop: 0.17 lots risk $17.
LIMITS = {s: r.SymbolLimits(0.01, 100.0, 0.01, 100_000.0) for s in ("USDCAD", "EURUSD", "GBPUSD")}


def check(label: str, got, want) -> None:
    ok = got == want
    RESULTS.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")


def trade(symbol: str, day: int, hour: int, hours: int, net: float, commission: float = 0.05) -> r.Trade:
    opened = MONDAY + timedelta(days=day, hours=hour)
    return r.Trade(opened, opened + timedelta(hours=hours), symbol, True, 1.1000, 1.0990, net, commission)


def year(trades, engine=None, per_pair=None) -> tuple:
    y = r.replay(trades, LIMITS, engine or r.DefaultRiskEngine(r.live()), r.by_pair(r.PER_PAIR if per_pair is None else per_pair))
    return y.trades, round(y.result, 2), round(y.worst_day, 2), y.stopped


def main() -> int:
    r.CAPITAL, r.LOST_SO_FAR = 600.0, -66.0
    old = r.RULES[0][1]
    print("the money")
    check("USDCAD at 7% of $600, held to 3%: 0.18 lots, $18 at risk, half of it made", year([trade("USDCAD", 0, 0, 2, 0.5)]), (1, 9.0, 0.0, False))
    check("the old rules: 7%, 0.42 lots, $42", year([trade("USDCAD", 0, 0, 2, -1.0)], old), (1, -42.0, -7.0, False))
    print("the day")
    both = [trade("USDCAD", 0, 0, 5, -1.0), trade("GBPUSD", 0, 0, 5, -1.0)]
    check("the first trade's open risk uses the day up: the second is not taken", year(both), (1, -18.0, -3.0, False))
    check("the old rules took both", year(both, old), (2, -46.0, -7.67, False))
    check("ended the bar before: its loss counts, not its risk", year([trade("USDCAD", 0, 0, 0, 1.0), trade("GBPUSD", 0, 1, 1, 1.0)]), (2, 22.0, 0.0, False))
    check("a new day, a new budget", year([trade("USDCAD", 0, 0, 1, -1.0), trade("USDCAD", 1, 0, 1, -1.0)]), (2, -35.0, -3.0, False))
    print("the total")
    r.LOST_SO_FAR = -190.0
    check("$10 left of the $200: sized to it, and nothing after", year([trade("USDCAD", d, 0, 1, -1.0) for d in range(3)]), (1, -10.0, -1.67, True))
    r.LOST_SO_FAR = -66.0
    dear = {s: r.SymbolLimits(0.01, 100.0, 0.01, 100_000.0, commission_per_lot=9.0) for s in LIMITS}
    got = r.replay([trade("USDCAD", 0, 0, 1, -1.0)], dear, r.DefaultRiskEngine(r.live()), r.by_pair({}))
    check("a commission of 9% of the risk: not taken", got.trades, 0)
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
