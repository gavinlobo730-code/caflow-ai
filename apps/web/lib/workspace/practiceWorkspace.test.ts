// POST-A-532: which addresses are My practice, which screens it lists, and which client sections it leaves out and why.
//   node --experimental-strip-types --test lib/workspace/practiceWorkspace.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  NOT_FOR_THE_PRACTICE, PEOPLE_PREFIXES, PRACTICE_PEOPLE_SECTIONS, PRACTICE_PREFIXES, PRACTICE_SECTIONS, booksSectionsFor, isPeoplePath,
  isPracticePath, practiceSectionAt, readPracticeLookup, peopleSectionAt,
} from "./practiceWorkspace.ts";

const web = path.join(import.meta.dirname, "..", "..");
const read = (rel: string) => fs.readFileSync(path.join(web, rel), "utf8");

test("a practice address is the fixed prefix and everything under it, and nothing that only starts with the same letters", () => {
  for (const p of ["/practice", "/practice/", "/practice/billing/", "/practice/ar", "/practice/billing/?x=1"]) assert.equal(isPracticePath(p), true, p);
  // The earlier fee bills are a practice screen at an address of their own.
  for (const p of ["/billing", "/billing/"]) assert.equal(isPracticePath(p), true, p);
  for (const p of ["/", "", "/practices", "/practice-notes/", "/clients/", "/billings/", "/executive-dashboard/"]) assert.equal(isPracticePath(p), false, p);
});

test("every screen My practice lists is a page that exists under a practice address, once", () => {
  const ids = new Set<string>();
  for (const s of PRACTICE_SECTIONS) {
    assert.ok(!ids.has(s.id), `${s.id} is listed twice`);
    ids.add(s.id);
    assert.ok(isPracticePath(s.href), `${s.href} is not a practice address: it would be drawn in the firm's frame`);
    assert.ok(s.href.endsWith("/"), `${s.href}: the export serves every screen with a trailing slash`);
    const page = `app${s.href}page.tsx`;
    assert.ok(fs.existsSync(path.join(web, page)), `${page} does not exist`);
  }
  // And none is missing: every page under the prefix is on the list, so a screen added there is not left without a tile.
  const walk = (dir: string): string[] => fs.readdirSync(path.join(web, dir), { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(`${dir}/${e.name}`) : e.name === "page.tsx" ? [`${dir}/`.replace(/^app/, "")] : []);
  assert.deepEqual(PRACTICE_PREFIXES.flatMap((prefix) => walk(`app${prefix}`)).sort(), PRACTICE_SECTIONS.map((s) => s.href).sort());
});

// ── The People screens: one list, two doors (the owner's decision of 21-11-2026) ────────────────────────────────────────

/** The entries a panel's source lists, as "href|label|resource:action", in the order written. */
function panelEntries(rel: string, shape: RegExp): string[] {
  return [...read(rel).matchAll(shape)].map((m) => `${m.groups!.href}|${m.groups!.label}|${m.groups!.resource}:${m.groups!.action}`);
}
const TEAM_PANEL_ENTRY = /\{\s*href:\s*"(?<href>[^"]+)",\s*label:\s*"(?<label>[^"]+)",[^}]*requires:\s*\["(?<resource>[a-z_]+)",\s*"(?<action>[a-z_]+)"\]\s*\}/g;
const asEntry = (s: { href: string; label: string; requires: readonly [string, string] }) =>
  `${s.href.replace(/\/$/, "")}|${s.label}|${s.requires[0]}:${s.requires[1]}`;

