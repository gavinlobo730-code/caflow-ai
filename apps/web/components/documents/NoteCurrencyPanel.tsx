"use client";

import { useId } from "react";
import { Input } from "@/components/ui/field";
import { ErrorState } from "@/components/ui/states";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/dates/format";
import { baseTotalOfHeads } from "@/lib/services/currencyPreview";
import { formatPaise } from "@/lib/money/format";
import type { NoteCurrency, NoteKind } from "@/lib/notes/useNoteCurrency";

/**
 * How the books take a note in a foreign currency (POST-A-585). The question, what each answer does and the standard's own words are the server's; this only asks.
 * Nothing is drawn for a note in rupees.
 */
export function NoteCurrencyPanel({ note, disabled, noteDate }: { note: NoteCurrency; disabled: boolean; noteDate: string }) {
  const group = useId();
  if (!note.foreign) return null;
  const q = note.question;
  return (
    <section aria-label={`This note is in ${note.currency}`} className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <h2 className="text-xs font-semibold text-ps-body">This note is in {note.currency}</h2>
      {!q && note.unread && <ErrorState message={note.unread} onRetry={note.readAgain} />}
      {!q && !note.unread && <LoadingRegion label={`Reading the ${note.currency} document`}><SkeletonText lines={3} /></LoadingRegion>}
      {q && (
        <>
          <fieldset className="text-xs text-ps-label" disabled={disabled}>
            <legend className="mb-2 max-w-3xl">
              {q.question}
              {note.basis === null && <span className="ml-1 text-ps-hint">Required before you issue this note.</span>}
            </legend>
            <div className="flex flex-col gap-2">
              {q.choices.map((c) => (
                <label key={c.rate_basis} className={`flex items-start gap-2 ${disabled ? "opacity-50" : "cursor-pointer"}`}>
                  <input type="radio" name={group} className="mt-0.5" checked={note.basis === c.rate_basis} onChange={() => note.setBasis(c.rate_basis)} />
                  <span>
                    <span className="text-ps-body">{c.label}</span>
                    <span className="block text-3xs text-ps-hint">{c.effect}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          {note.basis === "own_day_rate" && (
            <div className="max-w-xs">
              <label htmlFor={`${group}-rate`} className="block text-xs font-medium text-ps-label mb-1">Rupees for 1 {note.currency} on {formatDate(noteDate)}</label>
              <Input id={`${group}-rate`} size="sm" inputMode="decimal" value={note.rate} onChange={(e) => note.setRate(e.target.value)} disabled={disabled} placeholder="83.25" />
              {q.no_rate_on_record && !disabled && <p className="mt-1 text-3xs text-ps-hint">{q.no_rate_on_record}</p>}
            </div>
          )}
          {q.last_answer && !disabled && (
            <p className="text-3xs text-ps-hint">
              Last time, on {q.last_answer.note_no} of {formatDate(q.last_answer.note_date)}, this client took it at {q.last_answer.rate_basis === "document_rate" ? "the document's own rate" : "the rate of the note's own day"}.
            </p>
          )}
          <details className="text-xs text-ps-label">
            <summary className="cursor-pointer text-link">What Accounting Standard 11 says</summary>
            {q.standard.map((p) => <p key={p.paragraph} className="mt-2 max-w-3xl">Paragraph {p.paragraph}: &ldquo;{p.words}&rdquo;</p>)}
          </details>
        </>
      )}
    </section>
  );
}

export const NOTE_WORDS: Record<NoteKind, { document: string; party: string; lowers: boolean }> = {
  credit_note: { document: "invoice", party: "customer", lowers: true },
  sales_debit_note: { document: "invoice", party: "customer", lowers: false },
  debit_note: { document: "bill", party: "supplier", lowers: true },
  purchase_credit_note: { document: "bill", party: "supplier", lowers: false },
};

/**
 * What a note's total means for the document it corrects: the rupees it is worth, what the document still owes, and what of the note is left over. `openPaise` is what a
 * document in rupees still owes, or null where none is chosen; a foreign one's is the server's, and so is how much of it notes may still take back (CGST Act s.34).
 */
export function NoteAgainstItsDocument({ kind, note, totals, openPaise }: {
  kind: NoteKind; note: NoteCurrency; openPaise: number | null;
  totals: { taxable_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number; cess_paise: number; grand_total_paise: number };
}) {
  const { document, party, lowers } = NOTE_WORDS[kind];
  const open = note.foreign ? note.question?.document_open_minor ?? null : openPaise;
  const rupees = note.foreign && totals.grand_total_paise > 0 && note.question
    ? baseTotalOfHeads([totals.taxable_paise, totals.cgst_paise, totals.sgst_paise, totals.igst_paise, totals.cess_paise], note.question.exchange_rate, note.question.minor_unit) : null;
  const over = open === null ? 0 : Math.max(0, totals.grand_total_paise - open);
  const mayTakeBack = note.foreign ? note.question?.document_left_to_take_back_minor ?? null : null;
  const refused = mayTakeBack !== null && totals.grand_total_paise > mayTakeBack;
  return (
    <>
      {rupees !== null && note.question && (
        <p className="text-3xs text-ps-hint pt-1">In rupees, at the {document}&apos;s rate of {note.question.exchange_rate}: {formatPaise(rupees)}</p>
      )}
      {open !== null && !lowers && (
        <p className="text-3xs text-ps-hint pt-1">The {document} owes {note.money(open)} today, and this note adds to it.</p>
      )}
      {open !== null && lowers && (
        <p className="text-3xs text-ps-hint pt-1">
          The {document} still owes {note.money(open)}.
          {over > 0 && !refused && (
            <span className="block text-ps-label mt-0.5">
              {note.money(over)} of this note is more than that. It stays as {party === "customer" ? "the customer's credit" : "your credit with the supplier"}, to put against another {document}.
              {mayTakeBack === null && ` All the notes on a ${document} together cannot be more than it charged.`}
            </span>
          )}
          {refused && mayTakeBack !== null && (
            <span className="block text-state-problem mt-0.5">
              This note is for more than the {document} charged, less the notes already issued on it. It can be for {note.money(mayTakeBack)} at most, and it is refused when you issue it.
            </span>
          )}
        </p>
      )}
    </>
  );
}
