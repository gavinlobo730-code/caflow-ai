/**
 * A QUOTATION, A PROFORMA INVOICE AND A PURCHASE ORDER LEAVE THE PRODUCT BY ONE CLICK (POST-B-204), driven against a stand-in server.
 *
 *   1. a quotation opens from its row, starts with the customer's own address, and two quick presses of Send send it once;
 *   2. the address can be changed, and what the mail service refused is said beside the button with the send in the list;
 *   3. what stops the page or the mail is the server's sentence, and then no box and no Send is offered;
 *   4. what the customer said is recorded once, by the button the server named, and what stops a send is read again after it;
 *   5. an approved order is sent to its supplier from its own panel, and the order itself is not written.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { atTheCycle } from "./goodsNotBilled.mjs";

export const group = "trade-documents";

const QUOTE = { id: "q-1", kind: "quotation", title: "Quotation", document_no: "QT/26-27/001", document_date: "2026-10-01", valid_until: "2026-10-31", status: "draft", customer_id: "c1",
  customer_name: "Bharat Stores", taxable_paise: 9_000_00, total_paise: 10_620_00, is_expired: false };
const SENT = { id: "s-1", document_no: QUOTE.document_no, total_paise: 10_620_00, sent_to: "buy@bharat.test", status: "sent", error_message: null, sent_at: "2026-10-08T05:00:00+00:00",
  created_at: "2026-10-08T05:00:00+00:00", differs_now: false };
const ACCEPTED = { status: "accepted", label: "The customer accepted", says: "An order can be raised from it." };
const READ = (more = {}) => ({ send_to: "buy@bharat.test", cannot_print: null, cannot_send: null, moves: [ACCEPTED], sends: [], ...more });
const SENDS = /sales-cycle\/quotations\/q-1\/sends\?/;
const SEND = /sales-cycle\/quotations\/q-1\/send\?/;
const QUOTE_AT = /sales-cycle\/quotations\/q-1\?/;
const ORDER_SEND = /purchase-cycle\/orders\/po-1\/send\?/;

/** The quotations list with one on it, opened. `state.read` is what the server says of its sends, live. */
async function openTheQuotation(env, state) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /sales-cycle\/vocabulary/, reply: () => ok({ challan_reasons: [], goods_kinds: [], quote_kinds: [] }) });
  stub.route({ method: "GET", re: /sales-cycle\/quotations\?/, reply: () => ok([{ ...QUOTE, status: state.status ?? "draft" }]) });
  stub.route({ method: "GET", re: /sales-cycle\/orders\?/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /sales-cycle\/challans\?/, reply: () => ok([]) });
  stub.route({ method: "GET", re: /\/customers/, reply: () => ok([]) });
  stub.route({ method: "GET", re: SENDS, reply: () => ok(state.read) });
  await page.goto(env.at("/sales/?tab=sales-cycle"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Quotation", exact: true }).click();
  await page.getByRole("region", { name: "Quotation QT/26-27/001" }).waitFor();
}

export const scenarios = [
  {
    id: "a-quotation-is-sent-once-to-the-customer",
    title: "The box starts with the customer's address, two presses in one tick send it once, and the list says who it went to",
    async run(env) {
      const { page, stub } = env;
      const state = { read: READ() };
      stub.route({ method: "POST", re: SEND, reply: () => { state.read = READ({ sends: [SENT] }); return ok({ sent: true, sent_to: "buy@bharat.test", said: null }); } });
      await openTheQuotation(env, state);
      await until(async () => (await page.getByLabel("Send to").inputValue()) === "buy@bharat.test", "the customer's own address in the box");
      await sameTickDouble(page.getByRole("button", { name: "Send as a PDF" }));
      await expectWrites(stub, SEND, 1, "the send");
      assert.deepEqual(JSON.parse(stub.writesTo(SEND, "POST")[0].body), { to_email: "buy@bharat.test" });
      await page.getByText("Sent to buy@bharat.test.").waitFor();
      assert.match(await page.getByRole("list", { name: "Who it was sent to" }).innerText(), /buy@bharat\.test, for ₹10,620\.00\. Sent$/);
    },
  },
  {
    id: "another-address-and-a-mail-that-did-not-go",
    title: "A changed address is the one sent, and a mail that did not go is said and listed as not sent",
    async run(env) {
      const { page, stub } = env;
      const state = { read: READ() };
      stub.route({ method: "POST", re: SEND, reply: () => {
        state.read = READ({ sends: [{ ...SENT, sent_to: "head@bharat.test", status: "failed", sent_at: null }] });
        return ok({ sent: false, sent_to: "head@bharat.test", said: "We couldn't send the email right now." });
      } });
      await openTheQuotation(env, state);
      await page.getByLabel("Send to").fill("head@bharat.test");
      await page.getByRole("button", { name: "Send as a PDF" }).click();
      await page.getByText("We couldn't send the email right now.").waitFor();
      assert.deepEqual(JSON.parse(stub.writesTo(SEND, "POST")[0].body), { to_email: "head@bharat.test" });
      assert.match(await page.getByRole("list", { name: "Who it was sent to" }).innerText(), /head@bharat\.test.*Not sent$/);
      stub.route({ method: "POST", re: SEND, ...refuse("Email address format is invalid.", 422) });
      await page.getByRole("button", { name: "Send as a PDF" }).click();
      await page.getByText("Email address format is invalid.").waitFor();
    },
  },
  {
    id: "what-stops-it-is-said-and-nothing-is-offered",
    title: "An offer whose last day has passed prints and is not sent; a cancelled one does neither",
    async run(env) {
      const { page } = env;
      const state = { read: READ({ cannot_send: "It was valid until 01 Oct 2026, so it offers nothing today. Give it a later last day first.", moves: [] }) };
      await openTheQuotation(env, state);
      await page.getByText("offers nothing today").waitFor();
      assert.equal(await page.getByRole("button", { name: "PDF", exact: true }).count(), 1);
      assert.equal(await page.getByRole("button", { name: "Send as a PDF" }).count(), 0);
      assert.equal(await page.getByLabel("Send to").count(), 0);
      const stopped = "This quotation is cancelled, so it is not given to anybody.";
      state.read = READ({ cannot_print: stopped, cannot_send: stopped, moves: [] });
      await page.reload({ waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Quotation", exact: true }).click();
      await page.getByText(stopped).waitFor();
      assert.equal(await page.getByText(stopped).count(), 1, "the one sentence is said once");
      assert.equal(await page.getByRole("button", { name: "PDF", exact: true }).count(), 0);
    },
  },
  {
    id: "what-the-customer-said-is-recorded-once",
    title: "The button the server named sends its status once, and the panel is read again",
    async run(env) {
      const { page, stub } = env;
      const state = { read: READ() };
      stub.route({ method: "PATCH", re: QUOTE_AT, reply: () => { state.status = "accepted"; state.read = READ({ moves: [] }); return ok({ ...QUOTE, status: "accepted" }); } });
      await openTheQuotation(env, state);
      await sameTickDouble(page.getByRole("button", { name: "The customer accepted" }));
      await expectWrites(stub, QUOTE_AT, 1, "the customer's answer", "PATCH");
      assert.deepEqual(JSON.parse(stub.writesTo(QUOTE_AT, "PATCH")[0].body), { status: "accepted" });
      await until(async () => (await page.getByRole("button", { name: "The customer accepted" }).count()) === 0, "the button to go once it is recorded");
      assert.equal(await page.getByRole("button", { name: "Send as a PDF" }).count(), 1, "a taken-up offer can still be sent again");
    },
  },
  {
    id: "an-order-is-sent-to-its-supplier",
    title: "An approved order goes to the supplier from its own panel, and the order is not written",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: ORDER_SEND, reply: () => ok({ sent: true, sent_to: "sales@gamma.test", said: null }) });
      await atTheCycle(env, { sends: READ({ send_to: "sales@gamma.test", moves: [] }) });
      await page.getByRole("button", { name: "PO/2026-27/0001" }).click();
      await page.getByRole("button", { name: "Send as a PDF" }).click();
      await page.getByText("Sent to sales@gamma.test.").waitFor();
      await expectWrites(stub, ORDER_SEND, 1, "the send");
      await expectWrites(stub, /purchase-cycle\/orders\/po-1\?/, 0, "a change to the order", "PATCH");
    },
  },
];
