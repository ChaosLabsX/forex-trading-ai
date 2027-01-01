# CLAUDE.md

Orientation for AI coding assistants (and humans) working in this repo. Read
this first; it links to everything else.

## What this is

A **quantitative research platform** that happens to be able to trade. A Python
engine runs 24/7 on a VPS against MetaTrader 5 / IC Markets, runs candidate
strategies on a demo account, and grades each one statistically. A React
dashboard monitors it. Personal use, not a SaaS product.

The point is not "a bot that trades". The point is **deciding, on evidence,
whether any strategy deserves real money** - and refusing when it doesn't. That
refusal is the product.

## Current status (read before assuming anything)

- **Engine: live 24/7** on the VPS (address in `private/access-notes.md`) via Task Scheduler +
  auto-login. Survives reboots unattended (verified).
- **17 strategies** run in the demo lab: `ema_trend_v1`, `london_breakout_v1`
  and, since 2027-01-01, **fifteen candidates on trial on the demo only**, at the
  owner's request (`lab_strategies` in `config/plugins.yaml`; "Candidates" in
  [`docs/strategy-lab.md`](docs/strategy-lab.md)). None passed its backtest
  (119,720 trades, thirteen of fifteen below zero after costs), so none can
  become READY. `asian_fade_v1` and `big_bar_follow_v1` predicted price before
  costs (+0.072R, +0.060R), by about what it costs to trade them, and have been
  below zero after costs since 2024. The live engine cannot load any of them. Do
  not tune, re-time or re-pair one on its demo results: each was one version,
  fixed before it was run, and with fifteen running the best always looks good.
  Six older ones are retired and no longer loaded, but still registered, so they
  can be backtested.
- **No demonstrated edge. Nothing is READY.** ~165,000 simulated trades across
  21 mechanisms and up to 16 years of history. Since the backtest was repaired
  on 2026-12-26, two signals of all those tested on it predict price BEFORE
  costs, and neither survives them (the two candidates above). Nine published
  effects were each tested once on the years after their papers: none passed. The closest, a day-trading system for stock
  indices, made money on eight markets and lost on all seven held back. The
  mean-reversion signal this file used to call real (+0.041R on FX, +0.048R on
  indices) was a backtest fault: repaired, it is -0.005R and -0.002R.
  `london_breakout_v1`, the live one, is -0.082R over 6,467 trades, CI
  [-0.109, -0.055]. The one effect that was real, `gotobi_usdjpy_v1` (Japanese
  payment-day dollar buying), has been gone since 2018. Trading ahead of
  month-end rebalancing, the best-evidenced idea a 2026-12-26 literature search
  turned up, made nothing here after its paper's data ended. See
  [`docs/research-log.md`](docs/research-log.md) - **read it before proposing a
  strategy.**
- **LIVE TRADING IS ON, for exactly one strategy.** Since 2026-09-05 the live
  account (`icmarkets-live`, IC Markets) is funded with **$200**
  and all four guards are deliberately open for **`london_breakout_v1` only**:
  `LIVE_TRADING_ENABLED=true` in `.env.live`, `accounts.enabled=true`,
  `strategy_accounts.enabled=true`, and `live_override=true` standing in for the
  READY verdict it does not have. `max_risk_pct` is 7 and `max_margin_use_pct` 100,
  so no trade is refused for margin unless the broker itself would refuse it. Every
  other strategy is `enabled=false` on live. See
  [`docs/going-live.md`](docs/going-live.md).
- **The live engine sets each pair's risk itself** since 2026-12-27, at the owner's
  request (in force once the VPS has pulled and the live engine has restarted):
  0.40% to 0.75% of the account from the pair's own record, up after wins, down
  after losses; above 0.75% only for a pair proven profitable over 100+ trades,
  which none is (`engine/auto_risk.py`, `engine/pair_risk.py`). It writes
  `strategy_accounts.symbol_risk_pct`, which the owner had set by hand to 5-7% on
  seven pairs since 2026-11-19; `LIVE_AUTO_PAIR_RISK=false` gives the row back.
  **It is not a prediction**: three ways of reading a pair's past were tested on
  4,054 trades, and none told how its next trade ends.
- **Live is a bet on a strategy the evidence says loses.** Backtest -0.082R over
  16 years, both halves negative; live -0.095R over 74 trades, -$66.00 by
  2026-12-23 (-$62.54 of it since the 2026-11-19 risk increase); demo +0.034R
  over 148, CI [-0.164, +0.240]. Live and its demo twins agree to 0.011R a
  trade, so live teaches nothing the demo does not. Whether live keeps trading
  it is the owner's decision - ask, never toggle it unasked. The $200 is sized
  as tuition, not as an investment - do not let anything in here imply the edge
  is settled.
