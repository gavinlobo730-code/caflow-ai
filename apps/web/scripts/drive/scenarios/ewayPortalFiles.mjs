/**
 * The e-way bill portal's two bulk files (POST-B-116), pressed on the client's e-way bill register: a draft completed, a draft and a numbered bill ticked, the
 * upload file saved exactly as the server wrote it, and the vehicle file asked for with the day typed as a person types it. A source guard cannot see that a
 * cleared box is sent as null, that each button sends only the bills it is for, or that a refusal leaves what was typed where it was.
 */
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "eway-files";
const modalOf = (page) => page.locator('[role="dialog"]');

const row = (over) => ({ id: "ew-1", status: "draft", ewb_number: null, ewb_date: null, ewb_valid_upto: null, invoice_number: "INV-1", delivery_challan_id: null, vehicle_number: null,
  transport_mode: "road", vehicle_type: "regular", distance_km: 840, taxable_value_paise: 6000000, dispatch_from: "27", ship_to: "33", goods_description: "Steel brackets", hsn_code: "7308",
  ship_to_address: "Plot 9", ship_to_place: "Hosur", ship_to_pincode: null, created_at: "2026-12-15T00:00:00Z", ...over });
const ROWS = [
  row({}),
  row({ id: "ew-2", status: "generated", ewb_number: "291000000001", ewb_date: "2026-12-15", ewb_valid_upto: "2026-12-22", invoice_number: "INV-2" }),
  row({ id: "ew-3", status: "cancelled", ewb_number: "291000000003", invoice_number: "INV-3" }),
];
const CONTENT = '{"version":"1.1.1026","billLists":[{"docNo":"INV-1"}]}';
const NOT_PROVEN = "It has not been loaded on the portal yet, so load a small one first.";
const file = (name) => ({ name, gstin: "27AAPFU0939F1ZV", documents: 1, content: CONTENT });
const said = (over) => ({ id: "ew-1", number: "INV-1", ewb_number: null, party: "Sample Buyer", ready: true, problems: [], ...over });

export const scenarios = [{
  id: "a-draft-is-completed-and-the-portals-two-files-are-made-from-what-was-ticked",
  title: "the e-way bill register completes a draft, makes the portal's upload file from drafts and its vehicle file from numbered bills, and names what was left out",
  async run(env) {
    const { page, stub, base } = env;
    const sent = { patch: [], upload: [], vehicle: [] };
    const read = (body) => (typeof body === "string" ? JSON.parse(body) : body);
    let refuse = true;
    stub.route({ method: "GET", re: /eway-bill\/records\?/, reply: () => ok({ records: ROWS, returned: 3, has_more: false, limit: 100, max_limit: 500 }) });
    stub.route({ method: "PATCH", re: /eway-bill\/records\/ew-1$/, reply: (_req, body) => {
      sent.patch.push(read(body));
      const answer = refuse ? { success: false, data: null, error: "The pincode is not six digits." } : ok(ROWS[0]);
      refuse = false;
      return answer;
    } });
    stub.route({ method: "POST", re: /eway-bill\/upload-file$/, reply: (_req, body) => {
      sent.upload.push(read(body));
      return ok({ ready: 1, left_out: 1, not_proven: NOT_PROVEN, files: [file("eway-bills.json")],
        documents: [said({}), said({ id: "ew-9", number: "INV-9", ready: false, problems: ["The vehicle's number is not recorded."] })] });
    } });
    stub.route({ method: "POST", re: /eway-bill\/vehicle-file$/, reply: (_req, body) => {
      sent.vehicle.push(read(body));
      return ok({ ready: 1, left_out: 0, not_proven: NOT_PROVEN, files: [file("eway-vehicle.json")], documents: [said({ id: "ew-2", ewb_number: "291000000001" })] });
    } });

    await page.goto(`${base}/clients/${CLIENT_ID}/reports/?report=eway-bills`, { waitUntil: "networkidle" });
    const upload = page.getByRole("button", { name: "Make the upload file" }), vehicle = page.getByRole("button", { name: "Change the vehicle", exact: true });
    await upload.waitFor();
    assert.equal(await upload.isDisabled() && await vehicle.isDisabled(), true, "a file of no bills can be asked for");
    assert.equal(await page.getByLabel("Tick the e-way bill of INV-3").count(), 0, "a cancelled bill can be ticked");
    assert.equal(await page.getByRole("button", { name: "Complete it" }).count(), 1, "a bill the portal has numbered can be changed here");

    await page.getByRole("button", { name: "Complete it" }).click();
    const form = modalOf(page);
    await form.getByLabel("Ship to pincode").fill("635109");
    await form.getByLabel("Distance (km)").fill("");
    await form.getByLabel("Transport mode").selectOption("road");
    await form.getByLabel("Vehicle number").fill("MH12AB1234");
    await form.getByRole("button", { name: "Save", exact: true }).click();
    await form.getByText("The pincode is not six digits.").waitFor();
    assert.equal(await form.getByLabel("Vehicle number").inputValue(), "MH12AB1234", "a refusal took away what was typed");
    await form.getByRole("button", { name: "Save", exact: true }).click();
    await form.waitFor({ state: "detached" });
    const kept = sent.patch.at(-1);
    assert.deepEqual([kept.ship_to_pincode, kept.ship_to_place, kept.vehicle_number, kept.distance_km, kept.transporter_id], ["635109", "Hosur", "MH12AB1234", null, null]);

    await page.getByLabel("Tick the e-way bill of INV-1").check();
    await page.getByLabel("Tick the e-way bill of INV-2").check();
    await page.getByText("1 prepared bill and 1 bill with a number ticked").waitFor();
    await upload.click();
    await page.getByText("1 bill was left out").waitFor();
    await page.getByText("The vehicle's number is not recorded.").waitFor();
    await page.getByText(NOT_PROVEN).waitFor();
    assert.deepEqual(sent.upload, [{ client_id: CLIENT_ID, record_ids: ["ew-1"] }]);
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download" }).click()]);
    assert.equal(await fs.readFile(await download.path(), "utf8"), CONTENT, "the file saved is not the server's");

    await vehicle.click();
    const change = modalOf(page);
    await change.getByLabel("Why").selectOption("1");
    await change.getByLabel("Place the goods go on from").fill("Kolhapur");
    await change.getByLabel("Transport mode").selectOption("road");   // how the goods go on, and in what, are asked (POST-A-998)
    await change.getByLabel("Vehicle number").fill("MH09CD4321");
    await change.locator('input[aria-label="Transport document date"]').fill("15/07/2026");
    await change.getByRole("button", { name: "Make the vehicle file" }).click();
    await change.getByText(/^Choose the vehicle type/).waitFor();
    assert.deepEqual(sent.vehicle, [], "a file was asked for with the vehicle type unsaid");
    await change.getByLabel("Vehicle type").selectOption("regular");
    await change.getByRole("button", { name: "Make the vehicle file" }).click();
    await change.waitFor({ state: "detached" });
    await page.getByText("eway-vehicle.json").waitFor();
    assert.deepEqual(sent.vehicle, [{ client_id: CLIENT_ID, record_ids: ["ew-2"], reason: 1, from_place: "Kolhapur", transport_mode: "road", vehicle_number: "MH09CD4321",
      vehicle_type: "regular", transport_doc_date: "2026-07-15" }]);
    await page.getByLabel("Tick the e-way bill of INV-1").uncheck();
    await page.getByText("0 prepared bills and 1 bill with a number ticked").waitFor();
    assert.equal(await page.getByRole("button", { name: "Download" }).count(), 0, "an answer about two bills is still shown for one");
  },
}];
