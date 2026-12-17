"use client";

/**
 * GSTR-1 Review UI — Invoice classification review, CA approval, JSON download.
 *
 * CGST Act Section 37 — Details of outward supplies. Due the 11th of the
 * following month, or the 13th of the month after the quarter for a QRMP filer.
 * CGST Rule 59(4) — B2CS/B2CL classification threshold.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to any government portal.
 * The Download JSON button produces a file for manual upload to gst.gov.in.
 */

import { useState, useEffect } from "react";
import {
  FileText,
  CheckCircle,
  AlertTriangle,
  Download,
  FileCheck,
  Info,
  Building2,
  Globe,
  Users,
  ReceiptText,
} from "lucide-react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Gstr1Findings, heldOutGaps } from "@/components/gst/Gstr1Findings";
import { Gstr1Amendments } from "@/components/gst/Gstr1Amendments";
import { IffPanel } from "@/components/gst/IffPanel";
import { IrnReturnCheck } from "@/components/gst/IrnReturnCheck";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { RegistrationPicker, useRegistrationChoice } from "@/components/gst/RegistrationPicker";
import { formatPaise } from "@/lib/services/formatting";
import { formatMonthYear, todayIstISO } from "@/lib/dates/format";
import { getSupabaseClient } from "@/lib/supabase/client";
import {
  buildGSTR1,
  approveGSTR1,
  markGSTR1Filed,
  downloadGSTR1JSON,
  getGSTR1Return,
  toPeriod,
  type GSTR1BuildResult,
  type GSTReturnStatus,
} from "@/lib/data/gst";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { PageHeader } from "@/components/ui/page-header";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { selectAll } from "@/lib/supabase/selectAll";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { istToday } from "@/lib/dateMath";
import { usePermissions } from "@/lib/auth/AuthContext";
import { LoadingRegion } from "@/components/ui/skeleton";
import { PRODUCT_NAME } from "@/lib/brand";
// ── Helpers ───────────────────────────────────────────────────────────────────

