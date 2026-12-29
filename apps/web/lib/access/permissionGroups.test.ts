// POST-A-543: the permissions a Partner ticks, grouped under the menu's own names, and the preview of a person's menu.
//   node --experimental-strip-types --test lib/access/permissionGroups.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { TICKABLE_AREAS, hasWords, menuFor, menuGroups, menuPermissionKeys, pairWords, wouldHold, type Choice, SETTINGS_GROUP } from "./permissionGroups.ts";
import { AREA_RULES, everyPair } from "./screenAccess.ts";

const MAPS = JSON.parse(readFileSync(join(import.meta.dirname, "..", "..", "scripts", "drive", "role-permissions.json"), "utf8")) as Record<string, Record<string, string[]>>;

test("every area a Partner can tick is there, in the menu's order, and Home and My practice are not", () => {
  assert.deepEqual(menuGroups().map((g) => g.areaId), [...TICKABLE_AREAS, SETTINGS_GROUP], "the areas in the menu's order, then Settings");
  assert.ok(!TICKABLE_AREAS.includes("home") && !TICKABLE_AREAS.includes("practice"));
  assert.deepEqual([...TICKABLE_AREAS].sort(), Object.keys(AREA_RULES).filter((a) => a !== "home" && a !== "practice").sort());
});

test("Settings is a group and not an area: nothing puts it on the menu, and each permission names the pages it opens (POST-A-545)", () => {
  const settings = menuGroups().find((g) => g.areaId === SETTINGS_GROUP)!;
  assert.equal(settings.areaNeeds, "nothing");
  assert.ok(settings.permissions.every((p) => !p.opensTheArea), "a permission is said to put Settings on the menu, where everybody has it");
  const opens = Object.fromEntries(settings.permissions.map((p) => [`${p.resource}:${p.action}`, p.screens]));
  assert.deepEqual(opens["branding:read"], ["/settings/branding", "/settings/email-templates", "/settings/invoice-settings", "/settings/invoice-templates"]);
  assert.deepEqual(opens["firm:admin"], ["/settings/ai", "/settings/data-protection", "/settings/client-reminders", "/settings/data-export"]);
  // The audit log opens on a permission of its own (POST-A-550). It used to open on the one that approves in the books, so one
  // tick decided both, and the screen had to say so beside the tick; that pair opens no Settings page now.
  assert.deepEqual(opens["audit:read"], ["/settings/audit-log"]);
  assert.equal(opens["accounting:approve"], undefined);
  assert.equal(pairWords("audit", "read"), "See the audit log (who changed what, and the history of a record)");
  assert.ok(settings.permissions.find((p) => p.resource === "tds" && p.action === "read")!.alsoIn.includes("deadlines"));
  assert.equal(pairWords("firm", "admin"), "Administer the firm (the AI status, automatic client reminders and the firm's data export)");
  assert.equal(pairWords("branding", "read"), "See branding, the invoice settings and the mail and invoice templates");
});

test("every permission the table names is shown under an area, and has plain words", () => {
  const shown = menuPermissionKeys();
  for (const [resource, action] of everyPair()) {
    assert.ok(shown.has(`${resource}:${action}`), `${resource}:${action} decides the menu or a screen and is in no group`);
    assert.ok(hasWords(resource, action), `${resource}:${action} has no plain words: a Partner would be shown its technical name`);
    assert.doesNotMatch(pairWords(resource, action), /_|: /, `${resource}:${action} reads as a technical name`);
  }
});

