from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from engine.core.models import AccountState, ClosedTradePnl, Direction, Position


class OrderRefused(RuntimeError):
    """The broker answered, and the answer was no: no position exists.

    place_order raises this ONLY when that is certain. Any other exception from
    it means the outcome is unknown - the order may have filled - and the
    engine then opens nothing more until it has looked again."""


class BrokerAdapter(ABC):
    """Auth + account state + order lifecycle for a specific broker/terminal."""

    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def get_account_state(self) -> AccountState: ...

    @abstractmethod
    def get_open_positions(self) -> list[Position]: ...

    @abstractmethod
    def place_order(
        self,
        symbol: str,
        direction: Direction,
        lot_size: float,
        stop_loss: float | None,
        take_profit: float | None,
    ) -> Position: ...

    @abstractmethod
    def modify_position(
        self,
        position_id: str,
        stop_loss: float | None = None,
        take_profit: float | None = None,
    ) -> Position: ...

    @abstractmethod
    def close_position(self, position_id: str, volume: float | None = None) -> Position: ...

    @abstractmethod
    def get_closed_position_pnl(self, position_id: str) -> float | None:
        """Net realized P&L (gross + commission + swap) for a position that has
        already closed, or None if no record is found."""
        ...

    @abstractmethod
    def get_symbol_limits(self, symbol: str):
        """Live contract specs (min/max/step volume + tick value) as a
        `engine.sizing.SymbolLimits`, or None if the symbol is unknown. Read at
        runtime, never hardcoded - these are the broker's to change."""
        ...

    @abstractmethod
    def calc_margin(self, symbol: str, direction: Direction, lots: float, price: float) -> float | None:
        """Margin the broker would require for this order, or None if it can't
        be calculated. Used to refuse trades that would over-commit the account."""
        ...

    def server_now(self) -> datetime | None:
        """The broker's own wall clock, or None if it is not known.

        Needed for time-of-day rules that are really day-boundary rules: the
        daily rollover is 00:00 SERVER time, which sits at a different UTC hour
        in summer than in winter.

        Concrete, not abstract: an adapter that cannot answer returns None and
        callers skip the rule rather than guess at it.
        """
        return None

    def market_entry_price(self, symbol: str, direction: Direction) -> float | None:
        """The price a market order in `direction` would fill at right now - the
        ask to buy, the bid to sell - or None if it can't be read.

        Lets sizing use the price the order will actually get instead of the
        candle close the signal was priced from. Concrete, not abstract: an
        adapter that can't answer returns None and sizing falls back to the
        signal's price, exactly as before.
        """
        return None

    def clock_is_provisional(self) -> bool:
        """True while the broker's clock is remembered rather than measured.

        The MT5 adapter persists its measured UTC offset so a restart while the
        market is shut does not leave it blind. A value read back from disk is
        good enough to timestamp data with and deliberately not good enough to
        open a position on - the one way it can be wrong is a DST transition,
        and those land on a Sunday, while the market is closed and the cached
        value is exactly what is in use.

        Concrete, not abstract: an adapter with no such notion is never
        provisional, so it never blocks.
        """
        return False

    @abstractmethod
    def get_price_value_per_lot(self, symbol: str) -> float | None:
        """Account-currency value of a 1.0 price move for 1.0 lot, or None if the
        symbol is unknown. Lets the engine record what a trade actually risked
        (risk_amount) at open, which is what makes R-multiples computable later."""
        ...

    @abstractmethod
    def get_closed_position_breakdown(self, position_id: str) -> ClosedTradePnl | None:
        """Realized result split into gross profit / commission / swap, or None
        if no record is found. Lets an alert name the fees beside the net
        result."""
        ...
