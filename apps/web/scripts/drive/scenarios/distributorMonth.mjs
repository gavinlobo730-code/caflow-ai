/**
 * AN INPUT SERVICE DISTRIBUTOR'S MONTH (POST-B-102), driven in a browser against a stubbed server. GST > Registrations.
 *
 *   1. a service nobody has answered for waits; "Everyone" answers it once for two clicks, "Only some" sends the offices ticked, and the month is read again;
 *   2. an office's turnover is saved in paise with the four quarters already recorded for that year, and an amount that cannot be read is refused before anything is sent;
 *   3. a service of an earlier month goes out only when it is ticked, on the day in the box, one request for two clicks;
 *   4. reverse-charge credit is passed over on a document of its own, and a bill the distributor cannot share is named with why;
 *   5. the return is keyed from its tables, recorded as filed with its number and day, and what is late for an office already filed is said;
 *   6. credit that went to the wrong office is shown first and then put right in a later month;
 *   7. a person who may only read sees the month and none of the ways to change it;
 *   8. a registration shows what it received and when its GSTR-3B takes it, and a document from a distributor kept elsewhere is typed with its heads;
 *   9. a supplier's bill may name the distributor, and a sale may not.
 */
import assert from "node:assert/strict";
import {
  BENGALURU, HEAD_OFFICE, HELD, ISD, KA, MH, MONTH, NO_RETURN, PAPER, TO_PASS, atTheMonth, heads, line, month, office, registrationsOf, share,
} from "../distributor.mjs";
import { CLIENT_ID } from "../fixtures.mjs";
import { openBillDrawer, openInvoiceDrawer } from "../flows.mjs";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "distributor-month";

const SHARED = [share(HEAD_OFFICE, heads(0, 4_050_00, 4_050_00)), share(BENGALURU, heads(2_700_00))];
const sent = (stub, re, n = 0) => JSON.parse(stub.writesTo(re, "POST")[n].body);

