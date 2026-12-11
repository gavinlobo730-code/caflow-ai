// sweep-misc-tools-13: /ai-assistant rendered a page-level "&larr; Dashboard"
// breadcrumb above its heading; its sibling in the same AI section, /copilot,
// has never had an equivalent one. The shell rail already provides a way
// back to Home on every page (the one-shell decision), so the fix removed
// the outlier rather than adding a matching breadcrumb to /copilot.
//
// POST-A-677 (the owner's design of 7-12-2026, IST): there is ONE general AI. The AI Assistant page was retired into
// PracticeSync AI (/copilot), which keeps its chats on the server; each client has its own AI inside its workspace. So the
// rule now also holds that the retired page stays gone and nothing links to it.
//
// Run with:
//   node --experimental-strip-types --test scripts/the-ai-section-pages-dont-duplicate-shell-navigation.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { stripComments } from "./stripComments.ts";

const WEB = join(import.meta.dirname, "..");
const COPILOT_PAGE = "app/copilot/page.tsx";

test("the general AI page does not link back to \"/\" as its own breadcrumb", () => {
  const src = stripComments(readFileSync(join(WEB, COPILOT_PAGE), "utf8"));
  assert.doesNotMatch(src, /href="\/"/, `${COPILOT_PAGE} carries a page-level link back to "/"; the shell rail already provides that`);
  assert.doesNotMatch(src, /Dashboard/, `${COPILOT_PAGE} mentions a "Dashboard" breadcrumb`);
});

test("the retired AI Assistant page stays gone and nothing in the product links to it", () => {
  assert.ok(!existsSync(join(WEB, "app", "ai-assistant")), "app/ai-assistant is back: there is one general AI, at /copilot");
  const offenders: string[] = [];
  const walk = (dir: string) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      if (e.name === "node_modules" || e.name.startsWith(".") || e.name === "out") continue;
      const p = join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.(tsx?|mjs)$/.test(e.name) && !/\.test\.tsx?$/.test(e.name)
               && /["'`]\/ai-assistant\b/.test(stripComments(readFileSync(p, "utf8")))) offenders.push(relative(WEB, p));
    }
  };
  for (const d of ["app", "components", "lib"]) walk(join(WEB, d));
  assert.deepEqual(offenders, [], `these still link to the retired /ai-assistant page: ${offenders.join(", ")}`);
});

test("the AI area opens on the general AI", () => {
  const cfg = readFileSync(join(WEB, "lib", "workspace", "workspaceConfig.ts"), "utf8");
  assert.match(cfg, /defaultRoute: "\/copilot"/);
});
