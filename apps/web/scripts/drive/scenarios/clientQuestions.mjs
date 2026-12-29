/**
 * A PRACTICE ASKS A CLIENT QUESTIONS AND THE CLIENT ANSWERS ON THEIR PORTAL (POST-A-207), driven against a stand-in server.
 *
 * What only a browser shows: two clicks send once; a question that hangs from an answer appears and goes; an amount typed the Indian way is sent as paise; what is saved
 * part-way is not sent; and a ticked piece of work names what it was ticked for.
 */
import assert from "node:assert/strict";
import { CLIENT_ID } from "../fixtures.mjs";
import { ok, refuse } from "../stub.mjs";
import { expectWrites, sameTickDouble } from "../kit.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "client-questions";

const QUESTIONS = [
  { key: "sold", kind: "yes_no", words: "Did you sell anything?", section: "Sales", required: true },
  { key: "on", kind: "date", words: "When was it sold?", section: "Sales", only_if: { key: "sold", is: "yes" } },
  { key: "papers", kind: "files", words: "The papers", section: "Sales", only_if: { key: "sold", is: "yes" } },
  { key: "rent", kind: "amount", words: "Rent received in the year", section: "Rent", work: "Enter the rent" },
];
const LISTS = { lists: [{ key: "itr_season", id: null, name: "Your income-tax return", purpose: "itr", about: null, questions: QUESTIONS, own: false }],
  kinds: [{ key: "yes_no", label: "Yes or no" }, { key: "words", label: "In words" }, { key: "choice", label: "One of a few choices" }],
  purposes: [{ key: "itr", label: "Income-tax return" }, { key: "other", label: "Something else" }], max_questions: 80 };
const SENT = { id: "s1", client_id: CLIENT_ID, title: "Your income-tax return", purpose: "itr", period: "2025-26", about: null, due_date: "2026-10-20", assigned_to: null, asked_again: null, closed_at: null,
  created_at: "2026-10-01T05:00:00Z", draft_saved_at: null, state: "answered",
  lines: [{ key: "sold", section: "Sales", words: "Did you sell anything?", answer: "Yes", answered: true, files: [], was: "No" }, { key: "rent", section: "Rent", words: "Rent received in the year", answer: "Not answered", answered: false, files: [] }],
  work: [{ key: "sold", words: "Work out the gain", done: false, done_by: null, done_at: null, changed_since: true }],
  versions: [{ version: 2, sent_at: "2026-10-06T05:00:00Z", sent_by: "Meena Shah" }, { version: 1, sent_at: "2026-10-02T05:00:00Z", sent_by: "Meena Shah" }] };
const AT = /\/api\/questionnaires$/;
const MINE = /\/api\/portal\/self\/questions$/;

function staff(stub, rows) {
  stub.route({ method: "GET", re: /\/api\/questionnaires\/lists$/, reply: () => ok(LISTS) });
  stub.route({ method: "GET", re: /\/api\/questionnaires\?/, reply: () => ok({ questionnaires: rows }) });
}

function client(stub, one) {
  stub.route({ method: "GET", re: /api\/portal\/memberships$/, reply: () => ok({ memberships: [{ client_id: CLIENT_ID, name: "Acme Traders" }] }) });
  stub.route({ method: "GET", re: /api\/portal\/dashboard$/, reply: () => ok({ client_id: CLIENT_ID, contact: { email: null, name: "Meena" }, sections: [{ key: "questions", label: "Questions", available: true, note: null }] }) });
  stub.route({ method: "GET", re: /api\/portal\/dues$/, reply: () => ok({ dues: [], total_outstanding_paise: 0, overdue_paise: 0, overdue_count: 0, available: true }) });
  stub.route({ method: "GET", re: MINE, reply: () => ok({ questionnaires: [one], upload: { accepted: ["pdf", "jpg"], max_bytes: 10485760, sentence: "A PDF or a photo, up to 10 MB each." } }) });
}
const ASKED = { id: "m1", title: "Your income-tax return", period: "2025-26", about: null, due_date: "2026-10-20", asked_again: null, questions: QUESTIONS, draft_saved_at: null, closed: false, answers: {}, unsent: false,
  sent_at: null, times_sent: 0, files: [] };

