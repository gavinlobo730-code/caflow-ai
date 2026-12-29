/**
 * The help panel (POST-A-001) teaches only what is there: a button or tab it names is in the screen's own files, a key it lists is handled where it says, it states no law, and
 * it is opened from every screen by the bar, the "?" key and the account menu.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { helpAt, SCREEN_HELP } from "../lib/help/screenHelp.ts";
import { asksForHelp } from "../lib/help/asksForHelp.ts";
import { keyName, SHORTCUTS } from "../lib/help/shortcuts.ts";

const WEB = join(import.meta.dirname, "..");
const read = (p: string) => readFileSync(join(WEB, p), "utf8");
const words = (s: string) => s.replace(/&amp;/g, "&").replace(/\{" "\}/g, " ");

test("every button and tab the help names is written in the screen's own files", () => {
  let named = 0;
  for (const h of SCREEN_HELP) {
    const source = words(h.from.map(read).join("\n"));
    for (const sentence of [...h.steps, ...h.not]) {
      for (const [, name] of sentence.matchAll(/“([^”]+)”/g)) {
        named += 1;
        assert.ok(source.includes(name), `the help for ${h.name} names “${name}”, and ${h.from.join(", ")} does not hold it`);
      }
    }
  }
  assert.ok(named >= 30, `only ${named} names were read: the quotes have changed`);
});

test("the help states no law: no section, rate, limit or date", () => {
  for (const h of SCREEN_HELP) {
    const text = [h.about, ...h.steps, ...h.not].join(" ");
    assert.doesNotMatch(text, /section \d|§|\d ?%|₹|Rs\.? ?\d|\b(19|20)\d\d\b|\b\d{1,2}(st|nd|rd|th)\b/i, h.name);
  }
});

test("each address has its own screen's help and any other has none", () => {
  const at = (p: string) => helpAt(p)?.id ?? null;
  assert.deepEqual(["/clients/abc/compliance/gst/", "/clients/abc/compliance/tds", "/clients/abc/tax/computation/", "/clients/abc/payroll/", "/clients/abc/year-end/"].map(at), ["gst", "tds", "tax", "payroll", "year-end"]);
  assert.deepEqual(["/", "/clients/abc/tax/", "/payroll/", "/gst/", "/clients/abc/year-end/xbrl/"].map(at), [null, null, null, null, null]);
  for (const [file, title] of [["components/gst/GstWorkspace.tsx", "GST"], ["components/tds/TdsWorkspace.tsx", "TDS"], ["app/clients/[id]/tax/computation/page.tsx", "tax"],
    ["components/payroll/PayrollWorkspace.tsx", "payroll"], ["components/year-end/YearEndEngagements.tsx", "year end"]]) {
    assert.equal(read(file).split("<HowThisScreenWorks />").length, 2, `the ${title} screen does not link to its help once`);
  }
});

test("a key the panel lists is handled where it says", () => {
  for (const { where, keys } of SHORTCUTS) {
    for (const k of keys) assert.ok(read(k.held[0]).includes(k.held[1]), `${where}: ${k.keys.join("+")} is no longer handled in ${k.held[0]}`);
  }
  assert.deepEqual([keyName("mod", true), keyName("mod", false), keyName("K", true)], ["⌘", "Ctrl", "K"]);
});

test("the ? key asks for help only where nobody is typing", () => {
  const press = (over: object = {}, at: object = {}) => asksForHelp({ key: "?", ctrlKey: false, metaKey: false, altKey: false, ...over }, { tag: "BODY", dialogOpen: false, ...at });
  assert.equal(press(), true);
  for (const tag of ["INPUT", "textarea", "SELECT"]) assert.equal(press({}, { tag }), false, tag);
  assert.equal(press({}, { editable: true }), false);
  assert.equal(press({}, { dialogOpen: true }), false);
  assert.equal(press({ ctrlKey: true }), false);
  assert.equal(press({ key: "/" }), false);
});

test("help is in the bar and in the account menu, and the shell holds one panel", () => {
  const bar = read("components/shell/UtilityCluster.tsx");
  assert.match(bar, /onClick=\{openHelp\}[^>]*data-help-open/);
  assert.match(bar, /openHelp\(\);\s*\}\}[\s\S]{0,400}Help and keys/, "the account menu, which is where a phone has it, no longer offers help");
  assert.equal(read("components/AppShell.tsx").split("<HelpProvider ").length, 2);
  // Every file the help reads exists, so a screen that is split takes its help with it.
  for (const h of SCREEN_HELP) for (const f of h.from) assert.ok(readdirSync(join(WEB, f, "..")).length > 0, f);
});
