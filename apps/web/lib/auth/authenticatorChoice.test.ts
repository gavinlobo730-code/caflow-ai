// Which authenticator app a code is asked from (POST-A-647) — run with:
//   node --experimental-strip-types --test lib/auth/authenticatorChoice.test.ts
//
// A person with two authenticator apps was always asked for the first app's code at sign-in and before a sensitive action, so a
// person holding only the other app was locked out. These hold the choice, and the source side holds that both doors use it.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  chosenAuthenticator, rememberAuthenticator, rememberedAuthenticator, verifiedAuthenticators, REMEMBERED_AUTHENTICATOR_KEY,
} from "./authenticatorChoice.ts";

const WEB = path.join(import.meta.dirname, "..", "..");

test("only verified authenticator apps are offered, each by the name the person gave it", () => {
  const apps = verifiedAuthenticators({ totp: [
    { id: "a", friendly_name: "Office phone", status: "verified", factor_type: "totp" },
    { id: "b", friendly_name: " Spare  ", status: "verified", factor_type: "totp" },
    { id: "c", friendly_name: "Half added", status: "unverified", factor_type: "totp" },
    { id: "d", friendly_name: "A phone number", status: "verified", factor_type: "phone" },
  ] });
  assert.deepEqual(apps, [{ id: "a", name: "Office phone" }, { id: "b", name: "Spare" }]);
});

test("an app with no name is numbered by its place, and two apps that share a name are told apart", () => {
  assert.deepEqual(verifiedAuthenticators({ totp: [{ id: "a" }, { id: "b", friendly_name: "" }] }),
    [{ id: "a", name: "Authenticator app 1" }, { id: "b", name: "Authenticator app 2" }]);
  assert.deepEqual(verifiedAuthenticators({ totp: [{ id: "a", friendly_name: "Phone" }, { id: "b", friendly_name: "Phone" },
    { id: "c", friendly_name: "Tablet" }] }),
    [{ id: "a", name: "Phone (1)" }, { id: "b", name: "Phone (2)" }, { id: "c", name: "Tablet" }]);
  assert.deepEqual(verifiedAuthenticators(null), []);
  assert.deepEqual(verifiedAuthenticators({ totp: null }), []);
});

test("the remembered app is asked first while it is still one of the person's, and the first app otherwise", () => {
  const apps = [{ id: "a", name: "A" }, { id: "b", name: "B" }];
  assert.equal(chosenAuthenticator(apps, "b"), "b");
  assert.equal(chosenAuthenticator(apps, "removed"), "a", "an app taken off the account is not asked for");
  assert.equal(chosenAuthenticator(apps, null), "a");
  assert.equal(chosenAuthenticator([], "b"), null);
});

test("the choice is remembered on this browser, and a browser that refuses storage remembers nothing and breaks nothing", () => {
  const kept = new Map<string, string>();
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
  assert.equal(rememberedAuthenticator(store), null);
  rememberAuthenticator("b", store);
  assert.equal(kept.get(REMEMBERED_AUTHENTICATOR_KEY), "b");
  assert.equal(rememberedAuthenticator(store), "b");
  const refusing = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
  assert.equal(rememberedAuthenticator(refusing), null);
  assert.doesNotThrow(() => rememberAuthenticator("b", refusing));
  assert.equal(rememberedAuthenticator(null), null);
});

test("both doors that ask for a code use the choice, and neither asks for the first app by position", () => {
  const login = fs.readFileSync(path.join(WEB, "app", "login", "page.tsx"), "utf8");
  const stepUp = fs.readFileSync(path.join(WEB, "lib", "auth", "freshCodeStepUp.ts"), "utf8");
  for (const [name, src] of [["the sign-in page", login], ["the fresh code", stepUp]] as const) {
    assert.match(src, /verifiedAuthenticators\(/, `${name} does not read the person's apps through the choice`);
    assert.match(src, /chosenAuthenticator\(/, `${name} does not start from the remembered app`);
    assert.match(src, /rememberAuthenticator\(/, `${name} does not remember the app a code was proved from`);
    assert.doesNotMatch(src, /\.totp\b[^\n]*\[0\]|totp\?\.find\(/, `${name} picks an app by position again`);
  }
  assert.match(login, /id="login-mfa-app"/, "the sign-in page offers no choice");
  assert.match(stepUp, /choice:\s*apps\.length > 1/, "the fresh-code prompt offers no choice");
});
