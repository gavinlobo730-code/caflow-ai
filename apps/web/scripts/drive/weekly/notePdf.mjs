/**
 * A CREDIT NOTE AND A DEBIT NOTE ARE SAVED AS THE PAPER THE CUSTOMER IS GIVEN (POST-A-922), driven in a browser.
 *
 * Nothing printed either note. The two drawers have a PDF button on an issued note only, because a draft has no number of its own and the server refuses one; a refusal is
 * said beside the button. The delivery challan's own button is driven in `scenarios/challanIssue.mjs`. No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { NOTE_KINDS, openNoteDrawer } from "../flows.mjs";

export const group = "note-pdf";

const REFUSED = "Issue the note first. A draft has no number of its own yet, and nothing has been posted for it.";

const issued = (kind) => ({ ...kind, row: { ...kind.row, status: "issued" } });

async function saved(env, kind) {
  const { page, stub } = env;
  const asked = [];
  let refusing = true;
  const door = new RegExp(`api/${kind.api}/n9/pdf$`);
  stub.route({ method: "GET", re: door, status: () => (refusing ? 422 : 200), reply: (req) => { asked.push(req.method); return refusing ? { detail: REFUSED } : { file: "the note" }; } });
  const drawer = await openNoteDrawer(env, issued(kind));
  const button = drawer.getByRole("button", { name: "PDF", exact: true });
  await button.click();
  await drawer.getByText("Issue the note first.").waitFor();
  refusing = false;
  const file = page.waitForEvent("download");
  await button.click();
  await file;
  await until(async () => await drawer.getByText("Issue the note first.").count() === 0, "the refusal to go once the file is saved");
  assert.equal(asked.length, 2);
}

const kind = (name) => NOTE_KINDS.find((n) => n.name === name);

export const scenarios = [
  { id: "a-credit-note-is-saved-as-a-pdf", title: "Sales > Credit Notes > an issued note > PDF: a refusal is said beside the button, and the next press saves the file",
    run: (env) => saved(env, kind("sales credit note")) },
  { id: "a-debit-note-is-saved-as-a-pdf", title: "Sales > Debit Notes > an issued note > PDF: the same for a debit note",
    run: (env) => saved(env, kind("sales debit note")) },
  { id: "a-draft-note-offers-no-pdf", title: "Sales > Credit Notes > a draft: there is no PDF button",
    async run(env) {
      const drawer = await openNoteDrawer(env, kind("sales credit note"));
      assert.equal(await drawer.getByRole("button", { name: "PDF", exact: true }).count(), 0);
    } },
];
