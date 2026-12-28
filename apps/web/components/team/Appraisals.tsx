"use client";

import { useEffect, useState } from "react";
import { api, type TeamAppraisal } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { readRateInput } from "@/lib/time/rateInput";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";

/** How an appraisal reads in a table cell: the rating and the increment, or a dash where there is none. */
export function appraisalSummary(a: TeamAppraisal | undefined): { main: string; sub?: string } {
  if (!a) return { main: "—", sub: "not appraised" };
  return {
    main: `${a.rating} of 5`,
    sub: a.increment_monthly_paise !== null && a.increment_effective_from
      ? `+${formatPaise(a.increment_monthly_paise)} a month from ${formatDate(a.increment_effective_from)}${a.in_payroll ? ", in the payroll" : ""}`
      : "no increment",
  };
}

/** The box a Partner records one member's appraisal in (POST-A-589). Nothing is proposed: the rating, the notes and the increment are
 *  the Partner's own. The server refuses in words what cannot be saved. An increment already in the payroll is a salary there: shown, not changed. */
export function AppraisalDialog({ memberName, memberId, financialYear, existing, payrollNote, onClose, onSaved }: {
  memberName: string; memberId: string; financialYear: string; existing: TeamAppraisal | undefined; payrollNote: string;
  onClose: () => void; onSaved: (a: TeamAppraisal) => void;
}) {
  const [rating, setRating] = useState(existing?.rating ?? 0);
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [increment, setIncrement] = useState(existing?.increment_monthly_paise != null ? rupeeInputFromPaise(existing.increment_monthly_paise) : "");
  const [from, setFrom] = useState(existing?.increment_effective_from ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const dates = useDateProblems();

  async function save() {
    if (dates.first) { dates.refuseWith(setError); return; }
    const inc = readRateInput(increment);
    if (inc.kind === "invalid") { setError("The increment is an amount in rupees a month, or left empty for none."); return; }
    if (!rating) { setError("Choose a rating from 1 to 5."); return; }
    setSaving(true); setError(null);
    try {
      const res = await api.team.saveAppraisal(memberId, financialYear, {
        rating, notes: notes.trim() || null,
        increment_monthly_paise: inc.kind === "rate" ? inc.paise : null, increment_effective_from: from || null,
      });
      const a = objectOrNull<{ appraisal: TeamAppraisal }>(res.data)?.appraisal;
      if (!res.success || !a) { setError(res.error || "The appraisal was not saved."); return; }
      onSaved(a);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The appraisal was not saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={`Appraisal for ${memberName}, FY ${financialYear}`} maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="plain" size="none" onClick={onClose} disabled={saving}
            className="rounded-lg border border-ps-border px-3 py-1.5 text-sm text-ps-body hover:bg-ps-bg">Cancel</Button>
          <Button variant="plain" size="none" onClick={save} disabled={saving}
            className="rounded-lg bg-gold px-4 py-1.5 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
            {saving ? "Saving…" : "Save appraisal"}
          </Button>
        </div>
      }>
      <div className="space-y-3 text-sm">
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ps-label">Rating</legend>
          <div className="flex gap-1.5">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" aria-pressed={rating === n} onClick={() => setRating(n)}
                className={`h-9 w-9 rounded-lg border text-sm ${rating === n ? "border-brand bg-brand text-white" : "border-ps-border bg-white text-ps-body hover:bg-ps-bg"}`}>
                {n}
              </button>
            ))}
          </div>
        </fieldset>
        <label className="block text-xs font-medium text-ps-label">Notes
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={4} maxLength={4000}
            className="mt-1 w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm text-ps-ink" />
        </label>
        <div className="grid gap-3">
          <label className="block text-xs font-medium text-ps-label">Increment, ₹ a month
            <input inputMode="decimal" value={increment} onChange={(e) => setIncrement(e.target.value)} disabled={existing?.in_payroll}
              className="mt-1 w-full rounded-lg border border-ps-border-strong px-3 py-2 text-right text-sm disabled:bg-ps-bg disabled:text-ps-label" />
          </label>
          <label className="block text-xs font-medium text-ps-label">Takes effect from
            <DateInput id="appraisal-increment-from" aria-label="Increment takes effect from" value={from} disabled={existing?.in_payroll}
              onChange={(v) => setFrom(v)} onStateChange={dates.watch("from", "Takes effect from")} />
          </label>
        </div>
        <p className="text-xs text-ps-hint">{existing?.in_payroll ? "This increment is in the firm's payroll, so it is not changed here. The rating and the notes can be." : payrollNote}</p>
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

/** The signed-in person's own appraisals (POST-A-589), every year, newest first, and nobody else's. */
export function MyAppraisals() {
  const [rows, setRows] = useState<TeamAppraisal[] | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.team.myAppraisals().then((res) => {
      if (!live) return;
      const d = objectOrNull<{ appraisals: TeamAppraisal[]; payroll_note: string }>(res.data);
      if (!res.success || !d) { setError(res.error || "Your appraisals could not be read."); return; }
      setRows(arrayOrEmpty<TeamAppraisal>(d.appraisals));
      setNote(String(d.payroll_note ?? ""));
    }).catch((e) => { if (live) setError(e instanceof Error ? e.message : "Your appraisals could not be read."); });
    return () => { live = false; };
  }, []);
  if (error) return <p role="alert" className="text-xs text-state-problem">{error}</p>;
  if (!rows || rows.length === 0) return null;
  return (
    <div className="overflow-hidden rounded-xl border border-ps-border bg-white shadow-sm">
      <div className="border-b border-ps-border px-5 py-4">
        <h2 className="text-sm font-semibold text-ps-ink">Your appraisals</h2>
      </div>
      <ul className="divide-y divide-ps-border">
        {rows.map((a) => {
          const s = appraisalSummary(a);
          return (
            <li key={a.id} className="px-5 py-3 text-sm">
              <p className="text-ps-ink">FY {a.financial_year}: {s.main}</p>
              {s.sub && <p className="text-xs text-ps-label">{s.sub}</p>}
              {a.notes && <p className="mt-1 whitespace-pre-wrap text-xs text-ps-body">{a.notes}</p>}
            </li>
          );
        })}
      </ul>
      {note && <p className="border-t border-ps-border px-5 py-3 text-xs text-ps-hint">{note}</p>}
    </div>
  );
}
