import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { assigneeName, offeredPeople } from "./people.ts";

// POST-A-924. A person removed from the team is offered nowhere and still named on what they did; and a colleague's task is never "Unassigned".

const TEAM = [
  { id: "a", full_name: "Asha", can_be_given_work: true },
  { id: "j", full_name: "Joy", is_active: false, removed: true, can_be_given_work: false },
  { id: "s", full_name: "Sam", is_active: false, can_be_given_work: false },
];

test("a picker offers the people work can be given to, and the one already named", () => {
  assert.deepEqual(offeredPeople(TEAM).map((p) => p.id), ["a"]);
  assert.deepEqual(offeredPeople(TEAM, "j").map((p) => p.id), ["a", "j"]);
  assert.deepEqual(offeredPeople([{ id: "x", full_name: "No word" }]), [], "somebody the server did not say may be given work is not offered");
});

test("somebody who has left keeps their name, and an unread name is never worded as Unassigned", () => {
  assert.equal(assigneeName("j", TEAM), "Joy");
  assert.equal(assigneeName("zz", TEAM), "A colleague (name not read)");
  assert.equal(assigneeName("a", []), "A colleague (name not read)");
  assert.equal(assigneeName("", TEAM), null);
  assert.equal(assigneeName(null, TEAM), null);
});

test("no screen reads the firm's people through the browser's own database client", () => {
  // Row security answers a signed-in person with their own row alone, so such a read is a list of one that looks like the team.
  const root = path.join(import.meta.dirname, "..", "..");
  const offenders: string[] = [];
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const at = path.join(dir, e.name);
      if (e.isDirectory()) { if (!["node_modules", ".next", "out"].includes(e.name)) walk(at); continue; }
      if (!/\.tsx?$/.test(e.name) || /\.test\.tsx?$/.test(e.name)) continue;
      const code = fs.readFileSync(at, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      for (const m of code.matchAll(/\.from\("users"\)/g)) {
        // One's OWN row, by the sign-in or its address, is what row security serves.
        if (!/\.eq\(\s*"(?:auth_user_id"|email", user\.email\b)/.test(code.slice(m.index, m.index + 320))) offenders.push(path.relative(root, at));
      }
    }
  };
  for (const d of ["app", "components", "lib"]) walk(path.join(root, d));
  assert.deepEqual(offenders, [], "read the names from GET /api/team/people (lib/data/tasks.getTeamMembers)");
});
