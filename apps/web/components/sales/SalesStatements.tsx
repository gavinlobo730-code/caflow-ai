"use client";

/**
 * The client Sales screen's Statements tab (Phase 4.1), in a file of its own and loaded when the tab is opened (POST-A-133). Moved
 * unchanged from `app/clients/[id]/sales/page.tsx`.
 */
import { useState, useEffect, useCallback } from "react";
import { Send, Download } from "lucide-react";
import { getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { StatementDeliveryLog } from "@/components/sales/StatementDeliveryLog";
import { API, apiCall, apiGet, getAuthToken, outstandingOf, type SalesInvoice, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { partyCreditsApi, type PartyCreditDetail } from "@/lib/api/partyCredits";
import { DrCr, sideOf } from "@/components/ui/drcr";
import { formatPaiseBare } from "@/lib/money/format";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { typedDateText } from "@/lib/dates/typedDate";
import { formatDate } from "@/lib/dates/format";
import { failureSentence, fetchBounded, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import { fyRange } from "@/components/sales/salesShared";

// ── Customer Statements (Phase 4.1) — read-only account statement ────────────

interface StmtTxn {
  date: string; type: string; reference: string | null; particulars: string;
  debit_paise: number; credit_paise: number; running_balance_paise: number;
}
interface StmtData {
  customer: { id: string; name: string; email: string | null; gstin: string | null };
  period: { start_date: string; end_date: string };
  opening_balance_paise: number; closing_balance_paise: number;
  transactions: StmtTxn[];
  totals: { invoiced_paise: number; received_paise: number; credited_paise: number; transaction_count: number };
}

// Magnitude only — the caller prints the ₹ and, where there is one, the side.
const stmtRupees = (p: number) => formatPaiseBare(Math.abs(p));
// `p >= 0 ? "Dr" : "Cr"` printed "₹0.00 Dr" for a customer who had settled
// every invoice — a positive claim that they stand as a debtor, on a document
// that gets emailed to them. `DrCr` answers no side at nil.
const stmtBal = (p: number) => <DrCr paise={p} />;
const stmtAmt = (p: number) => (p ? `₹${stmtRupees(p)}` : "—");

export default function Statements({ clientId }: { clientId: string }) {
  // The start/end dates below are this tab's filter and the user edits them
  // freely; the financial year only seeds them. So it seeds from the year we
  // are actually in rather than one carried in from elsewhere on the screen.
  const def = fyRange(getCurrentFinancialYear());
  const [customers, setCustomers] = useState<{ id: string; name: string; email: string | null }[]>([]);
  const [customerId, setCustomerId] = useState("");
  const [start, setStart] = useState(def.start);
  const [end, setEnd] = useState(def.end);
  // A statement window that is not two dates reads as blank, and a blank bound reached the Email's Send (a write, and an outward mail) as
  // start_date/end_date "": the server refuses it in words about a field the person never saw. Generate now says the field's own sentence
  // instead (found by an independent read of the seventh drive slice, 5-11-2026). A value the address bar seeded (?from=2026-02-31) is
  // judged by the same reader the box uses, because a box shows such a value as blank and reports no problem. The Email and the PDF do
  // not read these boxes at all: they act on the statement SHOWN (see `shown`).
  const dates = useDateProblems();
  function windowProblem(): string | null {
    if (dates.first) return dates.first;
    if (!typedDateText(start) || !typedDateText(end)) return "Statement period: enter both dates.";
    if (end < start) return "Statement period: the end date is before the start date.";
    return null;
  }
  // WHAT IS SENT IS WHAT IS ON THE SCREEN. The Email and the PDF read the customer picker and the two boxes as they are NOW, so after
  // Generate for one customer, choosing another and pressing Email mailed THAT customer's statement to the first one's address (the modal
  // pre-fills the address from the statement shown), and editing a date did the same for another period. They send the shown statement's
  // customer and period instead.
  function shown(): { customer_id: string; start_date: string; end_date: string } | null {
    return stmt ? { customer_id: stmt.customer.id, start_date: stmt.period.start_date, end_date: stmt.period.end_date } : null;
  }
  const [stmt, setStmt] = useState<StmtData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [emailModal, setEmailModal] = useState(false);
  const [emailTo, setEmailTo] = useState("");
  const [emailing, setEmailing] = useState(false);
  // Bumped after a send (successful or not) so the delivery log below re-reads what the send path just wrote.
  const [deliveryRefresh, setDeliveryRefresh] = useState(0);
  const [emailMsg, setEmailMsg] = useState<string | null>(null);

  // task #102 — party credit (e.g. from a bank overpayment) sitting against this customer.
  const [credit, setCredit] = useState<PartyCreditDetail | null>(null);
  const [applyModal, setApplyModal] = useState(false);
  const [applyInvoices, setApplyInvoices] = useState<SalesInvoice[]>([]);
  const [applyInvoiceId, setApplyInvoiceId] = useState("");
  const [applyAmount, setApplyAmount] = useState("");
  const [applying, setApplying] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  // Download had no loading state at all, so the button was never disabled and
  // a second click fetched the PDF again.
  const [downloading, setDownloading] = useState(false);
  const actionInFlight = applying || downloading || emailing || loading;
  const [applyError, setApplyError] = useState<string | null>(null);

  const loadCredit = useCallback(async (custId: string) => {
    if (!custId) { setCredit(null); return; }
    try {
      const res = await partyCreditsApi.get("customer", custId, clientId);
      setCredit(res.success ? res.data : null);
    } catch { setCredit(null); }
  }, [clientId]);

  async function openApplyModal() {
    if (!customerId) return;
    setApplyError(null); setApplyInvoiceId(""); setApplyAmount("");
    setApplyModal(true);
    const token = await getAuthToken();
    const res = await apiGet(`/api/sales-invoices/?client_id=${clientId}&customer_id=${customerId}`, token);
    if (res.success) {
      const open = ((res.data as SalesInvoice[]) ?? []).filter(
        (i) => !["draft", "cancelled", "paid"].includes(i.status) && outstandingOf(i) > 0
      );
      setApplyInvoices(open);
    }
  }

  async function applyCredit() {
    if (!customerId || !applyInvoiceId) return;
    const amountPaise = paiseFromRupeeInput(applyAmount || "0");
    if (amountPaise === null) {
      setApplyError("Enter the amount in rupees, e.g. 12500 or 12500.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (amountPaise <= 0) { setApplyError("Enter an amount to apply."); return; }
    setApplying(true); setApplyError(null);
    try {
      const res = await partyCreditsApi.apply({
        client_id: clientId, party_type: "customer", party_id: customerId,
        amount_paise: amountPaise, applied_to_type: "sales_invoice", applied_to_id: applyInvoiceId,
      });
      if (res.success) {
        setApplyModal(false);
        await loadCredit(customerId);
        if (stmt) await generate();
      } else setApplyError(res.error ?? "Could not apply the credit.");
    } catch (e) { setApplyError(e instanceof Error ? e.message : "Could not apply the credit."); }
    finally { setApplying(false); }
  }

  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    if (p.get("cust")) setCustomerId(p.get("cust") as string);
    if (p.get("from")) setStart(p.get("from") as string);
    if (p.get("to")) setEnd(p.get("to") as string);
  }, []);

  function syncUrl(cust: string, f: string, t: string) {
    const p = new URLSearchParams(window.location.search);
    if (cust) p.set("cust", cust); else p.delete("cust");
    p.set("from", f); p.set("to", t);
    window.history.replaceState(null, "", `?${p.toString()}`);
  }

  const loadCustomers = useCallback(async () => {
    try {
      const token = await getAuthToken();
      const res = await apiGet(`/api/customers/?client_id=${clientId}`, token);
      if (res.success) setCustomers((res.data as { id: string; name: string; email: string | null }[]) ?? []);
      else setError(res.error ?? "Could not load customers.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load customers."); }
  }, [clientId]);
  useEffect(() => { loadCustomers(); }, [loadCustomers]);

  async function generate() {
    if (!customerId) { setError("Select a customer first."); return; }
    const problem = windowProblem();
    if (problem) { setError(problem); return; }
    setLoading(true); setError(null); setStmt(null);
    try {
      const token = await getAuthToken();
      const res = await apiGet(`/api/customer-statements?client_id=${clientId}&customer_id=${customerId}&start_date=${start}&end_date=${end}`, token);
      if (res.success) { setStmt(objectWithLists<StmtData>(res.data, "transactions")); syncUrl(customerId, start, end); await loadCredit(customerId); }
      else setError(res.error ?? "Could not generate the statement.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not generate the statement."); }
    finally { setLoading(false); }
  }

  async function downloadPdf() {
    setDownloading(true);
    try {
    const on = shown();
    if (!on) return;
    const token = await getAuthToken();
    const res = await fetchBounded(`${API}/api/customer-statements/pdf?client_id=${clientId}&customer_id=${on.customer_id}&start_date=${on.start_date}&end_date=${on.end_date}`,
      // a statement over a whole period, drawn as a PDF: an export, so the long bound (POST-A-470)
      { headers: { Authorization: `Bearer ${token}` } }, "read", LONG_REQUEST_BOUND_MS);
    if (!res.ok) { setError("PDF download failed."); return; }
    const blob = await res.blob();
    window.open(URL.createObjectURL(blob), "_blank");
  } catch (e) {
    // The hold below was released already, but a download that threw (a dropped connection) ended in silence and read as a button that did nothing.
    setError(failureSentence(e, "PDF download failed.", "read"));
  } finally { setDownloading(false); }
  }

  function openEmail() {
    setEmailTo(stmt?.customer?.email ?? "");
    setEmailMsg(null); setEmailModal(true);
  }
  async function sendEmail() {
    const on = shown();
    if (!on) return;
    setEmailing(true); setEmailMsg(null);
    try {
      const token = await getAuthToken();
      const res = await apiCall("/api/customer-statements/email", "POST",
        { client_id: clientId, customer_id: on.customer_id, start_date: on.start_date, end_date: on.end_date, to_email: emailTo || undefined }, token, { timeoutMs: HELD_DIALOG_MS });
      if (res.success) { setEmailModal(false); setEmailMsg(null); setDeliveryRefresh((k) => k + 1); }
      else { setEmailMsg(res.error ?? "Email failed."); setDeliveryRefresh((k) => k + 1); }
    } catch (e) { setEmailMsg(e instanceof Error ? e.message : "Email failed."); }
    finally { setEmailing(false); }
  }

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-ps-label mb-1">Customer</label>
            <CustomerLookup
              customers={customers}
              value={customerId}
              onChange={(id) => { setCustomerId(id); setStmt(null); }}
              clearable
              ariaLabel="Customer"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">From</label>
            <DateInput aria-label="Statement from" id="statement-from" value={start} onChange={(v) => setStart(v)} onStateChange={dates.watch("start", "Statement from")}
              className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">To</label>
            <DateInput aria-label="Statement to" id="statement-to" anchor={start || null} notBefore={start || null} value={end} onChange={(v) => setEnd(v)} onStateChange={dates.watch("end", "Statement to")}
              className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={generate} disabled={actionInFlight || !customerId}
            className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
            {loading ? "Generating…" : "Generate"}
          </button>
          {stmt && (
            <>
              <button disabled={actionInFlight} onClick={downloadPdf} className="text-xs px-3 py-2 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label flex items-center gap-1.5"><Download size={13} /> Download PDF</button>
              <button onClick={openEmail} className="text-xs px-3 py-2 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label flex items-center gap-1.5"><Send size={13} /> Email</button>
            </>
          )}
        </div>
        {error && <Callout tone="problem">{error}</Callout>}
      </div>

      {stmt && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-4 py-3 border-b border-ps-border flex items-center justify-between">
            <div>
              <p className="text-sm font-semibold text-ps-ink">{stmt.customer.name}</p>
              <p className="text-3xs text-ps-hint">{formatDate(stmt.period.start_date)} → {formatDate(stmt.period.end_date)}{stmt.customer.gstin ? ` · GSTIN ${stmt.customer.gstin}` : ""}</p>
            </div>
            <div className="text-right space-y-1">
              <div>
                <p className="text-3xs text-ps-hint">Closing Outstanding</p>
                <p className={`text-sm font-mono font-semibold ${
                  sideOf(stmt.closing_balance_paise) === "debit" ? "text-ps-ink"
                  : sideOf(stmt.closing_balance_paise) === "credit" ? "text-state-attention"
                  : "text-ps-body"}`}>{stmtBal(stmt.closing_balance_paise)}</p>
              </div>
              {!!credit && credit.balance_paise > 0 && (
                <div className="flex items-center justify-end gap-1.5">
                  <span className="text-3xs px-1.5 py-0.5 rounded-full bg-state-ready-surface text-state-ready font-mono">
                    Credit: ₹{stmtRupees(credit.balance_paise)}
                  </span>
                  <button onClick={openApplyModal} className="text-3xs text-link hover:text-link-hover underline">Apply</button>
                </div>
              )}
            </div>
          </div>
          <table className="w-full text-xs">
            <thead className="bg-ps-bg text-ps-label"><tr>
              <th className="px-3 py-2 text-left font-medium">Date</th>
              <th className="px-3 py-2 text-left font-medium">Particulars</th>
              <th className="px-3 py-2 text-left font-medium">Ref</th>
              <th className="px-3 py-2 text-right font-medium">Debit</th>
              <th className="px-3 py-2 text-right font-medium">Credit</th>
              <th className="px-3 py-2 text-right font-medium">Balance</th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              <tr className="bg-ps-bg font-medium text-ps-label">
                <td className="px-3 py-2" colSpan={3}>Opening Balance</td>
                <td className="px-3 py-2 text-right">—</td><td className="px-3 py-2 text-right">—</td>
                <td className="px-3 py-2 text-right font-mono">{stmtBal(stmt.opening_balance_paise)}</td>
              </tr>
              {stmt.transactions.map((t, i) => (
                <tr key={i} className="hover:bg-ps-bg">
                  <td className="px-3 py-2 whitespace-nowrap text-ps-label">{formatDate(t.date)}</td>
                  <td className="px-3 py-2 text-ps-body">{t.particulars}</td>
                  <td className="px-3 py-2 font-mono text-ps-hint">{t.reference ?? "—"}</td>
                  <td className="px-3 py-2 text-right font-mono text-ps-body">{stmtAmt(t.debit_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono text-ps-body">{stmtAmt(t.credit_paise)}</td>
                  <td className="px-3 py-2 text-right font-mono">{stmtBal(t.running_balance_paise)}</td>
                </tr>
              ))}
              <tr className="bg-ps-bg font-semibold text-ps-ink border-t border-ps-border">
                <td className="px-3 py-2" colSpan={3}>Closing Outstanding</td>
                <td className="px-3 py-2 text-right">—</td><td className="px-3 py-2 text-right">—</td>
                <td className="px-3 py-2 text-right font-mono">{stmtBal(stmt.closing_balance_paise)}</td>
              </tr>
            </tbody>
          </table>
          {stmt.transactions.length === 0 && (
            <p className="px-4 py-4 text-center text-xs text-ps-hint">No transactions in this period.</p>
          )}
        </div>
      )}

      {customerId && <StatementDeliveryLog clientId={clientId} customerId={customerId} refreshKey={deliveryRefresh} />}

      {emailModal && (
        <Modal title="Email statement to customer" onClose={() => { if (!emailing) setEmailModal(false); }}>
            <label className="block">
              <span className="text-xs font-medium text-ps-label">Recipient email</span>
              <input value={emailTo} onChange={(e) => setEmailTo(e.target.value)} placeholder="customer@example.com"
                className="mt-1 w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </label>
            {emailMsg && <Callout tone="problem">{emailMsg}</Callout>}
            <div className="flex justify-end gap-2">
              <button disabled={emailing} onClick={() => setEmailModal(false)} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg">Cancel</button>
              <Button variant="plain" size="none" onClick={sendEmail} disabled={actionInFlight || !emailTo} className="text-xs px-4 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">{emailing ? "Sending…" : "Send"}</Button>
            </div>
        </Modal>
      )}

      {applyModal && (
        <Modal title="Apply credit to an invoice" onClose={() => { if (!applying) setApplyModal(false); }}>
            <p className="text-xs text-ps-label">
              Available credit: <span className="font-mono font-medium">₹{stmtRupees(credit?.balance_paise ?? 0)}</span>
            </p>
            <label className="block">
              <span className="text-xs font-medium text-ps-label">Invoice</span>
              <select value={applyInvoiceId} onChange={(e) => setApplyInvoiceId(e.target.value)}
                className="mt-1 w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand">
                <option value="">Select an outstanding invoice…</option>
                {applyInvoices.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.invoice_no} — outstanding ₹{stmtRupees(outstandingOf(i))}
                  </option>
                ))}
              </select>
              {applyInvoices.length === 0 && <p className="mt-1 text-3xs text-ps-hint">No outstanding invoices for this customer.</p>}
            </label>
            <label className="block">
              <span className="text-xs font-medium text-ps-label">Amount to apply (₹)</span>
              <input type="number" min="0" step="0.01" value={applyAmount} onChange={(e) => setApplyAmount(e.target.value)}
                className="mt-1 w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </label>
            {applyError && <Callout tone="problem">{applyError}</Callout>}
            <div className="flex justify-end gap-2">
              <button disabled={applying} onClick={() => setApplyModal(false)} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg">Cancel</button>
              <Button variant="plain" size="none" onClick={applyCredit} disabled={actionInFlight || !applyInvoiceId || !applyAmount}
                className="text-xs px-4 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
                {applying ? "Applying…" : "Apply"}
              </Button>
            </div>
        </Modal>
      )}
    </div>
  );
}
