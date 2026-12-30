// POST-B-091 — which of the client's GST registrations an invoice or a note is issued under, as the editors show and send it.
//
// Run with:
//   node --experimental-strip-types --test lib/invoices/documentRegistration.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  documentOptions, offersAChoice, registrationOptionLabel, registrationPayload, shownGstin, supplierStateFor,
  type DocumentRegistrationOption,
} from "./documentRegistration.ts";

const MAIN = "27AAPFU0939F1ZV";
const KA = "29AAPFU0939F1ZR";
const ISD = "24AAPFU0939F1ZX";
const main: DocumentRegistrationOption = { gstin: MAIN, state_code: "27", label: `${MAIN} · Acme · primary`, is_primary: true,
  files_gstr1_and_3b: true };
const ka: DocumentRegistrationOption = { gstin: KA, state_code: "29", label: `${KA} · Acme Bengaluru`, is_primary: false,
  files_gstr1_and_3b: true };
const isd: DocumentRegistrationOption = { gstin: ISD, state_code: "24", label: ISD, is_primary: false, files_gstr1_and_3b: false, files_gstr6: true };
const deductor: DocumentRegistrationOption = { gstin: "07AAPFU0939F1ZX", state_code: "07", label: "deductor", is_primary: false, files_gstr1_and_3b: false, files_gstr6: false };

test("a client with one registration is offered no choice, and one with two is", () => {
  assert.equal(offersAChoice([main], null), false);
  assert.equal(offersAChoice([main, isd], null), false, "a registration that issues no tax invoice is not a choice");
  assert.equal(offersAChoice([main, ka], null), true);
  assert.deepEqual(documentOptions([main, ka, isd], null).map((r) => r.gstin), [MAIN, KA]);
});

test("a supplier's document may be received by a distributor, and by no other registration that files another return", () => {
  assert.equal(offersAChoice([main, isd], null, true), true);
  assert.deepEqual(documentOptions([main, deductor, isd], null, true).map((r) => r.gstin), [MAIN, ISD]);
  assert.deepEqual(documentOptions([main, deductor, isd], null).map((r) => r.gstin), [MAIN]);
  assert.equal(supplierStateFor([main, isd], ISD, "27"), "24", "the bill is received in the distributor's own State");
});

test("a non-resident taxable person issues tax invoices and receives bills, so its registration is a choice for both (POST-A-966)", () => {
  const abroad: DocumentRegistrationOption = { gstin: KA, state_code: "29", label: "non-resident", is_primary: false, files_gstr1_and_3b: false, files_gstr5: true };
  assert.deepEqual(documentOptions([main, abroad, isd], null).map((r) => r.gstin), [MAIN, KA]);
  assert.deepEqual(documentOptions([main, abroad], null, true).map((r) => r.gstin), [MAIN, KA]);
});

test("what the document already carries is shown, never replaced, even when it is not offered", () => {
  assert.deepEqual(documentOptions([main, isd], ISD).map((r) => r.gstin), [MAIN, ISD]);
  assert.equal(shownGstin([main, ka], null), MAIN, "none stored is the main registration");
  assert.equal(shownGstin([main, ka], KA.toLowerCase()), KA);
});

test("the preview is supplied from the chosen additional registration's state, and from the client's own for the main one", () => {
  assert.equal(supplierStateFor([main, ka], KA, "27"), "29");
  assert.equal(supplierStateFor([main, ka], MAIN, "27"), "27");
  assert.equal(supplierStateFor([main, ka], null, "27"), "27");
});

test("a request carries a registration only when it changes what is stored", () => {
  assert.deepEqual(registrationPayload([main, ka], MAIN, null), {}, "a new document under the main registration sends nothing");
  assert.deepEqual(registrationPayload([main, ka], KA, null), { registration_gstin: KA });
  assert.deepEqual(registrationPayload([main, ka], KA, KA), {}, "unchanged");
  assert.deepEqual(registrationPayload([main, ka], MAIN, KA), { registration_gstin: MAIN },
    "going back to the main registration sends its GSTIN: a null on an edit reads 'not sent'");
  assert.deepEqual(registrationPayload([], null, null), {});
});

test("an option names the main registration through the server's label and says when one ended", () => {
  assert.equal(registrationOptionLabel(main), `${MAIN} · Acme · primary`);
  assert.equal(registrationOptionLabel({ ...ka, effective_to: "2026-10-31" }), `${KA} · Acme Bengaluru — ended 2026-10-31`);
});
