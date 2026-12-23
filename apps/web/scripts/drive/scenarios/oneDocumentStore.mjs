/**
 * ONE DOCUMENT STORE, AND AN AI LIMIT FOR ONE PERSON OR FEATURE (POST-B-303, POST-B-329, POST-B-086), driven in a browser against a stand-in server.
 *
 *   1. the practice's Documents page lists the clients' documents, and a deleted one goes after the person has been told where it can be restored;
 *   2. somebody who may not delete a document is offered no Delete, and somebody who may not add one no Upload;
 *   3. a file the client already has is stored, and the copy already there is named;
 *   4. a limit for one person is sent as that person's, grouped the way amounts are written, and a comma in an odd place sends nothing;
 *   5. the level at which the Partners are told is sent with the allowance, and "80%" is 80.
 *
 * No scenario has a date of its own.
 */
import assert from "node:assert/strict";
import { expectWrites, pick, until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";

export const group = "one-store";

const bodyOf = (req) => (typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body ?? {});
const doc = (n, name, over = {}) => ({ id: `d-${n}`, client_id: CLIENT_ID, file_name: `${name}.pdf`, description: name, doc_type: "Bank Statement", file_size: 2048,
  mime_type: "application/pdf", expiry_date: null, financial_year: "2026-27", uploaded_by: "u1", version: 1, folder: null, created_at: `2026-10-0${n}T05:00:00Z`, ...over });

async function documentsPage(env, rows) {
  const { page, stub } = env;
  stub.setTable("clients", [CLIENT_ROW]);
  stub.route({ method: "GET", re: /\/api\/client-documents\/all/, reply: () => ok({ documents: rows, returned: rows.length, categories: ["Other", "Bank Statement", "Loan papers"] }) });
  await page.goto(`${env.base}/documents/`, { waitUntil: "networkidle" });
  await page.getByText("September statement").first().waitFor();
}

const FIG = { calls: 3, attempts: 3, answered: 3, failed: 0, refused: 0, tokens: 1200, reasoning_tokens: 0, pages: 2 };
const MONTH = { key: "2026-10", label: "October 2026", starts_on: "2026-10-01", ends_before: "2026-11-01" };
const part = (used, limit) => ({ limit, used, remaining: limit === null ? null : limit - used, reached: limit !== null && used >= limit });
const line = (key, label, tokens = null) => ({ key, label, limits: { monthly_tokens: tokens, monthly_pages: null }, tokens: part(1200, tokens), pages: part(2, null), reached: false });
const usage = ({ priya = null, level = null } = {}) => ({ month: MONTH, current_month: MONTH, choices: [{ key: MONTH.key, label: MONTH.label }], not_covered: [], unread: null,
  first_recorded_at: "2026-10-01T00:00:00Z", usage: { totals: FIG, by_feature: [], by_day: [], truncated: false },
  allowance: { limits: { monthly_tokens: null, monthly_pages: null }, updated_at: null, alert_percent: level, people: [line("m-1", "Priya Nair", priya)],
    features: [line("invoice_reader", "Reading invoices")], standing: { tokens: part(1200, null), pages: part(2, null), reached: false, sentence: null, near: null } } });

async function aiPage(env) {
  const { page, stub } = env;
  let answer = usage();
  stub.route({ method: "GET", re: /\/api\/ai-status\/usage/, reply: () => ok(answer) });
  stub.route({ method: "PUT", re: /\/api\/ai-status\/limits/, reply: (_req, body) => { answer = usage({ priya: bodyOf({ body }).monthly_token_limit }); return ok(answer); } });
  stub.route({ method: "PUT", re: /\/api\/ai-status\/budget/, reply: (_req, body) => { answer = usage({ level: bodyOf({ body }).alert_percent }); return ok(answer); } });
  stub.route({ method: "GET", re: /\/api\/ai-status(\?|$)/, reply: () => ok({ providers: [], not_covered: [] }) });
  await page.goto(`${env.base}/settings/ai/`, { waitUntil: "networkidle" });
  await page.getByText("AI use and allowance").first().waitFor();
}

export const scenarios = [
  {
    id: "a-document-deleted-from-the-practices-page-says-where-it-can-be-restored",
    title: "Documents: a Partner deletes one after being told a Partner can restore it from the client's Documents tab, and the row goes",
    async run(env) {
      const { page, stub } = env;
      let rows = [doc(2, "September statement"), doc(1, "Loan sanction letter")];
      stub.route({ method: "DELETE", re: /\/api\/client-documents\/d-2$/, reply: () => { rows = rows.slice(1); return ok({ deleted: true, restorable: true }); } });
      await documentsPage(env, rows);
      await page.getByRole("button", { name: /Delete/ }).first().click();
      const asked = page.getByRole("alertdialog");
      await asked.getByText(/It moves to Deleted documents on the client's Documents tab, where a Partner can restore it\./).waitFor();
      await asked.getByRole("button", { name: "Delete", exact: true }).click();
      await expectWrites(stub, /\/api\/client-documents\/d-2$/, 1, "the delete", "DELETE");
      await until(async () => (await page.getByText("September statement").count()) === 0, "the deleted document to leave the list");
      await page.getByText("Loan sanction letter").first().waitFor();
    },
  },
  {
    id: "somebody-who-may-not-delete-a-document-is-offered-no-delete",
    title: "Documents: an Executive sees the list and no Delete on it, and a Reviewer no Upload either",
    async run(env) {
      const { page, stub } = env;
      stub.signInAs("Executive");
      await documentsPage(env, [doc(2, "September statement"), doc(1, "Loan sanction letter")]);
      await page.getByRole("button", { name: /Download/ }).first().waitFor();
      assert.equal(await page.getByRole("button", { name: /Delete/ }).count(), 0, "a Delete is offered to somebody the server would refuse");
      assert.equal(await page.getByRole("button", { name: "Upload Document" }).count(), 1, "an Executive may add a document");
      stub.signInAs("Reviewer");
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("September statement").first().waitFor();
      assert.equal(await page.getByRole("button", { name: "Upload Document" }).count(), 0, "an Upload is offered to somebody the server would refuse");
    },
  },
  {
    id: "a-file-the-client-already-has-is-stored-and-named",
    title: "Documents: an upload of a file the client already has is kept, and the notice names the copy already there",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: /\/api\/client-documents\/upload/, reply: () => ok({ document: doc(3, "statement (1)"),
        same_file_as: [{ id: "d-2", file_name: "September statement.pdf", description: "September statement", created_at: "2026-10-02T05:00:00Z" }] }) });
      await documentsPage(env, [doc(2, "September statement")]);
      await page.getByRole("button", { name: "Upload Document" }).click();
      const dialog = page.getByRole("dialog", { name: "Upload Document" });
      await pick(page, dialog.getByRole("button", { name: "Client", exact: true }), CLIENT_ROW.client_name);
      assert.deepEqual(await dialog.getByLabel("Document type").locator("option").allTextContents(), ["Other", "Bank Statement", "Loan papers"], "the firm's own types are not offered");
      await dialog.getByLabel("File to upload").setInputFiles({ name: "statement (1).pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n") });
      await dialog.getByRole("button", { name: "Upload", exact: true }).click();
      await expectWrites(stub, /\/api\/client-documents\/upload/, 1, "the upload", "POST");
      await page.getByText("This client already has the same file").first().waitFor();
      await page.getByText(/It is the same as “September statement”, stored on .*2026\. Both are kept\./).first().waitFor();
    },
  },
  {
    id: "a-limit-for-one-person-is-sent-as-that-persons",
    title: "AI status: 5,00,000 tokens for one member is sent as 500000 for that member, and 5,00,00 sends nothing",
    async run(env) {
      const { page, stub } = env;
      await aiPage(env);
      await page.getByText("Limits by person").first().click();
      await page.getByRole("button", { name: "Set the limit for Priya Nair" }).click();
      const item = page.getByRole("listitem").filter({ hasText: "Priya Nair" });
      await item.getByLabel("Monthly token limit").fill("5,00,00");
      await item.getByRole("button", { name: "Save limit" }).click();
      await item.getByText("A limit is a whole number, like 5,000,000. Leave a box empty for no limit.").waitFor();
      await expectWrites(stub, /\/api\/ai-status\/limits/, 0, "a limit that cannot be read", "PUT");
      await item.getByLabel("Monthly token limit").fill("5,00,000");
      await item.getByRole("button", { name: "Save limit" }).click();
      await expectWrites(stub, /\/api\/ai-status\/limits/, 1, "the limit", "PUT");
      const [sent] = stub.writesTo(/\/api\/ai-status\/limits/, "PUT");
      assert.deepEqual(bodyOf(sent), { member_id: "m-1", monthly_token_limit: 500000, monthly_page_limit: null });
      await item.getByText(/1,200 of 5,00,000 tokens/).waitFor();
    },
  },
  {
    id: "the-level-at-which-the-partners-are-told-goes-with-the-allowance",
    title: "AI status: a notice level of 80% is sent as 80 and comes back in its box",
    async run(env) {
      const { page, stub } = env;
      await aiPage(env);
      const box = page.getByLabel("Tell the Partners at (% of a limit)");
      await box.fill("80%");
      await page.getByRole("button", { name: "Save allowance" }).click();
      await expectWrites(stub, /\/api\/ai-status\/budget/, 1, "the allowance", "PUT");
      const [sent] = stub.writesTo(/\/api\/ai-status\/budget/, "PUT");
      assert.deepEqual(bodyOf(sent), { monthly_token_limit: null, monthly_page_limit: null, alert_percent: 80 });
      await page.getByText("Allowance saved.").waitFor();
      assert.equal(await box.inputValue(), "80");
    },
  },
];
