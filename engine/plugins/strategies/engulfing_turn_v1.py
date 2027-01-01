from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup

EXTREME_BARS = 20


class EngulfingTurnStrategy(LabCandidate):
    """An engulfing candle at a 20-bar low or high, traded as a turn.

    Mechanism claimed: one side gave up and the other took the whole of the
    last bar's ground back in one. The best known candlestick pattern (Nison,
    1991). The academic record is against it in stocks (Marshall, Young & Rose,
    Journal of Banking & Finance 2006); here because so many people trade it.
    """

    name = "engulfing_turn_v1"
    description = "An engulfing candle at a 20-bar high or low: trade the turn."
    required_timeframes = (Timeframe.H4,)
    risk_timeframe = Timeframe.H4
    hours_utc = None

    def setup(self, bars, symbol) -> Setup:
        window = bars[Timeframe.H4][-EXTREME_BARS:]
        before, latest = window[-2], window[-1]
        up = before.close < before.open and latest.close > before.open and latest.open <= before.close
        down = before.close > before.open and latest.close < before.open and latest.open >= before.close
        if up and min(before.low, latest.low) == min(b.low for b in window):
            return LONG, f"bullish engulfing at a {EXTREME_BARS}-bar low"
        if down and max(before.high, latest.high) == max(b.high for b in window):
            return SHORT, f"bearish engulfing at a {EXTREME_BARS}-bar high"
        return "no engulfing candle at an extreme"
