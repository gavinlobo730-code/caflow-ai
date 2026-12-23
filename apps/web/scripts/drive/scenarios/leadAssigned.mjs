/**
 * WHO A LEAD IS WITH, AND THE TWO EMPTY LISTS THAT OFFER THEIR FIRST STEP (POST-B-035, POST-B-284), driven in a browser.
 *
 * Against a stubbed server, in Chromium:
 *
 *   1. a Partner assigns a lead on its form: the server is sent the member's SIGN-IN id, and the card then names the member;
 *   2. a Manager gives a lead to somebody else and the server says it is no longer theirs: it leaves their board, and the screen says where it went;
 *   3. clearing the member sends an empty value, not silence, so the lead is with nobody;
 *   4. an empty list of loans, deposits and report schedules offers its first step to a person who may take it and to nobody else.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW, FAKE_USERS_ROW } from "../fixtures.mjs";
import { ok } from "../stub.mjs";

export const group = "lead-assigned";

const MEMBERS = [
  { id: "u-anita", auth_user_id: "a-anita", firm_id: "f1", full_name: "Anita Rao", email: "anita@f.test", role: "Manager", is_active: true },
  { id: "u-dev", auth_user_id: "a-dev", firm_id: "f1", full_name: "Dev Shah", email: "dev@f.test", role: "Executive", is_active: true },
  { id: "u-new", auth_user_id: null, firm_id: "f1", full_name: "Not Joined", email: "new@f.test", role: "Executive", is_active: true },
];
const LEAD = { id: "lead-1", company_name: "Iyer Textiles", contact_name: "Meera Iyer", phone: "9820012345", email: null, source: "referral",
  stage: "Lead", estimated_value_paise: 500000, notes: null, assigned_to: "a-anita", created_at: "2026-10-01T05:00:00Z" };

async function atThePipeline(env, { role, yours = true, lead = LEAD } = {}) {
  const { page, stub } = env;
  const sent = [];
  if (role) stub.signInAs(role);
  stub.route({ method: "GET", re: /api\/lifecycle\/leads\?/, reply: () => ok({ leads: [lead], returned: 1, has_more: false, limit: 500, max_limit: 500 }) });
  stub.route({ method: "PATCH", re: /api\/lifecycle\/leads\/lead-1$/, reply: (req, body) => {
    sent.push(JSON.parse(body));
    return ok({ ...lead, ...JSON.parse(body), yours });
  } });
  stub.setTable("users", [{ ...FAKE_USERS_ROW, role: role ?? "Partner" }, ...MEMBERS]);
  await page.goto(`${env.base}/pipeline/`, { waitUntil: "networkidle" });
  await page.getByText("Iyer Textiles", { exact: true }).waitFor();
  return sent;
}

async function openTheLead(page) {
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Edit Lead" });
  await dialog.waitFor();
  return { dialog, who: dialog.getByLabel("Assigned to", { exact: true }) };
}

export const scenarios = [
  {
    id: "a-partner-assigns-a-lead-and-the-card-names-the-member",
    title: "Assigned to: the member's sign-in id is sent; the card names them; somebody who has not joined is not offered",
    async run(env) {
      const { page } = env;
      const sent = await atThePipeline(env);
      await page.getByText("Anita Rao", { exact: true }).waitFor();
      const { dialog, who } = await openTheLead(page);
      assert.equal(await who.inputValue(), "a-anita");
      assert.deepEqual(await who.locator("option").allTextContents(), ["Nobody yet", FAKE_USERS_ROW.full_name, "Anita Rao", "Dev Shah"]);
      await dialog.getByText("A lead is seen by the member it is assigned to, the member who added it, and the Partners.").waitFor();
      await who.selectOption({ label: "Dev Shah" });
      await dialog.getByRole("button", { name: "Save Changes" }).click();
      await dialog.waitFor({ state: "detached" });
      assert.equal(sent.length, 1);
      assert.equal(sent[0].assigned_to, "a-dev");
      await page.getByText("Dev Shah", { exact: true }).waitFor();
    },
  },
  {
    id: "a-lead-given-away-leaves-the-list-and-says-where-it-went",
    title: "a Manager gives a lead away: it leaves their board and the screen names who has it",
    async run(env) {
      const { page } = env;
      await atThePipeline(env, { role: "Manager", yours: false });
      await page.getByText("The prospects assigned to you and the ones you added. A Partner sees them all.").waitFor();
      const { dialog, who } = await openTheLead(page);
      await who.selectOption({ label: "Dev Shah" });
      await dialog.getByRole("button", { name: "Save Changes" }).click();
      await page.getByText("It is with Dev Shah now, so it has left your list.").first().waitFor();
      assert.equal(await page.getByText("Iyer Textiles", { exact: true }).count(), 0);
    },
  },
  {
    id: "a-lead-can-be-with-nobody",
    title: "Nobody yet: an empty value is sent, so the server clears it",
    async run(env) {
      const { page } = env;
      const sent = await atThePipeline(env);
      const { dialog, who } = await openTheLead(page);
      await who.selectOption({ label: "Nobody yet" });
      await dialog.getByRole("button", { name: "Save Changes" }).click();
      await dialog.waitFor({ state: "detached" });
      assert.ok("assigned_to" in sent[0] && sent[0].assigned_to === null, JSON.stringify(sent[0]));
    },
  },
  ...[["Partner", 1], ["Reviewer", 0]].map(([role, offered]) => ({
    id: `an-empty-list-offers-its-first-step-to-${role.toLowerCase()}`,
    title: `loans, deposits and report schedules, all empty, for a ${role}: ${offered ? "the first step is offered in the list" : "no create button anywhere"}`,
    async run(env) {
      const { page, stub } = env;
      // A Reviewer opens neither screen until a Partner ticks it, and a tick to read is not a tick to add.
      stub.signInAs(role, role === "Reviewer" ? { grant: ["accounting:read", "report:read"] } : {});
      stub.route({ method: "GET", re: /\/api\/scheduled-reports\/kinds/, reply: () => ok({ kinds: [{ kind: "profit_loss", label: "Profit and loss", available: true }],
        frequencies: ["monthly"], min_day: 1, max_day: 28, max_recipients: 5, how_it_works: "", mail: { enabled: false, sentence: null } }) });
      stub.route({ method: "GET", re: /\/api\/accounting\/loans$/, reply: () => ok({ loans: [] }) });
      stub.route({ method: "GET", re: /\/api\/accounting\/fixed-deposits$/, reply: () => ok({ deposits: [] }) });
      stub.route({ method: "GET", re: /\/api\/scheduled-reports\/schedules/, reply: () => ok({ schedules: [] }) });
      stub.setTable("clients", [{ ...CLIENT_ROW, id: CLIENT_ID }]);
      await page.goto(`${env.base}/accounting/loans/`, { waitUntil: "networkidle" });
      await page.getByText("No loans recorded yet").waitFor();
      assert.equal(await page.getByRole("button", { name: "Add Loan", exact: true }).count(), offered * 2);
      if (offered) {
        await page.getByRole("button", { name: "Add Loan", exact: true }).last().click();
        await page.getByRole("dialog").waitFor();
      }
      await page.goto(`${env.base}/settings/scheduled-reports/`, { waitUntil: "networkidle" });
      await page.getByText("No schedules yet").waitFor();
      assert.equal(await page.getByRole("button", { name: "New Schedule", exact: true }).count(), offered * 2);
    },
  })),
];
