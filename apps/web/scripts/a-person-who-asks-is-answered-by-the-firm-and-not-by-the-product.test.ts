/**
 * WHICH RECORDS ARE THE PERSON, AND WHO THEY WERE SHARED WITH, IS THE FIRM'S ANSWER (POST-A-954; DPDP Act, section 11(1)). The panel on an open
 * request offers records and lines; nothing is ticked as the person's by itself, a line starts ticked only as the server said, a changed tick takes
 * the prepared answer away, and nothing here sends anything or closes the request.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const code = (rel: string) => readFileSync(join(WEB, rel), "utf8").replace(/\/\*[\s\S]*?\*\//g, " ").replace(/^\s*\/\/.*$/gm, " ");
const PANEL = code("components/settings/AnswerARequest.tsx");
const PAGE = code("app/settings/data-protection/page.tsx");

test("no record is taken to be the person until somebody ticks it, and a changed tick takes the prepared answer away", () => {
  assert.match(PANEL, /setFound\(got\); setTheirs\(\{\}\)/);
  assert.match(PANEL, /setTheirs\(\(t\) => \(\{ \.\.\.t, \[key\]: e\.target\.checked \}\)\); setAnswer\(null\)/);
  assert.match(PANEL, /disabled=\{picked\.length === 0\}/);
});

test("a line of who it was shared with starts as the server said and only what is ticked is sent for", () => {
  assert.match(PANEL, /setTicked\(Object\.fromEntries\(got\.shared\.map\(\(s\) => \[s\.key, s\.ticked\]\)\)\)/);
  assert.match(PANEL, /ticked: Object\.keys\(ticked\)\.filter\(\(k\) => ticked\[k\]\)/);
  assert.match(PANEL, /s\.evidence \?\?/);
});

test("what was not searched, and what the caller may not see, is on the screen", () => {
  assert.match(PANEL, /\{found\.not_searched\}/);
  assert.match(PANEL, /found\.not_looked_at\.length > 0/);
  assert.match(PANEL, /found\.more_of\.length > 0/);
});

test("the panel sends nothing and closes nothing, and is offered only where the answer starts from the person's records", () => {
  assert.ok(!/changeRequest|send|mailto/i.test(PANEL.replace(/send it to the person yourself/, "")), "the panel does more than prepare");
  assert.match(PAGE, /FINDS_RECORDS[^=]*= new Set<DataPrincipalRequestKind>\(\["access", "correction", "erasure"\]\)/);
  assert.match(PAGE, /r\.status === "open" && answering === r\.id && <AnswerARequest request=\{r\} \/>/);
});