function r(rupees: number): string {
  return "₹" + rupees.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// The from-books totals arrive in paise. Kept as a SEPARATE function from r()
// above rather than converting at the call site: two units behind one formatter
// name is how a GST figure silently ends up 100x out.
const p = formatPaise;

function buildPeriodOptions() {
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

type ActiveTab = "summary" | "b2b" | "b2cs" | "b2cl" | "cdnr" | "exp" | "hsn" | "json";

// ── Component ─────────────────────────────────────────────────────────────────

export default function GSTR1Page() {
  // CA Approve and Mark as Filed ask `gst` `approve` (a Manager or a Partner) and were drawn to every member, who was
  // refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayApprove = canDo("gst", "approve");
  // Building the return asks `gst` `compute`, which a Reviewer's access does not hold (POST-A-455).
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
  // gst-33: the corrections this period owes (9A / 9C / 10, CGST Act §37) are
  // part of the build by default, so the one file this screen produces is the
  // one to upload. The box is the way to build the return without them.
  const [includeAmendments, setIncludeAmendments] = useState(true);
  const [result, setResult] = useState<GSTR1BuildResult | null>(null);
  const [error, setError] = useState<string | null>(null);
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

  const [activeTab, setActiveTab] = useState<ActiveTab>("summary");

  // CA Approve
  const [approving, setApproving] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = approving || loading;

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

  async function handleBuild() {
    if (!clientId || !yearMonth) return;
    // A GSTIN the client does not hold is refused here, never defaulted to the
    // primary (GST-17).
    if (reg.choice.refused) { setError(reg.choice.refused); return; }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await buildGSTR1(clientId, yearMonth,
                                   { includeAmendments, gstin: reg.choice.gstin });
      setResult(res);
      // from-books raises on anything it will not compute, so a returned
      // result is a validated one; a failure lands in catch below.
      setFilingStatus("validated");
      setActiveTab("summary");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Build failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleApprove() {
    if (!clientId || !yearMonth || !result) return;
    setApproving(true);
    try {
      await approveGSTR1(clientId, toPeriod(yearMonth), result.gstin);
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
      setFilingNote(await markGSTR1Filed(clientId, toPeriod(yearMonth), arn.trim(), filedDate, result?.gstin));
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
      const saved = await getGSTR1Return(clientId, toPeriod(yearMonth), result.gstin);
      const id = (saved as { id?: string } | null)?.id;
      if (!id) { setError(`No GSTR-1 is saved for ${formatMonthYear(yearMonth)}, so there is nothing to walk through.`); return; }
      setDemo({ id });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start the walk-through.");
    }
  }

  function handleDownload() {
    if (!result || !clientId) return;
    // The registration the RETURN was built for, which is what the server
    // reported — not the client's primary, which names the wrong file for a
    // second registration (GST-17).
    const client = clients.find(c => c.id === clientId);
    const gstin = result.gstin || client?.gstin || "UNKNOWN";
    downloadGSTR1JSON(result.payload, toPeriod(yearMonth), gstin);
  }

  const payload = result?.payload as Record<string, unknown> | undefined;
  const statusCfg = filingStatus ? STATUS_CONFIG[filingStatus] : null;
  const b2b = (payload?.b2b ?? []) as unknown[];
  const b2cs = (payload?.b2cs ?? []) as Record<string, unknown>[];
  const b2cl = (payload?.b2cl ?? []) as unknown[];
  const cdnr = (payload?.cdnr ?? []) as unknown[];
  const exp = (payload?.exp ?? []) as unknown[];
  // Table 12 in either shape (POST-A-602): one list until April 2025, then the B2B and B2C tabs, each row marked with its tab.
  const hsnBlock = (payload?.hsn ?? {}) as Record<string, unknown>;
  const hsn = ([["", hsnBlock.data], ["B2B", hsnBlock.hsn_b2b], ["B2C", hsnBlock.hsn_b2c]] as [string, unknown][])
    .flatMap(([tab, rows]) => (Array.isArray(rows) ? rows : [])
      .map((row): Record<string, unknown> => ({ ...(row as Record<string, unknown>), _tab: tab })));
  const hsnSplit = hsn.some((row) => row._tab !== "");

  const TABS: { key: ActiveTab; label: string; count?: number }[] = [
    { key: "summary", label: "Summary" },
    { key: "b2b",     label: "B2B",      count: (b2b as { inv?: unknown[] }[]).reduce((n, g) => n + (g.inv?.length ?? 0), 0) },
    { key: "b2cs",    label: "B2CS",     count: b2cs.length },
    { key: "b2cl",    label: "B2CL",     count: (b2cl as { inv?: unknown[] }[]).reduce((n, g) => n + (g.inv?.length ?? 0), 0) },
    { key: "cdnr",    label: "CDNR",     count: (cdnr as { nt?: unknown[] }[]).reduce((n, g) => n + (g.nt?.length ?? 0), 0) },
    { key: "exp",     label: "Exports",  count: (exp as { inv?: unknown[] }[]).reduce((n, g) => n + (g.inv?.length ?? 0), 0) },
    { key: "hsn",     label: "HSN",      count: hsn.length },
    { key: "json",    label: "JSON" },
  ];

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      {demo && (
        <FilingDemoWizard flow="gstr1" clientId={clientId} refData={{ return_id: demo.id }} onClose={() => setDemo(null)} />
      )}

      {/* Header */}
      <PageHeader
        back={{ href: "/gst", label: "GST" }}
        title="GSTR-1 Review"
        subtitle="CGST Act Section 37 — Details of outward supplies. Due 11th of following month."
      />

      {/* CA Review Banner */}
      <div className="bg-state-attention-surface border border-state-attention-border rounded-lg p-3 flex items-start gap-2">
        <Info className="w-4 h-4 text-state-attention mt-0.5 shrink-0" />
        <p className="text-sm text-state-attention">
          <strong>CA Review Required.</strong> Verify invoice classifications and tax amounts before downloading.
          Maximum 5 MB / 19,000 line items per JSON upload to gst.gov.in.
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
                onChange={(id) => { setClientId(id); setResult(null); setError(null); }}
                ariaLabel="Client"
                placeholder="— Select client —"
              />
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-ps-body mb-1">Period</label>
            <select aria-label="Period"
              value={yearMonth}
              onChange={e => { setYearMonth(e.target.value); setResult(null); setError(null); }}
              className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm focus:ring-2 focus:ring-brand focus:border-brand"
            >
              {periodOptions.map(o => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-3">
            <RegistrationPicker
              state={reg}
              id="gstr1-registration"
              disabled={actionInFlight}
              onChange={() => { setResult(null); setError(null); }}
            />
          </div>
        </div>
        <label className="flex items-start gap-2 text-sm text-ps-body">
          <input
            type="checkbox"
            checked={includeAmendments}
            onChange={e => { setIncludeAmendments(e.target.checked); setResult(null); setError(null); }}
            className="mt-0.5"
          />
          <span>
            <strong>Include the amendments this period owes.</strong>{" "}
            Corrections to returns already filed are declared in this return&apos;s
            amendment tables (CGST Act §37), so this is the one file to upload.
            Untick to build the return without them.
          </span>
        </label>
        {mayCompute && (
          <Button variant="plain" size="none"
            onClick={handleBuild}
            disabled={actionInFlight || !clientId || !yearMonth}
            className="flex items-center gap-2 px-5 py-2.5 bg-gold hover:bg-gold-hover disabled:bg-ps-disabled text-brand-dark text-sm font-medium rounded-lg transition-colors"
          >
            <FileText className="w-4 h-4" />
            {loading ? "Building…" : "Build GSTR-1"}
          </Button>
        )}
        {permissionsRead && !mayCompute && (
          <p className="text-xs text-ps-label">
            Building a return from the books needs permission to compute GST returns, so the button is not shown to you.
          </p>
        )}
      </div>

      {error && <Callout tone="problem">{error}</Callout>}
      {/* A read the button starts (POST-A-449): the button keeps its own label, and the place the return will be drawn says
          what is being read, and that the server may be waking up, while the read is out. */}
      {loading && !result && (
        <LoadingRegion label="Building GSTR-1 from the books" className="bg-white rounded-xl border border-ps-border p-8 text-center" noticeClassName="justify-center text-center">
          <p className="text-sm text-ps-hint">Building GSTR-1 from the books…</p>
        </LoadingRegion>
      )}
      {filingNote && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed.">
          <span>{filingNote}</span>{" "}
          <button onClick={() => setFilingNote(null)} className="underline">Dismiss</button>
        </Callout>
      )}

      {result && (
        <>
          {/* Status + Actions row */}
          <div className="flex items-center justify-between flex-wrap gap-3">
            <div className="flex items-center gap-3 flex-wrap">
              {statusCfg && (
                <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${statusCfg.color}`}>
                  {statusCfg.label}
                </span>
              )}
              <span className="text-sm text-ps-label">
                <strong>{result.invoice_count}</strong> invoices
                · Taxable <strong>{p(result.taxable_total_paise)}</strong>
                · Tax <strong>{p(result.tax_total_paise)}</strong>
              </span>
              {result.validation_errors.length > 0 && (
                <span className="flex items-center gap-1 text-xs text-state-problem font-medium">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  {result.validation_errors.length} error{result.validation_errors.length !== 1 ? "s" : ""}
                </span>
              )}
              {heldOutGaps(result.payload_gaps).length > 0 && (
                <span className="flex items-center gap-1 text-xs text-state-problem font-medium">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  {heldOutGaps(result.payload_gaps).length} not declared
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
              {(filingStatus === "ca_approved" || filingStatus === "submitted") && (
                <button
                  onClick={handleDownload}
                  className="flex items-center gap-2 px-4 py-2 bg-gold hover:bg-gold-hover text-brand-dark text-sm font-medium rounded-lg transition-colors"
                >
                  <Download className="w-4 h-4" />
                  Download JSON
                </button>
              )}
              {filingStatus === "ca_approved" && demoFlows.includes("gstr1") && (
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

          {/* What the build did about the amendment tables, with the count of
              what it added (gst-33). Renders nothing when the server sent no
              block — absent is unknown, never "none added". */}
          <Gstr1Amendments block={result.amendments} />

          {/* The hard-errors panel lived here. From-books validates before it
              computes and raises 422, so an error never arrives as part of a
              result — it surfaces through the page's error banner instead. */}

          {/* Tabs */}
          <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="flex border-b border-ps-border overflow-x-auto ps-tabs">
              {TABS.map(tab => (
                <button
                  key={tab.key}
                  onClick={() => setActiveTab(tab.key)}
                  className={`flex items-center gap-1.5 px-4 py-3 text-sm font-medium whitespace-nowrap transition-colors border-b-2 ${
                    activeTab === tab.key
                      ? "border-brand text-brand"
                      : "border-transparent text-ps-label hover:text-ps-body"
                  }`}
                >
                  {tab.label}
                  {tab.count !== undefined && tab.count > 0 && (
                    <span className={`text-xs px-1.5 py-0.5 rounded-full ${
                      activeTab === tab.key ? "bg-brand-surface text-brand" : "bg-ps-muted text-ps-label"
                    }`}>
                      {tab.count}
                    </span>
                  )}
                </button>
              ))}
            </div>

            <div className="p-0">
              {/* Summary tab */}
              {activeTab === "summary" && (
                <div className="p-5 space-y-4">
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                    {[
                      { icon: Building2, label: "B2B Invoices",    value: result.summary.counts.b2b ?? 0,                    color: "text-brand" },
                      { icon: Users,     label: "B2CS Groups",     value: result.summary.counts.b2cs_rate_groups ?? 0,       color: "text-brand" },
                      { icon: Globe,     label: "B2CL Invoices",   value: result.summary.counts.b2cl ?? 0,                   color: "text-brand" },
                      { icon: ReceiptText, label: "Credit Notes",  value: (result.summary.counts.credit_notes_registered ?? 0) + (result.summary.counts.credit_notes_unregistered ?? 0), color: "text-brand" },
                    ].map(item => (
                      <div key={item.label} className="bg-ps-bg rounded-lg p-4">
                        <item.icon className={`w-5 h-5 ${item.color} mb-2`} />
                        <p className="text-2xl font-bold text-ps-ink">{item.value}</p>
                        <p className="text-xs text-ps-label mt-0.5">{item.label}</p>
                      </div>
                    ))}
                  </div>
                  <div className="ps-table-scroll">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                          <th className="text-left py-2 font-medium">Tax Type</th>
                          <th className="text-right py-2 font-medium">Amount</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {[
                          { label: "Taxable Value", value: result.summary.totals_rupees.taxable ?? 0 },
                          { label: "CGST",  value: result.summary.totals_rupees.cgst ?? 0 },
                          { label: "SGST",  value: result.summary.totals_rupees.sgst ?? 0 },
                          { label: "IGST",  value: result.summary.totals_rupees.igst ?? 0 },
                        ].map(row => (
                          <tr key={row.label} className="hover:bg-ps-bg">
                            <td className="py-2.5 text-ps-body">{row.label}</td>
                            <td className="py-2.5 text-right font-mono text-ps-ink">{r(row.value)}</td>
                          </tr>
                        ))}
                        <tr className="font-semibold bg-brand-surface">
                          <td className="py-2.5 text-brand">Total Tax</td>
                          <td className="py-2.5 text-right font-mono text-brand">{p(result.tax_total_paise)}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                  {/* WHAT THIS RETURN LEAVES OUT, GETS WRONG, OR IS UNSURE
                      ABOUT — moved into components/gst/Gstr1Findings so the
                      CLIENT workspace's Compute-from-Books panel renders the
                      same three lists. It rendered none of them (GST-16), so
                      one computed return looked clean from inside a client and
                      carried errors from here. The ORDER is load-bearing and
                      the component says why. */}
                  <Gstr1Findings
                    errors={result.validation_errors}
                    warnings={result.validation_warnings}
                    gaps={result.payload_gaps}
                    coverage={result.table_13_coverage}
                  />
                  {/* THE INVOICE FURNISHING FACILITY (GST-11), the same panel
                      the client workspace renders. It shows nothing for a
                      monthly filer. `period_window` had to be CARRIED through
                      `buildGSTR1` for this to be possible at all — it was
                      dropped on the way, GST-22's shape on the 3B side. */}
                  <IffPanel
                    clientId={clientId}
                    months={result.period_window?.months ?? []}
                    isQuarter={result.period_window?.frequency === "quarterly"}
                    gstin={result.gstin}
                  />
                  {/* The period's live IRN records against the invoices this return declares (POST-A-066), for the
                      registration the return was built for. */}
                  <IrnReturnCheck clientId={clientId} yearMonth={yearMonth} gstin={result.gstin} />
                </div>
              )}

              {/* B2B tab */}
              {activeTab === "b2b" && (
                <div className="overflow-x-auto">
                  {(b2b as { ctin: string; inv: Record<string, unknown>[] }[]).length === 0 ? (
                    <p className="p-4 sm:p-6 text-sm text-ps-hint text-center">No B2B invoices for this period.</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr className="text-xs text-ps-label">
                          <th className="text-left px-4 py-2.5 font-medium">Receiver GSTIN</th>
                          <th className="text-left px-4 py-2.5 font-medium">Invoice No.</th>
                          <th className="text-left px-4 py-2.5 font-medium">Date</th>
                          <th className="text-left px-4 py-2.5 font-medium">POS</th>
                          <th className="text-right px-4 py-2.5 font-medium">Taxable</th>
                          <th className="text-right px-4 py-2.5 font-medium">Rate%</th>
                          <th className="text-right px-4 py-2.5 font-medium">Tax</th>
                          <th className="text-center px-4 py-2.5 font-medium">RCM</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {(b2b as { ctin: string; inv: Record<string, unknown>[] }[]).flatMap(g =>
                          g.inv.map((inv, i) => {
                            const itm = ((inv.itms as Record<string, unknown>[])?.[0]?.itm_det as Record<string, unknown>) ?? {};
                            const taxTotal = ((itm.iamt as number) ?? 0) + ((itm.camt as number) ?? 0) + ((itm.samt as number) ?? 0);
                            return (
                              <tr key={`${g.ctin}-${i}`} className="hover:bg-ps-bg">
                                <td className="px-4 py-2.5 font-mono text-xs text-ps-label">{g.ctin}</td>
                                <td className="px-4 py-2.5 font-mono text-xs text-ps-ink">{inv.inum as string}</td>
                                <td className="px-4 py-2.5 text-xs text-ps-label">{inv.idt as string}</td>
                                <td className="px-4 py-2.5 text-xs text-ps-label">{inv.pos as string}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(itm.txval as number ?? 0)}</td>
                                <td className="px-4 py-2.5 text-right text-xs text-ps-label">{itm.rt as number ?? 0}%</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(taxTotal)}</td>
                                <td className="px-4 py-2.5 text-center text-xs">{inv.rchrg as string}</td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* B2CS tab */}
              {activeTab === "b2cs" && (
                <div className="overflow-x-auto">
                  {b2cs.length === 0 ? (
                    <p className="p-4 sm:p-6 text-sm text-ps-hint text-center">No B2CS entries for this period.</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr className="text-xs text-ps-label">
                          <th className="text-left px-4 py-2.5 font-medium">Supply Type</th>
                          <th className="text-left px-4 py-2.5 font-medium">Rate%</th>
                          <th className="text-left px-4 py-2.5 font-medium">POS</th>
                          <th className="text-right px-4 py-2.5 font-medium">Taxable</th>
                          <th className="text-right px-4 py-2.5 font-medium">IGST</th>
                          <th className="text-right px-4 py-2.5 font-medium">CGST</th>
                          <th className="text-right px-4 py-2.5 font-medium">SGST</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {b2cs.map((row, i) => {
                          // "sply_ty" is the GSTN key. "sply_tp" was this
                          // codebase's misspelling, and a GSTR-1 saved before
                          // the fix still carries it — so a stored return
                          // renders instead of showing a blank chip.
                          const supplyType = (row.sply_ty ?? row.sply_tp) as string | undefined;
                          return (
                          <tr key={i} className="hover:bg-ps-bg">
                            <td className="px-4 py-2.5">
                              <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                                supplyType === "INTER" ? "bg-brand-surface text-brand" : "bg-ps-muted text-ps-label"
                              }`}>
                                {supplyType ?? "—"}
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-sm text-ps-label">{row.rt as number}%</td>
                            <td className="px-4 py-2.5 text-sm text-ps-label">{row.pos as string}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-sm">{r(row.txval as number)}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-sm">{r(row.iamt as number)}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-sm">{r(row.camt as number)}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-sm">{r(row.samt as number)}</td>
                          </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* B2CL tab */}
              {activeTab === "b2cl" && (
                <div className="overflow-x-auto">
                  {(b2cl as { pos: string; inv: Record<string, unknown>[] }[]).length === 0 ? (
                    <p className="p-4 sm:p-6 text-sm text-ps-hint text-center">
                      No B2CL invoices. B2CL applies to inter-state supplies to unregistered
                      persons where the INVOICE VALUE exceeds ₹1 lakh — CGST Rule 59(4), as
                      substituted by Notification 12/2024-Central Tax with effect from
                      1 August 2024. Invoices dated before that are tested against the old
                      ₹2.5 lakh limit.
                    </p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr className="text-xs text-ps-label">
                          <th className="text-left px-4 py-2.5 font-medium">POS</th>
                          <th className="text-left px-4 py-2.5 font-medium">Invoice No.</th>
                          <th className="text-left px-4 py-2.5 font-medium">Date</th>
                          <th className="text-right px-4 py-2.5 font-medium">Invoice Value</th>
                          <th className="text-right px-4 py-2.5 font-medium">Taxable</th>
                          <th className="text-right px-4 py-2.5 font-medium">Rate%</th>
                          <th className="text-right px-4 py-2.5 font-medium">IGST</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {(b2cl as { pos: string; inv: Record<string, unknown>[] }[]).flatMap(g =>
                          g.inv.map((inv, i) => {
                            const itm = ((inv.itms as Record<string, unknown>[])?.[0]?.itm_det as Record<string, unknown>) ?? {};
                            return (
                              <tr key={`${g.pos}-${i}`} className="hover:bg-ps-bg">
                                <td className="px-4 py-2.5 text-xs text-ps-label">{g.pos}</td>
                                <td className="px-4 py-2.5 font-mono text-xs text-ps-ink">{inv.inum as string}</td>
                                <td className="px-4 py-2.5 text-xs text-ps-label">{inv.idt as string}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(inv.val as number)}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(itm.txval as number ?? 0)}</td>
                                <td className="px-4 py-2.5 text-right text-xs text-ps-label">{itm.rt as number ?? 0}%</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(itm.iamt as number ?? 0)}</td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* CDNR tab */}
              {activeTab === "cdnr" && (
                <div className="overflow-x-auto">
                  {(cdnr as { ctin: string; nt: Record<string, unknown>[] }[]).length === 0 ? (
                    <p className="p-4 sm:p-6 text-sm text-ps-hint text-center">No credit/debit notes to registered buyers.</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr className="text-xs text-ps-label">
                          <th className="text-left px-4 py-2.5 font-medium">Receiver GSTIN</th>
                          <th className="text-left px-4 py-2.5 font-medium">Type</th>
                          <th className="text-left px-4 py-2.5 font-medium">Note No.</th>
                          <th className="text-left px-4 py-2.5 font-medium">Date</th>
                          <th className="text-right px-4 py-2.5 font-medium">Note Value</th>
                          <th className="text-right px-4 py-2.5 font-medium">Taxable</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {(cdnr as { ctin: string; nt: Record<string, unknown>[] }[]).flatMap(g =>
                          g.nt.map((nt, i) => {
                            const itm = ((nt.itms as Record<string, unknown>[])?.[0]?.itm_det as Record<string, unknown>) ?? {};
                            return (
                              <tr key={`${g.ctin}-${i}`} className="hover:bg-ps-bg">
                                <td className="px-4 py-2.5 font-mono text-xs text-ps-label">{g.ctin}</td>
                                <td className="px-4 py-2.5">
                                  <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                                    nt.ntty === "C" ? "bg-ps-muted text-ps-body" : "bg-brand-surface text-brand"
                                  }`}>
                                    {nt.ntty === "C" ? "Credit" : "Debit"}
                                  </span>
                                </td>
                                <td className="px-4 py-2.5 font-mono text-xs text-ps-ink">{nt.nt_num as string}</td>
                                <td className="px-4 py-2.5 text-xs text-ps-label">{nt.nt_dt as string}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(nt.val as number)}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(itm.txval as number ?? 0)}</td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* Exports tab */}
              {activeTab === "exp" && (
                <div className="overflow-x-auto">
                  {(exp as { exp_typ: string; inv: Record<string, unknown>[] }[]).length === 0 ? (
                    <p className="p-4 sm:p-6 text-sm text-ps-hint text-center">No export invoices for this period.</p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr className="text-xs text-ps-label">
                          <th className="text-left px-4 py-2.5 font-medium">Type</th>
                          <th className="text-left px-4 py-2.5 font-medium">Invoice No.</th>
                          <th className="text-left px-4 py-2.5 font-medium">Date</th>
                          <th className="text-right px-4 py-2.5 font-medium">Invoice Value</th>
                          <th className="text-right px-4 py-2.5 font-medium">Taxable</th>
                          <th className="text-right px-4 py-2.5 font-medium">IGST</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {(exp as { exp_typ: string; inv: Record<string, unknown>[] }[]).flatMap(g =>
                          g.inv.map((inv, i) => {
                            const itm = ((inv.itms as Record<string, unknown>[])?.[0]?.itm_det as Record<string, unknown>) ?? {};
                            return (
                              <tr key={`${g.exp_typ}-${i}`} className="hover:bg-ps-bg">
                                <td className="px-4 py-2.5">
                                  <span className="text-xs px-2 py-0.5 rounded-full bg-ps-muted text-ps-body font-medium">
                                    {g.exp_typ}
                                  </span>
                                </td>
                                <td className="px-4 py-2.5 font-mono text-xs text-ps-ink">{inv.inum as string}</td>
                                <td className="px-4 py-2.5 text-xs text-ps-label">{inv.idt as string}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(inv.val as number)}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(itm.txval as number ?? 0)}</td>
                                <td className="px-4 py-2.5 text-right font-mono text-xs">{r(itm.iamt as number ?? 0)}</td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* HSN tab */}
              {activeTab === "hsn" && (
                <div className="overflow-x-auto">
                  {hsn.length === 0 ? (
                    <p className="p-4 sm:p-6 text-sm text-ps-hint text-center">
                      No HSN summary. Add HSN/SAC codes to invoice line items for Table 12.
                    </p>
                  ) : (
                    <table className="w-full text-sm">
                      <thead className="bg-ps-bg border-b border-ps-border">
                        <tr className="text-xs text-ps-label">
                          {hsnSplit && <th className="text-left px-4 py-2.5 font-medium">Tab</th>}
                          <th className="text-left px-4 py-2.5 font-medium">HSN/SAC</th>
                          <th className="text-left px-4 py-2.5 font-medium">Description</th>
                          <th className="text-right px-4 py-2.5 font-medium">Rate</th>
                          <th className="text-right px-4 py-2.5 font-medium">Qty</th>
                          <th className="text-right px-4 py-2.5 font-medium">Taxable</th>
                          <th className="text-right px-4 py-2.5 font-medium">IGST</th>
                          <th className="text-right px-4 py-2.5 font-medium">CGST</th>
                          <th className="text-right px-4 py-2.5 font-medium">SGST</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {hsn.map((row, i) => (
                          <tr key={i} className="hover:bg-ps-bg">
                            {hsnSplit && <td className="px-4 py-2.5 text-xs text-ps-label">{row._tab as string}</td>}
                            <td className="px-4 py-2.5 font-mono text-xs font-semibold text-ps-body">{row.hsn_sc as string}</td>
                            <td className="px-4 py-2.5 text-xs text-ps-label">{(row.user_desc ?? row.desc) as string}</td>
                            <td className="px-4 py-2.5 text-right text-xs text-ps-label">{typeof row.rt === "number" ? `${row.rt}%` : "—"}</td>
                            <td className="px-4 py-2.5 text-right text-xs text-ps-label">{(row.qty as number).toFixed(2)} {row.uqc as string}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-xs">{r(row.txval as number)}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-xs">{r(row.iamt as number)}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-xs">{r(row.camt as number)}</td>
                            <td className="px-4 py-2.5 text-right font-mono text-xs">{r(row.samt as number)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* JSON Preview tab */}
              {activeTab === "json" && (
                <div>
                  <div className="px-4 py-3 bg-ps-bg border-b border-ps-border flex items-center justify-between">
                    <p className="text-xs text-ps-label">
                      GSTN-compatible payload. This JSON is uploaded to gst.gov.in after CA approval.
                      Max 5 MB / 19,000 line items per upload.
                    </p>
                  </div>
                  <pre className="p-5 text-xs font-mono text-ps-label overflow-auto max-h-96 bg-ps-bg">
                    {JSON.stringify(result.payload, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          </div>
        </>
      )}

      {/* Mark as Filed modal */}
      {showFiledModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and
        // its Cancel are held while the filing is being recorded.
        <Modal title="Mark GSTR-1 as Filed" maxWidthClass="max-w-md" onClose={() => { if (!filedSaving) closeFiledModal(); }}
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
              After uploading the JSON to <strong>gst.gov.in</strong> and receiving the ARN,
              enter it and the date you filed it below to record the filing in {PRODUCT_NAME}.
            </p>
            <div>
              <label className="block text-sm font-medium text-ps-body mb-1">
                ARN (Acknowledgment Reference Number)
              </label>
              <input aria-label="ARN (Acknowledgment Reference Number)"
                type="text"
                value={arn}
                onChange={e => setArn(e.target.value)}
                placeholder="e.g. AA270525XXXXXXXXXX"
                className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm font-mono focus:ring-2 focus:ring-brand"
              />
            </div>
            <div>
              <label htmlFor="gstr1-filed-date" className="block text-sm font-medium text-ps-body mb-1">
                Date filed on the portal
              </label>
              <DateInput
                id="gstr1-filed-date"
                value={filedDate}
                notAfter={todayIstISO()}
                onChange={setFiledDate}
                onStateChange={dates.watch("filedDate", "Date filed", { afterMax: true })}
                className="w-full"
              />
              <p className="text-xs text-ps-hint mt-1">
                Required: the date on the portal acknowledgement. Recording a GSTR-1 as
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
    </div>
  );
}
