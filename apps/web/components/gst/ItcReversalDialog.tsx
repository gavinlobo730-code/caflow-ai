"use client";

/**
 * Prepare an input-tax-credit reversal, check it, post it (POST-B-101, the owner's decision of 30-11-2026).
 *
 * Opened from the Rule 37, 37A, 42 and 43 workings on the GSTR-3B screen. The entry arrives with the ground, the return's month and the
 * figure filled in; the CA picks the ledger the credit is put to and clicks Post. DECIDES NOTHING: the figure, the ledgers the credit
 * leaves, the narration, the hint about the debit and every refusal are the server's (`services/itc_reversal_entry_service`), which posts
 * through the ordinary journal and puts the entry in the register the return reads.
 */
import { useCallback, useEffect, useState } from "react";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { api, type ReversalEntryAsk, type ReversalEntryPreview, type ReversalHeads } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSaveKey } from "@/lib/api/saveKey";
import { objectWithLists } from "@/lib/api/shape";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { gstPeriodLabel } from "@/lib/gst/period";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const BOX = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs text-ps-ink bg-white";
const HEADS: [keyof ReversalHeads, string][] = [["igst_paise", "IGST"], ["cgst_paise", "CGST"], ["sgst_paise", "SGST"], ["cess_paise", "Cess"]];

