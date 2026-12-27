/**
 * AN EMPLOYEE'S PAPERS ARE KEPT, OPENED AND DELETED FROM THE EMPLOYEE'S OWN PANEL (POST-A-736), driven in a browser against a stand-in server.
 *
 *   1. a file cannot be chosen until its kind is; it is sent with its kind and name and is on the list the server answers; opening it asks for a link of its
 *      own; deleting it asks first and says the file goes;
 *   2. a member who may only read payroll sees and opens a paper and is offered nothing to change;
 *   3. a refusal is the server's words and the paper is not shown as kept.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { openEmployeeDrawer } from "../scenarios/dates.mjs";

export const group = "employee-papers";

const KINDS = [{ key: "appointment_letter", words: "Appointment letter" }, { key: "identity_proof", words: "Proof of identity" }];
const PAN = { id: "p-1", kind: "identity_proof", kind_words: "Proof of identity", name: "PAN card", size: 20, added_at: "2026-12-26T06:00:00Z" };
const FILE = { name: "asha-pan.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n") };

async function papersOf(env, { papers = [], permissions, refusal } = {}) {
  const { page, stub } = env;
  const sent = [];
  let kept = [...papers];
  if (permissions) stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Manager", permissions }) });
  stub.route({ method: "GET", re: /employee-papers\/emp-1$/, reply: () => ok({ papers: kept, kinds: KINDS }) });
  stub.route({ method: "POST", re: /employee-papers\/emp-1$/, status: () => (refusal ? 422 : 200), reply: (_r, raw) => {
    sent.push(["add", String(raw)]);
    if (refusal) return { detail: refusal };
    kept = [PAN];
    return ok({ papers: kept, kinds: KINDS });
  } });
  stub.route({ method: "GET", re: /employee-papers\/emp-1\/p-1\/download-url$/, reply: () => { sent.push(["open"]); return ok({ download_url: `${env.base}/a-link-of-its-own` }); } });
  stub.route({ method: "POST", re: /employee-papers\/emp-1\/p-1\/remove$/, reply: () => { sent.push(["delete"]); kept = []; return ok({ papers: kept, kinds: KINDS }); } });
  // The shared opener signs a Partner in; a scenario with its own permissions keeps them.
  const quiet = new Proxy(stub, { get: (t, k) => (k === "route" ? (r) => (permissions && /identity/.test(String(r.re)) ? undefined : t.route(r)) : t[k]) });
  await openEmployeeDrawer(null)({ ...env, page, at: env.at, stub: quiet });
  await page.getByRole("button", { name: "Papers", exact: true }).click();
  return sent;
}

export const scenarios = [
  {
    id: "a-paper-is-kept-opened-and-deleted",
    title: "Payroll > an employee > Papers: a kind, a file, a link of its own, and a delete that says the file goes",
    async run(env) {
      const { page } = env;
      const sent = await papersOf(env);
      await page.getByText("No papers kept").waitFor();
      const file = page.locator('input[type="file"]');
      assert.equal(await file.isDisabled(), true, "a file can be chosen before saying what it is");
      await page.getByLabel("What it is").selectOption("identity_proof");
      await page.getByLabel("Name (optional)").fill("PAN card");
      await file.setInputFiles(FILE);
      const row = page.locator('[data-paper="p-1"]');
      await row.getByText("Proof of identity, added 26 Dec 2026").waitFor();
      assert.match(sent[0][1], /name="kind"[\s\S]*identity_proof/);
      assert.match(sent[0][1], /name="name"[\s\S]*PAN card/);
      assert.match(sent[0][1], /filename="asha-pan\.pdf"/);
      const [opened] = await Promise.all([page.waitForEvent("popup"), row.getByRole("button", { name: "Open PAN card" }).click()]);
      await opened.close();
      await row.getByRole("button", { name: "Delete PAN card" }).click();
      const ask = page.getByRole("alertdialog");
      await ask.getByText("It is kept nowhere else, so the file is deleted.").waitFor();
      assert.equal(sent.length, 2, "it was deleted before the question was answered");
      await ask.getByRole("button", { name: "Delete" }).click();
      await page.getByText("No papers kept").waitFor();
      assert.deepEqual(sent.slice(1), [["open"], ["delete"]]);
    },
  },
  {
    id: "a-reader-opens-a-paper-and-changes-none",
    title: "Payroll > an employee > Papers: somebody who may only read payroll is offered nothing to change",
    async run(env) {
      const { page } = env;
      await papersOf(env, { papers: [PAN], permissions: { payroll: ["read"], client: ["read"] } });
      await page.locator('[data-paper="p-1"]').getByRole("button", { name: "Open PAN card" }).waitFor();
      assert.equal(await page.getByRole("button", { name: "Delete PAN card" }).count(), 0);
      assert.equal(await page.locator('input[type="file"]').count(), 0);
    },
  },
  {
    id: "a-refused-paper-is-said-and-not-shown",
    title: "Payroll > an employee > Papers: a refusal is the server's words, and nothing is listed",
    async run(env) {
      const { page } = env;
      const sent = await papersOf(env, { refusal: "An employee's record keeps at most 20 papers. Take one off first." });
      await page.getByLabel("What it is").selectOption("appointment_letter");
      await page.locator('input[type="file"]').setInputFiles(FILE);
      await page.getByText("An employee's record keeps at most 20 papers. Take one off first.").waitFor();
      await until(async () => sent.length === 1, "the one try");
      assert.equal(await page.locator("[data-paper]").count(), 0);
    },
  },
];
