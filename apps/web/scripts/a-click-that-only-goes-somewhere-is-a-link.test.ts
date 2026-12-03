// A control whose click only goes to another page is a real link, so a middle-click, a Ctrl-click, a Cmd-click or "Open in new
// tab" works on it, the way a CA reaches for it by habit (POST-A-588, asked by the owner on 29-11-2026). Run with:
//   node --experimental-strip-types --test scripts/a-click-that-only-goes-somewhere-is-a-link.test.ts
//
// WHAT WAS WRONG
//     Thirty-seven controls moved to another page with `onClick={() => router.push(...)}` on a <button>, a <div> card or an
//     empty-state action: the New Invoice, Create Credit Note and New Bill buttons, the report and tax-module lists, the
//     year-end cards, the "Back to list" buttons of the five document editors. A middle-click on one did nothing, and the address
//     could not be copied or opened beside the page the CA was on.
//
// THE RULE
//     No handler in app/ or components/ is ONLY a navigation: `onClick={() => router.push(X)}`, `onClick={() => router.replace(X)}`,
//     the same in braces, or `window.location.href = X` / `window.location.assign(X)` as the whole body. Such a control is a
//     `<Link href={X}>` (an empty-state action takes `href`), styled as it was. A button that DOES something (saves, issues,
//     deletes) and then moves on is not this pattern and stays a button. The exceptions are FROZEN below, each with its reason,
//     and the list only shrinks: a control that must be DISABLED while a sign-in is in flight cannot be a link, because a link
//     has no disabled state.
//
// WHAT IS LEFT OF POST-A-588 (not this guard's)
//     A list row that opens a panel inside the page has no address of its own yet (only five pages take `?doc=`), so a new tab
//     has nothing to open; and a named handler that only navigates (`onClick={openRow}`) is not read here.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const WEB = join(import.meta.dirname, "..");

/** file -> how many navigation-only handlers it keeps, and why. Only shrinks. */
const FROZEN: Record<string, { count: number; reason: string }> = {
  "app/join/page.tsx": { count: 1, reason: "\"Stay signed in as…\" is disabled while the invitation's sign-in is in flight; a link cannot be." },
  "app/signup/continue/page.tsx": { count: 1, reason: "\"Stay signed in as…\" is disabled while the sign-up's sign-in is in flight; a link cannot be." },
};

function tsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...tsxFiles(p));
    else if (name.endsWith(".tsx")) out.push(p);
  }
  return out;
}

/** Every handler in `source` whose whole body is one navigation, as `line: text`. */
export function navigationOnlyHandlers(source: string): string[] {
  const found: string[] = [];
  const patterns = [
    /onClick=\{\s*\(\)\s*=>\s*router\.(?:push|replace)\([^\n]*?\)\s*\}/g,
    /onClick=\{\s*\(\)\s*=>\s*\{\s*router\.(?:push|replace)\([^\n;]*?\);?\s*\}\s*\}/g,
    /onClick=\{\s*\(\)\s*=>\s*\{?\s*window\.location\.(?:href\s*=|assign\()[^\n;]*?;?\s*\}?\s*\}/g,
  ];
  for (const re of patterns) {
    for (const m of source.matchAll(re)) {
      const line = source.slice(0, m.index).split("\n").length;
      found.push(`${line}: ${m[0]}`);
    }
  }
  return found;
}

test("the reader finds each spelling of the pattern", () => {
  assert.equal(navigationOnlyHandlers("<button onClick={() => router.push(`/a`)}>x</button>").length, 1);
  assert.equal(navigationOnlyHandlers("<div onClick={() => { router.push(href); }}>x</div>").length, 1);
  assert.equal(navigationOnlyHandlers("<div onClick={() => router.replace(next(id))}>x</div>").length, 1);
  assert.equal(navigationOnlyHandlers("<a onClick={() => { window.location.href = url; }}>x</a>").length, 1);
  // a handler that does something and then moves on is not this pattern
  assert.equal(navigationOnlyHandlers("<button onClick={() => { save(); router.push(`/a`); }}>x</button>").length, 0);
  assert.equal(navigationOnlyHandlers('<Link href="/a">x</Link>').length, 0);
});

test("no control in app/ or components/ only navigates on click", () => {
  const offenders: string[] = [];
  const kept: Record<string, number> = {};
  let read = 0;
  for (const dir of ["app", "components"]) {
    for (const file of tsxFiles(join(WEB, dir))) {
      read += 1;
      const rel = relative(WEB, file).split("\\").join("/");
      const hits = navigationOnlyHandlers(readFileSync(file, "utf8"));
      if (FROZEN[rel]) { kept[rel] = hits.length; continue; }
      for (const hit of hits) offenders.push(`${rel}:${hit}`);
    }
  }
  assert.ok(read > 200, `only ${read} files were read: the walk is broken`);
  assert.deepEqual(offenders, [], "make each of these a <Link href={...}> (an empty-state action takes href)");
  // equality, so a frozen file that loses its handler must come off the list, and one cannot gain a second
  assert.deepEqual(kept, Object.fromEntries(Object.entries(FROZEN).map(([f, v]) => [f, v.count])));
});
