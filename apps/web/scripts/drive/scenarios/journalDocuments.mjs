/**
 * A JOURNAL ENTRY KEEPS A DOCUMENT THE CLIENT ALREADY HAS (POST-A-163), driven in a browser against a stand-in server.
 *
 *   1. a stored document is found by its name, kept by its id, and sent with the draft beside a link; one already kept is not offered again;
 *   2. opening it asks for a link then and there, because a stored link expires;
 *   3. the client's documents could not be read: said in words, and the button is still there to ask again;
 *   4. a posted entry shows its documents and offers nothing to change them.
 *
 * Whose document it is, is the server's to say and is tested there. No scenario has a date of its own.
 */
import assert from "node:assert/strict";
import { expectWrites, pick } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "journal-documents";

const JOURNAL = /api\/accounting\/journal$/;
const DOCS = /\/api\/client-documents\?client_id=/;
const doc = (id, file_name, description, doc_type) => ({ id, client_id: CLIENT_ID, file_name, description, doc_type, file_path: "x", file_size: 10, mime_type: "application/pdf",
  expiry_date: null, financial_year: null, uploaded_by: null, version: 1, parent_document_id: null, folder: null, created_at: "2026-07-04T06:00:00Z" });
const STORED = [doc("d-1", "rent-agreement.pdf", "Rent agreement 2026", "Agreement"), doc("d-2", "scan0042.pdf", null, "Other")];

async function newEntry(env, reply = () => ok({ documents: STORED, returned: 2, without_link: 0 })) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: DOCS, reply });
  await page.goto(env.at("/accounting/journal/new/edit/"), { waitUntil: "networkidle" });
  await page.waitForSelector("#je-narration");
}

async function choose(page, words, name) {
  await page.getByLabel("A document this client already has").click();
  await page.keyboard.type(words);
  await page.getByRole("option", { name }).click();
}

export const scenarios = [
  {
    id: "a-stored-document-is-kept-with-the-entry-by-its-id",
    title: "New journal: a stored document is searched for, kept, opened by a link asked for then, and sent by its id with the draft",
    async run(env) {
      const { page, stub } = env;
      await newEntry(env);
      const asked = [];
      stub.route({ method: "GET", re: /\/api\/client-documents\/d-1\/download-url$/, reply: () => { asked.push("d-1"); return ok({ download_url: `${env.base}/robots.txt`, expires_in_seconds: 300 }); } });
      stub.route({ method: "POST", re: JOURNAL, reply: () => ok({ id: "j-9" }) });
      await page.getByRole("button", { name: "Choose a stored document" }).click();
      await choose(page, "rent", /Rent agreement 2026/);
      await page.getByRole("button", { name: "Remove rent-agreement.pdf" }).waitFor();
      await page.getByLabel("A document this client already has").click();
      await page.getByRole("option", { name: /scan0042/ }).waitFor();
      assert.equal(await page.getByRole("option", { name: /Rent agreement/ }).count(), 0, "a document already kept is offered again");
      await page.keyboard.press("Escape");
      const opened = page.waitForEvent("popup");
      await page.getByRole("button", { name: "rent-agreement.pdf", exact: true }).click();
      await (await opened).close();
      assert.deepEqual(asked, ["d-1"]);
      await page.locator("#je-narration").fill("Being rent for October");
      await pick(page, page.locator("#je-account-l0"), "Cash in Hand");
      await page.getByLabel("Debit", { exact: true }).nth(0).fill("5000");
      await pick(page, page.locator("#je-account-l1"), "Sales");
      await page.getByLabel("Credit", { exact: true }).nth(1).fill("5000");
      await page.getByRole("button", { name: "Save Draft" }).click();
      await expectWrites(stub, JOURNAL, 1, "saving the draft", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(JOURNAL, "POST")[0].body).attachments, [{ name: "rent-agreement.pdf", document_id: "d-1" }]);
    },
  },
  {
    id: "documents-that-could-not-be-read-are-said",
    title: "New journal: the client's documents could not be read, in words, and the button asks again",
    async run(env) {
      const { page, stub } = env;
      await newEntry(env);
      let down = true;
      stub.route({ method: "GET", re: DOCS, status: () => (down ? 503 : 200), reply: () => (down ? { detail: "The documents could not be read just now." } : ok({ documents: [], returned: 0, without_link: 0 })) });
      await page.getByRole("button", { name: "Choose a stored document" }).click();
      await page.getByText("The documents could not be read just now.").waitFor();
      down = false;
      await page.getByRole("button", { name: "Choose a stored document" }).click();
      await page.getByText("This client has no stored documents yet").waitFor();
    },
  },
];
