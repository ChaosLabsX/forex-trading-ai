"""Which strategies may trade on THIS account, right now.

The engine never decides this from code or config alone - it reads the
registries in Supabase (accounts / strategies / strategy_accounts) so the
dashboard's toggles and the evaluator's verdicts take effect on a running
engine without a redeploy.

Safety model, in order of authority:
  1. an account-wide block beats everything (see LIVE_SIZING_IMPLEMENTED);
  2. a live account additionally requires readiness == 'ready', unless you have
     deliberately set live_override on that strategy/account pair;
  3. only then does the manual `enabled` toggle let it through.
There is deliberately no fallback path: if nothing is eligible, nothing trades.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace

from engine.config import Settings
from engine.supabase_client import SupabaseClient

logger = logging.getLogger("engine.gating")

CACHE_TTL_SECONDS = 30  # dashboard toggles land within this; not per-2s-tick load

# NOTE: the old LIVE_SIZING_IMPLEMENTED constant is gone on purpose. It made
# safety a side effect of sizing being unbuilt, which silently evaporates the
# moment sizing lands. The guard is now Settings.live_trading_enabled: an
# explicit switch, off by default, that says nothing about what is or isn't
# implemented. See docs/going-live.md.


def strategy_block_reason(strategy: dict | None, pair: dict | None, is_live: bool, account_key: str) -> str | None:
    """Why this strategy may not trade on this account, or None if it may.

    The per-strategy half of the gate, as a pure function, so there is exactly
    ONE copy of the rule. There used to be three: this module, the dashboard's
    live-state label, and the Telegram daily summary. The two copies drifted -
    both ignored live_override - so on 2026-09-12 the dashboard called an armed
    live account "blocked", and every daily summary since has said live trading
    "would place no trades by design" while london_breakout_v1 was cleared to
    place real orders. Anything that needs to know whether a strategy can trade
    must ask this, not re-derive it.

    Account-wide blocks (account disabled, LIVE_TRADING_ENABLED off) are not
    decided here - they block every strategy at once and are the caller's to
    check first. See StrategyGate._compute for the order of authority.
    """
    if strategy is None:
        return "not registered in the strategies table"
    if strategy.get("retired"):
        return "retired"
    if pair is None:
        return f"not linked to account {account_key}"
    if not pair.get("enabled"):
        return "disabled (manual toggle off)"
    if is_live and strategy.get("readiness") != "ready" and not pair.get("live_override"):
        return (
            f"readiness is '{strategy.get('readiness')}' - live requires 'ready' "
            f"(or an explicit live_override)"
        )
    return None


@dataclass(frozen=True)
class AccountInfo:
    key: str
    label: str
    account_type: str  # 'demo' | 'live'
    enabled: bool

    @property
    def is_live(self) -> bool:
        return self.account_type == "live"


@dataclass(frozen=True)
class Gate:
    eligible: frozenset[str]
    blocked: dict[str, str]  # strategy name -> plain-English reason
    account_block: str | None  # non-None means nothing trades on this account
    # strategy -> per-(strategy, account) risk override; absent = use the default
    risk_pct: dict[str, float | None] = field(default_factory=dict)
    # strategy -> {symbol: risk %}: per-pair overrides of the above
    # (strategy_accounts.symbol_risk_pct, migration 0018). A pair not listed
    # uses the strategy's risk_pct.
    symbol_risk_pct: dict[str, dict[str, float]] = field(default_factory=dict)
    # False when this gate blocks only because the registries could not be READ
    # (Supabase down). It blocks just the same, but nothing was decided or
    # changed, so it is never compared with - see StrategyGate._record_changes.
    readable: bool = True


def _pct(value: float | None) -> str:
    return "default" if value is None else f"{value:g}%"


def diff_gates(old: "Gate", new: "Gate") -> list[str]:
    """What changed for the STRATEGIES between two reads of the registries, one
    plain line each. Both gates must carry strategy settings: an account-wide
    block has none (StrategyGate._record_changes sees to that).

    A change to who may trade, or to how much a trade risks, reaches a running
    engine within a minute - which is the point of the registries, and also
    meant that the edit separating -$3.46 over 38 live trades from -$62.54
    over 36 (2026-11-19, risk 0.75% -> 5-7% on seven pairs) produced no message
    at all. The engine now says what it has just started obeying, so a slip of
    the hand, a stale browser tab or someone else's login is heard about before
    the next trade rather than in it. Pure: no I/O, so it is testable alone.
    """
    lines: list[str] = []
    for name in sorted(set(old.blocked) | set(new.blocked) | set(old.eligible) | set(new.eligible)):
        was, now = name in old.eligible, name in new.eligible
        if was and not now:
            lines.append(f"{name}: no longer trades here ({new.blocked.get(name, 'not eligible')})")
        elif now and not was:
            lines.append(f"{name}: NOW ELIGIBLE to trade here")
    for name in sorted(set(old.risk_pct) | set(new.risk_pct)):
        before, after = old.risk_pct.get(name), new.risk_pct.get(name)
        if before != after:
            lines.append(f"{name}: risk {_pct(before)} -> {_pct(after)}")
    for name in sorted(set(old.symbol_risk_pct) | set(new.symbol_risk_pct)):
        before, after = old.symbol_risk_pct.get(name, {}), new.symbol_risk_pct.get(name, {})
        for symbol in sorted(set(before) | set(after)):
            if before.get(symbol) != after.get(symbol):
                lines.append(
                    f"{name}: {symbol} risk "
                    f"{_pct(before.get(symbol)) if symbol in before else 'strategy default'} -> "
                    f"{_pct(after.get(symbol)) if symbol in after else 'strategy default'}"
                )
    return lines


def parse_symbol_risk(raw: object, strategy_name: str) -> dict[str, float]:
    """strategy_accounts.symbol_risk_pct -> {SYMBOL: pct}, keeping only usable
    entries. A bad entry is dropped with a warning, so that pair falls back to
    the strategy's own risk_pct - never to a guess. The ceiling is not applied
    here: DefaultRiskEngine clamps every value to Settings.max_risk_pct, one
    place for one rule."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        logger.warning("%s: symbol_risk_pct is not an object (%r) - ignored", strategy_name, raw)
        return {}
    parsed: dict[str, float] = {}
    for symbol, value in raw.items():
        if str(symbol).startswith("_"):
            continue  # notes kept beside the numbers, for the dashboard (engine/auto_risk.py)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            logger.warning("%s: symbol_risk_pct[%r] = %r is not a positive number - ignored",
                           strategy_name, symbol, value)
            continue
        parsed[str(symbol).upper()] = float(value)
    return parsed


