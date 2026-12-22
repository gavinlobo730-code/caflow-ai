/**
 * A COMPENSATION CESS ON A DOCUMENT DATED AFTER THE RATE WENT NIL IS QUESTIONED, IN THE SERVER'S WORDS, AND NOTHING IS BLOCKED (POST-A-764).
 *
 *   1. the invoice editor asks only while a line carries a cess, sending the invoice's own date and that line's HSN, and shows the server's sentence;
 *   2. with no cess on any line nothing is asked;
 *   3. a saved invoice shows the sentence its own answer carries, in the drawer.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { invoiceDetail, invoiceRow } from "../fixtures.mjs";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "cess-in-force";

const SAID = "Every compensation cess rate is Nil from 1 February 2026, so no cess is charged on this sale unless it was made before that day.";

async function editorWith(env, cessRateBps) {
  const { page, stub } = env;
  const detail = invoiceDetail("draft", "inv-9");
  const lines = detail.lines.map((l) => ({ ...l, hsn_sac: "87032391", cess_rate_bps: cessRateBps }));
  stub.route({ method: "GET", re: /sales-invoices\/inv-9$/, reply: () => ok({ ...detail, invoice_date: "2026-08-10", lines }) });
  const asked = [];
  stub.route({ method: "GET", re: /hsn\/cess-in-force\?/, reply: (_req, _body, url) => { asked.push(url); return ok({ notice: SAID }); } });
  await page.goto(env.at("/sales/invoices/inv-9/edit/"), { waitUntil: "networkidle" });
  await page.getByText("Line items").first().waitFor();
  return asked;
}

export const scenarios = [
  {
    id: "a-cess-on-a-line-is-questioned-with-its-date-and-code",
    title: "an invoice line with a cess shows the server's sentence, asked with the invoice's date and that line's HSN",
    async run(env) {
      const asked = await editorWith(env, 1500);
      const notice = env.page.locator("[data-cess-notice]");
      await until(async () => (await notice.count()) === 1, "the notice");
      assert.ok((await notice.innerText()).includes(SAID));
      const url = decodeURIComponent(String(asked[0]));
      assert.match(url, /on=2026-08-10/); assert.match(url, /side=sale/); assert.match(url, /hsn=87032391/);
    },
  },
  {
    id: "no-cess-asks-nothing",
    title: "an invoice with no cess on any line asks nothing and shows nothing",
    async run(env) {
      const asked = await editorWith(env, 0);
      await env.page.waitForTimeout(900);
      assert.equal(asked.length, 0);
      assert.equal(await env.page.locator("[data-cess-notice]").count(), 0);
    },
  },
  {
    id: "a-saved-invoice-carries-the-sentence",
    title: "a saved invoice with such a cess shows the sentence in its drawer",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("client_sales_invoices", [invoiceRow("issued", "inv-8")]);
      stub.route({ method: "GET", re: /sales-invoices\/inv-8$/, reply: () => ok({ ...invoiceDetail("issued", "inv-8"), cess_notice: SAID }) });
      await page.goto(env.at("/sales/"), { waitUntil: "networkidle" });
      await page.locator("tr[data-row-clickable]").first().click();
      const drawer = page.getByRole("dialog");
      await until(async () => (await drawer.locator("[data-cess-notice]").count()) === 1, "the saved invoice's sentence");
      assert.ok((await drawer.locator("[data-cess-notice]").innerText()).includes(SAID));
    },
  },
];
