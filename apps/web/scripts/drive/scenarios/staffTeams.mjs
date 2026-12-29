/**
 * TEAMS (POST-B-043), driven in a browser on Team > Teams and on Client Assignments.
 *
 * Against a stubbed server, in Chromium:
 *
 *   1. a Partner makes a team: the Manager who leads it is in it and their tick cannot be taken off; what is sent is the name, the lead and who is in it;
 *   2. the lead is offered no team to make or end, gives one person in the team a client until a day, and changes and takes back only what the server says is theirs;
 *   3. a refusal keeps the form and is said in the server's words; a client that is not theirs is counted and never named;
 *   4. ending a team asks first and says what everybody in it loses;
 *   5. Client Assignments names what comes through a team, and says who still has a client that was taken from somebody who had given it on.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";
import { expectWrites } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { atAssignments } from "./assignmentTerm.mjs";
import { typeAndLeave } from "./dates.mjs";

export const group = "staff-teams";

const TEAMS = /api\/staff-teams$/;
const CLIENTS_OF = /api\/staff-teams\/t-1\/clients$/;
const OTHER = { ...CLIENT_ROW, id: "c-other", client_name: "Beta Traders" };
const MEERA = { id: "u-meera", name: "Meera Shah", role: "Manager", is_active: true }, ESHA = { id: "u-esha", name: "Esha Rao", role: "Executive", is_active: true };
const line = (over = {}) => ({ client_id: CLIENT_ID, client_name: CLIENT_ROW.client_name, access: "full", ends_on: null, ended: false, to: null, given_by: "Meera Shah", yours_to_change: true, ...over });
const team = (over = {}) => ({ id: "t-1", name: "Audit", lead: MEERA, members: [ESHA, MEERA], clients: [line()], more_clients: 0, may: { change: true, give: true }, ...over });

export async function atTeams(env, teams, { role, make = true } = {}) {
  const { page, stub } = env;
  if (role) stub.signInAs(role);
  stub.route({ method: "GET", re: TEAMS, reply: () => ok({ may_make_teams: make, teams: typeof teams === "function" ? teams() : teams }) });
  stub.route({ method: "GET", re: /api\/team$/, reply: () => ok({ total: 4, team: [
    { id: "u-priya", full_name: "Priya Menon", role: "Partner", is_active: true }, { id: MEERA.id, full_name: MEERA.name, role: "Manager", is_active: true },
    { id: ESHA.id, full_name: ESHA.name, role: "Executive", is_active: true }, { id: "u-gone", full_name: "Asha Gone", role: "Executive", is_active: false }] }) });
  stub.route({ method: "GET", re: /api\/clients(\?|$)/, reply: () => ok({ clients: [CLIENT_ROW, OTHER] }) });
  await page.goto(`${env.base}/team/teams/`, { waitUntil: "networkidle" });
  return page;
}

/** The form that gives a team a client, open, with the client chosen. */
export async function openGiveATeam(env) {
  const page = await atTeams(env, [team({ clients: [] })], { role: "Manager", make: false });
  env.stub.route({ method: "POST", re: CLIENTS_OF, reply: () => ok({ client_id: CLIENT_ID }) });
  await page.getByRole("button", { name: "Give a client" }).click();
  await page.getByRole("dialog", { name: "Give Audit a client" }).getByRole("button", { name: "Client", exact: true }).click();
  await page.getByRole("option", { name: new RegExp(CLIENT_ROW.client_name) }).click();
  return page;
}

const body = (stub, re, n, method = "POST") => JSON.parse(stub.writesTo(re, method)[n - 1].body);

