// The firm's areas per role (the owner's decision of 10-12-2026): the five on the bar at the top, what sits under "More",
// that Team is its own area for everybody who may see it, and that nothing a role was offered has gone.
//   node --experimental-strip-types --test lib/workspace/outerMenu.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { MAIN_AREAS, MORE_AREAS, outerMenu } from "./outerMenu.ts";
import { AREA_RULES, areaOffered } from "../access/screenAccess.ts";
import type { UserRole } from "../auth/permissions.ts";

const WEB = join(import.meta.dirname, "..", "..");
const API = join(WEB, "..", "api");
const read = (rel: string) => readFileSync(join(WEB, rel), "utf8");

/** The ids of the areas of WORKSPACE_CONFIGS, in its order, read from the source (the file imports icons node cannot load). */
function areas(): string[] {
  const src = read("lib/workspace/workspaceConfig.ts");
  const list = src.slice(src.indexOf("export const WORKSPACE_CONFIGS"), src.indexOf("export const DEFAULT_WORKSPACE_ROUTES"));
  const out = [...list.matchAll(/\n    id: "([a-z]+)",/g)].map((m) => m[1]);
  assert.ok(out.length >= 13, `only ${out.length} areas read: workspaceConfig.ts has moved`);
  return out;
}

const ROLE_SETS: Record<string, UserRole[]> = {
  _PARTNER_ONLY: ["Partner"],
  _AT_LEAST_MANAGER: ["Partner", "Manager"],
  _AT_LEAST_EXECUTIVE: ["Partner", "Manager", "Executive"],
  _ALL_STAFF: ["Partner", "Manager", "Executive", "Reviewer"],
};

/** `can` for a role with no per-person overrides, read from the server's own table. */
function canFor(role: UserRole): (resource: string, action: string) => boolean {
  const src = readFileSync(join(API, "core", "permissions.py"), "utf8");
  return (resource, action) => {
    const at = src.indexOf(`"${resource}": {`);
    assert.ok(at >= 0, `${resource} is not in core/permissions.py`);
    const block = src.slice(at, src.indexOf("},", at));
    const set = block.match(new RegExp(`"${action}":\\s*(_[A-Z_]+)`))?.[1];
    assert.ok(set && set in ROLE_SETS, `${resource}:${action} names a role set this test does not know: ${set}`);
    return ROLE_SETS[set].includes(role);
  };
}

/** The ids of the areas a role is offered, as the menu asks: the one table, with the role's own default permissions. */
function offeredTo(role: UserRole): string[] {
  const who = { can: canFor(role), isPartner: role === "Partner" };
  return areas().filter((id) => areaOffered(id, who));
}

test("every area of the menu has a rule in the one table, and the table names no area the menu lacks", () => {
  assert.deepEqual(Object.keys(AREA_RULES).sort(), [...areas()].sort());
});

test("a Partner's bar: the five daily areas, Team among them, and the other eight under More", () => {
  assert.deepEqual(outerMenu(offeredTo("Partner")), {
    main: ["home", "clients", "deadlines", "work", "team"],
    more: ["practice", "ai", "accounting", "payroll", "relationships", "health", "knowledge", "engagements"],
  });
});

test("a Manager's bar: the same five, and More without My practice", () => {
  assert.deepEqual(outerMenu(offeredTo("Manager")), {
    main: ["home", "clients", "deadlines", "work", "team"],
    more: ["ai", "accounting", "payroll", "relationships", "health", "knowledge", "engagements"],
  });
});

test("an Executive's bar: Deadlines and Work are theirs, with AI and Accounting under More; no Team, My practice, Payroll or Engagements", () => {
  // POST-A-543 (the owner's decision of 21-11-2026): the menu follows the permissions a person holds. An Executive holds the
  // compliance, tax and task permissions (they need them inside a client), so Deadlines and Work are on their menu, each list
  // limited by the server to the clients they are assigned to. Engagements needs engagement:read, a Manager's by default.
  assert.deepEqual(outerMenu(offeredTo("Executive")), {
    main: ["home", "clients", "deadlines", "work"],
    more: ["ai", "accounting", "relationships", "health", "knowledge"],
  });
});

test("a Reviewer's bar: the same without Accounting, which needs a permission a Reviewer does not start with", () => {
  assert.deepEqual(outerMenu(offeredTo("Reviewer")), {
    main: ["home", "clients", "deadlines", "work"],
    more: ["ai", "relationships", "health", "knowledge"],
  });
});

