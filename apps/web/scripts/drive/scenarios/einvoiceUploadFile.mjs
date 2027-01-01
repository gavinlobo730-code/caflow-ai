/**
 * The e-invoice portal's upload file (POST-B-115), pressed: ticking documents of ONE client, making the file, saving it exactly as the server gave it,
 * and being told by name what was left out and why. A source guard cannot see that the request names each document by its own kind and id, that the
 * file on disk is the server's text, or that ticking another document takes the old answer away.
 */
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { pick } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "einvoice-upload";

const WINDOW = { status: "within_window", days: 30, deadline: "2027-02-04", days_left: 15, applies: true };
const row = (over) => ({ invoice_id: null, client_id: CLIENT_ID, client_name: "Acme Traders", invoice_no: "INV-1", invoice_date: "2027-01-05", customer_name: "Sample Buyer",
  total_paise: 118000, treatment: "taxable", irn_state: "none", why_in_scope: "", turnover_unknown: false, owes_an_irn: true, window: WINDOW, ...over });
const ROWS = [
  row({ invoice_id: "inv-1" }),
  row({ document_kind: "credit_note", note_id: "cn-1", invoice_no: "CN-1", against_invoice_no: "INV-1" }),
  row({ document_kind: "self_invoice", rcm_document_id: "si-1", invoice_no: "SI-1", customer_name: null, supplier_name: "Haulier", irp_supply_type: "RCMDOM" }),
];
const CONTENT = '[{"Version":"1.1","DocDtls":{"Typ":"INV","No":"INV-1"}}]';
const NOT_PROVEN = "It has not been loaded on the portal yet, so load a small one first.";

export const scenarios = [{
  id: "ticked-documents-become-the-portals-file-and-what-was-left-out-is-named",
  title: "ticking a client's documents and making the file names each by its kind, saves the server's text as it came, and says what was left out",
  async run(env) {
    const { page, stub, base } = env;
    const sent = [];
    const list = (scope) => ok({ scope, invoices: ROWS, counts: { within_window: 3 }, caveats: [], clients_not_assessed: [], listed_since: "2025-04-01", as_of: "2027-01-20" });
    stub.route({ method: "GET", re: /einvoice\/missing-irn/, reply: (req) => list(/client_id=/.test(req.url ?? "") ? "client" : "firm") });
    stub.route({ method: "GET", re: /einvoice\/records/, reply: () => ok({ records: [], returned: 0, has_more: false, limit: 100, max_limit: 500 }) });
    stub.route({ method: "POST", re: /einvoice\/upload-file/, delay: 600, reply: (_req, body) => {
      sent.push(typeof body === "string" ? JSON.parse(body) : body);
      return ok({ ready: 1, left_out: 1, not_proven: NOT_PROVEN,
        documents: [
          { kind: "invoice", id: "inv-1", number: "INV-1", date: "2027-01-05", party: "Sample Buyer", ready: true, problems: [] },
          { kind: "self_invoice", id: "si-1", number: "SI-1", date: "2027-01-05", party: "Haulier", ready: false, problems: ["The supplier's pincode is not recorded."] },
        ],
        files: [{ name: "einvoice-upload-27AAPFU0939F1ZV-20270120.json", gstin: "27AAPFU0939F1ZV", documents: 1, content: CONTENT }] });
    } });

    await page.goto(`${base}/einvoice/`, { waitUntil: "networkidle" });
    await page.getByRole("link", { name: "INV-1", exact: true }).first().waitFor();
    assert.equal(await page.getByRole("button", { name: "Make the upload file" }).count(), 0, "the firm-wide list offers a file");
    assert.equal(await page.locator('input[type="checkbox"]').count(), 0, "the firm-wide list offers ticks");

    await pick(page, page.locator('button[aria-label="Client"]'), "Acme Traders");
    const make = page.getByRole("button", { name: "Make the upload file" });
    await make.waitFor();
    assert.equal(await make.isDisabled(), true, "a file of no documents can be asked for");
    await page.getByLabel("Put INV-1 in the upload file").check();
    await page.getByLabel("Put SI-1 in the upload file").check();
    await page.getByText("2 documents ticked").waitFor();
    await make.click();
    await page.getByText("1 document was left out").waitFor();
    assert.deepEqual(sent, [{ client_id: CLIENT_ID, documents: [{ kind: "invoice", id: "inv-1" }, { kind: "self_invoice", id: "si-1" }] }]);
    await page.getByText("The supplier's pincode is not recorded.").waitFor();
    await page.getByText(NOT_PROVEN).waitFor();

    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download" }).click()]);
    assert.equal(download.suggestedFilename(), "einvoice-upload-27AAPFU0939F1ZV-20270120.json");
    assert.equal(await fs.readFile(await download.path(), "utf8"), CONTENT, "the file saved is not the server's");

    await page.getByLabel("Tick every document for the upload file").check();
    await page.getByText("3 documents ticked").waitFor();
    assert.equal(await page.getByRole("button", { name: "Download" }).count(), 0, "an answer about two documents is still shown for three");
    await make.click();
    await page.getByRole("button", { name: "Download" }).waitFor();
    assert.deepEqual(sent[1].documents, [{ kind: "invoice", id: "inv-1" }, { kind: "credit_note", id: "cn-1" }, { kind: "self_invoice", id: "si-1" }]);

    // The ticks move while the file is being made: the answer is about the ones before, so it is never shown beside the new ones.
    await make.click();
    await page.getByRole("button", { name: "Making the file…" }).waitFor();
    await page.getByLabel("Put SI-1 in the upload file").uncheck();
    await page.getByText("2 documents ticked").waitFor();
    await make.waitFor();
    assert.equal(sent.length, 3);
    assert.equal(await page.getByRole("button", { name: "Download" }).count(), 0, "an answer about three documents is shown beside two");
  },
}];
