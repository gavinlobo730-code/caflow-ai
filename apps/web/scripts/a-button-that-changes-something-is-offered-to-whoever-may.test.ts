// POST-A-447. Every screen was opened as a Manager, an Executive and a Reviewer on a full copy of the product, and the buttons each was offered were read off
// the page. These were offered to somebody the server then refused. Each row names the button, the condition it is drawn under and the route it calls, and the
// pair is read off the route's own source, so a route that changes what it asks fails here until the button follows. The return, posting and record deletes
// that POST-A-455 gated are in `a-filing-or-books-button-asks-what-its-route-asks.test.ts`.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { gatedBy, gatePair, routePair } from "./buttonGates.ts";

const WEB = join(import.meta.dirname, "..");
const read = (...p: string[]) => readFileSync(join(WEB, ...p), "utf8");
const router = (name: string) => readFileSync(join(WEB, "..", "api", "routers", name), "utf8");
const C = ["app", "clients", "[id]"];

type Row = { what: string; file: string[]; anchor: string; gate: string; nth?: number; route: [string, string, string] };
const ROWS: Row[] = [
  { what: "New Task", file: ["app", "tasks", "page.tsx"], anchor: "onClick={() => setModalOpen(true)}", gate: "mayWriteTasks", route: ["tasks.py", "post", ""] },
  { what: "a task's Edit", file: ["app", "tasks", "page.tsx"], anchor: "onClick={() => setEditing(true)}", gate: "mayWriteTasks", route: ["tasks.py", "patch", "/{task_id}"] },
  { what: "a task's Delete", file: ["app", "tasks", "page.tsx"], anchor: "onClick={() => handleDelete(t.id)}", gate: "mayDeleteTasks", route: ["tasks.py", "delete", "/{task_id}"] },
  { what: "moving the open task", file: ["app", "tasks", "page.tsx"], anchor: "<span>Move {detailTask.title", gate: "mayWriteTasks", route: ["tasks.py", "patch", "/{task_id}"] },
  { what: "a blocking task's removal", file: ["app", "tasks", "page.tsx"], anchor: "onClick={() => handleRemove(d.id)}", gate: "mayWriteTasks", route: ["task_extras.py", "delete", "/{task_id}/dependencies/{dependency_id}"] },
  { what: "a blocking task's adding", file: ["app", "tasks", "page.tsx"], anchor: "onClick={handleAdd}", gate: "mayWriteTasks", route: ["task_extras.py", "post", "/{task_id}/dependencies"] },
  { what: "a client's New task", file: [...C, "tasks", "page.tsx"], anchor: "onClick={() => setModalOpen(true)}", gate: "mayWriteTasks", route: ["tasks.py", "post", ""] },
  { what: "a client task's next step", file: [...C, "tasks", "page.tsx"], anchor: "onClick={() => advance(t)}", gate: "mayWriteTasks", route: ["tasks.py", "patch", "/{task_id}"] },
  { what: "New Template", file: ["app", "tasks", "templates", "page.tsx"], anchor: `<Button onClick={openCreate} size="sm"`, gate: "mayWriteTasks", route: ["task_templates.py", "post", ""] },
  { what: "Mark Filed on the deadline list", file: ["app", "deadlines", "page.tsx"], anchor: "setMarkFiled({ id: r.id", gate: "mayMarkFiled", route: ["compliance_ops.py", "post", "/obligations/{record_id}/mark-filed"] },
  { what: "Mark Filed on a client's obligations", file: [...C, "compliance", "page.tsx"], anchor: "setMarkFiled({ id: c.id", gate: "mayMarkFiled", route: ["compliance_ops.py", "post", "/obligations/{record_id}/mark-filed"] },
  { what: "Mark Filed on the chosen obligations", file: [...C, "compliance", "page.tsx"], anchor: "setBulkPromptOpen(true); }}", gate: "mayMarkFiled", route: ["compliance_ops.py", "post", "/obligations/{record_id}/mark-filed"] },
  { what: "Mark as Filed on the GST tracker", file: ["app", "gst", "page.tsx"], anchor: "onClick={() => openMarkFiledModal(f)}", gate: "mayMarkFiled", route: ["compliance.py", "patch", "/calendar/{record_id}/filed"] },
  { what: "Mark Filed on the income tax tracker", file: ["app", "income-tax", "page.tsx"], anchor: "setFiledModal({ entry });", gate: "mayMarkFiled", route: ["compliance.py", "patch", "/calendar/{record_id}/filed"] },
  { what: "Import CSV of deductions", file: ["app", "tds", "page.tsx"], anchor: `onClick={() => setShowImport(true)}`, gate: "canTie", route: ["tds_workspace.py", "post", "/deductions"] },
  { what: "Add Deduction", file: ["app", "tds", "page.tsx"], anchor: `onClick={() => setShowAddDeduction(true)}`, gate: "canTie", route: ["tds_workspace.py", "post", "/deductions"] },
  { what: "Add Audit", file: ["components", "tax", "TaxAuditTracker.tsx"], anchor: `<Button size="sm" onClick={() => setShowAdd(true)}>`, gate: "mayWork", route: ["tax_audits.py", "post", ""] },
  { what: "a tax audit's Edit", file: ["components", "tax", "TaxAuditTracker.tsx"], anchor: "onClick={() => setEditAudit(a)}", gate: "mayWork", route: ["tax_audits.py", "patch", "/{audit_id}"] },
  { what: "Recalculate All", file: ["app", "health", "page.tsx"], anchor: "onClick={handleRecalculateAll}", gate: "mayScore", route: ["health.py", "post", "/recalculate-all"] },
  { what: "Recalculate one client", file: [...C, "health", "page.tsx"], anchor: "onClick={handleRecalculate}", gate: "mayScore", route: ["health.py", "post", "/scores/{client_id}/calculate"] },
  { what: "Add Override", file: [...C, "health", "page.tsx"], anchor: "setOverrideModal(true); }}", gate: "mayScore", route: ["health.py", "post", "/scores/{client_id}/override"] },
  { what: "an override's Remove", file: [...C, "health", "page.tsx"], anchor: "onClick={() => handleRemoveOverride(o.id)}", gate: "mayScore", route: ["health.py", "delete", "/overrides/{override_id}"] },
  { what: "Add Override on the firm's screen", file: ["app", "health", "[client_id]", "HealthDetailClient.tsx"], anchor: "setOverrideModalOpen(true);", gate: "mayScore", route: ["health.py", "post", "/scores/{client_id}/override"] },
  { what: "New Onboarding", file: [...C, "lifecycle", "page.tsx"], anchor: "onClick={handleCreateWorkflow}", gate: "mayRun", route: ["lifecycle.py", "post", "/onboarding"] },
  { what: "Add Renewal", file: [...C, "lifecycle", "page.tsx"], anchor: "setRenewalModal(true); }}", gate: "mayRun", route: ["lifecycle.py", "post", "/renewals"] },
  { what: "an onboarding step's Mark Done", file: [...C, "lifecycle", "page.tsx"], anchor: `onClick={() => handleUpdateTask(wf.id, task.id, "done")}`, gate: "mayRun", route: ["lifecycle.py", "patch", "/onboarding/{workflow_id}/tasks/{task_id}"] },
  { what: "Upload Document on a client", file: [...C, "documents", "page.tsx"], anchor: "setShowUploadModal(true); setUploadError(null);", gate: "mayWriteDocument", route: ["client_documents.py", "post", "/upload"] },
  { what: "Upload Document in the vault", file: ["app", "clients", "documents", "page.tsx"], anchor: "onClick={() => setShowUpload(true)}", gate: "mayWriteDocument", route: ["client_documents.py", "post", "/upload"] },
  { what: "Upload one now", file: ["app", "clients", "documents", "page.tsx"], anchor: "onClick={() => setShowUpload(true)}", gate: "mayWriteDocument", nth: 1, route: ["client_documents.py", "post", "/upload"] },
  { what: "Link Entity and Detect Matches", file: [...C, "relationships", "page.tsx"], anchor: "onClick={handleDetectMatches}", gate: "mayChange", route: ["relationships.py", "post", "/cross-client-matches/detect"] },
  { what: "a role's Remove", file: [...C, "relationships", "page.tsx"], anchor: "onClick={() => handleRemoveRole(r.id)}", gate: "mayChange", route: ["relationships.py", "delete", "/roles/{role_id}"] },
  { what: "Add Entity", file: ["app", "relationships", "page.tsx"], anchor: "onClick={handleDetectMatches}", gate: "mayChange", route: ["relationships.py", "post", "/entities"] },
  { what: "an entity's Edit", file: ["app", "relationships", "[entity_id]", "EntityDetailClient.tsx"], anchor: "onClick={openEditModal}", gate: "mayChange", route: ["relationships.py", "patch", "/entities/{entity_id}"] },
  { what: "a time entry's Delete", file: ["app", "time", "page.tsx"], anchor: `aria-label="Delete this time entry"`, gate: "mayDeleteTime", route: ["time_tracking.py", "delete", "/{entry_id}"] },
  { what: "Import on Purchases", file: [...C, "purchases", "page.tsx"], anchor: `onClick={() => setShowImport(true)}`, nth: 1, gate: "mayWriteBooks", route: ["purchase_bills.py", "post", "/bulk"] },
  { what: "New Bill", file: [...C, "purchases", "page.tsx"], anchor: "<Link href={`/clients/${clientId}/purchases/bills/new/edit`}", gate: "mayWriteBooks", route: ["purchase_bills.py", "post", "/"] },
  { what: "a client's Edit on the client list", file: ["app", "clients", "page.tsx"], anchor: "onClick={e => openEdit(e, c)}", gate: "canAdd", route: ["clients.py", "patch", "/{client_id}"] },
  { what: "Add on a client's instructions", file: ["components", "knowledge", "ClientInstructions.tsx"], anchor: "onClick={() => setShowForm((v) => !v)}", gate: "canWrite", route: ["knowledge.py", "post", "/api/clients/{client_id}/instructions"] },
];

