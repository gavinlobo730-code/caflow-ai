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
// A NAMED HANDLER (fourth slice, 11-12-2026, IST)
//     A function whose whole body is one navigation (`function openFirmTool(path) { router.push(...) }`) wired to a click is the
//     same pattern under a name, and is read too: the Income Tax tab's tool cards and the Engagements tabs were the two, and are
//     links now. A list row that opens a panel inside its page carries that panel's address (`?task=`, `?item=`, `?note=`,
//     `?entry=`, `?invoice=`, `?bill=`), held by the tests below.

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

/** Every NAMED handler whose whole body is one navigation and that a click calls, as `line: name`. */
export function namedNavigationOnlyHandlers(source: string): string[] {
  const found: string[] = [];
  const def = /(?:const|function)\s+(\w+)\s*(?:=\s*(?:useCallback\()?\s*\(([^)]*)\)\s*=>\s*\{?|\(([^)]*)\)\s*\{)\s*(?:router\.(?:push|replace)\([^;\n]*\)|window\.location\.(?:href\s*=|assign\()[^;\n]*);?\s*\}/g;
  for (const m of source.matchAll(def)) {
    const name = m[1];
    const wired = new RegExp(`on(?:Click|Select)=\\{\\s*(?:\\(\\w*\\)\\s*=>\\s*)?${name}\\b`);
    if (wired.test(source)) found.push(`${source.slice(0, m.index).split("\n").length}: ${name}`);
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

test("the reader finds a named handler that only navigates, and leaves one that does something", () => {
  assert.deepEqual(namedNavigationOnlyHandlers(
    "function openTool(path: string) {\n  router.push(`${path}?x=1`);\n}\n<button onClick={() => openTool(t.path)}>x</button>"),
  ["1: openTool"]);
  assert.equal(namedNavigationOnlyHandlers(
    "const go = useCallback(\n (tab: T) => {\n router.push(`/e?tab=${tab}`);\n }, [router]);\n<button onClick={() => go(t.id)}>x</button>").length, 1);
  assert.equal(namedNavigationOnlyHandlers(
    "function save() { persist(); router.push(`/a`); }\n<button onClick={save}>x</button>").length, 0);
  assert.equal(namedNavigationOnlyHandlers("function go() { router.push(`/a`); }\n// not wired to a click").length, 0);
});

test("no named handler in app/ or components/ only navigates on click", () => {
  const offenders: string[] = [];
  for (const dir of ["app", "components"]) {
    for (const file of tsxFiles(join(WEB, dir))) {
      const rel = relative(WEB, file).split("\\").join("/");
      for (const hit of namedNavigationOnlyHandlers(readFileSync(file, "utf8"))) offenders.push(`${rel}:${hit}`);
    }
  }
  assert.deepEqual(offenders, [], "make the control a <Link href={...}>, styled as it was");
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

// ── A list row with an address (POST-A-588, second slice) ───────────────────────────────────────────────────────────────────────

test("the shared table makes a row's address a real link and opens it in a new tab on a middle-click or a Ctrl/Cmd-click", () => {
  const src = readFileSync(join(WEB, "components/ui/data-table.tsx"), "utf8");
  assert.match(src, /rowHref\?: \(row: T\) => string \| null \| undefined;/, "the table takes an address per row");
  assert.match(src, /<Link href=\{href\}/, "the first cell is a real link, so the browser's own new-tab gestures work on it");
  assert.match(src, /if \(e\.button !== 0 \|\| e\.ctrlKey \|\| e\.metaKey \|\| e\.shiftKey \|\| e\.altKey \|\| !onRowClick\) return;/,
    "only a plain click is the row's own; every other click on the link is the browser's");
  assert.match(src, /onAuxClick=\{rowHref \? \(e\) => openRowInNewTab\(e, row\) : undefined\}/, "a middle-click on the rest of the row");
  assert.match(src, /if \(href && \(e\.ctrlKey \|\| e\.metaKey\)\) \{ window\.open\(href, "_blank", "noopener"\); return; \}/,
    "a Ctrl-click or a Cmd-click on the rest of the row");
  assert.match(src, /if \(e\.button !== 1 \|\| isFromInteractiveControl/, "a middle-click on a control inside the row is that control's");
});

test("a table whose row click goes to another page, or opens a document the page reads from its address, gives the row that address", () => {
  const health = readFileSync(join(WEB, "app/health/page.tsx"), "utf8");
  assert.match(health, /onRowClick=\{\(c\) => router\.push\(`\/health\/\$\{c\.client_id\}`\)\}\s*\n\s*\/\/[^\n]*\n\s*rowHref=\{\(c\) => `\/health\/\$\{c\.client_id\}`\}/);
  const sales = readFileSync(join(WEB, "app/clients/[id]/sales/page.tsx"), "utf8");
  assert.match(sales, /rowHref=\{\(inv\) => invoiceDrawerHref\(clientId, inv\.id\)\}/);
  assert.match(sales, /if \(p\.get\("invoice"\)\) setDetailId\(p\.get\("invoice"\)\);/, "the list opens the drawer the address names");
  const purchases = readFileSync(join(WEB, "app/clients/[id]/purchases/page.tsx"), "utf8");
  assert.match(purchases, /onRowClick=\{\(b\) => setDetailId\(b\.id\)\}\s*\n\s*rowHref=\{\(b\) => billDrawerHref\(clientId, b\.id\)\}/);
  assert.match(purchases, /new URLSearchParams\(window\.location\.search\)\.get\("bill"\)/, "the bills list opens the drawer the address names");
  assert.match(purchases, /if \(detailId\) p\.set\("bill", detailId\); else p\.delete\("bill"\);/, "and keeps the open bill in the address");
  // every row click that is only a navigation carries the same address as its link
  const pushRows = [...readTsx().matchAll(/onRowClick=\{\((\w+)\) => router\.push\(([^)]*)\)\}/g)];
  assert.ok(pushRows.length >= 1, "the reader no longer sees a row that navigates");
});

function readTsx(): string {
  const out: string[] = [];
  for (const dir of ["app", "components"]) for (const f of tsxFiles(join(WEB, dir))) out.push(readFileSync(f, "utf8"));
  return out.join("\n");
}

test("every row whose click only goes to another page has an address of its own", () => {
  const missing: string[] = [];
  for (const dir of ["app", "components"]) {
    for (const file of tsxFiles(join(WEB, dir))) {
      const src = readFileSync(file, "utf8");
      for (const m of src.matchAll(/onRowClick=\{\(\w+\) => router\.push\([^)]*\)\}/g)) {
        if (!src.slice(m.index!, m.index! + 400).includes("rowHref=")) missing.push(relative(WEB, file));
      }
    }
  }
  assert.deepEqual(missing, [], "a row that only navigates must carry rowHref, so a middle-click opens it in a new tab");
});

test("a list whose row opens a panel inside the page keeps the open row in its address and gives each row that address (third slice)", () => {
  // The task list and a client's stock register: each reads ?task= / ?item= through the one hook, which opens the row the address
  // names once the list has been read, says so when the list does not hold it, and mirrors the open row into the address.
  const hook = readFileSync(join(WEB, "lib/navigation/panelAddress.ts"), "utf8");
  assert.match(hook, /export function usePanelAddress</);
  assert.match(hook, /const row = rows\.find\(\(r\) => r\.id === id\);\s*\n\s*if \(row\) open\(row\); else setMiss\(missing\(id\)\);/,
    "an address naming a row the list does not hold is said, never ignored");
  assert.match(hook, /window\.history\.replaceState\(null, "", next\)/, "the open row is mirrored into the address");
  const tasks = readFileSync(join(WEB, "app/tasks/page.tsx"), "utf8");
  assert.match(tasks, /usePanelAddress\("task", \{\s*\n\s*ready: !loading && !error && paintedFrom === null, rows: tasks, openId: detailTask\?\.id \?\? null, open: setDetailTask/);
  assert.match(tasks, /onRowClick=\{\(t\) => setDetailTask\(t\)\}\s*\n\s*\/\/[^\n]*\n\s*rowHref=\{\(t\) => taskHref\(t\.id\)\}/);
  assert.match(tasks, /\{taskAddressMiss && <Callout tone="attention">\{taskAddressMiss\}<\/Callout>\}/);
  const stock = readFileSync(join(WEB, "app/clients/[id]/inventory/page.tsx"), "utf8");
  assert.match(stock, /usePanelAddress\("item", \{\s*\n\s*ready: loadedOnce && !loading && !loadFailed, rows: items, openId: drillDown\?\.id \?\? null, open: setDrillDown/);
  assert.match(stock, /onRowClick=\{\(item\) => setDrillDown\(item\)\}\s*\n\s*\/\/[^\n]*\n\s*rowHref=\{\(item\) => stockItemHref\(clientId, item\.id\)\}/);
  assert.match(stock, /\{itemAddressMiss && <Callout tone="attention">\{itemAddressMiss\}<\/Callout>\}/);
});

test("the credit and debit note lists and the bank entries give each row its own address and open the one the address names (fourth slice)", () => {
  const hook = readFileSync(join(WEB, "lib/navigation/panelAddress.ts"), "utf8");
  assert.match(hook, /return `\/clients\/\$\{clientId\}\/\$\{side\}\?tab=\$\{tab\}&note=\$\{encodeURIComponent\(noteId\)\}`;/);
  assert.match(hook, /return `\/clients\/\$\{clientId\}\/bank\?tab=entries&entry=\$\{encodeURIComponent\(entryId\)\}`;/);
  assert.match(hook, /export function usePanelAddressById\(/, "a panel that reads its own record opens by id");
  const lists: [string, string, string, string][] = [
    ["components/sales/SalesCreditNotes.tsx", "cn", "sales", "credit-notes"],
    ["components/sales/SalesDebitNotesTab.tsx", "dn", "sales", "debit-notes"],
    ["components/purchases/PurchaseDebitNotesTab.tsx", "d", "purchases", "debit-notes"],
    ["components/purchases/PurchaseCreditNotesTab.tsx", "d", "purchases", "credit-notes"],
  ];
  for (const [file, v, side, tab] of lists) {
    const src = readFileSync(join(WEB, file), "utf8");
    assert.ok(src.includes(`onRowClick={(${v}) => setDetailId(${v}.id)}`), `${file}: a row opens its note`);
    assert.ok(src.includes(`rowHref={(${v}) => noteHref(clientId, "${side}", "${tab}", ${v}.id)}`), `${file}: and carries its address`);
    assert.match(src, /usePanelAddress\("note", \{\s*\n\s*ready: !loading && !loadFailed, rows: \w+, openId: detailId,/, `${file}: opens the note the address names`);
    assert.match(src, /\{noteAddressMiss && <Callout tone="attention">\{noteAddressMiss\}<\/Callout>\}/, `${file}: and says when it is not there`);
  }
  // a note's address belongs to the tab that opened it
  const sales = readFileSync(join(WEB, "app/clients/[id]/sales/page.tsx"), "utf8");
  assert.equal((sales.match(/p\.delete\("note"\);/g) ?? []).length, 2, "both of the Sales page's tab changes drop ?note=");
  const purchases = readFileSync(join(WEB, "app/clients/[id]/purchases/page.tsx"), "utf8");
  assert.match(purchases, /onClick=\{\(\) => selectTab\(t\.id\)\}/);
  assert.match(purchases, /if \(p\.has\("note"\)\) \{\s*\n\s*p\.delete\("note"\);/);
  const entries = readFileSync(join(WEB, "components/banking/EntriesTab.tsx"), "utf8");
  assert.match(entries, /onRowClick=\{\(t\) => setDetailId\(t\.id\)\}\s*\n\s*rowHref=\{\(t\) => bankEntryHref\(clientId, t\.id\)\}/);
  assert.match(entries, /usePanelAddressById\("entry", \{ ready: firstReadDone, openId: detailId, open: setDetailId \}\);/);
  const bank = readFileSync(join(WEB, "app/clients/[id]/bank/page.tsx"), "utf8");
  assert.match(bank, /if \(p\.has\("entry"\)\) \{\s*\n\s*p\.delete\("entry"\);/);
});
