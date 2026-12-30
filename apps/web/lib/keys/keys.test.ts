/** The letter keys and Ctrl+Enter (POST-A-139): what each letter opens, who is offered it, and when a press is heard. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { ALL_SCREENS } from "../navigation/screens.ts";
import { choices, IN_CLIENT, IN_FIRM, NEW_IN_CLIENT, NEW_IN_FIRM, OUT_OF_CLIENT, SECTION_KEYS, type Context } from "./chords.ts";
import { heard, isMainKey, letterOf } from "./listen.ts";
import { mainAction, startsSomething } from "./onScreen.ts";

const at = (over: Partial<Context> = {}): Context => ({
  clientId: "c1", can: () => true, mayOpen: () => true,
  sections: Object.keys(SECTION_KEYS).map((id) => ({ id, label: id, href: (c) => `/clients/${c}/${id}/` })), ...over,
});
const press = { key: "g", code: "KeyG", ctrlKey: false, metaKey: false, altKey: false };

test("a letter opens one thing: no two choices of one list share it, and each is one small letter", () => {
  for (const [name, list] of [["client g", choices("g", at())], ["client n", choices("n", at())], ["firm g", choices("g", at({ clientId: "" }))], ["firm n", choices("n", at({ clientId: "" }))]] as const) {
    const keys = list.map((c) => c.key);
    assert.deepEqual(keys.filter((k, i) => keys.indexOf(k) !== i), [], name);
    for (const k of keys) assert.match(k, /^[a-z]$/, name);
    assert.ok(list.length > 0, name);
  }
  // "n" waits for the screen's own button and "g" for GST, so neither letter may be given to something else by the list it opens.
  assert.ok(!choices("n", at()).some((c) => c.key === "n") && !choices("n", at({ clientId: "" })).some((c) => c.key === "n"));
});

test("the firm's letters go to screens the product has, by the name the search box gives them", () => {
  for (const p of [...IN_FIRM, ...OUT_OF_CLIENT.filter((o) => o.key !== "u")]) {
    const screen = ALL_SCREENS.find((s) => s.scope === "firm" && s.href === p.path);
    assert.ok(screen, `${p.path} is not a screen`);
    assert.equal(p.label, screen.name);
  }
});

test("a person is offered what the menus offer them and nothing more", () => {
  const reads = (...pairs: string[]) => (r: string, a: string) => pairs.includes(`${r}:${a}`);
  assert.deepEqual(choices("n", at({ can: reads("accounting:read") })), [], "somebody who may only read the books is offered no voucher");
  const seen = choices("g", at({ can: reads("gst:read"), sections: [{ id: "overview", label: "Overview", href: (c) => `/clients/${c}/overview/` }], mayOpen: (h) => h === "/clients" }));
  assert.deepEqual(seen.map((c) => c.key), ["o", "g", "u"]);
  assert.deepEqual(choices("g", at({ clientId: "", mayOpen: (h) => h !== "/practice" && h !== "/pipeline" })).filter((c) => ["m", "p"].includes(c.key)), []);
  assert.deepEqual(choices("n", at({ clientId: "", can: () => false })), []);
  for (const p of [...NEW_IN_CLIENT, ...NEW_IN_FIRM]) assert.ok(p.requires, `${p.label} asks no permission`);
  for (const p of IN_CLIENT) assert.ok(p.requires, `${p.label} asks no permission`);
});

test("inside a client every address is that client's", () => {
  for (const c of [...choices("n", at()), ...choices("g", at()).filter((x) => !["h", "u"].includes(x.key))]) assert.match(c.href, /^\/clients\/c1\//, c.label);
});

test("the keys Tally opens the same vouchers with are its own list's", () => {
  // help.tallysolutions.com, "Keyboard Shortcuts in TallyPrime", read 29-12-2026.
  assert.deepEqual(Object.fromEntries(NEW_IN_CLIENT.map((p) => [p.label, p.tally])), {
    "Sales invoice": "F8", "Purchase bill": "F9", "Receipt from a customer": "F6", "Payment to a supplier": "F5", "Journal entry": "F7",
    "Credit note to a customer": "Alt+F6", "Debit note to a supplier": "Alt+F5",
  });
});

test("a letter is heard only when nobody is typing, nothing is held and nothing is open", () => {
  assert.equal(heard(press, { tag: "BODY", somethingOpen: false }), true);
  for (const tag of ["INPUT", "textarea", "SELECT"]) assert.equal(heard(press, { tag, somethingOpen: false }), false, tag);
  assert.equal(heard(press, { editable: true, somethingOpen: false }), false);
  assert.equal(heard(press, { tag: "BODY", somethingOpen: true }), false);
  for (const held of ["ctrlKey", "metaKey", "altKey", "shiftKey", "repeat", "isComposing"]) assert.equal(heard({ ...press, [held]: true }, { tag: "BODY", somethingOpen: false }), false, held);
});

test("a letter is read by its place on a keyboard set to another script, and only there", () => {
  assert.equal(letterOf({ key: "G", code: "KeyG" }), "g");
  assert.equal(letterOf({ key: "ु", code: "KeyG" }), "g");
  assert.equal(letterOf({ key: "x", code: "KeyG" }), "x", "a Latin letter is what it says, wherever it sits");
  for (const key of ["Enter", "1", "Shift", ";"]) assert.equal(letterOf({ key, code: "KeyG" }), null, key);
});

test("Ctrl+Enter is the main key, Command+Enter on a Mac, and nothing else is", () => {
  const enter = { ...press, key: "Enter", code: "Enter" };
  assert.equal(isMainKey({ ...enter, ctrlKey: true }), true);
  assert.equal(isMainKey({ ...enter, metaKey: true }), true);
  for (const over of [{}, { ctrlKey: true, shiftKey: true }, { ctrlKey: true, altKey: true }, { ctrlKey: true, repeat: true }]) assert.equal(isMainKey({ ...enter, ...over }), false, JSON.stringify(over));
});

test("a button starts something new when it is the main colour, has a plus and says so", () => {
  assert.equal(startsSomething("New Invoice", true, true), true);
  assert.equal(startsSomething("+ Add Company", true, false), true);
  assert.equal(startsSomething("Add", true, true), false, "one word names nothing");
  assert.equal(startsSomething("Record Receipt", true, false), false, "the button that saves a receipt has no plus");
  assert.equal(startsSomething("Add line", false, true), false);
  assert.equal(startsSomething("Mark as filed", true, true), false);
});

test("a held button keeps its reason on it", () => {
  assert.equal(mainAction("Answer the question above first")["title"], "Answer the question above first");
  assert.match(String(mainAction()["title"]), /Ctrl\+Enter/);
});