- **Loss limits and control fixes from the 2026-12-24 audit are in the code
  since 2026-12-26** - they take effect on the VPS once it has pulled and both
  engines have restarted. On live: the 3% daily cap is now a budget checked
  *before* a trade is sized (lost today + open risk + this trade), so no trade
  risks more than 3% whatever `symbol_risk_pct` says; trades are sized on the
  smaller of balance and equity, not on broker credit; a $200 total loss budget
  (`LIVE_LOSS_BUDGET_USD`); no trade whose commission is 8% of its risk or more
  (`LIVE_MAX_COMMISSION_PCT`); a pause that survives restarts; close-all that
  retries and pauses; failed MT5 reads that stop the pass instead of reading as
  "flat"; an order that fails is looked for in case it filled. On both: a
  signal older than 5 minutes, or stamped by a wrong clock, is not traded, and
  the news blackout is measured from the entry (it was an hour early). See "The rails added
  after the 2026-12-24 audit" in [`docs/safety-rails.md`](docs/safety-rails.md).
  Replayed (`scripts/replay_limits.py`, `scripts/pair_risk_test.py`), the middle
  year on $585 goes from -$335 under the old rules to -$134 with 5-7% on seven
  pairs, and to -$57 with each pair's record setting its risk. About six years in
  seven still lose.
- **Backtest figures dated before 2026-12-26 are too good** - by 0.038R a trade
  on `london_breakout_v1`, measured. The walk skipped the bar each trade was
  entered on. Do not quote them.
- **The demo lab keeps running regardless**, and remains the only thing that
  produces a READY verdict - which since 2026-12-26 also needs a passed
  backtest screen in `config/screens.yaml`. Nothing has passed one. Retired: `donchian_breakout_v1`,
  `donchian_trending_v1` (2026-08-30), `range_fade_v1`, `range_fade_h4_v1` and
  `london_breakout_crosses_v1` (2026-09-16), `london_breakout_wide_v1`
  (2026-11-03) - reasons in the research log.

## Hard constraint - read before proposing anything MT5-related

MT5 has no public REST API. The official `MetaTrader5` Python package only works
by talking to a **locally running, logged-in MT5 terminal**, and is
**Windows-only**. It is a synchronous IPC bridge with no push/callback model -
polling is the only option. There is no serverless or cross-platform version of
the execution side; don't suggest one. (A different *broker* - IBKR, Tradovate -
would remove this, and the `BrokerAdapter` interface exists so that is a plugin,
not a rewrite. See the research log for why that is a real but premature move.)

## Architecture in one paragraph

`engine/` is a Python package with 8 abstract interfaces
(`engine/core/interfaces/`) and a config-driven plugin registry
(`engine/registry.py` + `config/plugins.yaml`) - core code never imports a
concrete plugin. `engine/loop.py` is the running process: connect → refresh
candles → evaluate each strategy against **its own** positions → risk-check →
execute → manage stops → reconcile closures → AI review (shadow; always live, opt-in+sampled on demo) → grade
strategies → poll for dashboard commands. Behaviour is driven at runtime by
**registries in Supabase** (accounts, strategies, strategy_accounts), so
dashboard toggles and evaluator verdicts land on a live engine with no redeploy.
`dashboard/` is a React SPA reading Supabase directly (anon key, RLS-scoped).

## Docs map

| Doc | Read for |
|---|---|
| [`docs/research-log.md`](docs/research-log.md) | **what has been tested and what it returned.** Read before proposing any strategy - it records the dead ends and the rule against mining for variants |
| [`docs/strategy-lab.md`](docs/strategy-lab.md) | how a strategy is graded, the registries, gating, isolation, how to add one |
| [`docs/going-live.md`](docs/going-live.md) | **the real-money runbook** - the four guards, sizing, the exact procedure. Assumes no prior context |
| [`docs/safety-rails.md`](docs/safety-rails.md) | circuit breakers, TEST_MODE, RLS model, every bug found live and why |
| [`docs/architecture.md`](docs/architecture.md) | system layout, data flow, security model |
| [`docs/plugin-system.md`](docs/plugin-system.md) | the interface/plugin pattern, how to extend it |
| [`docs/engine.md`](docs/engine.md) | the engine in depth - loop mechanics, plugin behaviour |
| [`docs/dashboard.md`](docs/dashboard.md) | the React dashboard - structure, auth, how to add a view |
| [`infra/vps-setup.md`](infra/vps-setup.md) | VPS setup, both engines, how to restart either |
| [`APP-CREATION-PLANNING.md`](APP-CREATION-PLANNING.md) | the original phased roadmap and the reasoning behind early decisions |
| `private/audit-2026-12-24-raw-findings.md` | the unedited findings of the 2026-12-24 audit - 72 of them, each with file, line, fix and test. Most are NOT fixed yet; read before starting on any of them. On the owner's machine only: it lists unfixed weaknesses and this repo is public |