test("a group says which permissions put the area on the menu and which only open screens in it", () => {
  const groups = Object.fromEntries(menuGroups().map((g) => [g.areaId, g]));
  const of = (area: string, k: string) => groups[area].permissions.find((p) => `${p.resource}:${p.action}` === k);
  assert.equal(groups.deadlines.areaNeeds, "any");
  assert.equal(of("deadlines", "gst:read")?.opensTheArea, true);
  assert.deepEqual(of("deadlines", "gst:read")?.screens, ["/deadlines/returns", "/gst", "/einvoice"]);
  assert.equal(of("deadlines", "income_tax:compute")?.opensTheArea, false);
  assert.deepEqual(of("deadlines", "income_tax:compute")?.screens, ["/income-tax/book-to-tax", "/income-tax/section-32", "/income-tax/section-80jjaa", "/income-tax/deductions"]);
  assert.equal(groups.accounting.areaNeeds, "all");
  assert.equal(of("accounting", "accounting:read")?.opensTheArea, true);
  assert.equal(of("accounting", "accounting:approve")?.opensTheArea, false);
  // One tick, shown wherever it matters: seeing clients is Clients, Relationships and Health, and opens five accounting lists.
  assert.deepEqual(of("clients", "client:read")?.alsoIn.sort(), ["accounting", "health", "relationships"]);
  assert.equal(of("clients", "pipeline:read")?.opensTheArea, false);
});

test("a permission is said in a person's words", () => {
  assert.equal(pairWords("gst", "read"), "See the GST desk");
  assert.equal(pairWords("accounting", "write"), "Add and change the books");
  assert.equal(pairWords("accounting", "approve"), "Approve the books");
  assert.equal(pairWords("income_tax", "compute"), "Work out income tax (compute)");
  // One this file has no words for falls back to its technical name, in title case.
  assert.equal(pairWords("crystal_ball", "approve"), "Crystal Ball: Approve");
  assert.equal(pairWords("banking", "write"), "Add and change the bank");
  assert.equal(pairWords("payroll", "finalize"), "Finalise a payroll run");
});

test("the preview is the menu each role really starts with, and a draft moves it", () => {
  const start = (role: string) => menuFor(wouldHold(MAPS[role], {}), role === "Partner");
  assert.deepEqual(start("Partner"), { main: ["home", "clients", "deadlines", "work", "team"], more: ["practice", "ai", "accounting", "payroll", "relationships", "health", "knowledge", "engagements"] });
  assert.deepEqual(start("Manager"), { main: ["home", "clients", "deadlines", "work", "team"], more: ["ai", "accounting", "payroll", "relationships", "health", "knowledge", "engagements"] });
  assert.deepEqual(start("Executive"), { main: ["home", "clients", "deadlines", "work"], more: ["ai", "accounting", "relationships", "health", "knowledge"] });
  assert.deepEqual(start("Reviewer"), { main: ["home", "clients", "deadlines", "work"], more: ["ai", "relationships", "health", "knowledge"] });

  const draft = (role: string, choices: Record<string, Choice>) => menuFor(wouldHold(MAPS[role], choices), role === "Partner");
  // Allow puts an area on; Block takes one off; Role hands it back to the role.
  assert.ok(draft("Reviewer", { "accounting:read": "allow" }).more.includes("accounting"));
  assert.ok(draft("Executive", { "payroll:read": "allow" }).more.includes("payroll"));
  assert.ok(!draft("Executive", { "knowledge:read": "block" }).more.includes("knowledge"));
  assert.ok(draft("Executive", { "knowledge:read": "role" }).more.includes("knowledge"));
  // An area that needs any one of several stays until the last of them is blocked.
  assert.ok(draft("Executive", { "task:read": "block" }).main.includes("work"));
  assert.ok(!draft("Executive", { "task:read": "block", "time_entry:read": "block", "workflow:read": "block" }).main.includes("work"));
  // My practice is not a tick: no draft puts it on the menu of somebody who is not a Partner.
  const everything = Object.fromEntries([...menuPermissionKeys()].map((k) => [k, "allow" as Choice]));
  const managerWithEverything = draft("Manager", { ...everything, "practice:read": "allow", "billing:read": "allow" });
  assert.ok(![...managerWithEverything.main, ...managerWithEverything.more].includes("practice"));
});
