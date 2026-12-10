// ONE mobile navigation trigger, and ONE drawer, in the whole product.
//
// WHAT THIS GUARD USED TO SAY, AND WHY IT IS RESTATED RATHER THAN DELETED.
// There were two shells: `AppShell` (the firm chrome) and
// `ClientWorkspaceShell` (the client workspace's), mutually exclusive by
// route. AppShell's DESKTOP branch already hid its rails inside the client
// workspace; the MOBILE half did not, so at /clients/:id on a phone both
// triggers rendered:
//
//   AppShell            md:hidden fixed top-3   left-3   z-40  white, p-2
//   ClientContextPanel  md:hidden fixed top-2.5 left-2.5 z-50  navy,  w-8 h-8
//
// Different size, different colour, 2px apart, one on top of the other — so
// the white one showed as a rim along two edges of the navy one, and tapping
// that rim opened the FIRM drawer on top of the client workspace. This guard
// asserted the rule that fixed it: NOTHING IN AppShell'S CHROME RENDERS INSIDE
// THE CLIENT WORKSPACE.
//
// ⚠️ 2.6 DELIBERATELY REVERSED THAT RULE. There is one shell now
// (`components/shell/NavShell.tsx`) and the rail is CONSTANT — because
// `signOut` and the only `href="/settings"` outside the settings screens both
// live on it, so hiding it inside a client workspace meant a CA could not sign
// out or reach Settings from where they spend the day. The old assertions
// therefore fail on correct code, which is this repository's most-repeated
// lesson: they named a SPELLING of the rule (`!isClientWorkspace` gates in one
// named file) rather than the rule.
//
// ⚠️ AND 25-09 REVERSED IT AGAIN, HALFWAY. The rail is firm-level once more —
// inside a client `AppShell` returns `ClientShell`, a top bar and nothing
// else — so NOTHING in AppShell's mobile chrome renders there, which is the
// ORIGINAL rule restored by a different route. What is not restored is the
// reason 2.6 gave for reversing it: sign-out, Settings and ⌘K moved into
// `UtilityCluster`, which both shells render, so they survive the rail's
// absence. Twice now this guard has had to be restated because it named a
// spelling; the assertions below are written against the CONSEQUENCE a CA
// experiences, which is the only form that has survived either change.
//
// ⚠️ 29-09: THE FIRM-LEVEL RAIL IS GONE TOO, and with it the ONE hamburger
// this guard used to require. `WorkspaceShell` replaced `NavShell` (a 64px
// rail + a 220px panel, with its own mobile drawer for phones) with
// `WorkspaceTopBar` — one always-visible bar, at every viewport width, the
// same shape `ClientTopBar` already proved needs no dedicated mobile trigger
// at all. So the product-wide count this file polices moved from ONE to
// ZERO, not to a second one — the collision this guard exists to prevent is
// still exactly as prevented, on a lower number.
//
// ⚠️ 10-12-2026: ONE AGAIN, BY THE OWNER'S CHOICE OF THE NEW LOOK (POST-A-679). The firm's areas moved onto a navy bar and
// the open area's list or the client's sections into a side menu, and neither fits a phone, so below `lg` the bar holds ONE
// menu button (`TopBar`, which both shells draw — one component, so a phone can never show two) and it opens ONE drawer
// (`MenuDrawer`), which is the shared `Drawer` every side sheet is, not hand-built fixed chrome. The count is one, the rule
// below is unchanged, and the assertions now hold one rather than zero.
//
// THE RULE, STATED SO IT SURVIVES THE NEXT RESTRUCTURING: however many shells,
// layouts or panels exist, a phone shows at most one navigation trigger and
// opens at most one drawer — never two rendered on top of each other. That is
// strictly stronger than the gate check — two triggers now fail wherever they
// are declared, not only in AppShell — and it is what a CA actually
// experiences.
//
// Run with: node --experimental-strip-types --test scripts/one-mobile-menu-button.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.join(__dirname, "..");
const SKIP = new Set(["node_modules", ".next", "out", ".vercel", ".git", ".smoke", "scripts"]);

function walk(dir: string, out: string[] = []): string[] {
  for (const name of fs.readdirSync(dir)) {
    if (SKIP.has(name)) continue;
    const p = path.join(dir, name);
    if (fs.statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(name)) out.push(p);
  }
  return out;
}

/** Every source file, comments stripped — a rule about SOURCE must not be
 *  satisfied, or broken, by prose describing it. This file's own header names
 *  the two old class strings. */
const FILES = walk(WEB).map((f) => ({
  rel: path.relative(WEB, f).split("\\").join("/"),
  src: stripComments(fs.readFileSync(f, "utf8")),
}));

function sitesOf(re: RegExp): string[] {
  const out: string[] = [];
  for (const { rel, src } of FILES) {
    const n = (src.match(re) ?? []).length;
    for (let i = 0; i < n; i++) out.push(rel);
  }
  return out;
}

test("the walk sees the product, so the counts below are not vacuous", () => {
  assert.ok(FILES.length > 200, `only ${FILES.length} source files walked`);
  assert.ok(
    FILES.some((f) => f.rel === "components/shell/TopBar.tsx"),
    "components/shell/TopBar.tsx was not walked — the shell has moved and this guard needs restating, not deleting",
  );
});

