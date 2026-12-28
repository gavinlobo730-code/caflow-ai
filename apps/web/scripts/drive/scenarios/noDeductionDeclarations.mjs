/**
 * A CLIENT'S TDS SCREEN KEEPS THE NO-DEDUCTION DECLARATIONS IT RECEIVES (POST-A-724; POST-A-726 point (1)). TDS > 15G / 15H / 121:
 * the form a year takes is the server's (Form No. 121 from tax year 2026-27), the regime the declarant follows is asked with
 * "Not recorded" as its own answer and sent as nothing when left so, the number's format is said to be the Director General's and
 * not held, and a recorded declaration shows its quarter, the copy's due date and the server's sentence on the exemption limit.
 * Every sentence is the server's (a stub's here); this drive checks that the screen asks, sends what was typed, and shows it.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { until } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "no-deduction-declarations";

const LIST = /tds-workspace\/declarations\?/;
const SAVE = /tds-workspace\/declarations$/;
const CORRECT = /tds-workspace\/declarations\/nd-1$/;

const answer = (rows) => ({ financial_year: "2026-27", forms: ["121"], declarations: rows,
  number_format_note: "The identification number is the one the payer allots under rule 211(3); its format is not held here.",
  reporting_note: "Each declaration received in a quarter is reported, with its number, in that quarter's TDS statement." });

const ROW = { id: "nd-1", vendor_id: null, declarant_name: "Asha Rao", declarant_pan: "ABCDE1234F", form: "121", financial_year: "2026-27",
  received_on: "2026-06-10", manner: "paper", identification_number: "0001", income_nature: null, declared_amount_paise: 30000000,
  estimated_total_income_paise: null, aged_sixty_or_more: null, exemption_regime: null, copy_delivered_on: null, tds_return_id: null,
  note: null, withdrawn_at: null, quarter: "Q1", copy_due_on: "2026-07-07", copy_overdue: true, limit_applies: null,
  limit_sentence: "The Note to s.393(6) excludes a declaration where the income of that kind exceeds the maximum amount not chargeable to tax; record the regime this declarant follows to have the test applied." };

export const scenarios = [
  {
    id: "a-declaration-is-recorded-with-the-regime-left-not-recorded",
    title: "a Form No. 121 is recorded with the regime left Not recorded, sent as nothing, and the list shows its quarter, copy due date and the server's sentence",
    async run(env) {
      const { page, stub } = env;
      let saved = false;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "compute", "write"] } }) });
      stub.route({ method: "GET", re: LIST, reply: () => ok(answer(saved ? [ROW] : [])) });
      stub.route({ method: "POST", re: SAVE, reply: () => { saved = true; return ok(ROW); } });
      await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "15G / 15H / 121", exact: true }).click();
      await page.getByRole("button", { name: "+ Record declaration" }).click();
      const group = page.getByRole("group", { name: "Record a declaration" });
      await group.waitFor();
      assert.equal(await group.getByLabel("Form", { exact: true }).inputValue(), "121", "the year's own form is offered");
      assert.equal(await group.getByLabel("Regime the declarant follows").inputValue(), "", "the regime starts as Not recorded");
      assert.ok((await group.innerText()).includes("format is not held here"), "the number's format is said to be not held");
      await group.getByLabel("Declarant", { exact: true }).fill("Asha Rao");
      await group.getByLabel("Declarant's PAN").fill("ABCDE1234F");
      await typeAndLeave(page.locator("#ndd-received"), "10/06/2026");
      await group.getByLabel("Identification number").fill("0001");
      await group.getByLabel("Income this declaration is for", { exact: true }).fill("3,00,000");
      await group.getByRole("button", { name: "Save declaration" }).click();
      await until(async () => stub.writesTo(SAVE, "POST").length === 1, "the save request");
      const body = JSON.parse(stub.writesTo(SAVE, "POST")[0].body);
      assert.equal(body.form, "121");
      assert.equal(body.exemption_regime, null, "Not recorded goes as nothing");
      assert.equal(body.declared_amount_paise, 30000000, "the grouped amount is read as rupees");
      assert.equal(body.received_on, "2026-06-10");
      const row = page.getByRole("row", { name: /Asha Rao/ });
      await row.waitFor();
      const text = (await row.innerText()).replace(/\s+/g, " ");
      assert.match(text, /Q1 statement/);
      assert.match(text, /07 Jul 2026 \(passed\)/);
      assert.ok(text.includes("record the regime this declarant follows"), text);
    },
  },
  {
    id: "a-declaration-is-corrected-in-place",
    title: "Correct opens the form filled from the row, and saving sends a PUT for that declaration with the regime chosen and the rest as it stood",
    async run(env) {
      const { page, stub } = env;
      let regime = null;
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { tds: ["read", "compute", "write"] } }) });
      stub.route({ method: "GET", re: LIST, reply: () => ok(answer([{ ...ROW, exemption_regime: regime }])) });
      stub.route({ method: "PUT", re: CORRECT, reply: (_req, raw) => { regime = JSON.parse(raw).exemption_regime; return ok({ ...ROW, exemption_regime: regime }); } });
      await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "15G / 15H / 121", exact: true }).click();
      const row = page.getByRole("row", { name: /Asha Rao/ });
      await row.waitFor();
      await row.getByRole("button", { name: "Correct", exact: true }).click();
      const group = page.getByRole("group", { name: "Correct a declaration" });
      await group.waitFor();
      assert.equal(await group.getByLabel("Declarant", { exact: true }).inputValue(), "Asha Rao");
      assert.equal(await group.getByLabel("Identification number").inputValue(), "0001");
      assert.equal(await group.getByLabel("Income this declaration is for", { exact: true }).inputValue(), "300000.00");
      await group.getByLabel("Regime the declarant follows").selectOption("new");
      await group.getByRole("button", { name: "Save correction" }).click();
      await until(async () => stub.writesTo(CORRECT, "PUT").length === 1, "the correction request");
      const body = JSON.parse(stub.writesTo(CORRECT, "PUT")[0].body);
      assert.equal(body.exemption_regime, "new");
      assert.equal(body.declared_amount_paise, 30000000, "the amount stands as recorded");
      assert.equal(body.identification_number, "0001");
      assert.equal(body.received_on, "2026-06-10");
      assert.equal(stub.writesTo(SAVE, "POST").length, 0, "a correction records no new declaration");
      await until(async () => (await page.getByRole("group", { name: "Correct a declaration" }).count()) === 0, "the form closing");
    },
  },
];