test("a tick moves the menu: an area appears for one person a Partner ticked, and goes for one a Partner blocked", () => {
  const base = canFor("Reviewer");
  const ticked = { can: (r: string, a: string) => (r === "accounting" && a === "read") || base(r, a), isPartner: false };
  assert.ok(areas().filter((id) => areaOffered(id, ticked)).includes("accounting"));
  const blocked = { can: (r: string, a: string) => !(r === "knowledge") && base(r, a), isPartner: false };
  assert.ok(!areas().filter((id) => areaOffered(id, blocked)).includes("knowledge"));
  // My practice is not a tick: no permission opens it for somebody who is not a Partner.
  assert.ok(!areas().filter((id) => areaOffered(id, { can: () => true, isPartner: false })).includes("practice"));
});

test("nothing a role was offered has gone: every area is on the bar or under More, Team included", () => {
  for (const role of ["Partner", "Manager", "Executive", "Reviewer"] as UserRole[]) {
    const offered = offeredTo(role);
    const menu = outerMenu(offered);
    const listed = [...menu.main, ...menu.more];
    assert.equal(new Set(listed).size, listed.length, `${role}: an area is listed twice`);
    assert.deepEqual(offered.filter((id) => !listed.includes(id)), [], `${role} lost an area`);
    assert.deepEqual(listed.filter((id) => !offered.includes(id)), [], `${role} is offered an area the rules do not admit`);
  }
});

test("every area of the firm menu is placed on exactly one of the two lists", () => {
  const ids = [...areas()].sort();
  assert.deepEqual([...MAIN_AREAS, ...MORE_AREAS].sort(), ids);
  assert.equal(new Set([...MAIN_AREAS, ...MORE_AREAS]).size, MAIN_AREAS.length + MORE_AREAS.length);
});

test("More needs two areas to exist, and an area on neither list is kept", () => {
  assert.deepEqual(outerMenu(["home", "knowledge"]), { main: ["home", "knowledge"], more: [] });
  assert.deepEqual(outerMenu(["home"]), { main: ["home"], more: [] });
  assert.deepEqual(outerMenu(["home", "knowledge", "health"]), { main: ["home"], more: ["health", "knowledge"] });
  assert.deepEqual(outerMenu(["home", "something-new", "knowledge", "health"]), { main: ["home", "something-new"], more: ["health", "knowledge"] });
  // Team is on the bar whoever else is offered, My practice included (10-12-2026; it was left out beside My practice before).
  assert.deepEqual(outerMenu(["team", "home"]).main, ["home", "team"]);
  assert.deepEqual(outerMenu(["team", "home", "practice", "ai"]), { main: ["home", "team"], more: ["practice", "ai"] });
});


test("the bar, the More panel and the phone's drawer draw this rule, from the one list of what the person is offered", () => {
  // A rule nothing draws is no rule: the menu the person sees must be `outerMenu` over the areas the one table offers them.
  const areasSrc = read("components/shell/firmAreas.tsx");
  assert.match(areasSrc, /WORKSPACE_CONFIGS\.filter\(\(ws\) => areaOn\(ws\.id\)\)/);
  assert.match(areasSrc, /outerMenu\(offered\.map\(\(ws\) => ws\.id\)\)/);
  const bar = read("components/shell/TopBar.tsx");
  assert.match(bar, /useFirmAreas\(\)/);
  assert.match(bar, /\{menu\.main\.map\(/, "the bar does not draw the five areas from the rule");
  assert.match(bar, /\{menu\.more\.map\(/, "the More panel does not draw the other areas from the rule");
  assert.match(bar, /aria-expanded=\{moreOpen\}/, "More does not say whether it is open");
  assert.match(bar, /aria-controls="more-areas"/);
  assert.match(bar, /href=\{ws\.defaultRoute\}/);
  // The phone: the five as a row in the drawer, and the other areas below them.
  const drawer = read("components/shell/SideMenu.tsx");
  assert.match(drawer, /\{menu\.main\.map\(/, "the phone's drawer does not draw the five areas");
  assert.match(drawer, /<OtherAreas\b/, "the phone's drawer does not list the other areas");
  // Home's side menu lists the other areas too (the owner's choice, design H3).
  assert.match(read("components/panels/HomePanel.tsx"), /<OtherAreas\b/);
});
