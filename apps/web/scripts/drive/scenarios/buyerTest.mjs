/**
 * WHETHER THE CLIENT IS A BUYER UNDER SECTION 194Q (POST-A-612). A client's Compliance > TDS > Dashboard: the panel asks the server
 * for the buyer test of the purchase year chosen and shows its sentence as sent; an unrecorded preceding year is said, never a nil.
 * Recording the turnover sends the amount the CA typed, read as Indian-grouped rupees into paise, for the PRECEDING year the server
 * named, and the panel reads the test again. A refused save is said in the server's words, and a member without the TDS compute
 * permission is told so, with no box to type in.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "buyer-test";

const EXCLUSION = "A person the Central Government notifies is not a buyer either; no such notification is held here, so check the client is not one.";

function reading(fy, recorded) {
  const start = Number(fy.slice(0, 4)) - 1;
  const prev = `${start}-${String(start + 1).slice(-2)}`;
  const turnover = recorded[prev];
  return {
    financial_year: fy, preceding_year: prev, limit_paise: 10_00_00_000_00, notified_exclusion: EXCLUSION,
    is_buyer: turnover === undefined ? null : turnover > 10_00_00_000_00,
    turnover_paise: turnover ?? null,
    sentence: turnover === undefined
      ? `Whether the client is a buyer turns on its turnover in ${prev}, which is not recorded, so section 194Q is applied as the supplier is marked.`
      : `The client is a buyer: its turnover in ${prev} was recorded.`,
    years: Object.entries(recorded).map(([financial_year, turnover_paise]) => ({ financial_year, turnover_paise, note: null })),
  };
}

async function open(env, { role = "Partner", permissions = ["read", "write", "compute", "approve"], save } = {}) {
  const { page, stub } = env;
  const recorded = {};
  const asked = [];
  const sent = [];
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role, permissions: { tds: permissions } }) });
  stub.route({ method: "GET", re: /api\/tds-workspace\/\?client_id=/, reply: () => ok({ summary: { total_challans: 0, total_deposited_paise: 0, total_returns: 0, total_certificates: 0 } }) });
  stub.route({ method: "GET", re: /api\/tds-workspace\/buyer-turnover\?/, reply: (req) => {
    asked.push(req.url);
    return ok(reading(new URL(req.url, "http://drive.local").searchParams.get("financial_year"), recorded));
  } });
  stub.route({ method: "PUT", re: /api\/tds-workspace\/buyer-turnover$/, ...(save ?? { reply: (_req, raw) => {
    const body = JSON.parse(raw);
    sent.push(body);
    recorded[body.financial_year] = body.turnover_paise;
    return ok({ ...body });
  } }) });
  await page.goto(env.at("/compliance/tds/"), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: "Section 194Q: is the client a buyer?" });
  await until(async () => (await panel.count()) === 1 && /turnover in/.test(await panel.innerText()), "the buyer-test panel");
  return { panel, asked, sent };
}

export const scenarios = [
  {
    id: "buyer-test-records-the-preceding-years-turnover",
    title: "an unrecorded year is said; the turnover typed is sent in paise for the preceding year and the test is read again",
    async run(env) {
      const { panel, asked, sent } = await open(env);
      const fy = await env.page.locator("#buyer-purchase-year").inputValue();
      const prevStart = Number(fy.slice(0, 4)) - 1;
      const prev = `${prevStart}-${String(prevStart + 1).slice(-2)}`;
      assert.match((await panel.innerText()).replace(/\s+/g, " "), new RegExp(`turnover in ${prev}, which is not recorded`));
      assert.match(await panel.innerText(), /no such notification is held here/);
      assert.ok(asked.some((u) => new URL(u, "http://drive.local").searchParams.get("financial_year") === fy), asked.join(" "));
      await env.page.locator("#buyer-turnover-amount").fill("12,50,00,000");
      await env.page.locator("#buyer-turnover-note").fill("From the audited accounts");
      const before = asked.length;
      await panel.getByRole("button", { name: "Record turnover", exact: true }).click();
      await until(async () => sent.length === 1 && asked.length > before, "the save and the second read");
      assert.deepEqual(sent[0], { client_id: sent[0].client_id, financial_year: prev, turnover_paise: 12_50_00_000_00, note: "From the audited accounts" });
      await until(async () => /The client is a buyer/.test(await panel.innerText()), "the test read again");
      const text = (await panel.innerText()).replace(/\s+/g, " ");
      assert.match(text, new RegExp(`Turnover for ${prev} recorded\\.`));
      assert.match(text, /₹12,50,00,000\.00/);
    },
  },
  {
    id: "buyer-test-refused-save-is-said",
    title: "a save the server refuses is said in its own words",
    async run(env) {
      const { panel } = await open(env, { save: refuse("The turnover could not be recorded in this drive.") });
      await env.page.locator("#buyer-turnover-amount").fill("5,00,00,000");
      await panel.getByRole("button", { name: "Record turnover", exact: true }).click();
      await until(async () => (await panel.getByRole("alert").count()) === 1, "the refusal");
      assert.match(await panel.getByRole("alert").innerText(), /could not be recorded in this drive/);
    },
  },
  {
    id: "buyer-test-without-compute-has-no-box",
    title: "a member without the TDS compute permission reads the test and is told why there is no box",
    async run(env) {
      const { panel } = await open(env, { role: "Reviewer", permissions: ["read"] });
      assert.equal(await env.page.locator("#buyer-turnover-amount").count(), 0);
      assert.match(await panel.innerText(), /needs the TDS compute permission/);
    },
  },
];
