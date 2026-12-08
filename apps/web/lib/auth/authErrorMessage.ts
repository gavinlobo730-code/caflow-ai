// What a Supabase Auth error says to a CA. Supabase answers with strings written
// for developers ("email rate limit exceeded", 'Email address "x" is invalid',
// "Auth session missing!"), and the sign-up and sign-in screens rendered them
// verbatim. This maps the error's CODE — the stable part of the contract, see
// @supabase/auth-js lib/error-codes.d.ts — to a sentence the reader can act on.
// An unknown code keeps the original message: hiding a real reason behind a
// generic one is worse than showing it raw.
//
// Dependency-free so it strips to plain JS for `node --experimental-strip-types`.

type ErrorLike = {
  code?: unknown; name?: unknown; status?: unknown; message?: unknown; reasons?: unknown;
};

const TRY_AGAIN_SHORTLY = "Please wait a few minutes and try again.";
// Reached from screens where the visitor may have no password yet (onboarding,
// reset-password), so it must not point them only at a sign-in form.
const SESSION_ENDED =
  "Your session has ended. Open a fresh link from your email, or sign in again.";

export const AUTH_ERROR_SENTENCES: Readonly<Record<string, string>> = {
  // The limit is the whole app's, per hour — a first sign-up can hit it having
  // been sent nothing, so the sentence must not blame this address.
  over_email_send_rate_limit:
    "Too many emails have been sent from this app in the last hour. Please try again later.",
  over_request_rate_limit: `Too many attempts in a short time. ${TRY_AGAIN_SHORTLY}`,
  over_sms_send_rate_limit: `Too many text messages have been sent recently. ${TRY_AGAIN_SHORTLY}`,
  email_address_invalid:
    "That email address was not accepted. Please check it for typing mistakes, or use a different address.",
  email_address_not_authorized:
    "Sign-in emails cannot be sent to that address yet. Please use a different address or contact support.",
  otp_expired: "This link or code has expired. Please request a new one.",
  reauthentication_not_valid: "That code is incorrect or has expired. Request a new code and try again.",
  reauth_nonce_missing: "Enter the verification code we emailed you to confirm the change.",
  reauthentication_needed:
    "For your security we need to confirm it is you. Request a verification code and try again.",
  same_password: "Your new password must be different from your current one.",
  weak_password: "That password is not strong enough. Please choose a different one.",
  invalid_credentials: "The email or password is incorrect.",
  email_not_confirmed: "Please confirm your email address first, using the link we emailed you.",
  user_banned: "This account has been disabled. Please contact your firm's administrator.",
  signup_disabled: "New sign-ups are not open at the moment.",
  email_provider_disabled: "Signing in by email is switched off for this app.",
  otp_disabled: "Email sign-in links are switched off for this app.",
  // A 500 from the mail server itself: the address may be perfectly good, so
  // this must not read like email_address_invalid.
  unexpected_failure: "The mail server refused to send the email. Please try again later.",
  session_expired: SESSION_ENDED,
  session_not_found: SESSION_ENDED,
  refresh_token_not_found: SESSION_ENDED,
  refresh_token_already_used: SESSION_ENDED,
  mfa_verification_failed:
    "That code is incorrect. Enter the current six-digit code from your authenticator app.",
  mfa_challenge_expired:
    "That code was entered too late. Enter the current six-digit code from your authenticator app.",
  // The check is two requests (a challenge, then the code), and the sign-in service refuses the code when the two came from
  // different addresses: the walk's sign-in met this on 7-12-2026 and was told its code was wrong (POST-A-690).
  mfa_ip_address_mismatch:
    "Your connection's address changed between the two steps of the check, so the code could not be accepted. Enter a fresh "
    + "code and try again on the same connection.",
  mfa_factor_not_found: "That authenticator is no longer on your account. Choose another one, or sign in again.",
  mfa_verification_rejected: "The sign-in service did not accept the code. Please try again.",
  request_timeout: "The sign-in service took too long to respond. Please try again.",
  hook_timeout: "The sign-in service took too long to respond. Please try again.",
  hook_timeout_after_retry: "The sign-in service took too long to respond. Please try again.",
};

