from __future__ import annotations

from engine.core.models import Candle, Timeframe
from engine.indicators import sma, stdev
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup

PERIOD = 20
BAND_SD = 2.0
CHANNEL_ATR = 1.5
MIN_SQUEEZE_BARS = 5


def squeezed(bars: list[Candle]) -> bool:
    """Bollinger bands (20, 2) inside the Keltner channel (20, 1.5) on the last bar."""
    recent = bars[-PERIOD - 1 :]
    ranges = [max(b.high, a.close) - min(b.low, a.close) for a, b in zip(recent, recent[1:])]
    return BAND_SD * stdev([b.close for b in recent], PERIOD) < CHANNEL_ATR * sum(ranges) / PERIOD


class SqueezeBreakStrategy(LabCandidate):
    """Follow the direction in which a volatility squeeze ends.

    Mechanism: volatility clusters and reverts, so an unusually quiet stretch
    is followed by a loud one. That part is well established (Engle 1982
    onward); that its first direction persists is the claim being tested.
    Carter's "TTM squeeze" (Mastering the Trade, 2005), with his settings.
    """

    name = "squeeze_break_v1"
    description = "Volatility squeezes for 20+ hours, then opens up: trade the way it opens."
    required_timeframes = (Timeframe.H4,)
    risk_timeframe = Timeframe.H4
    hours_utc = None

    def setup(self, bars, symbol) -> Setup:
        h4 = bars[Timeframe.H4]
        if squeezed(h4):
            return "still squeezed"
        if not all(squeezed(h4[:-k]) for k in range(1, MIN_SQUEEZE_BARS + 1)):
            return f"no squeeze of {MIN_SQUEEZE_BARS} bars has just ended"
        middle = sma([b.close for b in h4[-PERIOD:]], PERIOD)
        direction = LONG if h4[-1].close > middle else SHORT
        return direction, f"a squeeze of {MIN_SQUEEZE_BARS}+ bars ended, price {'above' if direction == LONG else 'below'} its average"
