"use client";

/**
 * Interest on an overdue customer balance (accounting-22).
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Which invoices are late, from which
 * date, for how many days, at what figure and which are left out are
 * `domain/sales/late_interest.py`'s answers, served by the preview with the
 * day-count convention stated on every one. What lives here is a date box, a
 * table of what the server returned, a terms form that turns typed text into
 * two integers (`lib/sales/lateInterest`), and one button.
 *
 * NOTHING IS POSTED, ISSUED OR EMAILED FROM HERE. "Prepare draft" makes an
 * ordinary DRAFT through the sales engine, one invoice or a debit note against
 * each late invoice as the CA chose (POST-B-209); it changes no ledger until
 * somebody issues it from its own tab, and the CA still has to type the real
 * number. The preview is a worklist, not a bill.
 *
 * A BLANK RATE IS NOT A ZERO RATE. A customer with overdue invoices and no rate
 * is LISTED, with the balance the rate would apply to and no figure — a nil that
 * means "nobody can tell" must not look like a nil that means "none".
 */
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight, FileText, Loader2, RefreshCw } from "lucide-react";
import {
  api,
  type LateInterestDocument,
  type LateInterestDocumentKind,
  type LateInterestDrafts,
  type LateInterestParty,
  type LateInterestPreview,
  type LateInterestTerms,
} from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { dayLabel } from "@/lib/dates/dayLabel";
import { todayIstISO } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { BASIS_CHOICES, ratePercentText, termsPayload, type TermsText } from "@/lib/sales/lateInterest";
import { Button } from "@/components/ui/button";
import { Callout, StatutoryNotes } from "@/components/ui/callout";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { EmptyState } from "@/components/ui/states";
import type { SingleFlight } from "@/lib/async/singleFlight";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

type Msg = { type: "ok" | "err"; text: string } | null;

/** The server's status words, for the eye. A status this build has not heard of
 *  is shown as the server sent it rather than hidden. */
const STATUS_LABEL: Record<string, string> = {
  charge: "Interest due",
  covered: "Already drafted to this date",
  rounds_to_nil: "Under half a paisa",
  waived: "Waived (rate 0)",
  no_terms: "No rate on record",
  interest_invoice: "Interest invoice (not a base)",
  undated: "No date to count from",
  not_overdue: "Not overdue",
};

function statusLabel(s: string): string {
  return STATUS_LABEL[s] ?? s.replace(/_/g, " ");
}

function noteOrInvoice(d: LateInterestDrafts): string {
  return d.drafts[0]?.document === "debit_note" ? "debit note" : "invoice";
}

function errorText(e: unknown): string {
  return e instanceof Error && e.message ? e.message : "Something went wrong. Please try again.";
}

function termsText(t: LateInterestTerms): TermsText {
  return { rate: ratePercentText(t.rate_bps), grace: String(t.grace_days), basis: t.basis };
}

