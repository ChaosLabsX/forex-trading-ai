from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup

RUN_DAYS = 4


class DayRunFadeStrategy(LabCandidate):
    """Fade the fourth day in a row in the same direction, for a week.

    Mechanism: short-horizon reversal - dealers who absorbed several days of
    one-way flow are paid for holding it as it unwinds (Lehmann 1990; Jegadeesh
    1990, in stocks). Entered at the London open after the fourth day, because
    the daily close itself is the rollover, where nothing may be traded.
    """

    name = "day_run_fade_v1"
    description = "Four days in a row the same way: trade against it for up to five days."
    required_timeframes = (Timeframe.H1, Timeframe.D1)
    risk_timeframe = Timeframe.D1
    hours_utc = (7,)
    max_hold_hours = 120

    def setup(self, bars, symbol) -> Setup:
        closes = [b.close for b in bars[Timeframe.D1][-RUN_DAYS - 2 :]]
        signs = [(b > a) - (b < a) for a, b in zip(closes, closes[1:])]
        before, run = signs[0], signs[1:]
        if abs(sum(run)) != RUN_DAYS or before == run[0]:
            return f"not exactly {RUN_DAYS} days in a row"
        return (SHORT if run[0] > 0 else LONG), f"{RUN_DAYS} days in a row {'up' if run[0] > 0 else 'down'}"
