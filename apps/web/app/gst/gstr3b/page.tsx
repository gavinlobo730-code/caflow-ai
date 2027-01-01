"use client";

/**
 * GSTR-3B Review UI — CA review, approval, and JSON download for portal upload.
 *
 * CGST Act Section 39 — Monthly summary return, due 20th of following month.
 * CGST Rule 36(4) — ITC restricted to 100% of the eligible GSTR-2B credit. The
 *   105% provisional buffer was withdrawn by Notification 40/2021-Central Tax
 *   w.e.f. 01-01-2022; domain/gst/gstr3b_computer._RULE_36_4_NUMERATOR is the
 *   authority and has said 100 all along.
 * CGST Act Section 49(5) — the four-step set-off: IGST credit to IGST then, with
 *   Rule 88A, to CGST and SGST; then CGST credit to CGST and to IGST (s.49(5)(b));
 *   then SGST credit to SGST and to IGST (s.49(5)(c)). Never CGST against SGST.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to any government portal.
 * The Download JSON button produces a file for manual upload to gst.gov.in.
 */

import { useState, useEffect } from "react";
import {
  Calculator,
  CheckCircle,
  AlertTriangle,
  Download,
  FileCheck,
  ChevronRight,
  Clock,
  Info,
} from "lucide-react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Gstr3bFindings } from "@/components/gst/Gstr3bFindings";
import { Gstr3bCreditLedger } from "@/components/gst/Gstr3bCreditLedger";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { RegistrationPicker, useRegistrationChoice } from "@/components/gst/RegistrationPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import {
  computeGSTR3B,
  approveGSTR3B,
  markGSTR3BFiled,
  downloadGSTR3BJSON,
  getGSTR3BReturn,
  fetchRule37Report,
  fetchRule37AReport,
  fetchRule43Working,
  toPeriod,
  type GSTR3BComputeResult,
  type GSTReturnStatus,
  type Rule37Report,
  type Rule37AReport,
  type Rule43Working,
} from "@/lib/data/gst";
import { periodEndDate, splitRule37Bills } from "@/lib/gst/rule37Period";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { formatMonthYear, formatDate, todayIstISO } from "@/lib/dates/format";
import { ItcReversalDialog } from "@/components/gst/ItcReversalDialog";
import { Rule37aPanel } from "@/components/gst/Rule37aPanel";
import { Rule42Panel } from "@/components/gst/Rule42Panel";
import { Rule43ChangedUse } from "@/components/gst/Rule43ChangedUse";
import { ExemptTurnoverPanel } from "@/components/gst/ExemptTurnoverPanel";
import { RefundPanel } from "@/components/gst/RefundPanel";
import type { ReversalEntryAsk } from "@/lib/api";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { PageHeader } from "@/components/ui/page-header";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { selectAll } from "@/lib/supabase/selectAll";

import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { istToday } from "@/lib/dateMath";
import { usePermissions } from "@/lib/auth/AuthContext";
import { LoadingRegion } from "@/components/ui/skeleton";
import { OperatorSupplies3b } from "@/components/gst/OperatorSupplies";
import { PRODUCT_NAME } from "@/lib/brand";
import { OldBooksNote } from "@/components/ui/old-books-note";
// ── Helpers ───────────────────────────────────────────────────────────────────

