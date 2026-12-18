/**
 * A QUARTER WITH NO TAX DEDUCTED OWES NO STATEMENT (POST-A-673). Deadlines with an open salary TDS statement (24Q) for a quarter:
 * the row offers "No tax deducted" (the server lists the type among those the door takes), the prompt speaks of a quarter, its
 * statement starts as "No tax was deducted in this quarter.", and confirming sends that reason to the not-required door, whose
 * answer the row then shows. The books check and the reading it quotes are the server's; the screen decides nothing.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "no-tax-quarter";

const ROW = {
  id: "ob-24q", client_id: CLIENT_ID, compliance_type: "TDS", obligation_type: "TDS24Q", status: "Not Started",
  period_start: "2025-10-01", period_end: "2025-12-31", due_date: "2026-01-31", filed_date: null, acknowledgement_no: null,
  notes: null, period_label: "TDS 24Q Q3 FY 2025-26",
};

export const scenarios = [
  {
    id: "no-tax-quarter-prompt-speaks-of-a-quarter-and-sends-the-reason",
    title: "the 24Q row offers No tax deducted, the prompt speaks of a quarter, and the reason is sent to the door",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { compliance: ["read", "write", "approve"] } }) });
      stub.route({ method: "GET", re: /compliance\/reopenable-types$/, reply: () => ok({
        obligation_types: [], max_reason_chars: 500,
        not_requirable_types: ["ADVANCE_TAX", "TDS24Q", "TDS26Q", "TDS27Q", "TDS_NON_SALARY_DEPOSIT", "TDS_SALARY_DEPOSIT"] }) });
      stub.route({ method: "GET", re: /compliance\/obligations(\?|$)/, reply: () => ok({ obligations: [ROW], total: 1 }) });
      stub.route({ method: "POST", re: /compliance\/obligations\/ob-24q\/not-required$/, reply: (_req, raw) => {
        sent.push(JSON.parse(raw));
        return ok({ ...ROW, status: "Not Required" });
      } });
      await page.goto(`${env.base}/deadlines/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "No tax deducted", exact: true }).first().click();
      const dialog = page.getByRole("dialog");
      await dialog.getByText("Confirm that no tax was deducted this quarter", { exact: true }).waitFor();
      assert.match((await dialog.innerText()).replace(/\s+/g, " "), /refuses one in which they hold tax/);
      assert.equal(await dialog.locator("#obligation-required-reason").inputValue(), "No tax was deducted in this quarter.");
      await dialog.getByRole("button", { name: "Confirm: no tax was deducted", exact: true }).click();
      await until(async () => sent.length === 1, "the reason to reach the door");
      assert.equal(sent[0].reason, "No tax was deducted in this quarter.");
    },
  },
];
