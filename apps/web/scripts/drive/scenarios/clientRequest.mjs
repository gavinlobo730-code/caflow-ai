/**
 * A MEMBER ASKS FOR A CLIENT AND A PARTNER GIVES IT (POST-B-043), driven in a browser on Clients and on Approvals.
 *
 * Against a stubbed server, in Chromium:
 *
 *   1. a member who sees some clients asks for one by name; what they wrote is sent, and what became of each request is under it;
 *   2. a member with no client yet is told so, and not to add one they may not add;
 *   3. a Partner is offered no such button, and approving asks which client: a client of exactly the name written is filled, a near one is not;
 *   4. what the Partner chooses is what is sent; declining asks for a reason, which the member reads.
 */
import assert from "node:assert/strict";
import { CLIENT_ROW } from "../fixtures.mjs";
import { expectWrites } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "client-request";

const ASK = /api\/approvals\/client-requests$/;
const APPROVE = /api\/approvals\/apr-1\/approve$/;
const OTHER = { ...CLIENT_ROW, id: "c-other", client_name: "Beta Traders" };

const requestRow = (over = {}) => ({
  id: "apr-1", request_type: "client_access", status: "pending", summary: 'Ravi Nair asks for the client "Beta Traders" to work on it, until 31 Dec 2026',
  requested_by_email: "ravi@f.test", created_at: "2026-10-07T05:00:00Z", reason: null,
  payload: { user_id: "u-ravi", user_name: "Ravi Nair", client_name: "Beta Traders", access: "full", until: "2026-12-31", note: "stock count", ...over } });

export async function openAsk(env, { clients = [CLIENT_ROW], mine = [] } = {}) {
  const { page, stub } = env;
  stub.signInAs("Executive");
  stub.route({ method: "GET", re: /api\/clients(\?|$)/, reply: () => ok({ clients }) });
  stub.setTable("clients", clients);                                      // the list itself is read from the table
  const asked = [...mine];
  stub.route({ method: "GET", re: /api\/approvals\/client-requests\/mine$/, reply: () => ok({ requests: asked }) });
  stub.route({ method: "POST", re: ASK, reply: (req, body) => {
    asked.unshift({ id: `r${asked.length}`, status: "pending", asked_at: "2026-10-08T05:00:00Z", ...JSON.parse(body) });
    return ok({ id: "r", status: "pending", asked_at: "2026-10-08T05:00:00Z" });
  } });
  await page.goto(`${env.base}/clients/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Ask for a client" }).click();
  await page.getByRole("dialog", { name: "Ask for a client" }).waitFor();
  return page;
}

export async function openGive(env, over = {}) {
  const { page, stub } = env;
  let waiting = [requestRow(over)];
  stub.route({ method: "GET", re: /api\/approvals(\?|$)/, reply: () => ok({ requests: waiting }) });
  stub.route({ method: "GET", re: /api\/clients(\?|$)/, reply: () => ok({ clients: [CLIENT_ROW, OTHER] }) });
  stub.route({ method: "POST", re: APPROVE, reply: () => { waiting = []; return ok(requestRow()); } });
  await page.goto(`${env.base}/approvals/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("dialog", { name: "Give Ravi Nair a client" }).waitFor();
  return page;
}

export const scenarios = [
  {
    id: "a-member-asks-by-name-and-reads-what-became-of-it",
    title: "Clients > Ask for a client: the name, the purpose, the day and the note are sent; the requests are listed",
    async run(env) {
      const { stub } = env;
      const page = await openAsk(env, { mine: [{ id: "old", client_name: "Gamma", status: "rejected", decided_at: "2026-10-05T05:00:00Z", reason: "Ask Meera first" }] });
      const dialog = page.getByRole("dialog", { name: "Ask for a client" });
      await dialog.getByText("Declined on 05 Oct 2026. Reason given: Ask Meera first").waitFor();
      await dialog.getByRole("button", { name: "Send the request" }).click();
      await dialog.getByText("Write the client's name.").waitFor();
      await dialog.getByLabel("Client's name").fill("Beta Traders");
      await dialog.getByLabel("Only look at it").check();
      await typeAndLeave(dialog.locator("#ask-client-until"), "31/12/2026");
      await dialog.getByLabel(/Why you need it/).fill("stock count");
      await dialog.getByRole("button", { name: "Send the request" }).click();
      await dialog.getByText(/have been asked for "Beta Traders"/).waitFor();
      await expectWrites(stub, ASK, 1, "the request", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(ASK, "POST")[0].body), { client_name: "Beta Traders", access: "read_only", until: "2026-12-31", note: "stock count" });
      await dialog.getByText("Asked on 08 Oct 2026. A Partner has not decided yet.").waitFor();
      assert.equal(await dialog.getByLabel("Client's name").inputValue(), "");
    },
  },
  {
    id: "a-member-with-no-client-is-told-so",
    title: "Clients: with no client assigned the page says so and offers to ask, not to add",
    async run(env) {
      const page = await openAsk(env, { clients: [] });
      await page.getByText("No client is assigned to you yet. Ask your firm's Partners for the ones you work on.").waitFor();
      assert.equal(await page.getByText("Add your first client to get started").count(), 0);
    },
  },
  {
    id: "a-partner-gives-the-client-they-choose",
    title: "Approvals: the client of that very name is filled, the terms can be changed, and what is chosen is sent",
    async run(env) {
      const { stub } = env;
      const page = await openGive(env);
      const dialog = page.getByRole("dialog", { name: "Give Ravi Nair a client" });
      await dialog.getByText("Their note: stock count").waitFor();
      await dialog.getByRole("button", { name: /Beta Traders/ }).or(dialog.getByText("Beta Traders", { exact: true })).first().waitFor();
      assert.equal(await dialog.locator("#give-client-until").inputValue(), "31/12/2026");
      await dialog.getByLabel("Only look at it").check();
      await typeAndLeave(dialog.locator("#give-client-until"), "30/11/2026");
      await dialog.getByRole("button", { name: "Give the client" }).click();
      await dialog.waitFor({ state: "detached" });
      await expectWrites(stub, APPROVE, 1, "the approval", "POST");
      assert.deepEqual(JSON.parse(stub.writesTo(APPROVE, "POST")[0].body), { client_id: OTHER.id, ends_on: "2026-11-30", access: "read_only" });
      await page.getByText("No pending approvals.").waitFor();
    },
  },
  {
    id: "a-near-name-is-not-guessed",
    title: "Approvals: a name no client has exactly leaves the choice to the Partner, and nothing is sent without it",
    async run(env) {
      const { stub } = env;
      const page = await openGive(env, { client_name: "Beta" });
      const dialog = page.getByRole("dialog", { name: "Give Ravi Nair a client" });
      await dialog.getByText("No single client has exactly that name. Choose the one they mean.").waitFor();
      await dialog.getByRole("button", { name: "Give the client" }).click();
      await dialog.getByText("Choose the client to give.").waitFor();
      await expectWrites(stub, APPROVE, 0, "nothing is approved", "POST");
    },
  },
  {
    id: "a-partner-is-not-offered-to-ask",
    title: "Clients: a Partner, who has every client, sees no Ask for a client",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /api\/clients(\?|$)/, reply: () => ok({ clients: [CLIENT_ROW] }) });
      await page.goto(`${env.base}/clients/`, { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Export" }).waitFor();
      assert.equal(await page.getByRole("button", { name: "Ask for a client" }).count(), 0);
    },
  },
];