function r(paise: number): string {
  return "₹" + (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function buildPeriodOptions(): { value: string; label: string }[] {
  const opts: { value: string; label: string }[] = [];
  const now = istToday();
  for (let i = 11; i >= 0; i--) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    opts.push({
      value: `${yyyy}-${mm}`,
      label: formatMonthYear(`${yyyy}-${mm}`),
    });
  }
  return opts.reverse();
}

const STATUS_CONFIG: Record<GSTReturnStatus, { label: string; color: string }> = {
  draft:       { label: "Draft",       color: "bg-ps-muted text-ps-body" },
  validated:   { label: "Validated",   color: "bg-state-working-surface text-state-working" },
  ca_approved: { label: "CA Approved", color: "bg-state-ready-surface text-state-ready" },
  submitted:   { label: "Filed",       color: "bg-state-ready-surface text-state-ready" },
};

// ── Component ─────────────────────────────────────────────────────────────────

export default function GSTR3BPage() {
  // CA Approve and Mark as Filed ask `gst` `approve` (a Manager or a Partner) and were drawn to every member, who was
  // refused (POST-A-455); computing asks `gst` `compute`, which a Reviewer does not hold.
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayApprove = canDo("gst", "approve");
  const mayCompute = canDo("gst", "compute");
  const [clients, setClients] = useState<{ id: string; name: string; gstin: string | null }[]>([]);
  const [clientId, setClientId] = useState("");
  // Built when the screen opens, not when its code loads: a tab left open across a month end kept the old list and defaulted to the wrong month.
  const [periodOptions] = useState(buildPeriodOptions);
  const [yearMonth, setYearMonth] = useState(() => periodOptions[1]?.value ?? "");
  // WHICH REGISTRATION (GST-17): the server's list of what this client holds,
  // primary first. Only the primary could be built from this screen before.
  const reg = useRegistrationChoice(clientId || null);

  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<GSTR3BComputeResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // CA Approve
  const [approving, setApproving] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = approving || loading;

  // Rule 37: reported alongside the return, never folded into it. See the
  // panel below for why the two must stay separate.
  const [rule37, setRule37] = useState<Rule37Report | null>(null);
  const [rule37Error, setRule37Error] = useState<string | null>(null);
  /* CGST Rule 37A — the SUPPLIER's default, not the recipient's. It is asked
     for the FINANCIAL YEAR the credit was availed in, because both of its
     deadlines hang off the end of that year and off no month at all. */
  const [rule37a, setRule37a] = useState<Rule37AReport | null>(null);
  const [rule37aError, setRule37aError] = useState<string | null>(null);

  // Rule 43: the capital-goods twin of Rule 37 above, and reported the same
  // way — beside the return, never folded into it, because no journal has been
  // posted for it either.
  const [rule43, setRule43] = useState<Rule43Working | null>(null);
  const [rule43Error, setRule43Error] = useState<string | null>(null);
  // The reversal being prepared, and the entry the last one posted (POST-B-101).
  const [reversal, setReversal] = useState<ReversalEntryAsk | null>(null);
  const [reversalPosted, setReversalPosted] = useState<string | null>(null);
  const mayPostReversal = mayCompute && canDo("accounting", "write");

  // Mark as Filed modal
  const [showFiledModal, setShowFiledModal] = useState(false);
  const [arn, setArn] = useState("");
  // The date the CA filed it on the portal (PRE-A-007). Starts EMPTY and is
  // typed: it is what the period lock quotes, so the software does not offer
  // one (and a date after today is refused by the box, `notAfter`). The server
  // refuses a submit without it in its own words, shown in the modal.
  const [filedDate, setFiledDate] = useState("");
  const [filedError, setFiledError] = useState<string | null>(null);
  // While the filing is being recorded. The dialog had no flag for this, so it could be closed (Cancel, its ×) over a request still out:
  // a refusal then arrived on a closed dialog and was never read, and the person did not know whether the return was recorded.
  const [filedSaving, setFiledSaving] = useState(false);
  // The server's sentence when recording this filing did NOT also close the compliance obligation (POST-A-264).
  const [filingNote, setFilingNote] = useState<string | null>(null);
  // Text that is not a date must not read as "no date" and leave the answer to
  // the server (frontend_ux-19).
  const dates = useDateProblems();
  const [filingStatus, setFilingStatus] = useState<GSTReturnStatus | null>(null);

  // The filing walk-through (a SIMULATION that transmits and files nothing). Offered only where the SERVER says the flow exists, and only
  // on a return the CA has approved: a control the server would refuse is a dead control (POST-A-003).
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ id: string } | null>(null);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => { if (!cancelled) setDemoFlows(c.enabled ? c.flows : []); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const sb = getSupabaseClient();
    // Paged: a firm past the ~1000-row cap would otherwise lose clients from this pick-list without a word (POST-A-135).
    selectAll(() => sb.from("clients")
      .select("id,name:client_name,gstin")
      .eq("status", "active")
      .eq("is_internal", false)
      .order("client_name")
      .order("id"))
      .then(({ data }) => setClients((data ?? []) as unknown as { id: string; name: string; gstin: string | null }[]));
  }, []);

  // Read on their own as well as with the return: an entry posted from a panel, or an answer recorded on it, changes only its own report.
  async function readRule37() {
    try {
      setRule37(await fetchRule37Report(clientId, periodEndDate(yearMonth)));
      setRule37Error(null);
    } catch (e) {
      setRule37Error(e instanceof Error ? e.message : "Could not check Rule 37");
    }
  }
  async function readRule37a() {
    try {
      setRule37a(await fetchRule37AReport(clientId, financialYearOfMonth(yearMonth)));
      setRule37aError(null);
    } catch (e) {
      setRule37aError(e instanceof Error ? e.message : "Could not check Rule 37A");
    }
  }

  async function readRule43() {
    try {
      setRule43(await fetchRule43Working(clientId, toPeriod(yearMonth)));
      setRule43Error(null);
    } catch (e) {
      setRule43Error(e instanceof Error ? e.message : "Could not check Rule 43");
    }
  }

  async function handleCompute() {
    if (!clientId || !yearMonth) return;
    // A GSTIN the client does not hold is refused here, never defaulted to the
    // primary (GST-17).
    if (reg.choice.refused) { setError(reg.choice.refused); return; }
    setLoading(true);
    setError(null);
    setResult(null);
    setReversalPosted(null);
    setRule37(null);
    setRule37Error(null);
    setRule37a(null);
    setRule37aError(null);
    setRule43(null);
    setRule43Error(null);
    try {
      const res = await computeGSTR3B(clientId, yearMonth, reg.choice.gstin);
      setResult(res);
      const period = toPeriod(yearMonth);
      // By the GSTIN the SERVER built it for: with two registrations there are
      // two saved returns for one period (GST-17).
      const saved = await getGSTR3BReturn(clientId, period, res.gstin);
      // A return shown and not kept has nothing here to approve or file, and a draft kept earlier is not the one on the screen.
      setFilingStatus(res.not_kept ? null : (saved?.status as GSTReturnStatus) ?? "draft");
      // Asked as at the PERIOD END, not today: a bill that crosses 180 days
      // next week belongs in next month's return, not this one. Failing this
      // must not fail the return — the figures above stand on their own.
      await readRule37();
      // Rule 37A is asked for the FINANCIAL YEAR, not the month: the supplier
      // has until 30 September following the end of the availment year to file
      // their GSTR-3B, and the client until 30 November to reverse. Failing
      // must not fail the return, same as Rule 37 above.
      await readRule37a();
      // Asked for the PERIOD, not a date: Rule 43 apportions per tax period,
      // and the sixty instalments are counted from the invoice month. Failing
      // must not fail the return, same as Rule 37 above.
      await readRule43();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Computation failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleApprove() {
    if (!clientId || !yearMonth || !result) return;
    setApproving(true);
    try {
      await approveGSTR3B(clientId, toPeriod(yearMonth), result.gstin);
      setFilingStatus("ca_approved");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Approval failed");
    } finally {
      setApproving(false);
    }
  }

  async function handleMarkFiled() {
    if (!clientId || !yearMonth || !arn.trim() || dates.first) return;
    setFiledError(null);
    setFiledSaving(true);
    try {
      setFilingNote(await markGSTR3BFiled(clientId, toPeriod(yearMonth), arn.trim(), filedDate, result?.gstin));
      setFilingStatus("submitted");
      closeFiledModal();
    } catch (e) {
      // Shown in the modal, which is still open and covers the page: the
      // server's sentence (a missing, future or pre-period date) is the thing
      // the CA has to read next to the field it is about.
      setFiledError(e instanceof Error ? e.message : "Failed to mark as filed");
    } finally {
      setFiledSaving(false);
    }
  }

  function closeFiledModal() {
    setShowFiledModal(false);
    setArn("");
    setFiledDate("");
    setFiledError(null);
  }

  async function handleStartDemo() {
    if (!clientId || !yearMonth || !result) return;
    try {
      // The walk-through is addressed by the SAVED return, for the registration this screen built it for.
      const saved = await getGSTR3BReturn(clientId, toPeriod(yearMonth), result.gstin);
      const id = (saved as { id?: string } | null)?.id;
      if (!id) { setError(`No GSTR-3B is saved for ${formatMonthYear(yearMonth)}, so there is nothing to walk through.`); return; }
      setDemo({ id });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start the walk-through.");
    }
  }

  function handleDownload() {
    if (!result || !clientId) return;
    // The registration the RETURN was built for — the server's answer, not the
    // client's primary (GST-17).
    const client = clients.find(c => c.id === clientId);
    const gstin = result.gstin || client?.gstin || "UNKNOWN";
    downloadGSTR3BJSON(result.payload, toPeriod(yearMonth), gstin);
  }

  const w = result?.working;
  // Nothing after the credit is worked out while what the ledger opened with is not recorded: the server's fields are then null (POST-A-998).
  const afterCredit = (paise: number | null) => (paise === null ? "Not worked out" : r(paise));
  const asksForTheLedger = result?.credit_ledger?.opening?.known === false;
  const creditLedger = result && (
    <Gstr3bCreditLedger
      key={`${result.period}|${result.gstin}`}
      clientId={clientId}
      period={result.period}
      gstin={result.gstin}
      ledger={result.credit_ledger}
      onChanged={handleCompute}
    />
  );
  // Is there a Table 11 part in 3.1(a) at all? Every head, because a period can
  // legitimately carry tax with a nil net value (11A at one rate adjusted by
  // 11B at another) and the note is worth showing whenever any of it is there.
  const a11 = w?.advances_11;
  const adv11 = (a11?.taxable_value_paise ?? 0) || (a11?.igst_paise ?? 0)
    || (a11?.cgst_paise ?? 0) || (a11?.sgst_paise ?? 0);
  const statusCfg = filingStatus ? STATUS_CONFIG[filingStatus] : null;

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      {demo && (
        <FilingDemoWizard flow="gstr3b" clientId={clientId} refData={{ return_id: demo.id }} onClose={() => setDemo(null)} />
      )}

      {/* Header */}
      <PageHeader
        back={{ href: "/gst", label: "GST" }}
        title="GSTR-3B Review"
        subtitle="CGST Act Section 39 — Monthly summary return. Due 20th of following month."
      />

      {/* CA Review Banner */}
      <div className="bg-state-attention-surface border border-state-attention-border rounded-lg p-3 flex items-start gap-2">
        <Info className="w-4 h-4 text-state-attention mt-0.5 shrink-0" />
        <p className="text-sm text-state-attention">
          <strong>CA Review Required.</strong> Verify all figures before downloading JSON for portal upload.
          Do not upload to gst.gov.in without CA approval.
        </p>
      </div>

      {/* Selection */}
      <div className="bg-white border border-ps-border rounded-xl p-5 space-y-4 shadow-sm">
        <h2 className="font-semibold text-ps-ink">Select Client & Period</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="sm:col-span-2">
            <label className="block text-sm font-medium text-ps-body mb-1">Client</label>
            <div className="w-full">
              <ClientLookup
                clients={clients}
                value={clientId}
                onChange={(id) => { setClientId(id); setResult(null); setError(null); setRule37(null); setRule43(null); }}
                ariaLabel="Client"
                placeholder="— Select client —"
              />
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-ps-body mb-1">Period</label>
            <Select aria-label="Period"
              value={yearMonth}
              onChange={e => { setYearMonth(e.target.value); setResult(null); setError(null); setRule37(null); setRule43(null); }}
              className="border-ps-border-strong"
            >
              {periodOptions.map(o => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </Select>
          </div>
          <div className="sm:col-span-3">
            <RegistrationPicker
              state={reg}
              id="gstr3b-registration"
              disabled={actionInFlight}
              onChange={() => { setResult(null); setError(null); }}
            />
          </div>
        </div>
        {mayCompute && <Button variant="plain" size="none"
          onClick={handleCompute}
          disabled={actionInFlight || !clientId || !yearMonth}
          className="flex items-center gap-2 px-5 py-2.5 bg-gold hover:bg-gold-hover disabled:bg-ps-disabled text-brand-dark text-sm font-medium rounded-lg transition-colors"
        >
          <Calculator className="w-4 h-4" />
          {loading ? "Computing…" : "Compute GSTR-3B"}
        </Button>}
      </div>

      {error && <Callout tone="problem">{error}</Callout>}
      {/* A read the button starts (POST-A-449): the button keeps its own label, and the place the return will be drawn says
          what is being read, and that the server may be waking up, while the read is out. */}
      {loading && !result && (
        <LoadingRegion label="Computing GSTR-3B from the books" className="bg-white rounded-xl border border-ps-border p-8 text-center" noticeClassName="justify-center text-center">
          <p className="text-sm text-ps-hint">Computing GSTR-3B from the books…</p>
        </LoadingRegion>
      )}
      {filingNote && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed.">
          <span>{filingNote}</span>{" "}
          <button onClick={() => setFilingNote(null)} className="underline">Dismiss</button>
        </Callout>
      )}

      {result && w && (
        <>
          {asksForTheLedger && creditLedger}
          {/* Status row */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              {statusCfg && (
                <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${statusCfg.color}`}>
                  {statusCfg.label}
                </span>
              )}
              {result.validation_warnings.length > 0 && (
                <span className="flex items-center gap-1 text-xs text-state-attention">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  {result.validation_warnings.length} warning{result.validation_warnings.length !== 1 ? "s" : ""}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              {filingStatus === "ca_approved" || filingStatus === "submitted" ? (
                <button
                  onClick={handleDownload}
                  className="flex items-center gap-2 px-4 py-2 bg-gold hover:bg-gold-hover text-brand-dark text-sm font-medium rounded-lg transition-colors"
                >
                  <Download className="w-4 h-4" />
                  Download JSON
                </button>
              ) : null}
              {filingStatus === "ca_approved" && demoFlows.includes("gstr3b") && (
                <button
                  onClick={handleStartDemo}
                  className="flex items-center gap-2 px-4 py-2 border border-state-attention-border text-state-attention hover:bg-state-attention-hover text-sm font-medium rounded-lg transition-colors"
                >
                  Walk through the portal (demo)
                </button>
              )}
              {(filingStatus === "draft" || filingStatus === "validated" || filingStatus === "ca_approved") && permissionsRead && !mayApprove && (
                <span className="text-xs text-ps-label">Approving this return and recording the filing need permission to approve GST returns, so those buttons are not shown to you</span>
              )}
              {filingStatus === "ca_approved" && mayApprove && (
                <button
                  onClick={() => setShowFiledModal(true)}
                  className="flex items-center gap-2 px-4 py-2 bg-ps-muted hover:bg-ps-bg text-ps-body text-sm font-medium rounded-lg transition-colors"
                >
                  <FileCheck className="w-4 h-4" />
                  Mark as Filed
                </button>
              )}
              {(filingStatus === "draft" || filingStatus === "validated") && mayApprove && (
                <Button variant="plain" size="none"
                  onClick={handleApprove}
                  disabled={actionInFlight}
                  className="flex items-center gap-2 px-4 py-2 bg-gold hover:bg-gold-hover disabled:bg-ps-disabled text-brand-dark text-sm font-medium rounded-lg transition-colors"
                >
                  <CheckCircle className="w-4 h-4" />
                  {approving ? "Approving…" : "CA Approve"}
                </Button>
              )}
            </div>
          </div>

          {/* Table 3.1 — Outward Taxable Supplies */}
          <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
              <h3 className="font-semibold text-ps-ink text-sm">
                Table 3.1 — Outward Taxable Supplies
              </h3>
              <p className="text-xs text-ps-label mt-0.5">Net of credit notes, as the form&apos;s first instruction has it.</p>
            </div>
            {/* THE FORM HAS FIVE COLUMNS AND THIS TABLE HAD FOUR (GST-22).
                Without a taxable-value column there was nowhere to put the
                turnover, so the nil-rated/exempt row printed its VALUE under
                the heading "IGST" — a figure in the wrong unit under a
                statutory column name. 3.1(c) and 3.1(e) bear no tax at all;
                what they carry is the value, which is now where the portal
                puts it. */}
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-ps-label uppercase border-b border-ps-border bg-ps-bg">
                  <th className="text-left px-5 py-2.5 font-medium">Supply Type</th>
                  <th className="text-right px-5 py-2.5 font-medium">Taxable value</th>
                  <th className="text-right px-5 py-2.5 font-medium">IGST</th>
                  <th className="text-right px-5 py-2.5 font-medium">CGST</th>
                  <th className="text-right px-5 py-2.5 font-medium">SGST</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-body">
                    (a) Taxable supplies (B2B + B2C + B2CL)
                    {/* OF ROW (a), the part with no invoice behind it (GST-15):
                        GSTR-1 Table 11A received less 11B adjusted. A note under
                        the row, not a row of its own — it is already inside the
                        figures on this line, and a separate row would read as an
                        addition. Shown only when there is one: most clients have
                        no Table 11 at all (Notification 66/2017-Central Tax). */}
                    {adv11 !== 0 && (
                      <span className="block text-3xs text-ps-label mt-0.5">
                        Includes {r(w.advances_11?.taxable_value_paise ?? 0)} of advances —
                        GSTR-1 Table 11A less 11B, taxable on receipt under CGST s.13(2).
                        Declared and payable here, but not in the general ledger: a receipt
                        posts no output-tax leg, so the books-to-ledger check excludes it.
                      </span>
                    )}
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.outward.taxable_value_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.outward.taxable_igst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.outward.taxable_cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.outward.taxable_sgst_paise)}</td>
                </tr>
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-body">
                    (b) Zero-rated supplies (Exports / SEZ)
                    {w.outward.zero_rated_igst_paise > 0 && (
                      <span className="block text-3xs text-ps-label mt-0.5">
                        On payment of tax — IGST Act s.16(4). Refundable under CGST s.54.
                      </span>
                    )}
                  </td>
                  {/* The IGST column carried an em dash whatever the figure was.
                      An export under an LUT or bond (s.16(3)) genuinely
                      carries nil, but one made ON PAYMENT OF TAX (s.16(4))
                      carries real IGST that this return owes and s.54 refunds
                      later — and the em dash said otherwise. */}
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.outward.zero_rated_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">
                    {w.outward.zero_rated_igst_paise > 0 ? r(w.outward.zero_rated_igst_paise) : "—"}
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                </tr>
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-body">(c) Nil-rated / Exempt</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.outward.nil_exempt_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                </tr>
                {/* 3.1(d) — reverse charge. §49(4) with §2(82) puts the tax outside
                    the credit ledger, so it is a cash liability and never turnover.
                    The value is the bills' own, and is a dash from an older
                    server that does not send it, never nil (POST-A-803). */}
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-body">(d) Inward supplies liable to reverse charge</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">
                    {w.rcm_inward.taxable_value_paise === undefined ? "—" : r(w.rcm_inward.taxable_value_paise)}
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.rcm_inward.igst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.rcm_inward.cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.rcm_inward.sgst_paise)}</td>
                </tr>
                {/* 3.1(e) — and it is NOT 3.1(c). Nil-rated and exempt are
                    supplies GST reaches and then charges at nil or relieves
                    under §11; non-GST is outside the levy altogether — §9(1)
                    and §9(2) exclude petroleum and alcoholic liquor for human
                    consumption, and Schedule III puts a further list outside
                    "supply". The engine had no accumulator for it until
                    GST-06, so this row could not exist. */}
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-body">(e) Non-GST outward supplies</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-body">{r(w.outward.non_gst_paise ?? 0)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                </tr>
                <tr className="bg-brand-surface font-semibold">
                  <td className="px-5 py-3 text-brand">
                    Total output tax — rows (a) and (b)
                    {/* (d) is in the table above it and deliberately NOT in
                        this total. §2(82) defines output tax as EXCLUDING tax
                        payable on reverse charge, and §49(4) then bars the
                        credit ledger from discharging it — so reverse-charge
                        tax is always cash, always on top, and adding it here
                        would make this figure the wrong base for the Table 6
                        set-off below. It is carried to the challan panel
                        instead, which is where it is actually paid. */}
                    <span className="block text-3xs font-normal text-ps-label mt-0.5">
                      Reverse charge (d) is excluded — s.2(82) puts it outside output tax,
                      and s.49(4) makes it cash. It is on the challan below.
                    </span>
                  </td>
                  {/* No value total. The portal's 3.1 has none, and summing
                      (a)+(b)+(c)+(e) under a heading that reads "Total Output
                      Tax" would label a turnover as a tax. */}
                  <td className="px-5 py-3 text-right font-mono text-ps-hint">—</td>
                  {/* The IGST total INCLUDES the zero-rated IGST in the row
                      above. It used to be taxable_igst_paise alone, so once
                      that row started printing a real figure — a s.16(4)
                      export made on payment of tax — this line contradicted
                      the line above it and disagreed with the Table 6
                      liability it is set off against. §16(4) tax is owed in
                      THIS return and refunded later under §54; the portal's
                      Table 6.1 includes it, and so does the filing demo's
                      head_liability. */}
                  <td className="px-5 py-3 text-right font-mono text-brand">
                    {r(w.outward.taxable_igst_paise + w.outward.zero_rated_igst_paise)}
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-brand">{r(w.outward.taxable_cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-brand">{r(w.outward.taxable_sgst_paise)}</td>
                </tr>
              </tbody>
            </table>
          </section>

          <OperatorSupplies3b supplies={w.operator_3_1_1} />

          {/* Table 3.2 — OF the supplies already in 3.1(a). Computed by
              gstr3b_computer since the set-off work and served to nobody until
              GST-22, so the portal cross-check a CA is asked about at filing
              time — 3.2 against 3.1(a), and against GSTR-1's B2CL and B2CS —
              could not be made here at all.

              A BREAKDOWN, NEVER AN ADDITION. Every rupee in it is already in
              3.1(a) above; the section says so rather than leaving a reader to
              wonder whether the two tables add up.

              The place of supply is shown as the two-digit state CODE because
              that is what the form takes and what this codebase holds — there
              is no state-code-to-name table anywhere in it, and writing one
              into a screen would be a new vocabulary in the browser with
              nothing on the server to check it against. */}
          {(() => {
            const s32 = w.inter_state_3_2;
            const rows: { kind: string; pos: string; txval: number; iamt: number }[] = [];
            for (const [kind, label] of [
              ["unregistered", "Unregistered persons"],
              ["composition", "Composition taxable persons"],
              ["uin", "UIN holders"],
            ] as const) {
              const byPos = s32?.[kind] ?? {};
              for (const pos of Object.keys(byPos).sort()) {
                rows.push({ kind: label, pos, txval: byPos[pos].txval, iamt: byPos[pos].iamt });
              }
            }
            if (!rows.length) return null;   // nothing to declare is not a table
            return (
              <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
                <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
                  <h3 className="font-semibold text-ps-ink text-sm">
                    Table 3.2 — Inter-state supplies to unregistered persons, composition dealers and UIN holders
                  </h3>
                  <p className="text-xs text-ps-label mt-0.5">
                    Of the supplies already declared in 3.1(a) — a breakdown, not an addition.
                    From the November 2025 return the portal fills it from GSTR-1, GSTR-1A and the IFF, and it
                    cannot be typed over there (GSTN&apos;s advisory of 5 December 2025).
                  </p>
                </div>
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-ps-label uppercase border-b border-ps-border bg-ps-bg">
                      <th className="text-left px-5 py-2.5 font-medium">Recipient</th>
                      <th className="text-left px-5 py-2.5 font-medium">Place of supply (state code)</th>
                      <th className="text-right px-5 py-2.5 font-medium">Taxable value</th>
                      <th className="text-right px-5 py-2.5 font-medium">IGST</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {rows.map((row) => (
                      <tr key={`${row.kind}-${row.pos}`} className="hover:bg-ps-bg">
                        <td className="px-5 py-3 text-ps-body">{row.kind}</td>
                        <td className="px-5 py-3 font-mono text-ps-label">{row.pos}</td>
                        <td className="px-5 py-3 text-right font-mono text-ps-body">{r(row.txval)}</td>
                        <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(row.iamt)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            );
          })()}

          {/* Table 4 — ITC, in the layout the portal has used since 01-09-2022 */}
          <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
              <h3 className="font-semibold text-ps-ink text-sm">Table 4 — Input Tax Credit</h3>
              <p className="text-xs text-ps-label mt-0.5">
                Notification 14/2022 with Circular 170/02/2022-GST. 4(A) is gross — the portal
                populates it from GSTR-2B — and the reversals are declared separately in 4(B).
              </p>
            </div>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-ps-label uppercase border-b border-ps-border bg-ps-bg">
                  <th className="text-left px-5 py-2.5 font-medium">Row</th>
                  <th className="text-right px-5 py-2.5 font-medium">IGST</th>
                  <th className="text-right px-5 py-2.5 font-medium">CGST</th>
                  <th className="text-right px-5 py-2.5 font-medium">SGST</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-body">
                    4(A) ITC available
                    <span className="block text-xs text-ps-hint">All credit availed, including credit reversed below</span>
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.itc.avail_igst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.itc.avail_cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.itc.avail_sgst_paise)}</td>
                </tr>
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-label text-xs">
                    4(B)(1) Reversed — permanent
                    <span className="block text-ps-hint">Rules 38, 42 and 43, and Section 17(5) blocked credit</span>
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.itc_reversal.permanent_paise.igst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.itc_reversal.permanent_paise.cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.itc_reversal.permanent_paise.sgst_paise)}</td>
                </tr>
                <tr className="hover:bg-ps-bg">
                  <td className="px-5 py-3 text-ps-label text-xs">
                    4(B)(2) Reversed — reclaimable later
                    <span className="block text-ps-hint">Rule 37 / 37A and Section 16(2)(b), (c). Comes back through 4(A)(5)</span>
                  </td>
                  <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.itc_reversal.reclaimable_paise.igst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.itc_reversal.reclaimable_paise.cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.itc_reversal.reclaimable_paise.sgst_paise)}</td>
                </tr>
                <tr className="bg-brand-surface font-semibold">
                  <td className="px-5 py-3 text-brand">4(C) Net ITC available</td>
                  <td className="px-5 py-3 text-right font-mono text-brand">{r(w.itc.net_igst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-brand">{r(w.itc.net_cgst_paise)}</td>
                  <td className="px-5 py-3 text-right font-mono text-brand">{r(w.itc.net_sgst_paise)}</td>
                </tr>
              </tbody>
            </table>
            {w.itc_reversal.reasons.length > 0 && (
              <div className="px-5 py-3 border-t border-ps-border bg-ps-bg">
                <p className="text-xs font-medium text-ps-label mb-1.5">What is in 4(B)</p>
                <ul className="space-y-1">
                  {w.itc_reversal.reasons.map((x, i) => (
                    <li key={i} className="text-xs text-ps-label flex items-baseline justify-between gap-4">
                      <span>
                        {x.reason}
                        <span className="ml-2 text-ps-hint">
                          {x.reclaimable ? "4(B)(2)" : "4(B)(1)"}
                        </span>
                      </span>
                      <span className="font-mono shrink-0">
                        {r(x.igst_paise + x.cgst_paise + x.sgst_paise + x.cess_paise)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* Rule 36(4) — the working behind the credit, which the return never
              shows. Computed in apps/api since the engine was written and
              rendered by NOTHING until 11-09-2026: a CA whose claim had been
              trimmed saw only the trimmed figure. s.16(2)(aa) makes the
              supplier's filing decisive, so this is the difference between a
              credit that is safe and one that is not. */}
          {w.rule_36_4 && (
            <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
              <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
                <h3 className="font-semibold text-ps-ink text-sm">
                  Rule 36(4) — books against GSTR-2B
                </h3>
                <p className="text-xs text-ps-label mt-0.5">
                  CGST Rule 36(4) with s.16(2)(aa): credit is available only where the
                  supplier has furnished the invoice and it has reached you in GSTR-2B.
                </p>
              </div>

              {!w.rule_36_4.compared ? (
                /* NOT THE SAME AS "nothing was capped". No 2A is on file, so
                   nothing was compared — and the figures alone cannot tell a
                   CA which of the two it is. Saying so is the whole point of
                   `compared` being a field of its own. */
                <div className="px-5 py-4 bg-state-attention-surface border-b border-state-attention-border">
                  <p className="text-sm text-state-attention font-medium">
                    No GSTR-2B on file for this period — nothing was compared.
                  </p>
                  <p className="text-xs text-state-attention mt-1">
                    The credit below is the purchase register alone. Rule 36(4) has not
                    been applied, which is not the same as it having been applied and
                    found nothing to trim. Upload the period&apos;s GSTR-2B on the
                    client&apos;s GSTR-2B Recon tab to check it.
                  </p>
                </div>
              ) : w.rule_36_4.cap_applied ? (
                <div className="px-5 py-4 bg-state-problem-surface border-b border-state-problem-border">
                  <p className="text-sm text-state-problem font-medium">
                    Credit was trimmed to the GSTR-2B figure.
                  </p>
                  <p className="text-xs text-state-problem mt-1">
                    Your books claim more than suppliers have filed. The difference is
                    not lost — it becomes available in the return for the period in
                    which the supplier files. Chase the supplier, or check the
                    document against the GSTR-2B Recon tab.
                  </p>
                </div>
              ) : (
                <div className="px-5 py-4 bg-state-ready-surface border-b border-state-ready-border">
                  <p className="text-sm text-state-ready font-medium">
                    Books agree with GSTR-2B — no credit withheld.
                  </p>
                </div>
              )}

              <table className="w-full text-sm">
                <thead>
                  <tr className="text-xs text-ps-label uppercase border-b border-ps-border bg-ps-bg">
                    <th className="text-left px-5 py-2.5 font-medium">Measured</th>
                    <th className="text-right px-5 py-2.5 font-medium">IGST</th>
                    <th className="text-right px-5 py-2.5 font-medium">CGST</th>
                    <th className="text-right px-5 py-2.5 font-medium">SGST</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  <tr className="hover:bg-ps-bg">
                    <td className="px-5 py-3 text-ps-body">
                      Per the purchase register
                      <span className="block text-xs text-ps-hint">
                        Before s.17(5) and before any Table 4(B) reversal
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.itc.igst_paise)}</td>
                    <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.itc.cgst_paise)}</td>
                    <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.itc.sgst_paise)}</td>
                  </tr>
                  <tr className="hover:bg-ps-bg">
                    <td className="px-5 py-3 text-ps-body">
                      Per GSTR-2B
                      <span className="block text-xs text-ps-hint">
                        {w.rule_36_4.gstr2a_record_count} document
                        {w.rule_36_4.gstr2a_record_count === 1 ? "" : "s"} on file
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.rule_36_4.gstr2a_igst_paise)}</td>
                    <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.rule_36_4.gstr2a_cgst_paise)}</td>
                    <td className="px-5 py-3 text-right font-mono text-ps-ink">{r(w.rule_36_4.gstr2a_sgst_paise)}</td>
                  </tr>
                  {/* OUTSIDE THE CAP, and the row exists because without it the
                      table above reads as an unexplained excess. Rule 36(4)
                      reaches only invoices the SUPPLIER must furnish under
                      s.37(1); reverse-charge tax is self-assessed on the
                      recipient's own s.31(3)(f) invoice, so GSTR-2B
                      structurally cannot carry it. */}
                  {(w.rule_36_4.self_assessed_igst_paise > 0 ||
                    w.rule_36_4.self_assessed_cgst_paise > 0 ||
                    w.rule_36_4.self_assessed_sgst_paise > 0) && (
                    <tr className="hover:bg-ps-bg bg-ps-surface">
                      <td className="px-5 py-3 text-ps-label text-xs">
                        Of which self-assessed — not capped
                        <span className="block text-ps-hint">
                          Reverse charge under s.9(3)/(4). The recipient pays this tax in cash, so it
                          is not capped here. GSTR-2B carries it only where a registered supplier
                          declared it, and these bills are not compared with GSTR-2B.
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.rule_36_4.self_assessed_igst_paise)}</td>
                      <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.rule_36_4.self_assessed_cgst_paise)}</td>
                      <td className="px-5 py-3 text-right font-mono text-ps-label text-xs">{r(w.rule_36_4.self_assessed_sgst_paise)}</td>
                    </tr>
                  )}
                </tbody>
              </table>

              {/* WHICH DOCUMENTS (GST-19). The table above is a per-head total,
                  and s.16(2)(aa) is a condition on EACH invoice — so a month
                  with one unfiled bill and one over-claimed bill used to net to
                  zero and show nothing here at all. Rendering the list is the
                  half of the finding a CA actually acts on: without it they
                  cross-reference the GSTR-2B Recon tab by hand.

                  The reason sentence is SERVED, never composed here. Which of
                  the five answers applies is a statutory judgement and a second
                  copy of the wording in the browser is how the two come to say
                  different things about one invoice. */}
              {w.rule_36_4.per_document?.applied &&
                w.rule_36_4.per_document.withheld.length > 0 && (
                <div className="border-t border-ps-border">
                  <div className="px-5 py-3 bg-state-problem-surface border-b border-state-problem-border">
                    <p className="text-sm font-medium text-state-problem">
                      {w.rule_36_4.per_document.withheld.length} document
                      {w.rule_36_4.per_document.withheld.length === 1 ? "" : "s"} withheld
                      — {r(w.rule_36_4.per_document.withheld_total_paise)}
                    </p>
                    <p className="text-xs text-ps-body mt-1">
                      s.16(2)(aa) allows the credit only where the supplier has
                      furnished THIS invoice and it has reached you. Each row below
                      says which condition failed, because what to do about it
                      differs: a document GSTR-2B does not carry is a supplier to
                      chase, and one GSTR-2B carries and refuses is a document to
                      check.
                    </p>
                  </div>
                  <ul className="divide-y divide-ps-border">
                    {w.rule_36_4.per_document.withheld.map((d, i) => (
                      <li key={d.document_id ?? `${d.label}-${i}`} className="px-5 py-3">
                        <div className="flex items-start justify-between gap-4">
                          <div className="min-w-0">
                            <p className="text-sm text-ps-ink font-medium truncate">
                              {d.label || "(unnumbered)"}
                              {d.supplier ? (
                                <span className="text-ps-label font-normal"> · {d.supplier}</span>
                              ) : null}
                            </p>
                            <p className="text-xs text-ps-label mt-0.5">{d.reason}</p>
                          </div>
                          <span className="font-mono text-sm text-state-problem whitespace-nowrap">
                            {r(d.withheld_total_paise)}
                          </span>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* NOT WITHHELD, AND NOT SILENT. A bill recorded after the
                  period's GSTR-2B was reconciled was never examined by it, so
                  its absence from the match is not evidence the supplier failed
                  to file — withholding it would cost the client credit they are
                  entitled to, invisibly. The credit stands and the action is to
                  re-reconcile. */}
              {(w.rule_36_4.per_document?.not_assessed?.length ?? 0) > 0 && (
                <div className="px-5 py-3 border-t border-ps-border bg-state-attention-surface">
                  <p className="text-sm font-medium text-state-attention">
                    {w.rule_36_4.per_document.not_assessed.length} bill
                    {w.rule_36_4.per_document.not_assessed.length === 1 ? " was" : "s were"} recorded
                    after this period&apos;s GSTR-2B was reconciled
                  </p>
                  <p className="text-xs text-ps-body mt-1">
                    That reconciliation never looked at{" "}
                    {w.rule_36_4.per_document.not_assessed.length === 1 ? "it" : "them"}, so its
                    silence says nothing about whether the supplier filed. The credit is
                    not withheld. Re-run the GSTR-2B reconciliation for this period to have
                    s.16(2)(aa) asked of{" "}
                    {w.rule_36_4.per_document.not_assessed.length === 1 ? "it" : "them"}.
                  </p>
                  <p className="text-xs text-ps-label mt-1.5">
                    {w.rule_36_4.per_document.not_assessed
                      .map(d => d.label || "(unnumbered)")
                      .join(", ")}
                  </p>
                </div>
              )}

              {/* What the pass could not reach, in the engine's own words. */}
              {(w.rule_36_4.per_document?.notes?.length ?? 0) > 0 && (
                <div className="px-5 py-3 border-t border-ps-border bg-ps-bg">
                  {w.rule_36_4.per_document.notes.map((n, i) => (
                    <p key={i} className="text-xs text-ps-label">{n}</p>
                  ))}
                </div>
              )}
            </section>
          )}

          {/* Table 6 — Net Tax Payable */}
          <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
              <h3 className="font-semibold text-ps-ink text-sm">Table 6 — Net Tax Payable</h3>
              <p className="text-xs text-ps-label mt-0.5">CGST Act Section 49(5) with Rule 88A: IGST credit is spent first, then CGST and SGST credit may each be set against IGST — but never against each other.</p>
            </div>
            {/* The four heads are the SET-OFF result. Reverse-charge tax is not
                in them and cannot be: s.49(4) lets the electronic credit ledger
                pay only "output tax", and s.2(82) defines output tax as
                EXCLUDING "tax payable by him on reverse charge basis". The row
                below carries it, because "Total" here was being read as the
                challan amount and was short by the whole of Table 3.1(d). */}
            <div className="grid grid-cols-4 divide-x divide-ps-border text-center max-sm:grid-cols-2">
              {[
                { label: "IGST", value: w.net_payable.igst_paise, color: "text-ps-ink" },
                { label: "CGST", value: w.net_payable.cgst_paise, color: "text-ps-ink" },
                { label: "SGST", value: w.net_payable.sgst_paise, color: "text-ps-ink" },
                { label: "After set-off", value: w.net_payable.total_paise, color: "text-ps-ink font-bold" },
              ].map(item => (
                <div key={item.label} className="px-4 py-5">
                  <p className="text-xs text-ps-label font-medium mb-1">{item.label}</p>
                  <p className={`text-lg font-semibold font-mono ${item.color}`}>{afterCredit(item.value)}</p>
                </div>
              ))}
            </div>
            <div className="border-t border-ps-border divide-y divide-ps-border">
              <div className="flex items-baseline justify-between px-5 py-3">
                <div>
                  <p className="text-sm text-ps-body">Reverse charge, payable in cash</p>
                  <p className="text-3xs text-ps-label mt-0.5">
                    Table 3.1(d). CGST Act s.49(4) with s.2(82) — the credit ledger cannot pay this.
                  </p>
                </div>
                <p className="text-lg font-semibold font-mono text-ps-ink">{r(w.net_payable.rcm_cash_paise)}</p>
              </div>
              {(w.net_payable.operator_cash_paise ?? 0) > 0 && (
                <div className="flex items-baseline justify-between px-5 py-3">
                  <div>
                    <p className="text-sm text-ps-body">As the e-commerce operator, payable in cash</p>
                    <p className="text-3xs text-ps-label mt-0.5">Table 3.1.1(i). CGST Act s.9(5); no credit pays it (Circular 167/23/2021-GST).</p>
                  </div>
                  <p className="text-lg font-semibold font-mono text-ps-ink">{r(w.net_payable.operator_cash_paise ?? 0)}</p>
                </div>
              )}
              <div className="flex items-baseline justify-between px-5 py-4 bg-brand-surface">
                <div>
                  <p className="text-sm font-semibold text-ps-ink">Total payable in cash</p>
                  <p className="text-3xs text-ps-label mt-0.5">
                    {(w.net_payable.operator_cash_paise ?? 0) > 0
                      ? "This is the challan figure — the set-off result plus the reverse-charge tax and the tax payable as the operator."
                      : "This is the challan figure — the set-off result plus the reverse-charge tax."}
                  </p>
                </div>
                <p className="text-xl font-bold font-mono text-brand">{afterCredit(w.net_payable.challan_total_paise)}</p>
              </div>
            </div>
            {/* A total of zero says nothing about whether credit was exhausted
                or barely touched. Apex, April 2026: nil payable over
                Rs 36,54,961.65 of unused credit. */}
            <div className="px-5 py-3 border-t border-ps-border bg-ps-bg grid grid-cols-3 gap-3 text-center max-sm:grid-cols-1">
              {[
                { label: "Credit available (opening + 4C)", value: w.itc_utilisation.available_paise },
                { label: "Set off against tax", value: w.itc_utilisation.consumed_paise },
                { label: "Carried forward", value: w.itc_utilisation.carried_forward_paise,
                  accent: (w.itc_utilisation.carried_forward_paise ?? 0) > 0 ? "text-brand" : "" },
              ].map(item => (
                <div key={item.label}>
                  <p className="text-2xs text-ps-hint">{item.label}</p>
                  <p className={`text-sm font-semibold font-mono ${item.accent ?? ""}`}>{afterCredit(item.value)}</p>
                </div>
              ))}
            </div>
            {(w.itc_utilisation.carried_forward_paise ?? 0) > 0 && (
              <p className="px-5 pb-3 text-xs text-ps-label">
                The credit held in the ledger exceeded this period&apos;s liability, so
                nothing is payable and the balance carries into the next return. It is
                not a refund.
              </p>
            )}
          </section>

          {/* Rule 37A — the SUPPLIER's default. Reported beside the return and
              never folded into it, same as Rule 37 above, and separately from
              it because they are unrelated rules that share one box. */}
          {reversalPosted && (
            <p role="status" className="text-sm px-4 py-3 rounded-xl border border-state-ready-border bg-state-ready-surface text-state-ready">{reversalPosted}</p>
          )}
          {(rule37a || rule37aError) && (
            <Rule37aPanel clientId={clientId} report={rule37a} error={rule37aError} onRecorded={readRule37a}
              onPrepare={(s) => setReversal({ client_id: clientId, ground: "rule_37a", period: toPeriod(yearMonth),
                supplier_gstin: s.vendor_gstin ?? "", financial_year: rule37a?.financial_year ?? "" })} />
          )}

          {/* Rule 37 — reported beside the return, never folded into it */}
          <OldBooksNote note={rule37?.old_books_note} />
          <OldBooksNote note={rule37?.settled_by_journal_note} />
          <OldBooksNote note={rule37?.shared_out_note} />
          {(rule37 || rule37Error) && (() => {
            if (rule37Error) {
              return (
                <section className="bg-ps-bg border border-ps-border rounded-xl p-4 text-sm text-ps-label">
                  <strong className="text-ps-body">Rule 37 not checked.</strong>{" "}
                  {rule37Error} The figures above are unaffected, but this return has not been
                  checked for suppliers unpaid past 180 days.
                </section>
              );
            }
            // Rule 37(1) puts each reversal in ONE specific return. The bills
            // whose period is this one are what THIS 3B has to carry; earlier
            // ones belonged to a return that has already been filed, and are
            // listed separately rather than silently added here.
            const { due, earlier: overdueEarlier } =
              splitRule37Bills(rule37!.bills, toPeriod(yearMonth));
            const dueTotal = due.reduce((t, b) => t + b.reversal.total_paise, 0);
            const earlierTotal = overdueEarlier.reduce((t, b) => t + b.reversal.total_paise, 0);
            // Rule 37(1) requires the credit back "along with interest payable
            // thereon under section 50", and this panel used to state the tax
            // and stop (GST-28). Summed over the bills THIS return carries,
            // not over every overdue bill: the earlier ones belong to a return
            // already filed and their interest is that return's problem.
            const dueInterest = due.reduce((t, b) => ({
              invoice: t.invoice + (b.interest.from_invoice_date.interest_paise ?? 0),
              reversal: t.reversal === null || b.interest.from_reversal_due_date.interest_paise === null
                ? null : t.reversal + b.interest.from_reversal_due_date.interest_paise,
            }), { invoice: 0, reversal: 0 as number | null });

            if (due.length === 0 && overdueEarlier.length === 0) {
              return (
                <section className="bg-ps-bg border border-ps-border rounded-xl p-4 flex items-start gap-2">
                  <CheckCircle className="w-4 h-4 text-ps-hint mt-0.5 shrink-0" />
                  <p className="text-sm text-ps-label">
                    <strong className="text-ps-body">No Rule 37 reversal due.</strong>{" "}
                    No purchase bill was 180 days unpaid as at {periodEndDate(yearMonth)}.
                  </p>
                </section>
              );
            }

            return (
              <section className="bg-state-attention-surface border border-state-attention-border rounded-xl overflow-hidden">
                <div className="px-5 py-3 border-b border-state-attention-border flex items-start gap-2">
                  <Clock className="w-4 h-4 text-state-attention mt-0.5 shrink-0" />
                  <div>
                    <h3 className="font-semibold text-state-attention text-sm">
                      Rule 37 — credit to reverse in this return
                    </h3>
                    <p className="text-xs text-state-attention mt-0.5">
                      CGST Act Section 16(2) second proviso and Rule 37: credit on a bill the
                      supplier has not been paid for within 180 days is reversed, in Table 4(B)(2).
                      It is reclaimed when the supplier is paid.
                    </p>
                  </div>
                </div>

                {due.length > 0 && (
                  <div className="px-5 py-4">
                    <div className="flex items-baseline justify-between mb-3">
                      <p className="text-sm text-state-attention">
                        <strong>{due.length}</strong> bill{due.length !== 1 ? "s" : ""} crossed 180 days
                        for this period
                      </p>
                      <p className="font-mono font-semibold text-state-attention">{r(dueTotal)}</p>
                    </div>
                    <ul className="space-y-1.5">
                      {due.map(b => (
                        <li key={b.bill_id} className="text-xs text-state-attention flex items-baseline justify-between gap-4">
                          <span>
                            <span className="font-mono">{b.bill_no ?? b.bill_id.slice(0, 8)}</span>
                            <span className="text-state-attention ml-2">
                              {formatDate(b.bill_date)} · {b.days_outstanding} days · {r(b.unpaid_paise)} unpaid
                            </span>
                          </span>
                          <span className="flex items-baseline gap-3 shrink-0">
                            <span className="font-mono">{r(b.reversal.total_paise)}</span>
                            {(b.already_reversed_paise ?? 0) > 0 && <span>{r(b.already_reversed_paise ?? 0)} reversed already</span>}
                            {mayPostReversal && (b.left_to_reverse_paise ?? 0) > 0 && (
                              <button type="button" aria-label={`Prepare the reversal of ${b.bill_no ?? "this bill"}`} className="underline font-medium"
                                onClick={() => setReversal({ client_id: clientId, ground: "rule_37", period: toPeriod(yearMonth), purchase_bill_id: b.bill_id })}>
                                Prepare the reversal
                              </button>
                            )}
                          </span>
                        </li>
                      ))}
                    </ul>

                    {/* §50 interest. Two figures because the rule no longer
                        says which clock, and showing one would over- or
                        under-state a sum the client pays over. */}
                    <div className="mt-4 pt-3 border-t border-state-attention-border">
                      <p className="text-xs text-state-attention font-semibold mb-1.5">
                        Interest under §50(1) on that reversal, to {formatDate(rule37!.as_of)}
                      </p>
                      <div className="grid grid-cols-2 gap-2">
                        <div className="rounded-lg bg-white/70 border border-state-attention-border px-3 py-2">
                          <p className="text-3xs text-state-attention">From the invoice date, as officers have charged it</p>
                          <p className="font-mono text-sm text-state-attention">{r(dueInterest.invoice)}</p>
                        </div>
                        <div className="rounded-lg bg-white/70 border border-state-attention-border px-3 py-2">
                          <p className="text-3xs text-state-attention">From the day after this return&apos;s due date</p>
                          <p className="font-mono text-sm text-state-attention">{dueInterest.reversal === null ? "Not worked out" : r(dueInterest.reversal)}</p>
                        </div>
                      </div>
                      {/* A CAVEAT IS NOT A GAP. These sat in amber-700 —
                          the same ink as the Rule 43 gap list below — so "the
                          rule no longer says which clock" read as a job to do.
                          Slate on white, inside the amber section. */}
                      {rule37!.interest_caveats.length > 0 && (
                        <div className="mt-2 rounded-lg bg-white/70 border border-ps-border px-3 py-2 space-y-1">
                          {rule37!.interest_caveats.map((c, i) => (
                            <p key={i} className="text-2xs text-ps-label">{c}</p>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {overdueEarlier.length > 0 && (
                  <div className="px-5 py-3 border-t border-state-attention-border text-xs text-state-attention">
                    <strong>{overdueEarlier.length}</strong> more bill
                    {overdueEarlier.length !== 1 ? "s" : ""} ({r(earlierTotal)}) crossed 180 days in an
                    earlier period. Rule 37(1) puts those in the return for the period after the one
                    the 180 days expired in — check they were reversed then.
                  </div>
                )}

                <div className="px-5 py-3 bg-state-attention-hover/60 border-t border-state-attention-border text-xs text-state-attention">
                  <strong>Not included in Table 4(B) above.</strong> {PRODUCT_NAME} computes this return
                  from posted books, and no journal has been posted for these reversals — so adding
                  them here would put the return out of step with the ledger and the reconciliation
                  would flag it. Prepare and post the reversal, then compute the return again and it
                  is in 4(B)(2).
                </div>
              </section>
            );
          })()}

          {clientId && yearMonth && <ExemptTurnoverPanel key={`exempt-${clientId}-${yearMonth}`} clientId={clientId} period={toPeriod(yearMonth)} mayRecord={mayCompute}
            onSaved={() => { if (rule43 || rule43Error) void readRule43(); }} />}

          {/* Rule 42 — inputs and input services used partly for exempt supplies (POST-B-093): the CA declares T to T4, the server works it out */}
          {clientId && yearMonth && <Rule42Panel key={`${clientId}-${yearMonth}`} clientId={clientId} period={toPeriod(yearMonth)}
            onPrepare={mayPostReversal ? (heads) => setReversal({ client_id: clientId, ground: "rule_42", period: toPeriod(yearMonth), ...heads }) : undefined} />}

          {/* Rule 43 — the capital-goods twin, and reported the same way */}
          {(rule43 || rule43Error) && (() => {
            if (rule43Error) {
              return (
                <section className="bg-ps-bg border border-ps-border rounded-xl p-4 text-sm text-ps-label">
                  <strong className="text-ps-body">Rule 43 not checked.</strong>{" "}
                  {rule43Error} The figures above are unaffected, but the capital-goods
                  apportionment has not been worked for this period.
                </section>
              );
            }
            const r43 = rule43!;
            const prepareTie = (heads: { igst_paise: number; cgst_paise: number; sgst_paise: number }) =>
              setReversal({ client_id: clientId, ground: "rule_43", period: toPeriod(yearMonth), ...heads });
            const running = r43.assets.filter(a => a.included);
            const unclassified = r43.assets.filter(a => a.use === null);

            // A refusal is not a nil answer. Rule 43(1)(g)'s proviso sends the
            // CA to the last period whose turnover is known, and that is a
            // different period's figures — never substituted here.
            if (r43.refused) {
              return (
                <section className="bg-ps-bg border border-ps-border rounded-xl p-4">
                  <p className="text-sm text-ps-body font-semibold mb-1">
                    Rule 43 could not be worked for this period
                  </p>
                  <p className="text-xs text-ps-label">{r43.refusal}</p>
                  <Rule43ChangedUse working={r43} onPrepare={mayPostReversal ? prepareTie : undefined} />
                  {running.length > 0 && (
                    <p className="text-xs text-ps-label mt-2">
                      {running.length} common capital good{running.length !== 1 ? "s are" : " is"} still
                      inside the five years, carrying {r(r43.common_credit_paise.igst
                        + r43.common_credit_paise.cgst + r43.common_credit_paise.sgst)} of credit.
                    </p>
                  )}
                </section>
              );
            }

            if (r43.assets.length === 0) {
              return null;   // no fixed assets at all — nothing worth a panel
            }

            // A quarterly filer's quarter may owe Te in a month this one does not (POST-A-726 point 9), so "nothing due" waits for
            // both readings too; a reading that could not be computed is not a nil.
            const quarterOwes = r43.quarterly_filer
              ? [r43.quarterly_filer.month_by_month, r43.quarterly_filer.quarter_fraction].some((t) => t.te_total_paise !== 0)
              : false;
            const nothingDue = r43.te_total_paise === 0 && unclassified.length === 0 && !quarterOwes && r43.gaps.length === 0 && (r43.tie_total_paise ?? 0) === 0;
            if (nothingDue) {
              return (
                <section className="bg-ps-bg border border-ps-border rounded-xl p-4 flex items-start gap-2">
                  <CheckCircle className="w-4 h-4 text-ps-hint mt-0.5 shrink-0" />
                  <p className="text-sm text-ps-label">
                    <strong className="text-ps-body">No Rule 43 reversal due.</strong>{" "}
                    {running.length === 0
                      ? "No common capital good is inside its five-year life this period."
                      : "There were no exempt supplies this period, so the exempt share of the instalment is nil."}
                  </p>
                </section>
              );
            }

            return (
              <section className="bg-state-attention-surface border border-state-attention-border rounded-xl overflow-hidden">
                <div className="px-5 py-3 border-b border-state-attention-border flex items-start gap-2">
                  <Clock className="w-4 h-4 text-state-attention mt-0.5 shrink-0" />
                  <div>
                    <h3 className="font-semibold text-state-attention text-sm">
                      Rule 43 — capital goods used partly for exempt supplies
                    </h3>
                    <p className="text-xs text-state-attention mt-0.5">
                      CGST Rule 43: one-sixtieth of the credit on each common capital good,
                      apportioned by exempt turnover, is added back to output tax — every month
                      for five years, per tax head.
                    </p>
                  </div>
                </div>

                {r43.te_total_paise > 0 && (
                  <div className="px-5 py-4">
                    <div className="flex items-baseline justify-between mb-3">
                      <p className="text-sm text-state-attention">
                        <strong>Te</strong> for this period, over {running.length} capital
                        good{running.length !== 1 ? "s" : ""}
                      </p>
                      <p className="font-mono font-semibold text-state-attention">{r(r43.te_total_paise)}</p>
                    </div>
                    <div className="grid grid-cols-3 gap-2 mb-3 max-sm:grid-cols-1">
                      {(["igst", "cgst", "sgst"] as const).map(h => (
                        <div key={h} className="rounded-lg bg-white/70 border border-state-attention-border px-3 py-2">
                          <p className="text-3xs uppercase tracking-wide text-state-attention">{h}</p>
                          <p className="font-mono text-sm text-state-attention">{r(r43.te_paise[h])}</p>
                        </div>
                      ))}
                    </div>
                    {r43.exempt_turnover_paise !== null && r43.total_turnover_paise !== null && (
                      <p className="text-xs text-state-attention">
                        E ÷ F = {r(r43.exempt_turnover_paise)} ÷ {r(r43.total_turnover_paise)}, from{" "}
                        {r43.turnover_source}. Common credit running:{" "}
                        {r(r43.common_credit_paise.igst + r43.common_credit_paise.cgst
                           + r43.common_credit_paise.sgst)} over {r43.useful_life_months} months.
                      </p>
                    )}
                    <ul className="mt-3 space-y-1.5">
                      {running.map(a => (
                        <li key={a.asset_id} className="text-xs text-state-attention flex items-baseline justify-between gap-4">
                          <span>
                            {a.asset_name}
                            <span className="text-state-attention ml-2">
                              instalment {a.period_index} of {r43.useful_life_months}
                            </span>
                          </span>
                          <span className="font-mono shrink-0">
                            {r(a.credit_paise.igst + a.credit_paise.cgst + a.credit_paise.sgst)} credit
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <Rule43ChangedUse working={r43} onPrepare={mayPostReversal ? prepareTie : undefined} />

                {/* The gaps are the point. An unclassified asset is left OUT,
                    so the figure above is understated by whatever it carries —
                    and a CA cannot know that from a number. */}
                {r43.gaps.length > 0 && (
                  <div className="px-5 py-3 border-t border-state-attention-border">
                    <p className="text-xs font-semibold text-state-attention mb-1.5">
                      {r43.gaps.length} asset{r43.gaps.length !== 1 ? "s are" : " is"} not in this
                      working, and should be, or {r43.gaps.length !== 1 ? "have" : "has"} a credit to settle
                    </p>
                    <ul className="space-y-1">
                      {r43.gaps.map((g, i) => (
                        <li key={i} className="text-xs text-state-attention">• {g}</li>
                      ))}
                    </ul>
                    <p className="text-2xs text-state-attention mt-2">
                      Record the use on the asset in the client&apos;s Fixed Assets tab, then
                      recompute.
                    </p>
                  </div>
                )}

                {r43.quarterly_filer && (
                  // POST-A-726 point 9: a quarterly filer is shown both readings of the tax period, with neither chosen.
                  <div className="px-5 py-3 border-t border-state-attention-border bg-white/70" aria-label="Rule 43 for a quarterly filer">
                    <p className="text-xs font-semibold text-ps-body mb-1.5">
                      Quarterly filer, {r43.quarterly_filer.quarter}: Te for the quarter&apos;s three months, read two ways
                    </p>
                    <div className="ps-table-scroll">
                    <table className="w-full text-xs">
                      <tbody>
                        {([["Each month on its own exempt fraction", r43.quarterly_filer.month_by_month],
                           ["Each month on the quarter's exempt fraction", r43.quarterly_filer.quarter_fraction]] as const).map(([label, reading]) => (
                          <tr key={label} className="border-t border-ps-border first:border-t-0">
                            <td className="py-1.5 pr-3 text-ps-body">{label}</td>
                            <td className="py-1.5 text-right font-mono text-ps-body">
                              {reading.te_total_paise === null ? "—" : r(reading.te_total_paise)}
                              {mayPostReversal && (reading.te_total_paise ?? 0) > 0 && reading.te_paise && (
                                // The CA chooses the reading by choosing its button, and the entry goes on the quarter's return.
                                <button type="button" aria-label={`Prepare the reversal: ${label}`} className="block ml-auto mt-1 font-sans underline text-link"
                                  onClick={() => setReversal({ client_id: clientId, ground: "rule_43", period: (r43.quarterly_filer?.months ?? []).at(-1) ?? toPeriod(yearMonth),
                                    igst_paise: reading.te_paise?.igst ?? 0, cgst_paise: reading.te_paise?.cgst ?? 0, sgst_paise: reading.te_paise?.sgst ?? 0 })}>
                                  Prepare the reversal
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    </div>
                    {[r43.quarterly_filer.month_by_month.refusal, r43.quarterly_filer.quarter_fraction.refusal]
                      .filter((x): x is string => Boolean(x))
                      .map((x, i) => <p key={i} className="text-2xs text-state-attention mt-1">{x}</p>)}
                    <p className="text-2xs text-ps-label mt-1.5">{r43.quarterly_filer.note}</p>
                  </div>
                )}

                {r43.caveats.length > 0 && (
                  <div className="px-5 py-3 border-t border-state-attention-border bg-white/70 space-y-1">
                    {r43.caveats.map((c, i) => (
                      <p key={i} className="text-2xs text-ps-label">{c}</p>
                    ))}
                  </div>
                )}

                <div className="px-5 py-3 bg-state-attention-hover/60 border-t border-state-attention-border text-xs text-state-attention">
                  <strong>Not included in Table 4(B) above.</strong> {r43.how_to_declare}
                  {mayPostReversal && r43.te_total_paise > 0 && !r43.quarterly_filer && (
                    <button type="button" className="block mt-1.5 underline font-medium"
                      onClick={() => setReversal({ client_id: clientId, ground: "rule_43", period: toPeriod(yearMonth),
                        igst_paise: r43.te_paise.igst, cgst_paise: r43.te_paise.cgst, sgst_paise: r43.te_paise.sgst })}>
                      Prepare the reversal
                    </button>
                  )}
                </div>
              </section>
            );
          })()}

          {/* THE THREE PARTS OF THE RETURN'S FACE THAT ARE NOT FIGURES (GST-22).
              Table 5.1 (what being late costs), what the bank lines a CA marked
              as carrying GST put on this return, and the rows filed nil because
              nothing here can derive them. All three came back from
              /from-books, `computeGSTR3B` dropped them, and this screen showed
              none of them — while the per-client GST tab showed all three, so
              the two GSTR-3B screens disagreed about how much of the return
              they show. One component, both screens. */}
          <div className="space-y-3">
            {/* The electronic credit ledger this return opened with and leaves
                (gst-06). Every figure and sentence is the server's. */}
            {!asksForTheLedger && creditLedger}
            <Gstr3bFindings
              periodWindow={result.period_window}
              monthsWithout2b={result.months_without_gstr2b}
              lateFiling={result.late_filing}
              reconciliation={result.reconciliation}
              bankLineCaveats={result.bank_line_caveats}
              undeclarableRows={result.undeclarable_rows}
              registrationCaveat={result.registration_caveat}
              gstr1TieOut={result.gstr1_tie_out}
              reverseChargeTiming={result.reverse_charge_timing}
              lateBills={result.late_bills}
              papersBehindTheCredit={result.papers_behind_the_credit}
              distributor={result.distributor}
              importsWaiting={result.imports_waiting}
            />
          </div>

          {/* Validation warnings */}
          {result.validation_warnings.length > 0 && (
            <section className="bg-state-attention-surface border border-state-attention-border rounded-xl p-5">
              <h3 className="font-semibold text-state-attention text-sm mb-3 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4" />
                Validation Warnings ({result.validation_warnings.length})
              </h3>
              <ul className="space-y-2">
                {result.validation_warnings.map((w, i) => (
                  <li key={i} className="text-sm text-state-attention flex items-start gap-2">
                    <ChevronRight className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                    <span>
                      {w.invoice_ref && <span className="font-mono mr-1">[{w.invoice_ref}]</span>}
                      {w.message}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* JSON preview */}
          <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
              <h3 className="font-semibold text-ps-ink text-sm">GSTN Payload Preview</h3>
              <p className="text-xs text-ps-label mt-0.5">
                This is the JSON that will be uploaded to gst.gov.in after CA approval.
              </p>
            </div>
            <pre className="p-5 text-xs font-mono text-ps-label overflow-auto max-h-80 bg-ps-bg">
              {JSON.stringify(result.payload, null, 2)}
            </pre>
          </section>
        </>
      )}

      {/* The refund of unused credit for an exporter or an inverted rate (POST-C-039). It covers whole months and reads the saved returns, so it does not
          wait for this month to be computed. */}
      {clientId && yearMonth && !reg.loading && (
        <RefundPanel key={`refund-${clientId}-${yearMonth}-${reg.choice.gstin ?? ""}`} clientId={clientId} month={yearMonth} gstin={reg.choice.gstin ?? undefined} />
      )}

      {/* Mark as Filed modal */}
      {showFiledModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and
        // its Cancel are held while the filing is being recorded.
        <Modal title="Mark GSTR-3B as Filed" maxWidthClass="max-w-md" onClose={() => { if (!filedSaving) closeFiledModal(); }}
          footer={<>
            <button
              onClick={closeFiledModal}
              disabled={filedSaving}
              className="px-4 py-2 text-sm text-ps-label hover:text-ps-ink border border-ps-border-strong rounded-lg disabled:opacity-50"
            >
              Cancel
            </button>
            <Button variant="plain" size="none"
              onClick={handleMarkFiled}
              disabled={!arn.trim() || !!dates.first || filedSaving}
              className="px-4 py-2 text-sm font-medium bg-state-ready hover:bg-state-ready/90 disabled:opacity-50 text-white rounded-lg"
            >
              {filedSaving ? "Saving…" : "Confirm Filed"}
            </Button>
          </>}>
            <p className="text-sm text-ps-label">
              After uploading the JSON to <strong>gst.gov.in</strong> and receiving the Acknowledgment
              Reference Number (ARN), enter it and the date you filed it below to record the
              filing in {PRODUCT_NAME}.
            </p>
            <div>
              <label className="block text-sm font-medium text-ps-body mb-1">
                ARN (Application Reference Number)
              </label>
              <Input aria-label="ARN (Application Reference Number)"
                type="text"
                value={arn}
                onChange={e => setArn(e.target.value)}
                placeholder="e.g. AA270525XXXXXXXXXX"
                className="border-ps-border-strong font-mono"
              />
            </div>
            <div>
              <label htmlFor="gstr3b-filed-date" className="block text-sm font-medium text-ps-body mb-1">
                Date filed on the portal
              </label>
              <DateInput
                id="gstr3b-filed-date"
                value={filedDate}
                notAfter={todayIstISO()}
                onChange={setFiledDate}
                onStateChange={dates.watch("filedDate", "Date filed", { afterMax: true })}
                className="py-1.5"
              />
              <p className="text-xs text-ps-hint mt-1">
                Required: the date on the portal acknowledgement. Recording a GSTR-3B as
                filed stops new invoices, bills, credit and debit notes and journals being
                dated in that period, and the lock message quotes this date.
              </p>
            </div>
            {filedError && (
              <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
                {filedError}
              </p>
            )}
        </Modal>
      )}
      {reversal && (
        <ItcReversalDialog ask={reversal} onClose={() => setReversal(null)}
          onPosted={(reference, table) => {
            setReversalPosted(`Posted as ${reference}. It is in the reversal register for Table ${table}. Compute the return again to see it there.`);
            const under = reversal.ground;
            setReversal(null);
            if (under === "rule_37") void readRule37();
            if (under === "rule_37a") void readRule37a();
          }} />
      )}
    </div>
  );
}
