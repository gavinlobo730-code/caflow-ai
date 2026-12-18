/**
 * A PLACEMENT THAT IS A READING IS SAID UNDER THE BALANCE SHEET (POST-A-726 point (11)). The client's Balance Sheet: where the server
 * names a reading (a company credit card's balance under Short-term borrowings, which Schedule III does not name), its sentence and
 * the accounts it reaches are drawn once under the statement, however many periods are shown; with none named, nothing is drawn.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";

export const group = "statement-readings";

const BALANCE_SHEET = /api\/accounting\/balance-sheet(\?|$)/;
const SENTENCE = "A company credit card's balance is shown under Short-term borrowings. Schedule III names no credit card.";
const line = (id, code, name, caption, paise, subtype) => ({ account_id: id, account_code: code, account_name: name, schedule_iii_caption: caption, balance_paise: paise, account_subtype: subtype });

const DATA = (readings) => ({
  assets: [{ label: "Assets", total_paise: 1_500_000, lines: [line("a-bank", "1002", "HDFC Bank", "Cash and cash equivalents", 1_500_000, "Bank")] }],
  liabilities: [{ label: "Liabilities", total_paise: 500_000, lines: [line("l-card", "2300", "HDFC Corporate Card", "Short-term borrowings", 500_000, "Credit Card")] }],
  equity: [{ label: "Equity", total_paise: 1_000_000, lines: [line("e-cap", "3001", "Share capital", "Share capital", 1_000_000, "Share Capital")] }],
  total_assets_paise: 1_500_000, total_liabilities_equity_paise: 1_500_000, is_balanced: true,
  ...(readings ? { readings } : {}),
});

async function atTheBalanceSheet(env, readings) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: BALANCE_SHEET, reply: () => ok(DATA(readings)) });
  await page.goto(env.at("/accounting/?tab=balance-sheet"), { waitUntil: "networkidle" });
  await page.getByText("HDFC Corporate Card", { exact: true }).first().waitFor();
}

export const scenarios = [
  {
    id: "a-reading-is-said-once-under-the-statement",
    title: "the server's reading is drawn once, with the accounts it reaches",
    async run(env) {
      await atTheBalanceSheet(env, [{ caption: "Short-term borrowings", accounts: ["HDFC Corporate Card"], sentence: SENTENCE }]);
      const notes = env.page.getByRole("note").filter({ hasText: SENTENCE });
      assert.equal(await notes.count(), 1, "the reading is not drawn exactly once");
      assert.match((await notes.innerText()).replace(/\s+/g, " "), /Accounts: HDFC Corporate Card/);
    },
  },
  {
    id: "no-reading-draws-nothing",
    title: "with no reading named, no note is drawn",
    async run(env) {
      await atTheBalanceSheet(env, undefined);
      assert.equal(await env.page.getByRole("note").filter({ hasText: "Schedule III names no credit card" }).count(), 0);
    },
  },
];
