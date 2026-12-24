/**
 * MY PRACTICE IS ONE WORKSPACE: THE FIRM'S OWN BOOKS AND THE SCREENS ABOUT RUNNING THE PRACTICE, IN THE CLIENT WORKSPACE'S FRAME
 * (POST-A-532), driven in a browser.
 *
 * Against a stubbed server, in Chromium:
 *
 *   1. a fixed practice screen (Billing Schedules) stands in the workspace's side menu and not the firm's: its card says "My practice", the way
 *      out is the dashboard and not the client list, there is no client switcher, and the menu lists the firm's books (each row opening the
 *      practice's own client workspace) and the practice's screens, with the open screen marked and without the sections the practice does not have;
 *   2. the practice's own client workspace says "My practice" too, opens on the same list as tiles, and asks for no health score;
 *   3. a practice that is not set up says so in the books group and points at Practice home, and a read that failed says
 *      the books could not be read; neither draws a row that leads nowhere, and the practice's screens stay listed;
 *   4. the dashboard's first-day card draws a second list for a Partner, "Your own firm", whose steps open My practice
 *      (POST-A-533); with no such list sent, a firm that has done its four steps sees no card;
 *   5. an ordinary client is untouched: its name is the switcher and the way out is the client list.
 *
 * The bar across the top is the firm's on every one of them (the shell was rebuilt on 9 and 10 December 2026, POST-A-679): what makes a screen the
 * practice's is the side menu, so that is what is read here (restated 24-12-2026, POST-A-755).
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ROW } from "../fixtures.mjs";

export const group = "my-practice";

const PRACTICE = /\/api\/practice$/;
const HEALTH = /\/api\/health\//;
/** The side menu a laptop draws. */
const menu = (page) => page.locator("aside[data-side-menu]").first();
/** The practice's list as the side menu draws it, and as the front door of the practice's own workspace draws it. */
const menuList = (page) => menu(page).locator("[data-practice-modules]");
const tiles = (page) => page.locator("main [data-practice-modules]");
const booksGroup = (page) => menuList(page).getByRole("group", { name: "Your firm's books" });
const runningGroup = (page) => menuList(page).getByRole("group", { name: "Running the practice" });

function practiceIs(env, data, extra = {}) {
  env.stub.route({ method: "GET", re: PRACTICE, reply: () => ok(data), ...extra });
}

