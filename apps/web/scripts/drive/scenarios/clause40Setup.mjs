/**
 * WHAT A CLIENT MAKES AND WHICH LEDGERS COST IT ARE RECORDED FOR CLAUSE 40 (POST-A-750). Income Tax > Tax Audit > Form 3CD: the business is
 * chosen from the server's three words; only a manufacturer is asked for its ledgers; a ledger is offered the parts its own kind can be; the
 * register is read again after each change, so the ratio on the page is the one the marks just made; and a refusal is said in the server's words.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { pick, until } from "../kit.mjs";

export const group = "tax-audit-ratios";

const PARTS = [
  { code: "raw_materials", label: "Raw materials", of_stock: true, of_cost: true },
  { code: "wages", label: "Wages", of_stock: false, of_cost: true },
  { code: "in_process", label: "Stock in process", of_stock: true, of_cost: false },
];
const CONCERNS = [{ code: "manufacturing", label: "Makes goods" }, { code: "trading", label: "Buys and sells goods" }, { code: "services", label: "Provides services" }];
const REFUSED = "Depreciation is left out of the value of goods produced (ICAI Guidance Note on Tax Audit, paragraph 78.6).";

function served(state) {
  const ledger = (account_id, account_code, account_name, kind) => ({ account_id, account_code, account_name, kind, part: state.marks[account_id] ?? null });
  return { concern: state.concern, concerns: CONCERNS, parts: PARTS,
    ledgers: [ledger("a-wages", "5100", "Factory wages and allowances", "cost"), ledger("a-wip", "1210", "Work in progress", "stock"),
      ledger("a-dep", "6000", "Machine write-down", "cost")] };
}
function register(state) {
  const ratio = state.marks["a-wages"] ? { material_consumed_paise: 6_00_000_00, finished_goods_produced_paise: 11_00_000_00, material_to_goods_produced_bps: 5454 } : {};
  return { financial_year: "2025-26", client_id: CLIENT_ID, derived_count: 1, manual_count: 0, checklist_status: "draft", form_26: null,
    clauses: [{ code: "40", heading: "Turnover, gross profit and other ratios", derived: true, note: "Each ratio is by value.", ca_completes: false, ca_answer: null,
      form_26_items: null, value: { this_year: { financial_year: "2025-26", net_profit_before_tax_paise: 17_00_000_00, ...ratio, gaps: [] } } }] };
}

async function open(env, state) {
  const { page, stub } = env;
  const reads = { register: 0 };
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: state.may ?? ["read", "write"] } }) });
  stub.route({ method: "GET", re: /income-tax\/form-3cd\?/, reply: () => { reads.register += 1; return ok(register(state)); } });
  stub.route({ method: "GET", re: /income-tax\/form-3cd\/clause-40\?/, reply: () => ok(served(state)) });
  stub.route({ method: "PUT", re: /income-tax\/form-3cd\/clause-40$/, reply: (_req, body) => { state.concern = JSON.parse(body).concern; return ok(served(state)); } });
  stub.route({ method: "PUT", re: /income-tax\/form-3cd\/clause-40\/ledger$/, reply: (_req, body) => {
    const said = JSON.parse(body); state.sent = said;
    state.marks[said.account_id] = said.part;
    return ok(served(state));
  } });
  await page.goto(`${env.base}/income-tax/tax-audit/form-3cd/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
  await page.getByText("Clause 40: what this client does", { exact: true }).waitFor();
  return reads;
}
const words = (page) => page.locator("#main-content").innerText();

export const scenarios = [
  {
    id: "a-manufacturer-marks-a-ledger-and-the-ratio-appears",
    title: "Form 3CD clause 40: choosing a manufacturer asks for its ledgers, and marking one brings the ratio",
    async run(env) {
      const { page } = env;
      const state = { concern: null, marks: {} };
      const reads = await open(env, state);
      assert.equal(await page.getByRole("button", { name: "Mark", exact: true }).count(), 0, "ledgers are asked of a client whose business is not recorded");
      const before = reads.register;
      await page.getByLabel("What this client does").selectOption("manufacturing");
      await page.getByRole("button", { name: "Mark", exact: true }).waitFor();
      await until(() => reads.register > before, "the register is read again after the business is recorded");
      await pick(page, page.locator('button[aria-label="Ledger to mark"]'), /Factory wages and allowances/);
      const offered = await page.getByLabel("Part of the cost").locator("option").allInnerTexts();
      assert.deepEqual(offered, ["Choose the part", "Raw materials", "Wages"], "an expense ledger is offered a stock's part");
      await page.getByLabel("Part of the cost").selectOption("wages");
      await page.getByRole("button", { name: "Mark", exact: true }).click();
      await page.getByLabel("Part for Factory wages and allowances").waitFor();
      assert.deepEqual(state.sent, { client_id: CLIENT_ID, account_id: "a-wages", part: "wages" });
      await until(async () => (await words(page)).includes("Material to goods produced: 54.54%"), "the ratio the mark made is on the page");
      await page.getByRole("button", { name: "Take the mark off Factory wages and allowances" }).click();
      await until(async () => !(await words(page)).includes("Material to goods produced"), "the ratio goes with its mark");
      assert.equal(state.sent.part, null);
    },
  },
  {
    id: "a-trader-is-not-asked-for-ledgers-and-a-refusal-is-said",
    title: "Form 3CD clause 40: a trader is not asked for ledgers; a refused mark says why and changes nothing",
    async run(env) {
      const { page, stub } = env;
      const state = { concern: "manufacturing", marks: {} };
      await open(env, state);
      stub.route({ method: "PUT", re: /income-tax\/form-3cd\/clause-40\/ledger$/, status: 422, reply: () => ({ detail: REFUSED }) });
      await pick(page, page.locator('button[aria-label="Ledger to mark"]'), /Machine write-down/);
      await page.getByLabel("Part of the cost").selectOption("raw_materials");
      await page.getByRole("button", { name: "Mark", exact: true }).click();
      await page.getByText(REFUSED, { exact: true }).waitFor();
      assert.equal(await page.getByLabel("Part for Machine write-down").count(), 0, "a refused mark is on the list");
      await page.getByLabel("What this client does").selectOption("trading");
      await page.getByRole("button", { name: "Mark", exact: true }).waitFor({ state: "detached" });
    },
  },
  {
    id: "a-reader-sees-what-is-recorded-and-changes-nothing",
    title: "Form 3CD clause 40: a member who may only read sees the business and the marks and has nothing to press",
    async run(env) {
      const { page } = env;
      await open(env, { concern: "manufacturing", marks: { "a-wip": "in_process" }, may: ["read"] });
      assert.equal(await page.getByLabel("What this client does").isDisabled(), true);
      assert.equal(await page.getByLabel("Part for Work in progress").isDisabled(), true);
      assert.equal(await page.getByRole("button", { name: /Mark|Take the mark off/ }).count(), 0);
    },
  },
];
