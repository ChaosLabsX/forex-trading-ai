from __future__ import annotations

from engine.core.models import Timeframe
from engine.indicators import rsi, sma
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup

TREND_PERIOD = 200
RSI_PERIOD = 2
RSI_LOW, RSI_HIGH = 10.0, 90.0


class TrendPullbackStrategy(LabCandidate):
    """Buy a sharp dip in an uptrend, sell a sharp rally in a downtrend.

    Mechanism: whoever sells hard into a rising market pays for the hurry, and
    the trend says which side is being paid. Connors' RSI(2) with its usual
    200-bar trend filter (Short Term Trading Strategies That Work, 2009), on
    H4. Differs from range_fade_v1, which fades only when there is NO trend.
    """

    name = "trend_pullback_v1"
    description = "A sharp dip inside an uptrend (or rally inside a downtrend): trade with the trend."
    required_timeframes = (Timeframe.H4,)
    risk_timeframe = Timeframe.H4
    hours_utc = None

    def setup(self, bars, symbol) -> Setup:
        closes = [b.close for b in bars[Timeframe.H4]]
        now, before = rsi(closes[-60:], RSI_PERIOD), rsi(closes[-61:-1], RSI_PERIOD)
        if RSI_LOW <= now <= RSI_HIGH:
            return f"RSI({RSI_PERIOD}) {now:.0f} is not extreme"
        trend = sma(closes, TREND_PERIOD)
        if now < RSI_LOW <= before and closes[-1] > trend:
            return LONG, f"RSI({RSI_PERIOD}) fell to {now:.0f} above the {TREND_PERIOD}-bar average"
        if now > RSI_HIGH >= before and closes[-1] < trend:
            return SHORT, f"RSI({RSI_PERIOD}) rose to {now:.0f} below the {TREND_PERIOD}-bar average"
        return "the extreme is against no trend, or is not fresh"
