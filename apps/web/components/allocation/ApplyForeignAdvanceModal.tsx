"use client";

/**
 * Put what is left of a foreign-currency payment or receipt, or of an issued credit or debit note in any currency (POST-A-585), against another bill or invoice
 * (POST-A-957): one dialog for all four, because the rule is one. The rupee dialogs re-send every allocation; this one only adds, in the advance's own currency, and an application is undone by reversing the
 * payment or receipt; one of a note's cannot be undone. What is left, the documents it can go to and the exchange difference are all the server's.
 */
import { useCallback, useEffect, useState } from "react";
import { apiCall, apiGet, getAuthToken, fmt } from "@/lib/invoices/shared";
import { useServerPreview } from "@/lib/api/useServerPreview";
import { objectWithLists } from "@/lib/api/shape";
import { amountReader, currencyAmountHint, currencyInputFromMinor } from "@/lib/money/currencyAmount";
import { formatMoney } from "@/lib/services/formatting";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Body } from "@/lib/api/contract";

interface Position {
  paid_no: string | null; paid_on: string; currency: string; minor_unit: number; left: number; carried_paise: number;
  documents: { document_id: string; document_no: string; document_date: string; left: number; exchange_rate: string }[];
}
interface Applied { why: string; difference_paise: number; left_after: number; carried_after_paise: number; minor_unit: number; currency: string }

const WORDS = {
  payment: { called: "payment", document: "Bill", party: "supplier" },
  receipt: { called: "receipt", document: "Invoice", party: "customer" },
  credit_note: { called: "credit note", document: "Invoice", party: "customer" },
  debit_note: { called: "debit note", document: "Bill", party: "supplier" },
} as const;

