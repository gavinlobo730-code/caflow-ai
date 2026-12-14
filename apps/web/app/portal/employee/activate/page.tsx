"use client";

/**
 * Employee portal activation — the landing page for the invite link emailed by
 * services/employee_portal_service.py::_send_invite_email.
 *
 * Deliberately a SEPARATE page from /portal/activate rather than a branch
 * inside it. That one binds a client_portal_users membership; this binds a
 * payroll_employees row. They authorise through different endpoints, land on
 * different dashboards, and an employee is neither firm staff nor a client
 * contact — folding them together would mean one page guessing which kind of
 * invite it holds, and guessing wrong would bind the wrong thing.
 *
 * Flow: briefly check for an ALREADY-forming magic-link session (the real
 * emailed link, now that PortalAccessModal actually triggers Supabase to
 * send one) → if none turns up, mint one directly from the bare token via
 * POST /api/portal/employee/activation-session + supabase.auth.verifyOtp →
 * present the token to POST /api/portal/employee/accept-invite (this is the
 * step that sets auth_user_id and portal_enabled) → collect a password so
 * they can sign in again at /portal/login without needing a fresh link every
 * time.
 *
 * WHY BOTH PATHS EXIST, NOT JUST THE SECOND ONE
 *     A bare `?token=...` URL — which is what this page has always been
 *     opened with, real email or courtesy fallback alike — carries no
 *     Supabase auth hash fragment, so there is never anything for
 *     `detectSessionInUrl` to find; polling `getSession()` here always timed
 *     out into "This invitation cannot be used" until now. The short poll
 *     below still runs first, cheaply, so a session that genuinely is mid-
 *     flight (a real magic link opened in this same tab a moment ago) is
 *     used as-is rather than displaced by a second, redundant one.
 *
 * The query parameter is `token`, matching employee_portal_service's
 * activation_url(). The client page uses `invite` — they are separate links and
 * neither should be assumed to match the other.
 *
 * Same reauthentication-nonce fallback as /portal/activate and onboarding: a
 * session that is not "recently signed in" needs reauthenticate() →
 * updateUser({ password, nonce }). See lib/auth/reauth.ts.
 *
 * Re-visiting a spent link: the token is single use, so the second accept
 * fails. That is only an error if this identity has no access yet — someone who
 * already finished is sent on to their payslips instead of shown "invalid".
 */
import { useState, useEffect, useRef, FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import type { EmailOtpType } from "@supabase/supabase-js";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api } from "@/lib/api";
import { setPasswordWithReauthNonce, isInvalidNonceError } from "@/lib/auth/reauth";
import { hasEmployeePortalAccess } from "@/lib/portal/employeeAccess";
import { Eye, EyeOff, ShieldCheck, AlertCircle, Loader2 } from "lucide-react";
import { FrontDoor } from "@/components/FrontDoor";
import { passwordProblem } from "@/lib/auth/passwordRules";
import { PasswordRules } from "@/components/auth/PasswordRules";
import { authErrorMessage } from "@/lib/auth/authErrorMessage";
import { PRODUCT_NAME } from "@/lib/brand";

const SESSION_WAIT_ATTEMPTS = 10;
const SESSION_WAIT_INTERVAL_MS = 500;

/** "linked": the invitation was accepted by a sign-in that is already a member of staff (POST-A-549). No password is asked
 *  for: the one they have is the one they sign in to the practice with, and setting one here would replace it. */
type Stage = "verifying" | "invalid" | "form" | "reauth" | "done" | "linked";

/** Does this identity already have employee-portal access? A spent single-use
 *  token is only an error if they have no access yet, so this decides whether
 *  to show "invalid" or send them on to their payslips.
 *
 *  The query moved to lib/portal/employeeAccess because /portal/dashboard needs
 *  the same answer to stop telling an activated employee they have no access.
 *  See the module header for why one implementation rather than two. */
const alreadyActivated = hasEmployeePortalAccess;

