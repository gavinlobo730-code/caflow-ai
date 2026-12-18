/**
 * THE FACE CAPTIONS POST-A-595 ADDED ARE PRESENTED IN DIVISION I'S ORDER. The client's Balance Sheet, with the server's caption on
 * each row: a current investment is drawn under "Current investments", before Inventories, and a provision under "Short-term
 * provisions", after Other current liabilities, each with its figure; none falls into the uncovered group at the foot.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";

export const group = "schedule-iii-face-captions";

const BALANCE_SHEET = /api\/accounting\/balance-sheet(\?|$)/;
const line = (id, name, caption, paise) => ({ account_id: id, account_code: id, account_name: name, schedule_iii_caption: caption, balance_paise: paise });

const DATA = {
  assets: [{ label: "Assets", total_paise: 900_000, lines: [
    line("a-inv", "Stock in hand", "Inventories", 300_000),
    line("a-ci", "Liquid fund units", "Current investments", 250_000),
    line("a-dta", "Deferred tax asset", "Deferred tax assets (net)", 50_000),
    line("a-bank", "HDFC Bank", "Cash and cash equivalents", 300_000)] }],
  liabilities: [{ label: "Liabilities", total_paise: 400_000, lines: [
    line("l-ocl", "Expenses payable", "Other current liabilities", 300_000),
    line("l-stp", "Provision for bonus", "Short-term provisions", 100_000)] }],
  equity: [{ label: "Equity", total_paise: 500_000, lines: [line("e-cap", "Share capital", "Share capital", 500_000)] }],
  total_assets_paise: 900_000, total_liabilities_equity_paise: 900_000, is_balanced: true,
};

export const scenarios = [
  {
    id: "the-added-captions-sit-in-the-statements-order",
    title: "current investments sit before inventories and short-term provisions after other current liabilities",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: BALANCE_SHEET, reply: () => ok(DATA) });
      await page.goto(env.at("/accounting/?tab=balance-sheet"), { waitUntil: "networkidle" });
      await page.getByText("Liquid fund units", { exact: true }).waitFor();
      const firstCells = (await page.locator("tr > td:first-child").allInnerTexts()).map((t) => t.trim());
      const at = (label) => firstCells.indexOf(label);
      for (const caption of ["Current investments", "Inventories", "Deferred tax assets (net)", "Other current liabilities", "Short-term provisions"]) {
        assert.ok(at(caption) >= 0, `${caption} is not a caption row: ${firstCells.join(" | ")}`);
      }
      assert.ok(at("Deferred tax assets (net)") < at("Current investments"), "a non-current caption is drawn after a current one");
      assert.ok(at("Current investments") < at("Inventories"), "current investments are not before inventories");
      assert.ok(at("Other current liabilities") < at("Short-term provisions"), "short-term provisions are not after other current liabilities");
    },
  },
];
