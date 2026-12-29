/**
 * A CLIENT'S MONTH ON ONE PAGE (POST-B-181), driven against a stand-in server.
 *
 *   1. the page opens with what the books suggest, a person's words are saved once, and the page cannot be sent while a change is unsaved;
 *   2. one press sends it once to the people ticked, and what went is listed;
 *   3. a page with a part that could not be read is neither printed nor sent, and says which part.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "month-on-one-page";

const AT = /api\/month-summary\?client_id=/;
const SEND = /api\/month-summary\/send\?client_id=/;
const PAGE = (more = {}) => ({
  month: "2026-09", month_words: "September 2026", client_name: "Acme Traders", made_on: "2026-10-08",
  gst: { rows: [{ what: "GSTR-3B August 2026", due: "2026-09-20", done: true, said: "Filed on 19 Sep 2026" }], figures: { tax_paise: 90000000, credit_paise: 70000000, cash_paise: 20000000 }, for_month: "August 2026" },
  tds: { rows: [], month: "August 2026", paid_paise: 3000000, deducted_paise: 3000000, left_paise: 0 },
  expenses: { rows: [{ name: "Salaries", paise: 80000000, before_paise: 79000000 }], others_paise: 0, total_paise: 80000000, before_total_paise: 79000000 },
  receivables: { as_on: "2026-10-08", rows: [{ age: "Not due yet", paise: 10000000 }], total_paise: 10000000 },
  points: ["12 lines of your bank statement are not explained yet."], note: null, gaps: [],
  suggestions: [{ kind: "bank", text: "12 lines of your bank statement are not explained yet." }, { kind: "papers", text: "We are waiting for 1 paper we asked you for: Rent agreement." }],
  chosen_at: null, sends: [], cannot_send: null, mail_off: null, has_portal: true,
  people: [{ address: "owner@acme.example", kind: "client_contact", name: null }, { address: "ca@practice.example", kind: "staff", name: "A Partner" }], ...more });

async function openTheMonth(env, state) {
  env.stub.route({ method: "GET", re: AT, reply: () => ok(state.answer) });
  await env.page.goto(env.at("/reports/?report=month-on-one-page"), { waitUntil: "networkidle" });
  await until(async () => (await env.page.getByText("What needs doing").count()) > 0, "the month's page");
}

export const scenarios = [
  {
    id: "the-words-are-a-persons-and-are-saved-before-it-goes",
    title: "A suggestion is added, the change is saved once, and Send waits for the save",
    async run(env) {
      const { page, stub } = env;
      const state = { answer: PAGE() };
      stub.route({ method: "PUT", re: AT, reply: (_req, body) => { state.answer = PAGE({ ...JSON.parse(body), chosen_at: "2026-10-08T05:00:00+00:00" }); return ok(state.answer); } });
      await openTheMonth(env, state);
      const send = page.getByRole("button", { name: "Send September 2026" });
      assert.equal(await send.isEnabled(), true);
      await page.getByRole("button", { name: "Add", exact: true }).click();
      assert.equal(await page.getByLabel("Thing to do 2").inputValue(), "We are waiting for 1 paper we asked you for: Rent agreement.");
      assert.equal(await send.isEnabled(), false);
      await page.getByText("Save what you changed first").waitFor();
      await page.getByLabel("A few words of your own").fill("A good month.");
      await sameTickDouble(page.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, AT, 1, "the words", "PUT");
      assert.deepEqual(JSON.parse(stub.writesTo(AT, "PUT")[0].body), {
        points: ["12 lines of your bank statement are not explained yet.", "We are waiting for 1 paper we asked you for: Rent agreement."], note: "A good month." });
      await until(async () => send.isEnabled(), "Send once the words are saved");
    },
  },
  {
    id: "one-press-sends-it-once",
    title: "Two quick presses send one page to the people ticked, and what went is listed",
    async run(env) {
      const { page, stub } = env;
      const state = { answer: PAGE() };
      stub.route({ method: "POST", re: SEND, reply: (_req, body) => {
        state.answer = PAGE({ sends: [{ id: "s1", status: "sent", sent_to: JSON.parse(body).to, not_reached: [], on_portal: true, created_at: "2026-10-08T05:00:00+00:00", finished_at: "2026-10-08T05:00:02+00:00" }] });
        return ok({ sent: true, sent_to: JSON.parse(body).to, said: null });
      } });
      await openTheMonth(env, state);
      assert.equal(await page.getByLabel("A Partner, ca@practice.example").isChecked(), false, "nobody in the practice is ticked without being asked");
      await page.getByLabel("Also put it on the client's portal").check();
      await sameTickDouble(page.getByRole("button", { name: "Send September 2026" }));
      await expectWrites(stub, SEND, 1, "the send", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(SEND, "POST")[0].body), { to: ["owner@acme.example"], on_portal: true });
      await page.getByText("Sent to owner@acme.example.").waitFor();
      await page.getByRole("list", { name: "What was sent" }).getByText("and on the portal").waitFor();
    },
  },
  {
    id: "a-part-not-read-is-said-and-nothing-goes",
    title: "A part that could not be read is named, and the page is neither printed nor sent",
    async run(env) {
      const { page } = env;
      await openTheMonth(env, { answer: PAGE({ gaps: ["What customers owe could not be read just now."], cannot_send: "Part of this page could not be read, so it is not sent." }) });
      await page.getByText("What customers owe could not be read just now.").waitFor();
      assert.equal(await page.getByRole("button", { name: /^Send / }).count(), 0);
      assert.equal(await page.getByRole("button", { name: "See the page as a PDF" }).count(), 0);
    },
  },
];