export default function EmployeeActivatePage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const supabase = getSupabaseClient();
  const token = searchParams.get("token");

  const [stage, setStage] = useState<Stage>("verifying");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [reauthOtp, setReauthOtp] = useState("");
  const [reauthError, setReauthError] = useState<string | null>(null);
  // Mirrors `pw` so verifyReauth() reads what was typed before the nonce
  // round-trip, which re-renders this component.
  const pwRef = useRef("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!token) {
        if (!cancelled) setStage("invalid");
        return;
      }

      // A genuine magic-link URL signs the browser in as it opens
      // (detectSessionInUrl), but not synchronously — poll briefly rather
      // than read once, so a session that is already mid-flight is used
      // as-is instead of minting a second, redundant one below.
      let session = null;
      for (let attempt = 0; attempt < SESSION_WAIT_ATTEMPTS; attempt++) {
        const { data } = await supabase.auth.getSession();
        if (data?.session) { session = data.session; break; }
        await new Promise((r) => setTimeout(r, SESSION_WAIT_INTERVAL_MS));
      }
      if (cancelled) return;

      // No session formed on its own — this is the ordinary case, since
      // neither the emailed link nor its copy-paste fallback has ever
      // carried one. Mint a session directly from the bare token instead of
      // giving up: the token itself is what proves who this is.
      if (!session) {
        try {
          const minted = await api.portalSelf.mintEmployeeActivationSession(token);
          if (!minted.success || !minted.data) {
            throw new Error(minted.error ?? "Could not verify this invitation.");
          }
          const { error: verifyErr } = await supabase.auth.verifyOtp({
            token_hash: minted.data.token_hash,
            type: minted.data.verification_type as EmailOtpType,
          });
          if (cancelled) return;
          if (verifyErr) throw verifyErr;
        } catch {
          if (cancelled) return;
          const active = await alreadyActivated();
          if (cancelled) return;
          if (active) router.replace("/portal/employee");
          else setStage("invalid");
          return;
        }
      }

      try {
        const accepted = await api.portalSelf.acceptEmployeeInvite(token);
        if (!cancelled) setStage(accepted?.data?.staff_sign_in === true ? "linked" : "form");
      } catch {
        const active = await alreadyActivated();
        if (cancelled) return;
        if (active) router.replace("/portal/employee");
        else setStage("invalid");
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleSetPassword(e: FormEvent) {
    e.preventDefault();
    setError(null);
    // Every rule the sign-in service enforces, before anything is sent (POST-A-477).
    const rulesProblem = passwordProblem(pw);
    if (rulesProblem) {
      setError(rulesProblem);
      return;
    }
    if (pw !== pw2) {
      setError("The two passwords do not match.");
      return;
    }
    setSaving(true);
    pwRef.current = pw;
    try {
      const { error: err } = await supabase.auth.updateUser({ password: pw });
      if (err) {
        if (isInvalidNonceError(err)) {
          // Not "recently signed in" — Supabase emails a nonce to confirm.
          await supabase.auth.reauthenticate();
          setStage("reauth");
          return;
        }
        throw new Error(authErrorMessage(err));
      }
      setStage("done");
    } catch (ex) {
      setError(authErrorMessage(ex, "Could not set your password."));
    } finally {
      setSaving(false);
    }
  }

  async function verifyReauth(e: FormEvent) {
    e.preventDefault();
    setReauthError(null);
    setSaving(true);
    try {
      const { error: err } = await setPasswordWithReauthNonce(
        supabase.auth, pwRef.current, reauthOtp);
      if (err) throw new Error(authErrorMessage(err));
      setStage("done");
    } catch (ex) {
      setReauthError(authErrorMessage(ex, "That code did not work."));
    } finally {
      setSaving(false);
    }
  }

  const shell = (children: React.ReactNode) => (
    <FrontDoor name={PRODUCT_NAME} width="wide">{children}</FrontDoor>
  );

  if (stage === "verifying") {
    return shell(
      <div className="flex items-center gap-3 text-ps-label">
        <Loader2 className="w-5 h-5 animate-spin" />
        <span className="text-sm">Checking your invitation…</span>
      </div>
    );
  }

  if (stage === "invalid") {
    return shell(
      <div>
        <div className="flex items-start gap-2 mb-3">
          <AlertCircle className="w-5 h-5 text-state-problem shrink-0 mt-0.5" />
          <div>
            <h1 className="text-base font-semibold text-ps-ink">
              This invitation cannot be used
            </h1>
            {/* Deliberately one message for every cause. The backend returns an
                identical 404 whether the token is unknown, expired, already
                used, or issued to a different address — saying which would let
                someone probe for valid links. */}
            <p className="text-sm text-ps-label mt-1">
              It may have expired, already been used, or been sent to a
              different email address. Ask your employer to send a new one.
            </p>
          </div>
        </div>
        <Link href="/portal/login" className="text-sm text-brand-dark hover:underline">
          Go to sign in
        </Link>
      </div>
    );
  }

  // "done" (a password was set) and "linked" (the sign-in is already a member of staff, so none was asked for: POST-A-549) are the
  // same step with different words, and one heading: this page's own headings are a frozen list that only shrinks.
  if (stage === "done" || stage === "linked") {
    const linked = stage === "linked";
    return shell(
      <div {...(linked ? { "data-activation-linked": "" } : {})}>
        <div className="flex items-start gap-2 mb-4">
          <ShieldCheck className="w-5 h-5 text-state-ready shrink-0 mt-0.5" />
          <div>
            <h1 className="text-base font-semibold text-ps-ink">
              {linked ? "Your payslips are linked to your sign-in" : "You\u2019re all set"}
            </h1>
            <p className="text-sm text-ps-label mt-1">
              {linked
                ? `You already sign in to ${PRODUCT_NAME} with this email address, so there is no new password to set: you sign in the same way as before. Your own payslips and leave balance are under My payslips in the account menu.`
                : "You can now view your payslips and leave balance any time."}
            </p>
          </div>
        </div>
        {/* `replace`, as the router call it replaced: Back does not return to the one-time activation page. */}
        <Link href="/portal/employee" replace
          className="block w-full text-center bg-gold text-brand-dark rounded-lg py-2.5 text-sm font-medium hover:bg-gold-hover">
          View my payslips
        </Link>
      </div>
    );
  }

  if (stage === "reauth") {
    return shell(
      <form onSubmit={verifyReauth}>
        <h1 className="text-base font-semibold text-ps-ink">Confirm it&apos;s you</h1>
        <p className="text-sm text-ps-label mt-1 mb-4">
          We emailed you a short code. Enter it to finish setting your password.
        </p>
        <input
          id="employee-activate-code" name="verification-code" aria-label="Verification code"
          value={reauthOtp}
          onChange={(e) => setReauthOtp(e.target.value)}
          placeholder="6-digit code"
          className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm mb-3"
          autoComplete="one-time-code"
        />
        {reauthError && <p className="text-sm text-state-problem mb-3">{reauthError}</p>}
        <button
          type="submit"
          disabled={saving || !reauthOtp.trim()}
          className="w-full bg-brand-dark text-white rounded-lg py-2.5 text-sm font-medium disabled:opacity-50"
        >
          {saving ? "Confirming…" : "Confirm"}
        </button>
      </form>
    );
  }

  return shell(
    <form onSubmit={handleSetPassword}>
      <h1 className="text-base font-semibold text-ps-ink">Choose a password</h1>
      <p className="text-sm text-ps-label mt-1 mb-4">
        Your access is active. Set a password so you can sign in whenever you
        like, without waiting for another email.
      </p>

      <div className="mb-3"><PasswordRules password={pw} id="employee-activate-password-rules" /></div>
      <div className="relative mb-3">
        <input
          id="employee-activate-password" name="new-password" aria-label="New password" aria-describedby="employee-activate-password-rules"
          type={showPw ? "text" : "password"}
          value={pw}
          onChange={(e) => setPw(e.target.value)}
          placeholder="Create a password"
          className="w-full border border-ps-border rounded-lg px-3 py-2 pr-10 text-sm"
          autoComplete="new-password"
        />
        <button
          type="button"
          onClick={() => setShowPw((v) => !v)}
          className="absolute right-3 top-1/2 -translate-y-1/2 text-ps-hint"
          aria-label={showPw ? "Hide password" : "Show password"}
        >
          {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
        </button>
      </div>

      <input
        id="employee-activate-confirm-password" name="confirm-password" aria-label="Repeat password"
        type={showPw ? "text" : "password"}
        value={pw2}
        onChange={(e) => setPw2(e.target.value)}
        placeholder="Repeat password"
        className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm mb-3"
        autoComplete="new-password"
      />

      {error && <p className="text-sm text-state-problem mb-3">{error}</p>}

      <button
        type="submit"
        disabled={saving}
        className="w-full bg-brand-dark text-white rounded-lg py-2.5 text-sm font-medium disabled:opacity-50"
      >
        {saving ? "Saving…" : "Set password"}
      </button>
    </form>
  );
}
