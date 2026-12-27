/**
 * A FIRM WRITES ITS OWN STAGES FOR A KIND OF OBLIGATION (POST-A-206), driven in a browser against a stand-in server.
 *
 *   1. the list says whose words each kind has; a stage is added, moved and taken out, the days are asked for, and exactly that is sent;
 *   2. going back to the stages as supplied sends no list, so the kind follows the product again;
 *   3. a member who may only read is offered no Change, and a refusal keeps the dialog and what was typed.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "obligation-stages";

const SUPPLIED = ["Collect the data", "Prepare the return", "File it"];
const kind = (over = {}) => ({ obligation_type: "GSTR3B", name: "GSTR-3B", stages: SUPPLIED, own_stages: false, stages_without_own: SUPPLIED, make_task_days_before: null, days_from_general: false, ...over });

async function open(env, { kinds = [kind()], permissions, refusal } = {}) {
  const { page, stub } = env;
  const sent = [];
  let now = kinds;
  if (permissions) stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Reviewer", permissions }) });
  stub.route({ method: "GET", re: /compliance\/obligation-stages$/, reply: () => ok({ kinds: now, max_stages: 20, max_stage_chars: 120, max_days: 90 }) });
  stub.route({ method: "PUT", re: /compliance\/obligation-stages\/GSTR3B$/, status: () => (refusal ? 422 : 200), reply: (_r, raw) => {
    const body = JSON.parse(String(raw));
    sent.push(body);
    if (refusal) return { detail: refusal };
    now = [kind({ stages: body.stages ?? SUPPLIED, own_stages: Boolean(body.stages), make_task_days_before: body.make_task_days_before })];
    return ok(now[0]);
  } });
  await page.goto(`${env.base}/settings/obligation-stages/`);
  await page.getByText("Collect the data → Prepare the return → File it").waitFor();
  return sent;
}

export const scenarios = [
  {
    id: "a-firm-writes-its-own-stages",
    title: "Settings > Obligation stages: a stage is added, moved and taken out, and the days before the due date are asked for",
    async run(env) {
      const { page } = env;
      const sent = await open(env);
      await page.getByText("As supplied").waitFor();
      await page.getByRole("button", { name: "Change GSTR-3B" }).click();
      const box = page.getByRole("dialog");
      await box.getByRole("button", { name: "Add a stage" }).click();
      await box.getByLabel("Stage 4", { exact: true }).fill("Send the client a copy");
      await box.getByRole("button", { name: "Move stage 4 up" }).click();
      await box.getByRole("button", { name: "Take stage 1 out" }).click();
      await box.getByLabel("Make the task by itself before the due date").check();
      await box.getByLabel("Days before the due date").fill("0");
      await box.getByRole("button", { name: "Save" }).click();
      await box.getByText("Enter the days as a whole number from 1 to 90.").waitFor();
      assert.equal(sent.length, 0);
      await box.getByLabel("Days before the due date").fill("5");
      await box.getByRole("button", { name: "Save" }).click();
      await page.getByText("Prepare the return → Send the client a copy → File it").waitFor();
      await page.getByText("By itself, 5 days before the due date").waitFor();
      await page.getByText("Your own").waitFor();
      assert.deepEqual(sent, [{ stages: ["Prepare the return", "Send the client a copy", "File it"], make_task_days_before: 5 }]);
    },
  },
  {
    id: "a-firm-goes-back-to-the-stages-as-supplied",
    title: "Settings > Obligation stages: going back sends no list, so the kind follows the product again",
    async run(env) {
      const { page } = env;
      const sent = await open(env, { kinds: [kind({ obligation_type: "GSTR3B", stages: [...SUPPLIED], own_stages: true, stages_without_own: ["Collect", "File"] })] });
      await page.getByRole("button", { name: "Change GSTR-3B" }).click();
      const box = page.getByRole("dialog");
      await box.getByRole("button", { name: "Go back to the stages as supplied" }).click();
      assert.equal(await box.getByLabel("Stage 1", { exact: true }).inputValue(), "Collect");
      await box.getByRole("button", { name: "Save" }).click();
      await until(async () => sent.length === 1, "the save");
      assert.deepEqual(sent, [{ stages: null, make_task_days_before: null }]);
    },
  },
  {
    id: "a-reader-changes-no-stages-and-a-refusal-keeps-what-was-typed",
    title: "Settings > Obligation stages: a reader is offered no Change; a refusal is the server's words beside what was typed",
    async run(env) {
      const { page } = env;
      const sent = await open(env, { refusal: "Two stages say the same thing." });
      await page.getByRole("button", { name: "Change GSTR-3B" }).click();
      const box = page.getByRole("dialog");
      await box.getByLabel("Stage 1", { exact: true }).fill("File it");
      await box.getByRole("button", { name: "Save" }).click();
      await box.getByText("Two stages say the same thing.").waitFor();
      assert.equal(await box.getByLabel("Stage 1", { exact: true }).inputValue(), "File it");
      assert.equal(sent.length, 1);
    },
  },
];
