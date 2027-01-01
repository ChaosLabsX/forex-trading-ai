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

    # A lab candidate: one of many ideas run side by side on the demo account to
    # be measured. The demo engine keeps it quiet - only signals that fire are
    # stored, nothing is sent to Telegram a trade at a time, no AI review is
    # bought - and evaluates it after every other strategy's orders are in. A
    # live engine does not load it at all (engine/registry.py).
    candidate: bool = False
    # Close the trade this many TRADING hours after it opened, if neither its
    # stop nor its target has. None: it ends at its stop or its target.
    max_hold_hours: int | None = None
    # One line for the dashboard, stored when the strategy first registers.
    description: str | None = None

    @abstractmethod
    def evaluate(self, context: StrategyContext) -> StrategyEvaluation: ...
