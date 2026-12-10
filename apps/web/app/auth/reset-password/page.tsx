"use client";

/**
 * Reset Password — landing page for the link emailed by
 * login/forgot-password's resetPasswordForEmail(). Public route (see
 * lib/auth/public-paths.ts, "/auth" prefix already covers this).
 *
 * Supabase's password-recovery link authenticates the browser into a fresh
 * session when it's opened (detectSessionInUrl, on by default in
 * lib/supabase/client.ts) and fires a PASSWORD_RECOVERY auth event — this
 * page waits for that (or an already-established session, in case the event
 * fired before the listener attached) before showing the new-password form.
 * A link with no valid recovery token lands with no session and no event, so
 * after a short grace period it shows an "invalid or expired" state instead
 * of hanging on the loading spinner forever.
 *
 * The "already-established session" fallback is trusted only when the URL
 * this page was loaded with actually carried a recovery marker — the
 * implicit flow's `#...&type=recovery` hash, or the PKCE flow's `?code=`.
 * That address is read in lib/supabase/client.ts before the library is made
 * and remembered (lib/auth/recoveryLink.ts), NOT read here: the sign-in guard
 * holds this page back until the library has started, and the library clears
 * the marker from the address when it starts, so a read at this page's first
 * render finds nothing and a valid link could land on "invalid or expired"
 * depending on a timer (POST-A-510).
 * Without that check, ANY existing session — someone simply signed in,
 * revisiting this bookmarked URL — would reach the form, letting them set a
 * new password with no old password and no recovery link, which is not what
 * "waits for a genuine recovery signal" above is supposed to mean. A visit
 * with no recovery marker and no PASSWORD_RECOVERY event falls through to the
 * same "invalid or expired" state as a bad link.
 *
 * Same reauthentication fallback as onboarding's "set your password" step
 * (lib/auth/reauth.ts): if "Secure password change" is enabled and Supabase
 * still asks for reauthentication on this fresh session, email a nonce and
 * finish with updateUser({ password, nonce }) instead of failing outright.
 */
import { useState, useEffect, useRef, FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api, type ApiResp } from "@/lib/api";
import {
  setPasswordWithReauthNonce,
  isInvalidNonceError,
  isSessionMissingError,
  RESET_LINK_ENDED_MESSAGE,
} from "@/lib/auth/reauth";
import { authErrorMessage, knownAuthErrorMessage } from "@/lib/auth/authErrorMessage";
import { passwordProblem } from "@/lib/auth/passwordRules";
import { PasswordRules } from "@/components/auth/PasswordRules";
import { forgetRecoveryLink, hasRecoveryMarkerInUrl, recoveryLinkWasOpened } from "@/lib/auth/recoveryLink";
import { ArrowRight, Eye, EyeOff, ShieldCheck, AlertCircle } from "lucide-react";
import { FrontDoor } from "@/components/FrontDoor";
import { Skeleton } from "@/components/ui/skeleton";

const LINK_WAIT_MS = 4000;

type Stage = "verifying" | "invalid" | "form" | "reauth" | "done";

// This page is shared by firm staff (via /login/forgot-password) AND client
// portal contacts (via /login/forgot-password?portal=1) — one Supabase auth
// system, one reset flow. Which dashboard to land on afterward depends on
// which kind of identity actually reset the password, not which link they
// clicked (a portal contact could still have this page bookmarked, etc.), so
// ask the backend: an identity with an active portal membership goes to the
// portal, everyone else goes to the firm dashboard. A failed check (network
// blip, or simply "not a portal user" — that endpoint 403s in that case) just
// falls through to the firm dashboard, same as today's unconditional default.
async function resolveRedirectPath(): Promise<string> {
  try {
    const res = await api.portalSelf.memberships() as ApiResp<{ memberships: unknown[] }>;
    if ((res.data?.memberships?.length ?? 0) > 0) return "/portal/dashboard";
  } catch { /* not a portal identity, or the check failed — fall through */ }
  return "/";
}

