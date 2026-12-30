/**
 * WHAT THE AI PREPARED FOR A WORKFLOW WAITS FOR A PERSON (POST-A-051), driven against a stand-in server.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";

export const group = "ai-workflow";

const APPROVAL = { id: "ap-1", instance_id: "i-1", firm_id: "f", step_name: "A message to the client", approver_role: "Manager", status: "pending", title: "A message to the client", description: "",
  context_data: {}, created_at: "2026-10-08T04:00:00Z", due_at: "2026-10-10T04:00:00Z", template_name: "Monthly nudge", client_id: "c", refused: null };
const MESSAGE = { ...APPROVAL, goes_to: { emails: ["asha@example.invalid"], why_nobody: null },
  prepared: { kind: "message", purpose: "other", subject: "Your bank statement", message: "Please send it. Our fee is 5,000.", check: ["5,000"] } };
const RESPOND = /\/api\/workflows\/approvals\/ap-1\/respond$/;

function answersWith(stub, rows) {
  stub.route({ method: "GET", re: /\/api\/workflows\/approvals(\?|$)/, reply: () => ok({ approvals: rows, returned: rows.length, has_more: false, limit: 200, max_limit: 200 }) });
}

export const scenarios = [
  {
    id: "a-drafted-message-is-changed-and-what-goes-is-what-was-approved-once",
    title: "The figure nobody gave is named, the words are changed, two clicks approve once with the changed words, and the page says what came of it",
    async run({ page, stub, base }) {
      answersWith(stub, [MESSAGE]);
      stub.route({ method: "POST", re: RESPOND, reply: () => ok({ ...APPROVAL, status: "approved", outcome: "Sent to 1 contact." }) });
      await page.goto(`${base}/workflows/approvals/`, { waitUntil: "networkidle" });
      const card = page.locator("[data-prepared-by-ai=message]");
      await card.getByText("Check 5,000: nobody gave it to the AI.").waitFor({ timeout: 15000 });
      await card.getByText("Approving it sends it to asha@example.invalid.").waitFor();
      await card.getByLabel("Message").fill("Please send your statement by Monday.");
      await expectWrites(stub, RESPOND, 0, "before Approve is pressed", "POST");
      await sameTickDouble(page.getByRole("button", { name: "Approve" }));
      await page.getByRole("status").getByText("Sent to 1 contact.").waitFor();
      await expectWrites(stub, RESPOND, 1, "two clicks on Approve", "POST");
      const sent = JSON.parse(stub.writesTo(RESPOND, "POST")[0].body);
      assert.deepEqual([sent.decision, sent.subject, sent.message], ["approved", "Your bank statement", "Please send your statement by Monday."]);
    },
  },
  {
    id: "a-reading-shows-what-was-not-read-and-somebody-it-does-not-ask-has-no-buttons",
    title: "A field the document does not carry reads Not read, and a person the step does not name sees why and cannot answer",
    async run({ page, stub, base }) {
      answersWith(stub, [{ ...APPROVAL, approver_role: "Partner", title: "The bill, as the AI read it", refused: "This step asks a Partner to answer it.",
        prepared: { kind: "reading", document: { id: "d", file_name: "bill.pdf" }, fields: [["Supplier", "Gamma Supplies"], ["Bill date", null]], check: [] } }]);
      await page.goto(`${base}/workflows/approvals/`, { waitUntil: "networkidle" });
      const card = page.locator("[data-prepared-by-ai=reading]");
      await card.getByText("Gamma Supplies").waitFor({ timeout: 15000 });
      await card.getByText("Not read").waitFor();
      await page.getByText("This step asks a Partner to answer it.").waitFor();
      assert.equal(await page.getByRole("button", { name: "Approve" }).count(), 0);
    },
  },
  {
    id: "an-ai-step-is-set-up-with-what-it-works-on-who-approves-and-what-leaves-is-said",
    title: "The builder names what is missing, says what is sent to the AI before the save, and saves the step as the server stores it",
    async run({ page, stub, base }) {
      stub.route({ method: "GET", re: /\/api\/workflows\/builder-options/, reply: () => ok({
        triggers: [{ key: "manual", label: "A person starts it for one client" }], step_kinds: [{ key: "ai_client_message", label: "AI drafts a message to the client, sent once approved" }],
        deadline_kinds: [], starter_days_before: 7, starters: [], checks: [], every: [], filled_in: [{ word: "{client}", deadline_only: false }], may_choose_all_clients: true,
        ai: { read_as: [], summary_of: [], purposes: [{ key: "document_request", label: "Ask for a document" }], document_triggers: [], words: [] } }) });
      stub.route({ method: "GET", re: /\/api\/workflows\/templates(\?|$)/, reply: () => ok({ templates: [], total: 0 }) });
      const CREATE = /\/api\/workflows\/templates$/;
      stub.route({ method: "POST", re: CREATE, reply: () => ok({ id: "w-1" }) });
      await page.goto(`${base}/workflows/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: /new workflow/i }).first().click();
      const box = page.getByRole("dialog");
      await box.getByLabel("Name").first().fill("Ask for the statement");
      await box.getByRole("button", { name: /AI drafts a message/ }).click();
      await box.getByText(/to an AI service outside India/).waitFor();
      const save = box.getByRole("button", { name: "Save workflow" });
      await save.click();
      await box.getByText("Step 1: say what the message is for.").waitFor();
      await box.getByLabel("What the message is for").selectOption("document_request");
      await box.getByLabel("Who approves what the AI prepared").selectOption("Manager");
      await box.getByLabel("Which document").fill("Bank statement, May");
      await box.getByLabel("What it should say, in your own words").fill("Ask for it kindly");
      await until(() => save.isEnabled(), "Save is offered");
      await sameTickDouble(save);
      await expectWrites(stub, CREATE, 1, "two clicks on Save", "POST");
      const [step] = JSON.parse(stub.writesTo(CREATE, "POST")[0].body).steps;
      assert.deepEqual(step.config, { action_type: "ai_client_message", params: { purpose: "document_request", approver_role: "Manager", about: "Ask for it kindly", title: "Bank statement, May" } });
    },
  },
  {
    id: "a-saved-workflow-keeps-its-area-when-only-its-name-is-changed",
    title: "A workflow kept under Client health is given another name and saved: it is still under Client health",
    async run({ page, stub, base }) {
      const kept = { id: "w-9", name: "Check on the client", description: null, category: "health", trigger_type: "manual", trigger_config: {}, conditions: {}, is_active: true, is_system: false,
        steps: [{ id: "s-1", step_order: 1, name: "Call the client", step_type: "action", config: { action_type: "create_task", params: { title: "Call the client", priority: "medium" } } }] };
      const ONE = /\/api\/workflows\/templates\/w-9$/;
      stub.route({ method: "GET", re: /\/api\/workflows\/builder-options/, reply: () => ok({ triggers: [{ key: "manual", label: "A person starts it for one client" }],
        step_kinds: [{ key: "create_task", label: "Create a task" }], deadline_kinds: [], starter_days_before: 7, starters: [], checks: [], every: [], filled_in: [], may_choose_all_clients: true,
        ai: { read_as: [], summary_of: [], purposes: [], document_triggers: [], words: [] } }) });
      stub.route({ method: "GET", re: /\/api\/workflows\/templates(\?|$)/, reply: () => ok({ templates: [kept], total: 1 }) });
      stub.route({ method: "GET", re: ONE, reply: () => ok(kept) });
      stub.route({ method: "PATCH", re: ONE, reply: () => ok(kept) });
      await page.goto(`${base}/workflows/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Edit", exact: true }).first().click();
      const box = page.getByRole("dialog");
      assert.equal(await box.getByLabel("Area").inputValue(), "health");
      await box.getByLabel("Name").first().fill("Check on the client each month");
      await box.getByRole("button", { name: "Save changes" }).click();
      await expectWrites(stub, ONE, 1, "one save", "PATCH");
      const sent = JSON.parse(stub.writesTo(ONE, "PATCH")[0].body);
      assert.deepEqual([sent.name, sent.category], ["Check on the client each month", "health"]);
    },
  },
];
