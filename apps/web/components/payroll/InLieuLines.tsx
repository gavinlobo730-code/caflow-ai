"use client";

/**
 * THE OTHER PAYMENTS FOR LEAVING, on a settlement or after one (POST-B-166): severance, retrenchment and voluntary-retirement money, a Keyman policy's sum, and
 * what is paid once somebody has gone. The kinds, what each is and the section it rests on come from the server.
 */
import { useEffect, useState } from "react";
import { api, type InLieuKind, type InLieuKinds } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { asksFor, NEW_IN_LIEU_LINE, type InLieuLine, type YesNo } from "@/lib/payroll/inLieu";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1";
const LABEL = "text-2xs text-ps-label block";

function Amount({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const bad = value.trim() !== "" && paiseFromRupeeInput(value) === null;
  return (
    <label className={LABEL}>{label}
      <input type="text" inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} className={`${FIELD} ${bad ? "border-state-problem-border" : ""}`} />
      {bad && <span className="text-3xs text-state-problem">Not an amount.</span>}
    </label>
  );
}

export function InLieuLines({ lines, door, onChange }: {
  lines: InLieuLine[];
  /** Which list of kinds: what a settlement may hold, or what may be paid to somebody who has already left. */
  door: "at_leaving" | "after_leaving";
  onChange: (lines: InLieuLine[]) => void;
}) {
  const [kinds, setKinds] = useState<InLieuKinds | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.payroll.profitsInLieuKinds()
      .then((res) => { if (live) { const read = objectOrNull<InLieuKinds>(res.data); if (read) setKinds(read); else setErr(res.error ?? "Couldn't read the kinds of payment."); } })
      .catch((e) => { if (live) setErr(failureSentence(e, "Couldn't read the kinds of payment.", "read")); });
    return () => { live = false; };
  }, []);
  const offered = arrayOrEmpty<InLieuKind>(kinds?.[door]);
  const set = (i: number, patch: Partial<InLieuLine>) => onChange(lines.map((l, n) => (n === i ? { ...l, ...patch } : l)));
  if (err) return <Callout tone="problem">{err}</Callout>;
  if (!kinds) return <LoadingRegion label="Loading the kinds of payment"><SkeletonText lines={1} /></LoadingRegion>;
  return (
    <div className="space-y-2">
      {lines.map((l, i) => {
        const kind = offered.find((k) => k.key === l.kind), asks = asksFor(l);
        return (
          <div key={i} className="rounded-lg border border-ps-border p-2.5 space-y-2">
            <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
              <label className={LABEL}>What it is for
                <select value={l.kind} onChange={(e) => set(i, { kind: e.target.value })} className={FIELD}>
                  <option value="">Choose</option>
                  {offered.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                </select>
              </label>
              <Amount label="Amount (₹)" value={l.amount} onChange={(amount) => set(i, { amount })} />
              <label className={LABEL}>Name on the record (optional)
                <input value={l.label} maxLength={80} onChange={(e) => set(i, { label: e.target.value })} className={FIELD} />
              </label>
            </div>
            {kind && <p className="text-3xs text-ps-hint">{kind.hint} {kind.section}.</p>}
            {asks.scheme && (
              <label className="text-2xs text-ps-label flex items-center gap-1.5">
                <input type="checkbox" checked={l.approvedScheme} onChange={(e) => set(i, { approvedScheme: e.target.checked })} />
                Paid under a scheme the Central Government approved, so the limits do not apply
              </label>
            )}
            {asks.section25f && <Amount label="The sum section 25F(b) of the Industrial Disputes Act gives (₹)" value={l.section25f} onChange={(section25f) => set(i, { section25f })} />}
            {asks.conditions && (
              <label className={LABEL}>Never claimed before, no relief under section 89 taken on it, and the scheme meets Rule 2BA
                <select value={l.conditionsMet} onChange={(e) => set(i, { conditionsMet: e.target.value as YesNo })} className={FIELD}>
                  <option value="">Not stated</option><option value="yes">Yes</option><option value="no">No</option>
                </select>
                <span className="text-3xs text-ps-hint">Up to {kinds.voluntary_retirement_limit} is exempt only where this is yes.</span>
              </label>
            )}
            <button type="button" onClick={() => onChange(lines.filter((_, n) => n !== i))} className="text-2xs text-state-problem hover:underline">Remove this payment</button>
          </div>
        );
      })}
      <button type="button" onClick={() => onChange([...lines, NEW_IN_LIEU_LINE])} className="px-2.5 py-1 text-2xs border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">
        Add a payment
      </button>
    </div>
  );
}