test("the People screens are one list, the Team area's, and My practice does not repeat them (10-12-2026)", () => {
  const shared = PRACTICE_PEOPLE_SECTIONS.map(asEntry);
  assert.ok(shared.length >= 5, "the People list has shrunk");
  // The Team menu names every People screen, in the same words, with the pair the screen's reads need.
  assert.deepEqual(panelEntries("components/panels/TeamPanel.tsx", TEAM_PANEL_ENTRY).sort(), [...shared].sort());
  // My practice's list and its tiles name none of them: one door to each screen, and it is Team's.
  for (const rel of ["components/panels/PracticePanel.tsx", "components/client/PracticeModuleGrid.tsx"]) {
    const src = read(rel).replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
    for (const s of PRACTICE_PEOPLE_SECTIONS) {
      assert.doesNotMatch(src, new RegExp(`["'\`]${s.href.replace(/\/$/, "").replace(/\//g, "\\/")}\\/?["'\`]`), `${rel} lists ${s.href} again`);
    }
  }
  const grid = read("components/client/PracticeModuleGrid.tsx");
  assert.doesNotMatch(grid, /These open in the firm/, "the tiles still say they lead out of My practice");
  assert.doesNotMatch(grid, /"\/time\/?"/, "Time Tracking is back in My practice: every member of staff records hours, so it lives in Work");
});

