/**
 * Group: the pages a person signs in, signs up or sets a password through say the refusal they were given (POST-A-669).
 *
 * Four of these pages were opened by other scenarios (the authenticator challenge, the join link, the sign-up link, the recovery
 * link) and none pressed a refused submit; the client portal's activation page was opened by none. A refusal here is the one a
 * person meets before they are inside at all, so a page that drops it leaves them with a button that does nothing. Each scenario
 * has the stand-in refuse the one request the press sends, the API's (`refuseNextWrite`) or the sign-in service's own
 * (`refuseNextAuth`, which answers in the service's shape), and requires the sentence on the page.
 */
import { DRIVE_REFUSAL } from "./dates.mjs";
import { FAKE_USER } from "../fixtures.mjs";
import { ok } from "../stub.mjs";

export const group = "refused-sign-ins";

/** A browser with no session of its own: the sign-in library's stored session is removed before any script runs. */
async function signedOut(page) {
  await page.addInitScript(() => {
    try { for (const k of Object.keys(localStorage)) if (k.startsWith("sb-")) localStorage.removeItem(k); } catch { /* none to clear */ }
  });
}

async function saidOn(page, stub, what) {
  await page.getByText(DRIVE_REFUSAL).first().waitFor({ timeout: 6000 }).catch(() => {
    const sent = stub.allWrites().map((w) => `${w.method} ${w.path}`).join(", ") || "nothing through the API";
    throw new Error(`${what}: the request was refused in words ("${DRIVE_REFUSAL}") and the page said nothing (sent: ${sent})`);
  });
  await stub.quiet();
}

export const scenarios = [
  {
    id: "the-sign-in-page-says-a-refused-sign-in",
    title: "Sign in: a password sign-in the sign-in service refuses says the service's sentence on the page",
    async run(env) {
      const { page, stub } = env;
      await signedOut(page);
      await page.goto(`${env.base}/login/`, { waitUntil: "networkidle" });
      await page.getByLabel("Email address").fill(FAKE_USER.email);
      await page.locator("#login-password").fill("Not-the-password-1");
      stub.refuseNextAuth(/\/auth\/v1\/token/, DRIVE_REFUSAL);
      await page.getByRole("button", { name: /^Sign in/ }).first().click();
      await saidOn(page, stub, "a sign-in");
    },
  },
  {
    id: "the-sign-up-page-says-a-refused-link",
    title: "Sign up: a sign-up link the server refuses to send says the server's sentence on the page",
    async run(env) {
      const { page, stub } = env;
      await signedOut(page);
      await page.goto(`${env.base}/signup/`, { waitUntil: "networkidle" });
      await page.getByLabel("Firm Name").fill("Sharma & Associates");
      await page.getByLabel("Your Full Name").fill("Ravi Sharma");
      await page.getByLabel("Email Address").fill("ravi@sharma.example");
      stub.refuseNextWrite(/\/api\/signup\/link$/, DRIVE_REFUSAL);
      await page.locator("form button[type=submit]").first().click();
      await saidOn(page, stub, "a sign-up link");
    },
  },
  {
    id: "the-join-page-says-a-refused-acceptance",
    title: "Join: an invitation the server refuses to accept says the server's sentence on the page",
    async run(env) {
      const { page, stub } = env;
      await signedOut(page);
      stub.route({ method: "POST", re: /\/api\/identity\/accept-invite\/session$/,
        reply: () => ok({ token_hash: "th-1", verification_type: "magiclink", email: FAKE_USER.email }) });
      await page.goto(`${env.base}/join/?token=tok-live`, { waitUntil: "networkidle" });
      const ready = page.locator("[data-join-ready]");
      await ready.waitFor();
      stub.refuseNextWrite(/\/api\/identity\/accept-invite$/, DRIVE_REFUSAL);
      await ready.getByRole("button", { name: "Accept the invitation" }).click();
      await saidOn(page, stub, "an invitation's acceptance");
    },
  },
  {
    id: "the-password-reset-page-says-a-refused-new-password",
    title: "Reset password: a new password the sign-in service refuses says the service's sentence on the page",
    async run(env) {
      const { page, stub } = env;
      await page.addInitScript(() => {
        try { for (const ref of ["127", "localhost", "placeholder"]) localStorage.removeItem("sb-" + ref + "-auth-token"); } catch { /* nothing to remove */ }
      });
      await page.goto(
        `${env.base}/auth/reset-password/#access_token=smoke.recovery.token&refresh_token=smoke.recovery.refresh&expires_in=3600&token_type=bearer&type=recovery`,
        { waitUntil: "networkidle" });
      await page.getByLabel("New password", { exact: true }).fill("Brand-new-pass-9");
      await page.getByLabel(/Confirm (new )?password/).fill("Brand-new-pass-9");
      stub.refuseNextAuth(/\/auth\/v1\/user/, DRIVE_REFUSAL);
      await page.locator("form button[type=submit]").first().click();
      await saidOn(page, stub, "a new password");
    },
  },
  {
    id: "the-portal-activation-page-says-a-refused-password",
    title: "Client portal activation: a first password the sign-in service refuses says the service's sentence on the page",
    async run(env) {
      const { page, stub } = env;
      await page.goto(`${env.base}/portal/activate/?invite=inv-live`, { waitUntil: "networkidle" });
      await page.locator("#activate-password").fill("Brand-new-pass-9");
      await page.locator("#activate-confirm-password").fill("Brand-new-pass-9");
      stub.refuseNextAuth(/\/auth\/v1\/user/, DRIVE_REFUSAL);
      await page.locator("form button[type=submit]").first().click();
      await saidOn(page, stub, "a portal password");
    },
  },
  {
    id: "the-onboarding-wizard-says-a-refused-password-and-a-refused-firm",
    title: "Onboarding, for a person with no practice yet: the first password, refused by the sign-in service, and then the new practice, refused by the server, each say the sentence on the page",
    async run(env) {
      const { page, stub } = env;
      // Signed in with no practice: the wizard, not the home page.
      stub.setTable("users", []);
      stub.setTable("firms", []);
      await page.goto(`${env.base}/onboarding/`, { waitUntil: "networkidle" });
      await page.getByLabel("Full name").fill("Ravi Sharma");
      await page.getByLabel("Password", { exact: true }).fill("Brand-new-pass-9");
      await page.getByLabel("Confirm password").fill("Brand-new-pass-9");
      stub.refuseNextAuth(/\/auth\/v1\/user/, DRIVE_REFUSAL);
      await page.getByRole("button", { name: /Set Password & Continue|Continue/ }).first().click();
      await saidOn(page, stub, "the first password");
      // The same press again, not refused, moves to the practice's details.
      await page.getByRole("button", { name: /Set Password & Continue|Continue/ }).first().click();
      await page.getByLabel("Firm Name").fill("Sharma & Associates");
      stub.forgetWrites();
      stub.refuseNextWrite(/\/api\/onboarding\/firm$/, DRIVE_REFUSAL);
      await page.getByRole("button", { name: "Continue", exact: true }).click();
      await saidOn(page, stub, "the new practice");
    },
  },
];
