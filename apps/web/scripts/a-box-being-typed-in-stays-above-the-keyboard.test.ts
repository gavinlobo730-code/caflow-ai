// A box being typed in stays above a phone's keyboard (the owner's phone check, 11-12-2026 IST: the authenticator code box
// was hidden under it). lib/layout/keyboardRoom holds the arithmetic (its own tests); this holds where it is applied:
//   1. the root layout mounts KeyboardRoom, so the sign-in pages are covered as well as the product;
//   2. Android's browsers shrink the page instead of covering it (the viewport's interactive-widget);
//   3. every full-screen layer a person types in (the shared pop-up box, the confirmation, the bottom sheet) sits between the
//      two variables KeyboardRoom writes, and its panel is bounded by what is left, so its buttons stay in view.
//
//   node --experimental-strip-types --test scripts/a-box-being-typed-in-stays-above-the-keyboard.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const read = (rel: string) => readFileSync(join(WEB, rel), "utf8");

test("the root layout mounts the keyboard watch, outside every provider, and asks Android to shrink the page", () => {
  const layout = read("app/layout.tsx");
  assert.match(layout, /import \{ KeyboardRoom \} from "@\/components\/KeyboardRoom";/);
  assert.match(layout, /<MonitoringInit \/>\s*<KeyboardRoom \/>\s*<HeadingsStay \/>\s*<AuthProvider>/);
  assert.match(layout, /interactiveWidget: "resizes-content"/);
});

test("the watch writes the two variables from the visible part of the screen and moves a hidden box into view", () => {
  const room = read("components/KeyboardRoom.tsx");
  assert.match(room, /window\.visualViewport/);
  assert.match(room, /setProperty\("--kb-room"/);
  assert.match(room, /setProperty\("--vv-top"/);
  assert.match(room, /scrollIntoView\(\{ block: "center"/);
  assert.match(room, /addEventListener\("focusin"/);
});

test("every full-screen layer a person types in sits above the keyboard, and its panel is bounded by what is left", () => {
  const style = read("lib/layout/keyboardRoom.ts");
  assert.match(style, /KEYBOARD_ROOM_STYLE = \{ top: "var\(--vv-top, 0px\)", bottom: "var\(--kb-room, 0px\)" \}/);
  const modal = read("components/ui/modal.tsx");
  assert.match(modal, /fixed inset-0 z-\[70\][^`]*`\} style=\{KEYBOARD_ROOM_STYLE\}/);
  assert.match(modal, /max-h-\[min\(calc\(100vh-6rem\),100%\)\]/);
  assert.match(modal, /max-h-\[min\(90vh,100%\)\]/);
  const confirm = read("components/ui/confirm-dialog.tsx");
  assert.match(confirm, /fixed inset-0 z-\[80\][^"]*" style=\{KEYBOARD_ROOM_STYLE\}/);
  assert.match(confirm, /max-w-md max-h-full overflow-y-auto/);
  const drawer = read("components/ui/drawer.tsx");
  assert.match(drawer, /style=\{side === "bottom" \? KEYBOARD_ROOM_STYLE : undefined\}/);
});
