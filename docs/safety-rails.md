# Safety rails

Everything in this doc exists to answer "is this safe to leave running?" -
consolidated in one place rather than scattered across commit messages.

## `TEST_MODE`

Single flag in `.env`, defaults to `true`. Read by `DefaultRiskEngine`
(`engine/plugins/risk/default_risk_engine.py`). It selects sizing **style** and
is **not a safety guard** - on a live account `TEST_MODE=true` is the
*dangerous* setting. See "Live trading is off behind four independent guards".

- `TEST_MODE=true` (the demo lab): each order uses **the broker's minimum
  volume for that symbol**, read from `symbol_info` at runtime. Deliberately
  ignores equity - the lab measures edge in R, and R = `realized_pnl /
  risk_amount` is invariant to lot size, so the size need only be *placeable*.
  Per-symbol, **not** a fixed 0.01: that is an FX convention, and index CFDs
  carry a larger `volume_min` and reject 0.01 outright (retcode 10014
  INVALID_VOLUME). Found live on MidDE50, 2026-07-17 - the lab had been
  ignoring contract specs the live path always respected.
- `TEST_MODE=false` (live): risk-based sizing from stop distance
  (`engine/sizing.py`), clamped to the broker's `volume_min`/`volume_max`/
  `volume_step` and checked against free margin. **It is implemented and
  tested.** An earlier version of this section claimed it was "not
  implemented", which was false and contradicted this same document's guards
  section - see docs/going-live.md for what is actually armed, because
  anything is missing.

## Circuit breakers (`DefaultRiskEngine.validate_signal`)

| Rail | Scope | Runs on |
|---|---|---|
| Max concurrent open trades (`Settings.max_concurrent_trades`, 4) | **per strategy** - each sees only its own positions (`strategy-lab.md`) | both accounts |
| Consecutive losing trades today (`MAX_CONSECUTIVE_STOP_LOSSES = 3`) | account-wide | **live only** |
| Max daily loss % (`Settings.max_daily_loss_pct`, 3.0) - realised losses, checked at each new signal | account-wide | **live only** |
| Daily risk **budget** (the same 3%): lost today + risk still open + this trade's risk must fit; a trade that does not is sized down | account-wide, every position on the account | **live only** |
| Live loss budget (`Settings.live_loss_budget_usd`, $200): total lost since go-live + open risk | account-wide | **live only** |
| Commission limit (`Settings.live_max_commission_pct`, 8): no trade whose commission is that share of its risk or more | per signal | **live only** |
| Stale signal (`Settings.max_signal_age_seconds`, 300): a bar's signal is traded within 5 minutes of its close or not at all | per signal | both accounts (a clock rule) |

The two LOSS breakers are gated on `Settings.live_trading_enabled` - the
explicit real-money switch - and deliberately **not** on `TEST_MODE`, which is
not a safety signal: a live account left on `TEST_MODE=true` must keep its
breakers, and does.

**Why they must not run on the demo lab.** They exist to protect real capital;
the lab has none. Worse, they corrupt the data the lab exists to produce. A
blocked signal is never recorded as a trade, and these breakers block
*precisely during losing streaks* - censoring losers, biasing measured
expectancy **upward**, and freezing account-wide accumulation toward the
100-trade bar (one strategy's bad day throttling every other strategy's data,
re-contaminating the isolation that ownership exists to provide). The
concurrency cap has no such problem: it is not outcome-correlated, so it
applies on both accounts.

The loss figures are recomputed fresh from **real** MT5 closed-deal history on
every `get_account_state()` (`MT5BrokerAdapter._daily_stats()`, counting
backward from the most recent close while `profit < 0`) - never cached or
estimated.

## AI review is shadow-mode only

`ClaudeAIProvider` reviews a fired signal and logs a verdict to `ai_reviews`,
but **the verdict never gates execution**: the trade proceeds or doesn't purely
on `RiskEngine`'s decision, which has already run by the time the review fires.
Deliberate - build a track record before trusting it to block trades. If that
ever changes it is a real architectural decision worth flagging loudly, not a
quiet default.

Nothing reads `ai_reviews` to make a trading decision - not the evaluator, not
the risk engine, not any strategy. The reviewer is powerless by construction, and
that is what makes it measurable (below).

### When it runs

| | Reviews fired |
|---|---|
| Live account | always - every real-money signal is worth an opinion |
| Demo lab, `AI_REVIEW_ENABLED=false` (default) | never |
| Demo lab, `AI_REVIEW_ENABLED=true` | a random `AI_REVIEW_SAMPLE_PCT` of signals |

This used to be gated on `live_trading_enabled` alone, which had a circularity
worth naming: the track record that would justify trusting the reviewer could not
begin accumulating until live trading was already on. The evidence was structurally
guaranteed to arrive *after* the decision it was meant to inform. The lab produces
real fills at real prices, so scoring against those lets going live start with a
record rather than a blank page.

Off by default because each review is an Opus call and the lab fires a lot of
signals; `AI_REVIEW_SAMPLE_PCT` makes the cost a dial rather than a surprise.
Sampling is **random**, not "first N per hour" - a time-based rule would
over-sample quiet sessions, and session correlates with volatility and therefore
with outcome, which would bias the very comparison the record exists to support.

### Scoring it (`engine/review_scoring.py`)

Migration `0014` added `trades.signal_id`, the key that joins a verdict to the
trade's realized outcome. `review_scoring.compute()` reads it and splits closed
trades into two arms - approved and rejected - reporting expectancy and a
bootstrap 95% CI for each, using the same `engine/stats.py` primitives and the
same exclusions as the readiness evaluator (voided trades and trades with no
recorded risk are dropped).

