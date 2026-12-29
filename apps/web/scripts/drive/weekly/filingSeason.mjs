/**
 * THE FILING SEASON SAYS WHOSE PAPERS ARE IN HAND (POST-A-068), driven in a browser against a stand-in server.
 *
 *   1. a client nobody has said it of reads "Not said"; the day and a note are recorded, a later day is refused before anything is sent, and the
 *      list can be asked for the clients still waited on;
 *   2. what was said is taken back, which sends no day and no note;
 *   3. a member who may only read is offered neither Record nor Change, and still gets the computation sheet;
 *   4. a client is looked for by name, and it is the server that is asked (POST-A-157): the screen holds one page of the clients.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "filing-season";

const row = (over = {}) => ({
  client_id: "c-1", client_name: "Asha Traders", entity_type: "Individual", stage: "computed", stage_label: "Computed", itr_form: null, filing_status: null,
  acknowledgement_number: null, filing_date: null, verification: null, papers: null, computation_id: "snap-1", computation_version: 1,
  computation_status: "draft", net_payable_paise: 1250000, is_refund: false, ...over,
});

async function open(env, { papers = null, permissions } = {}) {
  const { page, stub } = env;
  const sent = [], asked = [];
  let now = papers;
  if (permissions) stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Reviewer", permissions }) });
  stub.route({ method: "GET", re: /itr\/season\?/, reply: (r) => {
    const url = String(r.url);
    asked.push(url);
    const waiting = url.includes("papers=waiting");
    const rows = waiting && now ? [] : [row({ papers: now })];
    return ok({ financial_year: "2026-27", total_clients: 1, counts: { not_started: 0, computed: 1, filed: 0 }, stage_labels: { not_started: "Not started", computed: "Computed", filed: "Filed" },
      rows, matching: rows.length, offset: 0, limit: 100, papers_not_in_hand: now ? 0 : 1, filed_without_a_verification: 0, max_bulk_clients: 100 });
  } });
  stub.route({ method: "PUT", re: /itr\/season\/papers$/, reply: (_r, raw) => {
    const body = JSON.parse(String(raw));
    sent.push(body);
    now = body.received_on ? { received_on: body.received_on, note: body.note } : null;
    return ok({ client_id: "c-1", papers: now });
  } });
  await page.goto(`${env.base}/income-tax/season/`);
  await page.getByRole("cell", { name: "Asha Traders", exact: true }).waitFor();
  return { sent, asked };
}

export const scenarios = [
  {
    id: "papers-are-said-to-be-in-hand",
    title: "Income Tax > Filing season: the day the papers came in is recorded with a note, and the list of those still waited on follows",
    async run(env) {
      const { page } = env;
      const { sent, asked } = await open(env);
      await page.getByText("Not said", { exact: true }).waitFor();
      await page.getByRole("button", { name: "Record the day the papers of Asha Traders came in" }).click();
      const box = page.getByRole("dialog");
      const day = box.getByLabel("Papers in hand on");
      await day.fill("31/12/2099");
      await box.getByLabel("Note").fill("Form 16 came late");
      await box.getByRole("button", { name: "Save" }).click();
      assert.equal(sent.length, 0);
      await day.fill("10/06/2026");
      await box.getByLabel("Note").click();
      await box.getByRole("button", { name: "Save" }).click();
      await page.getByText("10 Jun 2026").waitFor();
      await page.getByText("Form 16 came late").waitFor();
      assert.equal(sent.length, 1);
      assert.equal(sent[0].client_id, "c-1");
      assert.equal(sent[0].received_on, "2026-06-10");
      assert.equal(sent[0].note, "Form 16 came late");
      await page.getByLabel(/Only clients whose papers are not said to be in hand/).check();
      await page.getByText("No clients to show").waitFor();
      await until(() => asked.some((u) => u.includes("papers=waiting")), "the list was not asked for the clients waited on");
    },
  },
  {
    id: "a-client-is-looked-for-by-name",
    title: "Income Tax > Filing season: a name typed is asked of the server once the typing stops, from the first page, and is asked for no more when it is cleared",
    async run(env) {
      const { page } = env;
      const { asked } = await open(env);
      const before = asked.length;
      await page.getByLabel("Client", { exact: true }).pressSequentially("asha", { delay: 20 });
      await until(() => asked.length > before, "the server to be asked for the name");
      const params = new URL(asked.at(-1), env.base).searchParams;
      assert.equal(params.get("search"), "asha");
      assert.equal(params.get("offset") ?? "0", "0");
      assert.equal(asked.length, before + 1, "a request was sent for each letter");
      await page.getByLabel("Client", { exact: true }).fill("");
      await until(() => !new URL(asked.at(-1), env.base).searchParams.has("search"), "the whole season again");
    },
  },
  {
    id: "what-was-said-of-the-papers-is-taken-back",
    title: "Income Tax > Filing season: a statement about a client's papers is taken back",
    async run(env) {
      const { page } = env;
      const { sent } = await open(env, { papers: { received_on: "2026-06-10", note: "Form 16 came late" } });
      await page.getByRole("button", { name: "Change the day the papers of Asha Traders came in" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Take it back" }).click();
      await page.getByText("Not said", { exact: true }).waitFor();
      assert.equal(sent.length, 1);
      assert.equal(sent[0].received_on, null);
      assert.equal(sent[0].note, null);
    },
  },
  {
    id: "a-reader-of-the-season-records-nothing",
    title: "Income Tax > Filing season: a member who may only read is offered no Record, and the sheet is there",
    async run(env) {
      const { page } = env;
      await open(env, { permissions: { income_tax: ["read"], client: ["read"] } });
      await page.getByText("Not said", { exact: true }).waitFor();
      assert.equal(await page.getByRole("button", { name: /the papers of Asha Traders/ }).count(), 0);
      await page.getByRole("button", { name: /PDF/ }).waitFor();
    },
  },
];
