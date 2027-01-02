"use client";

import { Suspense } from "react";
import { useFirstRead } from "@/lib/loading/firstRead";
import { useState, useEffect, useMemo, useCallback } from "react";
import { useSearchParams } from "next/navigation";
import {
  Calendar, AlertTriangle, Clock, CheckCircle, FileText,
  ExternalLink, Users,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { MarkFiledModal } from "@/components/compliance/MarkFiledModal";
import { WhoDoesThisModal } from "@/components/compliance/WhoDoesThisModal";
import { ReopenObligationModal } from "@/components/compliance/ReopenObligationModal";
import { NO_TAX_DEDUCTED_STATEMENT_TYPES, NO_TAX_DEDUCTED_TYPES, ObligationRequiredModal, taxTaken } from "@/components/compliance/ObligationRequiredModal";
import Link from "next/link";
import { formatDate } from "@/lib/services/formatting";
import { addDaysISO } from "@/lib/sales/dateMath";
import { todayIstISO } from "@/lib/dates/format";
import { isOverdue, isUpcoming } from "@/lib/compliance/overdue";
import { isPayrollDeposit } from "@/lib/compliance/calendarGroups";
import { describeFilingOutcome } from "@/lib/compliance/filingOutcome";
import { formatRangeLabel } from "@/lib/dates/periods";
import { getComplianceCalendar, getObligationNames, getReopenRule, markFiled as markObligationFiled, obligationName, reopenObligation, setObligationRequired } from "@/lib/data/compliance";
import type { ReopenRule } from "@/lib/data/compliance";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { ComplianceEntry } from "@/lib/data/compliance";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import { useToast } from "@/components/ui/use-toast";
import { Skeleton, DashboardSkeleton, TableSkeleton, LoadingRegion } from "@/components/ui/skeleton";
import { ExpiringEwayBills } from "@/components/gst/ExpiringEwayBills";
import { MissingIrnPanel } from "@/components/gst/MissingIrnPanel";
import { GstFilingBarPanel } from "@/components/gst/GstFilingBarPanel";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { statusWords } from "@/lib/text/statusWords";
import { usePaintedList } from "@/lib/cache/paintedList";
import { PaintedListNote } from "@/components/ui/painted-list-note";

// ─── Who prepares and who reviews (POST-A-206) ─────────────────────────────
const UNASSIGNED = "__unassigned__";

function personLabel(id: string | null | undefined, name: string | null | undefined): string {
  if (!id) return "Not assigned";
  return name ?? "A member the server could not name";
}

// ─── Type filter mapping ───────────────────────────────────────────────────
// URL param → compliance_type predicate. TDS and MCA use prefix matching because
// the DB stores subtypes (TDS24Q, TDS26Q, MCA_AOC4, MCA_MGT7).
function matchesUrlType(complianceType: string, urlType: string): boolean {
  if (urlType === "TDS") return complianceType.startsWith("TDS") || complianceType === "TCS_RETURN";
  if (urlType === "MCA") return complianceType.startsWith("MCA");
  // The three monthly payroll DEPOSITS — EPF, ESI and salary TDS — asked of the one
  // rule the calendar names them by. A deposit of non-salary TDS ends the same way and
  // is owed by a TDS engagement, so it is not payroll; the "TDS" group finds it by its
  // prefix. TDS_SALARY_DEPOSIT is deliberately caught by the "TDS" group as well: it
  // genuinely is TDS, and a CA filtering to TDS should see what they owe as well as
  // what they file.
  if (urlType === "PAYROLL") return isPayrollDeposit(complianceType);
  return complianceType === urlType;
}

const TYPE_LABELS: Record<string, string> = {
  GSTR1:  "GSTR-1",
  GSTR3B: "GSTR-3B",
  ITR:    "Income Tax",
  TDS:    "TDS",
  MCA:    "MCA",
  PAYROLL: "Payroll deposits",
};

/** "Acme Traders — GSTR-3B, 1 Jun 2026 – 30 Jun 2026": which obligation the
 *  prompt is about, so a CA marking one of thirty rows can see it is the right
 *  one. Display only — the period comes off the row. */
function obligationLabel(r: ComplianceEntry, clientMap: Record<string, string>, names: Record<string, string>): string {
  const who = clientMap[r.client_id] ?? "This client";
  const what = obligationName(names, r.compliance_type);
  return `${who} — ${what}, ${formatRangeLabel(r.period_start, r.period_end)}`;
}

interface EmptyStateCopy { title: string; desc: string }
const TYPE_EMPTY_STATES: Record<string, EmptyStateCopy> = {
  GSTR1:  { title: "No GSTR-1 deadlines found",      desc: "Create a client and add a GSTR-1 compliance obligation to begin tracking filings." },
  GSTR3B: { title: "No GSTR-3B deadlines found",     desc: "Create a client and add a GSTR-3B compliance obligation." },
  ITR:    { title: "No Income Tax deadlines found",   desc: "Create a client and add an Income Tax compliance obligation." },
  TDS:    { title: "No TDS deadlines found",          desc: "Create a client and add a TDS compliance obligation." },
  MCA:    { title: "No MCA deadlines found",          desc: "Create a client and add an MCA compliance obligation." },
  PAYROLL: { title: "No payroll deposits found",      desc: "Payroll deposits — EPF, ESI and salary TDS — are generated for a client with a payroll engagement." },
};

// ─── Styling ───────────────────────────────────────────────────────────────
const FILING_STATUS_COLORS: Record<string, string> = {
  pending:     "bg-state-attention-surface text-state-attention",
  in_progress: "bg-state-working-surface text-state-working",
  filed:       "bg-state-ready-surface text-state-ready",
  overdue:     "bg-state-problem-surface text-state-problem",
  na:          "bg-ps-muted text-ps-label",
};

// TDS27Q is here so a firm that HAS non-resident payees can filter to it. The
// "TDS" group filter above already catches it by prefix, so a firm that has
// none never sees the option and never sees an empty row for it either.
// EPF/ESI/TDS_SALARY are the monthly payroll DEPOSITS (Employees' Provident Funds Scheme, 2026
// paras 24(2)(ix) and 28(3), ESI Regulations reg. 19 (31 before 21-11-2026), IT Act Rule 30(2)). They were computed by
// services/compliance_engine.payroll_deposit_due_dates from the day the payroll
// module was built and reached no calendar until the generator started emitting
// them — three authorities owed money every month, on two different dates,
// nowhere on this screen.
const ALL_TYPES = ["GSTR1", "GSTR3B", "GSTR9", "ITR", "ITR_E_VERIFICATION", "TDS24Q", "TDS26Q", "TDS27Q", "TDS_CHALLAN_STATEMENT", "ADVANCE_TAX", "MCA_AOC4", "MCA_MGT7", "LLP_FORM_11", "LLP_FORM_8", "EPF_DEPOSIT", "ESI_DEPOSIT", "ESI_FORM_8B", "LABOUR_ANNUAL_RETURN", "TDS_SALARY_DEPOSIT",
  // Professional tax, each state under its own key (POST-B-152): the states whose own dates have been read.
  "PT_MH_DEPOSIT", "PT_MH_YEARLY_DEPOSIT", "PT_KA_DEPOSIT", "PT_KA_RETURN", "PT_WB_DEPOSIT", "PT_WB_RETURN", "PT_TN_CHENNAI_DEPOSIT",
  "PT_JH_DEPOSIT", "PT_MP_DEPOSIT", "PT_MP_RETURN", "PT_PB_RETURN", "PT_TR_DEPOSIT",
  "PT_AS_DEPOSIT", "PT_GJ_DEPOSIT", "PT_GJ_QUARTERLY_DEPOSIT", "PT_KL_DEPOSIT", "PT_TG_DEPOSIT"];
// "overdue" is deliberately NOT a Status option: the stored status is a
// workflow state nothing sets when a date passes, so filtering on it listed
// nothing while the Overdue tile read 14. Overdue is its own filter below,
// asking the same predicate the tile counts with (lib/compliance/overdue).
const ALL_STATUSES = ["pending", "in_progress", "filed", "na"];

function LoadingSpinner() {
  return (
    <LoadingRegion label="Loading deadlines" className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      <div className="space-y-2">
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-3 w-72" />
      </div>
      {/* Stat cards (Due This Week / Overdue / In Progress / Pending / Filed) */}
      <DashboardSkeleton cards={6} className="grid-cols-2 md:grid-cols-6" />
      {/* Compliance table (Client, Type, Period, Due Date, Status, ARN) */}
      <TableSkeleton cols={6} rows={5} />
    </LoadingRegion>
  );
}

interface MarkFiledForm { id: string; arn: string; label: string }
interface ReopenForm { id: string; label: string }

// ─── Inner component — reads search params ─────────────────────────────────
function DeadlinesContent() {
  const searchParams = useSearchParams();
  const urlType = searchParams.get("type"); // e.g. "GSTR1", "TDS", null

  const [records, setRecords] = useState<ComplianceEntry[]>([]);
  // What each filing is called, from the server's one list (POST-A-687): this screen printed the calendar's own keys ("TDS_SALARY_DEPOSIT").
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => { let live = true; getObligationNames().then((n) => { if (live) setNames(n); }); return () => { live = false; }; }, []);
  const [clients, setClients] = useState<Client[]>([]);
  // The spinner for the first read only (POST-A-400): the table's Refresh asks for this read again (`onRefresh={loadData}`),
  // and a read that replaced the page unmounted the table, losing the search typed into it and the rows ticked.
  const { loading, reader: firstRead } = useFirstRead("deadlines");
  const [error, setError] = useState<string | null>(null);
  const [markFiled, setMarkFiled] = useState<MarkFiledForm | null>(null);
  // Rows a bulk "Mark Filed" is waiting to ask ONE date for.
  const [bulkFiling, setBulkFiling] = useState<ComplianceEntry[] | null>(null);
  const [assigning, setAssigning] = useState<ComplianceEntry[] | null>(null);
  const [filingLoading, setFilingLoading] = useState(false);
  // The server's sentence when the last attempt was refused — shown in the
  // prompt, because the old flow had no catch at all and a refusal vanished.
  const [filingError, setFilingError] = useState<string | null>(null);
  const { toast } = useToast();
  // Reopening a recorded filing (POST-A-267, item 3): offered only to a person who holds compliance.approve and only on the
  // obligation types the SERVER says it will reopen, so the browser holds no list of them.
  const { can } = usePermissions();
  const canReopen = can("compliance", "approve");
  const mayMarkFiled = can("compliance", "write");
  const [reopenRule, setReopenRule] = useState<ReopenRule>({ types: [], maxReasonChars: 500, notRequirableTypes: [] });
  // Recording an obligation as NOT REQUIRED of the client, or taking that back (POST-A-267, item 4): the same person
  // (`compliance.approve`) and the server's own list of types.
  const [requiredForm, setRequiredForm] = useState<(ReopenForm & { required: boolean; obligationType?: string }) | null>(null);
  const [requiredSaving, setRequiredSaving] = useState(false);
  const [requiredError, setRequiredError] = useState<string | null>(null);
  const [reopen, setReopen] = useState<ReopenForm | null>(null);
  const [reopening, setReopening] = useState(false);
  const [reopenError, setReopenError] = useState<string | null>(null);

  useEffect(() => {
    if (!canReopen) return;
    let live = true;
    getReopenRule().then((rule) => { if (live) setReopenRule(rule); });
    return () => { live = false; };
  }, [canReopen]);

  const [refreshFailed, setRefreshFailed] = useState(false);
  const { paintedFrom, read: readPainted } = usePaintedList();
  const loadData = useCallback(async () => {
    const read = firstRead.begin();
    setError(null);
    setRefreshFailed(false);
    // The deadlines as they were last read are drawn at once and the real read always follows (POST-A-124); any change this tab makes empties what was remembered.
    const outcome = await readPainted(["deadlines"], async () => {
      const [recs, cls] = await Promise.all([
        getComplianceCalendar(undefined),
        getClients().catch(() => [] as Client[]),
      ]);
      return { records: recs, clients: cls };
    }, (last) => {
      if (!firstRead.isLatest(read)) return;   // a later read has been asked for: its answer is the one to show
      setRecords(last.records);
      setClients(last.clients);
      firstRead.landed(read);
      firstRead.settled(read);
    });
    if (!outcome.latest || !firstRead.isLatest(read)) return;
    if (outcome.error) {
      if (outcome.painted) setRefreshFailed(true);
      else {
        firstRead.failed(read);
        setError(outcome.error instanceof Error ? outcome.error.message : "Failed to load deadline data");
      }
    }
    firstRead.settled(read);
  }, [firstRead, readPainted]);

  useEffect(() => { loadData(); }, [loadData]);

  async function handleMarkFiled(v: { filedDate: string; arn: string }) {
    if (!markFiled) return;
    setFilingLoading(true);
    setFilingError(null);
    try {
      const result = await markObligationFiled(markFiled.id, {
        arn: v.arn || undefined, filedDate: v.filedDate,
      });
      setRecords(prev => prev.map(r =>
        r.id === markFiled.id
          ? { ...r, filing_status: "filed", filed_date: v.filedDate, arn_number: v.arn || r.arn_number }
          : r
      ));
      setMarkFiled(null);
      // What the server did about the period — the answer this used to discard,
      // so a GSTR-3B tick that closed nothing looked like one that closed the
      // month.
      const outcome = describeFilingOutcome(result, markFiled.label);
      toast({ title: outcome.title, description: outcome.description });
    } catch (err) {
      setFilingError(err instanceof Error ? err.message : "Couldn't mark this filed.");
    } finally {
      setFilingLoading(false);
    }
  }

  async function handleReopen(reason: string) {
    if (!reopen) return;
    setReopening(true);
    setReopenError(null);
    try {
      const message = await reopenObligation(reopen.id, reason);
      setReopen(null);
      // Reload rather than patch the row: how an open obligation reads (in progress, overdue) is derived from its status and
      // due date in one place, and a reopened deposit past its date is overdue again.
      await loadData();
      toast({ title: "Reopened", description: message });
    } catch (err) {
      setReopenError(err instanceof Error ? err.message : "Couldn't reopen this.");
    } finally {
      setReopening(false);
    }
  }

  async function handleRequired(reason: string) {
    if (!requiredForm) return;
    setRequiredSaving(true);
    setRequiredError(null);
    try {
      const message = await setObligationRequired(requiredForm.id, requiredForm.required, reason);
      setRequiredForm(null);
      await loadData();
      toast({ title: requiredForm.required ? "Required again" : "Recorded as not required", description: message });
    } catch (err) {
      setRequiredError(err instanceof Error ? err.message : "Couldn't change this.");
    } finally {
      setRequiredSaving(false);
    }
  }

  // Bulk mark filed. The date a return was filed on is asked for, never
  // assumed — a GSTR-1/3B needs it on the server, and it is the date the period
  // lock quotes — so the bulk action collects ONE date for the selection first
  // (shown in the prompt as applying to all of them) instead of looping with
  // nothing. Rows already filed/na are skipped client-side and reported as
  // "skipped", not "failed". The ARN is optional on this endpoint and is not
  // collected per row here.
  const askForBulkDate = useCallback(async (selected: ComplianceEntry[]) => {
    const toFile = selected.filter((r) => r.filing_status !== "filed" && r.filing_status !== "na");
    if (toFile.length === 0) {
      toast({ title: "Nothing to mark filed", description: "Every selected obligation is already filed." });
      return false;
    }
    setFilingError(null);
    setBulkFiling(toFile);
    // false keeps the selection: the prompt is still to come.
    return false;
  }, [toast]);

  async function handleBulkMarkFiled(v: { filedDate: string }) {
    if (!bulkFiling) return;
    const toFile = bulkFiling;
    setFilingLoading(true);
    setFilingError(null);
    try {
      const results = await Promise.all(
        toFile.map((r) =>
          markObligationFiled(r.id, { filedDate: v.filedDate })
            .then((res) => ({ ok: true as const, locked: describeFilingOutcome(res, "").locked }))
            .catch((e) => ({ ok: false as const, error: e instanceof Error ? e.message : "Mark filed failed" }))
        )
      );
      const okRows = results.filter((r): r is { ok: true; locked: boolean } => r.ok);
      const failed = results.filter((r): r is { ok: false; error: string } => !r.ok);
      if (okRows.length > 0) await loadData();

      const parts = [`${okRows.length} marked filed`];
      const locked = okRows.filter((r) => r.locked).length;
      if (locked > 0) parts.push(`${locked} period${locked > 1 ? "s" : ""} locked`);
      if (failed.length > 0) parts.push(`${failed.length} failed (${failed[0].error}${failed.length > 1 ? `, +${failed.length - 1} more` : ""})`);
      toast({
        title: failed.length > 0 ? "Some obligations weren't marked filed" : "Marked filed",
        description: `${parts.join(", ")}.`,
        variant: failed.length > 0 ? "destructive" : undefined,
      });
      if (failed.length === 0) {
        setBulkFiling(null);
      } else {
        // Narrow the prompt to what still needs doing, so a retry is the rest.
        const failedIds = new Set(toFile.filter((_, i) => !results[i].ok).map((r) => r.id));
        setBulkFiling(toFile.filter((r) => failedIds.has(r.id)));
        setFilingError(failed[0].error);
      }
    } finally {
      setFilingLoading(false);
    }
  }

  // ── Client name / GSTIN lookups (compliance rows carry only client_id) ─────
  const clientMap = useMemo(
    () => Object.fromEntries(clients.map(c => [c.id, c.client_name])),
    [clients],
  );
  const clientGstinMap = useMemo(
    () => Object.fromEntries(clients.map(c => [c.id, c.gstin ?? ""])),
    [clients],
  );

  // ONE "today" for the tile, the Overdue filter and the Due Date colour, so a
  // row cannot be late in one of them and on time in another across midnight.
  const today = todayIstISO();
  const in7Days = addDaysISO(today, 7);                      // the same day as `today`: India's, so the window is always seven days wide

  // Apply URL type filter first (drives the stats cards AND the table dataset)
  const typeRecords = useMemo(
    () => (urlType ? records.filter(r => matchesUrlType(r.compliance_type, urlType)) : records),
    [records, urlType],
  );

  const overdue     = typeRecords.filter(r => isOverdue(r, today)).length;
  const dueThisWeek = typeRecords.filter(r => isUpcoming(r, today) && r.due_date <= in7Days).length;
  const inProgress  = typeRecords.filter(r => r.filing_status === "in_progress").length;
  const filed       = typeRecords.filter(r => r.filing_status === "filed").length;
  const pending     = typeRecords.filter(r => r.filing_status === "pending").length;

  const STATS = [
    { label: "Due This Week", value: dueThisWeek, icon: Clock,          color: "text-state-attention", bg: "bg-state-attention-surface"  },
    { label: "Overdue",       value: overdue,      icon: AlertTriangle,  color: "text-state-problem",   bg: "bg-state-problem-surface"    },
    { label: "In Progress",   value: inProgress,   icon: FileText,       color: "text-state-working",  bg: "bg-state-working-surface"   },
    { label: "Pending",       value: pending,       icon: Calendar,       color: "text-ps-label",bg: "bg-ps-muted" },
    { label: "Filed",         value: filed,         icon: CheckCircle,   color: "text-state-ready", bg: "bg-state-ready-surface"  },
  ];

  // ── WHERE THE FILING DEMO WENT ─────────────────────────────────────────────
  //
  // This screen used to carry a "Simulate Filing" action per row, backed by
  // components/DemoFilingModal and lib/filing/demoFiling. Both are deleted.
  //
  // It was a SECOND implementation of the filing demo, and the wrong one. It
  // generated the reference and ran the validation IN THE BROWSER, wrote the
  // result straight to demo_filings over PostgREST, and — the part that
  // mattered — never asked the server whether demos were enabled. So
  // ENABLE_FILING_SIMULATION, which CLAUDE.md calls THE KILL SWITCH for any
  // deployment that records real filings, did not reach it: turning the flag
  // off left this button simulating filings and persisting demo references.
  //
  // The capability is not lost. The shared framework (services/filing_demo/ +
  // components/FilingDemoWizard) offers it on the screens where the return
  // actually lives — GST and tax filing, the returns software could file (the
  // TDS, MCA and payroll ones were retired on 17-12-2026, POST-A-476) — each
  // gated on fetchFilingDemoCapabilities, portal-faithful, and honest about
  // what it did not do. A deadline row is not a return, so there is nothing here for the
  // wizard to walk through; the CA opens the client and demos it there.
  //
  // Do not add one back. Two demos of one filing drift, and each needs its own
  // safety argument.
  // ───────────────────────────────────────────────────────────────────────────

  // ── DataTable columns ──────────────────────────────────────────────────────
  const columns: Column<ComplianceEntry>[] = useMemo(() => [
    {
      key: "client", header: "Client", sticky: true, hideable: false, sortable: true, searchable: true,
      accessor: (r) => clientMap[r.client_id] ?? r.client_id.slice(0, 8),
      render: (r) => (
        <Link href={`/clients/${r.client_id}`} className="font-medium text-link hover:underline">
          {clientMap[r.client_id] ?? r.client_id.slice(0, 8)}
        </Link>
      ),
    },
    // GSTIN — searchable only (hidden column); lets users find a row by the
    // client's GSTIN even though it isn't shown by default.
    {
      key: "gstin", header: "GSTIN", searchable: true, defaultHidden: true,
      accessor: (r) => clientGstinMap[r.client_id] ?? "",
      render: (r) => <span className="font-mono text-xs text-ps-label">{clientGstinMap[r.client_id] || "—"}</span>,
    },
    {
      key: "compliance_type", header: "Type", sortable: true,
      accessor: (r) => obligationName(names, r.compliance_type),
      render: (r) => <span className="text-xs text-ps-label">{obligationName(names, r.compliance_type)}</span>,
    },
    {
      key: "period", header: "Period", accessor: (r) => r.period_start,
      render: (r) => (
        <span className="text-xs text-ps-label whitespace-nowrap">
          {formatDate(r.period_start)} – {formatDate(r.period_end)}
        </span>
      ),
    },
    {
      key: "due_date", header: "Due Date", sortable: true, accessor: (r) => r.due_date,
      render: (r) => (
        <span className={`text-xs whitespace-nowrap ${isOverdue(r, today) ? "text-state-problem font-medium" : "text-ps-label"}`}>
          {formatDate(r.due_date)}
        </span>
      ),
    },
    {
      key: "filing_status", header: "Status", sortable: true, accessor: (r) => r.filing_status,
      render: (r) => (
        <div className="flex flex-col gap-1 items-start">
          <Badge className={`text-xs ${FILING_STATUS_COLORS[r.filing_status] ?? "bg-ps-muted text-ps-label"}`}>
            {statusWords(r.filing_status)}
          </Badge>
        </div>
      ),
    },
    // Who prepares and who reviews it (POST-A-206): the names the server resolved for the people the obligation names. An id the
    // server could not resolve says so, and nobody named reads "Not assigned", never a blank that looks like a missing read.
    {
      key: "preparer", header: "Preparer", sortable: true, searchable: true,
      accessor: (r) => personLabel(r.preparer_id, r.preparer_name),
      render: (r) => <span className={`text-xs ${r.preparer_id ? "text-ps-label" : "text-ps-hint"}`}>{personLabel(r.preparer_id, r.preparer_name)}</span>,
    },
    {
      key: "reviewer", header: "Reviewer", sortable: true, searchable: true,
      accessor: (r) => personLabel(r.reviewer_id, r.reviewer_name),
      render: (r) => <span className={`text-xs ${r.reviewer_id ? "text-ps-label" : "text-ps-hint"}`}>{personLabel(r.reviewer_id, r.reviewer_name)}</span>,
    },
    {
      key: "arn", header: "ARN",
      accessor: (r) => r.arn_number ?? "",
      render: (r) => (
        <span className="text-xs text-ps-label font-mono">{r.arn_number ?? "—"}</span>
      ),
    },
  ], [clientMap, clientGstinMap, today, names]);

  const assigneeOptions = useMemo(() => {
    const seen = new Map<string, string>();
    for (const r of records) {
      if (r.preparer_id && !seen.has(r.preparer_id)) seen.set(r.preparer_id, personLabel(r.preparer_id, r.preparer_name));
    }
    const people = [...seen.entries()].sort((a, b) => a[1].localeCompare(b[1])).map(([value, label]) => ({ value, label }));
    return [...people, { value: UNASSIGNED, label: "Not assigned" }];
  }, [records]);

  // ── DataTable filters — status always; type only when URL doesn't set it ────
  // (Matching the original: the Type dropdown is hidden — and not applied — when
  // a URL `type` param is active, since the dataset is already scoped to it.)
  const filters: FilterDef<ComplianceEntry>[] = useMemo(() => {
    const defs: FilterDef<ComplianceEntry>[] = [
      { key: "filing_status", label: "Status", type: "select", accessor: (r) => r.filing_status,
        options: ALL_STATUSES.map(s => ({ value: s, label: statusWords(s) })) },
      // A second fact about the row, not a status — see ALL_STATUSES above.
      // Same predicate and same `today` as the Overdue tile, so picking
      // "Overdue" lists exactly the rows the tile counts.
      { key: "overdue", label: "Overdue", type: "select",
        accessor: (r) => (isOverdue(r, today) ? "overdue" : "not_overdue"),
        options: [
          { value: "overdue", label: "Overdue" },
          { value: "not_overdue", label: "Not overdue" },
        ] },
      { key: "due_date", label: "Due Date", type: "dateRange", accessor: (r) => r.due_date },
      // The assignee is the preparer (`assign` sets one to the other). The options are the people the rows name, so nobody is
      // offered who has nothing here, and "Not assigned" finds what is on nobody's list.
      { key: "assignee", label: "Assignee (preparer)", type: "select",
        accessor: (r) => r.preparer_id ?? UNASSIGNED,
        options: assigneeOptions },
    ];
    if (!urlType) {
      defs.splice(1, 0, {
        key: "compliance_type", label: "Type", type: "select", accessor: (r) => r.compliance_type,
        options: ALL_TYPES.map(t => ({ value: t, label: obligationName(names, t) })),
      });
    }
    return defs;
  }, [urlType, today, assigneeOptions, names]);

  // ── DataTable bulk actions — mark filed (skips rows already filed/na) + export ─
  const bulkActions: BulkAction<ComplianceEntry>[] = useMemo(() => [
    ...(mayMarkFiled ? [{
      id: "bulk-mark-filed", label: "Mark Filed", icon: <CheckCircle size={13} />,
      run: askForBulkDate,
    }, {
      id: "bulk-who", label: "Who does this", icon: <Users size={13} />,
      run: (rows: ComplianceEntry[]) => { setAssigning(rows); return false; },
    }] : []),
    exportSelectedAction<ComplianceEntry>("deadlines-selected.csv", columns),
  ], [askForBulkDate, columns, mayMarkFiled]);

  const pageTitle = urlType && TYPE_LABELS[urlType]
    ? `Deadlines — ${TYPE_LABELS[urlType]}`
    : "All Deadlines";

  // Empty state copy — type-specific when URL has a type param and that type has
  // no records at all. Falls back to broader "no clients"/"no records" copy.
  const typeEmpty = urlType && TYPE_EMPTY_STATES[urlType] && typeRecords.length === 0
    ? TYPE_EMPTY_STATES[urlType] : null;

  const emptyTitle = typeEmpty
    ? typeEmpty.title
    : records.length === 0 && clients.length === 0
    ? "No clients yet"
    : records.length === 0
    ? "No compliance records yet"
    : "No records match your filters";
  const emptyDescription = typeEmpty
    ? typeEmpty.desc
    : records.length === 0 && clients.length === 0
    ? "Deadlines are tracked per-client. Add your first client to start managing compliance schedules."
    : records.length === 0
    ? "Open a client and go to the Compliance tab to seed their filing schedule for this year."
    : "Adjust or clear the filters above to see more deadlines.";
  const emptyAction = (
    <EmptyStateActions>
      {records.length === 0 && clients.length === 0 ? (
        <EmptyStateAction requires={["client", "write"]} label="Add First Client" href="/clients" />
      ) : (
        <EmptyStateAction requires="anyone" variant="secondary" label="View Clients" href="/clients" />
      )}
    </EmptyStateActions>
  );

  if (loading) return <LoadingSpinner />;
  if (error) {
    return (
      <div className="p-4 sm:p-6 max-w-ps-data mx-auto">
        <div className="bg-state-problem-surface text-state-problem rounded-lg px-5 py-4 text-sm">{error}</div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      <PageHeader
        title={pageTitle}
        subtitle="Cross-client compliance calendar — triage here, file inside each client"
      />

      <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
        {STATS.map((s) => (
          <Card key={s.label}>
            <CardContent className="pt-4 pb-3">
              <div className={`w-8 h-8 rounded-lg ${s.bg} flex items-center justify-center mb-2`}>
                <s.icon size={16} className={s.color} />
              </div>
              <p className="text-2xl font-bold text-ps-ink">{s.value}</p>
              <p className="text-xs text-ps-label mt-0.5 leading-tight">{s.label}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="flex items-start gap-3 bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3">
        <Calendar size={16} className="text-state-attention mt-0.5 shrink-0" />
        <p className="text-sm text-state-attention">
          <strong>Triage view.</strong> To file a return, click the client name or &ldquo;Open Client&rdquo; to go
          directly to that client&apos;s Compliance tab.
        </p>
      </div>

      {/* Rendered in the shared Modal (components/ui/modal.tsx) rather than as
          a static block above the table — on a 33+ row table a card pinned to
          the top of the page opened off-screen above whatever row the CA had
          just clicked "Mark Filed" on. The Modal centres itself, traps focus
          and closes on Escape, so the prompt now appears where the click
          happened regardless of the row's position in the table. */}
      {markFiled && (
        <MarkFiledModal
          intro={markFiled.label}
          initialArn={markFiled.arn}
          busy={filingLoading}
          error={filingError}
          onConfirm={handleMarkFiled}
          onClose={() => { setMarkFiled(null); setFilingError(null); }}
        />
      )}
      {reopen && (
        <ReopenObligationModal
          intro={reopen.label}
          maxReasonChars={reopenRule.maxReasonChars}
          busy={reopening}
          error={reopenError}
          onConfirm={handleReopen}
          onClose={() => { setReopen(null); setReopenError(null); }}
        />
      )}
      {requiredForm && (
        <ObligationRequiredModal
          required={requiredForm.required}
          intro={requiredForm.label}
          obligationType={requiredForm.obligationType}
          maxReasonChars={reopenRule.maxReasonChars}
          busy={requiredSaving}
          error={requiredError}
          onConfirm={handleRequired}
          onClose={() => { setRequiredForm(null); setRequiredError(null); }}
        />
      )}
      {assigning && (
        <WhoDoesThisModal
          records={assigning}
          label={assigning.length === 1 ? obligationLabel(assigning[0], clientMap, names) : `${assigning.length} obligations`}
          onSaved={() => { setAssigning(null); void loadData(); }}
          onClose={() => setAssigning(null)}
        />
      )}
      {bulkFiling && (
        <MarkFiledModal
          title={`Mark ${bulkFiling.length} filed`}
          intro="One filing date applies to every selected obligation. Mark them separately if they were filed on different days."
          showArn={false}
          busy={filingLoading}
          error={filingError}
          onConfirm={(v) => handleBulkMarkFiled(v)}
          onClose={() => { setBulkFiling(null); setFilingError(null); }}
        />
      )}

      {/* E-WAY BILLS EXPIRING (SALES-28) — deliberately ABOVE the table and
          deliberately NOT a row in it. The table holds ComplianceEntry rows,
          each with a filing status and a Mark Filed action; nothing is FILED
          for an e-way bill, and the action is to extend it on the NIC portal
          under the proviso to Rule 138(10). Folding it in would mean inventing
          a compliance_type and offering a button that means nothing. It
          renders nothing at all when no bill is near its expiry. */}
      <ExpiringEwayBills />

      {/* INVOICES THAT NEED AN IRN AND HAVE NONE (GST-20). Not a filing and not
          a compliance row either: nothing is filed for an IRN, and Rule 48(5)
          makes an invoice that needed one and has none no invoice at all, so
          the recipient's credit goes with it. Across the caller's own clients;
          renders nothing when none is outstanding, and says so in one line when
          it could not check — an empty panel here means "none do". */}
      <MissingIrnPanel />

      {/* Unfiled GST returns at or near the three-year bar (POST-B-095, CGST Act ss.37(5), 39(11), 44(2)). Across the caller's own
          clients; renders nothing when none is near it, and says so when it could not check. */}
      <GstFilingBarPanel />

      <PaintedListNote from={paintedFrom} failed={refreshFailed} />
      {/* Registry table — shared DataTable (search, sort, filters, pagination, export, prefs).
          `key` includes urlType so switching type views resets the ephemeral table state. */}
      <DataTable
        key={urlType ?? "all"}
        data={typeRecords}
        columns={columns}
        filters={filters}
        bulkActions={bulkActions}
        getRowId={(r) => r.id}
        onRefresh={loadData}
        searchPlaceholder="Search by client name or GSTIN…"
        initialSort={{ key: "due_date", dir: "asc" }}
        exportFilename="compliance-deadlines"
        persistKey="deadlines.list"
        savedFilters={{ compliance_type: "Type" }}
        emptyTitle={emptyTitle}
        emptyDescription={emptyDescription}
        emptyAction={emptyAction}
        rowActions={(r) => (
          <div className="flex items-center gap-3 flex-wrap justify-end">
            {mayMarkFiled && r.filing_status !== "filed" && r.filing_status !== "na" && (
              <button
                onClick={() => { setFilingError(null); setMarkFiled({ id: r.id, arn: r.arn_number ?? "", label: obligationLabel(r, clientMap, names) }); }}
                className="text-xs text-link hover:underline flex items-center gap-1"
              >
                <CheckCircle size={12} /> Mark Filed
              </button>
            )}
            {mayMarkFiled && r.filing_status !== "filed" && r.filing_status !== "na" && (
              <button onClick={() => setAssigning([r])} className="text-xs text-link hover:underline">Who does this</button>
            )}
            {r.filing_status === "filed" && (
              <span className="text-xs text-state-ready flex items-center gap-1">
                <CheckCircle size={12} /> {r.filed_date ? formatDate(r.filed_date) : "Filed"}
              </span>
            )}
            {r.filing_status === "filed" && canReopen && reopenRule.types.includes(r.compliance_type) && (
              <button
                onClick={() => { setReopenError(null); setReopen({ id: r.id, label: obligationLabel(r, clientMap, names) }); }}
                className="text-xs text-link hover:underline"
              >
                Reopen
              </button>
            )}
            {r.filing_status !== "filed" && canReopen && reopenRule.notRequirableTypes.includes(r.compliance_type) && (
              <button
                onClick={() => {
                  setRequiredError(null);
                  setRequiredForm({ id: r.id, label: obligationLabel(r, clientMap, names), required: r.filing_status === "na",
                    obligationType: r.compliance_type });
                }}
                className="text-xs text-link hover:underline"
              >
                {r.filing_status === "na" ? "Required again"
                  : [...NO_TAX_DEDUCTED_TYPES, ...NO_TAX_DEDUCTED_STATEMENT_TYPES].includes(r.compliance_type) ? `No tax ${taxTaken(r.compliance_type)}` : "Not required"}
              </button>
            )}
            <Link
              href={`/clients/${r.client_id}`}
              className="text-xs text-link hover:underline flex items-center gap-1"
            >
              <ExternalLink size={11} /> Open Client
            </Link>
          </div>
        )}
      />

      {/* No clients at all — extra guidance beyond the table's own empty state */}
      {records.length === 0 && clients.length === 0 && (
        <div className="flex items-center gap-2 text-xs text-ps-hint">
          <Users size={13} /> Deadlines are tracked per-client.
        </div>
      )}

    </div>
  );
}

// ─── Page export — Suspense required for useSearchParams in App Router ────────
export default function DeadlinesPage() {
  return (
    <Suspense fallback={<LoadingSpinner />}>
      <DeadlinesContent />
    </Suspense>
  );
}
