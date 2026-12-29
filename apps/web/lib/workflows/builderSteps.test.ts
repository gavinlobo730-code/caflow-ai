import { test } from "node:test";
import assert from "node:assert/strict";
import { blankStep, daysFromSaved, daysToSave, laterSteps, stepsFromSaved, stepsToSave, type DraftStep, type SavedStep } from "./builderSteps.ts";

const task = (title: string): SavedStep => ({ step_type: "action", name: title, config: { action_type: "create_task", params: { title, priority: "medium" } } });
const SAVED: SavedStep[] = [
  { step_type: "action", name: "Bank statement", config: { action_type: "request_document", params: { title: "Bank statement", description: "For November", due_in_days: 3 } } },
  { step_type: "delay", name: "Wait 72 hours", config: { delay_hours: 72 } },
  { step_type: "condition", name: "Check", config: { check: "document_is_awaited", otherwise: 4 } },
  { step_type: "action", name: "Reminder", config: { action_type: "email_client", params: { subject: "Reminder", message: "Dear {client}" } } },
  task("Reconcile"),
];

test("a workflow read into the builder and saved again is the workflow it was", () => {
  const { steps, unreadable } = stepsFromSaved(SAVED);
  assert.equal(unreadable, 0);
  const out = stepsToSave(steps, "manual");
  assert.ok("steps" in out);
  assert.deepEqual(out.steps.map(({ step_type, name, config }) => ({ step_type, name, config })), SAVED);
});

test("a check follows the step it names when the steps move, and one whose step is gone or earlier is said", () => {
  const { steps } = stepsFromSaved(SAVED);
  const moved = [steps[0], steps[1], steps[2], steps[4], steps[3]];
  const out = stepsToSave(moved, "manual");
  assert.ok("steps" in out);
  assert.equal(out.steps[2].config.otherwise, 3);
  const said = (list: typeof steps) => { const r = stepsToSave(list, "manual"); return "problem" in r ? r.problem : ""; };
  assert.equal(said(steps.slice(0, 4)), "Step 3: choose a later step for when it is not true.");
  assert.equal(said([steps[4], steps[2]]), "Step 2: choose a later step for when it is not true.");
  assert.deepEqual(laterSteps(steps, 2).map((l) => l.place), [4, 5]);
});

test("a step the builder has no box for is counted, and a box that cannot be read is named", () => {
  assert.equal(stepsFromSaved([{ step_type: "branch", name: "B" }, task("a")]).unreadable, 1);
  const said = (over: object, kind: string) => { const r = stepsToSave([{ ...blankStep(kind), ...over }], "manual"); return "problem" in r ? r.problem : ""; };
  assert.equal(said({}, "email_client"), "Step 1 needs a subject.");
  assert.equal(said({}, "check"), "Step 1: choose what to check.");
  assert.equal(said({ title: "PAN", dueInDays: "soon" }, "request_document"), "Step 1: the days to send it in cannot be read as a whole number.");
  assert.equal(said({ waitHours: "x" }, "delay"), "Step 1: the hours to wait cannot be read as a whole number.");
});

test("the days say only what their kind needs, and somebody who may not choose every client starts from none", () => {
  const all = daysFromSaved(null, true);
  assert.deepEqual(daysToSave(all), { every: "month", day: 1, hour: 9, clients: "all" });
  assert.deepEqual(daysToSave({ ...all, every: "week" }), { every: "week", weekday: "mon", hour: 9, clients: "all" });
  assert.deepEqual(daysToSave(daysFromSaved(null, false)), { every: "month", day: 1, hour: 9, clients: [] });
  assert.deepEqual(daysToSave(daysFromSaved({ every: "day", hour: 18, clients: ["c1"] }, true)), { every: "day", hour: 18, clients: ["c1"] });
});

test("an AI step says what it works on and who approves, and comes back as it was saved (POST-A-051)", () => {
  const ask = (kind: string, patch: Partial<DraftStep>) => stepsToSave([{ ...blankStep(kind), ...patch }], "manual");
  const cases: [string, Partial<DraftStep>, string][] = [
    ["ai_summary", {}, "say what to sum up"], ["ai_read_document", {}, "read the document as"], ["ai_client_message", {}, "what the message is for"],
    ["ai_client_message", { aiAbout: "other" }, "what the message should say"], ["ai_client_message", { aiAbout: "document_request", description: "x" }, "which document"],
    ["ai_client_message", { aiAbout: "document_request", description: "x", title: "PAN card", dueInDays: "soon" }, "whole number"],
  ];
  for (const [kind, patch, says] of cases) {
    const got = ask(kind, patch);
    assert.ok("problem" in got && got.problem.includes(says), `${kind}: ${JSON.stringify(got)}`);
  }
  const made = ask("ai_client_message", { aiAbout: "document_request", description: "Ask for it kindly", title: "PAN card", dueInDays: "5", approverRole: "Manager" });
  assert.ok("steps" in made);
  assert.deepEqual(made.steps[0], { step_order: 0, step_type: "action", name: "Ask the client for: PAN card",
    config: { action_type: "ai_client_message", params: { purpose: "document_request", approver_role: "Manager", about: "Ask for it kindly", title: "PAN card", due_in_days: 5 } } });
  const { steps, unreadable } = stepsFromSaved(made.steps);
  assert.equal(unreadable, 0);
  assert.deepEqual(stepsToSave(steps, "manual"), made);
});
