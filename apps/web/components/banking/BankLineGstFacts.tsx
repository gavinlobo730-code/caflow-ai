"use client";

/**
 * BankLineGstFacts — the two facts GSTR-3B needs about a bank line that carries GST and that the rate alone does not say (POST-A-615).
 *
 *   * On money PAID OUT: whether CGST Act s.17(5) blocks the credit, and under which clause, each in the Act's words (served by the
 *     server, never copied here). A blocked line posts its whole amount to the ledger chosen; the return shows the tax in Table
 *     4(A)(5) and takes it out in 4(B)(1).
 *   * On an inter-State supply RECEIVED: the place of supply and whom it was made to, so it reaches Table 3.2. Neither is inferred:
 *     left empty, the supply stays in Table 3.1(a) alone, as before.
 *
 * It decides nothing: every refusal is the server's, in its words.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { INDIAN_STATES } from "@/lib/constants/indianStates";

type Choice = { key: string; label: string };

/** The facts as the pass sends them; `null` is "nobody said". */
export interface BankLineGstFactsValue {
  blockedClause: string | null;
  placeOfSupply: string | null;
  recipientClass: string | null;
}

export const NO_FACTS: BankLineGstFactsValue = { blockedClause: null, placeOfSupply: null, recipientClass: null };

/** The body keys the pass takes, or nothing where nobody said. */
export function gstFactsBody(value: BankLineGstFactsValue): Record<string, string> {
  const out: Record<string, string> = {};
  if (value.blockedClause) out.gst_credit_blocked_clause = value.blockedClause;
  if (value.placeOfSupply) out.gst_place_of_supply = value.placeOfSupply;
  if (value.recipientClass) out.gst_recipient_class = value.recipientClass;
  return out;
}

/** One read of the choices for a page, however many parts of a split ask for them. A read that failed is not kept, so the next one tries again. */
let choicesRead: Promise<{ clauses: Choice[]; recipients: Choice[] }> | null = null;
function readChoices(): Promise<{ clauses: Choice[]; recipients: Choice[] }> {
  choicesRead ??= (async () => {
    const res = await api.banking.gstFacts();
    const data = res?.success ? objectOrNull<{ blocked_clauses?: unknown; recipient_classes?: unknown }>(res.data) : null;
    const clauses = arrayOrEmpty<Choice>(data?.blocked_clauses);
    const recipients = arrayOrEmpty<Choice>(data?.recipient_classes);
    if (!clauses.length || !recipients.length) throw new Error("The choices came back empty.");
    return { clauses, recipients };
  })().catch((e: unknown) => { choicesRead = null; throw e; });
  return choicesRead;
}

export function BankLineGstFacts({ isReceipt, interstate, disabled, value, onChange }: {
  isReceipt: boolean;
  interstate: boolean;
  disabled: boolean;
  value: BankLineGstFactsValue;
  onChange: (next: BankLineGstFactsValue) => void;
}) {
  const [choices, setChoices] = useState<{ clauses: Choice[]; recipients: Choice[] } | "failed" | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const read = await readChoices();
        if (live) setChoices(read);
      } catch {
        if (live) setChoices("failed");
      }
    })();
    return () => { live = false; };
  }, []);

  if (choices === null) return null;
  if (choices === "failed") {
    return <p className="w-full text-3xs text-ps-hint">The section 17(5) and Table 3.2 choices could not be read just now; the line passes without them.</p>;
  }
  if (!isReceipt) {
    return (
      <label className="w-full text-2xs text-ps-label">
        Credit blocked under section 17(5)
        <select value={value.blockedClause ?? ""} disabled={disabled} aria-label="Credit blocked under section 17(5)"
          onChange={(e) => onChange({ ...value, blockedClause: e.target.value || null })}
          className="mt-1 block w-full px-2 py-1.5 text-xs border border-ps-border rounded-lg bg-white text-ps-body">
          <option value="">Not blocked: the credit is claimed</option>
          {choices.clauses.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
        </select>
        {value.blockedClause && (
          <span className="mt-1 block text-3xs text-ps-hint">
            The whole amount is posted to the ledger chosen. The return shows the tax in Table 4(A)(5) and takes it out in 4(B)(1).
          </span>
        )}
      </label>
    );
  }
  if (!interstate) return null;
  return (
    <div className="w-full grid grid-cols-2 gap-2 max-sm:grid-cols-1">
      <label className="text-2xs text-ps-label">
        Place of supply (for Table 3.2)
        <select value={value.placeOfSupply ?? ""} disabled={disabled} aria-label="Place of supply (for Table 3.2)"
          onChange={(e) => onChange({ ...value, placeOfSupply: e.target.value || null })}
          className="mt-1 block w-full px-2 py-1.5 text-xs border border-ps-border rounded-lg bg-white text-ps-body">
          <option value="">Not stated</option>
          {INDIAN_STATES.map((s) => <option key={s.code} value={s.code}>{s.code} {s.name}</option>)}
        </select>
      </label>
      <label className="text-2xs text-ps-label">
        Supplied to (for Table 3.2)
        <select value={value.recipientClass ?? ""} disabled={disabled} aria-label="Supplied to (for Table 3.2)"
          onChange={(e) => onChange({ ...value, recipientClass: e.target.value || null })}
          className="mt-1 block w-full px-2 py-1.5 text-xs border border-ps-border rounded-lg bg-white text-ps-body">
          <option value="">A registered person (not in Table 3.2)</option>
          {choices.recipients.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
        </select>
      </label>
    </div>
  );
}
