"use client";

/**
 * TDS Returns — 24Q/26Q filing review, CA approval, and JSON download.
 *
 * IT Act Section 192 — Salary TDS (Form 24Q)
 * IT Act Section 194 — Non-salary TDS (Form 26Q)
 * IT Act Section 203 — TDS Certificates (Form 16/16A)
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the e-filing portal or any
 * government portal. Returns are uploaded manually on incometax.gov.in
 * (TRACES is post-filing only: Form 16/16A, defaults, corrections).
 */

import { useEffect, useState } from "react";
import {
  FileText, CheckCircle, AlertTriangle, Download,
  Info, } from "lucide-react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { useClientPicker } from "@/lib/workspace/useClientPicker";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { YearPicker } from "@/components/ui/year-picker";
import {
  computeReturnFromBooks, approveTDSReturn, markTDSFiled, StatementIncompleteError,
  saveTDSReturn, downloadTDSJSON, currentFinancialYear, currentQuarter,
  type TDSReturnPayload, type TDSReturnStatus, type TDSQuarter, type TDSReturnType,
  type TDSDeductee,
} from "@/lib/data/tds";
import { Callout, GapList } from "@/components/ui/callout";
import { RecordAnywayAsk } from "@/components/tds/RecordAnywayAsk";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { todayIstISO } from "@/lib/dates/format";
import { PageHeader } from "@/components/ui/page-header";
import { formatDate } from "@/lib/dates/format";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { TypedDeductionsNote } from "@/components/tds/TypedDeductionsNote";
import { usePermissions } from "@/lib/auth/AuthContext";
import { TypedDeductionsOnStatementNote } from "@/components/tds/TypedDeductionsOnStatementNote";
function r(paise: number) {
  return "₹" + (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: 2 });
}

/** TDS-31. The s.393 payment code one row carries, as the SERVER answered it.
 *
 *  Three states and they are not interchangeable. A code is shown (with a star
 *  where it rests on a stated default — s.192's 1002 assumes a non-government
 *  deductor, and the sentence is the tooltip). A gap is shown as "not held" with
 *  the server's reason, because that row has to be keyed by hand. Neither is
 *  shown as a dash: a 1961-Act statement asks for no code, and a dash there
 *  must not read as a row that is missing one. */
function PaymentCodeCell({ d }: { d: TDSDeductee }) {
  if (d.payment_code) {
    return (
      <span className="font-mono" title={d.payment_code_assumption ?? undefined}>
        {d.payment_code}{d.payment_code_assumption ? " *" : ""}
      </span>
    );
  }
  if (d.payment_code_gap) {
    return <span className="text-state-attention" title={d.payment_code_gap}>not held</span>;
  }
  return <span className="text-ps-label">—</span>;
}

/** Whether the statement asks for a payment code at all — true once ANY row
 *  carries one or says why not. Derived from what the server sent rather than
 *  from the form number, so this screen holds no copy of which periods are
 *  2025-Act ones. */
function asksForPaymentCode(rows: TDSDeductee[] | undefined): boolean {
  return (rows ?? []).some(d => Boolean(d.payment_code) || Boolean(d.payment_code_gap));
}

const STATUS_CONFIG: Record<TDSReturnStatus, { label: string; color: string }> = {
  pending:     { label: "Pending",     color: "bg-ps-muted text-ps-body" },
  prepared:    { label: "Prepared",    color: "bg-state-working-surface text-state-working" },
  ca_approved: { label: "CA Approved", color: "bg-state-ready-surface text-state-ready" },
  filed:       { label: "Filed",       color: "bg-state-ready-surface text-state-ready" },
  revised:     { label: "Revised",     color: "bg-state-attention-surface text-state-attention" },
};

const QUARTERS: TDSQuarter[] = ["Q1", "Q2", "Q3", "Q4"];
const QUARTER_LABELS: Record<TDSQuarter, string> = {
  Q1: "Q1 (Apr–Jun)",
  Q2: "Q2 (Jul–Sep)",
  Q3: "Q3 (Oct–Dec)",
  Q4: "Q4 (Jan–Mar)",
};

