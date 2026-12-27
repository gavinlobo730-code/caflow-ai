/**
 * THE PAPER BEHIND A RECORD IS KEPT WITH IT (POST-A-736), and a task template carries its steps (POST-A-199), pressed against a stand-in server.
 *
 *   1. a receipt's papers open from its row; a link is saved the moment it is added, a stored document by its id, and one is taken off again;
 *   2. a record whose papers may not be taken off (an issued note) offers no way to;
 *   3. somebody who may only read sees the papers and is offered nothing to change;
 *   4. a paper the server refuses is said in its own words and is not shown as kept;
 *   5. a template's steps are sent one a line, and a task made from it says how many it begins with.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "record-papers";

const ADVICE = { name: "Payment advice", url: "https://drive.example.com/advice" };
const RECEIPT = { id: "r-1", firm_id: "f-1", client_id: CLIENT_ID, receipt_no: "RCT-014", receipt_date: "2026-08-03", customer_id: "c-1", customer_name: "Acme Traders", amount_paise: 50_000_00,
  allocated_paise: 50_000_00, unallocated_paise: 0, payment_mode: "neft", is_reversed: false, reference_no: "UTR1" };

const bodyOf = (body) => (typeof body === "string" ? JSON.parse(body) : body);

/** A stand-in for one record's papers: what is posted is kept, what is removed goes. `sent` is every change asked for. */
function papersAt(stub, path, { documents = [], can_remove = true } = {}) {
  const sent = [];
  let kept = [...documents];
  const answer = () => ok({ documents: kept, unreadable: null, client_id: CLIENT_ID, can_remove });
  const at = path.replaceAll("/", "\\/");
  stub.route({ method: "GET", re: new RegExp(`kept-documents\\/${at}$`), reply: answer });
  stub.route({ method: "POST", re: new RegExp(`kept-documents\\/${at}$`), reply: (_req, raw) => { const b = bodyOf(raw); sent.push(["keep", b]); kept = [...kept, b]; return answer(); } });
  stub.route({ method: "POST", re: new RegExp(`kept-documents\\/${at}\\/remove$`), reply: (_req, raw) => {
    const b = bodyOf(raw); sent.push(["take off", b]); kept = kept.filter((d) => (b.document_id ? d.document_id !== b.document_id : d.url !== b.url)); return answer();
  } });
  return sent;
}