export const scenarios = [
  {
    id: "who-used-a-service-is-asked-once-and-nothing-is-shared-on-a-guess",
    title: "a service nobody answered for waits; everyone, or only some offices, answers it, once for two clicks",
    async run(env) {
      const { stub } = env;
      const waits = (more) => line("b-1", "AC/77", { state: "waiting", used_by: null, why: "Say who used this service.", ...more });
      const { panel, reads } = await atTheMonth(env, (p, n) => month(p, { lines: [n === 1 ? waits() : line("b-1", "AC/77", { used_by: n === 2 ? [] : [KA], shares: n === 2 ? SHARED : [share(BENGALURU, heads(10_800_00))] })] }));
      assert.deepEqual(reads, ["092026"], "the month that has just ended opens, not the one running");
      await panel.getByText("Say who used this service.").waitFor();
      await panel.getByText("Nothing is ready yet: 1 service waits for an answer above.").waitFor();
      stub.route({ method: "POST", re: /\/api\/isd\/used-by$/, reply: () => ok({ source_id: "b-1" }), delay: 150 });
      await sameTickDouble(panel.getByRole("button", { name: "Everyone used AC/77" }));
      await panel.getByText("AC/77: used by everyone.").waitFor();
      await expectWrites(stub, /\/api\/isd\/used-by$/, 1, "who used it", "POST");
      assert.deepEqual(sent(stub, /used-by$/), { client_id: CLIENT_ID, gstin: ISD, source_kind: "bill", source_id: "b-1", to_all: true, recipients: [] });
      await panel.getByText("Karnataka: Integrated ₹2,700.00").waitFor();
      await panel.getByText("On turnover in 2025-26").waitFor();
      await panel.getByRole("button", { name: "Choose who used AC/77" }).click();
      const ask = panel.getByRole("group", { name: "Who used AC/77" });
      assert.equal(await ask.getByRole("button", { name: "Save" }).isDisabled(), true, "nobody is ticked and it can be saved");
      await ask.getByLabel("Karnataka").check();
      await ask.getByRole("button", { name: "Save" }).click();
      await panel.getByText("AC/77: used by Karnataka.").waitFor();
      assert.deepEqual(sent(stub, /used-by$/, 1).recipients, [KA]);
      assert.equal(sent(stub, /used-by$/, 1).to_all, false);
    },
  },
  {
    id: "an-offices-turnover-is-recorded-with-what-was-already-said",
    title: "turnover is saved in paise with the quarters already recorded, and what cannot be read is refused before it is sent",
    async run(env) {
      const { stub } = env;
      const unsaid = office(MH, "Maharashtra", "27", null);
      const { panel } = await atTheMonth(env, (p) => month(p, { recipients: [unsaid, BENGALURU] }));
      await panel.getByText("Not recorded").waitFor();
      stub.route({ method: "POST", re: /\/api\/isd\/recipient-year$/, reply: () => ok({ recipient: KA }) });
      await panel.getByRole("button", { name: "Change turnover" }).click();
      const form = panel.getByRole("group", { name: "Turnover of Karnataka" });
      assert.equal(await form.getByLabel("Turnover in the State (₹)").inputValue(), "3000000.00");
      assert.equal(await form.getByLabel("July to September (₹)").inputValue(), "1000000.00", "a quarter already recorded is not shown");
      await form.getByLabel("Turnover in the State (₹)").fill("31,5,000");
      await form.getByRole("button", { name: "Save" }).click();
      await form.getByText(/Turnover in the year cannot be read/).waitFor();
      assert.equal(stub.writesTo(/recipient-year$/, "POST").length, 0, "an amount that cannot be read was sent");
      await form.getByLabel("Turnover in the State (₹)").fill("31,50,000");
      await form.getByRole("button", { name: "Save" }).click();
      await panel.getByText("The turnover of Karnataka in 2025-26 is recorded.").waitFor();
      assert.deepEqual(sent(stub, /recipient-year$/), { client_id: CLIENT_ID, recipient: KA, place: null, financial_year: "2025-26", turnover_paise: 31_50_000_00, quarters: [null, 10_00_000_00, null, null],
        operating: true });
      // An office with no GSTIN is known by its State.
      await panel.getByRole("button", { name: "An office with no GSTIN" }).click();
      const added = panel.getByRole("group", { name: "Turnover of this office" });
      await added.getByRole("button", { name: "Save" }).click();
      await added.getByText("Choose the State it is in.").waitFor();
      await added.getByLabel("State", { exact: true }).selectOption("24");
      await added.getByLabel("Its name").fill("Surat office");
      await panel.getByRole("button", { name: "Save" }).click();
      await panel.getByText("The turnover of Surat office in 2025-26 is recorded.").waitFor();
      assert.deepEqual([sent(stub, /recipient-year$/, 1).recipient, sent(stub, /recipient-year$/, 1).place, sent(stub, /recipient-year$/, 1).turnover_paise], ["24", "Surat office", null]);
    },
  },
  {
    id: "the-documents-go-out-once-with-the-earlier-services-that-were-ticked",
    title: "an earlier month's service goes out only when ticked, on the day in the box, one request for two clicks, and a month is taken back",
    async run(env) {
      const { page, stub } = env;
      const old = line("b-0", "AC/51", { earlier: true, dated: "2026-08-20", shares: SHARED });
      const { panel } = await atTheMonth(env, (p, n) => month(p, n === 1
        ? { lines: [line("b-1", "AC/77", { shares: SHARED }), old], to_issue: [{ recipient: KA, name: "Karnataka", kind: "invoice", form_table: "5", eligible: heads(2_700_00), ineligible: heads() }] }
        : { lines: [line("b-1", "AC/77", { state: "distributed", shares: SHARED })], documents: [PAPER] }));
      await panel.getByText("From an earlier month").waitFor();
      await panel.getByText("Invoice to Karnataka: Integrated ₹2,700.00").waitFor();
      await panel.getByLabel("Send it out with September 2026").check();
      await panel.getByText("With 1 from earlier months, ticked above.").waitFor();
      stub.route({ method: "POST", re: /\/api\/isd\/issue$/, reply: () => ok({ documents: [{ document_no: "ISD/26-27/0001" }] }), delay: 150 });
      await sameTickDouble(panel.getByRole("button", { name: "Issue the documents" }));
      await panel.getByText("Issued: ISD/26-27/0001.").waitFor();
      await expectWrites(stub, /\/api\/isd\/issue$/, 1, "the documents", "POST");
      assert.deepEqual(sent(stub, /issue$/), { client_id: CLIENT_ID, gstin: ISD, period: "092026", dated: "2026-09-30", also: ["b-0"] });
      await panel.getByRole("button", { name: "Download ISD/26-27/0001" }).waitFor();
      stub.route({ method: "POST", re: /\/api\/isd\/take-back$/, ...refuse("A later month corrects ISD/26-27/0001. Take that month's documents back first.", 409) });
      await panel.getByRole("button", { name: "Take these back" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take them back" }).click();
      await panel.getByText("A later month corrects ISD/26-27/0001. Take that month's documents back first.").waitFor();
      await panel.getByRole("button", { name: "Download ISD/26-27/0001" }).waitFor();
    },
  },
  {
    id: "reverse-charge-credit-is-passed-over-and-a-bill-it-cannot-share-is-named",
    title: "a reverse-charge service of the State's own registration is passed to the distributor, and a goods bill recorded under it says why it is not shared",
    async run(env) {
      const { stub } = env;
      const { panel } = await atTheMonth(env, (p, n) => month(p, {
        not_shared: [{ id: "g-1", number: "ST/9", dated: "2026-09-02", supplier: "Stationers", why: "It is for goods. A distributor shares the credit of services only." }],
        to_pass: n === 1 ? [TO_PASS] : [],
        lines: n === 1 ? [] : [line("t-1", "ISC/26-27/0001", { kind: "transfer", supplier: "Maharashtra", state: "waiting", used_by: null, why: "Say who used this service." })] }));
      await panel.getByText("ST/9, Stationers: It is for goods. A distributor shares the credit of services only.").waitFor();
      stub.route({ method: "POST", re: /\/api\/isd\/transfers$/, reply: () => ok({ id: "t-1", document_no: "ISC/26-27/0001" }), delay: 150 });
      await sameTickDouble(panel.getByRole("button", { name: "Pass the credit of ADV/4 to the distributor" }));
      await panel.getByText(new RegExp(`ISC/26-27/0001 passes the credit of ADV/4 to the distributor\\. It goes in the GSTR-1 of ${MH}`)).waitFor();
      await expectWrites(stub, /\/api\/isd\/transfers$/, 1, "the credit passed over", "POST");
      assert.deepEqual(sent(stub, /transfers$/), { client_id: CLIENT_ID, gstin: ISD, source_kind: "bill", source_id: "rc-1", dated: "2026-09-30" });
      await panel.getByText("Passed over", { exact: true }).waitFor();
      stub.route({ method: "POST", re: /\/api\/isd\/transfers\/t-1\/take-back\?client_id=/, reply: () => ok({ document_no: "ISC/26-27/0001" }) });
      await panel.getByRole("region", { name: "Credit from reverse charge" }).getByRole("button", { name: "Take back" }).click();
      await panel.getByText("ISC/26-27/0001 is taken back.").waitFor();
    },
  },
  {
    id: "the-return-is-read-from-its-tables-and-recorded-as-filed",
    title: "the tables are opened to be keyed, the filing needs a number and a day, and an office whose return is already filed is named",
    async run(env) {
      const { page, stub } = env;
      const filled = { ...NO_RETURN, table_3: [{ supplier_gstin: "27BBBBB1111B1ZN", supplier: "Audit & Co", number: "AC/77", dated: "2026-09-12", value_paise: 70_800_00, taxable_paise: 60_000_00, ...heads(0, 5_400_00, 5_400_00) }],
        table_4: { total: heads(0, 5_400_00, 5_400_00), eligible: heads(0, 5_400_00, 5_400_00), ineligible: heads() },
        table_5a: [{ recipient: KA, name: "Karnataka", credit_note_no: null, credit_note_date: null, invoice_no: "ISD/26-27/0001", invoice_date: "2026-09-30", ...heads(2_700_00) }],
        distributed: heads(2_700_00, 4_050_00, 4_050_00), notes: ["Table 4 is one figure on the form and is shown head by head here."] };
      const late = "The GSTR-3B of September 2026 is already recorded as filed for Karnataka. Check that it carries this credit of ₹2,700.00: no later return worked out here will add it.";
      const { panel } = await atTheMonth(env, (p, n) => month(p, { documents: [PAPER], return: filled, filed: n === 1 ? null : { filed_on: "2026-10-07", arn: "AA270926000001X" } }));
      await panel.getByRole("button", { name: "Open its tables, to key on the portal" }).click();
      await panel.getByText("Table 3. Received for distribution").waitFor();
      await panel.getByText("Credit to distribute and credit distributed agree: ₹10,800.00.").waitFor();
      await panel.getByText("Table 4 is one figure on the form and is shown head by head here.").waitFor();
      assert.equal(await panel.getByText(/Table 5B|Table 6A|Table 9A/).count(), 0, "a table with nothing in it is drawn");
      await panel.getByRole("button", { name: "Record as filed" }).click();
      await panel.getByText("Enter the acknowledgement number (ARN) the portal gave.").waitFor();
      await panel.getByLabel("ARN", { exact: true }).fill("aa270926000001x");
      await panel.getByRole("button", { name: "Record as filed" }).click();
      await panel.getByText("Enter the day it was filed on the portal.").waitFor();
      await typeAndLeave(panel.getByLabel("Filed on"), "07/10/2026");
      stub.route({ method: "POST", re: /\/api\/isd\/filed$/, reply: () => ok({ month: "September 2026", too_late_for: late, obligation: { closed: false, message: "The deadline stays open: recording it needs permission to write compliance." } }),
        delay: 150 });
      await sameTickDouble(panel.getByRole("button", { name: "Record as filed" }));
      await panel.getByText(late, { exact: false }).waitFor();
      await panel.getByText("The deadline stays open", { exact: false }).waitFor();
      await expectWrites(stub, /\/api\/isd\/filed$/, 1, "the filing", "POST");
      assert.deepEqual(sent(stub, /filed$/), { client_id: CLIENT_ID, gstin: ISD, period: "092026", arn: "AA270926000001X", filed_on: "2026-10-07" });
      await panel.getByText("The GSTR-6 of September 2026 is recorded as filed on 07 Oct 2026, ARN AA270926000001X.").waitFor();
      assert.equal(await panel.getByRole("button", { name: "Take these back" }).count(), 0, "a filed month's documents can be taken back");
      stub.route({ method: "POST", re: /\/api\/isd\/filed\/take-back$/, reply: () => ok({ month: "September 2026" }) });
      await panel.getByRole("button", { name: "It was recorded by mistake" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it off" }).click();
      await panel.getByText("The GSTR-6 of September 2026 is no longer recorded as filed.").waitFor();
    },
  },
  {
    id: "credit-that-went-to-the-wrong-office-is-shown-and-then-put-right-later",
    title: "a filed month's service is put right in a later month: shown first, and what is issued is what was shown",
    async run(env) {
      const { stub } = env;
      const { panel } = await atTheMonth(env, (p) => month(p, { lines: [line("b-1", "AC/77", { state: "distributed", used_by: [KA], shares: [share(BENGALURU, heads(10_800_00))] })], documents: [PAPER],
        filed: { filed_on: "2026-10-07", arn: "AA1" } }));
      await panel.getByRole("button", { name: "It went to the wrong office" }).click();
      const form = panel.getByRole("group", { name: "Put AC/77 right" });
      const answer = { first_distributed_in: "September 2026", take_back: [share(BENGALURU, heads(10_800_00))], give: [share(HEAD_OFFICE, heads(0, 5_400_00, 5_400_00))] };
      stub.route({ method: "POST", re: /\/api\/isd\/put-right$/, reply: (req, body) => ok(JSON.parse(body).dated ? { ...answer, documents: [{ id: "n-1", document_no: "ISDCN/26-27/0001" }, { id: "n-2", document_no: "ISD/26-27/0002" }] } : answer) });
      await form.getByRole("button", { name: "See what changes" }).click();
      await form.getByText("Choose who really used it.").waitFor();
      assert.equal(await form.getByRole("button", { name: "Issue the correction" }).count(), 0, "a correction nobody saw can be issued");
      await form.getByLabel("Maharashtra").check();
      await form.getByRole("button", { name: "See what changes" }).click();
      await form.getByText("Karnataka: Integrated ₹10,800.00").waitFor();
      await form.getByText("Maharashtra: Central ₹5,400.00, State ₹5,400.00").waitFor();
      await sameTickDouble(form.getByRole("button", { name: "Issue the correction" }));
      await panel.getByText("AC/77 is put right in October 2026: ISDCN/26-27/0001, ISD/26-27/0002. Open that month to see them.").waitFor();
      await expectWrites(stub, /\/api\/isd\/put-right$/, 2, "the look and the correction", "POST");
      const [look, keep] = [sent(stub, /put-right$/), sent(stub, /put-right$/, 1)];
      assert.equal(look.dated, null, "looking wrote something");
      assert.deepEqual(keep, { ...look, dated: "2026-10-08" });
      assert.deepEqual([keep.period, keep.source_id, keep.recipients, keep.to_all], ["102026", "b-1", [MH], false]);
    },
  },
  {
    id: "somebody-who-may-only-read-sees-the-month-and-changes-nothing",
    title: "a reader is offered no way to answer, issue, pass or file, and the month's own trouble is said with a way to try again",
    async run(env) {
      const { page, stub } = env;
      stub.signInAs("Reviewer");
      registrationsOf(stub);
      stub.route({ method: "GET", re: MONTH, ...refuse("The books could not be read just now.", 503) });
      await page.goto(env.at("/compliance/gst/?tab=registrations"), { waitUntil: "networkidle" });
      const panel = page.getByRole("region", { name: `GSTR-6 of ${ISD}` });
      await panel.getByRole("button", { name: "Try again" }).waitFor();
      stub.route({ method: "GET", re: MONTH, reply: () => ok(month("092026", { lines: [line("b-1", "AC/77", { state: "waiting", used_by: null, why: "Say who used this service." })], documents: [PAPER] })) });
      await panel.getByRole("button", { name: "Try again" }).click();
      await panel.getByText("Not said yet").waitFor();
      for (const name of [/^Everyone/, /^Choose who/, "Issue the documents", "Take these back", "Record as filed", /turnover/i, "An office with no GSTIN"]) {
        assert.equal(await panel.getByRole("button", { name }).count(), 0, `a reader is offered ${name}`);
      }
      await panel.getByText("Recording the filing needs permission to approve GST returns.").waitFor();
      await panel.getByRole("button", { name: "Download ISD/26-27/0001" }).waitFor();
      assert.equal(stub.writesTo(/\/api\/isd\//, "POST").length, 0);
    },
  },
  {
    id: "a-registration-shows-what-it-received-and-one-from-elsewhere-is-typed",
    title: "credit received says which GSTR-3B takes it, and a document from a distributor kept elsewhere is recorded head by head",
    async run(env) {
      const { page, stub } = env;
      const paper = (id, no, more) => ({ id, document_no: no, document_date: "2026-09-30", kind: "invoice", isd_gstin: ISD, typed: false, taken_in: null, eligible_paise: 2_700_00, ineligible_paise: 0, eligible: heads(2_700_00),
        ineligible: heads(), ...more });
      await atTheMonth(env, (p) => month(p));
      const asked = [];
      stub.route({ method: "GET", re: /\/api\/isd\/received\?client_id=/, reply: (req) => { asked.push(new URL(req.url, "http://stub").searchParams.get("gstin")); return ok({ gstin: KA, documents: asked.length < 3 ? [paper("d-1", "ISD/26-27/0001")]
        : [paper("d-9", "HO/12", { typed: true, taken_in: "September 2026", isd_gstin: "27AAAAA0000A3Z0" }), paper("d-1", "ISD/26-27/0001")] }); } });
      const part = page.getByRole("region", { name: "Credit from a distributor" });
      assert.equal(asked.length, 0, "what was received is read before anybody opens it");
      await part.getByRole("button", { name: "Credit from an Input Service Distributor" }).click();
      await part.getByLabel("Received by").selectOption(KA);
      await part.getByText("Waits for the distributor's GSTR-6").waitFor();
      assert.equal(await part.getByRole("button", { name: /^Take off/ }).count(), 0, "what a distributor kept here sent can be taken off");
      await part.getByRole("button", { name: "Record a document" }).click();
      const form = part.getByRole("group", { name: "A document from a distributor kept elsewhere" });
      await form.getByLabel("Distributor's GSTIN").fill("27aaaaa0000a3z0");
      await form.getByLabel("Its number").fill("HO/12");
      await form.getByRole("button", { name: "Save" }).click();
      await form.getByText("Enter the date on the document.").waitFor();
      await typeAndLeave(form.getByLabel("Date on it"), "28/09/2026");
      await form.getByLabel("Integrated tax (₹)").fill("2,700");
      await form.getByRole("button", { name: "Some of it is marked not eligible" }).click();
      await form.getByLabel("Integrated tax, not eligible (₹)").fill("90.50");
      stub.route({ method: "POST", re: /\/api\/isd\/received$/, reply: () => ok({ document_no: "HO/12" }), delay: 150 });
      await sameTickDouble(form.getByRole("button", { name: "Save" }));
      await part.getByText("HO/12 is recorded. Its credit is in the GSTR-3B of September 2026.").waitFor();
      await expectWrites(stub, /\/api\/isd\/received$/, 1, "the document", "POST");
      assert.deepEqual(sent(stub, /received$/), { client_id: CLIENT_ID, gstin: KA, isd_gstin: "27AAAAA0000A3Z0", kind: "invoice", document_no: "HO/12", document_date: "2026-09-28", period: "092026",
        eligible: { igst: 2_700_00 }, ineligible: { igst: 90_50 } });
      stub.route({ method: "POST", re: /\/api\/isd\/received\/d-9\/take-back\?client_id=/, reply: () => ok({ document_no: "HO/12" }) });
      await part.getByRole("button", { name: "Take off HO/12" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Take it off" }).click();
      await part.getByText("HO/12 is taken off.").waitFor();
    },
  },
  {
    id: "a-ledger-entry-opens-the-month-it-belongs-to",
    title: "the ledger's row for a distribution opens that distributor's own month, and one that cannot be found says so",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /\/api\/isd\/runs\/run-1\?client_id=/, reply: () => ok({ gstin: ISD, period: "082026" }) });
      const { panel, reads } = await atTheMonth(env, (p) => month(p), "?tab=registrations&doc=run-1");
      await until(async () => (await panel.getByLabel("Month").inputValue()) === "082026", "the entry's month");
      assert.equal(reads.at(-1), "082026");
      stub.route({ method: "GET", re: /\/api\/isd\/runs\/run-2\?client_id=/, ...refuse("Document not found.", 404) });
      await page.goto(env.at("/compliance/gst/?tab=registrations&doc=run-2"), { waitUntil: "networkidle" });
      await page.getByText("The month this entry belongs to could not be found. Choose it on the registration's panel below.").waitFor();
    },
  },
  {
    id: "a-suppliers-bill-may-name-the-distributor-and-a-sale-may-not",
    title: "the bill's registration box offers the distributor by name, and the invoice's does not",
    async run(env) {
      const { page, stub } = env;
      const named = HELD.map((r) => (r.gstin === ISD ? { ...r, label: `${ISD} · Head office ISD · Input Service Distributor` } : r));
      stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok(named) });
      await (await openBillDrawer(env)).getByRole("button", { name: "Edit", exact: true }).first().click();
      const bill = page.locator("#pb-registration");
      await bill.waitFor();
      assert.match(await bill.innerText(), /Input Service Distributor/);
      await (await openInvoiceDrawer(env, "draft")).getByRole("button", { name: "Edit", exact: true }).first().click();
      const sale = page.locator("#inv-registration");
      await sale.waitFor();
      assert.doesNotMatch(await sale.innerText(), /Input Service Distributor/, "a sale can be made under a distributor");
    },
  },
];