**The property that makes this a real measurement:** because the verdict never
gates, *both arms are observed*. Trades Claude rejected are taken anyway and
resolve, so there is no selection effect - which is close to a randomised trial
and is something you essentially never get in trading. It exists only because the
reviewer is powerless. The moment it is allowed to gate, the rejected arm vanishes
and the record can no longer be extended, only spent. That is the strongest
argument for leaving shadow mode alone until the record is thick.

The record is fed back into the review prompt so Claude sees how its own verdicts
have turned out - but it is computed in code and never self-assessed, and it
**withholds the numbers entirely** until both arms clear 30 trades. A reviewer
told "your approvals run +0.4R" on eleven trades learns to approve.

**The record is per model.** `compute()` takes the running provider's
`model_name` and scores only that model's verdicts, so changing `MODEL` starts a
fresh record at "not scored yet". It used to pool every model, which by the time
of the Opus 5.5 switch (2026-10) meant Opus 4.8 (approved 93% of signals) and
Opus 5 (56%) were being presented to the reviewer as one "your own track record".
Older verdicts stay in `ai_reviews` under their own `model` label.

**A reviewer outage is silent by design** - a failed review is logged
(`AI review failed`) and the trade proceeds, because the review never gates. The
cost of that design: when the Anthropic account ran out of credit (found
2026-10-08), nothing announced it. Top-ups and low-balance alerts live in the
Anthropic Console (Plans & Billing), not in this repo.

## RLS / dashboard security model

The dashboard is a public static site using the Supabase **anon** key - there
is no secret in the frontend bundle. Row-Level Security is the actual access
boundary. Since migration `0008` the whole dashboard sits behind a login gate,
and anon's read access was revoked to match (a UI-only gate would have left
the data publicly queryable via the REST API):

| Table | `anon` | `authenticated` | `service_role` (engine) |
|---|---|---|---|
| `signals`, `trades`, `engine_heartbeats`, `candles`, `ai_reviews` | none (revoked in `0008`) | SELECT | ALL |
| `commands` | none | SELECT + INSERT (own rows only, `auth.uid()=created_by`) | ALL |

**Real bug that shipped once:** migration `0005` granted the monitoring tables
to `anon` only. Signed-in users got 403s, because `supabase-js` sends the
user's session JWT once signed in - Postgres denies the request outright at
the grant level (before RLS policies are even evaluated) if the role has no
privilege on the table at all. Fixed in migration `0007`. **Lesson: any RLS
policy added for one role must be checked against every role that will
actually query the table** - test both signed-out and signed-in states, not
just whichever one you happened to be testing with.

Public sign-up is disabled on the Supabase Auth project - the only way to gain
control access is being the one invited account. Don't add a self-serve
sign-up flow without reconsidering this.

## MT5 timestamps are server time, not UTC