async function receipts(env, permissions) {
  const { page, stub } = env;
  if (permissions) stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Executive", permissions }) });
  stub.setTable("receipts", [RECEIPT]);
  stub.setTable("customers", [{ id: "c-1", client_id: CLIENT_ID, name: "Acme Traders" }]);
  stub.route({ method: "GET", re: /\/api\/client-documents\?client_id=/, reply: () => ok({ documents: [{ id: "d-1", client_id: CLIENT_ID, file_name: "cheque-014.jpg", description: "Cheque from Acme",
    doc_type: "Other", created_at: "2026-08-03T06:00:00Z", version: 1 }], returned: 1, without_link: 0 }) });
  await page.goto(env.at("/sales/?tab=receipts"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Papers kept with receipt RCT-014" }).click();
  return page.getByRole("dialog", { name: "Papers kept with receipt RCT-014" });
}

export const scenarios = [
  {
    id: "a-receipts-papers-are-saved-as-they-are-added",
    title: "Sales, Receipts, Papers: a link and a stored document are each saved when added, and one is taken off again",
    async run(env) {
      const { page, stub } = env;
      const sent = papersAt(stub, "receipt/r-1");
      const dialog = await receipts(env);
      await dialog.getByText("Each one is saved as you add it.").waitFor();
      await dialog.getByLabel("Document name").fill(ADVICE.name);
      await dialog.getByLabel("Document link").fill(ADVICE.url);
      await dialog.getByRole("button", { name: "Add link" }).click();
      await dialog.getByRole("button", { name: "Remove Payment advice" }).waitFor();
      assert.equal(await dialog.getByLabel("Document name").inputValue(), "", "the boxes still hold a link that is saved");
      await dialog.getByRole("button", { name: "Choose a stored document" }).click();
      await dialog.getByLabel("A document this client already has").click();
      await page.getByRole("option", { name: /Cheque from Acme/ }).click();
      await dialog.getByRole("button", { name: "Remove cheque-014.jpg" }).waitFor();
      await dialog.getByRole("button", { name: "Remove Payment advice" }).click();
      await until(async () => (await dialog.getByRole("button", { name: "Remove Payment advice" }).count()) === 0, "the paper to go");
      assert.deepEqual(sent, [["keep", ADVICE], ["keep", { name: "cheque-014.jpg", document_id: "d-1" }], ["take off", { url: ADVICE.url, document_id: null }]]);
    },
  },
  {
    id: "a-reader-sees-the-papers-and-changes-none",
    title: "Sales, Receipts, Papers: somebody who may only read the books sees the list and is offered no way to change it",
    async run(env) {
      papersAt(env.stub, "receipt/r-1", { documents: [ADVICE] });
      const dialog = await receipts(env, { accounting: ["read"], client: ["read"] });
      await dialog.getByRole("button", { name: "Payment advice" }).waitFor();
      assert.equal(await dialog.getByRole("button", { name: /^(Remove|Add link|Upload|Choose)/ }).count(), 0);
      await dialog.getByText("Changing these needs a permission you do not have.").waitFor();
    },
  },
  {
    id: "a-paper-that-may-not-be-taken-off-is-not-offered-to-be",
    title: "Papers of a record that keeps what it was issued with: another can be added, none has a way to be taken off, and it says why",
    async run(env) {
      papersAt(env.stub, "receipt/r-1", { documents: [ADVICE], can_remove: false });
      const dialog = await receipts(env);
      await dialog.getByText("a paper can be added and none can be taken off").waitFor();
      assert.equal(await dialog.getByRole("button", { name: /^Remove / }).count(), 0);
      assert.equal(await dialog.getByRole("button", { name: "Upload a file" }).count(), 1);
    },
  },
  {
    id: "a-paper-that-was-refused-is-said-and-not-shown-as-kept",
    title: "Sales, Receipts, Papers: the server's refusal is shown in its own words and the list does not change",
    async run(env) {
      papersAt(env.stub, "receipt/r-1", { documents: [ADVICE] });
      const said = "That document is already attached.";
      env.stub.route({ method: "POST", re: /kept-documents\/receipt\/r-1$/, ...refuse(said) });
      const dialog = await receipts(env);
      await dialog.getByLabel("Document name").fill("again");
      await dialog.getByLabel("Document link").fill(ADVICE.url);
      await dialog.getByRole("button", { name: "Add link" }).click();
      await dialog.getByText(said).waitFor();
      assert.equal(await dialog.getByRole("button", { name: /^Remove / }).count(), 1);
    },
  },
  {
    id: "a-templates-steps-are-sent-one-a-line-and-a-task-says-how-many-it-has",
    title: "Tasks, Templates: the steps are typed one a line, sent in order, and a task made from the template says how many it begins with",
    async run(env) {
      const { page, stub } = env;
      let rows = [];
      const sent = [];
      stub.route({ method: "GET", re: /\/api\/task-templates$/, reply: () => ok({ templates: rows, total: rows.length }) });
      stub.route({ method: "POST", re: /\/api\/task-templates$/, reply: (_req, raw) => {
        const b = bodyOf(raw); sent.push(b); rows = [{ id: "tpl-1", firm_id: "f-1", created_at: "", updated_at: "", ...b }]; return ok({ template: rows[0] });
      } });
      await page.goto(`${env.base}/tasks/templates/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "New Template" }).click();
      await page.getByLabel("Name", { exact: true }).fill("Monthly GST");
      await page.getByLabel("Checklist, one step a line").fill("Collect the statement\n\n  Reconcile it \nSend the draft");
      await page.getByRole("button", { name: "Create Template" }).last().click();
      await page.getByText("3 steps").waitFor();
      assert.deepEqual(sent.map((s) => s.checklist), [["Collect the statement", "Reconcile it", "Send the draft"]]);
    },
  },
];
