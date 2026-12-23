"use client";

/**
 * The disposals on record, each of which can be taken back when it was recorded by mistake (POST-A-773).
 *
 * Taking one back reverses its entries on the day of the sale and puts the register back to what it stood at before, in one step on the server,
 * which also says why one cannot be: a closed year, a filed return that carries its GST, or a bank line tied to it.
 */
import { useState } from "react";
import { AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { request } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";

export interface RecordedDisposal { id: string; asset_code?: string | null; asset_name: string; disposal_date?: string | null }

export function RecordedDisposals({ rows, mayWrite, onTakenBack }: { rows: RecordedDisposal[]; mayWrite: boolean; onTakenBack: () => Promise<void> | void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  if (rows.length === 0 && !done) return null;

  async function takeBack(a: RecordedDisposal) {
    const named = `${a.asset_code ?? ""} ${a.asset_name}`.trim();
    if (!(await confirmDialog({
      title: "Take this disposal back?", confirmLabel: "Take back", danger: true,
      message: `${named} goes back on the register as it stood before the sale of ${formatDate(a.disposal_date ?? "")}. The sale's entries are reversed on that day. `
        + "Do this only where the asset was not sold, or its sale was recorded wrongly: record the right one afterwards.",
    }))) return;
    setBusy(a.id); setProblem(null); setDone(null);
    try {
      const res = await request<{ success: boolean; data: { asset_id: string } | null; error: string | null }>(
        `/api/fixed-assets/${encodeURIComponent(a.id)}/dispose/take-back`, { method: "POST" });
      if (!res.success) throw new Error(res.error ?? "The disposal was not taken back.");
      setDone(`${named} is on the register again as it stood before the sale. Its depreciation carries on from there.`);
      await onTakenBack();
    } catch (e) {
      setProblem(failureSentence(e, "The disposal was not taken back."));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-label="Disposals recorded" className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <h3 className="px-5 py-3 border-b border-ps-border text-sm font-semibold text-ps-ink">Disposals recorded</h3>
      {done && <div className="px-5 py-3"><Callout tone="note">{done}</Callout></div>}
      {problem && <div className="px-5 py-3"><Callout tone="problem">{problem}</Callout></div>}
      <ul className="divide-y divide-ps-border">
        {rows.map((a) => (
          <li key={a.id} className="px-5 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="min-w-0 flex-1 basis-48 break-words text-ps-ink">
              {a.asset_name} <span className="text-ps-label">{a.asset_code}, disposed of on {formatDate(a.disposal_date ?? "")}</span>
            </span>
            {mayWrite && (
              <Button size="sm" variant="outline" disabled={busy !== null} aria-label={`Take back the disposal of ${a.asset_name}`} onClick={() => takeBack(a)}>
                {busy === a.id ? "Taking back…" : "Take back"}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** What a CA is told before recording a disposal: the entry it makes, and what can be done about one recorded by mistake. */
export function DisposalReviewNotice() {
  return (
    <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-3 flex gap-2">
      <AlertCircle size={14} className="text-state-problem shrink-0 mt-0.5" />
      <div>
        <p className="text-xs font-semibold text-state-problem">Asset Disposal — CA Review Required</p>
        <p className="text-2xs text-state-problem mt-0.5">
          Disposal creates a journal entry: Dr Accumulated Depreciation (or Accumulated Amortisation, for an intangible asset on its own ledger) + Dr/Cr Bank / Cr Fixed Asset ± Profit/Loss on Disposal.
          CA must review before confirming. A disposal recorded by mistake can be taken back under Disposals recorded, while its period is open.
        </p>
      </div>
    </div>
  );
}