Real bug, found and fixed in live Phase 3 testing: `symbol_info_tick()`,
`copy_rates_from_pos()`, and `history_deals_get()` all report timestamps in
the broker's **server time** (measured live on this IC Markets account: ~3
hours ahead of UTC, consistent with EEST), not UTC - despite the raw value
being a plain Unix epoch, which makes it easy to assume it's already UTC.
Code that did `datetime.fromtimestamp(x, tz=timezone.utc)` directly on these
values was silently 3 hours off. This mattered concretely: the session-time
filter (`ema_trend_v1`'s London/NY 12:00-16:00 UTC window) was gating trades
against the wrong 3-hour window, and `_daily_stats()`'s "today" boundary for
the circuit breakers was similarly skewed.

Fixed via `engine/plugins/brokers/mt5_time.py`: the offset is *measured* at
runtime (compare a live tick's `.time` against the local system clock's true
UTC), not hardcoded - a hardcoded value would silently break across DST
transitions. `MT5BrokerAdapter` remeasures on every `connect()`;
`MT5MarketDataProvider` measures once lazily and caches it (it has no
`connect()` lifecycle of its own). `_daily_stats()` no longer trusts
`history_deals_get()`'s query-bound timezone semantics (undocumented) -
it queries a generously wide window and filters deals precisely using each
deal's own corrected UTC time instead.

**If you ever add code that reads an MT5 timestamp field directly, route it
through `server_epoch_to_utc()` - never `datetime.fromtimestamp(x, tz=timezone.utc)`
on a raw MT5 value.**

### The offset is remembered between restarts

Measuring needs a live tick, so an engine that restarts while the market is shut
has nothing to measure from. Keeping the offset in memory only made the weekend
behaviour depend on something arbitrary - **whether the engine happened to
restart**. Observed on 2026-09-12: the demo lab ran normally straight through
Friday's close on its in-memory offset, refreshing candles and evaluating
strategies until 00:54 Saturday, then a restart left it blind and it stood down
for the rest of the weekend. Same market, same code, two different engines.

So `ServerClock` writes the offset to `logs/clock-<account>.json` and reads it
back at startup. **Gitignored, and that matters**: the file is a measurement of
one terminal's connection to one trade server at one moment, and a pulled copy
would be adopted on a machine that never took it - the exact silent
mis-timestamping the module exists to prevent.

A value read from disk is **provisional**: good enough to timestamp data with,
deliberately not good enough to open a position on. `DefaultRiskEngine` refuses
entries while `broker.clock_is_provisional()`, recording the reason in `signals`
rather than letting the order be rejected as retcode 10018. That single
distinction closes the only way a cached offset can be wrong - a **DST
transition, which lands on a Sunday**, while the market is shut and the cache is
exactly what is in use. It costs nothing real, because no position can be opened
on a closed market anyway.

Provisional offsets re-measure on the fast cadence (`RETRY_SECONDS`, 60s) rather
than the settled one (`REFRESH_SECONDS`, 6h), so the Sunday open confirms or
corrects the cached value within a minute and entries resume by themselves. A
cache older than 7 days, unreadable, or holding an implausible offset is
discarded - each case leaves the clock exactly as if there were no cache, which
is the safe direction.

**"Re-measures every 60s" is only true if something asks.** `ServerClock` is
throttled, not scheduled: it measures when read. As first shipped, the broker
adapter's `clock_is_provisional()` and `server_now()` read the stored state
without refreshing, and its only refreshing caller was `_to_utc()` - which runs
only when there is a deal or position to timestamp. On a quiet account that is
nothing, so after a weekend restart with a cache on disk the live account would
have stayed provisional and **refused every entry indefinitely** - a deadlock,
since the thing that would clear the flag is a trade the flag was blocking. The
same gap left `server_now()` at `None` on a quiet account, silently skipping the
rollover blackout. Found 2026-09-14 before any cache existed for it to bite on
(the gate had rejected zero signals); both accessors now call `refresh()`.
`test_clock_cache.py` covers the quiet-account case explicitly - the lesson
being that a test of the clock alone passed while the adapter wrapping it was
broken.

```powershell
.venv\Scripts\python.exe scripts\test_clock_cache.py
```

Walks the real weekend - measure Friday, restart Saturday, open Sunday -
including the DST case where the confirming tick disagrees with the cache, and
the stale/corrupt/implausible cache cases.

### When the offset cannot be measured at all

Measuring needs a *live* tick, so an engine started while the market is closed
has no offset and `ServerClock.offset()` raises `ServerTimeUnavailable` rather
than guess. (A mid-session loss of EURUSD does not raise - the last good offset
is kept, and an offset cannot change while the market is shut. So this is
precisely the weekend-restart case, and it clears itself at the open.)

Refusing is right. Doing it loudly is not: `MarketDataUnavailable` reaching a
generic `except Exception` becomes a full traceback *per cycle*. On 2026-09-12
that was 60 an hour from the evaluation path and **720 an hour** from stop
management, which runs every 5 seconds.

The invariant: **every per-cycle broker call must handle
`MarketDataUnavailable`**, because any of them can reach `_to_utc()`. Three run
on a timer - the account/candle refresh, `_manage_open_positions`, and
`_emergency_close_all`. They report through `_note_block()`, which says it once
per outage and again if the reason changes.

The subtle part, and the reason the first fix missed a path: whether a path
fires depends on **account state, not on the bug**. `get_open_positions()` only
touches the clock if positions exist, so the demo lab drowned in tracebacks
while the live engine - flat at the time, same code, same weekend - looked
perfectly healthy. A path can be broken for months and invisible.

```powershell
.venv\Scripts\python.exe scripts\test_clock_outage.py
```

Drives all three paths with a clock that never measures and asserts on the log:
no tracebacks, one line per outage, and it still speaks when the reason changes.
Run it after touching anything that reads a broker timestamp.

## A Supabase wobble must not lose a trade

Every caller wraps its Supabase call in try/except, so the engine *survives* an
outage. Surviving a write is not making it. `SupabaseClient` was single-shot,
and on 2026-09-12 Supabase served a run of 504s - visible in both engine logs,
and the same flakiness that set off the watchdog.

The dangerous one is `_persist_opened_trade()`. It logged the failure and
carried on to announce **TRADE OPENED**, so one badly-timed 504 would leave a
real position open at the broker with no `trades` row: invisible to
`_reconcile_closed_trades()` forever, absent from the dashboard, uncounted by
the evaluator - on the live account, real money in a position nothing tracks.
The same end state as the order-timeout bug in the next section, reached from
the opposite side.

Two changes, because reducing the odds is not the same as bounding the damage:

1. **`SupabaseClient._send()` retries transient failures** - 5xx, 408/425/429,
   timeouts and dropped connections - three attempts with linear backoff. A 4xx
   raises immediately: a malformed request does not improve on the second ask.
   Retrying a POST is safe here *because of the schema*: `trades.mt5_ticket` is
   `not null unique` (migration 0003) and `candles` upserts on a unique key, so
   a retry of a write that silently DID land comes back 409 and is treated as
   success - exactly-once, not at-least-once. `signals` and `engine_heartbeats`
   have no such key and could gain a duplicate row; that is accepted, because a
   duplicated evaluation record is cosmetic and a missing trade record is not.

2. **A write that still fails is announced**, via `trade_untracked()`. The OPEN
   alert has just told the user the trade is in hand, so leaving that
   uncorrected is the actual harm - the only other symptom is a trade that never
   closes in the dashboard, which nobody reads as "the write failed". The alert
   is precise about what still protects the position (the broker's own SL/TP
   are set and will fire) and what does not.

```powershell
.venv\Scripts\python.exe scripts\test_supabase_retry.py
```

Drives the real client against a stub PostgREST: a write survives two 504s, a
504 on a write that *secretly landed* is stored exactly once, a permanent
outage still raises so the caller can alert, and a 400 raises without retrying.

## A client-side order error doesn't mean the order failed

Also found live: `place_order()` raised `MT5ConnectionError` with MT5 retcode
10012 (TIMEOUT) - the client gave up waiting for a response - but the order
had actually filled on the broker's side. The original code treated any
exception from `execute()` as "nothing happened," which meant this specific
position existed as a real open trade with **no corresponding `trades` row** -
invisible to `_reconcile_closed_trades()` forever, since that logic only
checks positions it already knows about.

Fixed in `EngineLoop._open_trade()`: on an execution exception, it now
snapshots open positions before the attempt and checks for a new, matching
position (same symbol/direction/lot size) after a failure before giving up -
recovering and logging it as a `trade_recovered` event instead of silently
losing track of it. This is a heuristic match, not a guarantee - if you ever
run multiple concurrent strategies capable of placing the *same* symbol +
direction + lot size at the *same* moment, this could misattribute which
signal a recovered position belongs to. Not a concern at today's scale (one
strategy, sequential evaluation), worth revisiting if that changes.

