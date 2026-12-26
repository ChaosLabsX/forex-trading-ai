from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from engine.core.models import AccountState, Candle, NewsEvent, Position, Signal, Timeframe


@dataclass(frozen=True)
class StrategyContext:
    symbol: str
    candles_by_timeframe: dict[Timeframe, list[Candle]]
    account_state: AccountState
    open_positions: list[Position]
    upcoming_news: tuple[NewsEvent, ...] = ()


@dataclass(frozen=True)
class StrategyEvaluation:
    """Result of one evaluate() call. `reason` is set whether or not a signal
    fired - PLAN.md requires logging every candidate, fired or filtered, with
    why, which a bare `Signal | None` return can't carry."""

    signal: Signal | None
    reason: str


class StrategyPlugin(ABC):
    """A swappable trading idea: market context in, at most one candidate signal out.

    The engine never inspects a strategy's internals - it only calls evaluate().
    Indicator-based, SMC/ICT, AI-assisted, and ML strategies all implement this
    same contract.
    """

    name: str
    required_timeframes: tuple[Timeframe, ...]
    instruments: tuple[str, ...]
    # False: the engine leaves this strategy's stops where it put them. Moving a
    # stop to entry at +1R and trailing it after +2R suits a breakout; for a
    # strategy that leaves by the clock it is a different rule from the one that
    # was tested.
    manage_stops: bool = True

    @abstractmethod
    def evaluate(self, context: StrategyContext) -> StrategyEvaluation: ...

    def exit_reason(
        self, position: Position, candles_by_timeframe: dict[Timeframe, list[Candle]]
    ) -> str | None:
        """Why `position`, one of this strategy's own, should be closed now - or
        None to leave it to its stop and target.

        Asked once a minute, and answered from the position and CLOSED candles
        alone. Nothing is remembered between calls, so a restart cannot forget
        an exit: one that fell due while the engine was down is simply late."""
        return None
