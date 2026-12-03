// Asking for a fresh authenticator code and proving it, shared by every screen whose action the API guards with one (POST-A-484 for
// the platform's destructive actions, POST-B-335 for resetting the firm's year-lock PIN).
//
// The API answers such an action with FRESH_CODE_SENTENCE when the last code entered in this session is more than five minutes old
// (aal2 stays true for the session's whole life, so a left-open page could otherwise act hours later). The page then asks for a code,
// proves it to the sign-in service (the session's token now carries the new time), and tries the action once more. Moved here from
// the platform page so a second screen does not carry a second copy.

import { getSupabaseClient } from "@/lib/supabase/client";
import { promptDialog } from "@/components/ui/confirm-dialog";
import { isFreshCodeRefusal, sixDigitCode } from "@/lib/auth/freshCode";
import { authErrorMessage } from "@/lib/auth/authErrorMessage";

/** Prove a typed six-digit code to the sign-in service, so the session's token carries the time it was entered. */
export async function stepUpWithCode(code: string): Promise<void> {
  const sb = getSupabaseClient();
  const { data: factors, error: fErr } = await sb.auth.mfa.listFactors();
  // The sign-in service's own wording is turned into the product's (`lib/auth/authErrorMessage`), never shown raw.
  if (fErr) throw new Error(authErrorMessage(fErr, "Your authenticator could not be read just now. Please try again."));
  const totp = factors?.totp?.find((f) => f.status === "verified") ?? factors?.totp?.[0];
  if (!totp) throw new Error("No authenticator is set up on this account. Enrol one at Settings → Security first.");
  const { data: ch, error: cErr } = await sb.auth.mfa.challenge({ factorId: totp.id });
  if (cErr || !ch) throw new Error(authErrorMessage(cErr, "Could not start the authenticator check. Please try again."));
  const { error: vErr } = await sb.auth.mfa.verify({ factorId: totp.id, challengeId: ch.id, code });
  if (vErr) throw new Error("Invalid authenticator code. Please try again.");
}

/** Run an action; when the API asks for a fresh code, ask the person for one, prove it, and run the action once more. */
export async function withFreshCode<T>(fn: () => Promise<T>): Promise<T> {
  try {
    return await fn();
  } catch (e) {
    if (!(e instanceof Error) || !isFreshCodeRefusal(e.message)) throw e;
    const typed = await promptDialog({
      title: "Enter your authenticator code",
      message: "This action needs a code entered within the last 5 minutes. Enter the 6-digit code from your authenticator app.",
      label: "6-digit code",
      required: true,
      confirmLabel: "Confirm",
    });
    if (typed === null) throw new Error("Cancelled: nothing was changed.");
    const code = sixDigitCode(typed);
    if (!code) throw new Error("That is not a 6-digit code. Nothing was changed.");
    await stepUpWithCode(code);
    return await fn();
  }
}
