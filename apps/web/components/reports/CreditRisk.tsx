"use client";

/**
 * Which kind of doubtful receivable an invoice is, for a company that follows Ind AS (POST-B-185). Schedule III Division II takes them in two kinds, and the
 * server says which two (`schedule.credit_risks`); a client on Division I is sent none and keeps the plain Yes/No mark.
 */
import type { AgeingDocument, AgeingTable } from "@/lib/api";
import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";
import { formatPaise } from "@/lib/services/formatting";
import type { Answer } from "@/lib/api/contract";

type Kind = Answer<"POST /api/accounting/schedule-iii/ageing/classify", "credit_risk">;
export type CreditRisk = { key: Kind; label: string };
/** What one choice sends: naming a kind marks the invoice doubtful, and considering it good takes the kind with it. */
export type CreditRiskMark = { credit_risk: Kind } | { considered_doubtful: boolean };

export function CreditRiskSelect({ d, risks, busy, onMark }: { d: AgeingDocument; risks: CreditRisk[]; busy: boolean; onMark: (mark: CreditRiskMark) => unknown }) {
  const at = !d.considered_doubtful ? "good" : d.credit_risk ?? "unsaid";
  return (
    <Select aria-label={`Credit risk of invoice ${d.invoice_no || "with no number"}`} value={at} disabled={busy}
      onChange={(e) => void onMark(e.target.value === "good" ? { considered_doubtful: false } : { credit_risk: e.target.value as Kind })}
      size="sm" className="text-ps-body pl-2 py-1 text-2xs w-auto">
      <option value="good">Considered good</option>
      {at === "unsaid" && <option value="unsaid" disabled>Doubtful, kind not said</option>}
      {risks.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
    </Select>
  );
}

/** The doubtful money that is in none of the six rows, said beside the table it is missing from. */
export function CreditRiskUnsaid({ table, onOpen }: { table: AgeingTable; onOpen: () => void }) {
  if (!table.unsaid_paise) return null;
  return (
    <div className="px-4 pb-3">
      <Callout tone="attention">
        {formatPaise(table.unsaid_paise)} of doubtful receivables is in none of these rows, because nobody has said which kind it is.{" "}
        <button type="button" onClick={onOpen} className="underline underline-offset-2">Say it on the invoices</button>
      </Callout>
    </div>
  );
}
