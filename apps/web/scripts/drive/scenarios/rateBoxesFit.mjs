/**
 * A LINE'S RATE BOX SHOWS THE WHOLE FIGURE. On a bill the box held four digits, so a rate of 10,000 was drawn as "1000" at every laptop
 * width: the figure saved was right and the one on the screen was ten times smaller. Each line editor is opened, a rate of 12,50,000.50
 * is typed into its first line and 1000.5 as its quantity, and each box must be as wide as what is in it.
 *
 * And the recurring invoice's GST rate offers the line's own rate: its list was typed by hand (0, 5, 12, 18, 28), so a 40% line read 0%.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { RECURRING_INVOICE, openEditRecurringBill, openEditRecurringInvoice, openSalesCycleForm } from "./dates.mjs";

export const group = "rate-boxes-fit";

const RATE = "1250000.50";

const QTY = "1000.5";

/** The width of the text in the box's own font against the room the box leaves for it: its width less the border, the padding, and the
 *  arrows a number input keeps room for unless they are taken off (about 15px in Chromium, whether or not they are drawn). */
async function showsWhole(box, text) {
  await box.fill(text);
  const { needs, has } = await box.evaluate((el) => {
    const c = getComputedStyle(el);
    const probe = document.createElement("span");
    for (const k of ["fontFamily", "fontSize", "fontWeight", "fontFeatureSettings", "fontVariantNumeric", "letterSpacing"]) probe.style[k] = c[k];
    probe.style.cssText += ";position:absolute;visibility:hidden;white-space:pre";
    probe.textContent = el.value;
    document.body.append(probe);
    const needed = probe.getBoundingClientRect().width;
    probe.remove();
    const arrows = el.type === "number" && c.appearance !== "textfield" ? 15 : 0;
    const taken = ["borderLeftWidth", "borderRightWidth", "paddingLeft", "paddingRight"].reduce((n, k) => n + parseFloat(c[k]), arrows);
    return { needs: Math.ceil(needed), has: Math.floor(el.getBoundingClientRect().width - taken) };
  });
  assert.ok(needs <= has, `the box leaves ${has}px for a ${needs}px figure, so ${text} is cut short`);
}

const at = (path) => async (env) => { await env.page.goto(env.at(path), { waitUntil: "networkidle" }); };

const EDITORS = [
  ["invoice", "a sales invoice", at("/sales/invoices/new/edit/"), "Line 1 rate"],
  ["bill", "a purchase bill", at("/purchases/bills/new/edit/"), "Line 1 rate"],
  ["sales-credit-note", "a credit note to a customer", at("/sales/credit-notes/new/edit/"), "Line 1 rate"],
  ["sales-debit-note", "a debit note to a customer", at("/sales/debit-notes/new/edit/"), "Line 1 rate"],
  ["purchase-debit-note", "a debit note to a supplier", at("/purchases/debit-notes/new/edit/"), "Line 1 rate"],
  ["purchase-credit-note", "a credit note from a supplier", at("/purchases/credit-notes/new/edit/"), "Line 1 rate"],
  ["recurring-invoice", "a recurring invoice", openEditRecurringInvoice, "Line 1 rate (₹)"],
  ["recurring-bill", "a standing bill", openEditRecurringBill, "Rate (₹)"],
  ["quotation", "a quotation", openSalesCycleForm("Quotations & Proforma", "QT/2026-27/0001"), "Line 1 rate (₹)"],
];

export const scenarios = [
  ...EDITORS.map(([id, what, open, label]) => ({
    id: `the-rate-on-${id}-shows-every-digit`,
    title: `the rate typed on ${what}'s line is shown whole`,
    async run(env) {
      await open(env);
      const box = env.page.getByLabel(label, { exact: true }).first();
      await box.waitFor({ timeout: 10000 });
      await showsWhole(box, RATE);
      await showsWhole(env.page.getByLabel(label.startsWith("Line 1") ? /^Line 1 (quantity|qty)$/i : "Qty", { exact: true }).first(), QTY);
    },
  })),
  {
    id: "a-recurring-invoice-shows-a-40-per-cent-line-as-40",
    title: "a recurring invoice's 40% line reads 40%, not the first rate in the list",
    async run(env) {
      const forty = { ...RECURRING_INVOICE, lines: [{ ...RECURRING_INVOICE.lines[0], gst_rate_bps: 4000 }] };
      env.stub.route({ method: "GET", re: /api\/recurring-invoices\?/, reply: () => ok([forty]) });
      await openEditRecurringInvoice({ ...env, stub: { ...env.stub, route: (r) => (String(r.re).includes("recurring-invoices\\?") ? undefined : env.stub.route(r)), setTable: (...a) => env.stub.setTable(...a) } });
      const chosen = await env.page.getByLabel("Line 1 GST rate", { exact: true }).evaluate((el) => el.options[el.selectedIndex]?.textContent ?? "");
      assert.equal(chosen, "40%");
    },
  },
];
