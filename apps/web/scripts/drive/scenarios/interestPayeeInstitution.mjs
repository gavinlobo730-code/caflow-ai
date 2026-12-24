/**
 * A SUPPLIER RECORDS WHETHER IT IS AN INSTITUTION INTEREST PAID TO BEARS NO TDS (POST-A-737). Purchases > Vendors, a supplier under
 * section 194A: the form offers the server's list (`payee_institutions` on GET /api/tds/sections), each choice with its clause, and
 * nothing for a section the server gives none for. Choosing one sends its key on the PATCH; a recorded institution left "Not
 * stated" is taken back with the server's word 'none', because a PATCH drops a null.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "interest-payee-institution";

const CHOICES = [
  { key: "none", label: "None of these", clause: null },
  { key: "banking_company", label: "A banking company to which the Banking Regulation Act, 1949 applies", clause: "s.393(4), Table Sl. No. 7(a)(i) of the 2025 Act, with s.402(5)" },
  { key: "cooperative_bank", label: "A co-operative society carrying on the business of banking (including a co-operative land mortgage bank)", clause: "s.393(4), Table Sl. No. 7(a)(i) of the 2025 Act, as amended by s.84(b) of the Finance Act 2026" },
  { key: "lic", label: "The Life Insurance Corporation of India", clause: "s.393(4), Table Sl. No. 7(a)(iii) of the 2025 Act" },
];

const SECTIONS = {
  fy: "2026-27", rates_verified: true, rate_gap: null,
  sections: [
    { section: "194A", label: "Interest other than on securities", vendor_eligible: true, register_eligible: true, threshold_classes: [], payee_institutions: CHOICES },
    { section: "194C", label: "Payments to contractors", vendor_eligible: true, register_eligible: true, threshold_classes: [], payee_institutions: [] },
  ],
};

const VENDOR = (institution) => ({
  id: "v-int-1", client_id: "00000000-0000-4000-8000-0000000000c1", name: "Thrift Co-operative Credit", is_active: true,
  tds_applicable: true, tds_section: "194A", interest_threshold_class: null, interest_payee_institution: institution,
});

async function openEdit(env, institution) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/tds\/sections/, reply: () => ok(SECTIONS) });
  // The tab reads its list over the database client (the purchases screen's own read), so the stand-in's table is set.
  stub.setTable("vendors", [VENDOR(institution)]);
  stub.route({ method: "GET", re: /api\/vendors\/v-int-1$/, reply: () => ok(VENDOR(institution)) });
  stub.route({ method: "PATCH", re: /api\/vendors\/v-int-1$/, reply: (_req, raw) => ok({ ...VENDOR(institution), ...JSON.parse(raw) }) });
  await page.goto(env.at("/purchases/?tab=vendors"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Actions for Thrift Co-operative Credit" }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const picker = page.locator("#interest-payee-institution");
  await until(async () => (await picker.count()) === 1, "the institution picker");
  return picker;
}

export const scenarios = [
  {
    id: "interest-payee-institution-is-offered-and-sent",
    title: "a 194A supplier is offered the server's institutions with their clauses, and the one chosen is sent on the save",
    async run(env) {
      const picker = await openEdit(env, null);
      assert.equal(await picker.inputValue(), "", "nothing said starts as Not stated");
      const options = (await picker.locator("option").allInnerTexts()).map((t) => t.trim());
      assert.deepEqual(options.slice(0, 2), ["Not stated", "None of these"]);
      assert.ok(options.some((t) => t.includes("Life Insurance Corporation") && t.includes("Sl. No. 7(a)(iii)")), options.join(" | "));
      assert.ok(options.some((t) => t.includes("co-operative society") && t.includes("s.84(b) of the Finance Act 2026")), options.join(" | "));
      await picker.selectOption("lic");
      await env.page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(async () => env.stub.writesTo(/api\/vendors\/v-int-1$/, "PATCH").length === 1, "the save");
      const body = JSON.parse(env.stub.writesTo(/api\/vendors\/v-int-1$/, "PATCH")[0].body);
      assert.equal(body.interest_payee_institution, "lic");
    },
  },
  {
    id: "interest-payee-institution-taken-back-says-none",
    title: "a recorded institution left Not stated is taken back with 'none'",
    async run(env) {
      const picker = await openEdit(env, "banking_company");
      assert.equal(await picker.inputValue(), "banking_company");
      await picker.selectOption("");
      await env.page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(async () => env.stub.writesTo(/api\/vendors\/v-int-1$/, "PATCH").length === 1, "the save");
      const body = JSON.parse(env.stub.writesTo(/api\/vendors\/v-int-1$/, "PATCH")[0].body);
      assert.equal(body.interest_payee_institution, "none");
    },
  },
  {
    id: "interest-payee-institution-survives-an-untick-and-a-section-change",
    title: "unticking TDS and changing the section keep a recorded institution: it is the payee's, and nothing takes it back",
    async run(env) {
      const { page } = env;
      const picker = await openEdit(env, "banking_company");
      assert.equal(await picker.inputValue(), "banking_company");
      await page.getByRole("button", { name: "TDS section", exact: true }).click();
      await page.getByRole("option", { name: /194C/ }).first().click();
      await until(async () => (await page.locator("#interest-payee-institution").count()) === 0, "the picker to leave with 194A");
      await page.getByRole("checkbox", { name: /TDS Applicable/i }).uncheck();
      await page.getByRole("button", { name: "Save Changes", exact: true }).click();
      await until(async () => env.stub.writesTo(/api\/vendors\/v-int-1$/, "PATCH").length === 1, "the save");
      const body = JSON.parse(env.stub.writesTo(/api\/vendors\/v-int-1$/, "PATCH")[0].body);
      assert.notEqual(body.interest_payee_institution, "none", "an untick or a section change took the institution back");
    },
  },
];
