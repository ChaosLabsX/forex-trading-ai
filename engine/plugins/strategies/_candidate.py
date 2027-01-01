"""What every lab candidate shares, so that each file holds only its idea.

Fifteen ideas were added together on 2027-01-01 (docs/research-log.md) to be
measured against each other. They are comparable because everything that is not
the idea is the same for all of them, and was fixed before any was run: the
stop is 1.5 ATR of the timeframe the signal is drawn on, the target 1.5 times
the stop, and no candidate has an exit, a filter or a threshold of its own
beyond what its source describes.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime, timedelta

from engine.config import Settings
from engine.core.interfaces.strategy import StrategyContext, StrategyEvaluation, StrategyPlugin
from engine.core.models import TIMEFRAME_SECONDS, Candle, Direction, Signal, Timeframe
from engine.indicators import atr
from engine.market_hours import at_rollover
from engine.plugins.brokers.mt5_time import new_york_is_dst
from engine.plugins.strategies._common import UNIVERSE, has_open_position, news_blackout

ATR_PERIOD = 14
STOP_ATR_MULTIPLE = 1.5
TARGET_R = 1.5
# atr() smooths over its last three periods; handing it more bars changes
# nothing but the time it takes.
ATR_BARS = 3 * ATR_PERIOD + 1

# London's open to the end of New York's morning: range_fade_v1's window. The
# thin hours have spreads that eat the premise.
DAY_HOURS_UTC = range(7, 20)

LONG, SHORT = Direction.LONG, Direction.SHORT
Setup = tuple[Direction, str] | str  # (direction, why), or why not


def atr14(bars: list[Candle]) -> float | None:
    return atr(bars[-ATR_BARS:], ATR_PERIOD)


def new_york_hour(utc: datetime) -> int:
    return (utc - timedelta(hours=4 if new_york_is_dst(utc) else 5)).hour


def since_day_began(h1: list[Candle], last_day: Candle) -> list[Candle]:
    """The H1 bars of the trading day in progress: those after the last closed
    daily bar ended."""
    began = last_day.time + timedelta(days=1)
    return [b for b in h1[-25:] if b.time >= began]


def week_start_index(h1: list[Candle]) -> int | None:
    """Where the current week begins: the bar after the last gap longer than a day."""
    for i in range(len(h1) - 1, 0, -1):
        if h1[i].time - h1[i - 1].time > timedelta(hours=24):
            return i
    return None


class LabCandidate(StrategyPlugin):
    candidate = True
    instruments = UNIVERSE
    required_timeframes: tuple[Timeframe, ...] = (Timeframe.H1,)
    backtest_history_bars = 99_999

    # The timeframe the signal is drawn on, which sets the stop.
    risk_timeframe = Timeframe.H1
    # UTC hours in which an H1 signal bar may open. None: any hour.
    hours_utc: range | tuple[int, ...] | None = DAY_HOURS_UTC
    avoids_news = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @abstractmethod
    def setup(self, bars: dict[Timeframe, list[Candle]], symbol: str) -> Setup:
        """The idea, and nothing else. Reads closed bars only."""

    def evaluate(self, context: StrategyContext) -> StrategyEvaluation:
        if has_open_position(context):
            return StrategyEvaluation(None, "position already open for this symbol")
        bars = context.candles_by_timeframe
        if any(len(bars.get(tf) or ()) < self.bars_needed(tf) for tf in self.required_timeframes):
            return StrategyEvaluation(None, "insufficient candle history for indicators")
        latest = bars[self.required_timeframes[0]][-1]
        if self.hours_utc is not None and latest.time.hour not in self.hours_utc:
            return StrategyEvaluation(None, f"outside its hours (bar hour {latest.time.hour:02d}:00 UTC)")
        if at_rollover(latest.time + timedelta(seconds=TIMEFRAME_SECONDS[latest.timeframe])):
            return StrategyEvaluation(None, "the bar closes at the daily rollover - no entry is taken there")

        found = self.setup(bars, context.symbol)
        if isinstance(found, str):
            return StrategyEvaluation(None, found)
        direction, why = found
        blackout = news_blackout(context, latest) if self.avoids_news else None
        if blackout:
            return StrategyEvaluation(None, blackout)
        scale = atr14(bars[self.risk_timeframe])
        if not scale or scale <= 0:
            return StrategyEvaluation(None, "ATR unavailable")
        sign = 1.0 if direction == LONG else -1.0
        risk = STOP_ATR_MULTIPLE * scale
        return StrategyEvaluation(
            Signal(
                strategy_name=self.name,
                symbol=context.symbol,
                direction=direction,
                timeframe=self.required_timeframes[0],
                entry_price=latest.close,
                stop_loss=latest.close - sign * risk,
                take_profit=latest.close + sign * TARGET_R * risk,
                reason=why,
                metadata={"atr": scale},
            ),
            why,
        )

    @staticmethod
    def bars_needed(timeframe: Timeframe) -> int:
        """Most of what the engine fetches: enough for every rule here."""
        return {Timeframe.H1: 200, Timeframe.H4: 220, Timeframe.D1: 60}[timeframe]
