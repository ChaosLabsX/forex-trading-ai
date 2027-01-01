from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, since_day_began

LOOKBACK_DAYS = 7


class NarrowDayBreakStrategy(LabCandidate):
    """Trade the break of the narrowest day in seven.

    Mechanism: a day with an unusually small range is a market waiting for
    something; the break is the wait ending. Crabel's NR7 (Day Trading with
    Short Term Price Patterns and Opening Range Breakout, 1990). Differs from
    london_breakout_v1 in what is quiet: a whole day against the last seven,
    not one night against the last fourteen hours.
    """

    name = "narrow_day_break_v1"
    description = "Yesterday was the quietest day in seven: trade today's first break of its range."
    required_timeframes = (Timeframe.H1, Timeframe.D1)

    def setup(self, bars, symbol) -> Setup:
        *others, day = bars[Timeframe.D1][-LOOKBACK_DAYS:]
        if day.high - day.low >= min(b.high - b.low for b in others):
            return f"yesterday was not the narrowest of {LOOKBACK_DAYS} days"
        today = since_day_began(bars[Timeframe.H1], day)
        if not today:
            return "the trading day has only just begun"
        *earlier, latest = today
        if any(not day.low <= b.close <= day.high for b in earlier):
            return "the narrow day's range was already broken"
        if latest.close > day.high:
            return LONG, f"broke the high {day.high:g} of the narrowest day in {LOOKBACK_DAYS}"
        if latest.close < day.low:
            return SHORT, f"broke the low {day.low:g} of the narrowest day in {LOOKBACK_DAYS}"
        return "still inside the narrow day's range"
