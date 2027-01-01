from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, atr14

LOOKBACK_BARS = 24
MIN_IMPULSE_ATR = 1.5


class FairValueGapStrategy(LabCandidate):
    """Trade the first return into a "fair value gap", in the gap's direction.

    Mechanism claimed: price left so fast that one bar overlaps neither
    neighbour; orders left behind there defend it when price comes back. The
    centrepiece of "smart money concepts" (ICT), with no published evidence
    either way, which is a reason to measure it rather than to assume.
    """

    name = "fair_value_gap_v1"
    description = "Price left a gap behind in a fast move and has come back to it: trade the move's direction."

    def setup(self, bars, symbol) -> Setup:
        h1 = bars[Timeframe.H1]
        latest = h1[-1]
        window = h1[-LOOKBACK_BARS - 1 : -1]
        usual = atr14(h1[:-1])
        for i in range(len(window) - 1, 1, -1):  # the newest gap first
            first, impulse, third = window[i - 2], window[i - 1], window[i]
            if impulse.high - impulse.low < MIN_IMPULSE_ATR * usual:
                continue
            since = window[i + 1 :]
            if third.low > first.high and all(b.low > third.low for b in since):
                if latest.low <= third.low and latest.close > first.high:
                    return LONG, f"first return to the gap {first.high:g}-{third.low:g} left {len(since) + 1} hours ago"
            elif third.high < first.low and all(b.high < third.high for b in since):
                if latest.high >= third.high and latest.close < first.low:
                    return SHORT, f"first return to the gap {third.high:g}-{first.low:g} left {len(since) + 1} hours ago"
        return "no first return to a fresh gap"
