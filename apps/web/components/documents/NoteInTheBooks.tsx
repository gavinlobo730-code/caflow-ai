"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/use-toast";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatPaise } from "@/lib/money/format";
import { isAbroad, asBilled } from "@/components/documents/OwnCurrency";
import { NOTE_WORDS } from "@/components/documents/NoteCurrencyPanel";
import type { NoteKind, StoredNoteCurrency } from "@/lib/notes/useNoteCurrency";

const ApplyForeignAdvanceModal = dynamic(() => import("@/components/allocation/ApplyForeignAdvanceModal"), { ssr: false });

/**
 * On a note's own page: how the books took it where it is in a foreign currency, and what of it is left as the party's credit, with the way to put that against another
 * invoice or bill (POST-A-585). Which it is and how much are the server's; nothing is drawn where there is nothing to say.
 */
export function NoteInTheBooks({ kind, note, onApplied }: { kind: NoteKind; note: StoredNoteCurrency & { id: string }; onApplied: () => void }) {
  const [applying, setApplying] = useState(false);
  const mayApply = usePermissions().can("accounting", "write");
  const { document, party, lowers } = NOTE_WORDS[kind];
  const abroad = isAbroad(note);
  const left = note.left_paise ?? 0;
  if (!abroad && left <= 0) return null;
  return (
    <section className="space-y-1.5 rounded-lg border border-ps-border bg-ps-bg px-3 py-2 text-xs text-ps-label">
      {abroad && (
        <p>
          {note.rate_basis === "own_day_rate" ? `In the books at the rate of the note's own day, ${Number(note.books_rate ?? 0)} to 1 ${note.txn_currency}.`
            : note.rate_basis === "document_rate" ? `In the books at the ${document}'s own rate.`
              : `Not said yet: whether the books take it at the ${document}'s rate or at the note's own day's. Edit the note to say, before you issue it.`}
        </p>
      )}
      {lowers && left > 0 && (kind === "credit_note" || kind === "debit_note") && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p>
            <span className="font-medium text-ps-body">{asBilled(note, note.left_minor ?? 0)}{abroad ? ` (${formatPaise(left)} in the books)` : ""}</span>{" "}
            is left of it: {party === "customer" ? "the customer's credit" : "your credit with the supplier"}.
          </p>
          {mayApply && <Button variant="outline" size="sm" onClick={() => setApplying(true)}>Put it against another {document}</Button>}
        </div>
      )}
      {applying && (kind === "credit_note" || kind === "debit_note") && (
        <ApplyForeignAdvanceModal kind={kind} paidId={note.id} onClose={() => setApplying(false)}
          onSaved={(message) => { setApplying(false); toast({ title: message }); onApplied(); }} />
      )}
    </section>
  );
}
