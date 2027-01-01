/**
 * THE PEOPLE SCREENS ARE THE TEAM AREA'S FOR EVERYBODY, AND THE BAR AT THE TOP HOLDS FIVE AREAS AND "MORE" (the owner's
 * decision of 10-12-2026, POST-A-679, which replaced the drop-down firm menu and the rule of 21-11-2026 that put the People
 * screens inside My practice for a Partner), driven in a browser.
 *
 * Restated against the top bar on 18-12-2026 (POST-A-744): these scenarios found the old menu by `aria-controls="workspace-menu"`,
 * which no screen has carried since the bar replaced it, so every one of them failed on its first line.
 *
 * Against a stubbed server, in Chromium:
 *
 *   1. a Partner who opens Team is in the Team area, in the firm's frame and not My practice's: the bar marks Team, the side menu
 *      lists the People screens, Performance included, and moving to Workload stays in the area;
 *   2. a Manager on the same address is in the same frame, with the same bar, no My practice under More, and no Performance;
 *   3. a Partner's bar holds Home, Clients, Deadlines, Work and Team, then "More", which opens the other eight areas, each with
 *      the line that says what it is; Escape closes it with the keyboard back on More, and a click on an area opens it;
 *   4. My practice's own list keeps the row for the firm's books in its place while the server is asked, and the rows under it do
 *      not move when it answers.
 *
 * AND EACH ROLE WITH ITS OWN PERMISSIONS (the role walk of 21-11-2026, POST-A-542; `stub.signInAs` serves the role's own map,
 * written from the server's table):
 *
 *   5. an Executive's and a Reviewer's bar offers no Team and More holds no My practice, and a People address typed in says in
 *      words that the screen is withheld, with no tiles, no empty list and no button;
 *   6. a Manager reads Team and is not offered "Invite Member", which only a Partner can do;
 *   7. when the list of members cannot be read, the tiles show a dash and the list says it could not be read: never four
 *      zeros and "No team members yet".
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "people-and-menu";

const PRACTICE = /\/api\/practice$/;
const READY = (env) => ({ internal_client_id: env.clientId, provisioned: true, firm_has_pan: true, can_provision: false, identity: null, entity_types: [] });
const USERS = /\/api\/identity\/users$/;
const MEMBERS = [
  { id: "u-1", full_name: "Asha Rao", email: "asha@firm.example", role: "Partner", is_active: true, member_state: "active", created_at: "2026-04-01T00:00:00Z", auth_user_id: "a-1", firm_id: "f-1" },
  { id: "u-2", full_name: "Dev Mehta", email: "dev@firm.example", role: "Executive", is_active: true, member_state: "active", created_at: "2026-05-01T00:00:00Z", auth_user_id: "a-2", firm_id: "f-1" },
];
const PEOPLE = ["Team", "Assignments", "Teams", "Approvals", "Login History", "Workload"];
const bar = (page) => page.locator('header nav[aria-label="Firm areas"]');
/** The areas on the bar, in order, "More" last where there is one. */
const barNames = async (page) => (await bar(page).locator(":scope > [data-area], :scope > div > button[data-area]").allInnerTexts()).map((t) => t.trim());
const more = (page) => bar(page).locator('button[data-area="more"]');
const moreRegion = (page) => page.getByRole("region", { name: "More areas" });
/** The areas under More, opened and closed again. */
async function moreNames(page) {
  await more(page).click();
  await moreRegion(page).waitFor();
  const names = (await moreRegion(page).locator("[data-area]").allInnerTexts()).map((t) => t.split("\n")[0].trim());
  await page.keyboard.press("Escape");
  await moreRegion(page).waitFor({ state: "detached" });
  return names;
}
const sideLinks = async (page) => (await page.locator("aside nav a").allInnerTexts()).map((t) => t.trim());