export default function OverdueInterestPanel({
  clientId,
  onOpenInvoice,
}: {
  clientId: string;
  /** Opens a draft on the Sales Invoices tab. Supplied by the page, which owns
   *  the tab state and the address bar. */
  onOpenInvoice?: (invoiceId: string) => void;
}) {
  // India's day, not the browser's.
  const [asOf, setAsOf] = useState(todayIstISO());
  // An "As at" that is not a date reads as blank, and the draft was sent with that blank: the server REFUSES it (422, "as_of_date must be a date
  // (YYYY-MM-DD)", in its own words, not the field's), so no draft was made, but a write went out and the person was told in a sentence about a
  // field name they never saw (found by driving the tab, 4-11-2026; an independent read corrected my first account of it, which had the server
  // reading a blank as today: that holds for a date left out, not for an empty string).
  const dates = useDateProblems();
  const [preview, setPreview] = useState<LateInterestPreview | null>(null);
  // The date the table on screen was worked out for. The box can already hold another one (a newly typed date whose read is still out, or whose read failed), and a draft is
  // computed as at the BOX's date: Prepare is held until the table is the box's.
  const [previewFor, setPreviewFor] = useState<string | null>(null);
  // The LATEST reading asked for: an answer that arrives after a newer date was asked for is dropped, so the table and the date it is for always belong to the same reading (answers arriving
  // out of order left the older date's table on screen, with Prepare held until Refresh).
  const latest = useRef(0);
  const [terms, setTerms] = useState<LateInterestTerms[]>([]);
  const [edits, setEdits] = useState<Record<string, TermsText>>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // One guard over the panel's two writes: saving a customer's terms and preparing a
  // draft interest invoice (which is read against those very terms). `busy` alone takes
  // a render to reach the DOM, and a second click in that gap makes a second draft.
  const { flight } = useSingleFlight();
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [showTerms, setShowTerms] = useState(false);
  const [drafted, setDrafted] = useState<LateInterestDrafts | null>(null);
  const [on, setOn] = useState<LateInterestDocumentKind>("invoice");

  const load = useCallback(async () => {
    // Counted before the blank test, as the ageing page does: an answer still out for the date the box held must not land under a box that now holds nothing.
    const mine = ++latest.current;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(asOf)) { setLoading(false); return; }
    setLoading(true);
    setLoadError(null);
    try {
      const [p, t] = await Promise.all([
        api.lateInterest.preview(clientId, asOf),
        api.lateInterest.terms(clientId),
      ]);
      if (mine !== latest.current) return;
      if (p.success && p.data) {
        setPreview(objectWithLists<LateInterestPreview>(p.data, "parties", "caveats", "gaps"));
        setPreviewFor(asOf);
      } else {
        setLoadError(p.error || "Interest could not be worked out.");
      }
      if (t.success && t.data) {
        const loaded = objectWithLists<{ customers: LateInterestTerms[] }>(t.data, "customers");
        const list = loaded ? loaded.customers : [];
        setTerms(list);
        // A box the CA is typing in must not be overwritten by a refresh.
        setEdits((prev) => {
          const next: Record<string, TermsText> = {};
          for (const row of list) next[row.customer_id] = prev[row.customer_id] ?? termsText(row);
          return next;
        });
      }
    } catch (e) {
      if (mine !== latest.current) return;
      setLoadError(errorText(e));
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [clientId, asOf]);

  useEffect(() => { void load(); }, [load]);
  // The reload that a save or a draft asks for is the CURRENT one. A handler started under one date and finished under another would call the `load` of the render it was started in, read the
  // table for the OLD date and count as the latest request, so the read already out for the date now in the box would be dropped and nothing would be left to bring the table back to it.
  const loadRef = useRef(load);
  loadRef.current = load;

  async function saveTerms(customerId: string) {
    const edit = edits[customerId];
    if (!edit) return;
    const payload = termsPayload(edit);
    if (!payload.ok) { setMsg({ type: "err", text: payload.error }); return; }
    setBusy(`terms:${customerId}`);
    setMsg(null);
    try {
      const r = await api.lateInterest.setTerms({
        client_id: clientId, customer_id: customerId,
        rate_bps: payload.rate_bps, grace_days: payload.grace_days, basis: payload.basis,
      });
      if (!r.success) throw new Error(r.error || "The terms were not saved.");
      setMsg({ type: "ok", text: "Interest terms saved." });
      setEdits((prev) => { const next = { ...prev }; delete next[customerId]; return next; });
      await loadRef.current();
    } catch (e) {
      setMsg({ type: "err", text: errorText(e) });
    } finally {
      setBusy(null);
    }
  }

  // Why Prepare is held: the box holds a date and the table on screen is for another (the read for the new date is out, or failed). A box that holds NO date is not held: pressing Prepare over
  // it answers in its own sentence (a blank or unreadable As at has one, below), which a held button could not.
  const heldReason = preview && /^\d{4}-\d{2}-\d{2}$/.test(asOf) && previewFor !== asOf
    ? `The table below is worked out as at ${dayLabel(previewFor)}. Prepare opens again once it is worked out as at ${dayLabel(asOf)}.`
    : null;

  async function prepare(party: LateInterestParty) {
    if (dates.first) { dates.refuseWith(setMsg, (text) => ({ type: "err" as const, text })); return; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(asOf)) { setMsg({ type: "err", text: "As at: enter the date the interest is worked out to." }); return; }
    if (heldReason) { setMsg({ type: "err", text: heldReason }); return; }
    setBusy(`draft:${party.customer_id}`);
    setMsg(null);
    setDrafted(null);
    try {
      const r = await api.lateInterest.prepareDrafts({
        client_id: clientId, customer_id: party.customer_id, as_of_date: asOf, document: on,
      });
      if (!r.success || !r.data) throw new Error(r.error || "No draft was made.");
      const data = r.data;
      setDrafted({
        ...data,
        drafts: arrayOrEmpty(data.drafts),
        not_drafted: arrayOrEmpty(data.not_drafted),
        failed: arrayOrEmpty(data.failed),
        caveats: arrayOrEmpty(data.caveats),
      });
      await loadRef.current();
    } catch (e) {
      setMsg({ type: "err", text: errorText(e) });
    } finally {
      setBusy(null);
    }
  }

  const parties = preview ? preview.parties : [];
  const gaps = preview ? preview.gaps : [];
  const caveats = preview ? preview.caveats : [];

  const partyList = useList(parties, {
    customer: (p) => p.customer_name,
    balance: (p) => p.overdue_outstanding_paise,
    interest: (p) => p.interest_paise,
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Interest on overdue balances</h2>
          <p className="mt-0.5 max-w-2xl text-xs text-ps-label">
            What each customer owes in interest on invoices still open past their due date,
            as at a date. Nothing is posted or invoiced from this screen.
          </p>
        </div>
        <div className="ml-auto flex items-end gap-2">
          <label className="text-2xs text-ps-label">
            As at
            <DateInput
              id="overdue-as-at"
              value={asOf}
              onChange={(v) => setAsOf(v)}
              onStateChange={dates.watch("asOf", "As at")}
              className="mt-0.5 block rounded-lg border border-ps-border px-2 py-1.5 text-xs"
            />
          </label>
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-ps-border px-2 py-1.5 text-xs text-ps-label hover:bg-ps-bg disabled:opacity-50"
          >
            {loading ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
            Refresh
          </button>
        </div>
      </div>

      {msg && (
        <Callout tone={msg.type === "ok" ? "note" : "problem"}>{msg.text}</Callout>
      )}
      {loadError && <Callout tone="problem">{loadError}</Callout>}
      {/* Why Prepare is held, in words: a title on a disabled button is not seen on a touch screen and is unreliable for assistive technology, and after a failed read the figures below are another date's. */}
      {heldReason && !loading && <Callout tone="note">{heldReason}</Callout>}

      {preview && (
        <Callout tone="note" title="How this is worked out">
          <p>{preview.convention?.statement}</p>
          {preview.statutory_reading && (
            <p className="mt-1.5">
              <span className="font-medium">{preview.statutory_reading.section}</span>{" "}
              <span className="font-mono">{preview.statutory_reading.grade}</span>{" "}
              {preview.statutory_reading.text}
            </p>
          )}
        </Callout>
      )}

      <StatutoryNotes gaps={gaps} caveats={caveats} title="Not worked out" bulleted />

      {drafted && (
        <div className="space-y-2 rounded-lg border border-ps-border p-3">
          <h3 className="text-xs font-semibold text-ps-ink">
            {`${drafted.drafts.length} draft ${noteOrInvoice(drafted)}${drafted.drafts.length === 1 ? "" : "s"} prepared`}
          </h3>
          <ul className="space-y-1 text-xs">
            {drafted.drafts.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2">
                <FileText size={12} className="text-ps-label" aria-hidden />
                <span className="font-mono">{d.number ?? "Draft"}</span>
                <span>
                  {formatPaise(d.interest_paise)} interest
                  {d.invoice_nos.length > 0 && <> on {d.invoice_nos.join(", ")}</>}
                </span>
                {d.document === "debit_note" ? (
                  <Link href={`/clients/${clientId}/sales/debit-notes/${d.id}/edit`} className="font-medium text-brand underline">Review draft</Link>
                ) : onOpenInvoice && (
                  <button
                    type="button"
                    onClick={() => onOpenInvoice(d.id)}
                    className="font-medium text-brand underline"
                  >
                    Review draft
                  </button>
                )}
              </li>
            ))}
          </ul>
          <p className="text-xs text-ps-label">
            These are drafts. They post nothing until you issue them, and each needs its real
            {" "}{noteOrInvoice(drafted)} number first.
          </p>
          {drafted.not_drafted.length > 0 && (
            <Callout tone="attention" title="Not drafted — raise these by hand">
              <ul className="list-disc space-y-1 pl-4">
                {drafted.not_drafted.map((b) => <li key={b.invoice_id}>{b.reason}</li>)}
              </ul>
            </Callout>
          )}
          {drafted.failed.length > 0 && (
            <Callout tone="problem" title="Not drafted">
              <ul className="list-disc space-y-1 pl-4">
                {drafted.failed.map((f, i) => <li key={i}>{f.reason}</li>)}
              </ul>
            </Callout>
          )}
        </div>
      )}

      {parties.length > 0 && (
        <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ps-body">
          <legend className="float-left mr-3 text-ps-label">Prepare the interest on</legend>
          {([["invoice", "one draft invoice"], ["debit_note", "a draft debit note against each late invoice"]] as const).map(([kind, words]) => (
            <label key={kind} className="flex items-center gap-1.5">
              <input type="radio" name="interest-on" checked={on === kind} onChange={() => setOn(kind)} disabled={busy !== null} className="accent-brand-dark" />
              {words}
            </label>
          ))}
        </fieldset>
      )}

      {loading && !preview ? (
        <p className="p-4 text-sm text-ps-hint">Working out interest…</p>
      ) : parties.length === 0 ? (
        // Said only of a table that was worked out, and for the date it was worked out for: a reading that failed is not "nothing overdue", and while the table for a newly typed date is
        // out the empty table on screen is the previous date's.
        preview ? (
          <p className="p-4 text-sm text-ps-hint">
            Nothing is overdue as at {dayLabel(previewFor ?? asOf)}.
          </p>
        ) : null
      ) : (
        <>
          <ListSearch list={partyList} label="Search the customers" className="px-0 pt-0" />
        <div className="overflow-x-auto rounded border border-ps-border">
          <table className="w-full text-sm">
            <thead className="bg-ps-muted text-left text-xs uppercase text-ps-label">
              <tr>
                <th className="px-3 py-2" aria-label="Invoices" />
                <SortTh list={partyList} by="customer" className="px-3 py-2">Customer</SortTh>
                <th className="px-3 py-2">Rate</th>
                <SortTh list={partyList} by="balance" className="px-3 py-2 text-right">Overdue balance</SortTh>
                <SortTh list={partyList} by="interest" className="px-3 py-2 text-right">Interest</SortTh>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {partyList.rows.map((p) => {
                const docs: LateInterestDocument[] = arrayOrEmpty(p.documents);
                const isOpen = !!open[p.customer_id];
                return (
                  <PartyRows
                    key={p.customer_id}
                    party={p}
                    docs={docs}
                    isOpen={isOpen}
                    onToggle={() => setOpen((o) => ({ ...o, [p.customer_id]: !isOpen }))}
                    busy={busy === `draft:${p.customer_id}`}
                    anyBusy={busy !== null}
                    held={heldReason}
                    flight={flight}
                    on={on}
                    onPrepare={() => prepare(p)}
                  />
                );
              })}

              <NoMatchRow list={partyList} span={6} />
            </tbody>
            {preview && (
              <tfoot>
                <tr className="border-t border-ps-border bg-ps-muted text-xs font-medium">
                  <td className="px-3 py-2" />
                  <td className="px-3 py-2">Total</td>
                  <td className="px-3 py-2" />
                  <td className="px-3 py-2 text-right tabular-nums">
                    {formatPaise(preview.totals?.overdue_outstanding_paise)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {formatPaise(preview.totals?.interest_paise)}
                  </td>
                  <td className="px-3 py-2" />
                </tr>
              </tfoot>
            )}
          </table>
        </div>
        </>
      )}

      <div>
        <button
          type="button"
          onClick={() => setShowTerms((v) => !v)}
          className="inline-flex items-center gap-1 text-xs font-medium text-ps-body hover:text-ps-ink"
          aria-expanded={showTerms}
        >
          {showTerms ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          Interest terms for each customer
        </button>
        {showTerms && (
          <div className="mt-2 overflow-x-auto rounded border border-ps-border">
            <table className="w-full text-sm">
              <thead className="bg-ps-muted text-left text-xs uppercase text-ps-label">
                <tr>
                  <th className="px-3 py-2">Customer</th>
                  <th className="px-3 py-2">Rate a year (%)</th>
                  <th className="px-3 py-2">Grace (days)</th>
                  <th className="px-3 py-2">Count</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {terms.length === 0 && (
                  <tr><td colSpan={5}>
                    <EmptyState
                      className="py-8"
                      title="No customers yet"
                      description="Interest is worked out per customer, from the rate and grace period recorded for each. Add this client's customers first, then set their terms here."
                      action={
                        <EmptyStateActions>
                          {/* The Customers tab of this same screen: ?tab= is the one deep-link convention
                              (decision D10: no new route under /clients/[id]), and a customer is added by
                              whoever may write the client's records. */}
                          <EmptyStateAction requires={["accounting", "write"]} label="Add Customers"
                            href={`/clients/${clientId}/sales?tab=customers`} />
                        </EmptyStateActions>
                      }
                    />
                  </td></tr>
                )}
                {terms.map((t) => {
                  const edit = edits[t.customer_id] ?? termsText(t);
                  const set = (patch: Partial<TermsText>) =>
                    setEdits((prev) => ({ ...prev, [t.customer_id]: { ...edit, ...patch } }));
                  return (
                    <tr key={t.customer_id} className="border-t border-ps-border">
                      <td className="px-3 py-2">{t.customer_name ?? "—"}</td>
                      <td className="px-3 py-2">
                        <input
                          inputMode="decimal"
                          value={edit.rate}
                          onChange={(e) => set({ rate: e.target.value })}
                          placeholder="none"
                          aria-label={`Annual interest rate for ${t.customer_name ?? "customer"}`}
                          className="w-20 rounded border border-ps-border px-2 py-1 text-xs"
                        />
                      </td>
                      <td className="px-3 py-2">
                        <input
                          inputMode="numeric"
                          value={edit.grace}
                          onChange={(e) => set({ grace: e.target.value })}
                          aria-label={`Grace days for ${t.customer_name ?? "customer"}`}
                          className="w-16 rounded border border-ps-border px-2 py-1 text-xs"
                        />
                      </td>
                      <td className="px-3 py-2">
                        <select
                          value={edit.basis}
                          onChange={(e) => set({ basis: e.target.value })}
                          aria-label={`Count interest from, for ${t.customer_name ?? "customer"}`}
                          className="rounded border border-ps-border px-2 py-1 text-xs"
                        >
                          {BASIS_CHOICES.map((b) => <option key={b.value} value={b.value}>{b.label}</option>)}
                        </select>
                      </td>
                      <td className="px-3 py-2 text-right">
                        <Button
                          variant="plain" size="none" spinner={false} flight={flight}
                          type="button"
                          onClick={() => saveTerms(t.customer_id)}
                          disabled={busy !== null}
                          className="rounded-lg border border-ps-border px-2 py-1 text-2xs hover:bg-ps-bg disabled:opacity-50"
                        >
                          {busy === `terms:${t.customer_id}` ? "Saving…" : "Save"}
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="border-t border-ps-border p-2 text-2xs text-ps-hint">
              Leave the rate empty if no interest is agreed. Type 0 to record that interest is
              waived for this customer — the two are different.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

function PartyRows({
  party, docs, isOpen, onToggle, busy, anyBusy, held, on, onPrepare, flight,
}: {
  party: LateInterestParty;
  docs: LateInterestDocument[];
  isOpen: boolean;
  onToggle: () => void;
  busy: boolean;
  anyBusy: boolean;
  /** Why Prepare is held, or null: the table on screen is not the one for the date in the box. */
  held: string | null;
  /** Handed back to the Button, which holds the promise it returns: a second click
   *  while the draft is being made is ignored, not queued. */
  on: LateInterestDocumentKind;
  onPrepare: () => unknown;
  /** The panel's shared guard, so Save terms and Prepare cannot run together. */
  flight: SingleFlight;
}) {
  const hasInterest = party.interest_paise > 0;
  return (
    <>
      <tr className="border-t border-ps-border">
        <td className="px-3 py-2">
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={isOpen}
            aria-label={`${isOpen ? "Hide" : "Show"} the overdue invoices of ${party.customer_name ?? "this customer"}`}
            className="text-ps-label hover:text-ps-ink"
          >
            {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </button>
        </td>
        <td className="px-3 py-2">{party.customer_name ?? "—"}</td>
        <td className="px-3 py-2 text-xs">
          {party.terms_set && party.terms
            ? `${ratePercentText(party.terms.rate_bps)}% a year${party.terms.grace_days ? `, ${party.terms.grace_days} days grace` : ""}`
            : <span className="text-state-attention">No rate on record</span>}
        </td>
        <td className="px-3 py-2 text-right tabular-nums">{formatPaise(party.overdue_outstanding_paise)}</td>
        <td className="px-3 py-2 text-right tabular-nums">
          {party.terms_set ? formatPaise(party.interest_paise) : "—"}
        </td>
        <td className="px-3 py-2 text-right">
          <Button
            variant="plain" size="none" spinner={false} flight={flight}
            type="button"
            onClick={() => onPrepare()}
            disabled={!hasInterest || anyBusy || held !== null}
            title={held ?? (hasInterest
              ? `Make ${on === "invoice" ? "a draft sales invoice" : "draft debit notes"} for this interest. Nothing is posted until issued.`
              : "There is no interest to draft as at this date.")}
            className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-ps-border px-2 py-1 text-2xs hover:bg-ps-bg disabled:opacity-50"
          >
            {busy ? <Loader2 size={12} className="animate-spin" /> : <FileText size={12} />}
            {on === "invoice" ? "Prepare draft invoice" : "Prepare draft debit notes"}
          </Button>
        </td>
      </tr>
      {isOpen && (
        <tr className="bg-ps-bg/40">
          <td />
          <td colSpan={5} className="px-3 py-2">
            <div className="ps-table-scroll">
              <table className="w-full text-xs">
                <thead className="text-left text-2xs uppercase text-ps-label">
                  <tr className="bg-ps-bg">
                    <th className="py-1 pr-3">Invoice</th>
                    <th className="py-1 pr-3">Due</th>
                    <th className="py-1 pr-3 text-right">Open balance</th>
                    <th className="py-1 pr-3 text-right">Days late</th>
                    <th className="py-1 pr-3 text-right">Days charged</th>
                    <th className="py-1 pr-3 text-right">Interest</th>
                    <th className="py-1">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {docs.map((d) => (
                    <tr key={d.invoice_id} className="border-t border-ps-border align-top">
                      <td className="py-1 pr-3 font-mono">{d.invoice_no ?? "—"}</td>
                      <td className="py-1 pr-3">{dayLabel(d.due_date ?? d.invoice_date)}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{formatPaise(d.outstanding_paise)}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{d.days_late}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{d.days_charged}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{formatPaise(d.interest_paise)}</td>
                      <td className="py-1">
                        {statusLabel(d.status)}
                        {d.period_from && d.period_to && d.status === "charge" && (
                          <span className="block text-ps-hint">
                            after {dayLabel(d.period_from)} to {dayLabel(d.period_to)}
                          </span>
                        )}
                        {d.already_charged_through && (
                          <span className="block text-ps-hint">
                            drafted through {dayLabel(d.already_charged_through)}
                          </span>
                        )}
                        {d.start_note && <span className="block text-ps-hint">{d.start_note}</span>}
                        {d.note && <span className="block text-ps-hint">{d.note}</span>}
                        {d.balance_note && (
                          <span className="block text-ps-hint" data-testid={`balance-note-${d.invoice_id}`}>
                            {d.balance_note}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
