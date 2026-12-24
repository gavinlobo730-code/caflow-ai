"use client";

import { useState, useEffect, useCallback } from "react";
import { Lock, Unlock, Shield, AlertTriangle, KeyRound, Eye, EyeOff } from "lucide-react";
import { Modal } from "@/components/ui/modal";
import { TableSkeleton } from "@/components/ui/skeleton";
import { getSupabaseClient } from "@/lib/supabase/client";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { doingOf, errorPageSentence, fetchBounded, looksLikeMarkup, notOursSentence } from "@/lib/api/failureSentence";
import { promptDialog } from "@/components/ui/confirm-dialog";
import { withFreshCode } from "@/lib/auth/freshCodeStepUp";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Year locks are written ONLY through the Partner-gated backend endpoint (a DB
 *  trigger blocks direct table writes). The PIN is verified server-side and never
 *  sent to the browser. Returns the standard { success, data, error } envelope. */
async function callApi(
  path: string,
  method: "GET" | "POST",
  body?: unknown,
): Promise<{ success: boolean; data: unknown; error: string | null }> {
  const sb = getSupabaseClient();
  const { data: { session } } = await sb.auth.getSession();
  const token = session?.access_token;
  const res = await fetchBounded(`${API_BASE}${path}`, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  }, doingOf(method));
  const text = await res.text().catch(() => "");
  let json: Record<string, unknown> = {};
  let readable = text.trim() !== "";
  try { json = text ? (JSON.parse(text) as Record<string, unknown>) : {}; } catch { readable = false; /* a body that is not JSON */ }
  if (!res.ok) {
    // A gateway's page under a failed status is said as one, and not printed as the markup it is.
    const detail = json.detail ?? json.error ?? (looksLikeMarkup(text) ? errorPageSentence(res.status) : text);
    return { success: false, data: null, error: typeof detail === "string" ? explainMfaRefusal(detail) : "Request failed" };
  }
  // A success whose body is not JSON (a proxy's page that arrives with a 200, or nothing at all) says nothing about whether the change went through, and "Failed to update" over a period lock was a claim
  // that it did not (POST-A-406).
  if (!readable) return { success: false, data: null, error: notOursSentence(doingOf(method)) };
  return json as { success: boolean; data: unknown; error: string | null };
}

/** The years this screen offers: derived from the clock, UNIONED with every
 *  year that actually carries a lock (ACC-18).
 *
 *  THE DEFECT. This was four hardcoded years ending at 2025-26, so FY 2026-27 —
 *  the current one — could not be locked at all, and any lock on a year outside
 *  the four was INVISIBLE here and therefore un-unlockable. That stopped being
 *  cosmetic with migration 361, which made the firm lock reach the POSTING
 *  KERNEL: a lock the CA cannot see now refuses every entry in its year, from a
 *  screen that shows nothing to explain it and offers no way to lift it.
 *
 *  The union is the half that matters. Deriving alone would still hide a lock
 *  on a year older than the window — and the older the lock, the less likely
 *  anyone remembers setting it.
 */
function fyRows(lockedYears: string[]) {
  const derived = financialYearChoicesAround(null, FY_LOCK_CHOICE_COUNT);
  const all = Array.from(new Set([...derived, ...lockedYears]))
    .sort()
    .reverse();
  return all.map((label) => {
    const start = Number(label.slice(0, 4));
    return {
      label,
      display: `FY ${label} (Apr ${start} – Mar ${start + 1})`,
      // A year only on this list because it is LOCKED — outside the window the
      // screen would otherwise show. Worth marking: it is the case the CA has
      // no other way to find.
      beyondWindow: !derived.includes(label),
    };
  });
}

/** Four, as the hardcoded list offered — a lock screen reaches further back
 *  than an ordinary FY picker, because locking is something you do to years
 *  that are finished. */
const FY_LOCK_CHOICE_COUNT = 4;