test("there is one menu button in the product, on the one bar both shells draw", () => {
  const buttons = sitesOf(/\bdata-menu-button\b/g);
  assert.deepEqual(buttons, ["components/shell/TopBar.tsx"], "a second menu button: a phone could show two");
  // The old hamburger's label is not back anywhere.
  assert.deepEqual(sitesOf(/aria-label="Open navigation"/g), []);
  for (const shell of ["components/shell/WorkspaceShell.tsx", "components/shell/ClientShell.tsx"]) {
    const f = FILES.find((file) => file.rel === shell);
    assert.ok(f, `${shell} not found`);
    assert.equal((f!.src.match(/<TopBar\b/g) ?? []).length, 1, `${shell} must draw the one bar once`);
    assert.equal((f!.src.match(/<MenuDrawer\b/g) ?? []).length, 1, `${shell} must draw the one drawer once`);
  }
  const bar = FILES.find((f) => f.rel === "components/shell/TopBar.tsx")!;
  assert.match(bar.src, /aria-controls="menu-drawer"/, "the button does not name the drawer it opens");
  assert.match(bar.src, /lg:hidden/, "the button shows on a laptop too, where the side menu is already drawn");
});

test("the one drawer is the shared Drawer, and no hand-built mobile-only fixed chrome exists anywhere", () => {
  const side = FILES.find((f) => f.rel === "components/shell/SideMenu.tsx");
  assert.ok(side, "components/shell/SideMenu.tsx not found");
  assert.match(side!.src, /<Drawer\b[^>]*id="menu-drawer"/, "the phone's menu is not the shared Drawer");
  assert.deepEqual(sitesOf(/(?:md|lg):hidden fixed/g), [], "mobile-only fixed chrome built by hand");
  for (const rel of ["components/shell/TopBar.tsx", "components/shell/SideMenu.tsx", "components/shell/ClientShell.tsx", "components/shell/WorkspaceShell.tsx"]) {
    const f = FILES.find((file) => file.rel === rel)!;
    assert.ok(!/(?:md|lg):hidden[^"]*fixed/.test(f.src), `${rel} declares fixed mobile chrome of its own`);
  }
});

test("the client workspace still carries a way back to the client list", () => {
  const menu = FILES.find((f) => f.rel === "components/shell/ClientMenu.tsx");
  assert.ok(menu, "components/shell/ClientMenu.tsx not found");
  assert.ok(menu!.src.includes('href="/clients"'), "the client's side menu no longer carries a way back to the client list");
  // It is drawn in both places a client's menu is: the laptop's column and the phone's drawer.
  const shell = FILES.find((f) => f.rel === "components/shell/ClientShell.tsx")!;
  assert.equal((shell.src.match(/<ClientMenu\b/g) ?? []).length, 2, "the way out is in one of the two menus only");
});

test("the retired shell components are gone, not merely unused", () => {
  // Leaving any of these on disk invites a future layout to render one again,
  // which is exactly the collision this file exists for. The first two were
  // the two rails 2.6 collapsed. The next three are 25-09's: the client
  // workspace's second shell, its header and its 21-item section list, all
  // absorbed into `ClientTopBar` + `ClientModuleGrid`. The last two are
  // 29-09's: the firm-level rail + 220px panel, absorbed into
  // `WorkspaceTopBar` + `WorkspaceMegaMenu`.
  for (const gone of [
    "components/ActivityRail.tsx",
    "components/ClientContextPanel.tsx",
    "components/ClientWorkspaceShell.tsx",
    "components/ClientHeader.tsx",
    "components/shell/ClientSections.tsx",
    "components/shell/NavShell.tsx",
    "components/shell/WorkspaceRail.tsx",
    "components/shell/WorkspaceTopBar.tsx",
    "components/shell/WorkspaceMegaMenu.tsx",
    "components/shell/ClientTopBar.tsx",
    "lib/workspace/practiceAccessMemory.ts",
  ]) {
    assert.ok(!fs.existsSync(path.join(WEB, gone)), `${gone} is back`);
  }
});

test("on a phone the open client is named under the bar without opening anything, and the laptop does not draw it", () => {
  // The side menu that carries the client's name is folded into the drawer below `lg`, so a phone must still say whose books
  // are open: a CA entering an invoice sees the client before the drawer is ever opened (POST-A-679, 10-12-2026).
  const menu = FILES.find((f) => f.rel === "components/shell/ClientMenu.tsx")!;
  const line = menu.src.slice(menu.src.indexOf("export function ClientNameLine"));
  assert.ok(line.length > 0 && line.startsWith("export function ClientNameLine"), "ClientNameLine is gone");
  assert.match(line, /lg:hidden/, "the line is drawn on a laptop too, beside the side menu that already names the client");
  assert.match(line, /client\?\.client_name/);
  assert.doesNotMatch(line, /<button\b|onClick/, "the line must be words, not a second way to open the menu");
  const shell = FILES.find((f) => f.rel === "components/shell/ClientShell.tsx")!;
  assert.equal((shell.src.match(/<ClientNameLine\b/g) ?? []).length, 1);
});
