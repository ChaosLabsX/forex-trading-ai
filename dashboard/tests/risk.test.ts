/** The dashboard's money arithmetic. `npm test` - Node runs TypeScript as is. */
import assert from "node:assert/strict";
import { test } from "node:test";
import type { StrategyAccount, Trade } from "../src/types.ts";
import { bySymbol, currencyRisk, openRisk, pairRisks, readTogether, riskStillOpen, sample, stakes, today } from "../src/lib/risk.ts";

let id = 0;
function trade(symbol: string, over: Partial<Trade> = {}): Trade {
  return {
    id: ++id, mt5_ticket: String(id), strategy_name: "london_breakout_v1", symbol, direction: "LONG", lot_size: 0.1,
    entry_price: 1.1, stop_loss: 1.09, take_profit: null, status: "CLOSED", realized_pnl: 0,
    opened_at: "2026-12-17T08:00:00Z", closed_at: "2026-12-17T10:00:00Z", account_key: "icmarkets-live",
    initial_stop_loss: 1.09, risk_amount: 10, void_reason: null, gross_profit: null, commission: null, swap: null, ...over,
  };
}
const near = (got: number, want: number) => assert.ok(Math.abs(got - want) < 0.005, `${got} is not ${want}`);

test("2026-12-17: USDCHF long and CHFJPY short are one bet on the franc", () => {
  const open = [
    trade("USDCHF", { entry_price: 0.8, stop_loss: 0.798, initial_stop_loss: 0.798, risk_amount: 42.56 }),
    trade("CHFJPY", { direction: "SHORT", entry_price: 195, stop_loss: 195.4, initial_stop_loss: 195.4, risk_amount: 31.9 }),
  ];
  near(openRisk(open).total, 74.46);
  const [top] = currencyRisk(open);
  assert.equal(top.currency, "CHF");
  near(top.amount, -74.46);
});

test("a stop moved to entry risks nothing, halfway risks half, and no stop is unknown - never zero", () => {
  assert.equal(riskStillOpen(trade("EURUSD", { stop_loss: 1.1 })), 0);
  assert.equal(riskStillOpen(trade("EURUSD", { stop_loss: 1.12 })), 0);
  near(riskStillOpen(trade("EURUSD", { stop_loss: 1.095 })) as number, 5);
  near(riskStillOpen(trade("EURUSD", { direction: "SHORT", stop_loss: 1.105, initial_stop_loss: 1.11 })) as number, 5);
  assert.equal(riskStillOpen(trade("EURUSD", { stop_loss: null })), null);
  assert.deepEqual(openRisk([trade("EURUSD", { stop_loss: null }), trade("GBPUSD")]), { total: 10, unknown: 1 });
});

test("three trades that made money and lost in R: the old table called this pair a winner", () => {
  const rows = bySymbol([
    trade("USDCAD", { realized_pnl: 70, risk_amount: 50 }),
    trade("USDCAD", { realized_pnl: -5.5, risk_amount: 5 }),
    trade("USDCAD", { realized_pnl: -5.5, risk_amount: 5 }),
    trade("AUDJPY", { realized_pnl: -1.87, risk_amount: 1.75 }),
  ]);
  assert.deepEqual(rows.map((r) => r.symbol), ["AUDJPY", "USDCAD"]); // by name, not by result
  near(rows[1].net, 59);
  near(rows[1].meanR as number, -0.267);
  assert.equal(rows[1].low, null); // three trades: too few to tell
});

test("an interval appears from 30 trades, contains the mean, and does not flicker", () => {
  const many = Array.from({ length: 40 }, (_, i) => trade("EURGBP", { realized_pnl: i % 3 === 0 ? 14 : -11 }));
  const a = sample(many);
  assert.ok((a.low as number) < (a.meanR as number) && (a.meanR as number) < (a.high as number));
  assert.deepEqual(a, sample(many));
  assert.equal(sample(many.slice(0, 29)).low, null);
});

test("today is the UTC day, and the streak counts back from the latest close", () => {
  const now = new Date("2026-12-17T12:00:00Z");
  const closed = [
    trade("USDCHF", { closed_at: "2026-12-17T09:00:00Z", realized_pnl: -45.41 }),
    trade("CHFJPY", { closed_at: "2026-12-17T10:00:00Z", realized_pnl: -36.28 }),
    trade("EURUSD", { closed_at: "2026-12-17T08:30:00Z", realized_pnl: 5 }),
    trade("CADJPY", { closed_at: "2026-12-16T23:59:00Z", realized_pnl: -5.74 }),
  ];
  const day = today(closed, now);
  near(day.net, -76.69);
  assert.deepEqual([day.trades, day.lossesInARow], [3, 2]);
});

test("stakes show the spread that dollars alone hide", () => {
  const since = new Date("2026-12-01T00:00:00Z");
  const s = stakes([trade("A", { risk_amount: 5 }), trade("B", { risk_amount: 5.2 }), trade("C", { risk_amount: 56.75 }),
    trade("D", { risk_amount: 900, opened_at: "2026-10-01T08:00:00Z" })], since);
  assert.deepEqual(s, { min: 5, typical: 5.2, max: 56.75 });
});

test("the three records read together", () => {
  const live = { n: 74, mean: -0.095, low: -0.359, high: 0.181 };
  assert.equal(
    readTogether(live, { n: 6413, mean: -0.039, low: -0.067, high: -0.01 }),
    "The backtest says this strategy loses: the whole range is below zero over 6,413 trades. Live is within what the backtest predicts."
  );
  assert.match(readTogether({ ...live, high: -0.05 }, { n: 900, mean: 0.02, low: -0.01, high: 0.05 }), /includes zero\. Live is doing worse/);
  assert.equal(readTogether(live, null), "");
});

test("each pair's risk as the engine stores it, with its record beside it - and as set by hand", () => {
  const link = (symbol_risk_pct: StrategyAccount["symbol_risk_pct"]): StrategyAccount => ({
    id: 1, strategy_name: "london_breakout_v1", account_key: "icmarkets-live", enabled: true, live_override: true, risk_pct: 0.75, symbol_risk_pct,
  });
  const record = { trades: 865, wins: 278, average: -0.133, expected: -0.096 };
  const at = "2026-12-28T07:00:00+00:00";
  assert.deepEqual(pairRisks(link({ USDCHF: 0.41, GBPJPY: 0.63, _record: { USDCHF: record }, _at: at })), {
    pairs: [{ symbol: "GBPJPY", pct: 0.63, record: null }, { symbol: "USDCHF", pct: 0.41, record }],
    at,
  });
  assert.deepEqual(pairRisks(link({ USDCAD: 7, NZDUSD: "6", EURUSD: 0 })), { pairs: [{ symbol: "USDCAD", pct: 7, record: null }], at: null });
  assert.deepEqual(pairRisks(link(null)), { pairs: [], at: null });
});
