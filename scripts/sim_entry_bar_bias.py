r"""How much did skipping the entry bar flatter a backtest result?

    .venv\Scripts\python.exe scripts\sim_entry_bar_bias.py

The figures quoted in docs/research-log.md (2026-12-26). No market data and no
broker: driftless one-minute paths, a stop one "ATR" from the fill and a target
1.5 away, scored three ways -

  truth  first touch at minute resolution
  new    scripts/backtest.py as repaired: hourly bars, entry bar included
  old    the walk before 2026-12-26: hourly bars, entry bar skipped

"ATR" is the mean range of an ordinary hour. `entry_vol` is how volatile the
entry hour is relative to that: 1.0 for a strategy that enters at any hour,
1.5-2 for one that enters into a session open on a stop sized from the quiet
hours before it (london_breakout_v1). A bar that touches both levels is a stop,
as in the backtest. Exits are booked at the level, in all three alike.
"""
from __future__ import annotations

import numpy as np

BARS, MINUTES = 40, 60
CHUNK, CHUNKS = 10_000, 12


def run(entry_vol: float, rng) -> tuple[int, dict, float]:
    out: dict[str, list] = {"truth": [], "new": [], "old": []}
    stop_dist = 1.596 * np.sqrt(MINUTES)  # expected range of a driftless hour
    stop, target = -stop_dist, 1.5 * stop_dist
    for _ in range(CHUNKS):
        vol = np.ones((1, BARS, 1), dtype=np.float32)
        vol[0, 0, 0] = entry_vol
        path = (rng.standard_normal((CHUNK, BARS, MINUTES), dtype=np.float32) * vol).reshape(CHUNK, -1).cumsum(axis=1)

        def score(lows, highs):
            s, t = lows <= stop, highs >= target
            first_s = np.where(s.any(1), s.argmax(1), 10**9)
            first_t = np.where(t.any(1), t.argmax(1), 10**9)
            result = np.where(first_s <= first_t, -1.0, 1.5)
            return np.where((first_s == 10**9) & (first_t == 10**9), path[:, -1] / stop_dist, result)

        out["truth"].append(score(path, path))
        bars = path.reshape(CHUNK, BARS, MINUTES)
        opens = np.concatenate([np.zeros((CHUNK, 1), np.float32), bars[:, :-1, -1]], axis=1)
        lows, highs = np.minimum(bars.min(2), opens), np.maximum(bars.max(2), opens)
        out["new"].append(score(lows, highs))
        out["old"].append(score(lows[:, 1:], highs[:, 1:]))
    r = {k: np.concatenate(v) for k, v in out.items()}
    return len(r["truth"]), {k: float(v.mean()) for k, v in r.items()}, float((r["old"] != r["new"]).mean())


def main() -> None:
    rng = np.random.default_rng(20261226)
    for label, entry_vol in (("every hour equally volatile", 1.0),
                             ("entry hour 1.5x as volatile (a session open)", 1.5),
                             ("entry hour 2x as volatile", 2.0)):
        n, mean, differ = run(entry_vol, rng)
        print(f"{label}  ({n:,} trades)")
        print(f"   skipping the entry bar read {mean['old'] - mean['truth']:+.3f}R too good; "
              f"walking it reads {mean['new'] - mean['truth']:+.3f}R off the minute-level truth; "
              f"{differ * 100:.1f}% of trades are scored differently")


if __name__ == "__main__":
    main()
