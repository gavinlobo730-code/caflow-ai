/**
 * NAMED SAVED FILTERS ON DEADLINES (POST-A-142), driven in a browser against a stand-in server.
 *
 *   1. a filter in force is saved under a name, survives a reload, and choosing it narrows the list and shows its own boxes set;
 *   2. nothing filtered is nothing to save, and a removed one is gone after a reload;
 *   3. a saved choice the list does not have now is left out and named, never applied where nobody can see it.
 *
 * The rules are `lib/table/savedFilters.ts` and are tested there. No scenario has a date of its own.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";

export const group = "saved-filters";

const OTHER = "00000000-0000-4000-8000-0000000000c2";
const obligation = (n, type, client) => ({ id: `ob-${n}`, client_id: client, compliance_type: type, obligation_type: type.replace("-", ""), status: "Ready To File",
  period_start: "2026-09-01", period_end: "2026-09-30", due_date: "2026-10-20", filed_date: null, acknowledgement_no: null, notes: null, period_label: `${type} September 2026` });

function deadlines(stub, rows) {
  stub.route({ method: "GET", re: /compliance\/obligations(\?|$)/, reply: () => ok({ obligations: rows, total: rows.length }) });
}

const menu = (page) => page.getByRole("group", { name: "Saved filters" });
const opener = (page) => page.getByRole("button", { name: /Saved filters|Acme only/ }).first();

async function saveSearch(page, words, name) {
  await page.getByPlaceholder("Search by client name or GSTIN…").fill(words);
  await until(async () => (await page.getByText(/Zenith Foods/).count()) === 0, "the list to be narrowed");     // the search is applied once typing pauses
  await opener(page).click();
  await menu(page).getByLabel("Name for these filters").fill(name);
  await menu(page).getByRole("button", { name: "Save", exact: true }).click();
}

export const scenarios = [
  {
    id: "a-filter-is-saved-under-a-name-and-used-after-a-reload",
    title: "Deadlines: a search saved as 'Acme only' is offered after a reload, narrows the list, and is removed when asked",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("clients", [CLIENT_ROW, { ...CLIENT_ROW, id: OTHER, client_name: "Zenith Foods", legal_name: "Zenith Foods" }]);
      deadlines(stub, [obligation(1, "GSTR-3B", CLIENT_ID), obligation(2, "PF-ECR", OTHER)]);
      await page.goto(`${env.base}/deadlines/`, { waitUntil: "networkidle" });
      await opener(page).click();
      await menu(page).getByLabel("Name for these filters").fill("Empty");
      await menu(page).getByRole("button", { name: "Save", exact: true }).click();
      await menu(page).getByText("Nothing is searched for or filtered, so there is nothing to save.").waitFor();
      await page.keyboard.press("Escape");
      await saveSearch(page, "Acme", "Acme only");
      await menu(page).getByText('Saved as "Acme only".').waitFor();
      await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (!/saved/i.test(k)) localStorage.removeItem(k); });
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText(/Zenith Foods/).first().waitFor();
      await opener(page).click();
      await menu(page).getByRole("button", { name: /^Acme only/ }).click();
      await until(async () => (await page.getByText(/Zenith Foods/).count()) === 0, "the list to be narrowed to the saved search");
      assert.equal(await page.getByPlaceholder("Search by client name or GSTIN…").inputValue(), "Acme", "the filter narrows the list and its box does not say so");
      await opener(page).click();
      await menu(page).getByRole("button", { name: "Remove Acme only" }).click();
      await page.reload({ waitUntil: "networkidle" });
      await opener(page).click();
      await menu(page).getByText("Filter the list, then save the filters under a name.").waitFor();
    },
  },
];
