"use client";
// "Find the invoice/bill" — the searchable candidate picker (B.1.6)
//
// Moved verbatim out of app/clients/[id]/bank/page.tsx on 2026-09-03, when
// the bank module was rebuilt around ENTRIES (docs/architecture/09-bank-entries.md).
// The 4,964-line page was the reason small changes went unreviewed; each tab
// is its own file now. Behaviour here is unchanged by the move.

import { useEffect, useState, useCallback } from "react";
import { api } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { fmt, rsToP, QueueTxn } from "@/components/banking/shared";
import { formatDate } from "@/lib/dates/format";

// ── "Find other matches" (B.1.6) ───────────────────────────────────────────
// "Suggest matches" ranks the best five WITHIN an amount band, which is right
// most of the time and useless the rest: a part-payment, an unusual shortfall,
// or a document from four months back is simply not in the band, and until now
// a CA who KNEW the invoice number had no way to type it in.
//
// Every filter here is a query parameter. The browser does no filtering,
// ranking or matching of its own — it renders what the API returned and sends
// the chosen row to the existing /match endpoint.

export interface CandidateResult {
  matched_entity_type: string; matched_entity_id: string; label: string;
  amount_paise: number; entity_date: string | null;
  party_name: string | null; party_id: string | null;
  outstanding_paise: number | null;
  // candidate − bank. Positive = the bank line is SHORT of the document (the
  // TDS shape); negative = the bank line is LARGER, which the band used to hide.
  difference_paise: number;
  tds_rate_bps: number | null;
  is_exact: boolean;
  summary: string;
  /** Set for money already in the books (a receipt, a payment, a journal): the line is tied to this entry, never linked and posted. */
  journal_entry_id?: string | null;
}
interface CandidateSearchPayload {
  transaction_id: string; amount_paise: number; direction: "credit" | "debit";
  allowed_types: string[]; results: CandidateResult[];
  total: number; limit: number; offset: number; truncated: boolean;
}

const CANDIDATE_TYPE_LABELS: Record<string, string> = {
  sales_invoice: "Sales invoices", purchase_bill: "Purchase bills",
  receipt: "Receipts", purchase_payment: "Payments", journal_entry: "Journal entries",
};

interface CandidateFilters {
  q: string; dateFrom: string; dateTo: string;
  minRs: string; maxRs: string; entityType: string;
}
const NO_CANDIDATE_FILTERS: CandidateFilters = {
  q: "", dateFrom: "", dateTo: "", minRs: "", maxRs: "", entityType: "",
};
const PER_PAGE = 25;

/** One entry already in the books that this line could be tied to (POST-A-660), as the server lists it. */
interface TieCandidate {
  journal_entry_id: string; entry_date: string; reference_no: string | null; narration: string | null; source_type: string | null;
}