export const scenarios = [
  {
    id: "a-partner-makes-a-team-and-its-lead-is-in-it",
    title: "Teams: a team is made with its lead and its people, and a Partner is not offered as one of them",
    async run(env) {
      const { stub } = env;
      let made = [];
      const page = await atTeams(env, () => made);
      stub.route({ method: "POST", re: TEAMS, reply: () => { made = [team({ clients: [] })]; return ok({ id: "t-1" }); } });
      await page.getByText("No team yet", { exact: true }).waitFor();
      await page.getByRole("button", { name: "New team" }).first().click();
      const dialog = page.getByRole("dialog", { name: "New team" });
      await dialog.getByRole("button", { name: "Make the team" }).click();
      await dialog.getByText("Give the team a name.").waitFor();
      await dialog.getByLabel("Name").fill("Audit");
      await dialog.getByLabel("Led by").selectOption(MEERA.id);
      const lead = dialog.getByRole("checkbox", { name: /Meera Shah/ });
      assert.ok(await lead.isChecked() && await lead.isDisabled(), "whoever leads the team is in it");
      assert.equal(await dialog.getByRole("checkbox", { name: /Priya|Asha/ }).count(), 0, "a Partner has every client, and somebody switched off cannot be added");
      await dialog.getByRole("checkbox", { name: /Esha Rao/ }).check();
      await dialog.getByRole("button", { name: "Make the team" }).click();
      await expectWrites(stub, TEAMS, 1, "the team", "POST");
      assert.deepEqual(body(stub, TEAMS, 1), { name: "Audit", led_by: MEERA.id, member_ids: [ESHA.id] });
      await page.getByRole("region", { name: "Audit" }).getByText("Led by Meera Shah").waitFor();
      await page.getByRole("region", { name: "Audit" }).getByText("It has no client yet.").waitFor();
    },
  },
  {
    id: "a-lead-gives-one-person-a-client-until-a-day",
    title: "Teams: the lead gives one person in the team a client of their own list, until a day, to look at only",
    async run(env) {
      const { stub } = env;
      let clients = [];
      const page = await atTeams(env, () => [team({ clients, may: { change: false, give: true } })], { role: "Manager", make: false });
      stub.route({ method: "POST", re: CLIENTS_OF, reply: () => { clients = [line({ to: ESHA, access: "read_only", ends_on: "2026-12-31" })]; return ok({ client_id: CLIENT_ID }); } });
      const card = page.getByRole("region", { name: "Audit" });
      assert.equal(await page.getByRole("button", { name: /New team|End the team|^Change/ }).count(), 0, "a lead makes and ends no team");
      await card.getByRole("button", { name: "Give a client" }).click();
      const dialog = page.getByRole("dialog", { name: "Give Audit a client" });
      await dialog.getByRole("button", { name: "Give the client" }).click();
      await dialog.getByText("Choose the client to give.").waitFor();
      await dialog.getByRole("button", { name: "Client", exact: true }).click();
      await page.getByRole("option", { name: new RegExp(CLIENT_ROW.client_name) }).click();
      await dialog.getByLabel("Who gets it").selectOption(ESHA.id);
      await dialog.getByRole("radio", { name: "Only look at it" }).check();
      await typeAndLeave(dialog.locator("#team-client-until"), "31/12/2026");
      stub.refuseNextWrite(CLIENTS_OF, `You have ${CLIENT_ROW.client_name} until 30 Nov 2026 yourself, so give it with a last day that is no later than that.`);
      await dialog.getByRole("button", { name: "Give the client" }).click();
      await dialog.getByText(/until 30 Nov 2026 yourself/).waitFor();
      await dialog.getByRole("button", { name: "Give the client" }).click();
      await dialog.waitFor({ state: "detached" });
      await expectWrites(stub, CLIENTS_OF, 2, "the client given", "POST");
      assert.deepEqual(body(stub, CLIENTS_OF, 2), { client_id: CLIENT_ID, access: "read_only", ends_on: "2026-12-31", user_id: ESHA.id });
      await card.getByRole("cell", { name: "Only Esha Rao" }).waitFor();
      await card.getByRole("cell", { name: "31 Dec 2026" }).waitFor();
    },
  },
  {
    id: "a-lead-changes-and-takes-back-only-what-is-theirs",
    title: "Teams: what somebody else gave has no control, one that has ended is given again, and what is not theirs is counted and not named",
    async run(env) {
      const { stub } = env;
      const back = /api\/staff-teams\/t-1\/clients\/[^/?]+(\?.*)?$/;
      const page = await atTeams(env, [team({ may: { change: false, give: true }, more_clients: 1, clients: [
        line({ client_id: "c-other", client_name: "Beta Traders", given_by: "Priya Menon", yours_to_change: false }), line({ to: ESHA }), line({ client_id: "c-3", client_name: "Gamma Mills", ends_on: "2026-10-05", ended: true })] })],
        { role: "Manager", make: false });
      const card = page.getByRole("region", { name: "Audit" });
      await card.getByText("The team also has 1 client that is not on your own list.").waitFor();
      assert.equal(await card.getByRole("row", { name: /Beta Traders/ }).getByRole("button").count(), 0);
      await card.getByRole("row", { name: /Gamma Mills/ }).getByText("Ended 05 Oct 2026").waitFor();
      await card.getByRole("button", { name: "Give Gamma Mills again" }).click();
      assert.equal(await page.getByRole("dialog", { name: "Change Gamma Mills" }).locator("#team-client-until").inputValue(), "", "the day that has gone is not offered again");
      await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
      stub.route({ method: "DELETE", re: back, reply: () => ok({ removed: true }) });
      await card.getByRole("button", { name: `Take back ${CLIENT_ROW.client_name}` }).click();
      const sure = page.getByRole("alertdialog", { name: `Take ${CLIENT_ROW.client_name} back?` });
      await sure.getByText("Esha Rao loses it at once, unless they also have it another way.").waitFor();
      await sure.getByRole("button", { name: "Take it back" }).click();
      await expectWrites(stub, back, 1, "the client taken back", "DELETE");
      const sent = stub.writesTo(back, "DELETE")[0];
      assert.ok(`${sent.path}${sent.search ?? ""}`.includes(`clients/${CLIENT_ID}`) && `${sent.path}${sent.search ?? ""}`.includes(`user_id=${ESHA.id}`));
    },
  },
  {
    id: "ending-a-team-asks-first",
    title: "Teams: ending a team says what everybody in it loses, and No changes nothing",
    async run(env) {
      const { stub } = env;
      const one = /api\/staff-teams\/t-1$/;
      const page = await atTeams(env, [team()]);
      stub.route({ method: "DELETE", re: one, reply: () => ok({ removed: true }) });
      await page.getByRole("button", { name: "End the team Audit" }).click();
      const sure = page.getByRole("alertdialog", { name: "End the team Audit?" });
      await sure.getByText(/Everybody in it loses the clients they have only through this team/).waitFor();
      await sure.getByRole("button", { name: "Cancel" }).click();
      assert.equal(stub.writesTo(one, "DELETE").length, 0);
      await page.getByRole("button", { name: "End the team Audit" }).click();
      await sure.getByRole("button", { name: "End the team" }).click();
      await expectWrites(stub, one, 1, "the team ended", "DELETE");
    },
  },
  {
    id: "somebody-in-no-team-is-told-so",
    title: "Teams: a person in no team is told who makes them and is offered none",
    async run(env) {
      const page = await atTeams(env, [], { role: "Manager", make: false });
      await page.getByText("You are not in a team", { exact: true }).waitFor();
      assert.equal(await page.getByRole("button", { name: "New team" }).count(), 0);
    },
  },
  {
    id: "client-assignments-says-what-comes-through-a-team-and-who-still-has-a-client",
    title: "Client Assignments: a client of the person's team is named apart, and taking one from somebody who gave it on says who still has it",
    async run(env) {
      const { stub } = env;
      const page = await atAssignments(env, { terms: { through_teams: [{ client_id: OTHER.id, ends_on: "2026-12-31", access: "read_only" }] } });
      const through = page.getByRole("region", { name: "Through a team" });
      await through.getByText("to look at only, until 31 Dec 2026").waitFor();
      stub.route({ method: "DELETE", re: /api\/assignments(\?|$)/, reply: () => ok({ removed: true, still_through_a_team: false, still_have_it: ["Esha Rao", "the team Audit"] }) });
      await page.getByRole("button", { name: new RegExp(`^${CLIENT_ROW.client_name}`) }).first().click();
      await page.getByText(`Esha Rao and the team Audit still have ${CLIENT_ROW.client_name}, because Ravi Nair gave it to them.`).waitFor();
      await page.getByText("0 assigned", { exact: true }).waitFor();
    },
  },
];
