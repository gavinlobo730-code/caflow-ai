/**
 * A CLIENT IS GIVEN TO A MEMBER UNTIL A DAY (POST-B-043), driven in a browser on Team > Client Assignments.
 *
 * Against a stubbed server, in Chromium:
 *
 *   1. an assigned client says "No last day"; a day typed is sent as that day, the row then says until when, and clearing it sends null;
 *   2. a client whose time is over is listed apart as ended, is not ticked, and is given again until another day or for good;
 *   3. a member who may only look sees the days and can change none;
 *   4. what the server refuses is said in its own words and the dialog stays.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";
import { expectWrites } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "assignment-term";

const LAST_DAY = /api\/assignments\/last-day$/;
/** What the n-th change of a last day sent, once exactly that many have been. */
async function sentDay(stub, n) {
  await expectWrites(stub, LAST_DAY, n, "the last day", "PATCH");
  return JSON.parse(stub.writesTo(LAST_DAY, "PATCH")[n - 1].body);
}
const OTHER = { ...CLIENT_ROW, id: "c-other", client_name: "Beta Traders" };

export async function atAssignments(env, { terms = {}, role } = {}) {
  const { page, stub } = env;
  if (role) stub.signInAs(role);
  stub.route({ method: "GET", re: /api\/team$/, reply: () => ok({ team: [{ id: "u-ravi", full_name: "Ravi Nair", role: "Executive" }], total: 1 }) });
  stub.route({ method: "GET", re: /api\/clients(\?|$)/, reply: () => ok({ clients: [CLIENT_ROW, OTHER] }) });
  stub.route({ method: "GET", re: /api\/assignments\/users\/u-ravi$/, reply: () => ok({
    user_id: "u-ravi", client_ids: [CLIENT_ID], read_only_client_ids: [], last_days: {}, ended: [], ...terms }) });
  stub.route({ method: "PATCH", re: LAST_DAY, reply: (req, body) => ok(JSON.parse(body)) });
  await page.goto(`${env.base}/team/assignments/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Ravi Nair/ }).click();
  return page;
}

export async function openLastDay(env) {
  const page = await atAssignments(env);
  await page.getByRole("button", { name: `${CLIENT_ROW.client_name}: no last day, change` }).click();
  await page.getByRole("dialog").waitFor();
  return page;
}

export const scenarios = [
  {
    id: "a-client-is-given-until-a-day-and-then-for-good",
    title: "Client Assignments: a last day is typed, shown on the row and cleared again",
    async run(env) {
      const { stub } = env;
      const page = await openLastDay(env);
      const dialog = page.getByRole("dialog", { name: `Last day with ${CLIENT_ROW.client_name}` });
      await dialog.getByText(/taken away by itself/).waitFor();
      await typeAndLeave(dialog.locator("#assignment-last-day"), "31/12/2026");
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await dialog.waitFor({ state: "detached" });
      assert.deepEqual(await sentDay(stub, 1), { user_id: "u-ravi", client_id: CLIENT_ID, ends_on: "2026-12-31" });
      await page.getByRole("button", { name: `${CLIENT_ROW.client_name}: until 31 Dec 2026, change` }).click();
      await dialog.locator("#assignment-last-day").fill("");
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByRole("button", { name: `${CLIENT_ROW.client_name}: no last day, change` }).waitFor();
      assert.equal((await sentDay(stub, 2)).ends_on, null);
    },
  },
  {
    id: "an-ended-client-is-listed-apart-and-given-again",
    title: "Client Assignments: a client whose time is over is under Ended, and Give again puts it back as it was",
    async run(env) {
      const { stub } = env;
      const page = await atAssignments(env, { terms: { client_ids: [], ended: [{ client_id: CLIENT_ID, ends_on: "2026-10-05", access: "read_only" }] } });
      const ended = page.getByRole("region", { name: "Ended" });
      await ended.getByText("until 05 Oct 2026").waitFor();
      await page.getByText("0 assigned", { exact: true }).waitFor();
      await ended.getByRole("button", { name: `Give ${CLIENT_ROW.client_name} again` }).click();
      const dialog = page.getByRole("dialog", { name: `Give ${CLIENT_ROW.client_name} again` });
      await dialog.getByText("Ravi Nair had this client until 05 Oct 2026.").waitFor();
      assert.equal(await dialog.locator("#assignment-last-day").inputValue(), "", "the day that has gone is not offered again");
      await dialog.getByRole("button", { name: "Give the client" }).click();
      await dialog.waitFor({ state: "detached" });
      assert.equal((await sentDay(stub, 1)).ends_on, null);
      await page.getByText("1 assigned", { exact: true }).waitFor();
      assert.equal(await ended.count(), 0);
      await page.getByRole("button", { name: `${CLIENT_ROW.client_name}: read only, make full access` }).waitFor();
    },
  },
  {
    id: "somebody-who-may-only-look-changes-no-last-day",
    title: "Client Assignments: without the permission the days are read and no control works",
    async run(env) {
      const page = await atAssignments(env, {
        role: "Manager",
        terms: { last_days: { [CLIENT_ID]: "2026-12-31" }, ended: [{ client_id: OTHER.id, ends_on: "2026-10-05", access: "full" }] } });
      assert.ok(await page.getByRole("button", { name: `${CLIENT_ROW.client_name}: until 31 Dec 2026, change` }).isDisabled());
      await page.getByText("until 05 Oct 2026").waitFor();
      assert.equal(await page.getByRole("button", { name: /^Give / }).count(), 0);
    },
  },
  {
    id: "a-refused-last-day-keeps-the-dialog-and-says-why",
    title: "Client Assignments: the server's refusal is shown and nothing on the list changes",
    async run(env) {
      const { stub } = env;
      const page = await openLastDay(env);
      const dialog = page.getByRole("dialog");
      stub.refuseNextWrite(LAST_DAY, "The last day cannot be before today (08 Oct 2026).");
      await typeAndLeave(dialog.locator("#assignment-last-day"), "01/10/2026");
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await dialog.getByText("The last day cannot be before today (08 Oct 2026).").waitFor();
      await dialog.getByRole("button", { name: "Cancel" }).click();
      await page.getByRole("button", { name: `${CLIENT_ROW.client_name}: no last day, change` }).waitFor();
    },
  },
];