## A filled order's price is not always in `result.price`

Found 2026-09-16: all 5 live trades were recorded with `entry_price = 0`, while
all ~100 demo trades on the same code were correct. `place_order()` recorded
`order_send()`'s `result.price` as the entry. The demo server returns the fill
there; the live server returns `0.0`.

**Real money was never exposed.** The broker's SL/TP were set correctly, and
stop management reads `price_open` from MT5's own positions, not from this
record. What broke was the record: `risk_amount` came out as
`|0 - stop| x value x lots`, about 2,400x too large ($8,139 instead of ~$3.60).
Every live trade therefore read as ~0R (a -$4.20 stop-out as -0.0005R), which
makes live performance unmeasurable. The live OPEN alerts also said "@ 0".

Fixed in `MT5BrokerAdapter._fill_price()`: a zero is never trusted. It asks the
position, then the deal, and only then falls back to the price that was sent,
which is wrong by at most the slippage. It never raises, because the order has
already filled and an exception would report a real position as a failed order.
`EngineLoop._risk_amount()` also refuses an entry of 0 and records no R rather
than a wrong one.

The 5 saved rows are repaired by `scripts/repair_entry_prices.py`. It takes the
entry from the broker's entry deal, and rebuilds `risk_amount` exactly from the
value captured at open (`old_risk / stop` = value x lots). Proven by
`scripts/test_fill_price.py` (17/17; 10/17 on the old code, which reproduces
the $8,139.56 row exactly).

**The lesson:** demo and live MT5 servers do not return the same fields. A
result from one is not evidence about the other, so check the first real trade's
recorded numbers, not just its alert.

## "Connected" meant "MT5.exe is running" - and the engine never checked which account it was on

Found live on **2026-07-15**: 31 orders in a row refused by MT5 with retcode
**10019 (NO_MONEY)** on a demo account holding **$10,000,046 in free margin**,
placing 0.01 lots needing ~$18. NO_MONEY was not a lie about the balance - MT5
was simply not looking at the account we thought it was.

Two independent defects combined:

1. **`is_connected()` returned `mt5.terminal_info() is not None`.**
   `terminal_info()` returns a struct whenever the terminal *process* is
   reachable; its `.connected` field is what reports the trade-server link, and
   the check ignored it. Every heartbeat therefore recorded
   `broker_connected: true` throughout the outage. The health signal could not
   observe the thing it claimed to observe.
2. **Nothing verified the terminal's account.** `connect()` calls
   `mt5.initialize(login=...)` **once**; afterwards the IPC bridge silently
   follows the terminal wherever it is pointed. With `MT5_LOGIN` empty (the
   documented attach-to-open-terminal mode) it never logs in at all - it
   inherits whatever account the terminal happens to be on, and cannot log back
   in, because it has no credentials.

The engine was paused 15:07-16:47 UTC, which only *hid* the onset - a paused
engine sends no orders. Failures began 7 seconds after the resume and continued
for two hours until the process died; the restart re-attached and "fixed" it.
Nothing alerted, because by every check the engine had, it was healthy.

**Fixed in `MT5BrokerAdapter`:**

- `is_connected()` now requires `terminal_info().connected` **and** that the
  terminal is still on the bound account.
- `connect()` reads `account_info()` and calls `_bind_account()`, which pins the
  adapter to one account: `MT5_LOGIN` when set, otherwise the account seen on
  the first connect. Any later move raises rather than trading on.

Returning `False` is also the repair: `EngineLoop._ensure_connected()` already
alerts and calls `connect()`, which re-runs `initialize(login=...)`. That path
existed the whole time and never fired because nothing could detect the fault.

**This only fully works if `MT5_LOGIN`/`MT5_PASSWORD` are set.** Without them the
adapter can detect drift and refuse, but cannot log back in - it will alert and
stay down until a human fixes the terminal. That is the correct failure, not a
good one.

## ...and then `connect()` crashed on its own log line, undoing all of it

Found 2026-07-17, and it had been live since the fix above was written.
`mt5_broker.py` referenced `logger` on two lines but never imported `logging`
or defined it, so `connect()` raised `NameError: name 'logger' is not defined`
at the `attached: account ...` line - which sits **after** `mt5.initialize()`
and `account_info()` succeed, but **before** `_verify_server()`,
`_bind_account()`, and the server-time offset measurement.

The loop caught it as a connect failure and retried. On the next tick
`is_connected()` returned `True` - it returns `True` while `_bound_login is
None` ("never connected yet - nothing to compare against") - so the engine
**limped onward and traded** with three properties silently off:

- the wrong-server refusal never ran;
- the account was never pinned, so `is_connected()` could never detect drift -
  the exact protection the section above exists to provide;
- `_server_utc_offset_seconds` stayed at its `0.0` default, reintroducing the
  ~3h server-time-as-UTC error and skewing the circuit breakers' "today".

Two lessons worth more than the fix:

- **A green compile is not a green run.** `py_compile` passes on this - a
  NameError is a runtime fault. This is the same trap as the deleted file that
  compiled clean (see `CLAUDE.md` rule 6).
- **Tail the startup, not just recent activity.** It was invisible for days
  because every check looked at the *latest* log lines, where a limping engine
  and a healthy one are indistinguishable. The failure only appears in the
  first two seconds after a restart.

## The watchdog: silence is not health

A dead lab and a lab with nothing to report both produce **silence**, so "no
READY alert yet" and "the engine died three days ago" were indistinguishable
from a phone. The engine cannot announce its own death: a crash, a logged-out
terminal, or a hung loop all just stop.