export const scenarios = [
  {
    id: "a-partner-opens-team-in-the-team-area",
    title: "a Partner on Team is in the Team area, not My practice: the bar marks Team, the side menu lists the People screens, and Workload stays in the area",
    async run(env) {
      const { page } = env;
      env.stub.route({ method: "GET", re: PRACTICE, reply: () => ok(READY(env)) });
      await page.goto(`${env.base}/team/`, { waitUntil: "networkidle" });
      await bar(page).waitFor();
      assert.equal(await page.locator("[data-my-practice]").count(), 0, "a Partner's Team screen is drawn in the My practice frame");
      assert.equal(await bar(page).locator('[aria-current="page"]').innerText(), "Team", "the bar does not mark Team");
      await until(async () => (await sideLinks(page)).includes("Performance"), "the side menu to list the People screens");
      assert.deepEqual(await sideLinks(page), [...PEOPLE, "Performance"]);
      await page.locator("aside nav").getByRole("link", { name: "Workload", exact: true }).click();
      await page.waitForURL(/\/team\/workload\/$/);
      assert.equal(await bar(page).locator('[aria-current="page"]').innerText(), "Team", "moving to Workload left the Team area");
      assert.equal(await page.locator("[data-my-practice]").count(), 0, "moving between People screens entered My practice");
    },
  },
  {
    id: "a-manager-opens-team-in-the-same-frame",
    title: "a Manager on the same address is in the same frame with the same bar; More holds no My practice and the side menu no Performance",
    async run(env) {
      const { page } = env;
      env.stub.signInAs("Manager");
      await page.goto(`${env.base}/team/`, { waitUntil: "networkidle" });
      await bar(page).waitFor();
      await until(async () => (await barNames(page)).includes("Team"), "the bar to settle on the Manager's areas");
      assert.equal(await page.locator("[data-my-practice]").count(), 0, "a Manager's Team screen is drawn in the My practice frame");
      assert.deepEqual(await barNames(page), ["Home", "Clients", "Deadlines", "Work", "Team", "More"]);
      assert.ok(!(await moreNames(page)).includes("My practice"), "My practice is offered to a Manager");
      assert.deepEqual(await sideLinks(page), PEOPLE);
    },
  },
  {
    id: "the-bar-holds-five-and-more-opens-the-rest",
    title: "a Partner's bar: Home, Clients, Deadlines, Work, Team and More; More opens the other eight with a line each, Escape gives the keyboard back to it, and a click opens an area",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/clients/`, { waitUntil: "networkidle" });
      await bar(page).waitFor();
      assert.deepEqual(await barNames(page), ["Home", "Clients", "Deadlines", "Work", "Team", "More"]);
      assert.equal(await more(page).getAttribute("aria-expanded"), "false");
      await more(page).focus();
      await page.keyboard.press("Enter");
      await moreRegion(page).waitFor();
      assert.equal(await more(page).getAttribute("aria-expanded"), "true");
      const described = moreRegion(page).locator("li");
      assert.deepEqual((await described.locator("[data-area]").allInnerTexts()).map((t) => t.split("\n")[0].trim()),
        ["My practice", "AI", "Accounting", "Payroll", "Relationships", "Health", "Knowledge", "Engagements"]);
      for (const text of await described.allInnerTexts()) assert.ok(text.trim().split("\n").length >= 2, `an area under More says nothing about itself: ${text}`);
      await until(() => moreRegion(page).evaluate((r) => r.contains(document.activeElement)), "the keyboard to move into More when it opens");
      await page.keyboard.press("Escape");
      await moreRegion(page).waitFor({ state: "detached" });
      assert.equal(await more(page).evaluate((el) => el === document.activeElement), true, "Escape did not give the keyboard back to More");
      await bar(page).locator('[data-area="deadlines"]').click();
      await page.waitForURL(/\/deadlines\/$/);
      assert.equal(await bar(page).locator('[aria-current="page"]').innerText(), "Deadlines");
    },
  },
  {
    id: "my-practice-keeps-the-books-row-in-its-place",
    title: "My practice's list: the row for the firm's books is there at once and the rows under it do not move when the server answers",
    async run(env) {
      const { page } = env;
      // The practice's own client is answered late, so the row that waits for it is seen waiting.
      env.stub.route({ method: "GET", re: PRACTICE, delay: 1500, reply: () => ok(READY(env)) });
      await page.goto(`${env.base}/executive-dashboard/`, { waitUntil: "domcontentloaded" });
      const row = page.locator("aside [data-practice-books]");
      await row.waitFor();
      const overview = page.locator("aside nav").getByRole("link", { name: "Overview", exact: true });
      await overview.waitFor();
      const before = await overview.boundingBox();
      await until(async () => (await row.getAttribute("data-practice-books")) === "ready", "the books row to become the link");
      const after = await overview.boundingBox();
      assert.ok(before && after && Math.abs(before.y - after.y) < 1, `the list moved by ${after && before ? after.y - before.y : "?"}px when the books row arrived`);
      assert.equal(await row.getAttribute("href"), `/clients/${env.clientId}/`);
    },
  },
  ...["Executive", "Reviewer"].map((role) => ({
    id: `${role.toLowerCase()}-is-told-a-people-screen-is-withheld`,
    title: `${role}: the bar follows their permissions (Deadlines and Work, no Team, no My practice under More), and a People address typed in says Team is not part of their access`,
    async run(env) {
      const { page } = env;
      env.stub.signInAs(role);
      // The server's own answer to somebody who may not read the team.
      env.stub.route({ method: "GET", re: USERS, ...refuse("Your role does not allow this.", 403) });
      await page.goto(`${env.base}/clients/`, { waitUntil: "networkidle" });
      await bar(page).waitFor();
      // The bar follows the permissions the person holds (POST-A-543): both roles hold the compliance and task permissions,
      // so Deadlines and Work are theirs; neither holds a People permission, and My practice is a Partner's alone.
      await until(async () => !(await barNames(page)).includes("Team") && (await barNames(page)).includes("More"), "the bar to settle on the person's own areas");
      assert.deepEqual(await barNames(page), ["Home", "Clients", "Deadlines", "Work", "More"]);
      const under = await moreNames(page);
      assert.ok(!under.includes("My practice") && !under.includes("Team"), `More offers ${under.join(", ")}`);

      for (const address of ["/team/", "/team/assignments/", "/team/workload/", "/approvals/", "/team/login-history/"]) {
        await page.goto(`${env.base}${address}`, { waitUntil: "networkidle" });
        // The one gate on every firm screen answers: the whole Team area is not theirs, so it names the area.
        const gate = page.locator("[data-tick-gate]");
        await gate.waitFor();
        assert.match(await gate.innerText(), /Team is not part of your access/, address);
        assert.match(await gate.innerText(), /that is not the same as there being nothing/);
        assert.equal(await page.getByRole("button", { name: /Invite Member/ }).count(), 0, `${address}: an Invite button is offered`);
        assert.equal(await page.getByText("No team members yet").count(), 0, `${address}: an empty list is claimed`);
        assert.equal(await page.locator("[data-my-practice]").count(), 0, `${address}: drawn in the My practice frame`);
      }
    },
  })),
  {
    id: "a-manager-reads-the-team-and-is-not-offered-invite",
    title: "a Manager with a Manager's own permissions reads Team, sees its members, and is not offered Invite Member",
    async run(env) {
      const { page } = env;
      env.stub.signInAs("Manager");
      env.stub.route({ method: "GET", re: USERS, reply: () => ok({ users: MEMBERS }) });
      await page.goto(`${env.base}/team/`, { waitUntil: "networkidle" });
      await page.getByRole("heading", { name: "Team", exact: true }).waitFor();
      await page.getByText("asha@firm.example").waitFor();
      assert.equal(await page.locator("[data-tick-gate], [data-people-gate]").count(), 0, "a Manager is told Team is withheld");
      assert.equal(await page.getByRole("button", { name: /Invite Member/ }).count(), 0, "a Manager is offered Invite Member, which the server refuses");
    },
  },
  {
    id: "a-partner-is-offered-invite-and-an-unread-list-is-not-an-empty-one",
    title: "a Partner is offered Invite Member; when the list cannot be read the tiles show a dash and the list says so, never zeros and 'No team members yet'",
    async run(env) {
      const { page } = env;
      env.stub.route({ method: "GET", re: PRACTICE, reply: () => ok(READY(env)) });
      let fail = true;
      env.stub.route({ method: "GET", re: USERS, status: () => (fail ? 500 : 200), reply: () => (fail ? { detail: "The team could not be read just now." } : ok({ users: MEMBERS })) });
      await page.goto(`${env.base}/team/`, { waitUntil: "networkidle" });
      const unread = page.locator("[data-team-unread]");
      await unread.waitFor();
      assert.match(await unread.innerText(), /could not be read[\s\S]*not the same as there being no team members/);
      assert.equal(await page.getByText("No team members yet").count(), 0);
      const tiles = await page.locator("main .grid p.text-lg").allInnerTexts();
      assert.ok(tiles.length === 4 && tiles.every((t) => t.trim() === "—"), `the tiles read ${JSON.stringify(tiles)} after a failed read`);
      assert.doesNotMatch(await page.locator("main .grid").first().innerText(), /\b0 active\b/, "a tile counts the active members after a failed read");
      assert.equal(await page.getByRole("button", { name: /Invite Member/ }).count(), 1, "a Partner is not offered Invite Member");
      // And the list comes back when asked again.
      fail = false;
      await unread.getByRole("button", { name: "Try again" }).click();
      await page.getByText("asha@firm.example").waitFor();
      assert.equal(await unread.count(), 0);
    },
  },
];
