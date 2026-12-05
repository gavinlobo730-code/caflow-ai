/**
 * A CLIENT SENDS A FILE THROUGH THE PORTAL AGAINST A REQUEST, AND THE SCREEN STATES THE SERVER'S LIMITS AND ANSWER (POST-B-327),
 * driven in a browser.
 *
 * Against a stubbed server, in Chromium, on the client portal's Document Requests:
 *
 *   1. the server's sentence about what may be sent is shown above the list; choosing a file sends it once, as multipart, to the
 *      request's own upload route for the client being looked at, and the server's answer is shown: the file's name and that the
 *      accountant has been told, and the request reads received;
 *   2. a file the server refuses is answered in the server's own words, and the request still reads still needed.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "portal-upload";

const UPLOAD = /\/api\/portal\/self\/document-requests\/r-1\/upload$/;
const POLICY = {
  accepted: ["pdf", "png", "jpg", "jpeg", "heic", "xlsx", "xls"], max_bytes: 10485760, files_per_request: 20, scanned_for_viruses: false,
  sentence: "You can send a PDF, a photo or an Excel file against each request, up to 10 MB each and 20 files a request.",
};
const REQUEST = { id: "r-1", title: "Bank statement for March", description: null, is_urgent: true, status: "pending",
                  fulfilled_at: null, created_at: "2026-12-01T10:00:00+05:30" };
const PDF = Buffer.from("%PDF-1.7\n% a statement\n%%EOF\n");

async function openRequests(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /api\/portal\/memberships$/, reply: () => ok({ memberships: [{ client_id: CLIENT_ID, name: "Acme Traders" }] }) });
  stub.route({ method: "GET", re: /api\/portal\/dashboard$/, reply: () => ok({ client_id: CLIENT_ID, contact: { email: null, name: "Meena" },
    sections: [{ key: "requests", label: "Document Requests", available: true, note: null }] }) });
  stub.route({ method: "GET", re: /api\/portal\/dues$/, reply: () => ok({ dues: [], total_outstanding_paise: 0, overdue_paise: 0, overdue_count: 0, available: true }) });
  stub.route({ method: "GET", re: /api\/portal\/self\/document-requests$/, reply: () => ok({ requests: [REQUEST], upload: POLICY }) });
  await page.goto(`${env.base}/portal/dashboard/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Document Requests" }).first().click();
  await page.getByText(POLICY.sentence).waitFor();
}

const box = (page) => page.getByLabel("Send a file for Bank statement for March", { exact: true });
const said = (page) => page.locator('[data-request-upload="r-1"] [aria-live]');

export const scenarios = [
  {
    id: "a-file-is-sent-once-to-its-request-and-the-servers-answer-is-shown",
    title: "the server's limits are shown; a chosen file is sent once, as multipart, for this client; the answer and the received state are shown",
    async run(env) {
      const { page } = env;
      const posts = [];
      env.stub.route({ method: "POST", re: UPLOAD, reply: (req, body) => {
        posts.push({ type: String(req.headers["content-type"] || ""), client: req.headers["x-portal-client-id"], size: String(body ?? "").length });
        return ok({ document: { id: "d-1", file_name: "statement.pdf", file_size: PDF.length, created_at: null },
                    request: { id: "r-1", status: "fulfilled", fulfilled_at: "2026-12-05T10:00:00+05:30" }, files_sent: 1 });
      } });
      await openRequests(env);
      assert.equal(await box(page).getAttribute("accept"), ".pdf,.png,.jpg,.jpeg,.heic,.xlsx,.xls", "the picker offers the server's list");
      assert.match(await page.locator("body").innerText(), /still needed/);
      await box(page).setInputFiles({ name: "statement.pdf", mimeType: "application/pdf", buffer: PDF });
      await until(async () => /Sent statement\.pdf/.test(await said(page).innerText()), "the server's answer");
      assert.equal(posts.length, 1, "the file was sent more than once, or not at all");
      assert.match(posts[0].type, /^multipart\/form-data/);
      assert.equal(posts[0].client, CLIENT_ID, "the upload did not say which client it is for");
      assert.match(await said(page).innerText(), /Your accountant has been told it has arrived\./);
      await until(async () => /received/.test(await page.locator("body").innerText()), "the request to read received");
    },
  },
  {
    id: "a-refused-file-is-answered-in-the-servers-words",
    title: "a file the server refuses is answered in its own words, and the request still reads still needed",
    async run(env) {
      const { page } = env;
      const sentence = "That kind of file cannot be uploaded here. Accepted: .heic, .jpeg, .jpg, .pdf, .png, .xls, .xlsx.";
      env.stub.route({ method: "POST", re: UPLOAD, ...refuse(sentence, 415) });
      await openRequests(env);
      await box(page).setInputFiles({ name: "ledger.csv", mimeType: "text/csv", buffer: Buffer.from("date,amount\n") });
      await until(async () => (await said(page).innerText()).includes(sentence), "the refusal");
      assert.equal(await said(page).getAttribute("role"), "alert");
      assert.match(await page.locator("body").innerText(), /still needed/);
    },
  },
];