`infra/watchdog.ps1` is a scheduled task (every 5 min, as SYSTEM - no
interactive session needed, so it survives logoff) that reads the newest
heartbeat per **enabled** account straight from Supabase and alerts on Telegram
when one goes stale: one alert on silence, an hourly reminder while it
persists, one all-clear on recovery. If it cannot reach Supabase it alerts
about **that** - blind is not all-clear.

It shares nothing with the engine but `.env`: no Python, no venv, no MT5, and
it delivers Telegram itself rather than through the engine's notifier - a
watchdog routed through the thing it watches is not a watchdog. Watching
*enabled* accounts means it covers the live account automatically the day
`accounts.enabled` flips, with nothing to remember.

Heartbeats are only sent while `self._connected`, so a broker that never
connects reads as silence - which is correct, and is exactly what the section
above would have surfaced in five minutes instead of days.

### Who watches the watchdog: `scripts/test_watchdog.py`

A broken watchdog produces the same silence as a healthy system, so it is the
one component that cannot report its own failure. It has now done exactly that
twice: a recovery saved only at the end of a run (so a mid-run throw lost it and
the all-clear repeated forever), and `@(Invoke-RestMethod ...)`, which does not
flatten in PowerShell 5.1 - with **two** enabled accounts the per-account loop
ran once with `$account` bound to both rows, asked Supabase about an account
named `icmarkets-demo icmarkets-live`, and died on the unparseable timestamp
that came back. From the live account's first day until 2026-09-12 it therefore
checked *neither* engine, and the only visible symptom was a single Telegram
alert naming both accounts at once.

Both bugs were invisible to reading and obvious to a stub, so there is now a
stub. `scripts/test_watchdog.py` runs `watchdog.ps1` in `-DryRun` against a fake
Supabase across four scenarios - healthy, one engine dead, a transient 504, a
lasting outage - and asserts on the **alerts**, because alerts are the product.
It needs no VPS, no MT5 and no secrets:

```powershell
.venv\Scripts\python.exe scripts\test_watchdog.py
```

Run it after touching `watchdog.ps1`. It fails on both historical bugs.

Two general lessons, both PowerShell 5.1 and both now commented at the site:
`@(...)` around a *command* wraps rather than flattens, and a function
*unrolls* an array as it returns - so the fix for one is the cause of the other,
and a one-row result silently becomes a bare object with no `.Count`.

**Read this before installing the live terminal.** `MT5_TERMINAL_PATH` is also
empty for the demo engine, so a bare `mt5.initialize()` attaches to whichever
terminal Windows offers. `.env.live` pins `MT5_TERMINAL_PATH` for the
*live* engine, but the *demo* engine has no such pin - so once a second terminal
exists, the demo engine can attach to the **live** terminal. Its `ACCOUNT_KEY`
would still say `icmarkets-demo`, so `gating.py` would clear it as the demo
account and place `TEST_MODE=true` micro-lot orders on real money. Pin
`MT5_TERMINAL_PATH` for both engines before step 2 of `going-live.md`.

## TLS is verified against the OS trust store, not OpenSSL's bundle

Found live during Phase 6 VPS bring-up: the engine ran fine, MT5 connected,
and Supabase writes succeeded, but every Telegram notification failed with
`ssl.SSLCertVerificationError: ... self-signed certificate in certificate
chain` from `urllib.request.urlopen()` in `telegram_notifier.py`.

It was not a code bug and not a proxy - `telegram_notifier.py` and
`supabase_client.py` use the identical bare `urllib.request` pattern, and
Supabase worked. The difference was purely the destination host's chain:
Windows' own verifier trusted `api.telegram.org` (confirmed via a .NET
`SslStream` probe returning zero policy errors), but Python's bundled OpenSSL
couldn't build the same path - Windows does alternate-chain building / AIA
fetching that OpenSSL doesn't, so OpenSSL dead-ended at a self-signed cert in
the presented chain.

Fixed by adding `truststore` (a dependency) and calling
`truststore.inject_into_ssl()` once at the top of `scripts/run_engine.py`,
before anything opens a socket. This delegates certificate verification to the
OS verifier (Windows CryptoAPI) - **verification stays fully on**, it's just
sourced from the store that already trusts the chain, and it also tracks any
future root changes Windows makes. It's a no-op wherever OpenSSL already
succeeds (Supabase, the Anthropic API). **Don't "fix" a TLS error here by
setting `verify_mode = CERT_NONE` or an unverified context in the plugins -
route trust through the OS store instead.**

## Breakeven / trailing stop management

`DefaultExecutionEngine.manage_open_position()` ratchets the stop toward profit
while a position is open, called every `MANAGE_INTERVAL_SECONDS` (5s) by the
loop's `_manage_open_positions()`:

- at `breakeven_at_r` (default 1.0R) profit, the stop moves to entry - the trade
  can no longer lose on price, though a stop-out there still nets minus the
  commission (Telegram says "BREAKEVEN ... worst case now: just the fees");
- past `trail_start_r` (default 2.0R), the stop trails `trail_distance_r`
  (default 1.0R) behind price.

