from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

import MetaTrader5 as mt5

from engine.config import Settings
from engine.core.interfaces.broker import BrokerAdapter, OrderRefused
from engine.core.models import AccountState, ClosedTradePnl, Direction, Position, PositionStatus
from engine.sizing import SymbolLimits
from engine.plugins.brokers.mt5_time import ServerClock, clock_cache_path

# connect() and _verify_server() both log through this; it was referenced on two
# lines but never defined, so connect() raised NameError at the "attached:
# account ..." line - AFTER initialize() but BEFORE _verify_server/_bind_account
# and the server-time offset. The loop then limped on via is_connected() (True
# while _bound_login is None), trading with those three safety/correctness steps
# silently skipped. py_compile never caught it because a NameError is a runtime
# fault. See docs/safety-rails.md.
logger = logging.getLogger("engine.broker")

_ORDER_TYPE = {
    Direction.LONG: mt5.ORDER_TYPE_BUY,
    Direction.SHORT: mt5.ORDER_TYPE_SELL,
}


# What IC Markets "Raw Spread" charges on top of the spread. MT5 states it only
# on a finished deal, so it is written down here: $3.50 a lot a side on every FX
# pair and metal, nothing on indices, energies and crypto - measured from 2,060
# of the demo account's own deals (2026-11-13), and the same on live. Matched
# against symbol_info().path. The backtest charges trades from this too.
COMMISSION_PER_LOT_ROUNDTURN = 7.0
COMMISSIONED_PATHS = ("Forex\\", "Commodities\\Metal")


def commission_for(path: str) -> float:
    """Round-turn commission per 1.0 lot for a symbol, from its broker group."""
    return COMMISSION_PER_LOT_ROUNDTURN if path.startswith(COMMISSIONED_PATHS) else 0.0


class MT5ConnectionError(RuntimeError):
    pass


class MT5OrderRefused(MT5ConnectionError, OrderRefused):
    """A definite no. See OrderRefused."""


# Answers to an order that do NOT say no: placed, partly filled, processing
# error, timed out, connection lost. A timeout has filled here before.
_MAY_HAVE_FILLED = frozenset({10008, 10010, 10011, 10012, 10031})


# What MT5's trade retcodes actually mean. The bare number is unreadable in an
# alert: "10016" costs a lookup, "invalid stops" is judgeable on sight - and
# the point of an alert is to be actionable without forensics. Unknown codes
# fall through to the raw number rather than being guessed at.
_RETCODE_MEANING = {
    10004: "requote",
    10006: "rejected by the broker",
    10013: "invalid request",
    10014: "invalid volume for this symbol",
    10015: "invalid price",
    10016: "invalid stops - SL/TP too close to price, or on the wrong side",
    10017: "trading is disabled for this symbol",
    10018: "market closed",
    10019: "not enough money",
    10020: "price changed",
    10021: "no quotes for this symbol right now",
    10024: "too many requests",
    10027: "autotrading is disabled in the terminal",
    10030: "unsupported filling mode",
    10031: "no connection to the trade server",
    10034: "volume limit reached for this symbol",
}


# last_error() codes that mean "the call worked and there is nothing to return".
# Everything else beside a None result is a failed read: an IPC stall
# ([-10001] send failed, [-10005] timeout), a terminal still syncing, a lost
# connection. getattr with MT5's documented values, so the tests' stand-in
# module needs neither constant.
_NOTHING_THERE = frozenset({getattr(mt5, "RES_S_OK", 1), getattr(mt5, "RES_E_NOT_FOUND", -4)})


def _fail_unless_empty(call: str) -> None:
    """Call when an MT5 read returned None. Raises unless MT5 says the read
    itself succeeded and simply found nothing.

    None used to be read as "nothing there" everywhere, which is the dangerous
    direction for the two reads the rails stand on. positions_get() failing
    once made the engine believe the account was flat: reconciliation then
    marked every OPEN trade row closed, the position cap stopped counting
    them, and the strategy was free to open them again. history_deals_get()
    failing read as "no losses today", which opens both loss breakers. A read
    that failed must stop the pass, not answer it - the pass runs again in a
    minute, and positions keep their broker-side stops meanwhile.

    Must be called straight after the read: last_error() reports the most
    recent MT5 call."""
    code, message = mt5.last_error()
    if code in _NOTHING_THERE:
        return
    raise MT5ConnectionError(f"{call} failed: [{code}] {message}")


