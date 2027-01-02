/**
 * WHAT THE AI PREPARED IS CHECKED, CHANGED AND SAVED BY A PERSON (POST-B-087), driven against a stand-in server.
 */
import assert from "node:assert/strict";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, pick, sameTickDouble, until } from "../kit.mjs";
import { CUSTOMER, ITEM } from "../fixtures.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "ai-draft";

const LINE = { what: "March retainer", service_catalogue_id: ITEM.id, item_name: ITEM.name, quantity: "1", amount_paise: 5000000, for_one: true, includes_gst: false, gst_percent_said: null, description: "March retainer", hsn_sac: "998313",
  gst_rate_bps: 1800, rate_paise: 5000000, taxable_paise: 5000000, tax_paise: 900000 };
const invoice = (over = {}) => ({
  kind: "invoice", customer_id: CUSTOMER.id, customer_name: CUSTOMER.name, customers: [CUSTOMER], invoice_no: "INV-7", invoice_date: "2026-10-08", due_date: null, lines: [LINE],
  totals: { taxable_paise: 5000000, cgst_paise: 450000, sgst_paise: 450000, igst_paise: 0, total_paise: 5900000, inter_state: false, why: null }, notes: [], said: [], open: [],
  save: { client_id: "c", customer_id: CUSTOMER.id, invoice_no: "INV-7" }, ...over });

const CREATE = /\/api\/sales-invoices\/$/;
const FIGURES = /\/api\/assistant\/draft-figures$/;

async function ask({ page, at, stub }, question, draft) {
  stub.route({ method: "GET", re: /\/api\/copilot\/conversations(\?|$)/, reply: () => ok({ conversations: [] }) });
  stub.route({ method: "GET", re: /\/api\/customers\/\?/, reply: () => ok([CUSTOMER, { ...CUSTOMER, id: "cu2", name: "Metro Steel" }]) });
  stub.route({ method: "POST", re: /\/api\/assistant$/, reply: () => ok({ answer: "Here is what was read.", conversation_id: "conv-1", facts: [], withheld: false, law: null, draft }) });
  await page.goto(at("/ai-insights/"), { waitUntil: "networkidle" });
  await page.getByLabel("Your question about this client").fill(question);
  await page.getByRole("button", { name: /send/i }).click();
  await page.getByText("Here is what was read.").waitFor({ timeout: 15000 });
}

