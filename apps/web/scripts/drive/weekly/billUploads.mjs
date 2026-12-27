/**
 * A BILL THAT LOOKS ALREADY ENTERED WAITS FOR A PERSON (POST-B-083), driven in a browser against a stand-in server.
 *
 *   1. the tab says what waits for a person; the row says why it looks entered and offers the two answers, and no draft to open;
 *   2. "a different bill" makes the draft; "the same bill" sets it aside, where it can still be taken up;
 *   3. a drafted row whose bill has been received since says so.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";

export const group = "bill-uploads";

const WHY = "This supplier already has bill INV-7 dated 20 Nov 2026 (received) with the same number. Check it is not entered twice.";
const item = (over = {}) => ({ id: "u-1", batch_id: "b", file_name: "sharma.pdf", status: "looks_entered", reading: { confidence: 0.9, extracted: {} }, warnings: [WHY],
  error: null, bill_id: null, bill_status: null, created_at: "2026-12-27T04:00:00Z", may_read_again: false, ...over });

async function open(env, items) {
  const { page, stub } = env;
  const sent = [];
  let now = items;
  const waiting = () => ({ drafts: now.filter((i) => i.status === "drafted" && i.bill_status === "draft").length, looks_entered: now.filter((i) => i.status === "looks_entered").length, needs_vendor: 0, failed: 0 });
  stub.route({ method: "GET", re: /purchase-bills\/uploads(\?|$)/, reply: () => ok({ items: now, waiting: waiting() }) });
  stub.route({ method: "POST", re: /uploads\/u-1\/different-bill$/, reply: () => { sent.push("different"); now = [item({ status: "drafted", warnings: [], bill_id: "bill-1", bill_status: "draft" })]; return ok(now[0]); } });
  stub.route({ method: "POST", re: /uploads\/u-1\/same-bill$/, reply: () => { sent.push("same"); now = [item({ status: "set_aside" })]; return ok(now[0]); } });
  await page.goto(env.at("/purchases/?tab=uploads"));
  await page.getByText("sharma.pdf", { exact: true }).waitFor();
  return sent;
}

export const scenarios = [
  {
    id: "a-bill-that-looks-entered-is-answered",
    title: "Purchases > Upload bills: a bill that looks already entered is the same one, then is taken up as a different one",
    async run(env) {
      const { page } = env;
      const sent = await open(env, [item()]);
      await page.locator("[data-bills-waiting]").getByText("Waiting for you: 1 that looks already entered.").waitFor();
      await page.getByText(WHY).waitFor();
      assert.equal(await page.getByRole("link", { name: "Open the draft" }).count(), 0, "a draft was offered before the question was answered");
      await page.getByRole("button", { name: "sharma.pdf is the same bill" }).click();
      await page.getByText("Set aside: the same bill").waitFor();
      assert.equal(await page.locator("[data-bills-waiting]").count(), 0, "a file set aside was counted as waiting");
      assert.equal(await page.getByRole("button", { name: "sharma.pdf is the same bill" }).count(), 0);
      await page.getByRole("button", { name: "sharma.pdf is a different bill" }).click();
      await page.getByText("Draft bill made").waitFor();
      await page.getByRole("link", { name: "Open the draft" }).waitFor();
      await page.getByText("Waiting for you: 1 draft to check and receive.").waitFor();
      assert.deepEqual(sent, ["same", "different"]);
    },
  },
  {
    id: "a-received-bill-is-not-called-a-draft",
    title: "Purchases > Upload bills: a row whose bill has been received since says so, and does not count as waiting",
    async run(env) {
      const { page } = env;
      await open(env, [item({ status: "drafted", warnings: [], bill_id: "bill-1", bill_status: "received" })]);
      await page.getByText("Bill received").waitFor();
      await page.getByRole("link", { name: "Open the bill" }).waitFor();
      assert.equal(await page.locator("[data-bills-waiting]").count(), 0);
    },
  },
];