/**
 * Codes the sign-in SERVICE sends that the installed auth-js does not list in its ErrorCode union (the union lags the service).
 * They are kept apart from AUTH_ERROR_SENTENCES because that map's test insists every key is a real library code, so that a typo
 * cannot silently never match; these are named from the service's own behaviour instead, and a test asserts they are STILL absent
 * from the library's union, so the day the library lists one it moves into the main map.
 *
 * The project's "Require current password when updating" switch (POST-A-512): `current_password_required` was seen live on
 * 19-11-2026 (HTTP 400), the change refused because none of the password screens sent the current password. The refusal for a wrong
 * one is expected to be `current_password_mismatch` and is NOT confirmed against the live service, so any other refusal keeps the
 * service's own words instead of being guessed into one of these sentences.
 */
export const SERVICE_ONLY_ERROR_SENTENCES: Readonly<Record<string, string>> = {
  current_password_required: "Your current password is needed to change it. Enter it and try again.",
  current_password_mismatch: "Current password is incorrect.",
};

const DEFAULT_FALLBACK = "Something went wrong. Please try again.";
const SERVICE_UNREACHABLE =
  "The sign-in service could not be reached. Please check your connection and try again.";

function asErrorLike(err: unknown): ErrorLike | null {
  return err !== null && typeof err === "object" ? (err as ErrorLike) : null;
}

export const PASSWORD_BREACHED =
  "This password has appeared in a known data breach, so it cannot be used. Please choose a different one.";

// The sign-in service's refusal for a password missing a character group. Live,
// on 18-11-2026, it came with NO error code and said "Password should contain
// at least one character of each: abcdefghijklmnopqrstuvwxyz,
// ABCDEFGHIJKLMNOPQRSTUVWXYZ, 0123456789, !@#$%^&*()_+-=[]{};'\:"|<>?,./`~." —
// a developer's string that the CA saw verbatim, or not at all (POST-A-477).
// The sentence is worded from the groups the SERVER names, so a changed setting
// is still told truthfully.
const CHARACTER_GROUPS_REFUSAL = /at least one character of each/i;