export default function ResetPasswordPage() {
  const supabase = getSupabaseClient();
  const router = useRouter();
  // Whether this page load was opened by a recovery link: remembered from the address as it was BEFORE the library cleaned it (the
  // address itself is read too, for the case where nothing cleaned it).
  const [hadRecoveryMarker] = useState(() =>
    typeof window !== "undefined" ? recoveryLinkWasOpened(Date.now()) || hasRecoveryMarkerInUrl(window.location) : false);
  const [stage, setStage] = useState<Stage>("verifying");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [reauthOtp, setReauthOtp] = useState("");
  const [reauthError, setReauthError] = useState<string | null>(null);
  const pwRef = useRef(""); // mirrors `pw` so verifyReauth() reads the value typed before the nonce round-trip

  useEffect(() => {
    let settled = false;
    const { data: sub } = supabase.auth.onAuthStateChange((event) => {
      if (event === "PASSWORD_RECOVERY" && !settled) {
        settled = true;
        forgetRecoveryLink();
        setStage("form");
      }
    });
    // The event may have already fired before this listener attached — an
    // active session at mount is just as valid a signal to proceed, but only
    // when the URL that opened this page actually carried a recovery marker.
    // Without that check, any ordinary signed-in visit (no recovery token at
    // all) would reach the form too.
    if (hadRecoveryMarker) {
      supabase.auth.getSession().then(({ data }) => {
        if (!settled && data.session) { settled = true; forgetRecoveryLink(); setStage("form"); }
      });
    }
    const timeout = setTimeout(() => {
      if (!settled) { settled = true; forgetRecoveryLink(); setStage("invalid"); }
    }, LINK_WAIT_MS);
    return () => { sub.subscription.unsubscribe(); clearTimeout(timeout); };
  }, [supabase, hadRecoveryMarker]);

  function validate(): string | null {
    // Every rule the sign-in service enforces, before anything is sent (POST-A-477).
    const rulesProblem = passwordProblem(pw);
    if (rulesProblem) return rulesProblem;
    if (pw !== pw2) return "Passwords do not match.";
    return null;
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const v = validate();
    if (v) { setError(v); return; }
    setError(null);
    setSaving(true);
    pwRef.current = pw;
    try {
      const { error: upErr } = await supabase.auth.updateUser({ password: pw });
      if (upErr) {
        if (isSessionMissingError(upErr)) throw new Error(RESET_LINK_ENDED_MESSAGE);
        if (upErr.message.toLowerCase().includes("reauthentication")) {
          const { error: raErr } = await supabase.auth.reauthenticate();
          if (raErr && isSessionMissingError(raErr)) throw new Error(RESET_LINK_ENDED_MESSAGE);
          if (raErr) throw new Error(knownAuthErrorMessage(raErr) ?? "Could not send a verification code. Please try again.");
          setStage("reauth");
          return;
        }
        throw new Error(authErrorMessage(upErr));
      }
      setStage("done");
      setPw(""); setPw2("");
      const dest = await resolveRedirectPath();
      setTimeout(() => router.push(dest), 1200);
    } catch (err) {
      setError(authErrorMessage(err, "Could not update your password. Please try again."));
    } finally {
      setSaving(false);
    }
  }

  async function verifyReauth(e: FormEvent) {
    e.preventDefault();
    setReauthError(null);
    setSaving(true);
    try {
      const { error: upErr } = await setPasswordWithReauthNonce(supabase.auth, pwRef.current, reauthOtp);
      if (upErr) {
        throw new Error(
          isSessionMissingError(upErr)
            ? RESET_LINK_ENDED_MESSAGE
            : isInvalidNonceError(upErr)
              ? "That code is incorrect or has expired. Request a new reset link and try again."
              : authErrorMessage(upErr),
        );
      }
      setStage("done");
      setPw(""); setPw2(""); setReauthOtp("");
      const dest = await resolveRedirectPath();
      setTimeout(() => router.push(dest), 1200);
    } catch (err) {
      setReauthError(authErrorMessage(err, "Verification failed. Please try again."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <FrontDoor>
      {stage === "verifying" && (
        // The two fields the form will have, as placeholders. NOT a `LoadingRegion`: this waits on the sign-in service reading
        // the link, and the region's sentence is about this product's own server waking up, which would not be true here.
        <div role="status" aria-label="Verifying your reset link" className="space-y-4 py-4">
          <Skeleton className="h-9 w-full rounded-lg" />
          <Skeleton className="h-9 w-full rounded-lg" />
          <p className="text-sm text-ps-label text-center">Verifying your reset link…</p>
        </div>
      )}

      {stage === "invalid" && (
        <div className="text-center">
          <div className="w-12 h-12 rounded-full bg-state-problem-surface flex items-center justify-center mx-auto mb-4">
            <AlertCircle size={22} className="text-state-problem" />
          </div>
          <h2 className="text-xl font-bold text-ps-ink tracking-tight">Link invalid or expired</h2>
          <p className="text-sm text-ps-label mt-2 leading-relaxed">
            This password reset link no longer works. Request a new one to continue.
          </p>
          <Link
            href="/login/forgot-password"
            className="inline-flex items-center gap-1.5 text-sm text-link hover:text-link-hover font-medium mt-6"
          >
            Request a new link <ArrowRight size={14} />
          </Link>
        </div>
      )}

      {stage === "form" && (
        <>
          <div className="mb-8">
            <h2 className="text-2xl font-bold text-ps-ink tracking-tight">Set a new password</h2>
            <p className="text-sm text-ps-label mt-1">Choose a new password for your account.</p>
          </div>
          <form onSubmit={handleSubmit} className="space-y-5">
            <PasswordRules password={pw} id="reset-password-rules" />
            <div className="space-y-1.5">
              <label htmlFor="reset-new-password" className="block text-sm font-semibold text-ps-ink">New password</label>
              <div className="relative">
                <input
                  id="reset-new-password" name="new-password" aria-describedby="reset-password-rules"
                  autoFocus type={showPw ? "text" : "password"} required value={pw}
                  onChange={(e) => setPw(e.target.value)} autoComplete="new-password"
                  placeholder="Create a password"
                  className="w-full bg-white border border-ps-border rounded-lg px-4 py-3 pr-11 text-sm text-ps-ink placeholder:text-ps-hint outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08] transition-all"
                />
                <button type="button" onClick={() => setShowPw((s) => !s)} aria-label={showPw ? "Hide password" : "Show password"}
                  className="absolute right-3.5 top-1/2 -translate-y-1/2 text-ps-hint hover:text-ps-label">
                  {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </div>
            <div className="space-y-1.5">
              <label htmlFor="reset-confirm-password" className="block text-sm font-semibold text-ps-ink">Confirm password</label>
              <input
                id="reset-confirm-password" name="confirm-password"
                type={showPw ? "text" : "password"} required value={pw2}
                onChange={(e) => setPw2(e.target.value)} autoComplete="new-password"
                placeholder="Re-enter your password"
                className="w-full bg-white border border-ps-border rounded-lg px-4 py-3 text-sm text-ps-ink placeholder:text-ps-hint outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08] transition-all"
              />
            </div>

            {error && (
              <div role="alert" className="flex items-start gap-2.5 p-3.5 rounded-lg bg-state-problem-surface border border-state-problem-border">
                <div className="w-4 h-4 rounded-full bg-state-problem-surface flex items-center justify-center shrink-0 mt-0.5">
                  <span className="text-state-problem text-3xs font-bold leading-none">!</span>
                </div>
                <p className="text-sm text-state-problem leading-snug">{error}</p>
              </div>
            )}

            <button
              type="submit" disabled={saving}
              className="w-full flex items-center justify-center gap-2 bg-gold hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed text-brand-dark text-sm font-semibold px-4 py-3 rounded-lg transition-colors shadow-sm"
            >
              {saving ? (
                <><span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />Updating…</>
              ) : (
                <>Update password <ArrowRight size={15} /></>
              )}
            </button>
          </form>
        </>
      )}

      {stage === "reauth" && (
        <>
          <div className="mb-8">
            <h2 className="text-2xl font-bold text-ps-ink tracking-tight">Confirm it&apos;s you</h2>
            <p className="text-sm text-ps-label mt-1">
              For your security, we sent a verification code to your email. Enter it below to finish resetting your password.
            </p>
          </div>
          <form onSubmit={verifyReauth} className="space-y-5">
            <div className="space-y-1.5">
              <label htmlFor="reset-verification-code" className="block text-sm font-semibold text-ps-ink">Verification code</label>
              <input
                id="reset-verification-code" name="verification-code" autoComplete="one-time-code"
                autoFocus inputMode="numeric" value={reauthOtp} maxLength={8}
                onChange={(e) => setReauthOtp(e.target.value.replace(/\D/g, "").slice(0, 8))}
                placeholder="123456"
                className="w-full bg-white border border-ps-border rounded-lg px-4 py-3 text-lg tracking-[0.3em] text-center font-mono text-ps-ink placeholder:text-ps-hint outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08] transition-all"
              />
            </div>
            {reauthError && (
              <div role="alert" className="flex items-start gap-2.5 p-3.5 rounded-lg bg-state-problem-surface border border-state-problem-border">
                <div className="w-4 h-4 rounded-full bg-state-problem-surface flex items-center justify-center shrink-0 mt-0.5">
                  <span className="text-state-problem text-3xs font-bold leading-none">!</span>
                </div>
                <p className="text-sm text-state-problem leading-snug">{reauthError}</p>
              </div>
            )}
            <button
              type="submit" disabled={saving || reauthOtp.length < 6}
              className="w-full flex items-center justify-center gap-2 bg-gold hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed text-brand-dark text-sm font-semibold px-4 py-3 rounded-lg transition-colors shadow-sm"
            >
              {saving ? (
                <><span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />Verifying…</>
              ) : (
                <>Verify <ArrowRight size={15} /></>
              )}
            </button>
          </form>
        </>
      )}

      {stage === "done" && (
        <div className="text-center">
          <div className="w-12 h-12 rounded-full bg-state-ready-surface flex items-center justify-center mx-auto mb-4">
            <ShieldCheck size={22} className="text-state-ready" />
          </div>
          <h2 className="text-xl font-bold text-ps-ink tracking-tight">Password updated</h2>
          <p className="text-sm text-ps-label mt-2">Taking you to your workspace…</p>
        </div>
      )}
    </FrontDoor>
  );
}
