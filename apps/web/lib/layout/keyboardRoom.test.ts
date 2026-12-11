import test from "node:test";
import assert from "node:assert/strict";
import { EDGE_MARGIN_PX, KEYBOARD_MIN_PX, isTypingTarget, keyboardRoom, needsMoving, visibleTop } from "./keyboardRoom.ts";

test("the keyboard's room is what the visible part leaves at the bottom, and the browser's own bars are not a keyboard", () => {
  // An iPhone, 844 tall, with a 336-pixel keyboard and the page panned 0: 336 at the bottom.
  assert.equal(keyboardRoom(844, { top: 0, height: 508 }), 336);
  // Panned 120 to keep the box in view: the room below is what is left after the pan.
  assert.equal(keyboardRoom(844, { top: 120, height: 508 }), 216);
  // The address bar collapsing changes the height by a few dozen pixels: no keyboard.
  assert.equal(keyboardRoom(844, { top: 0, height: 790 }), 0);
  assert.equal(keyboardRoom(844, { top: 0, height: 844 - KEYBOARD_MIN_PX + 1 }), 0);
  assert.equal(keyboardRoom(844, { top: 0, height: 844 - KEYBOARD_MIN_PX }), KEYBOARD_MIN_PX);
  // Nothing readable is no keyboard, never a negative or a nonsense room.
  assert.equal(keyboardRoom(844, { top: 0, height: Number.NaN }), 0);
  assert.equal(keyboardRoom(500, { top: 0, height: 844 }), 0);
});

test("the visible part's top is never below zero", () => {
  assert.equal(visibleTop({ top: 120.4, height: 500 }), 120);
  assert.equal(visibleTop({ top: -8, height: 500 }), 0);
  assert.equal(visibleTop({ top: Number.NaN, height: 500 }), 0);
});

test("a box under the keyboard, above the visible part or at its very edge is moved; one well inside is left alone", () => {
  const area = { top: 0, height: 508 };
  assert.equal(needsMoving({ top: 600, bottom: 648 }, area), true, "under the keyboard");
  assert.equal(needsMoving({ top: 470, bottom: 508 - EDGE_MARGIN_PX + 1 }, area), true, "touching the keyboard");
  assert.equal(needsMoving({ top: 200, bottom: 248 }, area), false, "in plain view");
  assert.equal(needsMoving({ top: 100, bottom: 148 }, { top: 120, height: 508 }), true, "panned past it");
});

test("only a box a person types into opens the keyboard", () => {
  assert.equal(isTypingTarget("INPUT", "text", false), true);
  assert.equal(isTypingTarget("input", null, false), true, "an input with no type is a text box");
  assert.equal(isTypingTarget("input", "tel", false), true);
  assert.equal(isTypingTarget("input", "password", false), true);
  assert.equal(isTypingTarget("textarea", null, false), true);
  assert.equal(isTypingTarget("div", null, true), true, "an editable area");
  assert.equal(isTypingTarget("input", "checkbox", false), false);
  assert.equal(isTypingTarget("input", "submit", false), false);
  assert.equal(isTypingTarget("button", null, false), false);
});
