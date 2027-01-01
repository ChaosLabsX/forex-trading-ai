r"""Screen every lab candidate against all the history the terminal has - once.

    .venv\Scripts\python.exe scripts\screen_candidates.py --collect   # prices and costs to data/bars (read-only on MT5)
    .venv\Scripts\python.exe scripts\screen_candidates.py --run       # every candidate, in parallel, from that copy
    .venv\Scripts\python.exe scripts\screen_candidates.py             # the verdicts

The candidates are the strategies under `lab_strategies` in config/plugins.yaml.
What they are, the pass criteria and the prediction were written and committed
before the first run: docs/research-log.md, 2027-01-01.

The walk is scripts/backtest.py's own, unchanged - same entries, same stop
management, same costs. This file only feeds it bars from disk, so fifteen
strategies can share the cores instead of one terminal, and judges the
fifteen TOGETHER: try fifteen things and the best of them looks good by luck,
so the bar rises with the number tried (Holm), and a month counts as one
observation, because pairs that share a currency win and lose together.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import redirect_stdout
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from anomaly_screen import Estimate, by_month, holm  # noqa: E402

BARS = ROOT / "data" / "bars"
RESULTS = ROOT / "data" / "candidates"
TIMEFRAMES = ("H1", "H4", "D1")
DEPTH = {"H1": 99_999, "H4": 30_000, "D1": 9_000}
ASIAN_HOURS = (0, 2, 4)  # UTC: where a strategy that trades the Asian night pays its spread


def candidates() -> list[str]:
    from engine.config import PluginConfig
    return list(PluginConfig.from_yaml(ROOT / "config" / "plugins.yaml").lab_strategies)


# --- collecting -------------------------------------------------------------

def true_utc(server: np.ndarray) -> np.ndarray:
    """Server-stamped bar times to UTC, by the same rule as get_history: one
    offset a day, except on a day the clocks change, which is asked bar by bar."""
    from engine.plugins.brokers.mt5_time import server_epoch_to_utc_ny_close

    def one(epoch: int) -> int:
        return int(server_epoch_to_utc_ny_close(int(epoch)).timestamp())

    out = np.empty(len(server), dtype=np.int64)
    days, where = np.unique(server // 86400, return_inverse=True)
    opens, closes = [one(d * 86400) - d * 86400 for d in days], [one(d * 86400 + 86399) - d * 86400 - 86399 for d in days]
    out[:] = server + np.array(opens)[where]
    for i in np.flatnonzero((np.array(opens) != np.array(closes))[where]):
        out[i] = one(server[i])
    return out


def collect(symbols: list[str]) -> int:
    """One copy of the prices, and of what each symbol costs to trade."""
    import MetaTrader5 as mt5

    import backtest as bt
    from engine.config import Settings
    from engine.plugins.brokers.mt5_time import ServerTimeUnavailable
    from engine.plugins.market_data.mt5_market_data import MT5MarketDataProvider

    settings = Settings()
    path = [settings.mt5_terminal_path] if settings.mt5_terminal_path else []
    if not mt5.initialize(*path, timeout=30_000):  # attaches to what is open; reads only
        raise SystemExit(f"no MT5 terminal: {mt5.last_error()}")
    md = MT5MarketDataProvider(settings)

    def no_tick() -> float:
        raise ServerTimeUnavailable("history is being collected: prove the clock on the bars")

    # On a holiday the last tick is hours old and reads as a wrong offset. Every
    # bar here gets its offset from the New-York-close rule, so prove THAT, on
    # sixteen years of weekly opens, whatever day the collection runs on.
    md._offset = no_tick
    print(bt.confirm_clock(md), flush=True)
    BARS.mkdir(parents=True, exist_ok=True)
    codes = {"H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1}
    short = []
    for symbol in symbols:
        if (BARS / f"{symbol}.json").exists():
            continue
        mt5.symbol_select(symbol, True)
        arrays = {}
        for name in TIMEFRAMES:
            seen, still = -1, 0
            for _ in range(240):  # it hands over the last two years at once and fetches the rest behind: ask until it stops growing
                raw = mt5.copy_rates_from_pos(symbol, codes[name], 0, DEPTH[name])
                n = 0 if raw is None else len(raw)
                still = still + 1 if n == seen else 0
                if n == DEPTH[name] or still >= (8 if n > DEPTH[name] / 2 else 30):
                    break
                seen = n
                time.sleep(1)
            arrays[name] = np.zeros((0, 6)) if n == 0 else np.column_stack(
                [true_utc(raw["time"].astype(np.int64))] + [raw[c].astype(float) for c in ("open", "high", "low", "close", "tick_volume")])
        if len(arrays["D1"]) < 250 or len(arrays["H1"]) < 5000:  # the broker holds some pairs from 2025 only: that is all there is
            short.append(symbol)
            print(f"{symbol}: too little history yet ({[len(a) for a in arrays.values()]})", flush=True)
            continue
        costs = {"day": asdict(bt.resolve_costs(symbol)), "night": asdict(bt.resolve_costs(symbol, ASIAN_HOURS))}
        np.savez_compressed(BARS / f"{symbol}.npz", **arrays)
        (BARS / f"{symbol}.json").write_text(json.dumps(costs, indent=1), encoding="utf-8")
        first = datetime.fromtimestamp(arrays["H1"][0][0], timezone.utc)
        print(f"{symbol}: {len(arrays['H1'])} H1 bars from {first:%Y-%m-%d}; spread {costs['day']['spread_price']:.5f} "
              f"by day, {costs['night']['spread_price']:.5f} by night", flush=True)
    if short:
        print(f"run --collect again for: {' '.join(short)}", flush=True)
    return 1 if short else 0


# --- running ----------------------------------------------------------------

def hourly_from(times: np.ndarray) -> float:
    """When a symbol's hourly bars really are hourly. Gold's are one a DAY from
    1998 to 2015, stamped H1: an hour's range on those is a whole day's."""
    block = times // (30 * 86400)
    blocks, counts = np.unique(block, return_counts=True)
    sparse = np.flatnonzero(counts[1:-1] < 300)  # a normal month holds ~510; the first and last are part months
    return float(times[0]) if len(sparse) == 0 else float((blocks[1 + sparse[-1]] + 1) * 30 * 86400)


@lru_cache(maxsize=1)
def bars_of(symbol: str) -> dict:
    from engine.core.models import Candle, Timeframe
    with np.load(BARS / f"{symbol}.npz") as stored:
        start = hourly_from(stored["H1"][:, 0])
        return {Timeframe(name): [Candle(symbol, Timeframe(name), datetime.fromtimestamp(row[0], timezone.utc), *map(float, row[1:]))
                                  for row in stored[name] if row[0] >= start or name == "D1"] for name in TIMEFRAMES}


class FromDisk:
    """Stands in for the terminal: the same bars, without it."""

    def get_history(self, symbol: str, timeframe, count: int) -> list:
        return bars_of(symbol)[timeframe][-count:]


def run_symbol(job: tuple[str, tuple[str, ...]]) -> str:
    """Every candidate that trades `symbol`, one after another."""
    import backtest as bt
    from engine.config import Settings
    from engine.core.models import Direction
    from engine.registry import load_plugin

    symbol, keys = job
    costs = json.loads((BARS / f"{symbol}.json").read_text(encoding="utf-8"))
    bt.resolve_costs = lambda _, hours=bt.SPREAD_HOURS_UTC: bt.SymbolCosts(**costs["night" if tuple(hours) == ASIAN_HOURS else "day"])
    settings = Settings()
    manager, started, counts = bt.StopManager(settings), time.monotonic(), []
    for key in keys:
        path = RESULTS / f"{key}-{symbol}.json"
        if path.exists():
            continue
        with redirect_stdout(io.StringIO()):
            found = bt.run_backtest_for_symbol(load_plugin("strategy", key, settings), FromDisk(), symbol, manager)
        path.write_text(json.dumps([
            dict(at=int(o.entry_time.timestamp()), long=o.direction == Direction.LONG, gross=o.gross_r,
                 cost=o.cost_r - o.swap_r, commission=o.commission_r, result=o.result) for o in found]), encoding="utf-8")
        counts.append(f"{key} {len(found)}")
    return f"{symbol} ({time.monotonic() - started:.0f}s): {', '.join(counts) or 'already done'}"


def jobs() -> list[tuple[str, tuple[str, ...]]]:
    from engine.config import Settings
    from engine.registry import load_plugin
    by_symbol: dict[str, list[str]] = {}
    for key in candidates():
        for symbol in load_plugin("strategy", key, Settings()).instruments:
            by_symbol.setdefault(symbol, []).append(key)
    return [(symbol, tuple(keys)) for symbol, keys in by_symbol.items()]


def run(workers: int) -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    work = jobs()
    absent = [symbol for symbol, _ in work if not (BARS / f"{symbol}.json").exists()]
    work = [job for job in work if job[0] not in absent]
    with ProcessPoolExecutor(workers, max_tasks_per_child=1) as pool:
        for done in as_completed([pool.submit(run_symbol, job) for job in work]):
            print(done.result(), flush=True)
    if absent:
        print(f"no prices on disk yet for {', '.join(absent)}: run --collect, then this again")
    return 1 if absent else 0


# --- the verdict --------------------------------------------------------------

@dataclass(frozen=True)
class Verdict:
    key: str
    n: int
    per_year: float
    first: int
    wins: float  # share of trades that made money after costs
    gross: Estimate
    net: Estimate
    cost: float
    halves: tuple[float, float]
    stressed: float
    adjusted_p: float = 1.0

    def fails(self) -> list[str]:
        """Which of the pre-registered criteria it misses - none means a pass."""
        return [why for bad, why in (
            (not self.adjusted_p < 0.05, "not significant for one of so many tried"),
            (not min(self.halves) > 0, "loses in one half"),
            (not self.stressed > 0, "loses if costs are half as high again"),
        ) if bad]


def judge(key: str, trades: list[dict]) -> Verdict:
    trades = sorted(trades, key=lambda t: t["at"])
    at = np.array([t["at"] for t in trades], dtype="datetime64[s]")
    gross, cost = np.array([t["gross"] for t in trades]), np.array([t["cost"] for t in trades])
    net, half = gross - cost, len(trades) // 2
    years = max((trades[-1]["at"] - trades[0]["at"]) / 31_557_600, 0.01)
    return Verdict(key, len(net), len(net) / years, int(str(at[0])[:4]), float((net > 0).mean()), by_month(gross, at), by_month(net, at),
                   float(cost.mean()), (float(net[:half].mean()), float(net[half:].mean())), float((gross - 1.5 * cost).mean()))


def judge_all(found: dict[str, list[dict]]) -> list[Verdict]:
    """Best first. Corrected for every candidate that was TRIED, including any
    that never traded."""
    verdicts = [judge(key, trades) for key, trades in found.items() if len(trades) > 1]
    adjusted = holm({**{key: 1.0 for key in found}, **{v.key: v.net.p for v in verdicts}})
    return sorted((replace(v, adjusted_p=adjusted[v.key]) for v in verdicts), key=lambda v: -v.net.mean)


def report() -> int:
    found, short = {}, []
    for symbol, keys in jobs():
        for key in keys:
            path = RESULTS / f"{key}-{symbol}.json"
            if path.exists():
                found.setdefault(key, []).extend(json.loads(path.read_text(encoding="utf-8")))
            else:
                short.append(path.stem)
    if short:
        raise SystemExit(f"not finished: {len(short)} of the runs are missing ({', '.join(short[:6])} ...) - use --run")
    verdicts = judge_all(found)
    print(f"{len(found)} candidates, {sum(v.n for v in verdicts):,} simulated trades. R a trade, after spread, commission and financing.\n")
    print(f"{'':24}{'trades':>7}{'a year':>8}{'from':>6}{'made money':>12}{'before costs':>14}{'costs':>8}{'net':>9}  {'95% range':18}{'halves':>17}{'p':>7}")
    for v in verdicts:
        print(f"{v.key:24}{v.n:7,}{v.per_year:8.0f}{v.first:6}{v.wins:12.0%}{v.gross.mean:+14.3f}{v.cost:8.3f}{v.net.mean:+9.3f}  "
              f"[{v.net.lo:+.3f}, {v.net.hi:+.3f}]  {v.halves[0]:+8.3f} /{v.halves[1]:+7.3f}{v.adjusted_p:7.2f}")
    print()
    for v in verdicts:
        print(f"  {v.key:24}{'PASS' if not v.fails() else 'fail: ' + '; '.join(v.fails())}")
    (RESULTS / "verdicts.json").write_text(json.dumps([{**asdict(v), "passed": not v.fails()} for v in verdicts], indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--only", nargs="*", default=[], help="symbols to collect (default: all the candidates need)")
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()
    if args.collect:
        raise SystemExit(collect(args.only or [symbol for symbol, _ in jobs()]))
    raise SystemExit(run(args.workers) if args.run else report())