def _trade_error(action: str, result) -> str:
    """One readable line for a refused trade request.

    Reports the RETCODE, which is the authoritative reason. Deliberately drops
    mt5.last_error() when a retcode exists: it describes the API call, not the
    trade, and reads "[1] Success" next to a rejection - which actively misled
    a live diagnosis of a MidDE50 rejection. last_error() is only the real
    signal when order_send returned nothing at all."""
    if result is None:
        code, message = mt5.last_error()
        return f"{action} returned nothing from MT5: [{code}] {message}"
    retcode = getattr(result, "retcode", None)
    meaning = _RETCODE_MEANING.get(retcode, "unrecognised retcode")
    comment = (getattr(result, "comment", "") or "").strip()
    detail = f" - {comment}" if comment and comment.lower() not in meaning.lower() else ""
    return f"{action} refused: {meaning} (retcode {retcode}){detail}"


# MT5 stamps every deal with why it happened. On the closing deal, that is how
# the trade ended - the broker's own record, not an inference from the P&L.
# getattr with MT5's documented values, so a stand-in MetaTrader5 module (the
# tests install one) without these constants can still import this file.
_EXIT_HOW = {
    getattr(mt5, "DEAL_REASON_SL", 4): "sl",
    getattr(mt5, "DEAL_REASON_TP", 5): "tp",
    getattr(mt5, "DEAL_REASON_SO", 6): "stop_out",
    getattr(mt5, "DEAL_REASON_EXPERT", 3): "expert",  # closed by a program: this engine's close-all
    getattr(mt5, "DEAL_REASON_CLIENT", 0): "client",  # by hand: desktop terminal
    getattr(mt5, "DEAL_REASON_MOBILE", 1): "client",  # by hand: phone app
    getattr(mt5, "DEAL_REASON_WEB", 2): "client",  # by hand: web terminal
}


def summarize_closed_deals(deals, to_utc) -> ClosedTradePnl | None:
    """A closed position's result from its deals, or None while it is still open.

    Sums across ALL deals, not just the closing one: profit lands on the exit
    deal, but commission is charged on entry AND exit, so a closing-deal-only sum
    understates fees. The exit price is volume-weighted over the closing deals
    (a partial close leaves several). The exit fields are best-effort - an
    unreadable clock costs the exit time, never the P&L."""
    if not deals:
        return None
    exits = [d for d in deals if d.entry == mt5.DEAL_ENTRY_OUT]
    if not exits:
        return None  # no closing deal: still open
    volume = sum(d.volume for d in exits)
    try:
        exit_time = to_utc(exits[-1].time)
    except Exception:
        exit_time = None
    return ClosedTradePnl(
        gross_profit=float(sum(d.profit for d in deals)),
        commission=float(sum(d.commission for d in deals)),
        swap=float(sum(d.swap for d in deals)),
        exit_price=float(sum(d.price * d.volume for d in exits) / volume) if volume else None,
        exit_how=_EXIT_HOW.get(exits[-1].reason, "other"),
        exit_time=exit_time,
    )