export function ItcReversalDialog({ ask, onClose, onPosted }: {
  ask: ReversalEntryAsk; onClose: () => void; onPosted: (reference: string, table: string) => void;
}) {
  const [entry, setEntry] = useState<ReversalEntryPreview | null>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [debit, setDebit] = useState("");
  const [day, setDay] = useState("");
  const [inAddition, setInAddition] = useState(false);
  const [error, setError] = useState("");
  const [posting, setPosting] = useState(false);
  const dates = useDateProblems();
  const saveKey = useSaveKey();
  const asked = JSON.stringify(ask);

  const load = useCallback(async () => {
    setError("");
    try {
      const res = await api.itcReversals.preview(JSON.parse(asked) as ReversalEntryAsk);
      if (!res.success || !res.data) throw new Error(res.error ?? "The entry could not be prepared.");
      const got = objectWithLists<ReversalEntryPreview>(res.data, "credit_lines", "debit_accounts", "notes");
      if (!got) throw new Error("The entry could not be prepared.");
      setEntry(got);
      setDebit(got.suggested_debit_account_id ?? "");
      setDay(got.entry_date);
      setTyped(Object.fromEntries(HEADS.map(([h]) => [h, got[h] ? rupeeInputFromPaise(got[h]) : ""])));
    } catch (e) {
      setError(failureSentence(e, "The entry could not be prepared.", "read"));
    }
  }, [asked]);
  useEffect(() => { void load(); }, [load]);

  const amounts = HEADS.map(([h, label]) => {
    const text = (typed[h] ?? "").trim();
    return { h, label, paise: text === "" ? 0 : paiseFromRupeeInput(text) };
  });
  const unread = amounts.filter((a) => a.paise === null);
  const total = amounts.reduce((sum, a) => sum + (a.paise ?? 0), 0);
  const already = entry?.already_reversed_paise ?? 0;
  const stop = !entry || !debit || unread.length > 0 || total <= 0 || !!dates.first || !day || (already > 0 && !inAddition);

  const post = async () => {
    if (stop || posting) return;
    setPosting(true); setError("");
    try {
      const heads = Object.fromEntries(amounts.map((a) => [a.h, a.paise ?? 0])) as unknown as ReversalHeads;
      const res = await api.itcReversals.post({ ...ask, ...heads, entry_date: day, debit_account_id: debit, in_addition: inAddition }, saveKey.current());
      if (!res.success || !res.data) throw new Error(res.error ?? "The entry was not posted.");
      saveKey.renew();
      onPosted(res.data.journal.reference_no, res.data.table);
    } catch (e) {
      setError(failureSentence(e, "The entry was not posted."));
    } finally {
      setPosting(false);
    }
  };

  return (
    <Modal title="Prepare the reversal" maxWidthClass="max-w-xl" onClose={() => { if (!posting) onClose(); }}
      note={entry ? `${entry.ground_text}. GSTR-3B for ${gstPeriodLabel(entry.period)}, Table ${entry.table}.` : undefined}
      footer={(
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-3xs text-ps-hint max-w-xs">Posting puts this in the books and in the reversal register. Nothing is sent to any portal.</p>
          <div className="flex gap-2">
            <button type="button" disabled={posting} onClick={onClose} className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
            <Button size="sm" onClick={post} disabled={stop || posting}>{posting ? "Posting…" : "Post the entry"}</Button>
          </div>
        </div>
      )}>
      <div className="space-y-4">
        {error && <Callout tone="problem">{error}</Callout>}
        {!entry && !error && <LoadingRegion label="Preparing the entry"><SkeletonText lines={5} /></LoadingRegion>}
        {entry && (
          <>
            {entry.about && <p className="text-sm text-ps-ink break-words">{entry.about}</p>}
            <fieldset className="space-y-1">
              <legend className="text-xs text-ps-label">Credit given back (₹)</legend>
              <div className="grid grid-cols-4 gap-2 max-sm:grid-cols-1">
                {amounts.map(({ h, label, paise }) => (
                  <label key={h} className="text-2xs text-ps-label">{label}
                    <input value={typed[h] ?? ""} inputMode="decimal" aria-invalid={paise === null || undefined} disabled={posting}
                      onChange={(e) => setTyped((t) => ({ ...t, [h]: e.target.value }))}
                      className={`${BOX} mt-1 text-right tabular-nums ${paise === null ? "border-state-problem" : ""}`} />
                  </label>
                ))}
              </div>
              {unread.length > 0 && <p className="text-2xs text-state-problem">{unread.map((a) => a.label).join(", ")}: this is not an amount.</p>}
            </fieldset>
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <div>
                <span className="text-xs text-ps-label">Put it to</span>
                <AccountLookup accounts={entry.debit_accounts} value={debit} onChange={setDebit} ariaLabel="Ledger the reversed credit is put to"
                  placeholder="Choose a ledger" size="sm" disabled={posting} className="mt-1" />
              </div>
              <label className="text-xs text-ps-label">Entry date
                <DateInput value={day} onChange={setDay} disabled={posting} onStateChange={dates.watch("entry_date", "Entry date")} className={`${BOX} mt-1`} />
              </label>
            </div>
            <p className="text-2xs text-ps-hint">{entry.debit_hint}</p>
            <div className="ps-table-scroll">
            <table className="w-full text-xs">
              <thead className="bg-ps-bg"><tr className="text-left text-ps-label border-b border-ps-border"><th className="py-1 font-medium">The entry</th><th className="py-1 text-right font-medium">Debit</th><th className="py-1 text-right font-medium">Credit</th></tr></thead>
              <tbody>
                <tr className="border-b border-ps-border">
                  <td className="py-1.5 pr-2 break-words">{entry.debit_accounts.find((a) => a.id === debit)?.account_name ?? "The ledger you choose"}</td>
                  <td className="py-1.5 text-right tabular-nums">{formatPaise(total)}</td><td />
                </tr>
                <tr>
                  <td className="py-1.5 pr-2 break-words">{entry.credit_lines.map((l) => l.account_name).join(", ") || "Input tax ledgers"}</td>
                  <td /><td className="py-1.5 text-right tabular-nums">{formatPaise(total)}</td>
                </tr>
              </tbody>
            </table>
            </div>
            <p className="text-2xs text-ps-label break-words">{entry.narration}</p>
            {already > 0 && (
              <label className="flex items-start gap-2 text-xs text-ps-body">
                <input type="checkbox" checked={inAddition} disabled={posting} onChange={(e) => setInAddition(e.target.checked)} className="mt-0.5" />
                {formatPaise(already)} is already registered for this under the same rule. This entry is in addition to it.
              </label>
            )}
            <ul className="space-y-1 text-2xs text-ps-label">{entry.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </>
        )}
      </div>
    </Modal>
  );
}
