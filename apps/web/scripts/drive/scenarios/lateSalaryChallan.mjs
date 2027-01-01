/**
 * A SALARY PAID LATE IS DEPOSITED ON A CHALLAN OF THE QUARTER IT WAS PAID IN (POST-A-745). TDS > Challans > Add Challan 281 with a
 * salary section chosen: the wage-month list offers the challan's own quarter's three months and, after them, the three months
 * before, each said to be a month whose salary was paid in this quarter. Choosing March 2026 on a Q1 challan of FY 2026-27 sends that
 * month. Which months the server accepts is the server's (`month_problem`); this only offers no month it would refuse.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { pick, until } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";
import { atTheTdsScreen } from "../flows.mjs";

export const group = "late-salary-challan";

export const scenarios = [
  {
    id: "late-salary-challan-offers-the-quarter-before-and-sends-the-month",
    title: "TDS > Challans > Add Challan 281: a salary challan offers the three months before its quarter, and March paid in April is sent",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "GET", re: /api\/tds\/sections/, reply: () => ok({
        sections: [{ section: "194C", label: "Payments to contractors", vendor_eligible: true }],
        challan_sections: [{ section: "194C", label: "Payments to contractors", salary: false }, { section: "192", label: "Salary", salary: true }] }) });
      stub.route({ method: "POST", re: /tds-workspace\/challans$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok({ id: "ch-9" }); } });
      await atTheTdsScreen(env);
      await page.getByRole("button", { name: "Challans", exact: true }).click();
      await page.getByRole("button", { name: "Add Challan" }).first().click();
      const form = page.locator("div.fixed").filter({ has: page.getByRole("heading", { name: "Add Challan 281" }) });
      await form.waitFor();
      await form.getByLabel("Period").selectOption("Q1");
      await pick(page, form.locator('button[aria-label="Section"]'), "192");
      const month = form.locator("#tds-challan-wage-month");
      await month.waitFor();
      const offered = (await month.locator("option").allInnerTexts()).map((t) => t.trim());
      assert.equal(offered[0], "Not stated");
      assert.equal(offered.length, 7, `seven choices: not stated, the quarter's three and the three before (${offered.join(" | ")})`);
      assert.ok(offered.slice(4).every((t) => t.endsWith("(salary paid in this quarter)")), offered.join(" | "));
      assert.match(offered[6], /^Mar \d{4} \(salary paid in this quarter\)$/);
      const hint = (await form.innerText()).replace(/\s+/g, " ");
      assert.match(hint, /A month of the quarter before is offered for a salary paid late/);
      const march = await month.locator("option").nth(6).getAttribute("value");
      assert.match(march, /^\d{4}-03$/);
      await month.selectOption(march);
      await form.getByLabel("Minor head").selectOption("200");   // asked, and printed on the challan (POST-A-998)
      await form.getByPlaceholder("7-digit BSR code").fill("0510001");
      await form.getByPlaceholder("00001").fill("00045");
      await form.locator("label:has-text('Amount (₹)') + input").fill("25000");
      await typeAndLeave(form.locator("#tds-challan-date"), "07/04/2026");
      await form.getByRole("button", { name: "Add", exact: true }).click();
      await until(async () => sent.length === 1, "the challan to be sent once");
      assert.equal(sent[0].deduction_month, march);
      assert.equal(sent[0].quarter, "Q1");
    },
  },
];