class MT5BrokerAdapter(BrokerAdapter):
    """Talks to a locally-running, logged-in MT5 terminal via the MetaTrader5
    IPC package. If MT5_LOGIN/PASSWORD/TERMINAL_PATH aren't set, attaches to
    whatever terminal is already open and logged in instead.

    Either way the adapter binds to exactly ONE account and refuses to follow the
    terminal anywhere else - the bridge otherwise tracks the terminal silently,
    which is how 31 orders got refused as NO_MONEY on a funded account. See
    _bind_account() and docs/safety-rails.md."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._clock = ServerClock(cache_path=clock_cache_path(settings.account_key))
        # The account this adapter is bound to. Set from MT5_LOGIN when one is
        # configured; otherwise captured from the terminal on the FIRST connect
        # and never rewritten - see _bind_account().
        self._bound_login: int | None = None

    def connect(self) -> None:
        kwargs: dict = {}
        if self._settings.mt5_terminal_path:
            kwargs["path"] = self._settings.mt5_terminal_path
        if self._settings.mt5_login:
            kwargs["login"] = int(self._settings.mt5_login)
            kwargs["password"] = self._settings.mt5_password
            kwargs["server"] = self._settings.mt5_server

        if not mt5.initialize(**kwargs):
            code, message = mt5.last_error()
            raise MT5ConnectionError(f"mt5.initialize() failed: [{code}] {message}")

        info = mt5.account_info()
        if info is None:
            code, message = mt5.last_error()
            raise MT5ConnectionError(f"account_info() returned None right after initialize(): [{code}] {message}")

        terminal = mt5.terminal_info()
        terminal_path = getattr(terminal, "path", "unknown") if terminal else "unknown"
        # Always say which terminal and account we actually landed on. With two
        # terminals installed this is the difference between "the demo lab" and
        # "real money", and it was previously invisible.
        logger.info(
            "attached: account %s (%s) via %s", info.login, info.server, terminal_path
        )
        self._verify_server(info.server, terminal_path)
        self._bind_account(info.login)

        # MT5 timestamps are in the broker's server time, not UTC (confirmed:
        # ~3h offset on this account) - re-measured on every (re)connect so DST
        # transitions don't need a code change. Best effort: connecting while
        # the market is shut is normal, and the clock measures itself later
        # rather than blocking the connection or adopting a wrong value.
        self._clock.refresh(force=True)

    def _verify_server(self, actual_server: str, terminal_path: str) -> None:
        """Refuse to run against the wrong broker server.

        This closes a real hole. `_bind_account()` only pins the LOGIN, and with
        MT5_LOGIN empty (attach-to-open-terminal mode) whatever account it first
        attaches to becomes "correct" by definition. Meanwhile an empty
        MT5_TERMINAL_PATH lets mt5.initialize() attach to whichever terminal
        Windows offers - fine with one terminal installed, dangerous the moment a
        second exists.

        So the demo engine, running TEST_MODE=true (real 0.01-lot orders), could
        attach to the LIVE terminal, bind to the live account as though intended,
        and trade real money while tagging every alert DEMO. Nothing would notice.

        MT5_SERVER is already configured and costs nothing to check, and the two
        servers differ (ICMarketsSC-Demo vs ICMarketsSC-MT5-3), so it catches
        exactly this. Pinning MT5_TERMINAL_PATH prevents the mix-up; this refuses
        to trade if it happens anyway."""
        expected = self._settings.mt5_server
        if not expected:
            logger.warning(
                "MT5_SERVER is not set - cannot verify which broker server this "
                "terminal is on. Set it, especially with more than one terminal installed."
            )
            return
        if actual_server != expected:
            raise MT5ConnectionError(
                f"attached to server '{actual_server}' but MT5_SERVER expects '{expected}' "
                f"- refusing to trade. Terminal: {terminal_path}. "
                f"Set MT5_TERMINAL_PATH to pin this engine to its own terminal."
            )

    def _bind_account(self, actual: int) -> None:
        """Decide - once - which account this adapter owns, and refuse to move.

        With MT5_LOGIN set, initialize(login=) should have logged us in, but it
        can report success without the login taking effect, so it is checked
        rather than trusted.

        With MT5_LOGIN empty (attach-to-open-terminal mode) there is nothing to
        check against, so the first account we attach to becomes the binding and
        any later change is treated as a fault. That is deliberate: without
        credentials the adapter cannot log back in, so drifting to another
        account is not something it can repair - only refuse.
        """
        expected = self._expected_login()
        if expected is not None and actual != expected:
            raise MT5ConnectionError(
                f"terminal is logged into account {actual}, expected {expected} - refusing to trade"
            )
        if self._bound_login is None:
            self._bound_login = actual
        elif actual != self._bound_login:
            raise MT5ConnectionError(
                f"terminal moved to account {actual}; this engine is bound to {self._bound_login} "
                f"- refusing to trade (set MT5_LOGIN/MT5_PASSWORD so it can log back in)"
            )

    def _expected_login(self) -> int | None:
        """The account MT5_LOGIN pins us to, or None in attach-to-open-terminal
        mode, where nothing was configured to hold the terminal to."""
        if not self._settings.mt5_login:
            return None
        return int(self._settings.mt5_login)

    def server_now(self) -> datetime | None:
        """The broker's wall clock right now, naive, or None if unmeasured.

        refresh() rather than offset(): a time-of-day rule that cannot be
        evaluated should be skipped, not turned into an exception that stops
        the engine - and refresh() returns None instead of raising.

        refresh() rather than offset_if_known(), which is what this used to
        call: that only READ the clock, and on this adapter the only other
        caller that ever measured it was _to_utc(), which runs only when there
        is a deal or a position to timestamp. So on a quiet account nothing
        measured the clock after a closed-market start, this stayed None
        indefinitely, and the rollover blackout was silently skipped. refresh()
        is throttled, so calling it per signal costs a comparison, not a probe.
        """
        offset = self._clock.refresh()
        if offset is None:
            return None
        return datetime.fromtimestamp(time.time() + offset, tz=timezone.utc).replace(tzinfo=None)

    def clock_is_provisional(self) -> bool:
        """True while the offset in use came from disk and no tick has confirmed it.

        Exposed for the risk engine. Reading data on a cached offset is fine;
        opening a position on one is not, because the single way a cached offset
        can be wrong is a DST transition - and those happen on a Sunday, while
        the market is shut and the cache is exactly what is in use.

        Refreshes before answering, and that is not optional. Returning the
        stored flag alone deadlocked a quiet account: the flag only clears when
        the clock re-measures, this adapter's clock only re-measured from
        _to_utc(), and _to_utc() only runs with a deal or position to stamp -
        which an account whose every entry is being refused will never get. So
        after a weekend restart with a cache on disk, the live account would
        have refused every signal until something forced a reconnect. Found
        2026-09-14, before any cache existed for it to bite on.
        """
        self._clock.refresh()
        return self._clock.is_provisional

    def _to_utc(self, epoch_seconds: float) -> datetime:
        # Raises ServerTimeUnavailable rather than returning a guessed time.
        # That propagates out of get_account_state() and stops the cycle, which
        # is the safe direction: _daily_stats() feeds the daily-loss and
        # consecutive-loss circuit breakers, and a mis-stamped deal puts the
        # wrong day's trades behind them.
        return self._clock.to_utc(epoch_seconds)

    def disconnect(self) -> None:
        mt5.shutdown()

    def is_connected(self) -> bool:
        """Usable for trading OUR account right now - not merely "MT5.exe is running".

        Three different things break orders here, and the old check
        (`terminal_info() is not None`) could see none of them:

          * the terminal process is gone;
          * the terminal is up but has no trade-server link - terminal_info()
            still returns a struct in that state, so the object's existence
            proves nothing. `.connected` is the field that answers the question;
          * the terminal is logged into a DIFFERENT account. initialize(login=)
            runs once at connect; afterwards the IPC bridge silently follows the
            terminal wherever it is pointed.

        The last one cost two hours live on 2026-07-15: 31 orders refused as
        NO_MONEY while the intended account held $10M, because MT5 was not
        looking at that account - and every health check said "connected".

        Returning False is also the repair: the loop's reconnect path calls
        connect(), which re-runs initialize(login=) and logs back in.
        """
        info = mt5.terminal_info()
        if info is None or not info.connected:
            return False

        if self._bound_login is None:
            return True  # never connected yet - nothing to compare against
        account = mt5.account_info()
        return account is not None and account.login == self._bound_login

    def get_account_state(self) -> AccountState:
        info = mt5.account_info()
        if info is None:
            code, message = mt5.last_error()
            raise MT5ConnectionError(f"account_info() failed: [{code}] {message}")
        positions = self.get_open_positions()
        daily_pnl, consecutive_losses = self._daily_stats()
        return AccountState(
            balance=info.balance,
            equity=info.equity,
            margin_used=info.margin,
            open_positions_count=len(positions),
            daily_pnl=daily_pnl,
            consecutive_stop_losses_today=consecutive_losses,
        )

    def _daily_stats(self) -> tuple[float, int]:
        """Real daily P&L and consecutive-losing-trade count from today's closed
        deals - the circuit breakers in RiskEngine depend on these being real,
        not placeholders. MT5 deal timestamps are in server time, and the exact
        timezone semantics of history_deals_get()'s query bounds aren't
        documented - rather than guess, query a generously wide window (+/-12h)
        and filter precisely using each deal's own corrected UTC time."""
        utc_today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        utc_now = datetime.now(timezone.utc)
        deals = mt5.history_deals_get(utc_today_start - timedelta(hours=12), utc_now + timedelta(hours=12))
        if deals is None:
            # An unreadable history is not "no losses today" - see _fail_unless_empty.
            _fail_unless_empty("history_deals_get()")
        if not deals:
            return 0.0, 0

        closing_deals = sorted(
            (d for d in deals if d.entry == mt5.DEAL_ENTRY_OUT and self._to_utc(d.time) >= utc_today_start),
            key=lambda d: d.time,
        )
        # Commission is charged on entry AND exit (see summarize_closed_deals),
        # so the closing deals alone understate every loss by half the fee -
        # about 0.04R a trade here. The daily cap and the risk budget both read
        # this figure, so the entry side of each position closed today counts.
        closed_ids = {d.position_id for d in closing_deals if getattr(d, "position_id", 0)}
        entry_costs = sum(
            d.commission + d.swap for d in deals
            if d.entry != mt5.DEAL_ENTRY_OUT and getattr(d, "position_id", 0) in closed_ids
        )
        daily_pnl = sum(d.profit + d.swap + d.commission for d in closing_deals) + entry_costs

        consecutive_losses = 0
        for deal in reversed(closing_deals):
            if deal.profit < 0:
                consecutive_losses += 1
            else:
                break
        return float(daily_pnl), consecutive_losses

    def get_open_positions(self) -> list[Position]:
        raw = mt5.positions_get()
        if raw is None:
            # An unreadable book is not a flat account - see _fail_unless_empty.
            _fail_unless_empty("positions_get()")
            return []
        return [self._to_position(p) for p in raw]

    def place_order(
        self,
        symbol: str,
        direction: Direction,
        lot_size: float,
        stop_loss: float | None,
        take_profit: float | None,
    ) -> Position:
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise MT5OrderRefused(f"no price for {symbol} - order not sent")
        price = tick.ask if direction == Direction.LONG else tick.bid

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": lot_size,
            "type": _ORDER_TYPE[direction],
            "price": price,
            "sl": stop_loss or 0.0,
            "tp": take_profit or 0.0,
            "type_filling": mt5.ORDER_FILLING_IOC,
            "type_time": mt5.ORDER_TIME_GTC,
        }
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            unknown = result is None or result.retcode in _MAY_HAVE_FILLED
            raise (MT5ConnectionError if unknown else MT5OrderRefused)(_trade_error("order", result))

        return Position(
            id=str(result.order),
            symbol=symbol,
            direction=direction,
            lot_size=lot_size,
            entry_price=self._fill_price(result, price),
            stop_loss=stop_loss,
            take_profit=take_profit,
            status=PositionStatus.OPEN,
            opened_at=datetime.now(timezone.utc),
        )

    def _fill_price(self, result, requested: float) -> float:
        """The price an order that has ALREADY FILLED actually filled at.

        result.price is not that on every server. The demo server returns the
        fill there; the LIVE server returns 0.0. So every live trade was
        recorded as opened at 0, its risk_amount came out ~2,400x too large
        (|0 - stop| instead of |entry - stop|), each real stop-out read as ~0R,
        and the OPEN alert said "@ 0". The broker's own SL/TP were right
        throughout - only the record was wrong. Found 2026-09-16 on all 5 live
        london_breakout_v1 trades, against 0 of ~100 demo trades on the same code.

        A zero is therefore never trusted: ask the position, then the deal, and
        only then fall back to the price we sent - which is off by at most the
        slippage, not by the whole price.

        Must never raise. The order is already filled by the time this runs, so
        an exception here would report a real open position as a failed order,
        and nothing would record it."""
        if result.price and result.price > 0:
            return float(result.price)
        try:
            positions = mt5.positions_get(ticket=result.order)
            if positions and positions[0].price_open > 0:
                return float(positions[0].price_open)
            if getattr(result, "deal", 0):
                deals = mt5.history_deals_get(ticket=result.deal)
                if deals and deals[0].price > 0:
                    return float(deals[0].price)
        except Exception:
            logger.exception("fill price lookup failed for order %s", result.order)
        logger.warning(
            "order %s: broker reported no fill price and none could be looked up - "
            "recording the requested price %s", result.order, requested,
        )
        return float(requested)

    def modify_position(
        self,
        position_id: str,
        stop_loss: float | None = None,
        take_profit: float | None = None,
    ) -> Position:
        ticket = int(position_id)
        raw = mt5.positions_get(ticket=ticket)
        if not raw:
            raise MT5ConnectionError(f"position {position_id} not found")
        existing = raw[0]

        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": existing.symbol,
            "position": ticket,
            "sl": stop_loss if stop_loss is not None else existing.sl,
            "tp": take_profit if take_profit is not None else existing.tp,
        }
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            raise MT5ConnectionError(_trade_error("stop modify", result))
        return self._to_position(mt5.positions_get(ticket=ticket)[0])

    def close_position(self, position_id: str, volume: float | None = None) -> Position:
        ticket = int(position_id)
        raw = mt5.positions_get(ticket=ticket)
        if not raw:
            raise MT5ConnectionError(f"position {position_id} not found")
        existing = raw[0]

        direction = Direction.LONG if existing.type == mt5.ORDER_TYPE_BUY else Direction.SHORT
        close_direction = Direction.SHORT if direction == Direction.LONG else Direction.LONG
        tick = mt5.symbol_info_tick(existing.symbol)
        if tick is None:
            raise MT5ConnectionError(f"symbol_info_tick({existing.symbol}) returned None - cannot price the close")
        price = tick.bid if direction == Direction.LONG else tick.ask

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": existing.symbol,
            "volume": volume or existing.volume,
            "type": _ORDER_TYPE[close_direction],
            "position": ticket,
            "price": price,
            "type_filling": mt5.ORDER_FILLING_IOC,
            "type_time": mt5.ORDER_TIME_GTC,
        }
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            raise MT5ConnectionError(_trade_error("close", result))

        return Position(
            id=position_id,
            symbol=existing.symbol,
            direction=direction,
            lot_size=volume or existing.volume,
            entry_price=existing.price_open,
            stop_loss=existing.sl or None,
            take_profit=existing.tp or None,
            status=PositionStatus.CLOSED,
            opened_at=self._to_utc(existing.time),
            closed_at=datetime.now(timezone.utc),
            realized_pnl=result.profit if hasattr(result, "profit") else None,
        )

    def get_price_value_per_lot(self, symbol: str) -> float | None:
        info = mt5.symbol_info(symbol)
        if info is None:
            return None
        tick_size = info.trade_tick_size or info.point
        if not tick_size:
            return None
        return float(info.trade_tick_value / tick_size)

    def get_symbol_limits(self, symbol: str) -> SymbolLimits | None:
        info = mt5.symbol_info(symbol)
        if info is None:
            return None
        tick_size = info.trade_tick_size or info.point
        if not tick_size:
            return None
        return SymbolLimits(
            volume_min=float(info.volume_min),
            volume_max=float(info.volume_max),
            volume_step=float(info.volume_step),
            value_per_price_per_lot=float(info.trade_tick_value / tick_size),
            commission_per_lot=commission_for(info.path),
        )

    def calc_margin(self, symbol: str, direction: Direction, lots: float, price: float) -> float | None:
        margin = mt5.order_calc_margin(_ORDER_TYPE[direction], symbol, lots, price)
        return float(margin) if margin is not None else None

    def get_closed_position_pnl(self, position_id: str) -> float | None:
        breakdown = self.get_closed_position_breakdown(position_id)
        return breakdown.net if breakdown is not None else None

    def market_entry_price(self, symbol: str, direction: Direction) -> float | None:
        # The same side place_order() fills at, read the same way.
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return None
        price = tick.ask if direction == Direction.LONG else tick.bid
        return float(price) if price and price > 0 else None

    def get_closed_position_breakdown(self, position_id: str) -> ClosedTradePnl | None:
        return summarize_closed_deals(mt5.history_deals_get(position=int(position_id)), self._to_utc)

    def _to_position(self, raw) -> Position:
        return Position(
            id=str(raw.ticket),
            symbol=raw.symbol,
            direction=Direction.LONG if raw.type == mt5.ORDER_TYPE_BUY else Direction.SHORT,
            lot_size=raw.volume,
            entry_price=raw.price_open,
            stop_loss=raw.sl or None,
            take_profit=raw.tp or None,
            status=PositionStatus.OPEN,
            opened_at=self._to_utc(raw.time),
        )