test("each button is drawn only for someone its route admits", () => {
  for (const r of ROWS) {
    const src = read(...r.file);
    assert.ok(gatedBy(src, r.anchor, r.gate, r.nth ?? 0), `${r.what} is not drawn under ${r.gate}`);
    assert.equal(gatePair(src, r.gate), routePair(router(r.route[0]), r.route[1], r.route[2]), `${r.what} asks another pair than its route`);
  }
});

test("a match between clients is confirmed or rejected only by someone who may, and moving a card on the board too", () => {
  const match = read("components", "relationships", "crossClientMatch.tsx");
  assert.match(match, /if \(match\.status !== "pending" \|\| !mayReview\) return null;/);
  assert.equal(gatePair(match, "mayReview"), routePair(router("relationships.py"), "patch", "/cross-client-matches/{match_id}/review"));
  assert.match(read("components", "tasks", "TaskBoard.tsx"), /\{mayMove && moves\.length > 0 && \(/);
  assert.match(read("app", "tasks", "page.tsx"), /mayMove=\{mayWriteTasks\}/);
});

test("a notice is added, moved on and given its document only by someone who may work on income tax", () => {
  const src = read("components", "tax", "ItNoticesTracker.tsx");
  assert.equal(gatePair(src, "mayWork"), routePair(router("it_notice_attachments.py"), "post", "/{notice_id}/attachment"));
  for (const [verb, at] of [["post", ""], ["patch", "/{notice_id}"]] as const) assert.equal(gatePair(src, "mayWork"), routePair(router("income_tax_notices.py"), verb, at), verb);
  assert.equal(gatePair(src, "mayDelete"), routePair(router("income_tax_notices.py"), "delete", "/{notice_id}"));
  assert.match(src, /const addNotice = mayWork && \(/);
  assert.equal(src.split("{mayWork && n.ca_approved && ").length - 1, 3, "each of the three buttons that move a notice on asks it, and none is on a reading nobody has checked");
  assert.equal(src.split("mayUpload={mayWork}").length - 1, 2, "both documents ask it");
  assert.ok(gatedBy(src, `aria-label="Delete this notice"`, "mayDelete"));
});

test("a bulk action is not in the list for someone who may not do it", () => {
  assert.match(read("app", "tasks", "page.tsx"), /\.\.\.\(mayWriteTasks \? \[\{\n\s+id: "complete"[\s\S]{0,400}\.\.\.\(mayDeleteTasks \? \[\{\n\s+id: "delete"/);
  assert.match(read("app", "deadlines", "page.tsx"), /\.\.\.\(mayMarkFiled \? \[\{\n\s+id: "bulk-mark-filed"/);
  assert.match(read("app", "income-tax", "page.tsx"), /itrBulkActions: BulkAction<ITREntry>\[\] = !mayMarkFiled \? \[\] : \[/);
  assert.match(read("app", "gst", "page.tsx"), /bulkActions: BulkAction<GSTFiling>\[\] = useMemo\(\(\) => !mayMarkFiled \? \[\] : \[/);
});

test("the boxes a tax computation is run from are drawn only for somebody who may run one", () => {
  const src = read(...C, "tax", "computation", "page.tsx");
  const at = src.indexOf('{can("income_tax", "compute") && (  /* the boxes a computation is run from');
  assert.ok(at > 0 && at < src.indexOf('onClick={() => toggle("compute")}'), "Run Computation is not drawn under the pair its route asks");
  assert.equal(routePair(router("income_tax.py"), "post", "/compute"), "income_tax:compute");
});