export const scenarios = [
  {
    id: "a-practice-screen-wears-the-workspace-frame",
    title: "Billing Schedules stands in My practice: the menu's card, the way out, the firm's books and the practice's screens",
    async run(env) {
      const { page } = env;
      practiceIs(env, { internal_client_id: env.clientId, provisioned: true, firm_has_pan: true, can_provision: false, identity: null, entity_types: [] });
      await page.goto(`${env.base}/practice/billing/`, { waitUntil: "networkidle" });
      await page.locator("[data-my-practice]").waitFor();
      assert.match(await menu(page).locator("[data-client-card]").innerText(), /My practice/);
      assert.equal(await menu(page).getByRole("link", { name: "Dashboard", exact: true }).getAttribute("href"), "/");
      assert.equal(await menu(page).getByRole("link", { name: "All clients", exact: true }).count(), 0, "the practice's way out is the client list");
      assert.equal(await menu(page).locator("[data-client-card] button").count(), 0, "the practice's card offers to switch client");
      const books = booksGroup(page);
      await until(async () => (await books.getByRole("link").count()) > 5, "the books' rows");
      assert.equal(await books.getByRole("link", { name: "Accounting", exact: true }).getAttribute("href"), `/clients/${env.clientId}/accounting/`);
      assert.equal(await books.getByRole("link", { name: "Bank", exact: true }).getAttribute("href"), `/clients/${env.clientId}/bank/`);
      // The firm's own staff payroll runs here (POST-A-532, second part).
      assert.equal(await books.getByRole("link", { name: "Payroll", exact: true }).getAttribute("href"), `/clients/${env.clientId}/payroll/`);
      for (const gone of ["Portal", "Lifecycle", "Health", "Knowledge", "Instructions"]) {
        assert.equal(await books.getByRole("link", { name: gone, exact: true }).count(), 0, `${gone} is offered for the practice`);
      }
      const here = runningGroup(page).getByRole("link", { name: "Billing Schedules", exact: true });
      assert.equal(await here.getAttribute("aria-current"), "page", "the open screen is not marked");
      assert.equal(await runningGroup(page).getByRole("link", { name: "Collections", exact: true }).getAttribute("href"), "/practice/collections/");
      assert.equal(await menuList(page).locator('[aria-current="page"]').count(), 1, "more than the open screen is marked");
      // The firm's people are the Team menu's and are not listed twice. Hours are recorded by everybody, in Work.
      for (const elsewhere of ["Assignments", "Approvals", "Time Tracking"]) {
        assert.equal(await menuList(page).getByRole("link", { name: elsewhere, exact: true }).count(), 0, `${elsewhere} is listed in My practice as well`);
      }
    },
  },
  {
    id: "the-practices-own-workspace-says-my-practice",
    title: "the practice's client workspace: the menu says My practice, the front door is the same list as tiles, no health score is asked for",
    async run(env) {
      const { page } = env;
      env.stub.setTable("clients", [{ ...CLIENT_ROW, client_name: "Sharma & Co", is_internal: true }]);
      const asked = [];
      page.on("request", (r) => { if (HEALTH.test(r.url())) asked.push(r.url()); });
      await page.goto(`${env.base}/clients/${env.clientId}/`, { waitUntil: "networkidle" });
      await page.locator("[data-my-practice]").waitFor();
      assert.match(await page.locator("[data-my-practice]").innerText(), /My practice\s*Sharma & Co/);
      assert.equal(await menu(page).getByRole("link", { name: "Dashboard", exact: true }).getAttribute("href"), "/");
      // The front door is the practice's own list, drawn in the page as tiles.
      await tiles(page).waitFor();
      assert.equal(await tiles(page).getByRole("link", { name: "Revenue", exact: true }).getAttribute("href"), "/practice/revenue/");
      assert.equal(await tiles(page).getByRole("link", { name: "Sales", exact: true }).getAttribute("href"), `/clients/${env.clientId}/sales/`);
      assert.equal(await tiles(page).getByRole("link", { name: "Health", exact: true }).count(), 0);
      await page.waitForTimeout(600);
      assert.deepEqual(asked, [], "a health score was asked for the practice, which is left out of scoring");
    },
  },
  {
    id: "a-manager-on-a-my-practice-address-is-not-offered-its-list-in-the-side-menu",
    title: "a Manager on a My practice address is told it is a Partner's, and the side menu offers Home's list and not My practice's (POST-A-753)",
    async run(env) {
      const { page, stub } = env;
      stub.signInAs("Manager");
      for (const address of ["/practice/", "/practice/revenue/", "/executive-dashboard/"]) {
        await page.goto(`${env.base}${address}`, { waitUntil: "networkidle" });
        const side = page.locator("aside[data-side-menu]").first();
        if (address !== "/executive-dashboard/") await page.getByText("Partner access only").first().waitFor();
        await until(async () => (await side.innerText()).length > 0, `the side menu on ${address}`);
        assert.doesNotMatch(await side.innerText(), /Your own firm: books, billing and revenue/, `${address}: My practice's list is offered to a Manager`);
        assert.equal(await side.getByRole("link", { name: "Collections", exact: true }).count(), 0, `${address}: a My practice link is offered`);
      }
    },
  },
  {
    id: "a-practice-not-set-up-or-unread-draws-no-dead-tile",
    title: "not set up: the books group says so and points at Practice home; unread: it says it could not be read; the practice's screens stay",
    async run(env) {
      const { page } = env;
      practiceIs(env, { internal_client_id: null, provisioned: false, firm_has_pan: false, can_provision: false, identity: null, entity_types: [] });
      await page.goto(`${env.base}/practice/revenue/`, { waitUntil: "networkidle" });
      await page.locator("[data-my-practice]").waitFor();
      const books = booksGroup(page);
      await until(async () => /not set up yet/.test(await books.innerText()), "the not-set-up sentence");
      assert.equal(await books.getByRole("link").count(), 1, "a row is drawn with no practice to open");
      assert.equal(await books.getByRole("link", { name: "Open Practice home" }).getAttribute("href"), "/practice/");
      const screens = await runningGroup(page).getByRole("link").count();
      assert.ok(screens > 5, `only ${screens} of the practice's screens are listed`);
      // A read that failed is not "not set up".
      env.stub.route({ method: "GET", re: PRACTICE, ...refuse("Not just now.", 503) });
      await page.goto(`${env.base}/practice/revenue/`, { waitUntil: "networkidle" });
      await until(async () => /could not be read/.test(await books.innerText()), "the could-not-be-read sentence");
      assert.doesNotMatch(await books.innerText(), /not set up/);
      assert.equal(await books.getByRole("link").count(), 0);
      assert.equal(await runningGroup(page).getByRole("link").count(), screens, "the practice's screens went with its books");
    },
  },
  {
    id: "the-first-day-card-walks-a-partner-through-the-firms-own-practice",
    title: "the dashboard's first-day card draws a second list, Your own firm, whose steps open My practice; with no practice list sent the card is the four steps it was",
    async run(env) {
      const { page } = env;
      const step = (id, title, done) => ({ id, title, why: "Why this matters.", done, done_at: null });
      const clients = [step("first_client", "Add your first client", true), step("first_invoice", "Raise your first invoice", true),
        step("first_statement", "Import a bank statement", true), step("invite_colleague", "Invite a colleague", true)];
      const firstRun = (practice) => ({
        steps: clients, total: 4, done_count: 4, complete: true, next_step: null, unreadable: [], dismissed: false,
        visible: practice !== null, minutes_to_first_invoice: 12, practice,
      });
      const ownFirm = {
        steps: [step("practice_identity", "Check your own firm's details", true), step("practice_books", "Start your own firm's books", false),
          step("practice_statement", "Import your firm's own bank statement", null), step("practice_fee_bill", "Raise your first fee bill", false)],
        total: 4, done_count: 1, complete: false, next_step: "practice_books", unreadable: ["practice_statement"], client_id: env.clientId,
      };
      let sent = ownFirm;
      env.stub.route({ method: "GET", re: /\/api\/onboarding\/status/, reply: () => ok({ checks: {}, score: 0, total: 0, first_run: firstRun(sent) }) });
      await page.goto(`${env.base}/`, { waitUntil: "networkidle" });
      const card = page.locator("[data-first-run]");
      await card.waitFor();
      // Both lists are counted: four client steps done and one of the practice's four.
      assert.match(await card.innerText(), /5 of 8 done/);
      const own = card.locator("[data-first-run-practice]");
      assert.match(await own.innerText(), /Your own firm/);
      assert.equal(await own.locator("li").count(), 4);
      assert.equal(await own.locator('li[data-step="practice_statement"]').getAttribute("data-done"), "unknown");
      // The practice's next step is the one to start with, since the clients' list has none left.
      const books = own.locator('li[data-step="practice_books"]').getByRole("link");
      assert.match(await books.innerText(), /Start here/);
      assert.equal(await books.getAttribute("href"), `/clients/${env.clientId}/accounting/?tab=opening-balances`);
      assert.equal(await own.locator('li[data-step="practice_fee_bill"]').getByRole("link").getAttribute("href"), "/practice/billing/");
      assert.equal(await own.locator('li[data-step="practice_identity"]').getByRole("link").count(), 0, "a step that is done still offers its link");
      // Somebody who is sent no practice list (a Manager) and has done the four steps sees no card at all.
      sent = null;
      await page.goto(`${env.base}/`, { waitUntil: "networkidle" });
      await page.waitForTimeout(600);
      assert.equal(await page.locator("[data-first-run]").count(), 0);
    },
  },
  {
    id: "an-ordinary-client-is-untouched",
    title: "a client that is not the practice keeps its switcher, its way out to the client list and its own grid",
    async run(env) {
      const { page } = env;
      await page.goto(`${env.base}/clients/${env.clientId}/`, { waitUntil: "networkidle" });
      const out = menu(page).getByRole("link", { name: "All clients", exact: true });
      await out.waitFor();
      assert.match(await out.getAttribute("href"), /^\/clients\/?$/);
      assert.equal(await page.locator("[data-my-practice]").count(), 0);
      assert.equal(await page.locator("[data-practice-modules]").count(), 0, "an ordinary client was given the practice's list");
      assert.match(await menu(page).locator("[data-client-card] button").first().innerText(), /Acme Traders Pvt Ltd/);
    },
  },
];
