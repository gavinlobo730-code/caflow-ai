/**
 * A ONE PERSON COMPANY HOLDS NO AGM (POST-A-734 point 4). A client's MCA page, Company Master: for a company whose category is OPC,
 * the date the annual filings are counted from is named the member's resolution (s.96(1) excludes an OPC from the AGM; s.122(3)
 * deems the date of the resolution entered in the minutes book to be the date of the meeting), on the card, the button and the
 * form's box, and the date typed reaches the server in the same field as an AGM's. A private company keeps "Last AGM".
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { atClientMca, typeAndLeave } from "./dates.mjs";
import { until } from "../kit.mjs";

export const group = "one-person-company";

const company = (category) => ({ id: "mc-1", company_name: "Solo Ventures (OPC) Pvt Ltd", cin: "U74999MH2020OPC123456", incorp_date: null,
  last_agm_date: null, company_category: category, authorized_capital_paise: 100000000, paid_up_capital_paise: 100000000 });

export const scenarios = [
  {
    id: "one-person-company-names-the-members-resolution-not-an-agm",
    title: "Company Master: an OPC's date is the member's resolution on the card, the button and the box, and is sent as the meeting date",
    async run(env) {
      const { page, stub } = env;
      const sent = [];
      stub.route({ method: "PATCH", re: /mca-workspace\/companies\/mc-1$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok({ id: "mc-1", deadlines_moved: [] }); } });
      await atClientMca(env);
      stub.setTable("mca_companies", [company("OPC")]);
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("Member's resolution (s.122(3); no AGM):").first().waitFor();
      assert.equal(await page.getByText("Last AGM:").count(), 0);
      await page.getByRole("button", { name: "Record the resolution or correct dates", exact: true }).click();
      const box = page.getByLabel("Member's resolution entered in the minutes book and dated on", { exact: true });
      await box.waitFor();
      await typeAndLeave(box, "25/09/2026");
      await page.getByRole("button", { name: "Save dates", exact: true }).click();
      await until(async () => sent.length === 1, "the date to be sent once");
      assert.equal(sent[0].last_agm_date, "2026-09-25");
    },
  },
  {
    id: "one-person-company-a-private-company-keeps-last-agm",
    title: "Company Master: a private company is still asked for its last AGM",
    async run(env) {
      const { page, stub } = env;
      await atClientMca(env);
      stub.setTable("mca_companies", [company("Private Limited")]);
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("Last AGM:").first().waitFor();
      assert.equal(await page.getByText("Member's resolution (s.122(3); no AGM):").count(), 0);
    },
  },
];
