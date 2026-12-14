"use client";

import { useState, useEffect, FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth/AuthContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { authErrorMessage, authenticatorCodeRefusal } from "@/lib/auth/authErrorMessage";
import { chosenAuthenticator, rememberAuthenticator, rememberedAuthenticator, verifiedAuthenticators,
  type Authenticator } from "@/lib/auth/authenticatorChoice";
import AuthenticatorResetRequest from "@/components/auth/AuthenticatorResetRequest";
import { PasswordField } from "@/components/auth/PasswordField";
import { Shield, Zap, TrendingUp, ArrowRight } from "lucide-react";
import { LogoIcon } from "@/components/LogoIcon";
import { FrontDoorWordmark } from "@/components/FrontDoor";
import { AI_NAME, PRODUCT_NAME } from "@/lib/brand";

// What the left half says the product does, and nothing it does not (POST-A-446). "All compliance in one place"
// was the first line here and overstated it: the CA files every return on the portal, and the product does not hold
// every levy (professional tax is four states, the Labour Welfare Fund none). Nor are all four returns "prepared": the
// GST returns are built from the books as the portal's file, while income tax and TDS come out as figures laid out to
// key in (no ITR JSON or FVU file is produced, the claim the marketing guard already refuses). The page also closed on
// "Trusted by accounting firms across India", which no firm could yet say; the sign-in says nothing about who uses the
// product (scripts/a-front-door-page-wears-the-front-door.test.ts).
const FEATURES = [
  { icon: Shield, label: "GST · ITR · TDS · MCA", desc: "GST built from the books, ITR and TDS laid out to key in; you file on the portal" },
  { icon: Zap,    label: "AI-powered automation",  desc: "Reminders, drafts, insights" },
  { icon: TrendingUp, label: "Practice analytics", desc: "Client health, deadlines, revenue" },
];

export default function LoginPage() {
  const { signIn, mfaPending } = useAuth();
  const router = useRouter();
  const supabase = getSupabaseClient();
  const [email, setEmail]       = useState("");
  const [password, setPassword] = useState("");
  const [error, setError]       = useState<string | null>(null);
  const [loading, setLoading]   = useState(false);
  // "Keep me signed in on this computer" (POST-A-483): OFF unless ticked, so a closed browser ends the session.
  const [keepSignedIn, setKeepSignedIn] = useState(false);
  const [mfaFactorId, setMfaFactorId] = useState("");
  const [mfaCode, setMfaCode]   = useState("");
  // `mfaFactorId` arrives a round trip after `mfaStep` flips true — long
  // enough that a fast typist, or a password manager autofilling the TOTP
  // field, could submit while it is still "". The challenge then posted with
  // an empty factor id, Supabase rejected it, and the UI showed the same
  // "Invalid code" a genuinely wrong code gets — misleading, since the code
  // itself may have been right. `mfaFactorLoadFailed` is a SEPARATE state
  // from "still loading": listFactors() answering with no verified TOTP
  // factor at all is not something retrying the same fetch will fix, and
  // leaving the button merely disabled forever with no explanation is its
  // own dead end.
  const [mfaFactorLoadFailed, setMfaFactorLoadFailed] = useState(false);
  const mfaFactorReady = mfaFactorId !== "";
  // A person with two or more authenticator apps chooses which one the code comes from, by the name they gave it, and the choice
  // is remembered on this browser (POST-A-647). With one app nothing is asked, as before.
  const [authenticators, setAuthenticators] = useState<Authenticator[]>([]);
  // A lost authenticator is asked about from this step (POST-A-006): the person is signed in at the password level, which
  // is all the request needs, and it is the one place a locked-out person is.
  const [askingForReset, setAskingForReset] = useState(false);

  // The challenge is driven by the global auth state (mfaPending) so it survives
  // the post-sign-in redirect race and page refreshes. When pending, fetch the
  // verified TOTP factor to challenge against.
  const mfaStep = mfaPending === true;
  useEffect(() => {
    if (mfaStep && !mfaFactorReady && !mfaFactorLoadFailed) {
      supabase.auth.mfa.listFactors().then(({ data }) => {
        const apps = verifiedAuthenticators(data);
        const first = chosenAuthenticator(apps, rememberedAuthenticator());
        setAuthenticators(apps);
        if (first) setMfaFactorId(first);
        else setMfaFactorLoadFailed(true);
      }).catch(() => setMfaFactorLoadFailed(true));
    }
  }, [mfaStep, mfaFactorReady, mfaFactorLoadFailed, supabase]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const { error } = await signIn(email, password, keepSignedIn);
      if (error) { setError(error); return; }
      // Do NOT navigate here. AuthContext recomputes MFA assurance: if a challenge
      // is owed, mfaPending flips true and the challenge form renders below; if not,
      // AuthGuard moves the user off /login. This avoids racing the redirect.
    } catch (err) {
      setError(authErrorMessage(err, "Connection error. Please try again."));
    } finally {
      // All three exits lowered this already; one release covers them and any
      // added later. Sign in stays enabled whatever happens, which on a login
      // screen is the difference between "try again" and "reload the page".
      setLoading(false);
    }
  }

  async function handleMfaSubmit(e: FormEvent) {
    e.preventDefault();
    // Belt-and-braces: the button is disabled until mfaFactorReady, which
    // already stops a normal click or an Enter-key implicit submit. This
    // guards a programmatic one (an autofill extension calling
    // form.requestSubmit() directly) from posting a challenge with no
    // factor id and getting back the same "Invalid code" a wrong code does.
    if (!mfaFactorReady) return;
    setError(null);
    setLoading(true);
    try {
      const { error } = await supabase.auth.mfa.challengeAndVerify({
        factorId: mfaFactorId,
        code: mfaCode.trim(),
      });
      if (error) {
        const app = authenticators.length > 1 ? authenticators.find((a) => a.id === mfaFactorId)?.name : undefined;
        setError(authenticatorCodeRefusal(error, app
          ? `Invalid code for ${app}. Check that the code is from that app, or choose the other one above.`
          : "Invalid code — check your authenticator app and try again."));
        setLoading(false);
        return;
      }
      rememberAuthenticator(mfaFactorId);
      // Session is now aal2; onAuthStateChange clears mfaPending and AuthGuard
      // routes onward. Push as well for immediacy.
      router.push("/");
    } catch (err) {
      setError(authErrorMessage(err, "Verification failed. Please try again."));
      setLoading(false);
    }
  }

  return (
    <div data-front-door="" className="min-h-screen flex bg-front-door">

      {/* The left half, on the wash (POST-A-446). Every word here is white: the panel is at most 420px of a screen
          at least 1024px wide, so it sits in the left half, where white reads at better than 5:1 (tailwind.config.ts,
          `front-door`). The grey steps it used to carry (#64748B and #475569 on the old navy, 3.9:1 and 2.4:1) do not
          read on the wash at all. */}
      <div className="hidden lg:flex flex-col justify-between w-[420px] shrink-0">
        <div className="flex items-center gap-3 px-10 py-10">
          <LogoIcon size="md" />
          <span className="text-base font-bold text-white tracking-tight">{AI_NAME}</span>
        </div>

        <div className="px-10 pb-4 space-y-8">
          <div>
            <h1 className="text-3xl font-bold text-white leading-tight tracking-tight">
              The operating system<br />for modern CA firms
            </h1>
            <p className="text-sm text-white mt-3 leading-relaxed">
              Manage clients, compliance, accounting, payroll and documents from one workspace.
            </p>
          </div>
          <div className="space-y-4">
            {FEATURES.map(({ icon: Icon, label, desc }) => (
              <div key={label} className="flex items-center gap-3.5">
                <div className="w-9 h-9 rounded-xl bg-white/10 border border-white/20 flex items-center justify-center shrink-0">
                  <Icon size={16} className="text-white" />
                </div>
                <div>
                  <p className="text-sm font-semibold text-white">{label}</p>
                  <p className="text-xs text-white">{desc}</p>
                </div>
              </div>
            ))}
          </div>
        </div>

        <p className="px-10 pb-8 text-2xs text-white">© 2026 {AI_NAME}</p>
      </div>

      {/* The form, in a white card on the wash. */}
      <div className="flex-1 flex items-center justify-center px-4 py-10 sm:px-6">
        <div className="w-full max-w-[420px]">

          <FrontDoorWordmark className="lg:hidden mb-6" />

          <div className="rounded-2xl bg-white p-8 shadow-2xl">
            <div className="mb-8">
              <h2 className="text-2xl font-bold text-ps-ink tracking-tight">
                {mfaStep ? "Two-factor authentication" : "Sign in"}
              </h2>
              <p className="text-sm text-ps-label mt-1">
                {mfaStep ? "Enter the 6-digit code from your authenticator app" : "Enter your credentials to continue"}
              </p>
            </div>

            {mfaStep ? (
              <>
              <form onSubmit={handleMfaSubmit} className="space-y-5">
                {authenticators.length > 1 && (
                  <div className="space-y-1.5">
                    <label htmlFor="login-mfa-app" className="block text-sm font-semibold text-ps-ink">Authenticator app</label>
                    <select
                      id="login-mfa-app" value={mfaFactorId}
                      onChange={(e) => { setMfaFactorId(e.target.value); setError(null); }}
                      className="w-full bg-white border border-ps-border rounded-lg px-3 py-2.5 text-sm text-ps-ink outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08]"
                    >
                      {authenticators.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                    </select>
                    <p className="text-xs text-ps-label">You have more than one. Choose the app you will read the code from; this browser remembers it.</p>
                  </div>
                )}
                <div className="space-y-1.5">
                  <label htmlFor="login-mfa-code" className="block text-sm font-semibold text-ps-ink">Authentication code</label>
                  {/* `one-time-code` is what makes a phone offer the code from an SMS
                      or a password manager offer a TOTP; `inputMode="numeric"` is
                      what puts the digit pad up. Without a label tied to the box by
                      `htmlFor`/`id`, neither a screen reader nor an autofill
                      extension can tell which box is the code. */}
                  <input
                    id="login-mfa-code" name="code" autoComplete="one-time-code"
                    autoFocus inputMode="numeric" pattern="[0-9]*" value={mfaCode} maxLength={6}
                    onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    placeholder="123456"
                    className="w-full bg-white border border-ps-border rounded-lg px-4 py-3 text-lg tracking-[0.3em] text-center font-mono text-ps-ink placeholder:text-ps-hint outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08] transition-all"
                  />
                </div>
                {mfaFactorLoadFailed && (
                  <div role="alert" className="flex items-start gap-2.5 p-3.5 rounded-lg bg-state-problem-surface border border-state-problem-border">
                    <div className="w-4 h-4 rounded-full bg-state-problem-surface flex items-center justify-center shrink-0 mt-0.5">
                      <span className="text-state-problem text-3xs font-bold leading-none">!</span>
                    </div>
                    <p className="text-sm text-state-problem leading-snug">
                      Could not load your authenticator details. Please refresh the page and try again.
                    </p>
                  </div>
                )}
                {error && (
                  <div role="alert" className="flex items-start gap-2.5 p-3.5 rounded-lg bg-state-problem-surface border border-state-problem-border">
                    <div className="w-4 h-4 rounded-full bg-state-problem-surface flex items-center justify-center shrink-0 mt-0.5">
                      <span className="text-state-problem text-3xs font-bold leading-none">!</span>
                    </div>
                    <p className="text-sm text-state-problem leading-snug">{error}</p>
                  </div>
                )}
                <button
                  type="submit" disabled={loading || mfaCode.length < 6 || !mfaFactorReady}
                  className="w-full flex items-center justify-center gap-2 bg-gold hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed text-brand-dark text-sm font-semibold px-4 py-3 rounded-lg transition-colors shadow-sm"
                >
                  {loading ? (
                    <><span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />Verifying…</>
                  ) : !mfaFactorReady ? (
                    // The UI honestly reflects its own readiness rather than
                    // hoping the user waits long enough: a code typed (or
                    // autofilled) faster than listFactors() answers has nothing
                    // to be verified against yet.
                    <><span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />Preparing verification…</>
                  ) : (
                    <>Verify <ArrowRight size={15} /></>
                  )}
                </button>
              </form>
              <div className="mt-6">
                {askingForReset ? (
                  <div className="space-y-3 rounded-lg border border-ps-border bg-white p-4">
                    <p className="text-sm font-semibold text-ps-ink">Ask a Partner to reset your authenticator</p>
                    <p className="text-xs text-ps-label">
                      A Partner at your firm has to approve this. Once they do, sign in again with your password and you will
                      be asked to set up a new authenticator app.
                    </p>
                    <AuthenticatorResetRequest
                      target={{ kind: "self" }}
                      sentMessage="Request sent. A Partner will see it under Approvals. Once they approve it, sign in again with your password."
                    />
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setAskingForReset(true)}
                    className="w-full text-center text-xs text-link hover:text-link-hover font-medium transition-colors"
                  >
                    Lost your authenticator app?
                  </button>
                )}
              </div>
              </>
            ) : (
            <form onSubmit={handleSubmit} className="space-y-5">
              <div className="space-y-1.5">
                <label htmlFor="login-email" className="block text-sm font-semibold text-ps-ink">Email address</label>
                {/* `username`, not `email`: the email IS the account name here, and
                    `username` is the token a password manager pairs with the
                    `current-password` box below to offer a saved credential. */}
                <input
                  id="login-email" name="email" autoComplete="username"
                  type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
                  placeholder="ca@yourfirm.com"
                  className="w-full bg-white border border-ps-border rounded-lg px-4 py-3 text-sm text-ps-ink placeholder:text-ps-hint outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08] transition-all"
                />
              </div>
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <label htmlFor="login-password" className="block text-sm font-semibold text-ps-ink">Password</label>
                  <Link href="/login/forgot-password" className="text-xs text-link hover:text-link-hover font-medium transition-colors">
                    Forgot password?
                  </Link>
                </div>
                <PasswordField
                  id="login-password" name="password" label="password" autoComplete="current-password"
                  required value={password} onChange={setPassword}
                  placeholder="••••••••"
                  inputClassName="w-full bg-white border border-ps-border rounded-lg px-4 py-3 text-sm text-ps-ink placeholder:text-ps-hint outline-none focus:border-brand focus:ring-4 focus:ring-brand/[0.08] transition-all"
                />
              </div>

              <label htmlFor="login-keep-signed-in" className="flex items-start gap-2.5 text-sm text-ps-body cursor-pointer">
                <input
                  id="login-keep-signed-in" type="checkbox" name="keep_signed_in" checked={keepSignedIn}
                  onChange={(e) => setKeepSignedIn(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-ps-border"
                />
                <span>
                  Keep me signed in on this computer
                  <span className="block text-xs text-ps-hint">Up to 14 days. Leave it off on a shared or office computer: you are then signed out when you close the browser.</span>
                </span>
              </label>

              {error && (
                <div role="alert" className="flex items-start gap-2.5 p-3.5 rounded-lg bg-state-problem-surface border border-state-problem-border">
                  <div className="w-4 h-4 rounded-full bg-state-problem-surface flex items-center justify-center shrink-0 mt-0.5">
                    <span className="text-state-problem text-3xs font-bold leading-none">!</span>
                  </div>
                  <p className="text-sm text-state-problem leading-snug">{error}</p>
                </div>
              )}

              <button
                type="submit" disabled={loading}
                className="w-full flex items-center justify-center gap-2 bg-gold hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed text-brand-dark text-sm font-semibold px-4 py-3 rounded-lg transition-colors shadow-sm"
              >
                {loading ? (
                  <><span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />Signing in…</>
                ) : (
                  <>Sign in <ArrowRight size={15} /></>
                )}
              </button>
            </form>
            )}

            <p className="text-center text-sm text-ps-hint mt-6">
              New to {PRODUCT_NAME}?{" "}
              <Link href="/signup" className="text-link hover:text-link-hover font-medium transition-colors">
                Create your account →
              </Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