class StrategyGate:
    def __init__(self, supabase: SupabaseClient, settings: Settings) -> None:
        self._supabase = supabase
        self._settings = settings
        self._account_key = settings.account_key
        self._account: AccountInfo | None = None
        self._cache: Gate | None = None
        self._fetched_at = 0.0
        # Changes seen since the loop last asked (pop_changes), and what the
        # next read is compared with - see _record_changes.
        self._changes: list[str] = []
        self._last_read: Gate | None = None  # the last gate that was actually read
        self._last_settings: Gate | None = None  # ...and the last that carried strategy settings

    # ---------------------------------------------------------------- account

    def account(self) -> AccountInfo | None:
        """This engine's account row. Cached for the process lifetime - an
        account's identity/type doesn't change under a running engine."""
        if self._account is None:
            try:
                rows = self._supabase.select("accounts", {"key": f"eq.{self._account_key}"})
            except Exception:
                logger.exception("failed to read account %s", self._account_key)
                return None
            if rows:
                row = rows[0]
                self._account = AccountInfo(
                    key=row["key"],
                    label=row["label"],
                    account_type=row["account_type"],
                    enabled=row["enabled"],
                )
        return self._account

    # ----------------------------------------------------------- registration

    def sync_strategies(self, known: list[str], about: dict[str, str] | None = None) -> None:
        """Make every strategy this process can run appear in the registries.

        Insert-missing-only (never upsert): a blind upsert would clobber the
        evaluator's readiness verdict and your manual toggles on every restart.
        This is what makes a new strategy show up on the dashboard by itself -
        drop in the plugin, name it in plugins.yaml, done."""
        account = self.account()
        if account is None:
            return
        try:
            existing = {r["name"] for r in self._supabase.select("strategies", {})}
            for name in known:
                if name not in existing:
                    row = {"name": name, "display_name": name}
                    if about and name in about:
                        row["description"] = about[name]
                    self._supabase.insert("strategies", [row])
                    logger.info("registered new strategy: %s", name)

            pairs = self._supabase.select(
                "strategy_accounts", {"account_key": f"eq.{self._account_key}"}
            )
            have = {r["strategy_name"] for r in pairs}
            for name in known:
                if name not in have:
                    # The lab tests everything by default; live starts off.
                    self._supabase.insert(
                        "strategy_accounts",
                        [
                            {
                                "strategy_name": name,
                                "account_key": self._account_key,
                                "enabled": not account.is_live,
                            }
                        ],
                    )
                    logger.info(
                        "linked strategy %s to account %s (enabled=%s)",
                        name, self._account_key, not account.is_live,
                    )
        except Exception:
            logger.exception("failed to sync strategy registries")

    # ------------------------------------------------------------------ gate

    def gate(self, known: list[str], force: bool = False) -> Gate:
        if not force and self._cache is not None and (time.monotonic() - self._fetched_at) < CACHE_TTL_SECONDS:
            return self._cache
        gate = self._compute(known)
        self._record_changes(gate)
        self._cache = gate
        self._fetched_at = time.monotonic()
        return gate

    def _record_changes(self, gate: Gate) -> None:
        """Queue what changed since the registries were last actually READ.

        A failed read blocks everything but changes nothing. Compared with, it
        announced one 503 as "risk 0.75% -> default, USDCAD risk 7% -> strategy
        default, ..." and its recovery as the same lines backwards - and an
        alert that cries wolf is one nobody reads on the day it matters. An
        account-wide block carries no per-strategy settings either, so those
        are compared with the last gate that had them: an edit made while the
        account was disabled is reported when it is enabled again. The first
        read has nothing to compare with; ENGINE STARTED states what is in
        force then."""
        if not gate.readable:
            return
        before, self._last_read = self._last_read, gate
        if before is not None and before.account_block != gate.account_block:
            self._changes.append(
                f"account: {gate.account_block}" if gate.account_block else "account: no longer blocked"
            )
        if gate.account_block:
            return
        settings_before, self._last_settings = self._last_settings, gate
        if settings_before is not None:
            self._changes.extend(diff_gates(settings_before, gate))

    def note_symbol_risk(self, strategy_name: str, risks: dict[str, float], remark: str | None = None) -> None:
        """The engine has just stored these itself (engine/auto_risk.py): they
        are in force now, and the next read has nothing to announce. `remark`
        goes out with the changes already waiting: the hand edit it undid."""
        if remark:
            self._changes.append(remark)
        def noted(gate: Gate | None) -> Gate | None:
            return gate and replace(gate, symbol_risk_pct={**gate.symbol_risk_pct, strategy_name: dict(risks)})
        self._cache, self._last_settings = noted(self._cache), noted(self._last_settings)

    def pop_changes(self) -> list[str]:
        """Registry changes noticed since the last call, oldest first."""
        changes, self._changes = self._changes, []
        return changes

    def _compute(self, known: list[str]) -> Gate:
        # The account row is read FRESH every time. `enabled` on it is guard 2
        # of the four live guards, and it used to be read once per process
        # (account() caches the row, for identity), so accounts.enabled = false
        # stopped nothing until the engine was restarted - while the health
        # check, which builds a new gate, already reported the account as
        # blocked. A guard that needs a restart to take effect is not a guard.
        # One small request a pass; it fails closed like the read below.
        try:
            rows = self._supabase.select("accounts", {"key": f"eq.{self._account_key}"})
        except Exception:
            logger.exception("failed to read account %s - blocking to stay safe", self._account_key)
            return self._all_blocked(
                known, f"account '{self._account_key}' could not be read - refusing to trade blind", readable=False
            )
        if not rows:
            return self._all_blocked(
                known, f"account '{self._account_key}' is not registered in the accounts table"
            )
        row = rows[0]
        account = self._account = AccountInfo(
            key=row["key"], label=row["label"], account_type=row["account_type"], enabled=row["enabled"]
        )
        if not account.enabled:
            return self._all_blocked(known, f"account '{account.key}' is disabled")
        if account.is_live and not self._settings.live_trading_enabled:
            return self._all_blocked(
                known,
                "live trading is disabled (LIVE_TRADING_ENABLED is off) - no real order can be placed",
            )

        try:
            strategies = {r["name"]: r for r in self._supabase.select("strategies", {})}
            pairs = {
                r["strategy_name"]: r
                for r in self._supabase.select(
                    "strategy_accounts", {"account_key": f"eq.{self._account_key}"}
                )
            }
        except Exception:
            logger.exception("failed to read strategy registries - blocking to stay safe")
            return self._all_blocked(
                known, "strategy registry unreadable - refusing to trade blind", readable=False
            )

        eligible: set[str] = set()
        blocked: dict[str, str] = {}
        risk_pct: dict[str, float | None] = {}
        symbol_risk: dict[str, dict[str, float]] = {}
        for name in known:
            strategy = strategies.get(name)
            pair = pairs.get(name)
            if pair is not None:
                risk_pct[name] = pair.get("risk_pct")
                # .get: absent until migration 0018 is applied - every pair
                # then simply uses risk_pct, exactly as before.
                symbol_risk[name] = parse_symbol_risk(pair.get("symbol_risk_pct"), name)
            reason = strategy_block_reason(strategy, pair, account.is_live, self._account_key)
            if reason is None:
                eligible.add(name)
            else:
                blocked[name] = reason
        return Gate(frozenset(eligible), blocked, None, risk_pct, symbol_risk)

    def risk_pct_for(self, strategy_name: str, symbol: str | None = None) -> float | None:
        """Risk % for this strategy on this account - the pair's own value if
        symbol_risk_pct lists it, else the strategy's risk_pct, else None (the
        engine default)."""
        if self._cache is None:
            return None
        if symbol is not None:
            per_pair = self._cache.symbol_risk_pct.get(strategy_name, {}).get(symbol.upper())
            if per_pair is not None:
                return per_pair
        return self._cache.risk_pct.get(strategy_name)

    @staticmethod
    def _all_blocked(known: list[str], reason: str, readable: bool = True) -> Gate:
        return Gate(frozenset(), {name: reason for name in known}, reason, {}, readable=readable)