function charactersRefusal(message: string): string | null {
  if (!CHARACTER_GROUPS_REFUSAL.test(message)) return null;
  const needs: string[] = [];
  if (/abcdefghijklmnopqrstuvwxyz/.test(message) || /lowercase/i.test(message)) needs.push("a lowercase letter");
  if (/ABCDEFGHIJKLMNOPQRSTUVWXYZ/.test(message) || /uppercase/i.test(message)) needs.push("a capital letter");
  if (/0123456789|digit/i.test(message)) needs.push("a digit");
  if (/[!@#$%^&*()_+\-=[\]{};':"\\|<>?,./`~]{3,}|symbol/i.test(message)) needs.push("a symbol (for example ! @ # $ %)");
  if (needs.length === 0) return "Your password must include at least one character from each group the sign-in rules ask for.";
  const list = needs.length === 1 ? needs[0] : `${needs.slice(0, -1).join(", ")} and ${needs[needs.length - 1]}`;
  return `Your password needs ${list}.`;
}

/**
 * weak_password says WHICH rule failed in `reasons` (auth-js
 * AuthWeakPasswordError), and the server's own message states the rule
 * exactly: the required character groups, or the minimum length. The screens
 * check only length before submitting, so a generic sentence would hide the
 * one detail the CA needs.
 */
function weakPasswordMessage(e: ErrorLike): string {
  const reasons = Array.isArray(e.reasons) ? e.reasons.filter((r) => typeof r === "string") : [];
  const serverSays = typeof e.message === "string" ? e.message.trim() : "";
  if (reasons.includes("characters") && serverSays) return charactersRefusal(serverSays) ?? serverSays;
  const parts: string[] = [];
  if (reasons.includes("length")) {
    const n = /at least (\d+) characters/i.exec(serverSays)?.[1];
    parts.push(n ? `Use at least ${n} characters.` : "That password is too short. Please use a longer one.");
  }
  if (reasons.includes("pwned")) parts.push(PASSWORD_BREACHED);
  if (parts.length) return parts.join(" ");
  return serverSays || AUTH_ERROR_SENTENCES.weak_password;
}

/** The plain sentence for an error this module recognises, or null. */
export function knownAuthErrorMessage(err: unknown): string | null {
  const e = asErrorLike(err);
  if (!e) return null;
  // The service's throttle on a REPEAT request ("For security purposes, you can only request this after 7
  // seconds.") arrives with the same code as the hourly limit, so by code alone it read "too many emails in the last
  // hour", which is untrue and sends a person away for nothing (live, 18-11-2026, POST-A-479).
  const waitSeconds = /only request this after (\d+) seconds?/i.exec(typeof e.message === "string" ? e.message : "")?.[1];
  if (waitSeconds) return `Please wait ${waitSeconds} seconds before asking again.`;
  const code = typeof e.code === "string" ? e.code : "";
  if (code === "weak_password") return weakPasswordMessage(e);
  // The same refusal arrives with no code at all; the message is then the only signal.
  if (!code && typeof e.message === "string") {
    const groups = charactersRefusal(e.message);
    if (groups) return groups;
  }
  if (code && Object.prototype.hasOwnProperty.call(AUTH_ERROR_SENTENCES, code)) {
    return AUTH_ERROR_SENTENCES[code];
  }
  if (code && Object.prototype.hasOwnProperty.call(SERVICE_ONLY_ERROR_SENTENCES, code)) {
    return SERVICE_ONLY_ERROR_SENTENCES[code];
  }
  // AuthSessionMissingError carries no code, only its class name.
  if (e.name === "AuthSessionMissingError") return AUTH_ERROR_SENTENCES.session_expired;
  // A 429 from an older server that sends no code is still a rate limit.
  if (!code && e.status === 429) return AUTH_ERROR_SENTENCES.over_request_rate_limit;
  const message = typeof e.message === "string" ? e.message : "";
  if (e.name === "AuthRetryableFetchError" || (e.name === "TypeError" && /fetch|network/i.test(message))) {
    return SERVICE_UNREACHABLE;
  }
  return null;
}

/**
 * The sentence to show for an auth error: the plain one where the code is
 * known, otherwise the error's own message, otherwise `fallback`. A plain
 * `Error` the page threw itself passes through with its message intact.
 */
export function authErrorMessage(err: unknown, fallback: string = DEFAULT_FALLBACK): string {
  const known = knownAuthErrorMessage(err);
  if (known) return known;
  if (typeof err === "string") return err.trim() || fallback;
  const e = asErrorLike(err);
  const message = e && typeof e.message === "string" ? e.message.trim() : "";
  return message || fallback;
}

/** What the Team screen shows when the member row was created and the email did not go. */
export function inviteEmailNotSentMessage(name: string, email: string, reason: string): string {
  return `The invite for ${name} was created, but the email to ${email} could not be sent. ${reason} Until an email reaches them they have no link to join with.`;
}

/**
 * What a refused authenticator code says (POST-A-690). Only the sign-in service's own "wrong code" answer is called a wrong code,
 * in the caller's words (which may name the app); every other refusal (an expired check, a changed address, too many tries, an
 * authenticator that is gone) is said as what it is, and an answer nobody recognises keeps the service's own words. The sign-in
 * page and the fresh-code step both said "Invalid code" for every refusal, so a person who typed the right code was told it was wrong.
 */
export function authenticatorCodeRefusal(err: unknown, wrongCode: string): string {
  const e = asErrorLike(err);
  if (e && e.code === "mfa_verification_failed") return wrongCode;
  return authErrorMessage(err, "The code could not be checked just now. Please try again.");
}