export function FindMatchModal({ txn, onClose, onPicked, onSettle, onTie }: {
  txn: QueueTxn;
  onClose: () => void;
  onPicked: (r: CandidateResult) => Promise<void>;
  onSettle: (r: CandidateResult) => void;
  /** Tie the line to an entry already in the books; the parent says whether it worked. */
  onTie: (journalEntryId: string) => Promise<void>;
}) {
  const isCredit = txn.credit_paise > 0;
  const txnAmount = isCredit ? txn.credit_paise : txn.debit_paise;

  const [q, setQ] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [minRs, setMinRs] = useState("");
  const [maxRs, setMaxRs] = useState("");
  const [entityType, setEntityType] = useState("");
  const [page, setPage] = useState(0);
  const [data, setData] = useState<CandidateSearchPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState<string | null>(null);
  // POST-A-660: the entries already in the books that this line could be. Null until the server has answered; an empty list
  // is an answer (nothing in the books is this money) and draws nothing.
  const [inTheBooks, setInTheBooks] = useState<TieCandidate[] | null>(null);
  useEffect(() => {
    let gone = false;
    (async () => {
      try {
        const res = (await api.banking.tieCandidates(txn.id)) as { success?: boolean; data?: { entries?: TieCandidate[] } };
        if (!gone) setInTheBooks(res?.success && Array.isArray(res.data?.entries) ? res.data!.entries! : []);
      } catch {
        if (!gone) setInTheBooks([]);
      }
    })();
    return () => { gone = true; };
  }, [txn.id]);

  async function tieTo(entryId: string) {
    setPicking(entryId);
    try { await onTie(entryId); }
    finally { setPicking(null); }
  }

  // The filters are passed to run() rather than closed over, so run() changes
  // identity only when the transaction does — which is what lets the first-open
  // effect below fire once instead of on every keystroke.
  const run = useCallback(async (offset: number, f: CandidateFilters) => {
    setLoading(true); setError(null);
    const params: Record<string, string> = { limit: String(PER_PAGE), offset: String(offset) };
    if (f.q.trim()) params.q = f.q.trim();
    if (f.dateFrom) params.date_from = f.dateFrom;
    if (f.dateTo) params.date_to = f.dateTo;
    // A bound that is not an amount is dropped rather than sent as zero: a
    // min of 0 is a real filter that hides nothing, so coercing "1,25,000"
    // (parseFloat reads it as 1) or a typo into 0 quietly widened the search
    // instead of narrowing it, and the CA saw candidates they had excluded.
    const minP = rsToP(f.minRs);
    const maxP = rsToP(f.maxRs);
    if (f.minRs !== "" && minP !== null) params.min_amount_paise = String(minP);
    if (f.maxRs !== "" && maxP !== null) params.max_amount_paise = String(maxP);
    if (f.entityType) params.entity_type = f.entityType;
    try {
      const res = (await api.banking.candidateSearch(txn.id, params)) as
        { success: boolean; data: CandidateSearchPayload; error?: string | null };
      if (!res.success) throw new Error(res.error ?? "Couldn't search for matches.");
      setData(res.data);
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : "Couldn't search for matches.");
    } finally {
      setLoading(false);
    }
  }, [txn.id]);

  // First open shows everything in reach, so the modal is useful before a single
  // character is typed. Re-running is explicit after that — a query per keystroke
  // over a client's whole document history is a lot of load for little gain.
  useEffect(() => { setPage(0); run(0, NO_CANDIDATE_FILTERS); }, [run]);

  const filters: CandidateFilters = { q, dateFrom, dateTo, minRs, maxRs, entityType };

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setPage(0);
    run(0, filters);
  }
  function goTo(next: number) {
    setPage(next);
    run(next * PER_PAGE, filters);
  }

  async function pick(r: CandidateResult) {
    setPicking(r.matched_entity_id);
    try { await onPicked(r); }
    finally { setPicking(null); }
  }

  const shown = data?.results ?? [];
  const total = data?.total ?? 0;
  const lastPage = Math.max(0, Math.ceil(total / PER_PAGE) - 1);

  return (
    <Modal
      title="Find other matches"
      note={<span className="block truncate">{txn.description} · {formatDate(txn.transaction_date)} · {fmt(txnAmount)} {isCredit ? "credit" : "debit"}</span>}
      // A match being made ignores Escape, a click outside and the X (the shared dialog's rule since POST-A-130).
      onClose={() => { if (picking === null) onClose(); }}
      maxWidthClass="max-w-2xl"
      footer={
        <>
    <p className="mr-auto text-3xs text-ps-hint">
      {total === 0 ? "No documents" :
        `${page * PER_PAGE + 1}–${Math.min((page + 1) * PER_PAGE, total)} of ${total}`}
    </p>
    <div className="flex gap-2">
      <button onClick={() => goTo(page - 1)} disabled={page === 0 || loading}
        className="text-2xs px-2 py-1 border border-ps-border rounded text-ps-label disabled:opacity-40">
        Previous
      </button>
      <button onClick={() => goTo(page + 1)} disabled={page >= lastPage || loading}
        className="text-2xs px-2 py-1 border border-ps-border rounded text-ps-label disabled:opacity-40">
        Next
      </button>
    </div>
        </>
      }
    >
    <form onSubmit={submit} className="space-y-2 border-b border-ps-border pb-3">
      <div className="flex gap-2">
        <input
          value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Invoice number, party name…"
          aria-label="Search documents"
          className="flex-1 px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand" />
        <button type="submit" disabled={loading}
          className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50">
          {loading ? "Searching…" : "Search"}
        </button>
      </div>
      <div className="flex flex-wrap gap-2">
        <select value={entityType} onChange={(e) => setEntityType(e.target.value)}
          aria-label="Document type"
          className="px-2 py-1 text-2xs border border-ps-border rounded text-ps-label">
          {/* Only what money moving THIS way can settle. The backend applies
              the same rule and refuses anything else outright, so this list
              narrows the request rather than deciding it. */}
          <option value="">All types</option>
          {(data?.allowed_types ?? []).map((t) => (
            <option key={t} value={t}>{CANDIDATE_TYPE_LABELS[t] ?? t}</option>
          ))}
        </select>
        <label className="flex items-center gap-1 text-3xs text-ps-hint">
          From
          <DateInput value={dateFrom} onChange={setDateFrom}
            aria-label="Dated from"
            className="px-1.5 py-1 text-2xs border border-ps-border rounded text-ps-label" />
        </label>
        <label className="flex items-center gap-1 text-3xs text-ps-hint">
          To
          <DateInput value={dateTo} onChange={setDateTo} anchor={dateFrom || null} notBefore={dateFrom || null}
            aria-label="Dated to"
            className="px-1.5 py-1 text-2xs border border-ps-border rounded text-ps-label" />
        </label>
        <label className="flex items-center gap-1 text-3xs text-ps-hint">
          ₹ min
          <input type="number" step="0.01" min="0" value={minRs} onChange={(e) => setMinRs(e.target.value)}
            aria-label="Minimum amount in rupees"
            className="w-24 px-1.5 py-1 text-2xs border border-ps-border rounded text-ps-label" />
        </label>
        <label className="flex items-center gap-1 text-3xs text-ps-hint">
          ₹ max
          <input type="number" step="0.01" min="0" value={maxRs} onChange={(e) => setMaxRs(e.target.value)}
            aria-label="Maximum amount in rupees"
            className="w-24 px-1.5 py-1 text-2xs border border-ps-border rounded text-ps-label" />
        </label>
      </div>
    </form>

    {inTheBooks && inTheBooks.length > 0 && (
      <div className="space-y-1.5 border-b border-ps-border pb-3">
        <p className="text-2xs font-semibold text-ps-body">Already in the books</p>
        <p className="text-3xs text-ps-hint">
          These entries moved this bank account by exactly this amount, from their own screen (a receipt, a payment, a salary, a
          journal). Tying the line to one posts nothing: it says the line is that money. Undo unties it.
        </p>
        {inTheBooks.map((e) => (
          <div key={e.journal_entry_id}
            className="flex items-center justify-between gap-3 border border-ps-border rounded px-2.5 py-1.5">
            <div className="min-w-0">
              <p className="text-2xs text-ps-body truncate">{e.narration || e.reference_no || "Journal entry"}</p>
              <p className="text-3xs text-ps-hint">{formatDate(e.entry_date)}{e.reference_no ? ` · ${e.reference_no}` : ""}</p>
            </div>
            <button onClick={() => tieTo(e.journal_entry_id)} disabled={picking !== null}
              className="shrink-0 text-3xs px-2 py-0.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50">
              {picking === e.journal_entry_id ? "Tying…" : "Tie"}
            </button>
          </div>
        ))}
      </div>
    )}

    <div className="space-y-1.5">
      {error && <p className="text-xs text-state-problem">{error}</p>}
      {!error && !loading && shown.length === 0 && (
        <p className="text-xs text-ps-hint">
          Nothing here matches. Widen the dates or clear a filter — this search already
          looks past the amount, so a document of any size is reachable.
        </p>
      )}
      {data?.truncated && (
        <p className="text-3xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-2 py-1">
          There were more documents than this search reads at once. Narrow the dates or
          the amount to be sure you are seeing everything.
        </p>
      )}
      {shown.map((r) => (
        <div key={`${r.matched_entity_type}:${r.matched_entity_id}`}
          className="flex items-center justify-between gap-3 border border-ps-border rounded px-2.5 py-1.5">
          <div className="min-w-0">
            <p className="text-2xs text-ps-body truncate">{r.label}</p>
            <p className="text-3xs text-ps-hint">
              {formatDate(r.entity_date)} · {fmt(r.amount_paise)}
              {r.outstanding_paise !== null && r.outstanding_paise !== r.amount_paise
                ? ` · ${fmt(r.outstanding_paise)} open` : ""}
              {" · "}{r.summary}
            </p>
          </div>
          <div className="shrink-0">
            {/* Same rule as the suggestion list: a SHORT match settles only
                what arrived and leaves the document partly open, which is
                wrong when the shortfall is withheld TDS. Route it to the
                settlement modal rather than let one click under-settle. */}
            {r.journal_entry_id ? (r.is_exact ? (
              <button onClick={() => tieTo(r.journal_entry_id!)} disabled={picking !== null}
                title="Already in the books: tying posts nothing"
                className="text-3xs px-2 py-0.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50">
                {picking === r.journal_entry_id ? "Tying…" : "Tie"}
              </button>
            ) : (
              <span className="text-3xs text-ps-hint">In the books at another amount</span>
            )) : r.difference_paise > 0 ? (
              <button onClick={() => onSettle(r)}
                className="text-3xs px-2 py-0.5 bg-state-attention text-white rounded hover:bg-state-attention/90"
                title={`Bank line is ${fmt(r.difference_paise)} short of this document`}>
                {r.tds_rate_bps ? "Settle with TDS" : "Settle difference"}
              </button>
            ) : (
              <button onClick={() => pick(r)} disabled={picking !== null}
                className="text-3xs px-2 py-0.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50">
                {picking === r.matched_entity_id ? "Matching…" : "Match"}
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
    </Modal>
  );
}

// Label only — the split itself is computed server-side (CLAUDE.md: no business
// logic in the frontend). 0% is a real, deliberate answer; the absence of a
// rate is a different one, and posts the gross as one line.
//
// Deliberately neutral about direction and about banking: the same list now
// offers input credit on a payment (CGST Act s.16) and output tax on a receipt
// (s.9), so a label that said "standard for banking services" would be wrong
// half the time. Short, because this is a column now, not a drawer.