async function openForm(env, one) {
  client(env.stub, one);
  await env.page.goto(`${env.base}/portal/dashboard/`, { waitUntil: "networkidle" });
  const drawer = env.page.locator("[data-portal-menu-button]");
  if (await drawer.isVisible()) await drawer.click();
  await env.page.locator("#portal-menu, nav").getByRole("button", { name: "Questions", exact: true }).first().click();
  await env.page.getByRole("button", { name: /^(Answer|Go on answering|Change my answers)$/ }).click();
  return env.page.locator("[data-answer-form=m1]");
}

export const scenarios = [
  {
    id: "a-list-is-sent-to-a-client-once-with-its-year-and-its-day",
    title: "Client portal > Questions: the list is chosen with its year and answer-by day, two clicks send it once, and what was mailed is said",
    async run({ page, stub, base }) {
      staff(stub, []);
      stub.route({ method: "POST", re: AT, reply: () => ok({ id: "s1", client_notice: { contacts: 1, emailed: 1, reason: null } }) });
      await page.goto(`${base}/client-portal/?client=${CLIENT_ID}&tab=questions`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Send questions" }).click();
      await page.getByLabel("For the year").selectOption("2025-26");
      await typeAndLeave(page.locator("#questions-due"), "31/02/2026");
      await page.getByRole("button", { name: "Send to the client" }).click();
      await expectWrites(stub, AT, 0, "a day that is not one is not sent", "POST");
      await typeAndLeave(page.locator("#questions-due"), "20/10/2026");
      await sameTickDouble(page.getByRole("button", { name: "Send to the client" }));
      await page.getByRole("status").getByText("Sent. 1 person has been told by email.").waitFor();
      await expectWrites(stub, AT, 1, "two clicks on Send", "POST");
      const body = JSON.parse(stub.writesTo(AT, "POST")[0].body);
      assert.deepEqual([body.client_id, body.list_key, body.period, body.due_date], [CLIENT_ID, "itr_season", "2025-26", "2026-10-20"]);
    },
  },
  {
    id: "the-answers-say-what-was-not-answered-and-the-work-is-ticked",
    title: "The answers show what changed and what was not answered, and a tick is sent for the piece of work it is beside",
    async run({ page, stub, at }) {
      staff(stub, [SENT]);
      stub.route({ method: "POST", re: /\/api\/questionnaires\/s1\/work\/sold$/, reply: () => ok({ done: true }) });
      stub.route({ method: "GET", re: /\/api\/questionnaires\/s1\/versions\/1$/, reply: () => ok({ version: 1, sent_at: "2026-10-02T05:00:00Z", sent_by: "Meena Shah", lines: [{ ...SENT.lines[0], answer: "No", was: undefined }] }) });
      await page.goto(at("/tax/?tool=answers"), { waitUntil: "networkidle" });
      const card = page.locator("[data-sent-questions=s1]");
      await card.getByText("Was: No").waitFor({ timeout: 15000 });
      await card.getByText("Not answered").waitFor();
      await card.getByText("the client changed this answer after it was done").waitFor();
      assert.equal(await card.getByRole("button", { name: /Ask again|Take no more/ }).count(), 0, "the tax page offers to write to the client");
      await card.getByRole("checkbox", { name: /Work out the gain/ }).click();
      await expectWrites(stub, /\/work\/sold$/, 1, "one tick", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(/\/work\/sold$/, "POST")[0].body), { done: true });
      await card.getByLabel("Answers sent").selectOption("1");
      await card.getByText("Was: No").waitFor({ state: "detached" });
    },
  },
  {
    id: "a-client-answers-saves-part-way-and-sends-once",
    title: "The client's page: a question appears with the answer it hangs from, a saved draft is not sent, and an amount typed the Indian way goes as paise, once",
    async run(env) {
      const { stub, page } = env;
      stub.route({ method: "PUT", re: /questions\/m1\/draft$/, reply: () => ok({ saved_at: "2026-10-08T05:00:00Z", answers: {} }) });
      stub.route({ method: "POST", re: /questions\/m1\/send$/, reply: () => ok({ version: 1, sent_at: "2026-10-08T05:05:00Z", unchanged: false }) });
      const form = await openForm(env, ASKED);
      assert.equal(await form.locator("[data-question=on]").count(), 0, "a question is asked before the answer it hangs from");
      await form.getByRole("radio", { name: "Yes" }).check();
      await typeAndLeave(form.locator("[data-question=on] input"), "31/02/2026");
      await form.getByRole("button", { name: "Send my answers" }).click();
      await expectWrites(stub, /questions\/m1\/send$/, 0, "a day that is not one", "POST");
      await typeAndLeave(form.locator("[data-question=on] input"), "05/07/2025");
      await form.getByLabel("Rent received in the year").fill("1,20,000");
      await form.getByRole("button", { name: "Save and finish later" }).click();
      await form.getByText(/Nobody sees it until you send it/).waitFor();
      await expectWrites(stub, /questions\/m1\/send$/, 0, "saving is not sending", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(/questions\/m1\/draft$/, "PUT")[0].body), { answers: { sold: "yes", on: "2025-07-05", rent: 12000000 } });
      await sameTickDouble(form.getByRole("button", { name: "Send my answers" }));
      await page.getByRole("status").getByText("Your answers are sent. Your accountant has been told.").waitFor();
      await expectWrites(stub, /questions\/m1\/send$/, 1, "two clicks on Send", "POST");
    },
  },
  {
    id: "a-client-sends-a-paper-for-a-question-and-a-refusal-keeps-the-form",
    title: "A file is sent for the question it answers and goes with the answers; where the server refuses, the words are shown and nothing typed is lost",
    async run(env) {
      const { stub } = env;
      stub.route({ method: "POST", re: /questions\/m1\/files\/papers$/, reply: () => ok({ id: "d1", file_name: "deed.pdf", question: "papers" }) });
      stub.route({ method: "POST", re: /questions\/m1\/send$/, ...refuse("Your accountant has closed these questions. Ask them to open it again if something changed.", 409) });
      const form = await openForm(env, { ...ASKED, answers: { sold: "yes" }, unsent: true, draft_saved_at: "2026-10-07T05:00:00Z" });
      await form.locator("[data-question=papers] input[type=file]").setInputFiles({ name: "deed.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7\n") });
      await form.getByText("deed.pdf").waitFor();
      await form.getByLabel("Rent received in the year").fill("500");
      await form.getByRole("button", { name: "Send my answers" }).click();
      await form.getByText("Your accountant has closed these questions.").waitFor();
      assert.equal(await form.getByLabel("Rent received in the year").inputValue(), "500");
      assert.deepEqual(JSON.parse(stub.writesTo(/questions\/m1\/send$/, "POST")[0].body), { answers: { sold: "yes", papers: ["d1"], rent: 50000 } });
    },
  },
  {
    id: "a-firms-own-list-is-written-with-a-question-that-hangs-from-another",
    title: "Our own lists: a list is written, its second question is asked only where the first was yes, and it is saved once",
    async run({ page, stub, base }) {
      staff(stub, []);
      stub.route({ method: "POST", re: /\/api\/questionnaires\/lists$/, reply: () => ok({ id: "l1" }) });
      await page.goto(`${base}/client-portal/?client=${CLIENT_ID}&tab=questions`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Our own lists" }).click();
      await page.getByRole("button", { name: "Write a list" }).click();
      await page.getByLabel("Name of the list").fill("Opening a branch");
      for (const words of ["Did you open a branch?", "Where?"]) {
        await page.getByRole("button", { name: "Add a question" }).click();
        await page.locator("[data-question-row]").last().getByLabel("The question, as the client reads it").fill(words);
      }
      const second = page.locator("[data-question-row='2']");
      await second.getByLabel("Answered by").selectOption("words");
      await second.getByLabel("Ask it only if").selectOption({ label: "Did you open a branch?" });
      await sameTickDouble(page.getByRole("button", { name: "Save the list" }));
      await page.getByRole("button", { name: "Write a list" }).waitFor();
      await expectWrites(stub, /questionnaires\/lists$/, 1, "two clicks on Save", "POST");
      const body = JSON.parse(stub.writesTo(/questionnaires\/lists$/, "POST")[0].body);
      assert.deepEqual([body.name, body.questions.length, body.questions[1].kind, body.questions[1].only_if], ["Opening a branch", 2, "words", { key: body.questions[0].key, is: "yes" }]);
    },
  },
];
