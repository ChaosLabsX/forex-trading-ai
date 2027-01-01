from __future__ import annotations

import json
import logging
import random
import threading
import time
from dataclasses import dataclass, is_dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine import market_hours, review_scoring, trade_autopsy
from engine.auto_risk import AutoRisk
from engine.config import Settings
from engine.core.interfaces.broker import OrderRefused
from engine.core.interfaces.market_data import MarketDataUnavailable, SymbolUnavailableError
from engine.core.interfaces.strategy import StrategyContext
from engine.core.models import (
    Candle,
    ClosedTradePnl,
    Direction,
    NotificationEvent,
    Position,
    TIMEFRAME_SECONDS,
    Timeframe,
)
from engine.evaluator import READY, ReadinessEvaluator
from engine.gating import StrategyGate
from engine.registry import EngineComposition
from engine.reporting import (
    PAIR_RISK_SET_BACK,
    account_unreadable,
    broker_back,
    broker_down,
    emergency_closed,
    engine_event,
    execution_failed,
    format_readiness_change,
    gate_changed,
    market_closed,
    market_opened,
    next_risk,
    position_unowned,
    stop_protected,
    trade_closed,
    trade_opened,
    trade_recorded,
    trade_unresolved,
    trade_untracked,
)
from engine.supabase_client import SupabaseClient

logger = logging.getLogger("engine.loop")

CONTEXT_TIMEFRAMES = (Timeframe.H1, Timeframe.H4, Timeframe.D1)
# H4 needs to cover EMATrendStrategy's REGIME_SLOW_EMA (200) + margin, or every
# evaluation silently fails at the "insufficient history" check before any
# real logic runs - caught via backtest producing suspiciously zero signals.
CANDLE_COUNT = {Timeframe.H1: 300, Timeframe.H4: 250, Timeframe.D1: 90}

POLL_INTERVAL_SECONDS = 2
EXPIRY_RETRY_SECONDS = 60  # a timed exit the broker refused
HEARTBEAT_INTERVAL_SECONDS = 60
# Dashboard commands (pause / resume / emergency close-all). Every poll is an
# HTTP request, and Supabase logs every request: polling every 2s on both
# engines was ~86,000 requests a day, a large share of the log ingestion that
# took the free plan to 4x its 1 GB quota (2026-10). The poll is only urgent when
# a button could protect money, so:
COMMAND_POLL_SECONDS = 2  # live account holding a position: close-all as fast as ever
COMMAND_POLL_FLAT_SECONDS = 10  # live account, nothing open: only "pause" can matter
COMMAND_POLL_LAB_SECONDS = 15  # demo lab: no real money behind any button
# Rows per candles upsert; the first pass after a start sends whole windows.
CANDLE_PERSIST_CHUNK = 1000
# The candle pass (fetch prices, evaluate, place orders) runs once a minute, this
# many seconds AFTER the minute turns. It used to run every 60s from whenever
# the engine started, so a new hourly bar was evaluated anywhere up to a minute
# after it closed - 45-55s in practice - and the market order filled at a price
# that had moved on from the close the strategy priced its stop and target
# from. On 2026-10-13 GBPJPY moved 14 pips in those 50s: the planned 20-pip
# stop became a 6-pip one and was hit by noise. A few seconds' grace lets the
# first tick of the new hour arrive, which is what closes the old bar in MT5.
CANDLE_PASS_SECOND = 3
# Trailing/breakeven stops react to intra-minute price, so manage open
# positions far more often than the 60s candle cycle (but not every 2s tick -
# a modify only matters when price has meaningfully advanced).
MANAGE_INTERVAL_SECONDS = 5
RECONNECT_BACKOFF_SECONDS = (5, 10, 30, 60)
# Telegram hears about a broker outage only once it has lasted this long AND
# the FX market is open (owner's request, 2026-11-22). A week of heartbeats
# showed nine outages, eight of them at weekends and the ninth a 2-minute blip
# at the broker's nightly rollover - each one two alerts, none actionable. The
# engine still logs every drop and still reconnects at once; only the message
# waits. Long enough to outlast those blips, short enough that a real weekday
# outage is heard about in minutes.
BROKER_DOWN_ALERT_SECONDS = 180
# Consecutive candle passes (one a minute) whose account/position read failed
# before Telegram is told. A single stalled MT5 call is routine and the next
# pass repairs it; five in a row means the engine has stopped trading and
# nobody would otherwise know.
SNAPSHOT_FAILURE_ALERT_PASSES = 5
# A trade row whose position has left the broker but has no closing deal yet is
# left OPEN and re-checked each pass. Normally the deal is there a pass later;
# after this long Telegram is told once, because someone has to look.
UNRESOLVED_CLOSE_ALERT_SECONDS = 600
PAGE_ROWS = 1000  # PostgREST's default cap on one select
# How long the loop will wait for one shadow AI review. A review normally takes
# ~12s; the SDK's own limit is 10 minutes a try, three tries - and the review
# runs on the one thread that also moves stops and listens for close-all, so a
# stalled API call could hold both for half an hour. The verdict gates nothing,
# so past this the loop simply stops waiting for it.
AI_REVIEW_TIMEOUT_SECONDS = 45
# A failed order is looked for in this many later passes (one a minute): the
# broker can fill what the client was told had failed.
UNCONFIRMED_ORDER_PASSES = 3
# Emergency close-all: tries per press, and the pause between them. A requote or
# a moved price is the usual refusal in exactly the market the button is for.
CLOSE_ALL_ATTEMPTS = 3
CLOSE_ALL_RETRY_SECONDS = 1.0
# A bar cannot close in the future. One that says it does was stamped with a
# wrong broker-clock offset, which means every session window is wrong too.
CLOCK_AHEAD_TOLERANCE_SECONDS = 120


def pause_state_path(account_key: str) -> Path:
    """Where this account's pause is remembered between restarts.

    Pause was a flag in memory, so the usual sequence - pause, pull, restart -
    dropped it at the restart, as did a crash or a Windows reboot: the engine
    came back trading with nothing said. A local file rather than the commands
    table so that the state is there even when Supabase is not, beside the
    logs, which is already where per-account engine state lives
    (logs/clock-<account>.json)."""
    return Path(__file__).resolve().parent.parent / "logs" / f"pause-{account_key}.json"


def command_poll_interval(is_lab: bool, flat: bool) -> int:
    """Seconds between dashboard-command polls. `flat` must be True only when a
    position read actually came back empty - unknown counts as holding, so the
    live account's close-all never slows down on a guess."""
    if is_lab:
        return COMMAND_POLL_LAB_SECONDS
    return COMMAND_POLL_FLAT_SECONDS if flat else COMMAND_POLL_SECONDS


def candle_pass_due(now_utc: datetime, last_pass_minute: datetime | None) -> bool:
    """True once per wall-clock minute, from CANDLE_PASS_SECOND past it.

    Anchored to the clock rather than to the last pass, so the pass always lands
    just after the minute - and so just after every hourly close - whenever the
    engine happened to start. A pass that overruns into the next minute is
    followed by the next one straight away, never skipped."""
    minute = now_utc.replace(second=0, microsecond=0)
    return minute != last_pass_minute and now_utc.second >= CANDLE_PASS_SECOND


def candles_to_persist(candles: list[Candle], mark: datetime | None) -> list[Candle]:
    """The CLOSED candles newer than `mark` (the newest one already stored).

    Never the still-forming bar. It used to be re-sent every 60s so the stored
    copy would track it - one request per symbol and timeframe a minute, 48 a
    minute per engine, for a table nothing reads back. A closed bar is final, so
    each is now stored once, the pass after it closes."""
    closed = candles[:-1]
    return closed if mark is None else [c for c in closed if c.time > mark]


def _closed_only(candles: list[Candle]) -> list[Candle]:
    # copy_rates_from_pos(..., 0, ...) includes the current, still-forming bar
    # at the end - indicators must never evaluate against an incomplete bar,
    # or a crossover reading would flip-flop as price moves within the hour.
    return candles[:-1] if len(candles) > 1 else candles


def _notify_all(engine: EngineComposition, event_type: str, message: str) -> None:
    for notifier in engine.notifications:
        try:
            notifier.notify(NotificationEvent(event_type=event_type, message=message))
        except Exception:
            logger.exception("notification provider failed")


def _candle_row(candle) -> dict:
    return {
        "symbol": candle.symbol,
        "timeframe": candle.timeframe.value,
        "time": candle.time.isoformat(),
        "open": candle.open,
        "high": candle.high,
        "low": candle.low,
        "close": candle.close,
        "volume": candle.volume,
    }


class CommandUnfinished(Exception):
    """A dashboard command that could not be completed yet: it stays pending
    and is tried again on the next poll."""


@dataclass
class UnconfirmedOrder:
    """An order whose outcome is unknown and whose position has not been seen - yet."""

    strategy_name: str
    order: object  # ApprovedOrder
    positions_before: set
    signal_id: int | None
    passes_left: int = UNCONFIRMED_ORDER_PASSES