Thresholds are in R (the trade's initial risk), so they scale per instrument
without a fixed pip value; all four knobs live on `Settings`
(`trail_enabled` off reverts to the old leave-it-alone behaviour). Two safety
properties worth stating explicitly:

- **The stop is only ever moved in the profit-locking direction, never
  loosened.** A modify is sent only when the new stop improves on the current
  one by at least `MIN_STEP_R` (0.25R) - which also throttles broker calls and
  notification spam.
- **A mid-trade engine restart is safe, not optimal.** The initial-risk cache
  is in-memory; after a restart it's re-derived from the *current* stop. If that
  stop was already at breakeven the derived risk is ~0 and management stops for
  that trade - it stays protected by the breakeven stop but won't trail further.
  Never unsafe (the stop is still never loosened), just occasionally leaves gain
  on the table. MT5 continues enforcing whatever stop is set even while the
  engine is down.

## Two terminals: pin each engine, and verify where it landed

With a demo and a live MT5 terminal installed on the same box, **an empty
`MT5_TERMINAL_PATH` is dangerous**. `mt5.initialize()` with no path attaches to
whichever terminal Windows offers - harmless with one installed, a live-money
incident with two.

The failure it enables: the **demo** engine runs `TEST_MODE=true`, which places
real 0.01-lot orders. Attached to the **live** terminal it would trade real money
while tagging every alert `DEMO`. And `_bind_account()` would not save you -
with `MT5_LOGIN` empty, the first account it attaches to becomes "correct" by
definition.

Two things prevent it:

1. **Pin `MT5_TERMINAL_PATH`** in each engine's environment. The live engine
   already does this (`.env.live`); the demo engine's `.env`
   must too.
2. **`MT5BrokerAdapter._verify_server()`** refuses to trade when
   `account_info().server` doesn't match `MT5_SERVER`. The servers differ
   (`ICMarketsSC-Demo` vs `ICMarketsSC-MT5-3`), so a mix-up raises instead of
   trading. Every connect also logs the terminal path and account, so which
   account an engine is on is never invisible again.

Setting `MT5_LOGIN`/`MT5_PASSWORD` for both is stronger still: without
credentials the adapter cannot log back in, so a terminal that drifts to another
account can only be refused, not repaired.

**Stopping a live engine:** `Stop-ScheduledTask` kills the `powershell.exe`
wrapper but **not the `python.exe` it spawned**. Check for orphans with
`Get-Process python` and confirm the log has stopped growing - a disabled task
whose log is still being written is an orphaned engine, not a stopped one.

## Live trading is off behind four independent guards

Risk-based position sizing **is implemented and tested** (`engine/sizing.py`).
Live trading is currently ON for one strategy on `live_override` - see
docs/going-live.md for the exact state. It is gated by the four guards, not by
missing. Full procedure in [`going-live.md`](going-live.md). The guards:

1. **`Settings.live_trading_enabled` (`LIVE_TRADING_ENABLED`, default false)** -
   `engine/gating.py` blocks every strategy account-wide on a live account while
   it is off.
2. **`accounts.enabled = false`** on `icmarkets-live` (migration `0010`).
3. **`strategy_accounts.enabled = false`** for every strategy on live - so
   promoting a strategy to READY never silently starts it live.
4. **`strategies.readiness == 'ready'`** is required on live, and only
   `engine/evaluator.py` ever grants it.

**An earlier version made guard 1 mean "sizing isn't implemented yet". That was
a trap**: a safety property derived from a feature being missing evaporates the
instant the feature lands - implementing sizing would have silently disarmed it.
The guard is now an explicit switch that says nothing about what is built.

**`TEST_MODE` is not a guard.** It selects sizing *style*: `true` = the demo
lab's fixed 0.01 micro lot, `false` = real risk-based sizing. On a live account
`TEST_MODE=true` is the *dangerous* setting - it would place real micro-lot
orders sized for a demo.

## Readiness verdicts are statistical, not opinions

`engine/evaluator.py` grades each strategy from its real closed trades. READY
requires a bootstrap 95% CI on expectancy sitting **entirely above zero** over
at least `readiness_min_trades_ready` (100) trades, plus profit-factor and
drawdown vetoes. Verdicts always derive from the **demo** account - grading a
strategy on the account it was already allowed onto would be circular - and are
recomputed every `evaluation_interval_minutes`, so a decayed strategy is
demoted automatically and loses live eligibility without anyone intervening.

R-multiples are the unit throughout, which is why `trades.risk_amount` and
`trades.initial_stop_loss` are captured at open: trailing-stop management
rewrites `trades.stop_loss`, so the original risk distance is gone by the time
a trade closes. Trades without `risk_amount` (anything opened before this) are
excluded from R statistics rather than guessed at.

## The concurrent-trades cap must count what this pass has already opened

`max_concurrent_trades` is checked against the strategy's open positions. Those
were read once per candle pass, before the first symbol, so every symbol of the
pass was checked against the same snapshot: signals firing on one bar each saw
"0 open", and the cap bound only *between* passes.

Found 2026-11-13 in the live account's records. On 2026-11-10 08:00, with
`MAX_CONCURRENT_TRADES=2`, four longs opened on one bar (EURJPY, EURAUD,
GBPAUD, CADJPY) and all four stopped out: -4.4R, 2.6% of equity, in an hour. On
2026-10-19 the same cap had refused a third trade - only because that signal
arrived one pass later. Same-bar clusters are the london breakout's normal
shape, so the cap was missing exactly when it mattered. The consecutive-loss
breaker could not help: it counts closed trades, and these were all open.

**Fix:** `EngineLoop._open_trade` records each position it opens
(`_opened_this_pass`, and its owner), and `_positions_of` adds them to the
snapshot, so the next symbol of the pass sees them. Reset at each new snapshot,
so nothing is counted twice. It applies to the demo lab as well (cap 4 per
strategy) - that is the rule as written, now enforced.

`scripts/test_concurrent_cap.py` (10/10) replays that morning through the real
pass, risk engine and execution engine; it fails on the code before the fix.

## The rails added after the 2026-12-24 audit

A read-only audit of the whole system against the accounts' own records
(kept out of this public repo, in `private/`). Each item below was a way for the
live engine to do something nobody asked for, with nothing said. Tests:
`scripts/test_risk_budget.py` and `scripts/test_engine_rails.py`, both through
the real pass on fakes; `scripts/run_tests.py` runs every test file, and
GitHub runs it on every push (`.github/workflows/engine-tests.yml`). The tests
were checked by breaking the code in twenty-five places: every break is caught.
An independent review then found eight more faults by injecting failures into
simulated trading weeks; all eight are fixed and have a test. What is left is
under "Known, deliberate gaps".

- **The daily cap could not bind.** It read only losses already realised, so
  it could refuse the trade *after* the one that broke it. With per-pair risk
  at 5-7% and two positions allowed, the engine knowingly put 13% of the
  account at risk on one bar: on 2026-12-17 USDCHF long (6%) and CHFJPY short
  (5%) - the same bet against the franc - both stopped for -$81.69, and the
  breaker then printed "daily loss 15.41% >= cap 3.0%"; on 2026-12-07 one 7%
  trade lost $60.72 and it printed 11.39%. The cap is now a **budget checked
  before sizing** (`DefaultRiskEngine._risk_room`): capital x 3% - lost today
  - risk still open. A trade that does not fit is **sized down** to what is
  left, and refused only when that cannot buy the minimum lot. `capital` is
  the smaller of balance and equity, so broker credit and floating profit are
  not staked; since the same date each trade's own `risk_pct` is taken of that
  figure too (it was equity - and the live account's logged numbers only
  reconcile if about $170 of its ~$760 in December was credit). "Lost today"
  includes the entry side of the commission, which it used to miss. Open risk counts every position on the account, including ones
  opened earlier in the same pass and ones the engine does not own; a position
  with no stop makes it unknown, and unknown refuses. **Consequence: at 3% no
  single trade can risk more than 3% of the account, whatever `risk_pct` or
  `symbol_risk_pct` ask for.** Replayed: 2026-12-17 becomes one trade at 3%
  and one refusal; 2026-12-07's 7% trade becomes 2.2%.
- **Nothing bounded what the live experiment could lose in total.** The live
  strategy runs on `live_override`, which no verdict can revoke.
  `live_loss_budget_usd` (default 200, the "tuition" figure in
  `going-live.md`) caps realised loss since go-live plus open risk; at the
  limit the engine opens nothing and the refusal says to raise
  `LIVE_LOSS_BUDGET_USD` in `.env.live`. If the live record cannot be read the
  answer is "no trade", never "no limit".
- **Nothing asked whether a trade was worth its fee.** The commission is $7 a lot
  however tight the stop, and on 31 of live's first 74 trades it was 8% of the
  risk or more. Over 16 years such trades lost 0.18R to 0.33R each, the rest
  0.06R. `live_max_commission_pct` refuses them on live, with the share in the
  reason; the lab still records every signal. The fee lives in
  `mt5_broker.commission_for`, and the backtest charges from the same line.
- **Pause was a flag in memory.** Pause, pull, restart - the documented deploy
  - dropped it at the restart, as did a crash or a Windows reboot. It is now
  kept in `logs/pause-<account>.json` (gitignored, like the clock cache) and
  ENGINE STARTED says "PAUSED - kept from before the restart". An unreadable
  file means paused.
- **Emergency close-all left the engine armed**, so the next bar could reopen
  what had just been closed, and a close that failed was only a log line. It
  now pauses first (durably), tries each close up to three times, then reports
  how many closed and names any that did not. If MT5 will not list the
  positions, or lists fewer than the record has open, it says so once and keeps
  trying every few seconds for ten minutes, then names what it could not
  confirm. It used to report "closing 0 positions" and stop.
- **A failed MT5 read was an empty answer.** `positions_get()` returning None
  after an IPC stall read as "no positions"; `history_deals_get()` returning
  None read as "no losses today". The first made the engine believe it was
  flat; the second opened both loss breakers. Both now raise unless MT5 itself
  reports success or not-found (`_fail_unless_empty`), and a pass whose
  snapshot fails **ends** instead of evaluating against an empty book. So does
  one where MT5 answers "no positions" while a trade is open on record with no
  closing deal - which is what a terminal still syncing after a restart says. Five
  failed passes in a row send one ACCOUNT UNREADABLE alert - while the market
  is open, like every broker alert.
- **An order that failed could have filled, and nobody looked again.** A
  timeout, or a partial fill (which MT5 reports as an error), left a real
  position with no trades row: outside the cap, never recorded, absent from
  the dashboard. The adapter now separates a definite no (`OrderRefused`) from
  an unknown. After an unknown the alert reads ORDER UNCERTAIN, **nothing else
  opens until the next pass** has read the book again, and three passes look
  for the fill and take ownership of it (`_adopt_unconfirmed`).
- **A trade whose database row could not be written** left the cap one pass
  later. The engine now keeps the row, counts the trade as its own, retries
  every minute (NOT RECORDED, then RECORDED), and opens nothing new on live
  while the record is incomplete. The first pass after a start waits until it
  has read once which positions are its own.
- **A live position no row accounts for** is reported once (NOT THE ENGINE'S):
  opened by hand, or a fill the engine never heard of. One with no stop blocks
  new trades, and the message says so.
- **A position missing from one read was recorded CLOSED with no result**,
  permanently. A row is now closed only on a closing deal; without one it
  stays OPEN, is re-checked every pass, and is reported once after 10 minutes
  (`CLOSE NOT CONFIRMED`).
- **A restart traded the last closed bar however old it was** - up to an hour
  after the close the strategy priced from. See the stale-signal row above. In
  the first minutes after the hour, when the bar is still fresh, a restart also
  checks that it was not already traded, so a trade that opened and stopped out
  is not entered twice.
- **A wrong broker clock could place orders.** A bar that closes in the future
  was stamped with a wrong offset, so its session window is wrong too; a bar
  that looks an hour old is stale. Either way the signal is now refused. The
  demo traded the Asian session for three days in September 2026 on a clock 31
  hours ahead; this would have stopped the first order.
- **The news blackout looked an hour too early.** It measured from the breakout
  bar's OPEN, so on hourly bars it refused trades entered 30-90 minutes after
  a release and never one entered minutes before it - the one the rule is for.
  It now takes the bar and measures from its close, which is the entry
  (`_common.news_blackout`), in every strategy; `ema_trend_v1` had its own copy
  of the same mistake. Rare in practice: 16 of the ~60 days' `london_breakout_v1`
  evaluations were refused by it across both accounts. The backtest replays no
  calendar, so no backtest figure changes.
- **Guard 2 (`accounts.enabled`) was read once per process.** Disabling the
  account stopped nothing until a restart, while the health check already
  said blocked. It is re-read with the registries (every 30 s) and fails
  closed.
- **A change to live risk or to who may trade was silent.** The live engine
  now sends `SETTINGS CHANGED` with one line per change
  (`engine/gating.py::diff_gates`) - comparing only registries it actually
  read, so a Supabase outage is never announced as a change - ENGINE STARTED
  states the limits in force, and `check_engine_health.py` prints per-pair risk (it used to print
  0.75% for pairs risking 7%).
- **One AI review could freeze the loop.** The review runs on the thread that
  also moves stops and polls for close-all, and the SDK's own limit is 10
  minutes a try, three tries. The loop now waits at most 45 s
  (`AI_REVIEW_TIMEOUT_SECONDS`), discards a late verdict, and runs one review
  per tick so stops and commands are looked at in between.
- **READY could be granted against a failed backtest.** See
  `strategy-lab.md`: it now also needs `status: passed` in
  `config/screens.yaml`.

## Per-pair risk that sets itself (2026-12-27)

What it does and why is in [`going-live.md`](going-live.md), "Each pair's risk".
This is what keeps it from becoming a new way to lose money. Live only;
`scripts/test_auto_risk.py` checks all of it through the real loop, gate and risk
engine.

- **Up needs proof.** Above the strategy's own risk only with 100 trades and an
  average above zero beyond chance. The daily budget, the loss budget and
  `max_risk_pct` still apply after it.
- **What cannot be read never makes a trade bigger.** No record and no trades:
  0.40%. A failed read of the trades: the last numbers. A failed write: trades
  are sized from memory all the same, and the write is tried again.
- **The row is an output, not an input.** A number changed by hand in the
  database is never traded on while this is switched on: the engine puts its own
  back, and `SETTINGS CHANGED` says so. Its own changes are not announced as
  edits. Lowering the strategy's `risk_pct` works as before, at once, and no
  pair goes above it.
- **A trade counts once.** The demo takes the same signals seconds apart (73 of
  live's first 74), so its copy of a live trade is left out. So are voided trades
  and those whose fee live would have refused.

## Known, deliberate gaps (not bugs - documented so they aren't "discovered" again)

- **No netting of exposure by currency.** USDCHF long and CHFJPY short are two
  positions and one bet. Nothing recognises that; the daily risk budget bounds
  what the two can lose together (3%), which is why this is a gap and not an
  emergency.
- **Two ways past a limit remain, both needing several failures at once.** In
  24 simulated trading weeks with random faults injected, 18 broke a limit
  before the review's fixes and 2 after. (1) An order times out, fills all the
  same, and the engine restarts before the next pass: the new process does not
  know the position is its own, so the cap of 2 can become 3. The daily budget
  still counts it, and the owner is told (NOT THE ENGINE'S). (2) MT5 lists
  nothing, just after a restart, while a position opened BY HAND is on: no
  record says it exists, so the budget is over by that position's own risk.
- **READY is still a fixed-sample test applied at every look.** A strategy
  with no edge is labelled READY at some point in its first 400 trades about
  10% of the time, not 2.5%. The backtest-screen condition closes the
  practical hole (nothing has passed a screen); the sequential rule itself is
  unchanged.

- **News blackout is a best-effort filter, not a guarantee.**
  `ForexFactoryNewsProvider` (registered as `forexfactory`) pulls the free
  ForexFactory weekly economic calendar - no API key. The strategy blacks out
  entries within 30 min of a high-impact event in a traded currency. It's a
  free community mirror with no SLA, so the provider **fails open**: any
  fetch/parse error keeps the last good cache or, failing that, applies no
  blackout (same as the old placeholder) and logs a warning - it never crashes
  or stalls the loop. So a feed outage silently degrades to "no news filter",
  which is why the blackout sits on top of the session filter and circuit
  breakers rather than being relied on alone. (Finnhub's economic calendar,
  the original plan, turned out to be premium-only; the free ForexFactory feed
  covers this need without a paid plan. Swapping to a paid/official source is a
  new plugin + a one-line `plugins.yaml` change.)
- **No partial position closes.** The `trades` lifecycle is binary
  (`OPEN` → `CLOSED`); scaling out of a position isn't modeled.
- **Doesn't survive a reboot locally.** On this dev machine the engine runs
  as a detached background process with nothing to bring it back after a
  restart. On the VPS (Phase 6), Windows auto-login + a Task Scheduler "at
  logon" trigger (not a Windows service - see below) provide that.

## Why the VPS uses Task Scheduler, not a Windows service (NSSM)

The original plan called for wrapping the engine as an NSSM Windows service.
Corrected during Phase 6: MT5's Python bridge (`mt5.initialize()`) requires
running in the **same interactive desktop session** as the MT5 terminal GUI.
Windows services run in Session 0, which is isolated from any desktop session
by design - an NSSM-wrapped engine would never be able to see MT5, no matter
how correctly everything else was configured. The fix: Windows auto-login
brings up a real desktop session on boot, and a Task Scheduler "at logon"
trigger starts both the MT5 terminal and the engine into that same session.
Task Scheduler's own restart-on-failure settings (`infra/setup-scheduled-tasks.ps1`)
replace what NSSM would have provided. See `infra/vps-setup.md`.