export const scenarios = [
  {
    id: "an-invoice-is-changed-worked-out-again-and-saved-once",
    title: "A changed amount is worked out by the server, two clicks save one draft with the figures the server gave, and the card then says it is a draft and not issued",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: FIGURES, reply: () => ok(invoice({ lines: [{ ...LINE, amount_paise: 12500000, rate_paise: 12500000, taxable_paise: 12500000, tax_paise: 2250000 }], save: { client_id: "c", invoice_no: "INV-7", asked: "again" },
        totals: { taxable_paise: 12500000, cgst_paise: 1125000, sgst_paise: 1125000, igst_paise: 0, total_paise: 14750000, inter_state: false, why: null } })) });
      stub.route({ method: "POST", re: CREATE, reply: () => ok({ id: "inv-new", invoice_no: "INV-7", status: "draft" }) });
      await ask(env, "invoice Beta Stores 50,000 for March retainer plus GST", invoice());
      const card = page.locator("[data-draft-card=invoice]");
      await card.getByText("₹59,000.00").waitFor();
      await expectWrites(stub, CREATE, 0, "before Save is pressed", "POST");
      await card.getByLabel("Amount in rupees").fill("1,25,000");
      await card.getByText("₹1,47,500.00").waitFor();
      const asked = JSON.parse(stub.writesTo(FIGURES, "POST").at(-1).body);
      assert.equal(asked.lines[0].amount_paise, 12500000);
      assert.equal(asked.lines[0].service_catalogue_id, ITEM.id);
      const save = card.getByRole("button", { name: "Save as a draft" });
      await until(() => save.isEnabled(), "Save is offered once the figures are in");
      await sameTickDouble(save);
      await page.getByText("Invoice INV-7 is saved as a draft.", { exact: false }).waitFor();
      await expectWrites(stub, CREATE, 1, "two clicks on Save", "POST");
      assert.equal(JSON.parse(stub.writesTo(CREATE, "POST")[0].body).asked, "again", "the body is the server's own, from its last answer");
      assert.ok(await page.getByRole("link", { name: "Open the draft" }).isVisible());
    },
  },
  {
    id: "what-is-open-is-said-and-nothing-can-be-saved-until-it-is-settled",
    title: "With no customer settled the card says so and holds Save; an unreadable amount or day is said and asks the server nothing",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: FIGURES, reply: () => ok(invoice()) });
      await ask(env, "invoice Metro 50,000", invoice({ customer_id: null, customer_name: null, save: null, lines: [{ ...LINE, includes_gst: null, rate_paise: null, taxable_paise: null, tax_paise: null }],
        open: ["Choose the customer.", "Line 1: say whether ₹50,000.00 is before GST or has GST in it."] }));
      const card = page.locator("[data-draft-card=invoice]");
      const save = card.getByRole("button", { name: "Save as a draft" });
      await card.getByText("Choose the customer.").waitFor();
      await card.getByText("say whether ₹50,000.00 is before GST or has GST in it.", { exact: false }).waitFor();
      assert.equal(await card.getByLabel("The amount is").inputValue(), "", "neither reading of the amount is picked");
      await card.getByLabel("The amount is").selectOption("with");
      assert.ok(await save.isDisabled());
      await pick(page, card.getByLabel("Customer"), "Metro Steel");
      await until(() => save.isEnabled(), "Save is offered once the customer is chosen");
      assert.equal(JSON.parse(stub.writesTo(FIGURES, "POST").at(-1).body).customer_id, "cu2");
      assert.equal(JSON.parse(stub.writesTo(FIGURES, "POST").at(-1).body).lines[0].includes_gst, true);
      const before = stub.writesTo(FIGURES, "POST").length;
      await card.getByLabel("Amount in rupees").fill("12,5000");
      await card.getByText(/Line 1: Type the amount in rupees/).waitFor();
      await card.getByLabel("Amount in rupees").fill("50,000");
      await typeAndLeave(card.locator("#draft-invoice-date"), "31/02/2026");
      await until(() => save.isDisabled(), "Save is held while the day cannot be read");
      assert.ok(stub.writesTo(FIGURES, "POST").length <= before + 1, "an unreadable box asked the server");
      await typeAndLeave(card.locator("#draft-invoice-date"), "05/10/2026");
      await until(() => save.isEnabled(), "Save is back once the day is a day");
      assert.equal(JSON.parse(stub.writesTo(FIGURES, "POST").at(-1).body).invoice_date, "2026-10-05");
    },
  },
  {
    id: "a-reminder-goes-one-at-a-time-and-a-refusal-is-said-beside-it",
    title: "Each overdue invoice has its own Send, with the subject and first words that will go; a refused one says why and the other is unaffected",
    async run(env) {
      const { page, stub } = env;
      const row = (id, no) => ({ id, invoice_no: no, due_date: "2026-08-01", days_overdue: 68, outstanding_paise: 11800000, reminder_number: 1, last_reminded_at: null, subject: `Payment reminder: Invoice ${no} from Demo`, opening: `This is a friendly reminder that Invoice ${no} is now past its due date.` });
      stub.route({ method: "POST", re: /\/api\/sales-invoices\/r1\/remind$/, reply: () => ok({ sent: true, to: "b@example.invalid" }) });
      stub.route({ method: "POST", re: /\/api\/sales-invoices\/r2\/remind$/, ...refuse("The practice's mail is switched off.", 422) });
      await ask(env, "remind Beta Stores to pay", { kind: "reminder", customer_name: "Beta Stores", customer_email: "b@example.invalid", from_name: "Demo", notes: [], invoices: [row("r1", "INV-1"), row("r2", "INV-2")] });
      await page.getByText("Subject: Payment reminder: Invoice INV-1 from Demo").waitFor();
      await expectWrites(stub, /\/remind$/, 0, "before Send is pressed", "POST");
      await sameTickDouble(page.getByRole("button", { name: "Send the reminder for INV-1" }));
      await page.getByText("Sent to b@example.invalid.").waitFor();
      await expectWrites(stub, /\/remind$/, 1, "two clicks on one Send", "POST");
      await page.getByRole("button", { name: "Send the reminder for INV-2" }).click();
      await page.getByText("The practice's mail is switched off.").waitFor();
    },
  },
  {
    id: "a-task-is-saved-by-the-tasks-own-route-with-the-words-as-corrected",
    title: "A task's words can be corrected before it is saved, and it is saved once",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /\/api\/tasks$/, reply: () => ok({ id: "t-9" }) });
      await ask(env, "remind me to call the bank on Friday", { kind: "task", assignee: "you", notes: [], save: { client_id: "c", title: "Call the bank", due_date: "2026-10-09", priority: "medium", assigned_to: "u1" } });
      await page.getByText("Due 9 Oct 2026.", { exact: false }).or(page.getByText("Due 09", { exact: false })).first().waitFor();
      await page.getByLabel("What is to be done").fill("Call the bank about the loan");
      await sameTickDouble(page.getByRole("button", { name: "Save the task" }));
      await page.getByText("The task is saved, for you.").waitFor();
      await expectWrites(stub, /\/api\/tasks$/, 1, "two clicks on Save", "POST");
      const body = JSON.parse(stub.writesTo(/\/api\/tasks$/, "POST")[0].body);
      assert.deepEqual([body.title, body.due_date, body.assigned_to], ["Call the bank about the loan", "2026-10-09", "u1"]);
    },
  },
];
