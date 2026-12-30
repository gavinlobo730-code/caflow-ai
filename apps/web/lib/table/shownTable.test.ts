import { test } from "node:test";
import assert from "node:assert/strict";
import { fileNameFor, fileValue, isNamed, isOneOfTheList } from "./shownTable.ts";
import { headingsStopAt, showsItAll } from "./headingsStay.ts";
import { bindListsToUser, forgetKeptLists, keepList, keptList, listKey } from "./keptList.ts";

test("a sum goes into the file as a number a spreadsheet can add", () => {
  assert.equal(fileValue("₹1,25,000.00"), "125000.00");
  assert.equal(fileValue("-₹1,250.50"), "-1250.50");
  assert.equal(fileValue("₹-500"), "-500");
  assert.equal(fileValue("12,34,567"), "1234567");
  assert.equal(fileValue("0.25"), "0.25");
});

test("a minus drawn as a longer stroke is a minus, so a credit note comes off its column's sum", () => {
  assert.equal(fileValue("−₹1,180.00"), "-1180.00");
  assert.equal(fileValue("− ₹1,180.00"), "− ₹1,180.00", "a working that says 'less' is words");
  assert.equal(fileValue("−2,500"), "-2500");
  assert.equal(fileValue("−2.5"), "-2.5");
  assert.equal(fileValue("+₹1,200.00"), "1200.00");
  for (const text of ["−5 days", "5Q − 5P", "+919800000000"]) assert.equal(fileValue(text), text);
});

test("a detail opened under a row is not a row of the list, and a total among the rows is", () => {
  assert.equal(isOneOfTheList([{ says: true, across: 1 }, { says: true, across: 1 }, { says: false, across: 1 }]), true);
  assert.equal(isOneOfTheList([{ says: true, across: 6 }]), false, "a message");
  assert.equal(isOneOfTheList([{ says: false, across: 1 }, { says: true, across: 5 }]), false, "the invoices opened under a customer");
  assert.equal(isOneOfTheList([{ says: true, across: 3 }, { says: true, across: 1 }]), true, "a total, with its figure");
  assert.equal(isOneOfTheList([{ says: true, across: 1 }, { says: false, across: 1 }]), true, "a row with only a name filled in");
});

test("the headings stop at the top of what scrolls, or under what already stays there", () => {
  assert.equal(headingsStopAt(0, []), 0);
  assert.equal(headingsStopAt(24, []), -24, "a panel's own margin is no place for a row to show");
  assert.equal(headingsStopAt(0, [{ top: 0, height: 45 }]), 45, "a drawer's title and its Close button");
  assert.equal(headingsStopAt(16, [{ top: -16, height: 90 }]), 74, "a banner drawn over the panel's margin");
  assert.equal(headingsStopAt(0, [{ top: 48, height: 40 }, { top: 0, height: 48 }]), 88, "a bar under another");
  assert.equal(headingsStopAt(0, [{ top: 0, height: 0 }, { top: Number.NaN, height: 60 }]), 0, "one not drawn at this width, and one kept at the bottom");
});

test("words, days, codes and shares stay as they read", () => {
  for (const text of ["05 Oct 2026", "18%", "27AAPFU0939F1ZV", "INV/2026-27/0042", "1,2,3", "₹500 of it voluntary", "Sharma, Gupta & Co", "2026-27"]) assert.equal(fileValue(text), text);
  assert.equal(fileValue("  Acme \n  Traders "), "Acme Traders");
});

test("a dash that says nothing is there is an empty cell", () => {
  for (const dash of ["—", "–", "-", " — "]) assert.equal(fileValue(dash), "");
  assert.equal(fileValue("-5"), "-5");
});

test("a column of ticks or of buttons is not in the file", () => {
  assert.deepEqual(["", "Actions", "Action", "Name", "Action taken"].map(isNamed), [false, false, false, true, true]);
});

test("the file is named for the list and the day", () => {
  assert.equal(fileNameFor("Search the asset register", "2026-10-05"), "asset-register-2026-10-05");
  assert.equal(fileNameFor("Search this client's leave", "2026-10-05"), "this-client-s-leave-2026-10-05");
  assert.equal(fileNameFor("Search", "2026-10-05"), "search-2026-10-05");
});

test("a box that hides any of what it holds is left to scroll", () => {
  const box = { scrollWidth: 800, clientWidth: 800, scrollHeight: 400, clientHeight: 400 };
  assert.equal(showsItAll(box), true);
  assert.equal(showsItAll({ ...box, scrollWidth: 801 }), true, "a browser rounds a width up");
  assert.equal(showsItAll({ ...box, scrollWidth: 900 }), false);
  assert.equal(showsItAll({ ...box, scrollHeight: 900 }), false);
});

test("a search is kept for its own page and list, and a different person at this tab finds none", () => {
  forgetKeptLists();
  bindListsToUser("u1");
  const key = listKey("/clients/a/fixed-assets/", "Search the asset register", "a");
  keepList(key, { query: "pune", sort: { key: "cost", dir: "desc" } });
  assert.deepEqual(keptList(key), { query: "pune", sort: { key: "cost", dir: "desc" } });
  assert.equal(keptList(listKey("/clients/b/fixed-assets/", "Search the asset register", "b")), undefined);
  assert.equal(keptList(listKey("/clients/a/fixed-assets/", "Search the asset register", "b")), undefined, "a screen of the practice, with another client picked on it");
  bindListsToUser("u1");
  assert.ok(keptList(key), "the same person's token being refreshed takes nothing away");
  bindListsToUser(null);
  assert.equal(keptList(key), undefined);
});
