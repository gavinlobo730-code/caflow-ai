/**
 * BRINGING A REGISTER OVER, AND WHAT ITS ASSETS CARRY (POST-B-219, B-220, B-226, B-227), driven in a browser against a stubbed server.
 *
 *   1. a date inside a financial year asks the file for what had accumulated on that 1 April, sends it with the credit and the block as
 *      typed, and the result shows the register beside the ledger with the server's own sentence;
 *   2. an asset brought over is corrected with its block CHOSEN and its input credit recorded, and only what changed is sent; one bought
 *      here is not offered the credit;
 *   3. the Reports tab compares the register with the ledger, and a comparison that failed says so and never that they agree;
 *   4. an Appendix I item fills the block's name, its rate and its row on the return.
 *
 * What a date, a block or a credit is, is the server's and tested there. No scenario has a date of its own: the drive's clock is 8 October 2026.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "opening-register";

const L = 100_000_00;
const BROUGHT = {
  id: "fa-1", asset_code: "TAG-1", asset_name: "Lathe", asset_category: "Plant & Machinery", location: "Factory", custodian: null,
  purchase_date: "2021-06-12", purchase_cost_paise: 10 * L, salvage_value_paise: 0, depreciation_method: "WDV", wdv_rate_percent: 15,
  useful_life_years: null, accumulated_depreciation_paise: 4 * L, is_disposed: false, notes: null, it_block_key: null, put_to_use_date: null,
  component_of: null, opening_position_date: "2026-09-30", igst_paise: 0, cgst_paise: 0, sgst_paise: 0, itc_eligible: null,
};
const BOUGHT = { ...BROUGHT, id: "fa-2", asset_code: "FA-0002", asset_name: "Drill", opening_position_date: null };
const BLOCKS = { blocks: [
  { key: "Plant and machinery 15%", rate_percent: 15, includes: ["Machinery and plant, general"] },
  { key: "Plant and machinery 40%", rate_percent: 40, includes: ["Computers and computer software", "Books"] },
  { key: "Land", rate_percent: null, includes: [] }], in_use: ["Office kit 10%"] };
const side = (register, ledger) => ({ register_paise: register, ledger_paise: ledger, difference_paise: ledger - register });
const SHORT = "The ledger holds ₹2,00,000.00 less than the register in the cost of fixed assets. An opening balance not yet entered is the usual cause.";
const TIE = { assets: 1, cost: side(10 * L, 8 * L), accumulated: side(4 * L, 4 * L), net: side(6 * L, 4 * L), agrees: false,
  ledgers: [{ account_code: "1501", account_name: "Plant & Machinery", holds_depreciation: false, amount_paise: 8 * L },
            { account_code: "1590", account_name: "Accumulated Depreciation", holds_depreciation: true, amount_paise: 4 * L }], sentences: [SHORT] };
const TIE_OUT = /\/api\/fixed-assets\/ledger-tie-out\?/;

function stubs(stub, { tie = () => ok(TIE) } = {}) {
  stub.setTable("fixed_assets", [BROUGHT, BOUGHT]);
  stub.route({ method: "GET", re: /\/api\/fixed-assets\/categories\?/, reply: () => ok([{ category: "Plant & Machinery", depreciable: true, classes: [] }]) });
  stub.route({ method: "GET", re: /\/api\/fixed-assets\/income-tax-blocks\?/, reply: () => ok(BLOCKS) });
  stub.route({ method: "GET", re: TIE_OUT, reply: tie });
}

// The template names its columns by key, as every template of the shared dialog does.
const HEADERS = ["asset_code", "asset_name", "asset_category", "purchase_date", "cost", "accumulated_depreciation",
  "accumulated_at_year_open", "depreciation_method", "it_block_key", "cgst", "sgst", "credit_taken"];
const ROW = ["TAG-1", "Lathe", "Plant & Machinery", "12-06-2021", "1000000", "400000", "350000", "WDV", "P&M 15%", "90000", "90000", "Yes"];

async function correct(page, name) {
  await page.getByRole("row").filter({ hasText: name }).getByRole("button", { name: "Correct", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await drawer.waitFor();
  return drawer;
}

export const scenarios = [
  {
    id: "a-date-inside-a-year-asks-for-the-years-opening-and-the-result-is-compared-with-the-ledger",
    title: "Fixed assets > Import opening register: a date inside a year asks for its 1 April figure, and the result shows register and ledger",
    async run(env) {
      const { page, stub } = env;
      stubs(stub);
      stub.route({ method: "POST", re: /\/api\/fixed-assets\/opening-register$/, reply: () => ok({
        as_at: "2026-09-30", dry_run: false, received: 1, created: 1, would_create: 0, already_recorded: 0, rejected: 0, cost_paise: 10 * L,
        accumulated_paise: 4 * L, net_paise: 6 * L, by_category: [{ asset_category: "Plant & Machinery", assets: 1, cost_paise: 10 * L,
          accumulated_paise: 4 * L, net_paise: 6 * L }], gaps: [], next_depreciation_month: "2026-10",
        ledger_note: "The opening balances already carry these assets.", rows: [{ row: 1, asset_code: "TAG-1", status: "new", problems: [], warnings: [], id: "fa-1" }] }) });
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Import opening register" }).click();
      const dialog = page.getByRole("dialog");
      const pick = dialog.locator("select");
      await pick.selectOption("2026-03-31");
      assert.equal(await dialog.getByText("inside a financial year", { exact: false }).count(), 0, "a 31 March asks for no such figure");
      await pick.selectOption("2026-09-30");
      await dialog.getByText("accumulated on 01 Apr 2026", { exact: false }).waitFor();
      await dialog.getByRole("button", { name: "Choose the file…" }).click();
      await page.locator('input[aria-label="CSV or Excel file to import"]').setInputFiles({
        name: "register.csv", mimeType: "text/csv", buffer: Buffer.from(`${HEADERS.join(",")}\n${ROW.join(",")}\n`) });
      await page.getByRole("button", { name: /^Import \d+ rows?$/ }).click();
      await page.getByText("1 new record imported").waitFor();
      const [sent] = JSON.parse(stub.writesTo(/opening-register$/, "POST")[0].body).rows;
      assert.deepEqual([sent.year_opening_accumulated_paise, sent.cgst_paise, sent.sgst_paise, sent.igst_paise, sent.credit_taken, sent.it_block_key],
        [35 * L / 10, 9 * L / 10, 9 * L / 10, 0, "Yes", "P&M 15%"]);
      await page.getByRole("dialog").getByRole("button", { name: "Close" }).last().click();
      await page.getByText("The register and the ledger now").waitFor();
      await page.getByText(SHORT).waitFor();
      await page.getByText("The next depreciation run starts at Oct 2026", { exact: false }).waitFor();
    },
  },
  {
    id: "an-asset-brought-over-has-its-block-chosen-and-its-credit-recorded",
    title: "Fixed assets > Correct: the block is chosen from the server's list and the credit of an asset brought over is recorded, sending only those",
    async run(env) {
      const { page, stub } = env;
      stubs(stub);
      stub.route({ method: "PATCH", re: /\/api\/fixed-assets\/fa-1$/, reply: () => ok({ id: "fa-1", acquisition_reposted: false }) });
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      let drawer = await correct(page, "Drill");
      assert.equal(await drawer.getByText("GST on the purchase", { exact: true }).count(), 0, "an asset bought here carried its tax through its entry");
      await drawer.getByRole("button", { name: "Cancel" }).click();
      drawer = await correct(page, "Lathe");
      const block = drawer.getByLabel("Income-tax block (s.32)");
      await block.locator("option", { hasText: "Office kit 10%" }).waitFor({ state: "attached" });   // the list is read when the drawer opens
      const options = await block.locator("option").allInnerTexts();
      assert.deepEqual(options, ["Not recorded", "Office kit 10%", "Plant and machinery 15%: Machinery and plant, general",
        "Plant and machinery 40%: Computers and computer software; Books", "Land"]);
      await block.selectOption("Plant and machinery 15%");
      await drawer.getByLabel("CGST (₹)").fill("90,000");
      await drawer.getByLabel("SGST (₹)").fill("90000");
      await drawer.getByLabel("Input credit taken on it").selectOption("yes");
      await drawer.getByRole("button", { name: "Save correction" }).click();
      await drawer.waitFor({ state: "detached" });
      assert.deepEqual(JSON.parse(stub.writesTo(/fa-1$/, "PATCH")[0].body),
        { it_block_key: "Plant and machinery 15%", cgst_paise: 9 * L / 10, sgst_paise: 9 * L / 10, itc_eligible: true });
    },
  },
  {
    id: "the-reports-tab-compares-the-register-with-the-ledger-and-a-failed-read-is-not-agreement",
    title: "Fixed assets > Reports: the register beside the ledger with the difference named, and a failed comparison says it was not made",
    async run(env) {
      const { page, stub } = env;
      let down = true;
      stubs(stub, { tie: () => (down ? refuse("The ledger is not available just now.", 503) : ok(TIE)) });
      stub.route({ method: "GET", re: /register-integrity\?/, reply: () => ok({ checked: 2, findings: [], not_checked: [] }) });
      await page.goto(env.at("/fixed-assets/?tab=reports"), { waitUntil: "networkidle" });
      await page.getByText("The register has not been compared with it.", { exact: false }).waitFor({ timeout: 30000 });
      assert.equal(await page.getByText("The register and the ledger agree.").count(), 0);
      down = false;
      await page.getByRole("button", { name: "Compare again" }).click();
      await page.getByText(SHORT).waitFor();
      await page.getByText("−₹2,00,000.00", { exact: true }).first().waitFor();
      await page.getByText("Ledgers read: Plant & Machinery ₹8,00,000.00; Accumulated Depreciation ₹4,00,000.00.").waitFor();
    },
  },
  {
    id: "an-appendix-i-item-fills-the-blocks-name-its-rate-and-its-row",
    title: "§32 > Add a block: choosing computers fills Plant and machinery 40%, its rate and its row on the return",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "compute"] } }) });
      stub.route({ method: "GET", re: /income-tax\/section-32\/itr-rows$/, reply: () => ok({ rows: [
        { key: "PlantMachinery.Rate40", nature: "PlantMachinery", rate_percent: 40, caption: "Plant and machinery, 40 per cent" }] }) });
      stub.route({ method: "GET", re: /income-tax\/section-32\/appendix-i$/, reply: () => ok({ source: "", blocks: [
        { item: "Part A, III(5)", block: "Computers including computer software", rate_percent: 40, block_key: "Plant and machinery 40%", itr_schedule_row: "PlantMachinery.Rate40" }] }) });
      stub.route({ method: "GET", re: /income-tax\/section-32\?/, reply: () => ok({ financial_year: "2026-27", period_start: "", period_end: "", blocks: [],
        depreciation_paise: 0, additional_depreciation_paise: 0, allowance_paise: 0, short_term_capital_gain_paise: 0, unclassified_assets: [],
        blocks_without_opening_wdv: [], additional_depreciation: { reaches_the_assessee: null, gaps: [], caveats: [], verified: true },
        statutory_gaps: [], is_complete: true }) });
      stub.route({ method: "PUT", re: /income-tax\/section-32\/blocks$/, reply: () => ok({}) });
      await page.goto(`${env.base}/income-tax/section-32/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /Add (a )?block/i }).first().click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("From Appendix I (optional)", { exact: false }).selectOption("0");
      assert.equal(await dialog.getByLabel("Row on the return (optional)", { exact: false }).inputValue(), "PlantMachinery.Rate40");
      await dialog.getByLabel("Opening WDV (₹)", { exact: false }).fill("3,00,000");
      await dialog.getByRole("button", { name: "Save block" }).click();
      await dialog.waitFor({ state: "detached" });
      const sent = JSON.parse(stub.writesTo(/section-32\/blocks$/, "PUT")[0].body);
      assert.deepEqual([sent.block_key, sent.rate_percent, sent.itr_schedule_row, sent.opening_wdv_paise], ["Plant and machinery 40%", 40, "PlantMachinery.Rate40", 3 * L]);
    },
  },
];