export default function ApplyForeignAdvanceModal({ kind, paidId, onClose, onSaved }: {
  kind: keyof typeof WORDS; paidId: string; onClose: () => void; onSaved: (message: string) => void;
}) {
  const [position, setPosition] = useState<Position | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [day, setDay] = useState(todayIstISO());
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();
  const words = WORDS[kind];
  const path = `/api/foreign-advances/${kind}/${paidId}`;

  const load = useCallback(async () => {
    setUnread(null); setPosition(null);
    try {
      const res = await apiGet(path, await getAuthToken());
      const got = res.success ? objectWithLists<Position>(res.data, "documents") : null;
      if (!got) throw new Error(res.error ?? "What is left of it could not be read.");
      setPosition(got);
    } catch (e) { setUnread(e instanceof Error ? e.message : "What is left of it could not be read."); }
  }, [path]);
  useEffect(() => { load(); }, [load]);

  const read = amountReader(true, position?.minor_unit ?? null);
  const typed = (position?.documents ?? []).map((d) => ({ ...d, amount: read(amounts[d.document_id] ?? "") }));
  const unreadable = typed.some((d) => d.amount === null);
  const chosen = typed.filter((d) => (d.amount ?? 0) > 0);
  // A day the box could not read, or refuses, hands up "" and its own sentence under the box, so there is nothing to ask about until it is put right.
  const body = position && chosen.length > 0 && !unreadable && day
    ? { applied_on: day, allocations: chosen.map((d) => ({ document_id: d.document_id, amount: d.amount ?? 0 })) } : null;
  const preview = useServerPreview<Applied>(`/api/foreign-advances/${kind}/${paidId}/preview`, body satisfies Body<"POST /api/foreign-advances/{kind}/{paid_id}/preview"> | null, "What applying it would do could not be worked out.");
  const abroad = position?.currency !== "INR";
  const isANote = kind === "credit_note" || kind === "debit_note";
  const money = (minor: number) => (position ? formatMoney(minor, position.currency, position.minor_unit) : "");

  async function apply() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (!body) return;
    setSaving(true); setErr(null);
    try {
      const res = await apiCall(`/api/foreign-advances/${kind}/${paidId}/apply`, "POST", body satisfies Body<"POST /api/foreign-advances/{kind}/{paid_id}/apply">, await getAuthToken());
      if (!res.success || !res.data) throw new Error(res.error ?? "That did not save.");
      const done = res.data as Applied;
      onSaved(`${position?.paid_no ?? "The advance"} applied. ${done.why}${done.left_after > 0 ? ` ${money(done.left_after)} is still left of it.` : ""}`);
    } catch (e) { setErr(e instanceof Error ? e.message : "That did not save."); }
    finally { setSaving(false); }
  }

  return (
    <Modal title={`Apply ${position?.paid_no ?? `this ${words.called}`}`} note={position ? abroad ? <>{money(position.left)} left, carried in the books at {fmt(position.carried_paise)}</> : <>{money(position.left)} left</> : undefined}
      maxWidthClass="max-w-[720px]" onClose={() => { if (!saving) onClose(); }}>
      {unread ? (
        <div className="flex items-center gap-3">
          <p className="text-xs text-state-problem">{unread}</p>
          <button onClick={load} className="text-2xs px-2 py-1 border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">Try again</button>
        </div>
      ) : !position ? <LoadingRegion label="Loading what is left"><SkeletonText lines={3} /></LoadingRegion>
        : position.documents.length === 0 ? (
          <p className="text-xs text-ps-hint py-6 text-center">
            This {words.party} has nothing open{abroad ? ` in ${position.currency}` : ""} to put it against. Record the {words.document.toLowerCase()} first, then come back here.
          </p>
        ) : (
          <div className="space-y-3">
            <div className="max-w-[220px]">
              <label htmlFor="advance-applied-on" className="block text-xs font-medium text-ps-label mb-1">Applied on</label>
              <DateInput id="advance-applied-on" value={day} onChange={setDay} onStateChange={dates.watch("applied", "Applied on")} notAfter={todayIstISO()} anchor={todayIstISO()}
                size="sm" />
            </div>
            <div className="ps-table-scroll">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="py-1.5 pr-2">{words.document}</th>
                    <th className="py-1.5 pr-2">Date</th>
                    {abroad && <th className="py-1.5 pr-2 text-right">Booked at</th>}
                    <th className="py-1.5 pr-2 text-right">Still owed</th>
                    <th className="py-1.5">Apply ({position.currency})</th>
                  </tr>
                </thead>
                <tbody>
                  {typed.map((d) => (
                    <tr key={d.document_id} className="border-b border-ps-border">
                      <td className="py-1.5 pr-2 font-mono text-ps-ink">{d.document_no}</td>
                      <td className="py-1.5 pr-2 text-ps-label">{formatDate(d.document_date)}</td>
                      {abroad && <td className="py-1.5 pr-2 text-right font-mono">{d.exchange_rate}</td>}
                      <td className="py-1.5 pr-2 text-right font-mono text-state-attention">{money(d.left)}</td>
                      <td className="py-1.5">
                        <div className="flex items-center gap-1.5">
                          <Input value={amounts[d.document_id] ?? ""} type="text" inputMode="decimal" aria-label={`Amount to apply to ${d.document_no}`}
                            onChange={(e) => setAmounts((a) => ({ ...a, [d.document_id]: e.target.value }))}
                            size="sm" invalid={d.amount === null} className="w-28 text-right px-2 py-1 text-2xs" />
                          <button type="button" className="text-3xs px-1.5 py-1 border border-ps-border rounded text-ps-label hover:bg-ps-bg"
                            onClick={() => setAmounts((a) => ({ ...a, [d.document_id]: currencyInputFromMinor(Math.min(d.left, position.left), position.minor_unit) }))}>
                            All
                          </button>
                        </div>
                        {d.amount === null && <p className="text-3xs text-state-problem mt-0.5">{currencyAmountHint(position.currency, position.minor_unit)}</p>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {preview.error ? <Callout tone="problem">{preview.error}</Callout>
              : <p className="text-2xs text-ps-body" aria-live="polite">{preview.loading ? "Working it out…" : preview.data?.why ?? ""}</p>}
          </div>
        )}

      {err && <Callout tone="problem">{err}</Callout>}
      <div className="flex items-center justify-between gap-3 border-t border-ps-border pt-3">
        <p className="text-3xs text-ps-hint">{isANote ? "This cannot be taken off again once it is applied." : `To take it off again, reverse the ${kind}.`}</p>
        <div className="flex gap-2">
          <button disabled={saving} onClick={onClose} className="px-3 py-1.5 text-xs border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">Cancel</button>
          <Button variant="plain" size="none" onClick={apply} disabled={saving || preview.loading || !preview.data}
            className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
            {saving ? "Applying…" : "Apply"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