class EngineLoop:
    """Connection management, data persistence, strategy evaluation, and (as of
    Phase 3) risk-checked order execution with trade lifecycle tracking."""

    # Class-level defaults for state added after the tests began building bare
    # loops with EngineLoop.__new__ (scripts/test_*.py): a loop built that way
    # still has every attribute, and - _pause_file being None - never writes a
    # pause file that a real engine on the same machine would then obey.
    _pause_file: Path | None = None
    _paused = False
    # Every position on the account as of this pass's snapshot (all strategies,
    # and any the engine does not own) - the risk budget counts all of them.
    _pass_positions: tuple = ()
    # ticket -> monotonic time first seen gone-from-the-broker with no closing
    # deal; None until the first such ticket. See _reconcile_closed_trades.
    _unresolved_closes: dict | None = None
    _unresolved_alerted: set | None = None
    _snapshot_failures = 0
    _snapshot_alerted = False
    # Orders that raised and may have filled all the same - _adopt_unconfirmed.
    _unconfirmed_orders: tuple = ()
    # Tickets already reported as not the engine's own - _report_unowned.
    _unowned_alerted: frozenset = frozenset()
    # True for the rest of a pass once a position may exist that its snapshot
    # does not hold. Nothing more is evaluated then: every limit counts
    # positions, and the next pass, a minute away, reads the book again.
    _book_unsure = False
    _owners_loaded = False  # the trades table has been read at least once by this process
    # ticket -> trades row that could not be written; retried every pass.
    _unsaved_trades: dict | None = None
    # A close-all in progress - see _emergency_close_all.
    _close_all: dict | None = None
    _auto_risk: AutoRisk | None = None  # live only: each pair's risk from its record

    def __init__(
        self, engine: EngineComposition, supabase: SupabaseClient, settings: Settings | None = None
    ) -> None:
        self._engine = engine
        self._supabase = supabase
        self._settings = settings or Settings()
        self._account_key = self._settings.account_key
        self._gate = StrategyGate(supabase, self._settings)
        if self._settings.live_trading_enabled and self._settings.live_auto_pair_risk:
            self._auto_risk = AutoRisk(supabase, self._settings)
        self._evaluator = ReadinessEvaluator(supabase, self._settings)
        self._connected = False
        self._backoff_index = 0
        # Broker-outage bookkeeping for the Telegram alerts (_ensure_connected):
        # when the link went down (monotonic), and whether Telegram was told.
        self._ever_connected = False
        self._down_since: float | None = None
        self._down_alerted = False
        self._last_heartbeat = 0.0
        self._last_command_poll = 0.0
        # True only once a position read has come back empty - see
        # command_poll_interval. Starts False: unknown is treated as holding.
        self._flat = False
        # Wall-clock minute (UTC) of the last candle pass - see candle_pass_due.
        self._last_candle_minute: datetime | None = None
        # AI reviews of signals fired this pass, run once every order is in
        # (see _run_pending_reviews).
        self._pending_reviews: list[tuple] = []
        self._last_manage = 0.0
        self._last_evaluation = 0.0
        # How Claude's own past verdicts turned out, refreshed on the evaluation
        # cadence rather than per signal - it changes only when trades close, and
        # recomputing it per review would add two Supabase round-trips to every
        # signal to get the same answer.
        self._review_record = review_scoring.EMPTY_RECORD
        # Last market state seen (open?), so an alert fires on the CHANGE only.
        # None until the first look: a restart over a weekend must not
        # announce a close that happened before it.
        self._market_was_open: bool | None = None
        # (strategy_name, symbol) -> timestamp of the last *closed* entry-timeframe
        # bar we evaluated, so we log each closed bar's outcome exactly once
        self._last_evaluated_bar: dict[tuple[str, str], datetime] = {}
        # strategy -> last logged block reason, so a permanent block (e.g. live
        # sizing missing) is reported once rather than every single cycle
        self._logged_blocks: dict[str, str] = {}
        # broker ticket -> owning strategy, refreshed each cycle from `trades`
        self._ticket_owner: dict[str, str] = {}
        # Positions opened during the current candle pass - see _positions_of.
        self._opened_this_pass: list[Position] = []
        # (symbol, timeframe) -> time of the newest CLOSED candle already stored.
        # Only the demo lab stores candles (the live engine would write the same
        # rows again), only closed bars, and all of a pass's new bars in one
        # request - normally one an hour. In-memory on purpose: a restart sends
        # the closed windows once more, which doubles as gap backfill for
        # however long the engine was down.
        self._last_persisted_bar: dict[tuple[str, Timeframe], datetime] = {}
        # Symbols this account's server does not carry - see _skip_unavailable.
        self._unavailable_instruments: set[str] = set()
        # Last provider-wide outage reason, so it is logged on change, not on
        # every symbol of every cycle.
        self._market_data_block: str | None = None
        self._paused = False
        self._pause_file = pause_state_path(self._account_key)
        # Instruments are whatever the configured strategies actually ask for -
        # never a second hardcoded list to fall out of sync with them. Widening a
        # strategy's coverage is then a plugin change, nothing else.
        self._instruments: tuple[str, ...] = tuple(
            dict.fromkeys(sym for s in engine.strategies for sym in s.instruments)
        )
        self._candidates = frozenset(s.name for s in engine.strategies if getattr(s, "candidate", False))
        self._hold_limits = {s.name: s.max_hold_hours for s in engine.strategies if getattr(s, "max_hold_hours", None)}

    # ----------------------------------------------------------- candidates
    #
    # Lab candidates (StrategyPlugin.candidate) are measured by the dozen, so
    # the engine handles them more quietly than a strategy someone is watching.
    # Empty on a live engine, which loads none (registry.lab_strategies).
    _candidates: frozenset[str] = frozenset()
    _hold_limits: dict[str, int] = {}  # strategy -> trading hours, for those with a timed exit
    _expiry_retry_at: dict[str, float] | None = None

    def _tell(self, strategy_name: str, event_type: str, message: str) -> None:
        """Telegram about one signal or trade - not for a candidate, whose
        dozens a day would bury the live account's. Theirs are in the log, the
        database and the dashboard."""
        if strategy_name in self._candidates:
            logger.debug("%s (%s): %s", strategy_name, event_type, message)
            return
        _notify_all(self._engine, event_type, message)

    # ------------------------------------------------------------- identity

    def _account(self):
        return self._gate.account()

    def _account_label(self) -> str:
        account = self._account()
        return account.account_type.upper() if account else self._account_key

    def _is_lab(self) -> bool:
        """The demo account is the laboratory: it owns readiness verdicts."""
        account = self._account()
        return account is not None and account.account_type == "demo"

    def run_forever(self) -> None:
        known = [s.name for s in self._engine.strategies]
        self._gate.sync_strategies(known, {s.name: s.description for s in self._engine.strategies if getattr(s, "description", None)})
        account = self._account()
        if account is None:
            logger.error(
                "account '%s' is not registered - nothing will trade until it is", self._account_key
            )
        else:
            logger.info("engine account: %s (%s)", account.key, account.account_type)

        # TEST_MODE selects sizing style: true = the broker's minimum volume
        # (right for the lab, where trade COUNT is the product), false = real
        # risk-based sizing. On a live account true is the DANGEROUS setting -
        # it places real orders at broker minimum and ignores risk_pct entirely.
        # It comes from .env.live, where it can simply be absent, and the
        # default is true - so refusing to start is the only safe response.
        if account is not None and account.is_live and self._settings.test_mode:
            raise SystemExit(
                f"Refusing to start: TEST_MODE is true on LIVE account '{account.key}'. "
                "That sizes real orders at the broker's minimum volume and ignores "
                "risk_pct entirely. Set TEST_MODE=false in the env file this process "
                "was started with (see .env.live.example)."
            )

        gate = self._gate.gate(known, force=True)
        if gate.account_block:
            logger.warning("ACCOUNT BLOCKED: %s", gate.account_block)

        # A pause outlives the process that received it (pause_state_path).
        self._paused, paused_since = self._load_pause()
        if self._paused:
            logger.warning("starting PAUSED - the pause from %s is still in force", paused_since or "before")

        detail = [gate.account_block] if gate.account_block else []
        if self._paused:
            detail.append(
                f"PAUSED - kept from before the restart ({paused_since or 'time unknown'}). "
                "No new trades until you press Resume."
            )
        if self._refresh_pair_risk():
            gate = self._gate.gate(known)  # with the risks just stored
        limits = self._limits_line(gate)
        if limits:
            detail.append(limits)
        _notify_all(
            self._engine,
            "startup",
            engine_event(
                "🚀",
                "ENGINE STARTED",
                f"{self._account_label()}  ·  {len(known)} strategies  ·  {len(self._instruments)} symbols",
                "\n".join(detail),
            ),
        )
        try:
            while True:
                self._tick()
                time.sleep(POLL_INTERVAL_SECONDS)
        except KeyboardInterrupt:
            logger.info("shutdown requested")
            _notify_all(self._engine, "shutdown", engine_event("⏹", "ENGINE STOPPED", self._account_label()))
        finally:
            if self._engine.broker is not None:
                try:
                    self._engine.broker.disconnect()
                except Exception:
                    logger.exception("error during broker disconnect")

    def _tick(self) -> None:
        self._ensure_connected()
        now = time.monotonic()
        if self._connected and now - self._last_command_poll >= command_poll_interval(self._is_lab(), self._flat):
            self._process_commands()
            self._last_command_poll = now
        # Connected or not: the heartbeat says the ENGINE is alive, and carries
        # broker_connected for the broker. Sent only while connected until
        # 2026-11-22, so a weekend broker outage read to the watchdog as a dead
        # engine ("ENGINE SILENT") while the process was alive and reconnecting.
        if now - self._last_heartbeat >= HEARTBEAT_INTERVAL_SECONDS:
            self._send_heartbeat()
            self._last_heartbeat = now
        wall = datetime.now(timezone.utc)
        if self._connected and candle_pass_due(wall, self._last_candle_minute):
            self._last_candle_minute = wall.replace(second=0, microsecond=0)
            self._refresh_market_data_and_evaluate()
        if self._connected and now - self._last_manage >= MANAGE_INTERVAL_SECONDS:
            self._manage_open_positions()
            self._last_manage = now
        # After the orders AND a first look at the new positions' stops.
        self._run_pending_reviews()
        # Evaluation and the market alerts read only Supabase, so they keep working
        # (and keep reporting) even while the broker is down.
        if now - self._last_evaluation >= self._settings.evaluation_interval_minutes * 60:
            self._run_evaluation()
            self._last_evaluation = now
        self._maybe_send_market_alert()

    # ---------------------------------------------------- strategy lifecycle

    def _run_evaluation(self) -> None:
        # Refreshed on both account types, and before the lab check: the live
        # engine reviews every signal, so it is the one that most needs its
        # reviewer's record to be current.
        self._refresh_review_record()
        if not self._is_lab():
            return  # only the lab judges readiness
        try:
            self._evaluator.run(on_change=self._on_readiness_change)
        except Exception:
            logger.exception("readiness evaluation failed")

    def _refresh_review_record(self) -> None:
        """Rescore Claude's shadow verdicts against closed trades. Skipped
        entirely when no review will ever be asked for, so a deployment with the
        reviewer off pays nothing for it."""
        if self._engine.ai_provider is None:
            return
        if not (self._settings.live_trading_enabled or self._settings.ai_review_enabled):
            return
        record = review_scoring.compute(
            self._supabase, self._account_key, self._engine.ai_provider.model_name
        )
        if record.scored != self._review_record.scored:
            logger.info(
                "AI review record: %s scored (%s approved, %s rejected)",
                record.scored, record.approved.trades_count, record.rejected.trades_count,
            )
        self._review_record = record

    def _on_readiness_change(self, strategy: dict, previous, evaluation) -> None:
        if strategy["name"] in self._candidates and READY not in (previous, evaluation.verdict):
            return  # "almost ready" only means above zero today: fifteen of them cross it all week
        _notify_all(
            self._engine, "readiness_changed", format_readiness_change(strategy, previous, evaluation)
        )
        self._gate.gate([s.name for s in self._engine.strategies], force=True)

    def _maybe_send_market_alert(self) -> None:
        """Telegram when the FX week closes and when it opens, from the LIVE
        engine only - one sender, so no duplicates, and the close carries the
        live account's week. On the clock (engine/market_hours.py), so it fires
        whether or not the broker is connected."""
        account = self._account()
        if account is None or account.account_type != "live":
            return
        now = datetime.now(timezone.utc)
        is_open = market_hours.is_open(now)
        was_open, self._market_was_open = self._market_was_open, is_open
        if was_open is None or was_open == is_open:
            return
        try:
            if is_open:
                message = market_opened(market_hours.jakarta(market_hours.next_close(now)))
            else:
                message = market_closed(market_hours.jakarta(market_hours.next_open(now)),
                                        self._week_trades(now))
            _notify_all(self._engine, "market_hours", message)
            logger.info("market %s alert sent", "open" if is_open else "closed")
        except Exception:
            logger.exception("failed to build/send the market %s alert", "open" if is_open else "closed")

    def _week_trades(self, closed_at: datetime) -> list[dict]:
        """This account's trades closed during the week that just ended."""
        start = market_hours.week_start(closed_at)
        return self._supabase.select(
            "trades",
            {
                "account_key": f"eq.{self._account_key}",
                "status": "eq.CLOSED",
                "void_reason": "is.null",
                "closed_at": f"gte.{start.isoformat()}",
                "select": "symbol,realized_pnl,closed_at",
                "limit": "1000",
            },
        )

    def _ensure_connected(self) -> None:
        broker = self._engine.broker
        if broker is None:
            return

        if broker.is_connected():
            if not self._connected:
                self._broker_back()
            return

        if self._connected:
            self._connected = False
            logger.warning("broker disconnected")
        if self._down_since is None:
            self._down_since = time.monotonic()
        self._maybe_alert_broker_down()

        try:
            broker.connect()
            self._broker_back()
        except Exception as exc:
            wait = RECONNECT_BACKOFF_SECONDS[min(self._backoff_index, len(RECONNECT_BACKOFF_SECONDS) - 1)]
            logger.error("reconnect failed, retrying in %ss: %s", wait, exc)
            self._backoff_index += 1
            time.sleep(wait)

    def _broker_back(self) -> None:
        """The link is up. Telegram gets the all-clear only if it was told of
        the outage: a blip it never heard about needs none, and the first
        connection after a start is already covered by ENGINE STARTED."""
        down_for = time.monotonic() - self._down_since if self._down_since is not None else 0.0
        self._connected = True
        self._backoff_index = 0
        if self._down_alerted:
            logger.info("broker reconnected after %.0fs", down_for)
            _notify_all(self._engine, "broker_connected", broker_back(self._account_label(), down_for))
        elif self._ever_connected:
            logger.info("broker reconnected after %.0fs - not alerted (brief, or market closed)", down_for)
        else:
            logger.info("broker connected")
        self._ever_connected = True
        self._down_since = None
        self._down_alerted = False

    def _maybe_alert_broker_down(self) -> None:
        """Tell Telegram of an outage once it has lasted
        BROKER_DOWN_ALERT_SECONDS while the market is open - once per outage.
        One that began at the weekend is announced if it is still going after
        the open, since that is when it starts to matter."""
        if self._down_alerted or self._down_since is None:
            return
        down_for = time.monotonic() - self._down_since
        if down_for < BROKER_DOWN_ALERT_SECONDS or not market_hours.is_open(datetime.now(timezone.utc)):
            return
        self._down_alerted = True
        logger.warning("broker down %.0fs with the market open - alerting", down_for)
        _notify_all(self._engine, "broker_disconnected", broker_down(self._account_label(), down_for))

    def _live_trading_detail(self) -> str | None:
        """Guard 1's state, published so the dashboard can stop guessing.

        LIVE_TRADING_ENABLED is an environment variable on the VPS, read once at
        process start. Nothing in the database reflects it, so the dashboard had
        no way to know whether the account in front of you can actually place a
        real order - and said so with a hardcoded sentence that went stale and
        started claiming the opposite of the truth.

        Only live accounts report it. On a demo account the flag has no meaning
        (gating.py checks it only for `account.is_live`), and emitting it there
        would invite a reader to think the lab was armed for real money.

        The exact strings are a contract with the dashboard - see
        LIVE_TRADING_ON in dashboard/src/components/Engines.tsx. A live engine
        that predates this reports NULL, which the dashboard renders as
        "unknown" rather than assuming either state.
        """
        account = self._account()
        if account is None or not account.is_live:
            return None
        return "live_trading=on" if self._settings.live_trading_enabled else "live_trading=off"

    def _send_heartbeat(self) -> None:
        # status carries the pause state so the dashboard can show PAUSED vs
        # LIVE - the engine keeps heartbeating and monitoring while paused, it
        # just won't open new trades (see _evaluate_strategies).
        status = "paused" if self._paused else "running"
        try:
            self._supabase.insert(
                "engine_heartbeats",
                [
                    {
                        "status": status,
                        "broker_connected": self._connected,
                        "detail": self._live_trading_detail(),
                        "account_key": self._account_key,
                    }
                ],
            )
            logger.info("heartbeat sent (%s)", status)
        except Exception:
            logger.exception("failed to send heartbeat to Supabase")

    def _immediate_heartbeat(self) -> None:
        # Push the current state right away (e.g. just after a pause/resume) so
        # the dashboard reflects it within its poll interval instead of waiting
        # up to a full HEARTBEAT_INTERVAL_SECONDS for the next scheduled one.
        self._send_heartbeat()
        self._last_heartbeat = time.monotonic()

    def _refresh_market_data_and_evaluate(self) -> None:
        market_data = self._engine.market_data
        if market_data is None:
            return

        broker = self._engine.broker
        account_state = None
        open_positions: list = []
        self._opened_this_pass = []  # the snapshot below already holds every earlier one
        self._book_unsure = False
        if broker is not None:
            try:
                account_state = broker.get_account_state()
                open_positions = broker.get_open_positions()
                self._retry_unsaved()
                self._reconcile_closed_trades(open_positions)
                owners_known = self._refresh_ownership()
                self._adopt_unconfirmed(open_positions)
                if owners_known:
                    self._report_unowned(open_positions)
            except MarketDataUnavailable as exc:
                # Over a closed weekend this is ServerTimeUnavailable, and it is
                # the clock guard doing its job: _daily_stats() stamps deals with
                # the broker's clock, which cannot be measured while EURUSD is
                # not ticking, so it refuses rather than guesses.
                #
                # Refusing is right; a traceback is not. Nothing below can run
                # without account state - and the candle fetch is about to fail
                # on the same unmeasurable clock - so end the cycle here and say
                # it once per state change. Unhandled, it was a full traceback
                # every 60 seconds for the length of every weekend, which is how
                # a real error goes unread.
                self._note_block("account state", exc)
                return
            except Exception:
                # END THE PASS. Carrying on evaluated every symbol against
                # whatever had been read before the failure - account state but
                # an EMPTY position list, if the second read was the one that
                # failed - so the position cap saw "0 open" and each strategy
                # saw no position of its own. A pass that cannot see the book
                # must not trade on it; the next one is a minute away, and the
                # bar it skipped is still the latest closed bar then.
                logger.exception("failed to fetch account state/open positions - skipping this pass")
                self._snapshot_failed()
                return
            self._snapshot_ok()
            self._pass_positions = tuple(open_positions)
            if not owners_known and not self._owners_loaded:
                logger.warning("no strategy evaluated this pass: which positions are ours has not been read yet")
                self._book_unsure = True
            elif self._closes_pending():
                # On record as open, not listed by MT5, and no closing deal: a
                # deal a moment late, or a terminal that has not finished
                # syncing and is listing nothing. Trading now would be trading
                # on an account that only looks flat.
                logger.warning("no strategy evaluated this pass: MT5 does not list a position the record says is open")
                self._book_unsure = True

        upcoming_news: tuple = ()
        if self._engine.news_provider is not None:
            try:
                upcoming_news = tuple(
                    self._engine.news_provider.get_upcoming_events(window_minutes=120)
                )
            except Exception:
                logger.exception("failed to fetch upcoming news events")

        persist = self._is_lab()
        for_candidates: list[tuple[str, dict[Timeframe, list[Candle]]]] = []
        pending_rows: list[dict] = []
        pending_marks: dict[tuple[str, Timeframe], datetime] = {}
        for symbol in self._instruments:
            if symbol in self._unavailable_instruments:
                continue
            candles_by_timeframe: dict[Timeframe, list[Candle]] = {}
            for timeframe in CONTEXT_TIMEFRAMES:
                try:
                    candles = market_data.get_candles(symbol, timeframe, CANDLE_COUNT[timeframe])
                    if not candles:
                        continue
                    # Queue the newly closed bars; they are written in one batch
                    # after the loop (see _persist_candles).
                    to_persist: list[Candle] = []
                    if persist:
                        key = (symbol, timeframe)
                        to_persist = candles_to_persist(candles, self._last_persisted_bar.get(key))
                        if to_persist:
                            pending_rows.extend(_candle_row(c) for c in to_persist)
                            pending_marks[key] = to_persist[-1].time
                    logger.info(
                        "refreshed %s %s: %d candles (%d to store)",
                        symbol, timeframe.value, len(candles), len(to_persist),
                    )
                    candles_by_timeframe[timeframe] = _closed_only(candles)
                    self._market_data_block = None
                except MarketDataUnavailable as exc:
                    # Provider-wide: no symbol can succeed this cycle, so stop
                    # instead of raising the same thing N times. Most often the
                    # broker's UTC offset is not measurable yet because the
                    # market is closed - normal, and self-healing at the open.
                    self._note_block("market data", exc)
                    return
                except SymbolUnavailableError as exc:
                    # Absent on this server, so the other timeframes cannot
                    # succeed either - stop, rather than fail three times.
                    self._skip_unavailable(symbol, exc)
                    break
                except Exception:
                    logger.exception("failed to refresh candles for %s %s", symbol, timeframe.value)

            if symbol in self._unavailable_instruments:
                continue

            if account_state is not None and not self._book_unsure:
                self._evaluate_strategies(
                    symbol, candles_by_timeframe, account_state, open_positions, upcoming_news
                )
                for_candidates.append((symbol, candles_by_timeframe))

        # Candidates last, once every other order of the pass is in: fifteen of
        # them must not make london_breakout_v1's demo trades later than live's.
        if self._candidates:
            for symbol, candles_by_timeframe in for_candidates:
                if self._book_unsure:
                    break
                self._evaluate_strategies(
                    symbol, candles_by_timeframe, account_state, open_positions, upcoming_news, candidates=True
                )
        self._persist_candles(pending_rows, pending_marks)

    def _persist_candles(self, rows: list[dict], marks: dict) -> None:
        """Store a pass's newly closed candles. Marks advance only once every
        chunk is written, so a failed write is simply retried next pass (the
        upsert makes a repeat harmless). Never raises - an archive write must
        not cost a trading cycle."""
        if not rows:
            return
        try:
            for start in range(0, len(rows), CANDLE_PERSIST_CHUNK):
                self._supabase.upsert(
                    "candles", rows[start : start + CANDLE_PERSIST_CHUNK], on_conflict="symbol,timeframe,time"
                )
        except Exception:
            logger.exception("failed to store %d candles - will retry next pass", len(rows))
            return
        self._last_persisted_bar.update(marks)

    def _note_block(self, where: str, exc: Exception) -> None:
        """Announce a provider-wide stall once per state change, not once per cycle.

        Shared by the broker and market-data paths because they stall on the
        same thing - an unmeasurable broker clock - and two independent
        once-only flags would each announce it, which is twice.

        The invariant, learned the hard way: EVERY per-cycle broker call must
        handle MarketDataUnavailable, because any of them can reach _to_utc().
        The three that run on a timer are the account/candle refresh, stop
        management (every 5s), and emergency close-all. Fixing only the first
        left the second flooding the demo lab at 720 tracebacks an hour. The
        rest (_open_trade and what it calls) are reachable only while a
        trade is being placed, which this state already prevents.
        """
        if self._market_data_block != str(exc):
            self._market_data_block = str(exc)
            logger.warning("%s on hold: %s", where, exc)

    def _skip_unavailable(self, symbol: str, exc: Exception) -> None:
        """Retire a symbol this account's server does not have, loudly and once.

        Strategy instrument lists are global while symbol availability is per
        server, so the two disagree the moment a second account is added on a
        different one. MidDE60 is the live account's case: valid on the demo
        server, absent on ICMarketsSC-MT5-3, and retried every 60s for 16 hours
        - 2775 tracebacks, which is how a real error goes unnoticed.

        One alert, then silence. Skips last for the life of the process: a
        broker adding a symbol is rare enough that the next restart is a fine
        time to notice, and re-probing forever is the behaviour being removed.
        """
        self._unavailable_instruments.add(symbol)
        logger.error("%s: skipping for this run - %s", symbol, exc)
        _notify_all(
            self._engine,
            "symbol_unavailable",
            engine_event("🚫", "SYMBOL UNAVAILABLE", self._account_label(), f"{symbol} - skipped"),
        )

    def _refresh_ownership(self) -> bool:
        """Map broker ticket -> owning strategy, from our own trades table.
        False if the table could not be read (the previous map is kept).

        MT5 has no idea which strategy opened a position, so without this every
        strategy sees every other strategy's trades. Two things went wrong as a
        result, both fatal to a research lab:

          * a strategy was BLOCKED from a symbol another strategy happened to
            reach first - and a signal that never fires is never recorded, so
            each strategy's record was biased by its neighbours' luck;
          * strategies opened opposite sides of one symbol on the same bar (a
            real GBPJPY long AND short, seconds apart) because the shared
            position snapshot predated both trades.

        Ownership makes each strategy an independent experiment that shares only
        a price feed. Positions we have no record of (opened by hand, or
        predating this) belong to nobody and stay hidden from every strategy."""
        try:
            rows = self._supabase.select(
                "trades", {"status": "eq.OPEN", "account_key": f"eq.{self._account_key}"}
            )
        except Exception:
            logger.exception("failed to map positions to strategies - keeping the previous map")
            return False
        self._ticket_owner = {r["mt5_ticket"]: r["strategy_name"] for r in rows}
        # A trade whose row could not be written is still ours: without this it
        # left the cap one pass after it opened, and was reported as a stranger's.
        self._ticket_owner.update({t: row["strategy_name"] for t, row in (self._unsaved_trades or {}).items()})
        self._owners_loaded = True
        return True

    def _retry_unsaved(self) -> None:
        """Write the trades rows that could not be written when they opened.
        Checked for first: a write whose answer was lost did land."""
        for ticket, row in list((self._unsaved_trades or {}).items()):
            try:
                found = self._supabase.select(
                    "trades", {"mt5_ticket": f"eq.{ticket}", "select": "mt5_ticket", "limit": "1"})
                if not found:
                    self._supabase.insert("trades", [row])
            except Exception:
                logger.exception("trade %s still not recorded - will retry next pass", ticket)
                continue
            del self._unsaved_trades[ticket]
            logger.info("trade %s recorded on a later try", ticket)
            _notify_all(self._engine, "trade_recorded", trade_recorded(row["symbol"], ticket, self._account_label()))

    def _closes_pending(self) -> bool:
        """Whether a close is unresolved and recent. After
        UNRESOLVED_CLOSE_ALERT_SECONDS someone has been told, and one lost row
        does not stop the account for good."""
        now = time.monotonic()
        return any(now - first < UNRESOLVED_CLOSE_ALERT_SECONDS for first in (self._unresolved_closes or {}).values())

    def _positions_of(self, strategy_name: str, open_positions: list) -> list:
        """This strategy's open positions: the pass's snapshot PLUS whatever
        this pass has opened since it was taken.

        The snapshot is read once, before the first symbol. Every symbol of a
        pass was then checked against it, so signals firing on the same bar
        each saw "0 open" and max_concurrent_trades did not bind inside a pass
        - only across passes. On 2026-11-10 08:00 the live account, capped at
        2, opened four correlated longs on one bar; all four stopped out
        (-4.4R, 2.6% of equity, in one hour). Same-bar clusters are the
        london breakout's normal shape, so this is exactly when the cap is
        needed."""
        seen = {p.id for p in open_positions}
        fresh = [p for p in self._opened_this_pass if p.id not in seen]
        return [p for p in (*open_positions, *fresh) if self._ticket_owner.get(p.id) == strategy_name]

    def _process_commands(self) -> None:
        try:
            # Only this account's commands - with two engines running, each must
            # ignore the other's pause/close instructions.
            pending = self._supabase.select(
                "commands",
                {
                    "status": "eq.pending",
                    "account_key": f"eq.{self._account_key}",
                    "order": "created_at.asc",
                },
            )
        except Exception:
            logger.exception("failed to fetch pending commands")
            return

        for row in pending:
            command_id = row["id"]
            command_type = row["command_type"]
            try:
                if command_type == "pause":
                    self._paused = True
                    self._save_pause(True, "dashboard pause")
                    logger.info("PAUSED via dashboard command")
                    _notify_all(self._engine, "paused", engine_event("⏸", "PAUSED", self._account_label(), "no new trades"))
                    self._immediate_heartbeat()
                elif command_type == "resume":
                    self._paused = False
                    self._save_pause(False, "dashboard resume")
                    logger.info("RESUMED via dashboard command")
                    _notify_all(self._engine, "resumed", engine_event("▶️", "RESUMED", self._account_label()))
                    self._immediate_heartbeat()
                elif command_type == "emergency_close_all":
                    self._emergency_close_all()
                else:
                    logger.warning("unknown command type: %s", command_type)
            except CommandUnfinished as exc:
                logger.warning("command %s (%s) not finished, trying again: %s", command_id, command_type, exc)
                continue
            except Exception:
                logger.exception("failed to process command %s (%s)", command_id, command_type)
                continue

            try:
                self._supabase.update(
                    "commands",
                    {"id": f"eq.{command_id}"},
                    {"status": "processed", "processed_at": datetime.now(timezone.utc).isoformat()},
                )
            except Exception:
                logger.exception("failed to mark command %s processed", command_id)

    def _emergency_close_all(self) -> None:
        broker = self._engine.broker
        if broker is None:
            return
        # Whoever presses this wants OUT - not out, and back in on the next bar.
        # Close-all used to flatten the account and leave the engine armed, so
        # the next signal reopened what had just been closed. Paused FIRST,
        # before anything that can fail, and it stays paused (across restarts
        # too) until Resume is pressed.
        if not self._paused:
            self._paused = True
            self._save_pause(True, "emergency close-all")
            logger.warning("PAUSED by emergency close-all - no new trades until Resume")
        # MT5 can fail to list positions, or list none while it is still syncing.
        # Whatever it does list is closed at once; until the list accounts for
        # every position on record the command stays pending and is tried again
        # on each poll - for UNRESOLVED_CLOSE_ALERT_SECONDS, and then it says
        # what it could not confirm rather than trying for ever.
        now = time.monotonic()
        progress = self._close_all = self._close_all or {
            "since": now, "closed": 0, "announced": False, "told": False}
        out_of_time = now - progress["since"] >= UNRESOLVED_CLOSE_ALERT_SECONDS
        try:
            positions = broker.get_open_positions()
        except MarketDataUnavailable as exc:
            # This is the button someone presses when they want OUT, so it owes
            # them a plain answer rather than a traceback in a log they are not
            # reading. It can only fail this way before the market has ticked
            # once since startup - when no position could be closed anyway -
            # but "nothing happened" must never be something they have to infer.
            logger.error("EMERGENCY CLOSE ALL could not read positions: %s", exc)
            self._close_all = None
            _notify_all(
                self._engine,
                "emergency_close",
                f"Emergency close-all did NOT run - {exc} Nothing was closed. "
                "The market is not trading, so no position can be closed until it reopens. "
                "The engine is PAUSED: it opens nothing until you press Resume. "
                "Press close-all again once the market is open.",
            )
            self._immediate_heartbeat()
            return
        except Exception as exc:
            self._close_all_retry(f"MT5 is not returning the open positions ({exc})", out_of_time)
            return

        logger.warning("EMERGENCY CLOSE ALL: closing %d open position(s)", len(positions))
        if positions and not progress["announced"]:
            progress["announced"] = True
            _notify_all(
                self._engine, "emergency_close",
                f"Emergency close-all triggered: closing {len(positions)} position(s).",
            )
        remaining = list(positions)
        for attempt in range(CLOSE_ALL_ATTEMPTS):
            if attempt:
                time.sleep(CLOSE_ALL_RETRY_SECONDS)
            refused: list = []
            for position in remaining:
                try:
                    broker.close_position(position.id)
                except Exception:
                    logger.exception("failed to close position %s during emergency close-all", position.id)
                    refused.append(position)
            if refused:
                # A timeout can mean "closed, and nobody said so" - so ask what
                # is really still open rather than trust the error.
                try:
                    open_ids = {p.id for p in broker.get_open_positions()}
                    refused = [p for p in refused if p.id in open_ids]
                except Exception:
                    logger.exception("could not re-read positions during emergency close-all")
            remaining = refused
            if not remaining:
                break
        progress["closed"] += len(positions) - len(remaining)

        unlisted = self._open_on_record_only(positions)
        if unlisted and not out_of_time:
            self._close_all_retry(
                f"MT5 does not list {', '.join(unlisted)}, open according to the record", out_of_time)
        self._close_all = None
        # The result, not just the intention: a close that failed used to leave
        # "closing N position(s)" as the last word on the subject.
        _notify_all(
            self._engine,
            "emergency_close",
            emergency_closed(self._account_label(), progress["closed"], remaining, unlisted),
        )
        self._immediate_heartbeat()

    def _close_all_retry(self, why: str, out_of_time: bool) -> None:
        """Leave the close-all pending, having said so once - or, out of time,
        say plainly that it was not done and stop."""
        if not out_of_time:
            if not self._close_all["told"]:
                self._close_all["told"] = True
                _notify_all(
                    self._engine,
                    "emergency_close",
                    f"Emergency close-all is NOT finished: {why}. Trying again every few seconds. The engine is "
                    "PAUSED. If you cannot wait, close them in MT5.",
                )
            raise CommandUnfinished(why)
        self._close_all = None
        logger.error("EMERGENCY CLOSE ALL gave up: %s", why)
        _notify_all(
            self._engine,
            "emergency_close",
            f"Emergency close-all was NOT done: {why}, for 10 minutes. Close your positions in MT5 now. The engine "
            "is PAUSED; press close-all again to have it retry.",
        )
        self._immediate_heartbeat()

    def _open_on_record_only(self, positions: list) -> list[str]:
        """"SYMBOL #ticket" of every trade our record has open that MT5 neither
        lists nor has a closing deal for."""
        try:
            rows = self._supabase.select(
                "trades", {"status": "eq.OPEN", "account_key": f"eq.{self._account_key}"})
            symbols = {r["mt5_ticket"]: r["symbol"] for r in rows}
        except Exception:
            logger.exception("could not read the open trades on record - using the last known")
            symbols = {ticket: "position" for ticket in self._ticket_owner}
        symbols.update({ticket: row["symbol"] for ticket, row in (self._unsaved_trades or {}).items()})
        listed = {p.id for p in positions}
        missing = []
        for ticket, symbol in symbols.items():
            if ticket in listed:
                continue
            try:
                closed = self._engine.broker.get_closed_position_breakdown(ticket) is not None
            except Exception:
                closed = False
            if not closed:
                missing.append(f"{symbol} #{ticket}")
        return missing

    def _manage_open_positions(self) -> None:
        """Per-cycle breakeven/trailing-stop management. Purely protective (it
        only ever tightens a stop toward profit), so it runs even while paused -
        pausing stops opening new trades, not guarding open ones."""
        broker = self._engine.broker
        execution_engine = self._engine.execution_engine
        market_data = self._engine.market_data
        if broker is None or execution_engine is None or market_data is None:
            return

        try:
            positions = broker.get_open_positions()
            self._flat = not positions
        except MarketDataUnavailable as exc:
            # self._flat is left as it was: positions cannot change while the
            # market is shut, which is the only time this fires.
            #
            # The same unmeasurable clock as the evaluation path, reached by a
            # different road: _to_position() stamps opened_at with the broker's
            # offset, so merely READING positions fails on a market that has not
            # ticked since this process started.
            #
            # This runs every 5 seconds, and only on an account that actually
            # holds positions - which is why the demo lab drowned in tracebacks
            # over the 2026-09-12 weekend while the live engine, flat at the
            # time, looked clean. Standing down costs nothing: stops only need
            # managing when prices move, and prices are not moving.
            self._note_block("stop management", exc)
            return
        except Exception as exc:
            self._flat = False  # unknown counts as holding: keep close-all fast
            # Once per distinct failure, not every 5 seconds: a failed read
            # raises now, and an outage would otherwise write a traceback 720
            # times an hour. The candle pass alerts if it goes on.
            if self._market_data_block != str(exc):
                self._market_data_block = str(exc)
                logger.exception("failed to fetch open positions for stop management")
            return

        for position in positions:
            if self._close_if_expired(position, broker):
                continue
            try:
                tick = market_data.get_latest_tick(position.symbol)
            except Exception:
                logger.exception("failed to fetch tick for %s during management", position.symbol)
                continue
            try:
                updated = execution_engine.manage_open_position(position, tick, broker)
            except Exception:
                logger.exception("failed managing position %s", position.id)
                continue
            if updated is not None:
                self._on_stop_moved(position, updated)

    def _close_if_expired(self, position: Position, broker) -> bool:
        """Close a trade whose strategy gave it a time limit that has passed.

        Only for strategies that declare one (StrategyPlugin.max_hold_hours);
        today those are lab candidates, so no live trade can be closed here. A
        refused close (market shut, requote) is tried again each minute, and
        the trade's stop is managed meanwhile."""
        if not self._hold_limits:
            return False  # a live engine ends here
        limit = self._hold_limits.get(self._ticket_owner.get(position.id, ""))
        if limit is None:
            return False
        if market_hours.trading_hours_between(position.opened_at, datetime.now(timezone.utc)) < limit:
            return False
        if self._expiry_retry_at is None:
            self._expiry_retry_at = {}
        if time.monotonic() < self._expiry_retry_at.get(position.id, 0.0):
            return False
        try:
            broker.close_position(position.id)
        except Exception as exc:
            self._expiry_retry_at[position.id] = time.monotonic() + EXPIRY_RETRY_SECONDS
            logger.warning("timed exit of %s %s not done, trying again in a minute: %s", position.symbol, position.id, exc)
            return False
        self._expiry_retry_at.pop(position.id, None)
        logger.info("TIMED EXIT: %s %s closed after %dh", position.symbol, position.id, limit)
        return True

    @staticmethod
    def _is_protected(position: Position) -> bool:
        """Stop at or beyond entry - the trade can no longer lose on price
        (commission is still charged, so a stop-out here nets minus the fees)."""
        if position.stop_loss is None:
            return False
        if position.direction == Direction.LONG:
            return position.stop_loss >= position.entry_price
        return position.stop_loss <= position.entry_price

    def _on_stop_moved(self, before: Position, after: Position) -> None:
        try:
            self._supabase.update(
                "trades", {"mt5_ticket": f"eq.{after.id}"}, {"stop_loss": after.stop_loss}
            )
        except Exception:
            logger.exception("failed to sync moved stop for trade %s", after.id)

        strategy = self._ticket_owner.get(after.id, "unknown")
        logger.info(
            "stop moved: %s %s (%s) -> %s", strategy, after.symbol, after.id, after.stop_loss
        )

        # Push ONCE per trade - when its stop first reaches entry. Later trailing
        # steps are real but incremental: a runner to +3R fired four near
        # -identical alerts, none of which asked anything of you. Those live in
        # the log now. The crossing to breakeven is the one that matters.
        if self._is_protected(after) and not self._is_protected(before):
            self._tell(
                strategy,
                "stop_protected",
                stop_protected(after, strategy, self._account_label()),
            )

    def _evaluate_strategies(
        self,
        symbol: str,
        candles_by_timeframe: dict[Timeframe, list[Candle]],
        account_state,
        open_positions: list,
        upcoming_news: tuple,
        candidates: bool = False,
    ) -> None:
        if self._paused:
            return
        gate = self._gate.gate([s.name for s in self._engine.strategies])
        self._announce_gate_changes()
        for strategy in self._engine.strategies:
            if symbol not in strategy.instruments or self._book_unsure:
                continue
            if (strategy.name in self._candidates) != candidates:
                continue
            if strategy.name not in gate.eligible:
                # No fallback: if the registry doesn't clear it, it doesn't trade.
                self._log_block_once(strategy.name, gate.blocked.get(strategy.name, "not eligible"))
                continue
            self._logged_blocks.pop(strategy.name, None)
            if not all(tf in candles_by_timeframe and candles_by_timeframe[tf] for tf in strategy.required_timeframes):
                continue

            entry_timeframe = strategy.required_timeframes[0]
            latest_closed_bar_time = candles_by_timeframe[entry_timeframe][-1].time
            dedupe_key = (strategy.name, symbol)
            first_look = dedupe_key not in self._last_evaluated_bar  # since this process started
            if self._last_evaluated_bar.get(dedupe_key) == latest_closed_bar_time:
                continue  # already evaluated this closed bar - avoid duplicate log rows

            # Only this strategy's own positions. Each strategy is an
            # independent experiment that happens to share a price feed; showing
            # it a neighbour's trades is what let them block each other and hedge
            # the same symbol on one bar.
            own_positions = self._positions_of(strategy.name, open_positions)

            try:
                context = StrategyContext(
                    symbol=symbol,
                    candles_by_timeframe=candles_by_timeframe,
                    account_state=account_state,
                    open_positions=own_positions,
                    upcoming_news=upcoming_news,
                )
                evaluation = strategy.evaluate(context)
            except Exception:
                logger.exception("strategy %s failed evaluating %s", strategy.name, symbol)
                continue

            self._last_evaluated_bar[dedupe_key] = latest_closed_bar_time

            # Log the signal FIRST, so a resulting trade can carry its signal_id -
            # the key that later joins the trade's realized outcome back to Claude's
            # shadow review of it. The risk decision isn't known yet; it's written
            # onto the signal row by _update_signal_risk once routing returns.
            signal_id = self._log_signal(strategy.name, symbol, evaluation)

            refusal = None
            if evaluation.signal is not None:
                refusal = self._timing_refusal(entry_timeframe, latest_closed_bar_time)
                if refusal is None and first_look:
                    refusal = self._already_traded(strategy.name, symbol, entry_timeframe, latest_closed_bar_time)
            if refusal is not None:
                # Recorded as fired-and-refused, like any other risk refusal, so
                # check_engine_health.py can say why nothing was traded.
                logger.info("signal refused: %s %s - %s", strategy.name, symbol, refusal)
                self._tell(strategy.name, "signal_rejected", f"{strategy.name} {symbol}: {refusal}")
                self._update_signal_risk(signal_id, False, refusal)
            elif evaluation.signal is not None:
                logger.info("SIGNAL fired: %s %s %s", strategy.name, symbol, evaluation.signal.direction.value)
                # No Telegram for a fired signal: it is immediately followed by
                # either an OPEN alert or a rejection, so announcing it as well
                # just doubles the traffic to say the same thing.
                # Own positions again, so max_concurrent_trades caps each
                # strategy rather than being a shared pool they race for -
                # whoever lost that race had a signal silently dropped.
                risk_approved, risk_reason = self._route_through_risk_engine(
                    strategy.name, evaluation.signal, account_state, own_positions, signal_id
                )
                self._update_signal_risk(signal_id, risk_approved, risk_reason)
                if signal_id is not None and not candidates:  # each review is a paid call
                    # Reviewed after the pass, not here: a review takes ~12s, and
                    # here it held up every later symbol's order by that long.
                    self._pending_reviews.append((signal_id, evaluation.signal, context))
            else:
                logger.log(logging.DEBUG if candidates else logging.INFO,
                           "no signal: %s %s - %s", strategy.name, symbol, evaluation.reason)

    def _run_pending_reviews(self) -> None:
        """Run the AI reviews queued during the candle pass.

        The review is shadow-only - it never changes a trade - so nothing is lost
        by doing it seconds later, once every order of the pass has gone in and
        the new positions have had a first stop check. Each review still blocks
        the loop while it runs (~12s at effort "high", 45s at most), so ONE is
        run per tick: a bar with four signals used to hold up stop management
        and the close-all button for all four in a row."""
        if self._pending_reviews:
            self._review_with_ai(*self._pending_reviews.pop(0))

    def _should_review(self) -> bool:
        """Whether to spend an Opus call reviewing this signal.

        Live: always. Every real-money signal is worth an opinion.

        Demo: only when ai_review_enabled is on, and then only for a random
        ai_review_sample_pct of signals. This used to be gated on
        live_trading_enabled alone, which had a circularity worth naming - the
        track record that would justify trusting the reviewer could not start
        accumulating until live trading was already on, so the evidence was
        always going to arrive after the decision it was meant to inform. The
        lab produces real fills on real prices; scoring against those is what
        makes going live start with a record instead of a blank page.

        Sampling is random rather than "first N per hour" on purpose: a
        time-based rule would systematically over-sample quiet sessions, and
        session is correlated with volatility and therefore with outcome. That
        biased subset would then be the evidence base for the whole comparison.
        """
        if self._settings.live_trading_enabled:
            return True
        if not self._settings.ai_review_enabled:
            return False
        return random.random() < (self._settings.ai_review_sample_pct / 100.0)

    def _review_with_ai(self, signal_id: int, signal, context: StrategyContext) -> None:
        """Shadow mode: logs Claude's opinion for later comparison, never
        gates execution - RiskEngine's decision already ran before this."""
        ai_provider = self._engine.ai_provider
        if ai_provider is None or not self._should_review():
            return

        # On a worker thread only so that the wait can be bounded - see
        # AI_REVIEW_TIMEOUT_SECONDS. The loop still waits for the answer in the
        # ordinary case, exactly as before; an abandoned call is left to time
        # out by itself (daemon thread) and its verdict is discarded.
        outcome: dict = {}
        track_record = self._review_record.summary_for_prompt()

        def ask() -> None:
            try:
                outcome["verdict"] = ai_provider.review_signal(signal, context, track_record=track_record)
            except Exception as exc:  # reported below, on the loop's thread
                outcome["error"] = exc

        worker = threading.Thread(target=ask, name="ai-review", daemon=True)
        worker.start()
        worker.join(AI_REVIEW_TIMEOUT_SECONDS)
        if worker.is_alive():
            logger.warning(
                "AI review of signal %s still running after %ss - not waiting (shadow only, nothing depends on it)",
                signal_id, AI_REVIEW_TIMEOUT_SECONDS,
            )
            return
        if "error" in outcome:
            logger.error("AI review failed for signal %s", signal_id, exc_info=outcome["error"])
            return
        verdict = outcome["verdict"]

        logger.info(
            "AI review: signal=%s approved=%s confidence=%.2f", signal_id, verdict.approved, verdict.confidence
        )
        try:
            self._supabase.insert(
                "ai_reviews",
                [
                    {
                        "signal_id": signal_id,
                        # from the provider, never a second hardcoded copy - the
                        # stored label must be the model that actually ran
                        "model": ai_provider.model_name,
                        "approved": verdict.approved,
                        "confidence": verdict.confidence,
                        "rationale": verdict.rationale,
                    }
                ],
            )
        except Exception:
            logger.exception("failed to persist AI review for signal %s", signal_id)

    def _route_through_risk_engine(
        self, strategy_name: str, signal, account_state, open_positions, signal_id=None
    ) -> tuple:
        risk_engine = self._engine.risk_engine
        broker = self._engine.broker
        if risk_engine is None:
            return None, "no risk engine configured - signal not traded"
        if broker is None:
            return None, "no broker configured - signal not traded"

        try:
            decision = risk_engine.validate_signal(
                signal,
                self._with_risk_inputs(account_state),
                open_positions,
                broker,
                risk_pct=self._risk_pct_for(strategy_name, signal.symbol),
                **({"max_open": len(self._instruments)} if strategy_name in self._candidates else {}),
            )
        except Exception:
            logger.exception("risk engine failed validating %s %s", strategy_name, signal.symbol)
            return False, "risk engine raised an exception - see logs"

        if not decision.approved:
            logger.info("signal rejected by risk engine: %s %s - %s", strategy_name, signal.symbol, decision.reason)
            self._tell(strategy_name, "signal_rejected", f"{strategy_name} {signal.symbol}: {decision.reason}")
        elif decision.order is not None:
            failure = self._open_trade(strategy_name, decision.order, signal_id)
            if failure:
                # The risk decision stands, and the row now also says the trade
                # does not exist - it used to read "approved" and nothing more.
                return decision.approved, f"{decision.reason} - {failure}"

        return decision.approved, decision.reason

    def _update_signal_risk(self, signal_id, approved, reason) -> None:
        """Write the risk decision back onto the signal row. The signal is logged
        before the decision is known (so a trade can carry its signal_id), so the
        risk_approved/risk_reason columns are filled in here, after routing."""
        if signal_id is None:
            return
        try:
            self._supabase.update(
                "signals",
                {"id": f"eq.{signal_id}"},
                {"risk_approved": approved, "risk_reason": reason},
            )
        except Exception:
            logger.exception("failed to record risk decision on signal %s", signal_id)

    def _open_trade(self, strategy_name: str, approved_order, signal_id=None) -> str | None:
        """Place the order and record the trade. Returns None when a position
        now exists; otherwise what happened, for the signal's own row."""
        broker = self._engine.broker
        execution_engine = self._engine.execution_engine
        if broker is None or execution_engine is None:
            logger.warning("cannot execute %s: broker or execution_engine not configured", strategy_name)
            return "ORDER NOT PLACED: broker or execution engine not configured"

        # Snapshot before executing - a client-side error (e.g. a timeout)
        # doesn't guarantee the broker didn't actually fill the order. Found
        # live: an order that raised MT5ConnectionError(timeout) had in fact
        # filled - without this check it becomes a real position with no
        # trades row, invisible to reconciliation forever.
        try:
            positions_before = {p.id for p in broker.get_open_positions()}
        except Exception as exc:
            # The book cannot be read, so an order sent now could not be told
            # apart from one that failed - the recovery below compares against
            # this snapshot. Not sending it is the only safe answer. And it
            # must be caught HERE: a failed read raises since 2026-12-26
            # (mt5_broker._fail_unless_empty), and nothing above this catches
            # it, so it would end the process in the middle of a pass.
            logger.exception("positions unreadable before the order for %s %s - not sending it",
                             strategy_name, approved_order.signal.symbol)
            why = f"positions could not be read just before the order ({exc})"
            # Nothing was sent, so the bar may be looked at again on the next
            # pass, when the book can be read - as may the symbols after it.
            self._book_unsure = True
            self._last_evaluated_bar.pop((strategy_name, approved_order.signal.symbol), None)
            self._tell(
                strategy_name,
                "execution_failed",
                execution_failed(approved_order.signal, strategy_name, self._account_label(), why),
            )
            return f"ORDER NOT PLACED: {why}"

        try:
            position = execution_engine.execute(approved_order, broker)
        except OrderRefused as exc:
            # A definite no, so there is nothing to look for. The broker's own
            # words, not "see logs" - the alert has to be judgeable on sight
            # (engine/reporting.py::execution_failed).
            logger.warning("order refused for %s %s: %s", strategy_name, approved_order.signal.symbol, exc)
            self._tell(
                strategy_name,
                "execution_failed",
                execution_failed(approved_order.signal, strategy_name, self._account_label(), str(exc)),
            )
            return f"ORDER NOT PLACED: {exc}"
        except Exception as exc:
            logger.exception("order outcome unknown for %s %s", strategy_name, approved_order.signal.symbol)
            try:
                position = self._match_order(broker.get_open_positions(), approved_order, positions_before)
            except Exception:
                logger.exception("could not check whether the order filled anyway")
                position = None
            if position is None:
                # Not visible now is not proof it never filled. The next passes
                # look for it (_adopt_unconfirmed), and until the first of them
                # nothing else opens: the cap and the budget count positions,
                # and there may be one they cannot see.
                why = f"{exc} - it MAY have filled. Checking for the next few minutes"
                self._book_unsure = True
                self._unconfirmed_orders = (*self._unconfirmed_orders, UnconfirmedOrder(
                    strategy_name, approved_order, positions_before, signal_id))
                self._tell(
                    strategy_name,
                    "execution_failed",
                    execution_failed(approved_order.signal, strategy_name, self._account_label(), why, certain=False),
                )
                return f"ORDER UNCERTAIN: {why}"
            logger.warning(
                "order for %s %s actually filled despite a client-side error - recovered as ticket %s",
                strategy_name, approved_order.signal.symbol, position.id,
            )
            self._tell(
                strategy_name,
                "trade_recovered",
                f"{strategy_name} {approved_order.signal.symbol}: order filled despite a client-side "
                f"error - recovered as ticket {position.id}.",
            )

        # Count it against this strategy's cap for the rest of the pass, before
        # anything that can fail: the position exists at the broker either way.
        self._ticket_owner[position.id] = strategy_name
        self._opened_this_pass.append(position)
        self._persist_opened_trade(strategy_name, position, signal_id)
        return None

    @staticmethod
    def _match_order(positions, approved_order, positions_before: set) -> Position | None:
        """The position this order became, among those that were not there
        before it - or None. Up to the size ordered, not exactly it: an IOC
        order can fill in part, which MT5 reports as an error."""
        signal = approved_order.signal
        for position in positions:
            if position.id in positions_before:
                continue
            if (
                position.symbol == signal.symbol
                and position.direction == signal.direction
                and position.lot_size <= approved_order.lot_size + 1e-9
            ):
                return position
        return None

    def _adopt_unconfirmed(self, open_positions: list) -> None:
        """Take ownership of an order that raised and filled all the same.

        Without a trades row such a position is invisible: not counted by the
        cap, not recorded when it closes, absent from the dashboard. Records
        only - it sends no order."""
        if not self._unconfirmed_orders:
            return
        waiting = []
        for item in self._unconfirmed_orders:
            unowned = [p for p in open_positions if p.id not in self._ticket_owner]
            position = self._match_order(unowned, item.order, item.positions_before)
            if position is not None:
                logger.warning("order for %s %s had filled after all - recovered as ticket %s",
                               item.strategy_name, position.symbol, position.id)
                self._tell(
                    item.strategy_name,
                    "trade_recovered",
                    f"{item.strategy_name} {position.symbol}: the order reported as failed had filled - "
                    f"recovered as ticket {position.id}.",
                )
                self._ticket_owner[position.id] = item.strategy_name
                self._persist_opened_trade(item.strategy_name, position, item.signal_id)
            elif item.passes_left > 1:
                item.passes_left -= 1
                waiting.append(item)
        self._unconfirmed_orders = tuple(waiting)

    def _report_unowned(self, open_positions: list) -> None:
        """Say once, on a live account, that a position is open which no trades
        row accounts for: opened by hand, or a fill the engine never heard of.
        It used to be hidden from everything. Live only - the lab has no money
        at stake and old positions of its own."""
        if not self._is_live_engine():
            return
        for position in open_positions:
            if position.id in self._ticket_owner or position.id in self._unowned_alerted:
                continue
            self._unowned_alerted = self._unowned_alerted | {position.id}
            logger.warning("position %s (%s) is open with no trades row", position.id, position.symbol)
            _notify_all(self._engine, "position_unowned", position_unowned(position, self._account_label()))

    def _risk_amount(self, position) -> float | None:
        """Account-currency amount this trade puts at risk if its initial stop
        is hit. Recorded at open because trailing later rewrites stop_loss - and
        without it, R-multiples (and therefore every readiness verdict) become
        uncomputable for this trade forever."""
        broker = self._engine.broker
        if broker is None or position.stop_loss is None:
            return None
        if not position.entry_price or position.entry_price <= 0:
            # No real price is zero. Computing from one gives |0 - stop|, a
            # figure ~2,400x too large that silently turns every R into ~0 -
            # which is what the live server's result.price = 0.0 did. No R is
            # honest; a wrong R poisons the verdict. See MT5BrokerAdapter._fill_price.
            logger.error("position %s has entry price %s - not computing risk from it",
                         position.id, position.entry_price)
            return None
        try:
            value_per_price = broker.get_price_value_per_lot(position.symbol)
        except Exception:
            logger.exception("failed to read tick value for %s", position.symbol)
            return None
        if not value_per_price:
            return None
        distance = abs(position.entry_price - position.stop_loss)
        return distance * value_per_price * position.lot_size

    def _persist_opened_trade(self, strategy_name: str, position, signal_id=None) -> None:
        risk_amount = self._risk_amount(position)
        if risk_amount is None:
            logger.warning(
                "no risk_amount for trade %s - it will be excluded from R-based evaluation",
                position.id,
            )
        row = {
            "mt5_ticket": position.id,
            "strategy_name": strategy_name,
            # The signal this trade was opened from - the key that joins
            # its realized outcome to Claude's shadow review. NULL for
            # orphan-recovered trades (no signal row to point at).
            "signal_id": signal_id,
            "symbol": position.symbol,
            "direction": position.direction.value,
            "lot_size": position.lot_size,
            "entry_price": position.entry_price,
            "stop_loss": position.stop_loss,
            "initial_stop_loss": position.stop_loss,
            "risk_amount": risk_amount,
            "take_profit": position.take_profit,
            "status": "OPEN",
            "opened_at": position.opened_at.isoformat(),
            "account_key": self._account_key,
        }
        try:
            self._supabase.insert("trades", [row])
            tracked = True
        except Exception:
            # SupabaseClient already retried this past any transient failure, so
            # reaching here means the row is genuinely not there. Kept, and tried
            # again every pass (_retry_unsaved).
            tracked = False
            if self._unsaved_trades is None:
                self._unsaved_trades = {}
            self._unsaved_trades[position.id] = row
            logger.exception("failed to persist opened trade %s", position.id)

        logger.info(
            "TRADE OPENED: %s %s %s %s lot @ %s",
            strategy_name, position.symbol, position.direction.value, position.lot_size, position.entry_price,
        )
        self._tell(
            strategy_name,
            "trade_opened",
            trade_opened(position, strategy_name, self._account_label(), risk_amount),
        )
        if not tracked:
            # The OPEN alert above has just told the user this trade is in hand.
            # Leaving that uncorrected is the actual harm: a position no row
            # exists for is invisible to _reconcile_closed_trades() forever, so
            # without this the only symptom is a trade that never closes in the
            # dashboard - which nobody reads as "the write failed". One log line
            # was never going to be enough for a position holding real money.
            logger.error(
                "position %s (%s) is OPEN at the broker with no trades row - untracked",
                position.id, position.symbol,
            )
            self._tell(
                strategy_name,
                "trade_untracked",
                trade_untracked(position, strategy_name, self._account_label()),
            )

    def _reconcile_closed_trades(self, open_positions: list) -> None:
        broker = self._engine.broker
        if broker is None:
            return

        open_tickets = {p.id for p in open_positions}
        try:
            # MUST filter by account. Without it every engine reconciles every
            # OTHER account's trades: it looks up a ticket that was never in its
            # terminal, concludes the position closed, and writes CLOSED with a
            # null P&L. Two engines then race to destroy each other's data - and
            # since the evaluator skips trades with no P&L, the lab silently
            # collects nothing at all while looking healthy.
            open_trade_rows = self._supabase.select(
                "trades", {"status": "eq.OPEN", "account_key": f"eq.{self._account_key}"}
            )
        except Exception:
            logger.exception("failed to fetch open trades from Supabase for reconciliation")
            return

        for row in open_trade_rows:
            ticket = row["mt5_ticket"]
            if ticket in open_tickets:
                (self._unresolved_closes or {}).pop(ticket, None)  # listed again: it never closed
                continue  # still open

            try:
                breakdown = broker.get_closed_position_breakdown(ticket)
            except Exception:
                logger.exception("failed to fetch closed P&L for ticket %s", ticket)
                breakdown = None

            if breakdown is None:
                # NOT CLOSED on this evidence. The position is missing from the
                # broker's list but its history holds no closing deal - which is
                # also what a position that is still open looks like when the
                # deal history is a moment behind, or unreadable. This used to
                # write CLOSED with no result, permanently: the trade dropped
                # out of the verdict, the live record and the cap, with nothing
                # said. A row is closed only on a closing deal; until then it
                # stays OPEN and is asked about again next pass.
                self._close_unresolved(row)
                continue
            if self._unresolved_closes:
                self._unresolved_closes.pop(ticket, None)

            net = breakdown.net
            closed = {
                "status": "CLOSED",
                "realized_pnl": net,
                # The same split Telegram already reports (win before
                # fees, loss all-in). Stored so the dashboard can make
                # that distinction too - previously the parts were
                # computed here and thrown away, leaving one number that
                # could not separate a thin win from its costs. Purely
                # additive: realized_pnl stays the source of truth for
                # every statistic. See migration 0015.
                "gross_profit": breakdown.gross_profit if breakdown else None,
                "commission": breakdown.commission if breakdown else None,
                "swap": breakdown.swap if breakdown else None,
                "closed_at": datetime.now(timezone.utc).isoformat(),
            }
            autopsy = self._trade_autopsy(row, breakdown)
            if not self._persist_close(ticket, closed, autopsy):
                continue

            net_text = f"{net:+.2f}" if net is not None else "unknown"
            logger.info(
                "TRADE CLOSED: %s %s ticket=%s net=%s", row["strategy_name"], row["symbol"], ticket, net_text
            )
            self._tell(
                row.get("strategy_name", ""),
                "trade_closed",
                trade_closed(
                    row["symbol"],
                    row.get("direction"),
                    breakdown,
                    strategy=row.get("strategy_name", ""),
                    account=self._account_label(),
                    exit_note=trade_autopsy.describe(autopsy),
                    risk_note=self._next_risk_note(row.get("strategy_name", ""), row["symbol"]),
                ),
            )

    def _persist_close(self, ticket: str, closed: dict, autopsy: dict) -> bool:
        """Mark the trade CLOSED, with its autopsy when there is one.

        The autopsy is a nice-to-have and must never stop the close itself: if
        the write with it fails (e.g. migration 0017 not applied yet, so the
        columns don't exist), the close is retried without it. A trade left OPEN
        in the table would be re-checked forever and never counted."""
        where = {"mt5_ticket": f"eq.{ticket}"}
        if autopsy:
            try:
                self._supabase.update("trades", where, {**closed, **autopsy})
                return True
            except Exception:
                logger.exception("closing trade %s with its autopsy failed - retrying without it", ticket)
        try:
            self._supabase.update("trades", where, closed)
            return True
        except Exception:
            logger.exception("failed to persist closed trade %s", ticket)
            return False

    def _trade_autopsy(self, row: dict, breakdown) -> dict:
        """How the trade ended and how far it went for/against us
        (engine/trade_autopsy.py). Each part is best-effort and independent:
        a missing price feed costs the excursions, not the exit reason. Never
        raises - this runs inside the close."""
        if breakdown is None:
            return {}
        result: dict = {}
        try:
            entry = float(row["entry_price"])
            stop = float(row.get("initial_stop_loss") or row["stop_loss"])
            result["exit_reason"] = trade_autopsy.classify_exit(
                row["direction"], entry, stop, breakdown.exit_price, breakdown.exit_how
            )
            if breakdown.exit_price is not None:
                result["exit_price"] = breakdown.exit_price
        except Exception:
            logger.exception("could not classify how trade %s ended", row.get("mt5_ticket"))
            return result
        market_data = self._engine.market_data
        if market_data is None:
            return result
        try:
            opened = datetime.fromisoformat(row["opened_at"])
            now = datetime.now(timezone.utc)
            timeframe, count = trade_autopsy.bars_request(opened, now)
            bars = trade_autopsy.bars_during(
                market_data.get_history(row["symbol"], timeframe, count),
                timeframe, opened, breakdown.exit_time or now,
            )
            best, worst = trade_autopsy.excursions(row["direction"], entry, stop, bars, breakdown.exit_price)
            if best is not None:
                result["max_favorable_r"] = best
                result["max_adverse_r"] = worst
        except Exception:
            logger.exception("could not measure the excursions of trade %s", row.get("mt5_ticket"))
        return result

    # ------------------------------------------------------------ pause state

    def _load_pause(self) -> tuple[bool, str]:
        """(paused, since) as remembered on disk. No file means not paused. A
        file that cannot be read means PAUSED: the only reason one exists is
        that a pause or a close-all was once asked for, and guessing "resume"
        is the direction that opens trades."""
        path = self._pause_file
        if path is None or not path.exists():
            return False, ""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return bool(data.get("paused")), str(data.get("since") or "")
        except Exception:
            logger.exception("pause file %s is unreadable - starting paused", path)
            return True, "unreadable pause file"

    def _save_pause(self, paused: bool, why: str) -> None:
        path = self._pause_file
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({
                    "paused": paused,
                    "since": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                    "why": why,
                }),
                encoding="utf-8",
            )
        except Exception:
            logger.exception("could not write pause state to %s - it will not survive a restart", path)

    # ------------------------------------------------------- live risk inputs

    def _is_live_engine(self) -> bool:
        if not self._settings.live_trading_enabled:
            return False
        account = self._account()
        return account is not None and account.account_type == "live"

    def _refresh_pair_risk(self) -> bool:
        """Work out what each pair's next trade may risk from everything closed
        so far, and store it. At start, after a live trade closes and before a
        live signal is sized. False when risks are set by hand, or on the lab."""
        if self._auto_risk is None or not self._is_live_engine():
            return False
        gate = self._gate.gate([s.name for s in self._engine.strategies])
        now = datetime.now(timezone.utc)
        for strategy in self._engine.strategies:
            if strategy.name not in gate.eligible:
                continue
            found = gate.symbol_risk_pct.get(strategy.name, {})
            by_hand = self._auto_risk.edited(strategy.name, found)
            base = gate.risk_pct.get(strategy.name)
            self._auto_risk.refresh(
                strategy.name, strategy.instruments, self._settings.default_risk_pct if base is None else base, now
            )
            try:
                if self._auto_risk.store(strategy.name, now, again=by_hand):
                    logger.info("%s's pair risks stored; the registry had %s", strategy.name, found or "none")
            except Exception:
                # In force here all the same: the next trade is sized from memory.
                logger.exception("could not store %s's pair risks - trying again with the next refresh", strategy.name)
                continue
            self._gate.note_symbol_risk(strategy.name, self._auto_risk.risks(strategy.name), PAIR_RISK_SET_BACK if by_hand else None)
        return True

    def _risk_pct_for(self, strategy_name: str, symbol: str) -> float | None:
        """% of the account the trade being sized may risk."""
        if self._refresh_pair_risk():
            return self._auto_risk.risk_pct(strategy_name, symbol)
        return self._gate.risk_pct_for(strategy_name, symbol)

    def _next_risk_note(self, strategy_name: str, symbol: str) -> str | None:
        """What the trade that has just closed did to its pair's risk. None on
        the lab, with risks set by hand, or for a strategy that no longer trades."""
        was = self._auto_risk.risks(strategy_name).get(symbol.upper()) if self._auto_risk is not None else None
        try:
            if not self._refresh_pair_risk() or was is None:
                return None
            return next_risk(symbol, was, self._auto_risk.risk_pct(strategy_name, symbol))
        except Exception:
            logger.exception("could not work out %s's next risk", symbol)  # never at the cost of the close alert
            return None

    def _with_risk_inputs(self, account_state):
        """The pass's account snapshot plus what the live loss limits need:
        the risk open on the account right now, and the total made or lost
        since go-live (DefaultRiskEngine._risk_room). Live only - the lab's
        sizing never reads either, and must not pay a request for them."""
        if account_state is None or not is_dataclass(account_state) or not self._is_live_engine():
            return account_state
        if self._opened_this_pass:
            # The snapshot predates the trade this pass has just opened, so its
            # free margin still counts money that trade has tied up.
            account_state = self._engine.broker.get_account_state()
        return replace(account_state, open_risk=self._open_risk(), lifetime_pnl=self._lifetime_pnl())

    def _open_risk(self) -> float | None:
        """What every position on the account would lose at its current stop,
        or None if that cannot be known. Counts the pass's snapshot AND what
        this pass has opened since, so the second signal of a bar sees the
        first; counts positions the engine does not own, because the account
        loses the same money whoever opened them. A stop at or past entry
        risks nothing; no stop at all is unknown, which the budget refuses on."""
        broker = self._engine.broker
        if broker is None:
            return None
        total = 0.0
        positions = {p.id: p for p in (*self._pass_positions, *self._opened_this_pass)}
        for position in positions.values():
            if position.stop_loss is None:
                logger.warning("position %s (%s) has no stop - open risk unknown", position.id, position.symbol)
                return None
            if position.direction == Direction.LONG:
                adverse = position.entry_price - position.stop_loss
            else:
                adverse = position.stop_loss - position.entry_price
            if adverse <= 0:
                continue
            try:
                value = broker.get_price_value_per_lot(position.symbol)
            except Exception:
                logger.exception("failed to read tick value for %s", position.symbol)
                return None
            if not value:
                return None
            total += adverse * value * position.lot_size
        return total

    def _lifetime_pnl(self) -> float | None:
        """Net result of every closed trade on this account, from our own
        trades table - or None if the budget is off or the read failed (the
        budget refuses on None when it is on). Read only when a live signal
        has fired, so it costs about one small request a trading day."""
        if self._settings.live_loss_budget_usd <= 0:
            return None
        if self._unsaved_trades:
            return None  # a trade is missing from the record, so its result will be too
        total = 0.0
        offset = 0
        try:
            while True:
                page = self._supabase.select(
                    "trades",
                    {
                        "account_key": f"eq.{self._account_key}",
                        "status": "eq.CLOSED",
                        "select": "realized_pnl",
                        "order": "id.asc",
                        "limit": str(PAGE_ROWS),
                        "offset": str(offset),
                    },
                )
                total += sum(float(r["realized_pnl"]) for r in page if r.get("realized_pnl") is not None)
                if len(page) < PAGE_ROWS:
                    return total
                offset += len(page)
        except Exception:
            logger.exception("could not read the live record for the loss budget")
            return None

    def _limits_line(self, gate) -> str:
        """The limits in force, for ENGINE STARTED on a live account - so what
        the engine will do is stated at every start instead of inferred."""
        if not self._is_live_engine():
            return ""
        s = self._settings
        bits = [
            f"cap {s.max_concurrent_trades} open",
            f"max risk {s.max_risk_pct:g}%/trade",
            f"daily budget {s.max_daily_loss_pct:g}%" if s.max_daily_loss_pct > 0 else "daily budget OFF",
            f"loss budget ${s.live_loss_budget_usd:,.0f}" if s.live_loss_budget_usd > 0 else "loss budget OFF",
            f"commission under {s.live_max_commission_pct:g}% of risk" if s.live_max_commission_pct > 0 else "commission limit OFF",
        ]
        lines = ["limits: " + "  ·  ".join(bits)]
        for name in sorted(gate.eligible):
            per_pair = gate.symbol_risk_pct.get(name, {})
            auto = self._auto_risk.risks(name) if self._auto_risk is not None else {}
            if auto:
                least, most = min(auto, key=auto.get), max(auto, key=auto.get)
                lines.append(f"{name}: each pair's record sets its risk, now {auto[least]:.2f}% ({least}) to {auto[most]:.2f}% ({most})")
                continue
            base = gate.risk_pct.get(name)
            text = f"{name}: {base:g}%" if base is not None else f"{name}: default {s.default_risk_pct:g}%"
            if per_pair:
                text += " (" + ", ".join(f"{sym} {pct:g}%" for sym, pct in sorted(per_pair.items())) + ")"
            lines.append(text)
        return "\n".join(lines)

    # ------------------------------------------------------ change and stall

    def _announce_gate_changes(self) -> None:
        """Telegram, once, for each change the registries have just made to
        who may trade or how much (engine/gating.py::diff_gates). Live only:
        the lab's toggles move no money."""
        pop = getattr(self._gate, "pop_changes", None)
        if pop is None:
            return
        changes = pop()
        if not changes:
            return
        if self._refresh_pair_risk():
            changes += pop()  # a pair's risk edited by hand has just been set back
        for line in changes:
            logger.warning("REGISTRY CHANGED: %s", line)
        if self._is_live_engine():
            _notify_all(self._engine, "gate_changed", gate_changed(self._account_label(), changes))

    def _timing_refusal(self, timeframe: Timeframe, bar_time: datetime) -> str | None:
        """Why a signal from this bar must not be acted on NOW, or None.

        Too old (Settings.max_signal_age_seconds): not the trade the strategy
        priced. Or from the future, which no bar is: the broker-clock offset it
        was stamped with is wrong, and every session window with it - the demo
        spent three days of 2026-09 trading the Asian session that way. An
        offset wrong by an hour either way fails one test or the other, so a
        bad clock can no longer place an order. A bar is stamped with its open;
        its signal is priced from its close."""
        closed_at = bar_time + timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
        age = (datetime.now(timezone.utc) - closed_at).total_seconds()
        if age < -CLOCK_AHEAD_TOLERANCE_SECONDS:
            return (
                f"broker clock looks wrong: this bar closes {-age / 60:.0f} min from now - "
                "not trading on mislabelled hours"
            )
        limit = self._settings.max_signal_age_seconds
        if limit > 0 and age > limit:
            return (
                f"stale signal: its bar closed {age / 60:.0f} min ago (limit {limit / 60:.0f} min) - "
                "an entry this late is not the trade the strategy priced"
            )
        return None

    def _already_traded(self, strategy_name: str, symbol: str, timeframe: Timeframe,
                        bar_time: datetime) -> str | None:
        """Why this bar's signal was already acted on before a restart, or None.

        Which bars have been evaluated is remembered in memory only, so for a
        few minutes after the hour a restart sees the last bar as new. A trade
        still open is caught by the strategy itself; one that has already
        closed was not, and was entered a second time. Asked once per symbol
        after a start, and only when a signal has fired."""
        closed_at = bar_time + timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
        for position in self._pass_positions:
            # The record may not hold it: a fill reported as a timeout, or a row
            # that could not be written, just before the restart.
            if (position.symbol == symbol and position.opened_at >= closed_at
                    and self._ticket_owner.get(position.id, strategy_name) == strategy_name):
                return f"a position opened on this bar is already at the broker (ticket {position.id})"
        try:
            rows = self._supabase.select("trades", {
                "account_key": f"eq.{self._account_key}",
                "strategy_name": f"eq.{strategy_name}",
                "symbol": f"eq.{symbol}",
                "opened_at": f"gte.{closed_at.isoformat()}",
                "select": "mt5_ticket",
                "limit": "1",
            })
        except Exception:
            logger.exception("could not check whether %s %s was already traded", strategy_name, symbol)
            return "just started, and the trades table could not be read to check this bar was not already traded"
        if not rows:
            return None
        return f"already traded on this bar before the restart (ticket {rows[0].get('mt5_ticket')})"

    def _snapshot_failed(self) -> None:
        self._snapshot_failures += 1
        # Only while the market is open - the owner's rule for broker outages
        # (BROKER_DOWN_ALERT_SECONDS), and this is one.
        if (self._snapshot_failures >= SNAPSHOT_FAILURE_ALERT_PASSES and not self._snapshot_alerted
                and market_hours.is_open(datetime.now(timezone.utc))):
            self._snapshot_alerted = True
            _notify_all(
                self._engine,
                "account_unreadable",
                account_unreadable(self._account_label(), self._snapshot_failures),
            )

    def _snapshot_ok(self) -> None:
        if self._snapshot_alerted:
            _notify_all(
                self._engine,
                "account_readable",
                engine_event("✅", "ACCOUNT READABLE AGAIN", self._account_label()),
            )
        self._snapshot_failures = 0
        self._snapshot_alerted = False

    def _close_unresolved(self, row: dict) -> None:
        """A trade row whose position is gone from the broker but has no
        closing deal (see _reconcile_closed_trades): left OPEN, logged once,
        and reported once if it is still unresolved after
        UNRESOLVED_CLOSE_ALERT_SECONDS."""
        if self._unresolved_closes is None:
            self._unresolved_closes, self._unresolved_alerted = {}, set()
        ticket = row["mt5_ticket"]
        now = time.monotonic()
        # New by membership, not by "first == now": Windows' clock moves in 15ms
        # steps on Python 3.12, so two different passes can read the same time.
        if ticket not in self._unresolved_closes:
            self._unresolved_closes[ticket] = now
            logger.warning(
                "trade %s (%s) is not in the broker's open positions and has no closing deal yet - "
                "left OPEN, will re-check", ticket, row.get("symbol"),
            )
        elif (now - self._unresolved_closes[ticket] >= UNRESOLVED_CLOSE_ALERT_SECONDS
                and ticket not in self._unresolved_alerted):
            self._unresolved_alerted.add(ticket)
            _notify_all(
                self._engine,
                "trade_unresolved",
                trade_unresolved(row.get("symbol", "?"), ticket, row.get("strategy_name", ""),
                                 self._account_label()),
            )

    def _log_block_once(self, strategy_name: str, reason: str) -> None:
        if self._logged_blocks.get(strategy_name) == reason:
            return
        self._logged_blocks[strategy_name] = reason
        logger.info("strategy %s not trading on %s: %s", strategy_name, self._account_key, reason)

    def _log_signal(
        self, strategy_name: str, symbol: str, evaluation, risk_approved=None, risk_reason=None
    ) -> int | None:
        signal = evaluation.signal
        if signal is None and strategy_name in self._candidates:
            return None  # 15 candidates on 20 symbols every hour would fill the free database in months
        row = {
            "strategy_name": strategy_name,
            "symbol": symbol,
            "fired": signal is not None,
            "direction": signal.direction.value if signal else None,
            "timeframe": signal.timeframe.value if signal else None,
            "entry_price": signal.entry_price if signal else None,
            "stop_loss": signal.stop_loss if signal else None,
            "take_profit": signal.take_profit if signal else None,
            "reason": evaluation.reason,
            "metadata": signal.metadata if signal else None,
            "risk_approved": risk_approved,
            "risk_reason": risk_reason,
            "account_key": self._account_key,
        }
        try:
            inserted = self._supabase.insert("signals", [row], returning=True)
            return inserted[0]["id"] if inserted else None
        except Exception:
            logger.exception("failed to log signal for %s %s", strategy_name, symbol)
            return None