## Conventions specific to this repo

- **Every plugin class takes exactly one constructor argument: `settings: Settings`.** Anything else arrives as a method parameter (`ExecutionEngine.execute(order, broker)`, `RiskEngine.validate_signal(..., broker, risk_pct)`) - broker facts are the broker's, not config's.
- **This repository is PUBLIC.** No addresses, logins, account numbers or lists of unfixed weaknesses in anything committed - those go in `private/` (gitignored).
- **Secrets live in `.env` (root), `.env.live` (the live engine's delta) and `dashboard/.env`** - all gitignored. `config/plugins.yaml` is not secret and is committed.
- **Migrations in `supabase/migrations/` are numbered and additive - never edit an applied one.** Applied by hand via the Supabase SQL editor (no Management API token is available locally, and no `supabase` CLI is in use).
- **RLS is the dashboard's real security boundary, not the anon key.** Grants are needed for *every* role that queries a table - a real 403 bug came from granting `anon` only. Everything requires sign-in since migration `0008`.
- **The engine runs via Task Scheduler on the VPS, never a Windows service/NSSM.** MT5's bridge needs an interactive desktop session; Session-0 can't provide one.
- **Logs are per-account** (`logs/engine-<ACCOUNT_KEY>.log`). Two engines sharing a `RotatingFileHandler` corrupt it.
- **Per-account engine state lives beside the logs and is never committed**: `logs/clock-<account>.json` (the broker's measured offset) and `logs/pause-<account>.json` (whether the engine is paused). A test must never write the pause file of a real account key - a bare `EngineLoop.__new__` loop has no pause file for exactly that reason.
- **`None` from an MT5 read is a failure, not an empty answer.** `positions_get()` and `history_deals_get()` return `None` on an IPC stall; treat it as "nothing there" and the engine believes it is flat. Use `_fail_unless_empty` (`mt5_broker.py`).
- **`config/pair_record.json` is what each pair's record starts from**, written by `scripts/pair_risk_test.py --write` from the 16-year replay. Real trades opened after its `until` are added on top, so never edit it by hand, and write it again only after a new `scripts/replay_limits.py --collect`.
- **Screen results live in `config/screens.yaml`**, and READY needs `status: passed` there. Set it only after a pre-registered backtest has passed its own criteria.
- **Indicators (`engine/indicators.py`) are hand-rolled** - EMA/SMA/ATR/ADX/RSI, dependency-free on purpose.
- **A new idea is a lab candidate first** (`engine/plugins/strategies/_candidate.py`): rule and pass criteria committed to the research log, a chart that fires it in `scripts/test_candidates.py`, then `scripts/screen_candidates.py --run`, once. That test also runs every candidate over pure chance (`scripts/candidate_market.py`): one that earns there is seeing the future.
- **The backtest's stop management is about 0.01R a trade too kind** (coin flips read +0.015R on it, 2027-01-01). Treat a gross edge smaller than that as nothing.
- **PostgREST returns at most 1,000 rows and says nothing.** Page every read of `trades` or `signals` (`engine/evaluator.py`, `dashboard/src/lib/useStrategyLab.ts`).
- **Long history is read with `get_history`, never `get_candles`.** The broker's server switches UTC+3/UTC+2 with US daylight saving; `get_candles` applies today's offset to every bar, which is right for the engine's recent windows and an hour wrong across a switch. Backtests, autopsies and anything spanning weeks must use `get_history` (per-bar offsets, verified against the measured clock). Found 2026-11-03, after every london-breakout backtest had run part of each year an hour off.
- **`StrategyPlugin.evaluate()` returns `StrategyEvaluation(signal, reason)`** - every evaluation is logged with why, fired or not.
- **All Telegram copy lives in `engine/reporting.py`.** One grammar: icon + headline + the number that matters, then context, then at most one line of detail. The notifier only delivers.
- Windows-only project: PowerShell conventions, backslash paths fine, no Docker/Linux-only tooling for anything touching MT5.

## Rules that exist because breaking them costs real money

1. **Never generate strategy variants until one passes a backtest.** 60+ tests have produced *fewer* significant results than chance predicts. Mining harder manufactures a false positive - the one that gets funded and loses.
2. **Never lower the READY bar** to make something qualify.
3. **Never weaken a live guard** without the user explicitly asking, in that session. There are four, off by default: `LIVE_TRADING_ENABLED`, `accounts.enabled`, `strategy_accounts.enabled`, and `readiness == 'ready'` (or `strategy_accounts.live_override`). All four are currently OPEN for `london_breakout_v1` on a funded account - see `docs/going-live.md`.
4. **`TEST_MODE` is not a safety guard.** It selects sizing style (`true` = the broker's minimum volume for that symbol, for the lab; `false` = real risk-based sizing). On a live account `TEST_MODE=true` is the *dangerous* setting.
5. **Screen with `scripts/backtest.py` before the lab.** Minutes vs months.
6. **Verify by exercising the real code path.** This repo has a history of green checks on broken things: `py_compile` passed on a *deleted* file; a backtest hardcoded to the wrong timeframes reported "no trades" instead of failing. Run the thing.
7. **Run `python scripts/run_tests.py` before every deploy.** Nothing else re-checks the rails. One test had been failing on its own for a week before anyone ran it (a fixed date that aged past a threshold).
8. **Never choose pairs, hours or sizes from a handful of live results.** The 2026-11-19 per-pair risk was set on 2-5 trades a pair and cost $51 on its next 12 trades; noise alone makes about half of all pairs look like winners on samples that small. Live's per-pair risk is automatic and narrow for that reason: do not widen its range or tune `engine/pair_risk.py` without a new pre-registered test.

## Running things locally

```
# engine (from repo root, venv active)
pip install -e .
cp .env.example .env
python scripts/smoke_test_registry.py     # no external calls - proves the registry wires up
python scripts/run_tests.py               # every scripts/test_*.py - no broker, database or network
python scripts/backup_tables.py           # read-only copy of trades/signals/reviews to backups/ (gitignored)
python scripts/run_engine.py              # the real loop (needs MT5 open + logged in)
python scripts/backtest.py <strategy_key> # screen a strategy against real history
python scripts/backtest.py <key> XAUUSD   # one symbol + its own half-split
python scripts/backtest.py <key> --bars 99999  # all the history the terminal has, not the last ~3 years
python scripts/screen_candidates.py       # the verdict on every lab candidate (--collect prices, then --run, first)
python scripts/list_symbols.py            # broker symbol groups and their cost-in-R
python scripts/diagnose_costs.py          # every input to the cost model
python scripts/replay_limits.py           # what the live limits do to 16 years of live's trades (--collect first, once)

# dashboard (from dashboard/)
npm install && cp .env.example .env && npm run dev
npm test                                  # the risk and evidence arithmetic
```

## The two engines

One repo, one checkout, two engine processes - one per account. They differ only
in the env file they load:

| | Demo lab | Live |
|---|---|---|
| Task | `ForexAI-Engine` | `ForexAI-Engine-Live` |
| Command | `python.exe scripts\run_engine.py` | `python.exe scripts\run_engine.py --env-file C:\ForexAI\.env.live` |
| Config | `.env` | `.env` **plus** `.env.live` layered on top |
| MT5 terminal | the demo install | its own second install (`MT5_TERMINAL_PATH`) |
| Log / pid | `logs\engine-icmarkets-demo.{log,pid}` | `logs\engine-icmarkets-live.{log,pid}` |
| Console title | `ForexAI  -  DEMO LAB (...)` | `*** ForexAI  -  LIVE / REAL MONEY ARMED (...) ***` |

**Both tasks execute python directly.** Never put a launcher script in between:
Task Scheduler owns what it executes, so a wrapper means stopping the task kills
the wrapper and leaves the engine running, reparented - and the next start gives
you two engines on one account.

`.env.live` is a **delta** over `.env`, not a replacement. It holds the account
key, the live terminal path, live credentials, `TEST_MODE=false` and guard 1;
Supabase, Telegram and Anthropic keys keep coming from `.env`. See
`.env.live.example`.

Startup guards live in the engine, so they hold however it was started:
`run_engine.py` refuses a non-default account that is not fully pinned, and
`loop.py` refuses `TEST_MODE=true` on a live account.

## On the VPS

```powershell
cd C:\ForexAI
git pull

# either engine restarts the same way
Stop-ScheduledTask -TaskName "ForexAI-Engine";      Start-ScheduledTask -TaskName "ForexAI-Engine"
Stop-ScheduledTask -TaskName "ForexAI-Engine-Live"; Start-ScheduledTask -TaskName "ForexAI-Engine-Live"

Get-Content C:\ForexAI\logs\engine-icmarkets-live.log -Tail 25 -Wait

# alive? armed? actually evaluating? - and if nothing traded, why not
.venv\Scripts\python.exe scripts\check_engine_health.py
```

`scripts/check_engine_health.py` is the first thing to run when an account
looks idle. "No trades" is ambiguous - a blocked strategy and a working one
that found no setup both produce silence - so it reads the `signals` table,
which records every evaluation *and its reason*, fired or not. It also prints
the live gate through the engine's own `StrategyGate`, and takes guard 1 from
the heartbeat rather than a config file, because only the running process knows.

`infra/restart-live-engine.ps1` does the live restart and *verifies* it - waits
for the old engine to exit, for a new pid, and for this restart's `attached:`
line. Use it when you want proof rather than assumption.