// PIN dialog state type
type PinDialog = { fy: string; isLocked: boolean } | null;

function PinModal({
  dialog, pinSet, onConfirm, onClose,
}: {
  dialog: PinDialog;
  pinSet: boolean;
  onConfirm: (fy: string, isLocked: boolean, enteredPin: string) => void;
  onClose: () => void;
}) {
  const [pin, setPin] = useState("");
  const [newPin, setNewPin] = useState("");
  const [confirmPin, setConfirmPin] = useState("");
  const [showPin, setShowPin] = useState(false);
  const [err, setErr] = useState("");

  if (!dialog) return null;
  const d = dialog; // narrowed non-null for use inside callbacks
  const isSettingPin = !pinSet;

  function submit() {
    setErr("");
    if (isSettingPin) {
      if (newPin.length < 4) { setErr("PIN must be at least 4 characters"); return; }
      if (newPin !== confirmPin) { setErr("PINs do not match"); return; }
      onConfirm(d.fy, d.isLocked, newPin);
    } else {
      // The PIN is verified server-side; we just collect it here.
      if (!pin) { setErr("Enter the firm PIN"); return; }
      onConfirm(d.fy, d.isLocked, pin);
    }
  }

  return (
    // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus moved to the PIN box and given back. Nothing is in flight while
    // it is open (confirming closes it and the page then sends the request), so nothing holds its close.
    <Modal title={isSettingPin ? "Set Lock PIN" : d.isLocked ? "Unlock Year" : "Lock Year"} maxWidthClass="max-w-sm" onClose={onClose}
      footer={<>
        <button onClick={onClose}
          className="flex-1 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg">
          Cancel
        </button>
        <button onClick={submit}
          className="flex-1 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover">
          {isSettingPin ? "Set PIN & Lock" : "Confirm"}
        </button>
      </>}>
        <p className="text-sm text-ps-label">
          {isSettingPin
            ? "No PIN is set yet. Create the PIN that is asked for whenever a financial year is locked or unlocked."
            : `Enter the firm PIN to ${d.isLocked ? "unlock" : "lock"} FY ${d.fy}.`}
        </p>

        {isSettingPin ? (
          <div className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">New PIN</label>
              <div className="relative">
                <input aria-label="New PIN"
                  type={showPin ? "text" : "password"}
                  value={newPin}
                  onChange={e => setNewPin(e.target.value)}
                  placeholder="Min 4 characters"
                  className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm pr-9 outline-none focus:border-brand"
                />
                <button aria-label={showPin ? "Hide the PIN" : "Show the PIN"} type="button" onClick={() => setShowPin(v => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ps-hint">
                  {showPin ? <EyeOff size={14} /> : <Eye size={14} />}
                </button>
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Confirm PIN</label>
              <input aria-label="Confirm PIN"
                type={showPin ? "text" : "password"}
                value={confirmPin}
                onChange={e => setConfirmPin(e.target.value)}
                placeholder="Re-enter PIN"
                onKeyDown={e => e.key === "Enter" && submit()}
                className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm outline-none focus:border-brand"
              />
            </div>
          </div>
        ) : (
          <div className="relative">
            <input aria-label="PIN"
              autoFocus
              type={showPin ? "text" : "password"}
              value={pin}
              onChange={e => setPin(e.target.value)}
              onKeyDown={e => e.key === "Enter" && submit()}
              placeholder="Enter firm PIN"
              className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm pr-9 outline-none focus:border-brand"
            />
            <button aria-label={showPin ? "Hide the PIN" : "Show the PIN"} type="button" onClick={() => setShowPin(v => !v)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ps-hint">
              {showPin ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </div>
        )}

        {err && <p role="alert" className="text-xs text-state-problem">{err}</p>}
    </Modal>
  );
}

function LockYearContent() {
  const [lockedYears, setLockedYears] = useState<string[]>([]);
  const [pinSet, setPinSet] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [pinDialog, setPinDialog] = useState<PinDialog>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await callApi("/api/accounting/year-lock", "GET");
      if (!res.success) throw new Error(res.error ?? "Failed to load");
      const d = res.data as { locked_financial_years?: string[]; pin_set?: boolean };
      setLockedYears(d.locked_financial_years ?? []);
      setPinSet(!!d.pin_set);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // A FORGOTTEN PIN (POST-B-335). The server removes the stored PIN so the next lock sets a new one; it asks the permission that locks a
  // year, an authenticator code entered in the last five minutes (the page asks for one when refused, `withFreshCode`) and a typed
  // reason. The PIN is never shown, locked years stay locked, the reset is recorded with the reason and the other Partners are told.
  const [resetting, setResetting] = useState(false);
  async function resetPin() {
    const reason = await promptDialog({
      title: "Reset the lock PIN?",
      message: "This removes the firm's lock PIN. Locked years stay locked. The next person to lock a year sets a new PIN. "
        + "The reset is recorded with your reason, and the other Partners are told.",
      label: "Why is the PIN being reset? (a few words)",
      required: true,
      danger: true,
      confirmLabel: "Reset PIN",
    });
    if (!reason || !reason.trim()) return;
    setResetting(true);
    setError(null);
    try {
      const res = await withFreshCode(async () => {
        const r = await callApi("/api/accounting/year-lock/pin-reset", "POST", { reason: reason.trim() });
        if (!r.success) throw new Error(r.error ?? "The PIN could not be reset.");
        return r;
      });
      const told = (res.data as { partners_told?: number } | null)?.partners_told ?? 0;
      setPinSet(false);
      setToast(`Lock PIN reset. ${told === 1 ? "1 other Partner was" : `${told} other Partners were`} told. The next lock sets a new PIN.`);
      setTimeout(() => setToast(null), 6000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The PIN could not be reset.");
    } finally {
      setResetting(false);
    }
  }

  async function toggleLock(fy: string, currentlyLocked: boolean, enteredPin: string) {
    setSaving(fy);
    setPinDialog(null);
    try {
      const res = await callApi("/api/accounting/year-lock", "POST", {
        financial_year: fy,
        lock: !currentlyLocked,
        pin: enteredPin || undefined,
      });
      if (!res.success) throw new Error(res.error ?? "Failed to update");
      const d = res.data as { locked_financial_years?: string[]; pin_set?: boolean };
      setLockedYears(d.locked_financial_years ?? []);
      setPinSet(!!d.pin_set);
      setToast(currentlyLocked ? `FY ${fy} unlocked` : `FY ${fy} locked — no further edits allowed`);
      setTimeout(() => setToast(null), 4000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update");
    } finally {
      setSaving(null);
    }
  }

  return (
    <div className="p-4 sm:p-6 max-w-2xl mx-auto space-y-6">
      {/* Header */}
      <PageHeader
        back={{ href: "/accounting", label: "Accounting" }}
        icon={<Shield className="w-5 h-5 text-brand" />}
        title="Lock Financial Year"
        subtitle="Lock closed years to prevent accidental edits"
      />

      {/* Warning */}
      <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3 flex gap-3">
        <AlertTriangle className="w-4 h-4 text-state-attention shrink-0 mt-0.5" />
        <div className="text-sm text-state-attention">
          <p className="font-medium">Locking a year prevents all journal entries, invoice edits, and adjustments for that period.</p>
          <p className="text-xs mt-1 text-state-attention">Locking and unlocking need the permission to approve the books. Unlock before making any corrections.</p>
        </div>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {/* FY list */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-3 border-b border-ps-border bg-ps-bg">
          <p className="text-xs font-semibold text-ps-label uppercase tracking-wide">Financial Years</p>
        </div>
        {loading ? (
          <TableSkeleton bare rows={4} cols={3} />
        ) : (
          <div className="divide-y divide-ps-border">
            {fyRows(lockedYears).map((fy) => {
              const isLocked = lockedYears.includes(fy.label);
              const isSaving = saving === fy.label;
              return (
                <div key={fy.label} className="flex items-center justify-between px-5 py-4">
                  <div className="flex items-center gap-3">
                    {isLocked
                      ? <Lock className="w-4 h-4 text-state-problem" />
                      : <Unlock className="w-4 h-4 text-ps-disabled" />
                    }
                    <div>
                      <p className="text-sm font-medium text-ps-ink">{fy.display}</p>
                      <p className={`text-xs mt-0.5 ${isLocked ? "text-ps-ink font-medium" : "text-ps-hint"}`}>
                        {isLocked ? "Locked — no edits permitted" : "Open — edits allowed"}
                      </p>
                      {/* A year shown ONLY because it is locked. Before ACC-18
                          this row did not exist at all: the list was four
                          hardcoded years, so a lock outside them was invisible
                          here and could not be lifted — while migration 361 had
                          it refusing every posting in that year. */}
                      {fy.beyondWindow && (
                        <p className="text-xs mt-0.5 text-state-attention">
                          Outside the usual range — shown because it is locked.
                        </p>
                      )}
                    </div>
                  </div>
                  <button
                    onClick={() => setPinDialog({ fy: fy.label, isLocked })}
                    disabled={isSaving}
                    className={`text-xs px-4 py-1.5 rounded-lg font-medium transition-colors disabled:opacity-50 ${
                      isLocked
                        ? "bg-ps-muted text-ps-body hover:bg-ps-hover"
                        : "bg-gold text-brand-dark hover:bg-gold-hover"
                    }`}
                  >
                    {isSaving ? "…" : isLocked ? "Unlock" : "Lock Year"}
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* PIN status */}
      <div className="flex items-center justify-between bg-ps-bg rounded-xl px-4 py-3">
        <div className="flex items-center gap-2 text-sm text-ps-label">
          <KeyRound size={14} className="text-ps-hint" />
          <span>Lock PIN: </span>
          <span className={`font-medium ${pinSet ? "text-state-ready" : "text-state-attention"}`}>
            {pinSet ? "Set" : "Not set — will be created on first lock"}
          </span>
        </div>
        {pinSet && (
          <button type="button" onClick={resetPin} disabled={resetting}
            className="text-xs font-medium text-brand hover:underline disabled:opacity-50">
            {resetting ? "Resetting…" : "Forgot the PIN? Reset it"}
          </button>
        )}
      </div>

      <p className="text-xs text-ps-hint text-center">
        Locking follows AS-1 (Accounting Standard on Disclosure of Accounting Policies) — once books are closed, entries should not be changed without proper rectification journals in the next open period.
      </p>

      {/* Mounted only while it is open: the dialog used to stay mounted and merely draw nothing, so a PIN typed into it was still in its
          box (and behind its "show" eye) the next time anybody opened it on this screen. */}
      {pinDialog && (
        <PinModal
          dialog={pinDialog}
          pinSet={pinSet}
          onConfirm={(fy, isLocked, pin) => toggleLock(fy, isLocked, pin)}
          onClose={() => setPinDialog(null)}
        />
      )}

      {/* Toast */}
      {toast && (
        <div className="fixed bottom-6 right-6 bg-ps-ink text-white text-sm px-4 py-3 rounded-xl shadow-lg">
          {toast}
        </div>
      )}
    </div>
  );
}

// WHO MAY OPEN THIS IS THE ONE TABLE'S ANSWER (`lib/access/screenAccess.ts`, POST-A-543): the permission the server asks to
// set the lock, accounting approve, a Partner's by default. The page carried a Partner-only role guard of its own, which
// refused somebody a Partner had ticked for it although the server would have let them lock the year.
export default function LockYearPage() {
  return <LockYearContent />;
}
