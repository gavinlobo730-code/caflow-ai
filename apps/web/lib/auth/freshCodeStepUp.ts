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
import { authErrorMessage, authenticatorCodeRefusal } from "@/lib/auth/authErrorMessage";
import { chosenAuthenticator, rememberAuthenticator, rememberedAuthenticator, verifiedAuthenticators,
  type Authenticator } from "@/lib/auth/authenticatorChoice";

/** The person's verified authenticator apps, by name (POST-A-647). */
async function authenticators(): Promise<Authenticator[]> {
  const { data, error } = await getSupabaseClient().auth.mfa.listFactors();
  // The sign-in service's own wording is turned into the product's (`lib/auth/authErrorMessage`), never shown raw.
  if (error) throw new Error(authErrorMessage(error, "Your authenticator could not be read just now. Please try again."));
  return verifiedAuthenticators(data);
}

/** Prove a typed six-digit code to the sign-in service, so the session's token carries the time it was entered. The code is
 *  checked against `factorId` where the person chose an app, otherwise against the app remembered on this browser, otherwise the
 *  first (POST-A-647: a person with two apps used to be checked against the first whatever app they held). */
export async function stepUpWithCode(code: string, factorId?: string): Promise<void> {
  const sb = getSupabaseClient();
  const apps = await authenticators();
  const id = chosenAuthenticator(apps, factorId ?? rememberedAuthenticator());
  if (!id) throw new Error("No authenticator is set up on this account. Enrol one at Settings → Security first.");
  const { data: ch, error: cErr } = await sb.auth.mfa.challenge({ factorId: id });
  if (cErr || !ch) throw new Error(authErrorMessage(cErr, "Could not start the authenticator check. Please try again."));
  const { error: vErr } = await sb.auth.mfa.verify({ factorId: id, challengeId: ch.id, code });
  if (vErr) {
    const name = apps.length > 1 ? apps.find((a) => a.id === id)?.name : undefined;
    throw new Error(authenticatorCodeRefusal(vErr, name ? `Invalid code for ${name}. Check that the code is from that app and try again.`
                                                        : "Invalid authenticator code. Please try again."));
  }
  rememberAuthenticator(id);
}

/** Run an action; when the API asks for a fresh code, ask the person for one, prove it, and run the action once more. */
export async function withFreshCode<T>(fn: () => Promise<T>): Promise<T> {
  try {
    return await fn();
  } catch (e) {
    if (!(e instanceof Error) || !isFreshCodeRefusal(e.message)) throw e;
    // With two or more apps the person chooses which one the code is from, starting at the one this browser remembers.
    const apps = await authenticators();
    let chosen = chosenAuthenticator(apps, rememberedAuthenticator()) ?? undefined;
    const typed = await promptDialog({
      title: "Enter your authenticator code",
      message: "This action needs a code entered within the last 5 minutes. Enter the 6-digit code from your authenticator app.",
      label: "6-digit code",
      required: true,
      confirmLabel: "Confirm",
      choice: apps.length > 1 && chosen ? {
        label: "Authenticator app",
        options: apps.map((a) => ({ value: a.id, label: a.name })),
        value: chosen,
        onChange: (v) => { chosen = v; },
      } : undefined,
    });
    if (typed === null) throw new Error("Cancelled: nothing was changed.");
    const code = sixDigitCode(typed);
    if (!code) throw new Error("That is not a 6-digit code. Nothing was changed.");
    await stepUpWithCode(code, chosen);
    return await fn();
  }
}