test("every People screen is a page that exists, under a People address, and is on neither list twice", () => {
  const ids = new Set(PRACTICE_SECTIONS.map((s) => s.id));
  for (const s of PRACTICE_PEOPLE_SECTIONS) {
    assert.ok(!ids.has(s.id), `${s.id} is listed twice`);
    ids.add(s.id);
    assert.ok(s.href.endsWith("/"), `${s.href}: the export serves every screen with a trailing slash`);
    assert.ok(fs.existsSync(path.join(web, `app${s.href}page.tsx`)), `app${s.href}page.tsx does not exist`);
    assert.equal(isPeoplePath(s.href), true, s.href);
    assert.equal(isPracticePath(s.href), false, `${s.href} would be drawn in the practice's frame for a Manager too`);
  }
  // Every page under a People address is a People address, so a screen added there follows the person as well.
  const walk = (dir: string): string[] => fs.readdirSync(path.join(web, dir), { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(`${dir}/${e.name}`) : e.name === "page.tsx" ? [`${dir}/`.replace(/^app/, "")] : []);
  for (const page of PEOPLE_PREFIXES.flatMap((prefix) => walk(`app${prefix}`))) assert.equal(isPeoplePath(page), true, page);
  for (const p of ["/teams/", "/team-notes", "/approvals-old/", "/workflows/approvals/", "/time/", "/", ""]) assert.equal(isPeoplePath(p), false, p);
});

test("a People screen wears the firm's frame for everybody, and the practice's own screens wear the practice's (10-12-2026)", () => {
  const shell = read("components/AppShell.tsx");
  // The frame is the address's, except that a member who is not a Partner is given the ordinary frame on a My practice address once
  // the role is known (POST-A-753): My practice is a Partner's, and its menu offered them screens that all end at PartnerGuard.
  assert.match(shell, /const isPractice = isPracticePath\(realPathname\) && !notAPartner;/, "the frame no longer asks whether a non-Partner is on a My practice address");
  assert.match(shell, /const notAPartner = !authLoading && !roleLoading && !isPartnerOnlyAllowed\(userRole\);/,
    "a role still being read must keep the frame, so a Partner's screen is not remounted");
  for (const s of PRACTICE_PEOPLE_SECTIONS) assert.equal(isPracticePath(s.href), false, s.href);
  assert.equal(isPracticePath("/practice/billing/"), true);
  // The practice's screens are named on its menu; a People address is not one of them.
  for (const s of PRACTICE_PEOPLE_SECTIONS) assert.equal(practiceSectionAt(s.href), null, s.href);
  assert.equal(fs.existsSync(path.join(web, "lib/workspace/practiceAccessMemory.ts")), false,
    "the memory that chose a People screen's frame before the role was read is back, with nothing left to choose");
});

test("the books row in the firm menu keeps its place whatever the server said", () => {
  const panel = read("components/panels/PracticePanel.tsx");
  for (const state of ["ready", "not-set-up", "unavailable", "reading"]) {
    assert.match(panel, new RegExp(`data-practice-books="${state}"`), `no row is drawn while the books are ${state}, so the list under it moves`);
  }
});

test("a screen the firm menu also lists carries the same words there", () => {
  const panel = read("components/panels/PracticePanel.tsx");
  for (const s of PRACTICE_SECTIONS) {
    if (s.id === "home") continue;      // the panel calls it Overview, inside a panel that is already headed My practice
    const href = s.href.replace(/\/$/, "");
    assert.match(panel, new RegExp(`label: "${s.label}",\\s*href: "${href}"`), `the firm menu does not list ${href} as "${s.label}"`);
  }
});

test("the practice's books are every client section but the ones left out, and each of those is a real section with a reason", () => {
  const nav = read("lib/workspace/ClientNavContext.tsx");
  const sections = [...nav.matchAll(/\{ id: "([a-z-]+)",\s*label:/g)].map((m) => ({ id: m[1] }));
  assert.ok(sections.length >= 20, "the scan found no client sections");
  for (const [id, why] of Object.entries(NOT_FOR_THE_PRACTICE)) {
    assert.ok(sections.some((s) => s.id === id), `${id} is left out of My practice and is not a client section any more: delete its line`);
    assert.ok(why.length > 30, `${id} is left out with no reason`);
  }
  const offered = booksSectionsFor(sections).map((s) => s.id);
  // Payroll is one of them since the firm's own staff payroll was allowed (POST-A-532, second part).
  for (const must of ["overview", "accounting", "sales", "purchases", "bank", "compliance", "payroll", "fixed-assets", "year-end", "tax", "reports", "documents", "tasks"]) {
    assert.ok(offered.includes(must), `the practice's books lost ${must}`);
  }
  assert.equal(offered.length, sections.length - Object.keys(NOT_FOR_THE_PRACTICE).length);
});

test("the screen an address is: the home exactly, and a screen for itself and what is under it", () => {
  assert.equal(practiceSectionAt("/practice/")?.id, "home");
  assert.equal(practiceSectionAt("/practice/billing/")?.id, "billing");
  assert.equal(practiceSectionAt("/practice/billing/anything/")?.id, "billing");
  assert.equal(practiceSectionAt("/practice/unknown/"), null);
  assert.equal(practiceSectionAt("/clients/"), null);
});

test("the server's answer about the practice is ready, not set up, or unavailable, and a failed read is never 'not set up'", () => {
  assert.deepEqual(readPracticeLookup({ success: true, data: { internal_client_id: "c-1", provisioned: true } }), { state: "ready", practiceId: "c-1" });
  assert.deepEqual(readPracticeLookup({ success: true, data: { internal_client_id: null, provisioned: false } }), { state: "not-set-up", practiceId: null });
  for (const bad of [null, undefined, "x", [], { success: false, data: null, error: "no" }, { success: true, data: null }, { success: true, data: [] },
    { success: true, data: {} }, { success: true, data: { internal_client_id: "" } }, { success: true, data: { internal_client_id: 7, provisioned: true } },
    // The walk's stub answers every unknown read with an empty list.
    { success: true, data: { provisioned: "false" } }]) {
    assert.deepEqual(readPracticeLookup(bad), { state: "unavailable", practiceId: null }, JSON.stringify(bad));
  }
});

test("the People screen an address is on, for the pair its gate asks (POST-A-542)", () => {
  // Each People screen's own address, with and without the trailing slash, a query and a deeper address.
  for (const s of PRACTICE_PEOPLE_SECTIONS) {
    assert.equal(peopleSectionAt(s.href)?.id, s.id);
    assert.equal(peopleSectionAt(s.href.replace(/\/$/, ""))?.id, s.id);
    assert.equal(peopleSectionAt(`${s.href}?tab=x`)?.id, s.id);
  }
  // The longest address wins: Workload is not Team, although its address is under Team's.
  assert.deepEqual(peopleSectionAt("/team/workload/")?.requires, ["workload", "read"]);
  assert.deepEqual(peopleSectionAt("/team/assignments/x/")?.requires, ["assignment", "read"]);
  // An address under Team that is no screen of its own takes Team's pair, so nothing under /team is ungated.
  assert.deepEqual(peopleSectionAt("/team/no-such-page/")?.requires, ["team", "read"]);
  // Nothing else is a People screen.
  for (const other of ["/", "/teams/", "/practice/", "/approvals-x/", "/clients/c-1/", ""]) assert.equal(peopleSectionAt(other), null, other);
});