export default function TDSReturnsPage() {
  // CA Approve and Mark as Filed ask `tds` `approve` (a Manager or a Partner) and were drawn to every member, who was
  // refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayApprove = canDo("tds", "approve");
  // Computing a statement saves it, which asks `tds` `compute`, a Reviewer's access does not hold (POST-A-455).
  const mayCompute = canDo("tds", "compute");
  const { clients, clientId, setClientId } = useClientPicker();
  const [returnType, setReturnType] = useState<TDSReturnType>("26Q");
  const [financialYear, setFinancialYear] = useState(currentFinancialYear());
  const [quarter, setQuarter] = useState<TDSQuarter>(currentQuarter());

  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<TDSReturnPayload | null>(null);
  const [returnId, setReturnId] = useState<string | null>(null);
  const [filingStatus, setFilingStatus] = useState<TDSReturnStatus>("pending");
  const [error, setError] = useState<string | null>(null);

  const [approving, setApproving] = useState(false);
  // The request that records the statement as filed is out (the Mark as Filed dialog is held while it is).
  const [filing, setFiling] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = approving || loading || filing;
  const [showFiledModal, setShowFiledModal] = useState(false);
  const [prn, setPrn] = useState("");
  const [ackNumber, setAckNumber] = useState("");
  // The day the statement was filed on the portal. Blank until the CA states it and never filled in for them: the server
  // refuses a filing without one, because the day it is recorded here is not the day it was filed.
  const [filingDate, setFilingDate] = useState("");
  const dates = useDateProblems();
  // What the server did to the compliance calendar when the statement was recorded as filed, when it left the obligation open.
  const [calendarNote, setCalendarNote] = useState<string | null>(null);
  // A refusal of THIS dialog is shown in the dialog: the page's own error callout sits under the backdrop while it is open.
  const [filedError, setFiledError] = useState<string | null>(null);
  // The server held the statement back as incomplete and said the CA may record it anyway (POST-A-402). The flag goes out only on the CA's second press.
  // The question names the statement it was asked about and is drawn only while that statement is the one on screen: a refusal that arrives after the CA
  // has changed the client, the form, the year or the quarter is about a statement that is gone.
  const [heldBack, setHeldBack] = useState<{ kind: "approve" | "filed"; sentence: string; returnId: string } | null>(null);

  const [tab, setTab] = useState<"summary" | "deductees" | "challans" | "keying" | "json">("summary");

  // The generic filing walk-through (services/filing_demo/tds_return).
  // Offered only where the server says the demo exists — the dead-control
  // rule: a failed probe means the button simply never renders.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [showDemo, setShowDemo] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => {
      if (!cancelled) setDemoFlows(c.enabled ? c.flows : []);
    });
    return () => { cancelled = true; };
  }, []);

  // A computed return belongs to the client, the form, the year and the quarter it was computed for. Switching the picker without this reset left
  // Approve / Mark Filed / File (demo) pointing at the previous client's return while the screen showed the new one — Mark Filed would even PATCH
  // the old return. The form, the year and the quarter are the same: the dialog's heading is built from the selector ("Mark 24Q as Filed"), so
  // a 26Q statement computed and then a changed selector recorded the 26Q return as filed under a 24Q heading.
  useEffect(() => {
    setResult(null);
    setReturnId(null);
    setFilingStatus("pending");
    setShowDemo(false);
    setShowFiledModal(false);
    setPrn(""); setAckNumber(""); setFilingDate(""); setFiledError(null);
    setHeldBack(null);
    setCalendarNote(null);
    setError(null);
  }, [clientId, returnType, financialYear, quarter]);

  // What the filing question would record is what was typed in the dialog: when the PRN, the acknowledgement or the date changes the question is no
  // longer about it, and the CA presses Confirm Filed again (which asks again if the statement is still held back).
  useEffect(() => {
    setHeldBack((h) => (h?.kind === "filed" ? null : h));
  }, [prn, ackNumber, filingDate]);

  // THE SERVER BUILDS THE RETURN, FROM THE POSTED BOOKS.
  //
  // This function used to read `tds_deductions` and `tds_challans` over
  // PostgREST, map them into deductee rows here, and post the result to
  // `/compute` — a pure function over whatever the browser chose to send.
  // Three defects lived in that, none of them visible on screen:
  //
  //   * every deductee went out with `tds_deposited_paise` set to the amount
  //     DEDUCTED, so `total_deducted − total_deposited` was zero by
  //     construction and the engine's own shortfall check could never fire
  //     (TDS-29). §201(1A) charges 1.5% a month from the date of deduction on
  //     exactly that difference, and the screen reported every quarter as
  //     fully deposited;
  //   * the deductor block had to come from somewhere and there was nowhere,
  //     so it was invented — `const tan = "MUMB00000A"`, `deductor_pan:
  //     "AAAAA0000A"`. Both are the right shape, so every validator passed and
  //     the return saved clean under a TAN belonging to nobody;
  //   * `saveTDSReturn` upserted `tds_returns` from the browser, so `rbac()`
  //     never ran, and it wrote the Act's form number ("140" from FY 2026-27)
  //     into a routing column whose CHECK accepts only 24Q/26Q/27Q/27EQ.
  //
  // All three are the server's job now. The deductor identity is read from
  // `client_statutory_identity` (migration 325) and REFUSED by name when it
  // is not recorded — the refusal text is what this screen shows.
  // The dialog belongs to ONE statement: a PRN, an acknowledgement number or a date left from the last one would be
  // offered for the next, and the date is the field the server refuses to have defaulted.
  function clearTheFiledDialog() {
    setPrn(""); setAckNumber(""); setFilingDate(""); setFiledError(null);
    setHeldBack(null);                    // a question about the last statement is not one about the next (POST-A-402)
  }

  function openFiledModal() {
    clearTheFiledDialog();
    setShowFiledModal(true);
  }

  async function handleCompute() {
    if (!clientId) { setError("Select a client"); return; }
    setLoading(true); setError(null); setResult(null);
    clearTheFiledDialog();
    setCalendarNote(null);
    try {
      const payload = await computeReturnFromBooks(returnType, {
        client_id: clientId,
        financial_year: financialYear,
        quarter,
      });
      const rid = await saveTDSReturn(clientId, returnType, payload);
      setResult(payload);
      setReturnId(rid);
      setFilingStatus("prepared");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Computation failed");
    } finally {
      setLoading(false);
    }
  }

  // The two buttons call these with NO argument: the shared Button hands its click to a handler, and a handler that took "record it anyway"
  // as its first parameter would be sent the click, which is truthy. The override has its own functions below.
  async function handleApprove() { await approveStatement(false); }

  async function approveStatement(recordAnyway: boolean) {
    if (!returnId) return;
    const asked = returnId;
    setApproving(true);
    setHeldBack(null);
    setError(null);
    try {
      await approveTDSReturn(asked, recordAnyway);
      setFilingStatus("ca_approved");
    } catch (e) {
      // A statement the product holds back as incomplete is ASKED about, not shown as a failure: the CA records it anyway or leaves it.
      if (e instanceof StatementIncompleteError) setHeldBack({ kind: "approve", sentence: e.message, returnId: asked });
      else setError(e instanceof Error ? e.message : "Approval failed");
    } finally {
      setApproving(false);
    }
  }

  async function handleMarkFiled() { await markFiled(false); }

  async function markFiled(recordAnyway: boolean) {
    if (!returnId || !prn || !filingDate) return;
    if (dates.first) { dates.refuseWith(setFiledError); return; }
    const asked = returnId;
    setFiledError(null);
    setHeldBack(null);
    setFiling(true);
    try {
      const { calendarNote: note } = await markTDSFiled(asked, prn, ackNumber, filingDate, recordAnyway);
      setCalendarNote(note);
      setFilingStatus("filed");
      setError(null);
      setShowFiledModal(false);
      clearTheFiledDialog();
    } catch (e) {
      if (e instanceof StatementIncompleteError) { setHeldBack({ kind: "filed", sentence: e.message, returnId: asked }); return; }
      setFiledError(e instanceof Error ? e.message : "Failed to mark as filed");
    } finally {
      setFiling(false);
    }
  }

  const statusCfg = filingStatus ? STATUS_CONFIG[filingStatus] : STATUS_CONFIG.pending;

  return (
    <div className="max-w-ps-data mx-auto px-4 py-6 space-y-5">
      {showDemo && returnId && clientId && (
        <FilingDemoWizard
          flow="tds"
          clientId={clientId}
          refData={{ return_id: returnId }}
          onClose={() => setShowDemo(false)}
        />
      )}
      {/* Header */}
      <PageHeader
        back={{ href: "/tds", label: "TDS" }}
        title="TDS Returns — 24Q / 26Q / 27Q"
      />

      {/* CA Review Banner */}
      <div className="flex items-start gap-3 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3">
        <AlertTriangle size={16} className="text-state-attention mt-0.5 shrink-0" />
        <p className="text-sm text-state-attention">
          <strong>CA Review Required.</strong> Review all figures before filing. Do not upload without explicit CA approval. Returns are filed manually on the Income Tax e-filing portal (incometax.gov.in) under the deductor&apos;s TAN login — not on TRACES, which is post-filing only (Form 16/16A, defaults, corrections).
        </p>
      </div>

      {/* Selector */}
      <div className="bg-white border border-ps-border rounded-xl p-4 shadow-sm">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 max-sm:grid-cols-1">
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Client *</label>
            <div className="w-full">
              <ClientLookup
                clients={clients}
                value={clientId}
                onChange={setClientId}
                ariaLabel="Client"
                placeholder="Select client…"
              />
            </div>
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Return Type</label>
            {/* 27Q IS OFFERED BECAUSE IT IS BUILT (TDS-09). Rule 31A(4) routes
                a deduction by the PAYEE's residency, and the non-resident
                statement has had a from-books builder since Phase 4 —
                `services/tds_return_service.tds_27q_from_books`. 26Q excludes
                those payments BY NAME, so a firm whose only screen offered
                24Q and 26Q had no way to reach the statement they belong on
                and rebuilt it by hand from the deduction list.
                27EQ (TCS) is deliberately absent: nothing builds it. */}
            <select aria-label="Return Type" value={returnType} onChange={e => setReturnType(e.target.value as TDSReturnType)}
              className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm outline-none focus:border-brand">
              <option value="26Q">26Q — Non-salary, resident (194 series)</option>
              <option value="24Q">24Q — Salary (192)</option>
              <option value="27Q">27Q — Non-resident (195 and the like)</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Financial Year</label>
            <YearPicker value={financialYear} onChange={setFinancialYear} />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Quarter</label>
            <select aria-label="Quarter" value={quarter} onChange={e => setQuarter(e.target.value as TDSQuarter)}
              className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm outline-none focus:border-brand">
              {QUARTERS.map(q => <option key={q} value={q}>{QUARTER_LABELS[q]}</option>)}
            </select>
          </div>
        </div>
        <div className="mt-4 flex items-center gap-3">
          {mayCompute && (
            <Button variant="plain" size="none" onClick={handleCompute} disabled={actionInFlight || !clientId}
              className="flex items-center gap-2 bg-gold text-brand-dark px-4 py-2 rounded-lg text-sm font-medium hover:bg-gold-hover disabled:opacity-50">
              {loading ? "Computing…" : `Compute ${returnType}`}
            </Button>
          )}
          {permissionsRead && !mayCompute && (
            <span className="text-xs text-ps-label">
              Computing a statement from the books needs permission to compute TDS, so the button is not shown to you.
            </span>
          )}
          {result && (
            <span className={`px-2.5 py-1 rounded-full text-xs font-medium ${statusCfg.color}`}>
              {statusCfg.label}
            </span>
          )}
        </div>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {calendarNote && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed.">
          <span>{calendarNote}</span>{" "}
          <button onClick={() => setCalendarNote(null)} className="underline">Dismiss</button>
        </Callout>
      )}

      {/* Results */}
      {result && (
        <div className="space-y-4">
          {/* Validation errors */}
          {result.validation_errors.length > 0 && (
            <div className="bg-state-problem-surface border border-state-problem-border rounded-xl p-4 space-y-1">
              <p className="text-sm font-semibold text-state-problem flex items-center gap-2">
                <AlertTriangle size={14} /> {result.validation_errors.length} Validation Error(s)
              </p>
              {result.validation_errors.map((e, i) => (
                <p key={i} className="text-xs text-state-problem pl-5">• {e}</p>
              ))}
            </div>
          )}

          {result.warnings.length > 0 && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded-xl p-4 space-y-1">
              <p className="text-sm font-semibold text-state-attention flex items-center gap-2">
                <Info size={14} /> {result.warnings.length} Warning(s)
              </p>
              {result.warnings.map((w, i) => (
                <p key={i} className="text-xs text-state-attention pl-5">• {w}</p>
              ))}
            </div>
          )}

          {/* Tabs */}
          <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="flex border-b border-ps-border ps-tabs">
              {(["summary", "deductees", "challans", "keying", "json"] as const).map(t => (
                <button key={t} onClick={() => setTab(t)}
                  className={`px-4 py-3 text-sm font-medium capitalize transition-colors ${
                    tab === t ? "border-b-2 border-brand text-brand" : "text-ps-label hover:text-ps-body"
                  }`}>
                  {t === "keying" ? "Keying sheet" : t}
                </button>
              ))}
            </div>

            <div className="p-4">
              {tab === "summary" && (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    <div className="bg-ps-bg rounded-xl p-4 text-center">
                      <p className="text-xs text-ps-label mb-1">Total Payment</p>
                      <p className="text-lg font-bold text-ps-ink">
                        {r(result.total_payment_paise ?? result.total_salary_paise ?? 0)}
                      </p>
                    </div>
                    <div className="bg-brand-surface rounded-xl p-4 text-center">
                      <p className="text-xs text-brand mb-1">TDS Deducted</p>
                      <p className="text-lg font-bold text-brand">{r(result.total_tds_deducted_paise)}</p>
                    </div>
                    <div className="bg-state-ready-surface rounded-xl p-4 text-center">
                      <p className="text-xs text-state-ready mb-1">TDS Deposited</p>
                      <p className="text-lg font-bold text-state-ready">{r(result.total_tds_deposited_paise)}</p>
                    </div>
                    <div className="bg-ps-bg rounded-xl p-4 text-center">
                      <p className="text-xs text-ps-label mb-1">Deductees</p>
                      <p className="text-lg font-bold text-ps-ink">{result.deductee_count}</p>
                    </div>
                  </div>
                  {/* §201(1A) — THE SHORTFALL THAT COULD NOT APPEAR BEFORE.
                      The browser used to send every deductee out with
                      `tds_deposited_paise` equal to the amount DEDUCTED, so
                      this difference was zero by construction and the screen
                      told the CA every quarter was fully deposited. The server
                      fills the deposited column from the challans that
                      actually exist, FIFO (domain/tds/challan_mapping.py), so
                      a real shortfall now shows — and it carries interest at
                      1.5% a month from the date of DEDUCTION, not from the
                      due date. */}
                  {result.total_tds_deducted_paise > result.total_tds_deposited_paise && (
                    <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-3">
                      <p className="text-sm font-semibold text-state-problem">
                        {r(result.total_tds_deducted_paise - result.total_tds_deposited_paise)} deducted
                        and not yet matched to a challan
                      </p>
                      <p className="text-xs text-state-problem mt-1">
                        IT Act §201(1A) charges interest at 1.5% for every month or part of a
                        month from the date of deduction until the tax is paid. Deposit it, or
                        record the challan, before filing the quarter.
                      </p>
                    </div>
                  )}

                  {/* WHAT THE CHALLAN MAPPING COULD NOT SETTLE — not a
                      validation error, and deliberately not shown as one: the
                      return is assembled and its figures are right. A deductee
                      with no challan is a 26AS entry that reads 'U'. */}
                  {(result.challan_gaps?.length ?? 0) > 0 && (
                    <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3 space-y-1">
                      <p className="text-xs font-semibold text-state-attention uppercase tracking-wide">
                        Challan matching — {result.challan_gaps!.length} unresolved
                      </p>
                      {result.challan_gaps!.map((g, i) => (
                        <p key={i} className="text-xs text-state-attention">• {g}</p>
                      ))}
                    </div>
                  )}

                  {/* 26Q excludes non-resident payments BY NAME (Rule 31A(4)(b)).
                      Saying so, with the amount, is what stops a CA reading a
                      smaller total as a quiet drop. 27Q is in the dropdown. */}
                  {(result.excluded_non_resident?.bill_count ?? 0) > 0 && (
                    <div className="bg-brand-surface border border-brand-light rounded-xl px-4 py-3">
                      <p className="text-xs text-ps-body">
                        <strong>{r(result.excluded_non_resident!.tds_paise)}</strong> across{" "}
                        {result.excluded_non_resident!.bill_count} document(s) is not on this
                        return. {result.excluded_non_resident!.reason}
                      </p>
                    </div>
                  )}

                  {/* AND THE DEDUCTIONS TYPED ON THE TDS SCREEN (POST-A-078): a 26Q built from the books carries them as deductee rows beside the purchase
                      bills' and advances', outside the ledger tie-up below (no journal stands behind them), and leaves out a typed row recorded for another
                      statement. The server names both; this draws what it said and adds nothing to the totals above. */}
                  <TypedDeductionsOnStatementNote raw={result.typed_on_statement} />
                  <TypedDeductionsNote raw={result.excluded_typed} />

                  <div className="text-xs text-ps-label space-y-1">
                    <p>Form: <strong>{result.form}</strong>{result.act ? ` (${result.act})` : ""}</p>
                    <p>TAN: <strong className="font-mono">{result.tan}</strong></p>
                    <p>Period: <strong>{result.financial_year} — {result.quarter} (ends {formatDate(result.quarter_end_date)})</strong></p>
                    <p>Deductor: <strong>{result.deductor_name}</strong></p>
                    {result.source && <p>Built from: <strong>{result.source.replace(/_/g, " ")}</strong></p>}
                    {result.reconciliation && (
                      <p>
                        Ledger tie-up:{" "}
                        <strong className={result.reconciliation.matched ? "text-state-ready" : "text-state-attention"}>
                          {!result.reconciliation.account_found
                            // The server's sentence when it has one: two accounts that could each be it is not "none was found".
                            ? (result.reconciliation.account_note || "the TDS Payable control account was not found")
                            : result.reconciliation.matched
                            ? (result.reconciliation.typed_paise
                              ? "the purchase bills and advances agree with the general ledger"
                              : "books agree with the general ledger")
                            : `books and ledger differ by ${r(Math.abs(result.reconciliation.difference_paise))}`}
                        </strong>
                        {/* The server's own figure (POST-A-078): the typed deductions' tax is in the totals, and nothing records which journal, if any, carries it, so it is outside this check. */}
                        {result.reconciliation.typed_paise ? <> · the {r(result.reconciliation.typed_paise)} of tax on typed deductions is outside it: nothing records which journal, if any, carries it</> : null}
                      </p>
                    )}
                  </div>

                  {(result.statutory_gaps?.length ?? 0) > 0 && (
                    <div className="text-xs text-ps-label space-y-1 border-t border-ps-border pt-3">
                      {result.statutory_gaps!.map((g, i) => <p key={i}>• {g}</p>)}
                    </div>
                  )}
                </div>
              )}

              {tab === "deductees" && (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-ps-bg border-b border-ps-border">
                      <tr>
                        <th className="text-left px-3 py-2 text-ps-label">Name</th>
                        <th className="text-left px-3 py-2 text-ps-label font-mono">PAN</th>
                        <th className="text-left px-3 py-2 text-ps-label">Section</th>
                        {asksForPaymentCode(result.deductees) && (
                          <th className="text-left px-3 py-2 text-ps-label">Payment code</th>
                        )}
                        <th className="text-right px-3 py-2 text-ps-label">Payment</th>
                        <th className="text-right px-3 py-2 text-ps-label">Rate</th>
                        <th className="text-right px-3 py-2 text-ps-label">TDS Deducted</th>
                        <th className="text-right px-3 py-2 text-ps-label">TDS Deposited</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ps-border">
                      {result.deductees.map((d, i) => (
                        <tr key={i} className="bg-white hover:bg-ps-bg">
                          <td className="px-3 py-2">
                            {d.deductee_name}
                            {d.recorded_by === "tds_register" && (
                              <span className="ml-1.5 text-3xs text-ps-label border border-ps-border rounded px-1 py-0.5 whitespace-nowrap"
                                title="Typed on the TDS screen: no journal stands behind this deduction.">typed on the TDS screen</span>
                            )}
                          </td>
                          <td className="px-3 py-2 font-mono">{d.deductee_pan}</td>
                          <td className="px-3 py-2">
                            <span className="bg-brand-surface text-brand px-1.5 py-0.5 rounded text-xs">{d.section}</span>
                          </td>
                          {asksForPaymentCode(result.deductees) && (
                            <td className="px-3 py-2"><PaymentCodeCell d={d} /></td>
                          )}
                          <td className="px-3 py-2 text-right">{r(d.payment_amount_paise)}</td>
                          <td className="px-3 py-2 text-right">{d.tds_rate_pct}%</td>
                          <td className="px-3 py-2 text-right font-semibold">{r(d.tds_deducted_paise)}</td>
                          <td className="px-3 py-2 text-right text-state-ready">{r(d.tds_deposited_paise)}</td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot className="bg-ps-bg border-t border-ps-border font-semibold">
                      <tr>
                        <td colSpan={asksForPaymentCode(result.deductees) ? 4 : 3} className="px-3 py-2">Total</td>
                        <td className="px-3 py-2 text-right">{r(result.total_payment_paise ?? result.total_salary_paise ?? 0)}</td>
                        <td />
                        <td className="px-3 py-2 text-right text-brand">{r(result.total_tds_deducted_paise)}</td>
                        <td className="px-3 py-2 text-right text-state-ready">{r(result.total_tds_deposited_paise)}</td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              )}

              {tab === "challans" && (
                result.challans.length > 0 ? (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr>
                          <th className="text-left px-3 py-2 text-ps-label">Challan No</th>
                          <th className="text-left px-3 py-2 text-ps-label">BSR Code</th>
                          <th className="text-left px-3 py-2 text-ps-label">Date</th>
                          <th className="text-right px-3 py-2 text-ps-label">TDS</th>
                          <th className="text-right px-3 py-2 text-ps-label">Interest</th>
                          <th className="text-right px-3 py-2 text-ps-label">Total</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {result.challans.map((c, i) => (
                          <tr key={i} className="bg-white">
                            <td className="px-3 py-2 font-mono">{c.challan_no}</td>
                            <td className="px-3 py-2 font-mono">{c.bsr_code}</td>
                            <td className="px-3 py-2">{formatDate(c.payment_date)}</td>
                            <td className="px-3 py-2 text-right">{r(c.tds_paise)}</td>
                            <td className="px-3 py-2 text-right">{r(c.interest_paise ?? 0)}</td>
                            <td className="px-3 py-2 text-right font-semibold">{r(c.total_paise)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-sm text-ps-label text-center py-8">No challans linked to this period.</p>
                )
              )}

              {tab === "keying" && (
                result.keying_sheet ? (
                  <div className="space-y-4">
                    {/* TDS-16. This groups what the tabs above already show —
                        it derives nothing new — under the RPU's own record
                        hierarchy, so a CA can key it into the government's
                        free Return Preparation Utility in the same order the
                        RPU itself asks for it. It is never the government's
                        own upload file — the gap list below always says so. */}
                    <div className="text-xs text-ps-label space-y-1">
                      <p>
                        <strong>{result.keying_sheet.record_types.batch_header}:</strong>{" "}
                        TAN <strong className="font-mono">{result.keying_sheet.deductor.tan}</strong>,{" "}
                        {result.keying_sheet.deductor.deductor_name}
                        {result.keying_sheet.deductor.deductor_pan && (
                          <> · PAN <span className="font-mono">{result.keying_sheet.deductor.deductor_pan}</span></>
                        )}
                        {result.keying_sheet.deductor.deductor_address && (
                          <> · {result.keying_sheet.deductor.deductor_address}</>
                        )}
                      </p>
                    </div>

                    {result.keying_sheet.challan_sections.map((section, i) => (
                      <div key={i} className="border border-ps-border rounded-lg overflow-hidden">
                        <div className="bg-ps-bg px-3 py-2 text-xs font-semibold text-ps-body">
                          {section.record_type} — BSR{" "}
                          <span className="font-mono">
                            {section.challan?.bsr_code ?? section.challan_reference?.bsr_code ?? "—"}
                          </span>{" "}
                          · Challan No{" "}
                          <span className="font-mono">
                            {section.challan?.challan_no ?? section.challan_reference?.challan_no ?? "—"}
                          </span>{" "}
                          · {section.challan?.payment_date ?? section.challan_reference?.challan_date ?? "—"}
                          {section.challan && <> · {r(section.challan.tds_paise)}</>}
                          {!section.challan && (
                            <span className="ml-2 text-state-attention">not in this quarter&apos;s challan list</span>
                          )}
                        </div>
                        <table className="w-full text-xs">
                          <thead className="border-b border-ps-border">
                            <tr className="bg-ps-bg">
                              <th className="text-left px-3 py-1.5 text-ps-label">
                                {result.keying_sheet!.record_types.deductee_detail}
                              </th>
                              <th className="text-left px-3 py-1.5 text-ps-label font-mono">PAN</th>
                              <th className="text-left px-3 py-1.5 text-ps-label">Section</th>
                              {asksForPaymentCode(result.deductees) && (
                                <th className="text-left px-3 py-1.5 text-ps-label">Payment code</th>
                              )}
                              <th className="text-right px-3 py-1.5 text-ps-label">Amount</th>
                              <th className="text-right px-3 py-1.5 text-ps-label">Rate</th>
                              <th className="text-right px-3 py-1.5 text-ps-label">TDS</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-ps-border">
                            {section.deductees.map((d, j) => (
                              <tr key={j}>
                                <td className="px-3 py-1.5">{d.deductee_name}</td>
                                <td className="px-3 py-1.5 font-mono">{d.deductee_pan}</td>
                                <td className="px-3 py-1.5">{d.section}</td>
                                {asksForPaymentCode(result.deductees) && (
                                  <td className="px-3 py-1.5"><PaymentCodeCell d={d} /></td>
                                )}
                                <td className="px-3 py-1.5 text-right">{r(d.payment_amount_paise)}</td>
                                <td className="px-3 py-1.5 text-right">{d.tds_rate_pct}%</td>
                                <td className="px-3 py-1.5 text-right font-semibold">{r(d.tds_deducted_paise)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ))}

                    {result.keying_sheet.unmatched_deductees.length > 0 && (
                      <div className="border border-state-attention-border rounded-lg overflow-hidden">
                        <div className="bg-state-attention-surface px-3 py-2 text-xs font-semibold text-state-attention">
                          No matching challan
                        </div>
                        <table className="w-full text-xs">
                          <tbody className="divide-y divide-ps-border">
                            {result.keying_sheet.unmatched_deductees.map((d, j) => (
                              <tr key={j}>
                                <td className="px-3 py-1.5">{d.deductee_name}</td>
                                <td className="px-3 py-1.5 font-mono">{d.deductee_pan}</td>
                                <td className="px-3 py-1.5">{d.section}</td>
                                <td className="px-3 py-1.5 text-right">{r(d.tds_deducted_paise)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    <GapList gaps={result.keying_sheet.gaps} tone="note" title="Before you key this in" />
                  </div>
                ) : (
                  <p className="text-sm text-ps-label text-center py-8">No keying sheet on this result.</p>
                )
              )}

              {tab === "json" && (
                <pre className="text-xs bg-brand-dark text-brand-light rounded-lg p-4 overflow-auto max-h-80 font-mono">
                  {JSON.stringify(result, null, 2)}
                </pre>
              )}
            </div>
          </div>

          {/* The approval question, beside the buttons it answers: at the top of the page it was off screen once the CA had pressed CA Approve at the foot of a long statement. */}
          {heldBack?.kind === "approve" && heldBack.returnId === returnId && (
            <RecordAnywayAsk sentence={heldBack.sentence} what="CA approved" busy={actionInFlight}
              onConfirm={() => approveStatement(true)} onLeave={() => setHeldBack(null)} />
          )}

          {/* Actions */}
          <div className="flex flex-wrap gap-3">
            {(filingStatus === "prepared" || filingStatus === "ca_approved") && permissionsRead && !mayApprove && (
              <p className="text-xs text-ps-label self-center">Approving this statement and recording the filing need permission to approve TDS statements, so those buttons are not shown to you.</p>
            )}
            {(filingStatus === "prepared") && mayApprove && (
              <Button variant="plain" size="none" onClick={handleApprove} disabled={actionInFlight || result.validation_errors.length > 0}
                className="flex items-center gap-2 bg-state-ready text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-state-ready/90 disabled:opacity-50">
                <CheckCircle size={15} />
                {approving ? "Approving…" : "CA Approve"}
              </Button>
            )}
            {(filingStatus === "ca_approved" || filingStatus === "filed") && (
              <button onClick={() => result && downloadTDSJSON(result)}
                className="flex items-center gap-2 bg-white border border-ps-border-strong text-ps-body px-4 py-2 rounded-lg text-sm font-medium hover:bg-ps-bg">
                <Download size={15} />
                Download the prepared figures (JSON)
              </button>
            )}
            {/* Only on an approved return, and only where the server says
                the walk-through exists — the dead-control rule. */}
            {filingStatus === "ca_approved" && returnId && demoFlows.includes("tds") && (
              <button onClick={() => setShowDemo(true)}
                className="flex items-center gap-2 bg-white border border-state-attention-border text-state-attention px-4 py-2 rounded-lg text-sm font-medium hover:bg-state-attention-hover">
                File (demo)
              </button>
            )}
            {filingStatus === "ca_approved" && mayApprove && (
              <button onClick={openFiledModal}
                className="flex items-center gap-2 bg-state-ready text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-state-ready/90">
                <FileText size={15} />
                Mark as Filed
              </button>
            )}
          </div>
        </div>
      )}

      {/* Mark as Filed Modal */}
      {showFiledModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and
        // its Cancel are held while the filing is being recorded.
        <Modal title={`Mark ${returnType} as Filed`} maxWidthClass="max-w-md" onClose={() => { if (!filing) setShowFiledModal(false); }}
          note="Enter the details from the e-filing portal acknowledgement after successful upload on incometax.gov.in."
          footer={<>
            <button onClick={() => setShowFiledModal(false)} disabled={filing}
              className="flex-1 rounded-lg border border-ps-border-strong px-4 py-2 text-sm font-medium text-ps-body hover:bg-ps-bg disabled:opacity-50">
              Cancel
            </button>
            <Button variant="plain" size="none" onClick={handleMarkFiled} disabled={!prn || !filingDate || filing}
              className="flex-1 rounded-lg bg-state-ready px-4 py-2 text-sm font-medium text-white hover:bg-state-ready/90 disabled:opacity-50">
              Confirm Filed
            </Button>
          </>}>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">PRN (Provisional Receipt Number) *</label>
              <input aria-label="PRN (Provisional Receipt Number)" value={prn} onChange={e => setPrn(e.target.value.toUpperCase())}
                placeholder="Token / PRN from the e-filing portal"
                className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm font-mono outline-none focus:border-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Acknowledgement Number</label>
              <input aria-label="Acknowledgement Number" value={ackNumber} onChange={e => setAckNumber(e.target.value)}
                placeholder="Optional acknowledgement number"
                className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm font-mono outline-none focus:border-brand" />
            </div>
            <div>
              <label htmlFor="tds-filing-date" className="block text-xs font-medium text-ps-body mb-1">Date filed on the portal *</label>
              <DateInput id="tds-filing-date" className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm outline-none focus:border-brand"
                value={filingDate} onChange={setFilingDate} notAfter={todayIstISO()} onStateChange={dates.watch("filingDate", "Date filed", { afterMax: true })} />
              <p className="mt-1 text-3xs text-ps-label">The date on the portal&apos;s receipt, not today&apos;s date unless that is the day you filed.</p>
            </div>
            {filedError && <Callout tone="problem">{filedError}</Callout>}
            {heldBack?.kind === "filed" && heldBack.returnId === returnId && (
              <RecordAnywayAsk sentence={heldBack.sentence} what="filed" busy={filing}
                onConfirm={() => markFiled(true)} onLeave={() => setHeldBack(null)} />
            )}
        </Modal>
      )}
    </div>
  );
}
