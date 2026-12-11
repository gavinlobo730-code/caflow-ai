// The general AI shows the person's own tasks and a change it proposes waits for Confirm (POST-A-677, the owner's design of
// 7-12-2026, IST). The server builds the task list and gives it to the model with every client as a placeholder; this screen
// shows the same list, numbered the same way, with the names, to the person only. A change the model proposes comes back as a
// proposal: nothing changes until the person presses Confirm, which goes through the Tasks screen's own update.
//
// Run with: node --experimental-strip-types --test scripts/the-general-ai-shows-your-tasks-and-a-change-waits-for-confirm.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => stripComments(fs.readFileSync(path.join(WEB, p), "utf8"));
const PAGE = read("app/copilot/page.tsx");
const CARD = read("components/ai/MyTasks.tsx");

test("the page shows the person's tasks from the server's list and refreshes it from each reply", () => {
  assert.match(PAGE, /<MyTasksPanel tasks=\{myTasks\}/);
  assert.match(PAGE, /api\.copilotV2\.myTasks\(\)/);
  assert.match(PAGE, /Array\.isArray\(res\.data\.my_tasks\)/, "the T numbers on screen must be the ones the reply used");
});

test("a proposed change is drawn as a card with Confirm, and the card is the only place the task is written", () => {
  assert.match(PAGE, /msg\.metadata\?\.proposed_update && \(\s*<ProposedTaskChangeCard change=\{msg\.metadata\.proposed_update\}/);
  assert.doesNotMatch(PAGE, /api\.tasks\.update/, "the page itself must not write a task");
  const writes = CARD.match(/api\.tasks\.update\(/g) ?? [];
  assert.equal(writes.length, 1);
  const confirmBody = CARD.slice(CARD.indexOf("const confirm = async"), CARD.indexOf("return (", CARD.indexOf("const confirm = async")));
  assert.match(confirmBody, /api\.tasks\.update\(change\.task_id/);
  assert.match(CARD, /onClick=\{\(\) => confirm\(\)\}>Confirm</);
  assert.doesNotMatch(CARD, /useEffect\(/, "nothing may apply a proposal by itself when the card appears");
});

test("the list says when it could not be read, and the page says what the AI is given", () => {
  assert.match(CARD, /\{error \? \(/);
  assert.match(CARD, /no client&apos;s name/);
});

test("what the retired AI Assistant page left in the browser is removed", () => {
  assert.match(PAGE, /localStorage\.removeItem\("ps-ai-assistant-history-v1"\)/);
});
