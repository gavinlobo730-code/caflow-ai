// POST-B-116 — the e-way bill portal's two bulk files are made by the server from the bills ticked, and saved as they came.
//
// Run with:
//   node --experimental-strip-types --test scripts/the-e-way-portals-files-are-the-servers-and-each-button-asks-for-its-own-bills.test.ts
//
// THE RULES
//     * the browser builds no part of a file: it saves the text it was given, through the one component both portals' files use;
//     * the upload file is asked for with the drafts alone and the vehicle file with the numbered bills alone;
//     * a bill the portal has numbered is not changed here;
//     * the offer asks the permission each route asks.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const code = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8").replace(/\/\*[\s\S]*?\*\//g, " ").replace(/^\s*\/\/.*$/gm, " ");
const FILE = code("components/gst/EwayPortalFile.tsx");
const REGISTER = code("components/gst/EwayBillRegister.tsx");

test("the browser writes none of either file", () => {
  assert.match(FILE, /<PortalFiles made=\{made\}/);
  assert.doesNotMatch(FILE, /JSON\.stringify|billLists|vehicleUpdts|triggerDownload/);
  assert.match(code("components/gst/IrpUploadFile.tsx"), /<PortalFiles made=\{made\}/, "the two portals' files are saved by two pieces of code");
});

test("each button sends the bills it is for", () => {
  assert.match(FILE, /api\.ewayBill\.uploadFile\(clientId, drafts\)/);
  assert.match(FILE, /api\.ewayBill\.vehicleFile\(clientId, numbered, change\)/);
  assert.match(REGISTER, /drafts=\{chosen\.filter\(\(r\) => r\.status === "draft"\)/);
  assert.match(REGISTER, /numbered=\{chosen\.filter\(\(r\) => r\.status !== "draft"\)/);
});

test("only a draft is completed here", () => {
  assert.match(REGISTER, /mayPrepare && r\.status === "draft" && \(\s*<Button[\s\S]{0,220}?>Complete it</);
});

test("the offer asks the pair every one of the three routes asks", () => {
  const routes = fs.readFileSync(path.join(WEB, "..", "api", "routers", "eway_bill.py"), "utf8");
  for (const name of ["make_the_portals_generation_file", "make_the_portals_vehicle_file", "complete_a_draft"]) {
    const pair = new RegExp(`def ${name}\\([\\s\\S]{0,260}?rbac\\("(\\w+)", "(\\w+)"\\)`).exec(routes);
    assert.deepEqual(pair?.slice(1), ["gst", "compute"], `${name}: the route's permission is not what the screen asks`);
  }
  assert.ok(FILE.includes('can("gst", "compute")') && REGISTER.includes('can("gst", "compute")'));
});
