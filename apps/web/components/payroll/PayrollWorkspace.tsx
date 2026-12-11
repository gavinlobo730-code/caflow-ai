"use client";

import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useFirstRead } from "@/lib/loading/firstRead";
import { useSearchParams } from "next/navigation";
import {
  Users, Plus, Play, CheckCircle,
  FileText, TrendingUp, IndianRupee, Download, Upload,
  CreditCard, Settings, Scale, RefreshCw, History,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { getFirmId } from "@/lib/data/getFirmId";
import { supabase } from "@/lib/supabase/client";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import Link from "next/link";
import { openedForHref } from "@/lib/payroll/openedFor";
import { openedAt } from "@/lib/accounting/sourceDocument";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import { EMPLOYEE_IMPORT_COLUMNS, EMPLOYEE_REIMPORT_NOTE } from "@/lib/imports/mappers";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { api } from "@/lib/api";
import type { AnnexureIIResponse, ApiResp } from "@/lib/api";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { runsInFinancialYear } from "@/lib/payroll/runsInYear";
import { SalaryTdsCertificatesPanel } from "@/components/payroll/SalaryTdsCertificatesPanel";
import { DisburseModal } from "@/components/payroll/DisburseModal";
import EmployeeDrawer from "@/components/payroll/EmployeeDrawer";
import RecordedSettlementDialog from "@/components/payroll/RecordedSettlement";
import { AddEmployeeModal } from "@/components/payroll/AddEmployeeModal";
import ApplyStructureModal from "@/components/payroll/ApplyStructureModal";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { StaffLinksPanel } from "@/components/payroll/StaffLinksPanel";
import { useStaffLinks } from "@/lib/payroll/useStaffLinks";
import { MetricCardSkeleton, StatementSkeleton, TransactionListSkeleton, TableSkeleton, CardGridSkeleton, Skeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import StatutoryHandoff from "@/components/payroll/StatutoryHandoff";
import { BonusRegisterTab } from "@/components/payroll/BonusRegister";
import { OpeningPositionsTab } from "@/components/payroll/OpeningPositions";
import { Callout, GapList } from "@/components/ui/callout";
import { YearPicker } from "@/components/ui/year-picker";
import { formatPaise } from "@/lib/money/format";
import { formatMonthYear } from "@/lib/dates/format";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";
import { Button } from "@/components/ui/button";
import { promptDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { doingOf, errorPageSentence, failureSentence, fetchBounded, looksLikeMarkup, notOursSentence, plainFailure, PlainFailure, type UntypedJson } from "@/lib/api/failureSentence";
import { istToday } from "@/lib/dateMath";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// R2.10 fix: this helper never attached the caller's auth token, so every
// call 401'd against a real (non-mock) backend — this whole page could never
// have worked in production. Mirrors lib/api/index.ts's request() helper.
async function apiFetch<T>(path: string, options?: RequestInit): Promise<{ data: T }> {
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  const doing = doingOf(options?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options?.headers ?? {}),
    },
  }, doing);
  // A body that is not JSON is a gateway's page, not the product's answer: it says nothing about whether a change went through (POST-A-410). It is thrown as what it is. It used to be
  // read as nothing, and the caller then said its own fixed "Could not …" over a payroll release that may have posted.
  const text = await res.text().catch((e: unknown) => { throw plainFailure(e, doing); });
  let body: UntypedJson = null;
  if (text.trim() !== "") {
    try {
      body = JSON.parse(text);
    } catch {
      throw new PlainFailure("not_ours", !res.ok && looksLikeMarkup(text) ? errorPageSentence(res.status) : notOursSentence(doing));
    }
  } else if (!res.ok) {
    // The product's own refusals always carry a body, so an EMPTY answer under a failed status is a gateway's, and a caller that read it as nothing said its fixed "Could not …" over a request that may have gone through.
    throw new PlainFailure("not_ours", notOursSentence(doing));
  }
  // FastAPI's own HTTPException body is `{"detail": ...}` with no `success`
  // key at all — every caller here decides on `res.success === false`, which
  // is never true for that shape, so a refusal (finalize's 409 gaps payload
  // included) fell through as if the request had succeeded. `!res.ok` is the
  // one signal `res.json()` can't lose.
  if (!res.ok && body && typeof body === "object" && !("success" in body)) {
    // Payroll sits behind mfa_guard; its refusal says where to go, as lib/api's does.
    const detail = (body as { detail?: unknown }).detail;
    return typeof detail === "string"
      ? { ...body, detail: explainMfaRefusal(detail), success: false }
      : { ...body, success: false };
  }
  return body;
}

/** What each payroll run action says when it is refused with no sentence of its own, and what it falls back to when it has nothing better to say. */
const CREATE_FAILED = "Could not create the payroll run — the request failed.";
const FINALIZE_FAILED = "Could not finalize the payroll run — the request failed.";
const RECOMPUTE_FAILED = "Could not recompute the payroll run — the request failed.";
const DELETE_FAILED = "Could not delete the payroll run — the request failed.";

/** The server's own sentence out of a refusal apiFetch handed back.
 *
 *  apiFetch turns FastAPI's `{"detail": …}` into `{detail, success: false}`
 *  with NO `error` key, so a caller reading only `res.error` always fell to
 *  its generic fallback — and the two refusals a CA can act on come in two
 *  shapes: a string (403 "Payroll is not switched on…", 409 a duplicate run,
 *  503 a failed read) and Pydantic's 422 array of `{msg}`. Formatting only;
 *  lib/api's errorMessage does the same for a raw Response, which this
 *  page no longer has by the time it reads the body. */
function refusalText(res: unknown): string | null {
  const r = (res && typeof res === "object") ? res as { detail?: unknown; error?: unknown } : {};
  if (typeof r.detail === "string" && r.detail.trim()) return r.detail.trim();
  if (Array.isArray(r.detail)) {
    const msgs = r.detail
      .map((d) => (d && typeof d === "object" ? (d as { msg?: unknown }).msg : null))
      .filter((m): m is string => typeof m === "string" && m.trim() !== "");
    if (msgs.length) return msgs.join(" · ");
  }
  if (typeof r.error === "string" && r.error.trim()) return r.error.trim();
  return null;
}

/** THE CLIENT MONTH, IN FOUR VERBS (docs/architecture/10-payroll.md).
 *
 *  The tabs used to name NOUNS — Employees, Salary Structures, Payroll Runs,
 *  Statutory, Reports — which describe the tables behind them rather than the
 *  job in front of them. A CA on the 3rd is not looking for "Payroll Runs";
 *  they are closing inputs, approving a register, releasing it, and handing the
 *  outputs over. Four verbs, in the order the month is actually done.
 *
 *  `setup` is deliberately NOT a verb and sits after them: the client's
 *  statutory registrations are a fact about the client, not a step in a month.
 */
type Tab = "inputs" | "register" | "release" | "outputs" | "file" | "bonus" | "opening" | "setup";

/** The server refuses a shorter reason and so does migration 328's CHECK. Not a
 *  quality bar — a floor under "ok", "-" and ".", which is what a required
 *  free-text field collects when nothing asks for more. */
const OVERRIDE_REASON_MIN = 20;

function fmt(paise: number) {
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(paise);
}

// ─── Types ────────────────────────────────────────────────────────────────────

interface Employee {
  id: string;
  name: string;
  /** The team sign-in this employee of the firm's OWN payroll is linked to (POST-A-540); null or absent = none. */
  staff_user_id?: string | null;
  pan?: string;
  aadhaar_last4?: string;
  designation?: string;
  department?: string;
  basic_paise: number;
  hra_percent: number;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pt_applicable: boolean;
  status: string;
  joining_date?: string;
}

interface PayrollRun {
  id: string;
  month: string;
  // 'paid' since migration 225 (salary disbursement) — a paid run has had
  // its accrual AND disbursement journals posted and is just as terminal
  // as a finalized one.
  status: "draft" | "review" | "finalized" | "paid";
  headcount: number;
  total_gross_paise: number;
  total_net_paise: number;
  total_pf_paise: number;
  total_esi_paise: number;
  total_tds_paise: number;
  finalized_at?: string;
  // Set when this run was released and its loan balances were not (all) written down afterwards (migration 508). The
  // server clears it when the write-down completes; the Runs tab offers to finish it while it is set.
  loan_writedown_owed_at?: string | null;
}

interface Slip {
  id: string;
  employee_id: string;
  gross_paise: number;
  net_paise: number;
  pf_employee_paise: number;
  esi_employee_paise: number;
  pt_paise: number;
  tds_paise: number;
  // True when this slip's PF was computed on ACTUAL wages above the ceiling by
  // the employer's recorded election (payroll-22, migration 477). Stored on the
  // slip by the server; this table only labels it.
  pf_on_actual_wages?: boolean;
  payroll_employees?: { name: string; pan?: string; designation?: string };
  // apex-payroll-yearend-04 (code half): true when this employee's
  // attendance for this wage month was entered or corrected AFTER this slip
  // was computed. Only ever true on a draft/review run — a finalised or
  // paid one is immutable, so the server always answers false there.
  attendance_changed_since_compute?: boolean;
}

interface SalaryStructure {
  id: string;
  name: string;
  basic_percent: number;
  hra_percent: number;
  pf_applicable: boolean;
  esi_applicable: boolean;
}

interface StatutoryData {
  /** The 12% either side. NOT what is remitted — see pf_challan_total_paise. */
  pf_total_paise: number;
  edli_paise?: number;
  pf_admin_paise?: number;
  /** Contributions + EDLI + admin charge: the figure on the EPFO challan. */
  pf_challan_total_paise?: number;
  // apex-payroll-yearend-10: the sum of every slip's OWN unfloored 0.5%
  // (what the salary register and the payslip PDF show), what the
  // ₹500-per-establishment floor added on top of that, and the sentence
  // reconciling the two — pf_admin_paise above stays the (floored) challan
  // figure.
  pf_admin_per_slip_paise?: number;
  pf_admin_topup_paise?: number;
  pf_admin_reconciliation?: string;
  esi_total_paise: number;
  pt_total_paise: number;
  tds_24q_paise: number;
  one_time_paise?: number;
  gross_paise?: number;
  status?: string;
}

interface SalaryRegister {
  slips: Slip[];
}

// ─── Dashboard Tab ────────────────────────────────────────────────────────────

function DashboardTab({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);
  // M17: a failed Supabase read must not fall through to ₹0 stat cards /
  // "No payroll runs yet" — that is indistinguishable from a client that
  // genuinely has no payroll. Track the failure and surface a retry instead.
  const [loadFailed, setLoadFailed] = useState(false);
  // WHY it failed, in the server's own words (a refusal for a person blocked from payroll, for instance).
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    setLoadError(null);
    // Asked of the server (POST-A-010): the client's runs (newest month first) and its active employees (by name), read in
    // pages of its own and after the Payroll permission and the client assignment. They were direct reads to spare a
    // cold-start hit; the rest of this workspace calls the API on the same page, and the control belongs in one place.
    try {
      const [r, e] = await Promise.all([
        api.payroll.listRuns(clientId) as Promise<ApiResp<PayrollRun[]>>,
        api.payroll.listEmployees(clientId) as Promise<ApiResp<Employee[]>>,
      ]);
      if (!r?.success || !Array.isArray(r.data) || !e?.success || !Array.isArray(e.data)) {
        setLoadFailed(true);
        setLoadError((!r?.success ? r?.error : null) ?? (!e?.success ? e?.error : null) ?? null);
        return;
      }
      setRuns(arrayOrEmpty<PayrollRun>(r.data));
      setEmployees(arrayOrEmpty<Employee>(e.data));
    } catch (err) {
      setLoadFailed(true);
      setLoadError(err instanceof Error && err.message ? err.message : null);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  if (loading) return (
    <LoadingRegion label="Loading payroll" className="p-4 sm:p-6 space-y-3">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[...Array(4)].map((_, i) => <MetricCardSkeleton key={i} />)}
      </div>
      <StatementSkeleton sections={1} rowsPerSection={3} />
      <TransactionListSkeleton rows={6} />
    </LoadingRegion>
  );

  if (loadFailed) return (
    <div className="p-5">
      <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
        <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the payroll dashboard — {loadError ?? "the request failed or timed out."}</p>
        <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
      </div>
    </div>
  );

  const latest = runs[0], thisYear = financialYearOfMonth(null);   // the card counts this financial year's runs (POST-A-686)

  return (
    <div className="p-5 space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <StatCard icon={<Users size={14} className="text-brand" />} label="Active Employees" value={employees.length} />
        <StatCard icon={<IndianRupee size={14} className="text-brand" />} label="Last Month Gross" value={latest ? fmt(latest.total_gross_paise) : "—"} />
        <StatCard icon={<CreditCard size={14} className="text-brand" />} label="Last Month Net" value={latest ? fmt(latest.total_net_paise) : "—"} />
        <StatCard icon={<FileText size={14} className="text-brand" />} label={`Runs in FY ${thisYear}`} value={runsInFinancialYear(runs, thisYear)} />
      </div>

      {latest && (
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <p className="text-2xs font-semibold uppercase tracking-widest text-ps-hint mb-3">Latest Run — {formatMonthYear(latest.month)}</p>
          <div className="grid grid-cols-3 gap-4">
            <SummaryRow label="Gross Payroll" value={fmt(latest.total_gross_paise)} />
            <SummaryRow label="PF (both sides)" value={fmt(latest.total_pf_paise)} />
            <SummaryRow label="TDS (24Q)" value={fmt(latest.total_tds_paise)} />
          </div>
          <div className="mt-3 flex items-center gap-2">
            <StatusBadge status={latest.status} />
            <span className="text-2xs text-ps-hint">{latest.headcount} employees</span>
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <p className="text-2xs font-semibold uppercase tracking-widest text-ps-hint mb-3">Payroll History</p>
        {runs.length === 0 ? (
          <EmptyState
            icon={<Play size={28} />}
            className="py-8"
            title="No payroll runs yet"
            description="A month is paid by creating a run on the Register tab, which computes pay for the employees entered under Inputs."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
                  href={`/clients/${clientId}/payroll?tab=register`} />
              </EmptyStateActions>
            }
          />
        ) : (
          <div className="space-y-2">
            {runs.slice(0, 6).map(r => (
              <div key={r.id} className="flex items-center justify-between py-2 border-b border-ps-border last:border-0">
                <div>
                  <p className="text-sm font-medium text-ps-ink">{formatMonthYear(r.month)}</p>
                  <p className="text-2xs text-ps-hint">{r.headcount} employees</p>
                </div>
                <div className="text-right">
                  <p className="text-sm font-semibold text-ps-ink">{fmt(r.total_gross_paise)}</p>
                  <StatusBadge status={r.status} />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Employees Tab ────────────────────────────────────────────────────────────

const EMPLOYEE_EXPORT_COLUMNS: { key: string; header: string; accessor: (row: Employee) => unknown }[] = [
  { key: "name", header: "Name", accessor: (e) => e.name },
  { key: "pan", header: "PAN", accessor: (e) => e.pan ?? "" },
  { key: "designation", header: "Designation", accessor: (e) => e.designation ?? "" },
  { key: "department", header: "Department", accessor: (e) => e.department ?? "" },
  { key: "basic", header: "Basic Salary (₹)", accessor: (e) => (e.basic_paise / 100).toFixed(2) },
  { key: "hra_percent", header: "HRA %", accessor: (e) => e.hra_percent },
  { key: "pf_applicable", header: "PF Applicable", accessor: (e) => (e.pf_applicable ? "Yes" : "No") },
  { key: "esi_applicable", header: "ESI Applicable", accessor: (e) => (e.esi_applicable ? "Yes" : "No") },
  { key: "pt_applicable", header: "PT Applicable", accessor: (e) => (e.pt_applicable ? "Yes" : "No") },
  { key: "status", header: "Status", accessor: (e) => e.status },
];

// firmId is gone from the signature with the POST that used it: the server
// takes the firm off the caller's token, and passing it from the browser was
// always a value the backend ignored.
function EmployeesTab({ clientId }: { clientId: string }) {
  const [employees, setEmployees] = useState<Employee[]>([]);
  // The skeleton for the first read of this client only (POST-A-400): the employee drawer records a change (a settlement,
  // a status) and asks for this read again (`onChanged={load}`), and a read that replaced the tab unmounted the drawer.
  const { loading, reader: firstRead } = useFirstRead(clientId);
  // POST-A-540. On the practice's OWN payroll, a Partner is shown each employee beside their team sign-in (the two are linked,
  // never merged). `client.is_internal` is the shell's answer for the client that is open; the server refuses the reads to
  // anybody who is not a Partner whatever this tab does.
  const { client: openClient } = useClientNav();
  const { userRole } = useAuth();
  const { links: staffLinks, reload: reloadStaffLinks } = useStaffLinks(openClient?.is_internal === true && userRole === "Partner");
  /** The name on the team sign-in an employee is linked to, where the list of sign-ins was read and holds them. */
  const teamSignIn = (staffUserId?: string | null): string | null =>
    (staffUserId && staffLinks.state === "ready" ? staffLinks.members.find((m) => m.id === staffUserId)?.full_name : null) ?? null;
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);
  // AddEmployeeModal shows the client as a fixed label when `lockedClientId`
  // is set and reads the NAME out of this list. One entry is all it needs, and
  // building it here leaves the modal's own contract unchanged rather than
  // teaching it a second way to be told who the client is. This tab is only
  // ever mounted inside one client's workspace, so there is no second row to
  // offer and no picker to render.
  const clientsForModal = useMemo(
    () => [{ id: clientId, client_name: "This client" }],
    [clientId]);
  // M17: distinguish a failed roster fetch from a client with no employees.
  const [loadFailed, setLoadFailed] = useState(false);
  // PAY-11. The roster used to render seven read-only cells and no row action,
  // so an employee could be created and paid and nothing else — six finished
  // backend capabilities, including the leaver's settlement, had no way in.
  const [openEmployee, setOpenEmployee] = useState<Employee | null>(null);
  const { can } = usePermissions();

  const load = useCallback(async () => {
    const read = firstRead.begin();
    setLoadFailed(false);
    try {
      const res = await apiFetch<Employee[]>(`/api/payroll/employees?client_id=${clientId}`);
      if (!firstRead.isLatest(read)) return;   // a later read has been asked for: its answer is the one to show
      if (!res || (res as { success?: boolean }).success === false) { firstRead.failed(read); setLoadFailed(true); return; }
      setEmployees(res.data || []);
      firstRead.landed(read);
    } catch {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setLoadFailed(true);
    } finally {
      firstRead.settled(read);
    }
  }, [clientId, firstRead]);

  useEffect(() => { load(); }, [load]);

  /** The whole file, in ONE request, decided by the server.
   *
   *  This used to validate in the browser (`buildEmployees`) and POST
   *  /employees once per row. It accepted PART of a file — thirty-one of fifty
   *  employees landed and there was no list of the nineteen — and re-importing
   *  the corrected file made a second copy of the thirty-one, because nothing
   *  identified an employee across two imports.
   *
   *  Now: whole-file validation, whole-file refusal, and idempotent on
   *  `employee_code` (migration 333), so "fix the spreadsheet and upload it
   *  again" is actually the answer to a refusal.
   */
  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; skipped?: number; skippedDetail?: string[] }> {
    try {
      const res = await api.payroll.importEmployees(clientId, rows);
      const data = res?.data;
      await load();
      return {
        imported: data?.created ?? 0,
        errors: [],
        // Updates are not "skipped" — they are the idempotency working — but
        // this is the field the shared modal has for "something happened that
        // was not a create", and saying nothing would make a corrected
        // re-import of twenty people read as importing zero.
        skipped: data?.updated ?? 0,
        skippedDetail: (data?.updated ?? 0) > 0
          ? [`${data?.updated} existing employee(s) updated from their employee code`, EMPLOYEE_REIMPORT_NOTE]
          : undefined,
      };
    } catch (err) {
      // NOTHING was written — the endpoint refuses the file as a whole. The
      // message carries the offending rows; lib/api's errorMessage keeps them.
      return { imported: 0, errors: [err instanceof Error ? err.message : "Import failed"] };
    }
  }

  // `addEmployee` lived here and is gone with the form it saved (PAY-13). It
  // POSTed to /api/payroll/employees over `apiFetch` with `firm_id` in the
  // BODY -- which the server takes off the token anyway -- and its payload
  // could carry no PAN, UAN, ESIC number, joining date or bank detail, because
  // the form above it had no boxes for them. AddEmployeeModal saves through
  // `api.payroll.createEmployee` with the full set.

  if (loading) return <div className="p-4 sm:p-6"><TableSkeleton cols={7} rows={5} /></div>;

  if (loadFailed) return (
    <div className="p-4 sm:p-6">
      <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
        <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load employees — the request failed or timed out.</p>
        <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
      </div>
    </div>
  );

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center justify-between max-md:flex-wrap max-md:gap-2">
        <p className="text-sm font-semibold text-ps-ink">{employees.length} active employees</p>
        <div className="flex gap-2 max-md:flex-wrap">
          <button onClick={() => setShowImport(true)} className="flex items-center gap-1.5 px-3 py-1.5 border border-ps-border text-ps-label text-xs font-medium rounded-lg hover:bg-ps-muted transition-colors">
            <Upload size={13} /> Import
          </button>
          <button onClick={() => downloadCsv("employees.csv", toCsv(employees, EMPLOYEE_EXPORT_COLUMNS))} disabled={employees.length === 0} className="flex items-center gap-1.5 px-3 py-1.5 border border-ps-border text-ps-label text-xs font-medium rounded-lg hover:bg-ps-muted transition-colors disabled:opacity-50">
            <Download size={13} /> Export
          </button>
          <button onClick={() => setShowAdd(!showAdd)} className="flex items-center gap-1.5 px-3 py-1.5 bg-gold text-brand-dark text-xs font-medium rounded-lg hover:bg-gold-hover transition-colors">
            <Plus size={13} /> Add Employee
          </button>
        </div>
      </div>

      {showImport && (
        <CsvImportModal
          title="Import Employees"
          columns={EMPLOYEE_IMPORT_COLUMNS}
          templateFilename="employees-template.csv"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
        />
      )}

      {/* PAY-13. THIS WAS A SECOND EMPLOYEE FORM and the two disagreed about
          what an employee is. It held employee code, date of birth and Aadhaar
          and NOT pan, uan, esi_number, joining_date, gender, da_percent or any
          bank detail — so an employee added here could not be filed for at all
          (`domain/payroll/ecr.py` REFUSES a member with no twelve-digit UAN),
          withheld at s.206AA's 20% floor for want of a PAN, and had their pay
          annualised as a full year's for want of a joining date.

          `AddEmployeeModal` is now the only employee form in the product and
          carries the union, so the Aadhaar last-4 rule and the employee code
          reach BOTH surfaces. `lockedClientId` shows this client as a fixed
          label rather than hiding the field: a form that does not say which
          client it is adding to is how an employee lands on the wrong one. */}
      {showAdd && (
        <AddEmployeeModal
          clients={clientsForModal}
          lockedClientId={clientId}
          onClose={() => setShowAdd(false)}
          onSaved={() => { setShowAdd(false); load(); reloadStaffLinks(); }}
        />
      )}

      <StaffLinksPanel links={staffLinks} side="payroll" onChanged={() => { void load(); reloadStaffLinks(); }} />

      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <table className="w-full text-sm ps-cards">
          <thead>
            <tr className="border-b border-ps-border bg-ps-bg">
              {["Name", "Designation", "Department", "Basic", "PF", "ESI", "Status", ""].map(h => (
                <th key={h} className="px-4 py-2.5 text-left text-3xs font-semibold uppercase tracking-wider text-ps-label">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {employees.length === 0 ? (
              <tr><td colSpan={8}>
                <EmptyState
                  icon={<Users size={28} />}
                  className="py-10"
                  title="No employees yet"
                  description="Add the people this client pays. Their PAN, UAN and joining date are what TDS, the PF return and a part-year salary are worked from later."
                  action={
                    <EmptyStateActions>
                      <EmptyStateAction requires={["payroll", "write"]} icon={<Plus size={14} />} label="Add Employee"
                        onClick={() => setShowAdd(true)} />
                      <EmptyStateAction requires={["payroll", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
                        onClick={() => setShowImport(true)} />
                    </EmptyStateActions>
                  }
                />
              </td></tr>
            ) : employees.map(e => (
              <tr key={e.id} className="hover:bg-ps-bg transition-colors">
                <td data-card="title" className="px-4 py-3 font-medium text-ps-ink">
                  {e.name}
                  {teamSignIn(e.staff_user_id) && (
                    <span data-team-sign-in className="block text-2xs font-normal text-ps-hint">Team sign-in: {teamSignIn(e.staff_user_id)}</span>
                  )}
                </td>
                <td data-label="Designation" className="px-4 py-3 text-ps-label">{e.designation || "—"}</td>
                <td data-label="Department" className="px-4 py-3 text-ps-label">{e.department || "—"}</td>
                <td data-label="Basic" className="px-4 py-3 font-mono text-ps-ink">{fmt(e.basic_paise)}</td>
                <td data-label="PF" className="px-4 py-3">{e.pf_applicable ? <span className="text-3xs px-1.5 py-0.5 bg-state-ready-surface text-state-ready rounded">Yes</span> : <span className="text-3xs text-ps-hint">No</span>}</td>
                <td data-label="ESI" className="px-4 py-3">{e.esi_applicable ? <span className="text-3xs px-1.5 py-0.5 bg-state-ready-surface text-state-ready rounded">Yes</span> : <span className="text-3xs text-ps-hint">No</span>}</td>
                <td data-label="Status" className="px-4 py-3"><span className={cn("text-3xs px-1.5 py-0.5 rounded font-medium", e.status === "active" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem")}>{e.status}</span></td>
                <td data-card="actions" className="px-4 py-3 text-right">
                  <button onClick={() => setOpenEmployee(e)}
                    className="text-2xs px-2 py-1 border border-ps-border rounded-lg text-ps-body hover:bg-ps-muted">
                    Open
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {openEmployee && (
        <EmployeeDrawer
          // The row as the latest read has it (POST-A-400): the drawer stays drawn through the reload it asks for, so the
          // heading (name, status) follows a profile save or a settlement instead of keeping the row it was opened on.
          employee={employees.find((e) => e.id === openEmployee.id) ?? openEmployee}
          clientId={clientId}
          // Recording a settlement posts an immutable journal and closes the
          // employee, so it needs payroll:finalize — the same tier that
          // finalises a run. The button is ABSENT rather than disabled for
          // anyone else; a disabled control invites the question.
          canFinalize={can("payroll", "finalize")}
          onClose={() => setOpenEmployee(null)}
          onChanged={load}
        />
      )}
    </div>
  );
}

// ─── Payroll Runs Tab ─────────────────────────────────────────────────────────

function RunsTab({ clientId, firmId, openDoc }:
    { clientId: string; firmId: string;
      /** ACC-22 — the payroll run a ledger drill-through arrived at. */
      openDoc?: string | null }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [slips, setSlips] = useState<Slip[]>([]);
  const [loadingSlips, setLoadingSlips] = useState(false);
  const [finalizing, setFinalizing] = useState<string | null>(null);
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayFinalize = canDo("payroll", "finalize");                  // closed while the permissions are read
  // M17: a failed runs/slips fetch must not render as "No payroll runs yet" /
  // an empty slip table — both look identical to genuinely having no data.
  const [loadFailed, setLoadFailed] = useState(false);
  const [slipsFailed, setSlipsFailed] = useState(false);
  // One payslip as a PDF, for the CA. The staff route
  // GET /api/payroll/salary-slips/{id}/pdf used to be called only by the
  // EMPLOYEE portal, which could never pass it (payroll-01), so once that
  // button moved to the employee's own door this table is where staff reach it.
  const [slipPdfBusy, setSlipPdfBusy] = useState<string | null>(null);
  const [slipPdfError, setSlipPdfError] = useState<string | null>(null);
  async function downloadSlipPdf(slipId: string) {
    setSlipPdfBusy(slipId);
    setSlipPdfError(null);
    try {
      await api.payroll.downloadPayslip(slipId);
    } catch (e) {
      setSlipPdfError(e instanceof Error ? e.message : "Could not download the payslip.");
    } finally {
      setSlipPdfBusy(null);
    }
  }
  const [createError, setCreateError] = useState<string | null>(null);
  /** Sentences the server composed about what this run could NOT establish —
   *  attendance nobody entered, a state PT slab we do not model. Rendered
   *  verbatim; see createRun. */
  const [runGaps, setRunGaps] = useState<string[]>([]);
  const [finalizeError, setFinalizeError] = useState<string | null>(null);
  // PAY-21. A run computed before the attendance was entered, or against the
  // wrong client, could not be fixed at all: creating the month again 409s,
  // there was no delete, and reversing a finalised run reopened it with the
  // SAME slips. Both actions are the server's and are refused there on anything
  // released; these two flags only stop a double click.
  const [rebuilding, setRebuilding] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  /** The run whose finalise was refused, and what stood. Null when nothing is
   *  blocked — a separate state from finalizeError because a block is not a
   *  failure and is answered differently. */
  const [blockedRun, setBlockedRun] = useState<
    { runId: string; gaps: string[]; message: string } | null>(null);
  const [overrideReason, setOverrideReason] = useState("");

  // The generic filing walk-throughs (services/filing_demo/pf_ecr and .../esi).
  // Offered only where the server says the demo exists — the dead-control rule.
  // ONE demo slot for both flows, so the PF and ESI wizards can never be open
  // at the same time.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ flow: "pf" | "esi"; runId: string } | null>(null);

  const now = istToday();
  const defaultMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(defaultMonth);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<PayrollRun[]>(`/api/payroll/runs?client_id=${clientId}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); return; }
      setRuns(res.data || []);
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => {
      if (!cancelled) setDemoFlows(c.enabled ? c.flows : []);
    });
    return () => { cancelled = true; };
  }, []);

  async function createRun() {
    setCreating(true);
    setCreateError(null);
    setRunGaps([]);
    let thrown = null as unknown;
    const res = await apiFetch("/api/payroll/runs", { method: "POST", body: JSON.stringify({ client_id: clientId, firm_id: firmId, month }) })
      .catch((e: unknown) => { thrown = e; return null; }) as {
        success?: boolean; error?: string | null;
        data?: { statutory_gaps?: string[]; attendance_gaps?: string[] };
      } | null;
    setCreating(false);
    // task #229: previously discarded — a duplicate-run 409 or RBAC/guardrail
    // rejection produced silent no-op with zero explanation of why nothing
    // happened.
    if (!res || res.success === false) {
      // a request that got no answer says that it is not known whether the run was made, and not that it failed (POST-A-410)
      setCreateError(thrown ? failureSentence(thrown, CREATE_FAILED, "write") : refusalText(res) ?? CREATE_FAILED);
      return;
    }
    // The run has ALWAYS come back with statutory_gaps and this page has always
    // thrown them away: `res.data` was never read, so a deduction the engine
    // refused to guess at reached nobody. A named gap that only exists in a
    // response body is an omitted statutory deduction with extra steps.
    //
    // Both lists are sentences composed by apps/api. The page prints them and
    // decides nothing about them.
    setRunGaps([...(res.data?.attendance_gaps ?? []), ...(res.data?.statutory_gaps ?? [])]);
    await load();
  }

  /** Finalize, and handle the block.
   *
   *  Migration 328: a run with an unresolved statutory or attendance gap is
   *  REFUSED, because finalising posts a real, immutable general-ledger
   *  journal — the gaps stopped being advice at exactly that moment. The
   *  server names them; a Partner may go ahead with a written reason, which is
   *  recorded on the transition log beside the gaps that stood.
   *
   *  `overrideReason` is passed explicitly rather than read from state so the
   *  retry cannot race the textarea.
   */
  async function finalizeRun(runId: string, overrideReason?: string) {
    setFinalizing(runId);
    setFinalizeError(null);
    let thrown = null as unknown;
    const res = await apiFetch(`/api/payroll/runs/${runId}/finalize`, {
      method: "POST",
      body: JSON.stringify(overrideReason ? { override_reason: overrideReason } : {}),
    }).catch((e: unknown) => { thrown = e; return null; }) as {
      success?: boolean; error?: string | null;
      detail?: string | { message?: string; gaps?: string[] };
      data?: { overridden_gaps?: string[]; loan_writedown_owed?: boolean };
    } | null;
    setFinalizing(null);

    // task #229: finalize posts a real, immutable GL journal — a silently
    // discarded failure (empty run, journal-posting error, already
    // finalized) left the CA with no idea the run was still a draft.
    if (!res || res.success === false) {
      const detail = res?.detail;
      if (detail && typeof detail === "object" && Array.isArray(detail.gaps)) {
        // The block, not a failure. Show what stood and offer the override —
        // and do NOT clear it into a generic error, because the sentences are
        // the whole point of having collected them.
        setBlockedRun({ runId, gaps: detail.gaps, message: detail.message ?? "" });
        setOverrideReason("");
        return;
      }
      // Releasing posts the run's journal: a request that got no answer may have been the one that posted it, and the sentence says that it is not known (POST-A-410)
      setFinalizeError(thrown ? failureSentence(thrown, FINALIZE_FAILED, "write") : (typeof detail === "string" ? detail : null) ?? res?.error ?? FINALIZE_FAILED);
      return;
    }
    // The release stands (its journal is posted) but the loan balances were not all written down. Said here, where the
    // person who pressed Release is looking, and offered again on the Runs tab until it is done.
    if (res.data?.loan_writedown_owed) {
      setFinalizeError("The run was released, but the loan balances could not all be written down. Open the Runs "
        + "tab and press Write loans down to finish it; until then the loans still show the old balances.");
    }
    setBlockedRun(null);
    setOverrideReason("");
    await load();
  }

  /** Rebuild a draft run's slips from the master data as it stands now.
   *
   *  The SERVER decides whether it may: a finalised run has posted its journal
   *  and registered its §192 TDS, and the 409 it answers with names the
   *  reversal path instead. Nothing here re-tests the status — a second opinion
   *  about what may be rebuilt is how a screen comes to offer an action the
   *  server refuses. The buttons are hidden on a released run so a CA is not
   *  invited to try, which is a different thing from deciding.
   */
  async function recomputeRun(runId: string) {
    setRebuilding(runId);
    setFinalizeError(null);
    let thrown = null as unknown;
    const res = await apiFetch(`/api/payroll/runs/${runId}/recompute`, { method: "POST" })
      .catch((e: unknown) => { thrown = e; return null; }) as { success?: boolean; error?: string | null; detail?: string } | null;
    setRebuilding(null);
    if (!res || res.success === false) {
      setFinalizeError(thrown ? failureSentence(thrown, RECOMPUTE_FAILED, "write") : (typeof res?.detail === "string" ? res.detail : null) ?? res?.error ?? RECOMPUTE_FAILED);
      return;
    }
    await load();
  }

  /** Throw a draft run away so the month can be created again. */
  async function deleteRun(runId: string) {
    setRebuilding(runId);
    setFinalizeError(null);
    let thrown = null as unknown;
    const res = await apiFetch(`/api/payroll/runs/${runId}`, { method: "DELETE" })
      .catch((e: unknown) => { thrown = e; return null; }) as { success?: boolean; error?: string | null; detail?: string } | null;
    setRebuilding(null);
    setConfirmDelete(null);
    if (!res || res.success === false) {
      setFinalizeError(thrown ? failureSentence(thrown, DELETE_FAILED, "write") : (typeof res?.detail === "string" ? res.detail : null) ?? res?.error ?? DELETE_FAILED);
      return;
    }
    await load();
  }

  async function fetchSlips(runId: string) {
    setLoadingSlips(true);
    setSlipsFailed(false);
    const res = await apiFetch<Slip[]>(`/api/payroll/runs/${runId}/slips`).catch(() => /* no answer: the check just below sets slipsFailed */ null);
    if (!res || (res as { success?: boolean }).success === false) { setSlipsFailed(true); setSlips([]); setLoadingSlips(false); return; }
    setSlips(res.data || []);
    setLoadingSlips(false);
  }

  function loadSlips(runId: string) {
    if (selectedRun === runId) { setSelectedRun(null); return; }
    setSelectedRun(runId);
    fetchSlips(runId);
  }

  if (loading) return (
    <LoadingRegion label="Loading the payroll runs" className="p-5 space-y-4">
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <Skeleton className="h-2.5 w-24 mb-3" />
        <div className="flex items-end gap-3">
          <Skeleton className="h-9 w-40 rounded-lg" />
          <Skeleton className="h-9 w-32 rounded-lg" />
        </div>
      </div>
      <TransactionListSkeleton rows={3} />
    </LoadingRegion>
  );

  return (
    <div className="p-5 space-y-4">
      {demo && (
        <FilingDemoWizard
          flow={demo.flow}
          clientId={clientId}
          refData={{ run_id: demo.runId }}
          onClose={() => setDemo(null)}
        />
      )}
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <p className="text-xs font-semibold text-ps-ink mb-3">Create New Run</p>
        <div className="flex flex-col items-stretch gap-3 sm:flex-row sm:items-end">
          <div>
            <label className="block text-2xs text-ps-label mb-1">Month</label>
            <input aria-label="Month" type="month" value={month} onChange={e => setMonth(e.target.value)}
              className="w-full border border-ps-border rounded-lg px-3 py-1.5 text-sm text-ps-ink outline-none focus:border-brand sm:w-auto" />
          </div>
          <Button variant="plain" size="none" onClick={createRun} disabled={creating}
            className="flex items-center justify-center gap-1.5 px-4 py-1.5 bg-gold text-brand-dark text-xs font-medium rounded-lg hover:bg-gold-hover disabled:opacity-50">
            <Play size={12} /> {creating ? "Computing…" : "Compute & Draft"}
          </Button>
        </div>
        {createError && <Callout tone="problem">{createError}</Callout>}
        {runGaps.length > 0 && (
          <div className="mt-3 rounded border border-state-attention-border bg-state-attention-surface px-3 py-2">
            <p className="text-xs font-medium text-state-attention">
              This run computed, but {runGaps.length} thing{runGaps.length === 1 ? "" : "s"} could not be established:
            </p>
            <ul className="mt-1 space-y-0.5">
              {runGaps.map((g, i) => (
                <li key={i} className="text-2xs text-state-attention">· {g}</li>
              ))}
            </ul>
            <p className="text-2xs text-state-attention mt-1.5">
              The run is a draft — nothing is posted or paid. Fix these and create it again,
              {mayFinalize
                ? "or finalise it if the figures are right."
                : "or, if the figures are right, ask someone who may finalise payroll runs to finalise it."}
            </p>
            {/* PAY-15: this panel NAMED the attendance nobody had entered and
                offered no way to enter it, so the one instruction it gave —
                "fix these" — could not be followed from here. The editor is
                `/payroll/attendance`; there is deliberately no second one on
                this tab, because two editors of one table drift. The link
                carries the client and the month so it opens on this roster and
                not the whole firm's. */}
            {runGaps.some(g => g.toLowerCase().includes("attendance")) && (
              <a
                href={`/payroll/attendance?client=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`}
                className="inline-flex items-center gap-1 mt-2 text-2xs font-medium text-state-attention underline underline-offset-2 hover:text-ps-ink"
              >
                Enter attendance for {month} →
              </a>
            )}
          </div>
        )}
      </div>

      {finalizeError && <Callout tone="problem">{finalizeError}</Callout>}

      {/* The block. Migration 328: finalising posts a journal that cannot be
          changed afterwards, so a run with an unresolved gap is refused rather
          than warned about. The gaps are NAMED — a count would send the CA back
          to the draft to work out which. */}
      {blockedRun && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 space-y-2">
          <p className="text-xs font-semibold text-state-attention">
            {blockedRun.message || "This run has things it could not establish."}
          </p>
          <ul className="space-y-0.5">
            {blockedRun.gaps.map((g, i) => (
              <li key={i} className="text-2xs text-state-attention">· {g}</li>
            ))}
          </ul>
          <div>
            <label className="block text-2xs font-medium text-state-attention mb-1">
              Releasing anyway? Say why — this goes on the release log beside these
              items and is what a reviewer reads months later.
            </label>
            <textarea aria-label="Releasing anyway? Say why — this goes on the release log beside these items and is what a reviewer reads months later."
              value={overrideReason}
              onChange={e => setOverrideReason(e.target.value)}
              rows={2}
              placeholder="e.g. Client confirmed by email on the 3rd that nobody was on leave."
              className="w-full border border-state-attention-border rounded-lg px-2.5 py-1.5 text-xs text-ps-ink outline-none focus:border-state-attention bg-white"
            />
            <p className="text-3xs text-state-attention mt-0.5">
              {overrideReason.trim().length}/{OVERRIDE_REASON_MIN} characters
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="plain" size="none"
              onClick={() => finalizeRun(blockedRun.runId, overrideReason.trim())}
              disabled={overrideReason.trim().length < OVERRIDE_REASON_MIN
                        || finalizing === blockedRun.runId}
              className="text-2xs px-3 py-1.5 bg-state-attention text-white rounded-lg hover:bg-state-attention/90 disabled:opacity-40"
            >
              {finalizing === blockedRun.runId ? "Finalising…" : "Finalise anyway"}
            </Button>
            <button
              onClick={() => { setBlockedRun(null); setOverrideReason(""); }}
              className="text-2xs px-3 py-1.5 border border-state-attention-border text-state-attention rounded-lg hover:bg-state-attention-hover"
            >
              Go back and fix them
            </button>
          </div>
        </div>
      )}

      <div className="space-y-2">
        {loadFailed ? (
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
            <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load payroll runs — the request failed or timed out.</p>
            <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
          </div>
        ) : (
        <>
        {runs.length === 0 && (
          <div className="bg-white rounded-xl border border-ps-border shadow-sm">
            <EmptyState
              icon={<Play size={28} />}
              className="py-10"
              title="No payroll runs yet"
              description="Pick the month above and press Compute & Draft. A run is worked out from the employees entered under Inputs, so add them first if the list there is empty."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["payroll", "write"]} variant="secondary" icon={<Users size={14} />} label="Go to Inputs"
                    href={`/clients/${clientId}/payroll?tab=inputs`} />
                </EmptyStateActions>
              }
            />
          </div>
        )}
        {runs.map(r => (
          <div key={r.id} className={"bg-white rounded-xl border overflow-hidden " +
              (openDoc && r.id === openDoc
                ? "border-state-attention-border ring-2 ring-state-attention-border" : "border-ps-border")}>
            <div className="flex items-center justify-between px-4 py-3 max-sm:flex-wrap max-sm:gap-2">
              <div className="flex items-center gap-3">
                <StatusBadge status={r.status} />
                <div>
                  <p className="text-sm font-semibold text-ps-ink">{formatMonthYear(r.month)}</p>
                  <p className="text-2xs text-ps-hint">{r.headcount} employees · Gross {fmt(r.total_gross_paise)}</p>
                </div>
              </div>
              <div className="flex items-center gap-2 max-sm:flex-wrap">
                <button onClick={() => loadSlips(r.id)} className="text-2xs text-link hover:text-link-hover px-2 py-1 rounded hover:bg-brand-surface">
                  {selectedRun === r.id ? "Hide Slips" : "View Slips"}
                </button>
                {/* Finalise asks `payroll` `finalize` (Partner only); it was offered to a Manager, who was refused (POST-A-455). */}
                {r.status !== "finalized" && r.status !== "paid" && mayFinalize && (
                  <Button variant="plain" size="none" onClick={() => finalizeRun(r.id)} disabled={finalizing === r.id}
                    className="flex items-center gap-1 text-2xs px-3 py-1.5 bg-state-ready text-white rounded-lg hover:bg-state-ready/90 disabled:opacity-50">
                    <CheckCircle size={11} /> {finalizing === r.id ? "Finalising…" : "Finalise"}
                  </Button>
                )}
                {r.status !== "finalized" && r.status !== "paid" && permissionsRead && !mayFinalize && (
                  <span className="text-2xs text-ps-label">Finalising needs permission to finalise payroll runs, so the button is not shown to you</span>
                )}
                {(r.status === "finalized" || r.status === "paid") && (
                  <span className="text-2xs text-state-ready flex items-center gap-1"><CheckCircle size={11} /> {r.status === "paid" ? "Paid" : "Finalised"}</span>
                )}
                {/* A DRAFT CAN BE FIXED (PAY-21). Recompute rebuilds the month
                    from the master data as it stands now — the attendance just
                    entered, the salary revision just recorded, the employee
                    just added. Delete is for a run that should not exist at
                    all, and it is what makes the month creatable again. */}
                {r.status !== "finalized" && r.status !== "paid" && (
                  <Button variant="plain" size="none" onClick={() => recomputeRun(r.id)} disabled={rebuilding === r.id}
                    title="Rebuild this month's slips from the employee master, attendance and salary revisions as they stand now"
                    className="flex items-center gap-1 text-2xs px-2.5 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-50">
                    <RefreshCw size={11} /> {rebuilding === r.id ? "Rebuilding…" : "Recompute"}
                  </Button>
                )}
                {r.status !== "finalized" && r.status !== "paid" && (
                  confirmDelete === r.id ? (
                    <span className="flex items-center gap-1">
                      <Button variant="plain" size="none" onClick={() => deleteRun(r.id)} disabled={rebuilding === r.id}
                        className="text-2xs px-2.5 py-1.5 bg-state-problem text-white rounded-lg hover:bg-state-problem/90 disabled:opacity-50">
                        Delete {formatMonthYear(r.month)}?
                      </Button>
                      <button onClick={() => setConfirmDelete(null)}
                        className="text-2xs px-2 py-1.5 text-ps-label hover:text-ps-body">
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <button onClick={() => setConfirmDelete(r.id)}
                      title="Throw this draft away — the month becomes creatable again"
                      className="text-2xs px-2.5 py-1.5 border border-state-problem-border rounded-lg hover:bg-state-problem-hover text-state-problem">
                      Delete
                    </button>
                  )
                )}
                {/* The statutory walk-throughs — only on a settled run, and
                    only where the server says the demo exists (dead-control
                    rule). Both buttons share ONE demo slot, so the two
                    wizards can never be open at once. */}
                {(r.status === "finalized" || r.status === "paid") && demoFlows.includes("pf") && (
                  <button onClick={() => setDemo({ flow: "pf", runId: r.id })}
                    className="text-2xs px-2.5 py-1.5 border border-state-attention-border rounded-lg hover:bg-state-attention-hover text-state-attention">
                    PF ECR (demo)
                  </button>
                )}
                {(r.status === "finalized" || r.status === "paid") && demoFlows.includes("esi") && (
                  <button onClick={() => setDemo({ flow: "esi", runId: r.id })}
                    className="text-2xs px-2.5 py-1.5 border border-state-attention-border rounded-lg hover:bg-state-attention-hover text-state-attention">
                    ESI (demo)
                  </button>
                )}
              </div>
            </div>

            {selectedRun === r.id && (
              <div className="border-t border-ps-border px-4 py-3">
                {loadingSlips ? (
                  <TableSkeleton cols={7} rows={3} bare />
                ) : slipsFailed ? (
                  <div className="text-center py-6">
                    <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load slips — the request failed or timed out.</p>
                    <button onClick={() => fetchSlips(r.id)} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
                  </div>
                ) : (
                  <>
                    {/* apex-payroll-yearend-04 (code half): a confirmed real
                        case — a slip generated with days_present=26 while the
                        matching attendance record was entered later showing
                        24 — with nothing on this screen to say the figures no
                        longer match what was entered. The server only ever
                        sets this on a draft/review run (a finalised one is
                        immutable), so seeing it here means Recompute, above,
                        is live and worth pressing. */}
                    {slips.some(s => s.attendance_changed_since_compute) && (
                      <div className="mb-2 flex items-center gap-2 rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2">
                        <RefreshCw size={12} className="text-state-attention shrink-0" />
                        <p className="text-2xs text-state-attention">
                          Recompute recommended — attendance changed since this draft
                          was generated
                          {slips.filter(s => s.attendance_changed_since_compute).length > 1
                            ? ` (${slips.filter(s => s.attendance_changed_since_compute).length} employees affected)`
                            : ` (${slips.find(s => s.attendance_changed_since_compute)?.payroll_employees?.name ?? "1 employee"})`}
                          . Use Recompute above to rebuild this month&apos;s slips.
                        </p>
                      </div>
                    )}
                    {slipPdfError && (
                      <p className="text-2xs text-state-problem font-medium mb-2" role="alert">{slipPdfError}</p>
                    )}
                    <div className="ps-table-scroll"><table className="w-full text-2xs">
                      <thead>
                        <tr className="border-b border-ps-border bg-ps-bg">
                          {["Employee", "Gross", "PF (Emp)", "ESI (Emp)", "PT", "TDS", "Net", "Payslip"].map(h => (
                            <th key={h} className="py-1.5 px-2 text-left text-3xs font-semibold text-ps-label">{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {slips.map(s => (
                          <tr key={s.id} className="hover:bg-ps-bg">
                            <td className="py-1.5 px-2 text-ps-ink font-medium">
                              {s.payroll_employees?.name}
                              {s.attendance_changed_since_compute && (
                                <span title="Attendance changed since this slip was generated"
                                  className="ml-1.5 text-3xs text-state-attention">●</span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 font-mono text-ps-ink">{fmt(s.gross_paise)}</td>
                            <td className="py-1.5 px-2 font-mono text-money-out">
                              {fmt(s.pf_employee_paise)}
                              {s.pf_on_actual_wages && (
                                <span title="PF on actual wages (elected) — not limited to the wage ceiling"
                                  className="ml-1 text-3xs text-ps-hint">actual</span>
                              )}
                            </td>
                            <td className="py-1.5 px-2 font-mono text-money-out">{fmt(s.esi_employee_paise)}</td>
                            <td className="py-1.5 px-2 font-mono text-money-out">{fmt(s.pt_paise)}</td>
                            <td className="py-1.5 px-2 font-mono text-money-out">{fmt(s.tds_paise)}</td>
                            <td className="py-1.5 px-2 font-mono font-semibold text-money-in">{fmt(s.net_paise)}</td>
                            <td className="py-1.5 px-2">
                              <button
                                onClick={() => downloadSlipPdf(s.id)}
                                disabled={slipPdfBusy === s.id}
                                title="Download this employee's payslip as a PDF"
                                className="flex items-center gap-1 text-2xs text-link hover:text-link-hover disabled:opacity-50"
                              >
                                <Download size={11} /> {slipPdfBusy === s.id ? "…" : "PDF"}
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                      <tfoot>
                        <tr className="border-t-2 border-ps-border font-semibold">
                          <td className="py-1.5 px-2 text-ps-ink text-3xs">TOTAL</td>
                          <td className="py-1.5 px-2 font-mono text-ps-ink">{fmt(r.total_gross_paise)}</td>
                          {/* Summed from the slips already on screen, the same
                              way Gross and Net are — PF/ESI/PT/TDS used to be a
                              blank colSpan here although every row above it
                              carries a figure. */}
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.pf_employee_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.esi_employee_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.pt_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-out">{fmt(slips.reduce((sum, s) => sum + s.tds_paise, 0))}</td>
                          <td className="py-1.5 px-2 font-mono text-money-in">{fmt(r.total_net_paise)}</td>
                          <td className="py-1.5 px-2" />
                        </tr>
                      </tfoot>
                    </table></div>
                  </>
                )}
              </div>
            )}
          </div>
        ))}
        </>
        )}
      </div>
    </div>
  );
}

// ─── Statutory Tab ────────────────────────────────────────────────────────────

export function StatutoryTab({ clientId, initialMonth }: { clientId: string; initialMonth?: string }) {
  // apex-payroll-yearend-09: this used to compute its OWN `new Date()`
  // default, unrelated to whichever month the Outputs shelf actually has
  // selected (e.g. "August 2026 - draft") — so opening this tab from the
  // shelf silently asked about the CURRENT calendar month instead of the one
  // the CA had just been looking at. `initialMonth` seeds the FIRST render
  // only, the same "initial value" the prop name says — a CA changing the
  // month here afterwards is an ordinary edit to this tab's own control.
  const now = istToday();
  const defaultMonth = initialMonth
    || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(defaultMonth);
  const [data, setData] = useState<StatutoryData | null>(null);
  const [loading, setLoading] = useState(false);
  // M17: a failed statutory-summary fetch must not render as the "click Load"
  // prompt — PF/ESI/PT/TDS dues would look un-run when the fetch actually failed.
  const [loadFailed, setLoadFailed] = useState(false);
  // apex-payroll-yearend-09: `statutory_summary` correctly answers
  // `{success: true, data: null}` for a month with no run — a legitimate,
  // loaded answer, not a failure — but nothing here told that apart from
  // never having loaded at all, so both read the same generic pre-Load
  // prompt. This flips once, on the first attempt of any kind, load-failed
  // included, and stays that way for the rest of this tab's life.
  const [hasLoaded, setHasLoaded] = useState(false);

  async function load() {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<StatutoryData>(`/api/payroll/reports/statutory-summary?client_id=${clientId}&month=${month}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); setData(null); return; }
      setData(objectOrNull<StatutoryData>(res.data));
    } catch {
      setLoadFailed(true); setData(null);
    } finally {
      setLoading(false);
      setHasLoaded(true);
    }
  }

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 max-sm:flex-wrap">
        <input aria-label="Payroll month" type="month" value={month} onChange={e => setMonth(e.target.value)}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm outline-none focus:border-brand" />
        <button onClick={load} disabled={loading} className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">
          {loading ? "Loading…" : "Load"}
        </button>
      </div>

      {data && (
        <div className="grid grid-cols-2 gap-3">
          {[
            // The PF card shows the CHALLAN, not the contributions. EDLI and the
            // admin charge are remitted on the same challan, and a card headed
            // "PF Challan" showing only the 12% either side was about 1% of PF
            // wages short of what the CA was about to pay — with no line to
            // explain the gap. The two are named underneath so the total can be
            // taken apart again.
            // THE FIGURE CLASS IS SPELLED OUT, NEVER BUILT. This row used to
            // carry `color: "blue"` and render a class built from it, which
            // Tailwind never emitted (it scans SOURCE TEXT), so all four figures
            // fell back to the body colour. Since 10-12-2026 (POST-A-143) the
            // four are ONE ink on purpose: four challans of one kind are told
            // apart by their labels, not by four colours that meant nothing else.
            // Same rule `components/banking/BankBook.tsx` records for its
            // alignment classes.
            {
              label: "PF Challan (Employer + Employee)",
              amount: data.pf_challan_total_paise ?? data.pf_total_paise,
              due: "15th of following month", tone: "text-ps-ink",
              detail: `Contributions ${fmt(data.pf_total_paise ?? 0)} · EDLI ${fmt(data.edli_paise ?? 0)} · Admin ${fmt(data.pf_admin_paise ?? 0)}`,
            },
            { label: "ESI Challan (Employer + Employee)", amount: data.esi_total_paise, due: "15th of following month", tone: "text-ps-ink", detail: "" },
            { label: "PT Challan", amount: data.pt_total_paise, due: "varies by state", tone: "text-ps-ink", detail: "" },
            { label: "TDS — 24Q", amount: data.tds_24q_paise, due: "7th of following month", tone: "text-ps-ink", detail: "" },
          ].map(({ label, amount, due, tone, detail }) => (
            <div key={label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
              <p className="text-2xs font-semibold text-ps-label">{label}</p>
              <p className={`text-2xl font-bold mt-1 ${tone}`}>{fmt(amount ?? 0)}</p>
              {detail && <p className="text-3xs text-ps-hint mt-1 font-mono">{detail}</p>}
              <p className="text-3xs text-ps-hint mt-1">Due: {due}</p>
            </div>
          ))}
        </div>
      )}

      {/* apex-payroll-yearend-10: the PF Challan card above shows the FLOORED
          admin charge (the ₹500-per-establishment minimum), while the salary
          register and every payslip PDF show each employee's own unfloored
          0.5% — so the two never footed for a small client the floor actually
          bit. This is the SERVER's own reconciling sentence, rendered
          verbatim, never recomposed here. */}
      {data?.pf_admin_reconciliation && (
        <p className="text-2xs text-ps-label bg-white rounded-xl border border-ps-border px-3 py-2">
          {data.pf_admin_reconciliation}
        </p>
      )}

      {data && (data.one_time_paise ?? 0) !== 0 && (
        <p className="text-2xs text-ps-label">
          {fmt(data.one_time_paise ?? 0)} of the gross this month was one-time
          earnings — a bonus, arrears or a reimbursement — not the recurring
          salary bill. It is the usual reason a month&apos;s challans jump.
        </p>
      )}

      {!data && !loading && (
        loadFailed ? (
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
            <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load statutory dues — the request failed or timed out.</p>
            <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
          </div>
        ) : hasLoaded ? (
          // apex-payroll-yearend-09: `{success: true, data: null}` is a
          // genuine, loaded answer — this client simply has no payroll run
          // for this month — and it must not read as the pre-Load prompt
          // below, which would tell a CA to do something they already did.
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center text-ps-hint text-sm shadow-sm">
            No payroll run recorded for {formatMonthYear(month)}
          </div>
        ) : (
          <div className="bg-white rounded-xl border border-ps-border p-8 text-center text-ps-hint text-sm shadow-sm">
            Select a month and click Load to view statutory dues
          </div>
        )
      )}
    </div>
  );
}

// ─── Release — lock, pay, reverse. One lifecycle, one place. ─────────────────
//
// WHAT WAS MISSING, AND WHY IT MATTERED
//
// Finalising posts a real, immutable general-ledger journal, and DISBURSING
// posts the payment. Until now the client workspace could finalise but not
// disburse and not reverse — those two lived only on the firm rail, behind a
// client dropdown. So the CA locked the month in one place and paid it in
// another, and the one action that undoes a release was on neither screen the
// month was worked from.
//
// Reverse is present but never primary, and it demands a reason: it writes two
// reversing journals and reopens the run, which is a correction to the books
// rather than an edit.

function ReleaseTab({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [disburseRun, setDisburseRun] = useState<PayrollRun | null>(null);
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayFinalize = canDo("payroll", "finalize");                  // closed while the permissions are read

  const load = useCallback(async () => {
    setLoading(true); setLoadFailed(false);
    try {
      const res = await apiFetch<PayrollRun[]>(`/api/payroll/runs?client_id=${clientId}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); return; }
      setRuns(res.data || []);
    } catch { setLoadFailed(true); } finally { setLoading(false); }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function reverse(run: PayrollRun) {
    // A reason, because a reversal is answered for later. It is SENT with the
    // request and the server records it on the run's timeline and on the audit
    // log (not on the transition log, whose reason column means something
    // else); asking here means the CA writes it while they know why rather than
    // reconstructing it in June. It used to be collected, length-checked and
    // dropped, with this comment saying the server recorded it.
    const reason = await promptDialog({
      title: `Reverse payroll for ${run.month}?`,
      message: "This posts reversing journals for the accrual and, if paid, the "
        + "disbursement, then reopens the run for editing. Say why:",
      label: "Reason for the reversal",
      multiline: true,
      danger: true,
      confirmLabel: "Reverse",
    });
    if (reason === null) return;
    if (reason.trim().length < 10) {
      setMsg({ kind: "err", text: "A reversal needs a reason of at least ten characters." });
      return;
    }
    setBusy(run.id); setMsg(null);
    try {
      const res = await api.payroll.reverseRun(run.id, reason.trim()) as {
        success?: boolean; error?: string | null;
        data?: { loan_notes?: string[] } | null;
      };
      if (res?.success === false) { setMsg({ kind: "err", text: res.error ?? "Could not reverse the run." }); return; }
      // The reversal puts each borrower's loan balance back (PAY-08). It says
      // so only when it could NOT be exact — a run finalised before the
      // software recorded which loan each recovery came off, for an employee
      // with more than one. Shown as a warning rather than swallowed, because
      // the person who has to check the split is the one who just pressed
      // Reverse; a note lost here is a balance nobody revisits.
      const notes = res?.data?.loan_notes ?? [];
      setMsg(notes.length
        ? { kind: "err", text: `Payroll for ${run.month} reversed and reopened. ${notes.join(" ")}` }
        : { kind: "ok", text: `Payroll for ${run.month} reversed and reopened. Any loan recovery this run made has been put back.` });
      await load();
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Could not reverse the run." });
    } finally { setBusy(null); }
  }

  /** Finish a loan write-down a release left owed (POST-A-253). The server decides whether one is owed and skips every
   *  loan already on record, so a second press cannot take an instalment twice. */
  async function writeDownLoans(run: PayrollRun) {
    setBusy(run.id); setMsg(null);
    try {
      const res = await api.payroll.writeDownLoans(run.id) as {
        success?: boolean; error?: string | null; detail?: string;
        data?: { written_down?: number } | null;
      };
      if (res?.success === false) {
        setMsg({ kind: "err", text: res.error ?? (typeof res.detail === "string" ? res.detail : null)
          ?? "Could not write the loan balances down." });
        return;
      }
      setMsg({ kind: "ok", text: `Loan balances written down for ${run.month} (${res?.data?.written_down ?? 0} loan(s) updated).` });
      await load();
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Could not write the loan balances down." });
    } finally { setBusy(null); }
  }

  if (loading) return <div className="p-5"><TransactionListSkeleton rows={3} /></div>;

  return (
    <div className="p-5 space-y-4">
      {msg && (
        <p className={`text-xs px-3 py-2 rounded-lg ${msg.kind === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {msg.text}
        </p>
      )}
      {permissionsRead && !mayFinalize && runs.length > 0 && (
        <p className="text-xs text-ps-label">
          Recording a run&apos;s payment, writing its loans down and reversing it need permission to finalise payroll runs, so those buttons are not shown to you.
        </p>
      )}

      {loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
          <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the runs.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : runs.length === 0 ? (
        <EmptyState
          icon={<Play size={28} />}
          className="py-10"
          title="No payroll runs yet"
          description="A run is released from the Register tab, so compute one there first."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
                href={`/clients/${clientId}/payroll?tab=register`} />
            </EmptyStateActions>
          }
        />
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-ps-bg border-b border-ps-border text-3xs font-semibold text-ps-label uppercase">
                <th className="px-3 py-2 text-left">Month</th>
                <th className="px-3 py-2 text-left">State</th>
                <th className="px-3 py-2 text-right">Net pay</th>
                <th className="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {runs.map((r) => {
                const paid = r.status === "paid";
                const finalized = r.status === "finalized";
                return (
                  <tr key={r.id}>
                    <td className="px-3 py-2 font-medium text-ps-ink">{formatMonthYear(r.month)}</td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded text-2xs ${
                        paid ? "bg-state-ready-surface text-state-ready"
                        : finalized ? "bg-state-working-surface text-state-working"
                        : "bg-ps-muted text-ps-label"}`}>
                        {paid ? "Paid" : finalized ? "Finalised" : "Draft"}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono">
                      {r.total_net_paise != null ? fmt(r.total_net_paise) : "—"}
                    </td>
                    <td className="px-3 py-2 text-right space-x-2 whitespace-nowrap">
                      {/* Write loans down, Record payment and Reverse ask `payroll` `finalize` (Partner only), as Finalise does (POST-A-455). */}
                      {(finalized || paid) && r.loan_writedown_owed_at && mayFinalize && (
                        <Button variant="plain" size="none" onClick={() => writeDownLoans(r)} disabled={busy === r.id}
                          title="This run was released but its loan balances were not all written down"
                          className="px-3 py-1 border border-state-attention-border bg-state-attention-surface text-state-attention rounded-lg disabled:opacity-50">
                          {busy === r.id ? "Writing down…" : "Write loans down"}
                        </Button>
                      )}
                      {finalized && mayFinalize && (
                        <button onClick={() => setDisburseRun(r)} disabled={busy === r.id}
                          className="px-3 py-1 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
                          Record payment
                        </button>
                      )}
                      {(finalized || paid) && mayFinalize && (
                        // Never primary. It is a correction to posted books.
                        <Button variant="plain" size="none" onClick={() => reverse(r)} disabled={busy === r.id}
                          className="px-3 py-1 border border-ps-border rounded-lg text-ps-label hover:bg-state-problem-hover hover:text-state-problem disabled:opacity-50">
                          {busy === r.id ? "Reversing…" : "Reverse"}
                        </Button>
                      )}
                      {!finalized && !paid && (
                        <span className="text-2xs text-ps-hint">
                          {mayFinalize ? "Finalise it under Register" : "Someone who may finalise payroll runs finalises it under Register"}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {disburseRun && (
        <DisburseModal
          run={{ ...disburseRun, client_id: clientId }}
          onClose={() => setDisburseRun(null)}
          onDone={(text: string) => { setDisburseRun(null); setMsg({ kind: "ok", text }); load(); }}
        />
      )}
    </div>
  );
}

// ─── Outputs — this client-month's shelf, every file server-built ────────────
//
// Each of these existed and could only be reached from the firm rail, behind a
// client dropdown — on a different screen from the month they describe. The ECR
// and the ESIC return REFUSE a run that is not finalised, because both report
// contributions actually made; the button says so rather than spending a round
// trip to be told.

type ECRSequence = {
  outstanding?: string[];
  months_known_from?: string | null;
  note?: string;
  filings?: { id: string; wage_month: string; return_type: string; status: string;
              return_file_id?: string | null; trrn?: string | null; submitted_on?: string; approved_on?: string | null }[];
};

export function OutputsTab({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [runId, setRunId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "warn" | "err"; text: string } | null>(null);
  // The client's EPFO queue. Held here rather than derived from the runs list
  // because "which months is EPFO waiting for" depends on what was FILED, which
  // only the server knows — a run being finalised says the books closed, not
  // that anybody uploaded anything.
  const [ecrSeq, setEcrSeq] = useState<ECRSequence | null>(null);
  // A read that did not answer is not an empty list, and a queue that could not be read is not an empty queue (POST-A-515 (d)): the
  // first used to draw "No payroll runs yet" and the second drew nothing, so a CA looking for the EPFO order saw no order and no reason.
  const [runsFailed, setRunsFailed] = useState<string | null>(null);
  const [sequenceFailed, setSequenceFailed] = useState(false);

  const loadSequence = useCallback(async () => {
    setSequenceFailed(false);
    try {
      const res = (await api.payroll.ecrSequence(clientId)) as { data?: ECRSequence };
      setEcrSeq(objectWithLists<ECRSequence>(res?.data, "filings", "outstanding"));
    } catch { setSequenceFailed(true); }
  }, [clientId]);

  // No `setLoading(true)` here: the screen blocks with "Loading…" for its first read only, and a retry is a read the failure sentence stays up
  // through (clearing it first would draw "No payroll runs yet" while the retry is in flight, which is the false nothing this replaces).
  const loadRuns = useCallback(async () => {
    try {
      const res = await apiFetch<PayrollRun[]>(`/api/payroll/runs?client_id=${clientId}`);
      const list = res?.data ?? [];
      setRuns(list);
      setRunId(list[0]?.id ?? "");
      setRunsFailed(null);
    } catch (e) {
      setRuns([]);
      setRunsFailed(failureSentence(e, "The payroll runs could not be read.", "read"));
    } finally { setLoading(false); }
  }, [clientId]);

  useEffect(() => {
    loadRuns();
    loadSequence();
  }, [loadRuns, loadSequence]);

  const run = runs.find((r) => r.id === runId);

  async function go(key: string, fn: () => Promise<unknown>, ok: string) {
    setBusy(key); setMsg(null);
    try { await fn(); setMsg({ kind: "ok", text: ok }); }
    catch (e) { setMsg({ kind: "err", text: e instanceof Error ? e.message : "That did not work." }); }
    finally { setBusy(null); }
  }

  if (loading) return <div className="p-5"><TransactionListSkeleton rows={3} /></div>;
  if (runsFailed) {
    return <ErrorState className="m-5" title="The payroll runs could not be read" message={`${runsFailed} This is not a client with no runs; try again.`} onRetry={() => { loadRuns(); loadSequence(); }} />;
  }
  if (runs.length === 0) {
    return (
      <EmptyState
        icon={<Play size={28} />}
        className="py-10"
        title="No payroll runs yet"
        description="The month's files are built from a run, so compute one on the Register tab first."
        action={
          <EmptyStateActions>
            <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
              href={`/clients/${clientId}/payroll?tab=register`} />
          </EmptyStateActions>
        }
      />
    );
  }

  const items: { key: string; label: string; hint: string; run: () => void; ready: boolean }[] = [
    { key: "payslips", label: "Payslips (zip)", ready: true,
      hint: "Every payslip in this run, one PDF per employee.",
      run: () => go("payslips", async () => {
        const problems = await api.payroll.downloadRunPayslips(run!.id, run!.month);
        if (problems.length) setMsg({ kind: "warn", text: `The zip is missing ${problems.length} payslip(s): ${problems.join("; ")}` });
      }, "Payslips downloaded.") },
    { key: "register", label: "Salary register (CSV)", ready: true,
      hint: "Twenty-eight columns in the document's order — the sheet that goes to the client and into the audit file.",
      run: () => go("register", () => api.payroll.downloadSalaryRegister(clientId, run!.month), "Register downloaded.") },
    { key: "24q", label: "Form 24Q working paper", ready: true,
      hint: "The quarter's deductee rows. A working paper, not a return — CA review required, nothing is filed.",
      run: () => go("24q", () => {
        const [y, m] = run!.month.split("-").map(Number);
        const quarter = m >= 4 && m <= 6 ? "Q1" : m >= 7 && m <= 9 ? "Q2" : m >= 10 && m <= 12 ? "Q3" : "Q4";
        const fyStart = m >= 4 ? y : y - 1;
        return api.payroll.download24QWorkingPaper(clientId, `${fyStart}-${String(fyStart + 1).slice(2)}`, quarter);
      }, "24Q working paper downloaded.") },
  ];

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <label className="text-2xs text-ps-label">Month</label>
        <select aria-label="Month" value={runId} onChange={(e) => { setRunId(e.target.value); setMsg(null); }}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm outline-none focus:border-brand">
          {runs.map((r) => <option key={r.id} value={r.id}>{formatMonthYear(r.month)} · {r.status}</option>)}
        </select>
      </div>

      {msg && (
        <p className={`text-xs px-3 py-2 rounded-lg ${
          msg.kind === "ok" ? "bg-state-ready-surface text-state-ready"
          : msg.kind === "warn" ? "bg-state-attention-surface text-state-attention"
          : "bg-state-problem-surface text-state-problem"}`}>{msg.text}</p>
      )}

      {/* THE EPFO QUEUE. Since the ECR was revamped (circulars 26-09-2025 and
          08-10-2025) EPFO blocks a wage month while an earlier one is pending,
          so a CA needs to see the order BEFORE they take a file to the portal.
          The sentence is composed on the server — it carries the limit that
          makes the list safe to read, and rebuilding it here would be the
          business logic this codebase keeps out of the browser. */}
      {sequenceFailed && (
        <div role="status" className="rounded-xl border border-state-attention-border bg-state-attention-surface p-3">
          <p className="text-2xs font-semibold text-ps-ink">EPFO filing order</p>
          <p className="text-2xs text-ps-label mt-1">
            The filing order could not be read, so it is not shown here. It is not empty; reopen this tab to read it again.
          </p>
        </div>
      )}
      {!sequenceFailed && ecrSeq?.note && (
        <div className={`rounded-xl border p-3 ${(ecrSeq.outstanding?.length ?? 0)
          ? "border-state-attention-border bg-state-attention-surface" : "border-ps-border bg-white"}`}>
          <p className="text-2xs font-semibold text-ps-ink">EPFO filing order</p>
          <p className="text-2xs text-ps-label mt-1">{ecrSeq.note}</p>
          {!!ecrSeq.filings?.length && (
            <p className="text-3xs text-ps-hint mt-2">
              Recorded: {ecrSeq.filings.map((f) =>
                `${f.wage_month} ${f.return_type} (${f.status})`).join(" · ")}
            </p>
          )}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3">
        {items.map((it) => (
          <div key={it.key} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <p className="text-xs font-semibold text-ps-ink">{it.label}</p>
            <p className="text-3xs text-ps-hint mt-1 min-h-[28px]">{it.hint}</p>
            <button onClick={it.run} disabled={!it.ready || busy !== null}
              className="mt-2 px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
              {busy === it.key ? "Building…" : it.ready ? "Download" : "Not yet"}
            </button>
          </div>
        ))}
      </div>

      {/* Both belong on the shelf. The statutory summary is the figure a CA
          reconciles the challans against before paying them, and the register
          is the month read employee by employee — the Reports tab that used to
          hold it was a noun for the same thing. */}
      {/* The ECR and the ESIC file, and recording what came back, have MOVED
          to the File tab. They were never shelf items: a CA downloading the ECR
          is mid-way through a filing, not collecting a document, and the
          establishment code, the figures the portal will ask them to confirm
          and the field for the TRRN were on three other screens. Two copies of
          one filing flow would drift, so this points at the one that is left.
          Track F, phase F3. */}
      <p className="text-2xs text-ps-label bg-ps-bg border border-ps-border
                    rounded-xl px-3 py-2">
        Filing EPF, ESI or professional tax for this month? That is on the{" "}
        <span className="font-semibold text-ps-body">File</span> tab — the
        identifiers, the figures the portal will ask you to confirm, the file
        and somewhere to record what came back, in the order the portal asks
        for them.
      </p>

      <AnnexureIIPanel clientId={clientId} month={run?.month} />

      {/* POST-B-147: what TRACES makes from that annexure, delivered to each employee in the portal once a member shows it. */}
      <SalaryTdsCertificatesPanel clientId={clientId} month={run?.month} />

      {/* apex-payroll-yearend-09: the month actually selected on this shelf
          (e.g. "August 2026 - draft"), not the two tabs' own `new Date()`
          default — an initial value only, so switching the shelf's own
          dropdown afterwards does not reach back into either tab. */}
      <StatutoryTab clientId={clientId} initialMonth={run?.month} />
      <ReportsTab clientId={clientId} initialMonth={run?.month} />
    </div>
  );
}

// ─── 24Q Annexure II — the year-end deliverable ───────────────────────────────
//
// PAY-11. The endpoint has been finished since the payroll module was built and
// NOTHING CALLED IT. A CA closing a client's year had to produce the annual
// salary detail somewhere else, which is the deliverable the whole year of
// payroll exists to produce.
//
// IT IS NOT A FORM 16 AND MUST NOT LOOK LIKE ONE. CBDT Notification 09/2019
// makes Part B a TRACES download; an employer who prints their own has issued
// nothing. TRACES builds Part B from exactly one input — this annexure, filed
// with Q4 — so this is the honest thing to hand over, and the panel says so
// rather than leaving a CA to infer it.
//
// ON THE OUTPUTS SHELF, next to the ECR and the 24Q working paper, because it
// is an output. It is deliberately NOT on the deadline list: a deadline row is
// not a return.

function AnnexureIIPanel({ clientId, month }: { clientId: string; month?: string }) {
  // Default to the financial year of the month the shelf is showing, so a CA
  // who selected March 2027 is offered 2026-27 rather than today's year.
  const [fy, setFy] = useState(() => financialYearOfMonth(month));
  const [data, setData] = useState<AnnexureIIResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => { setFy(financialYearOfMonth(month)); }, [month]);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const res = await api.payroll.annexureII(clientId, fy);
      if (!res?.success) throw new Error(res?.error ?? "That did not load.");
      setData(objectWithLists<AnnexureIIResponse>(res.data, "problems"));
    } catch (e) {
      setData(null);
      setErr(e instanceof Error ? e.message : "That did not load.");
    } finally { setLoading(false); }
  }, [clientId, fy]);

  useEffect(() => { if (open) load(); }, [open, load]);

  const rows = data?.rows ?? [];
  const totals = data?.totals ?? {};

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ps-ink">
            Form 24Q Annexure II — annual salary detail
          </p>
          <p className="text-3xs text-ps-hint mt-1 max-w-[60ch]">
            Filed with Q4. TRACES builds each employee&apos;s Form 16 Part B from it —
            nothing here issues a certificate, and Part B is downloaded from TRACES
            (CBDT Notification 09/2019).
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0 max-sm:flex-wrap max-sm:shrink">
          <YearPicker value={fy} onChange={setFy} anchorMonth={month} size="sm" className="w-auto" />
          <button onClick={() => setOpen((v) => !v)}
            className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
            {open ? "Hide" : "Show"}
          </button>
          <button
            onClick={async () => {
              setBusy(true); setErr(null);
              try { await api.payroll.downloadAnnexureII(clientId, fy); }
              catch (e) { setErr(e instanceof Error ? e.message : "That did not download."); }
              finally { setBusy(false); }
            }}
            disabled={busy}
            className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
            {busy ? "Building…" : "Download CSV"}
          </button>
        </div>
      </div>

      {err && <Callout tone="problem">{err}</Callout>}

      {open && (loading ? <div className="mt-3"><TableSkeleton cols={6} rows={3} bare /></div> : (
        <div className="mt-3 space-y-3">
          {/* PROBLEMS BLOCK, GAPS DO NOT — and the two must not be one list.
              A gap is something only the employee holds (§17(2), a §10
              exemption, Chapter VI-A), and an annexure with no Chapter VI-A is
              correct for someone who declared none. */}
          {!!data?.problems?.length && (
            <div className="rounded-lg border border-state-problem-border bg-state-problem-surface p-3">
              <p className="text-2xs font-semibold text-state-problem">
                Not ready to file — {data.problems.length} problem{data.problems.length === 1 ? "" : "s"}
              </p>
              <ul className="mt-1 space-y-0.5">
                {data.problems.map((p, i) => (
                  <li key={i} className="text-2xs text-state-problem">· {p}</li>
                ))}
              </ul>
            </div>
          )}
          <GapList gaps={data?.gaps ?? []} tone="withheld"
                   title="What payroll cannot know — the employee holds these" />

          {rows.length === 0 ? (
            <p className="text-xs text-ps-hint py-6 text-center">
              No finalised payroll in {fy}, so there is no annual salary detail to show.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="py-1.5 pr-2">Employee</th>
                    <th className="py-1.5 pr-2">PAN</th>
                    <th className="py-1.5 pr-2">Regime</th>
                    <th className="py-1.5 pr-2 text-right">Months</th>
                    <th className="py-1.5 pr-2 text-right">Gross salary</th>
                    <th className="py-1.5 pr-2 text-right">Income u/h Salaries</th>
                    <th className="py-1.5 text-right">TDS</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.employee_id} className="border-b border-ps-border">
                      <td className="py-1.5 pr-2 text-ps-ink">{r.name}</td>
                      <td className="py-1.5 pr-2 font-mono text-3xs">{r.pan || "—"}</td>
                      <td className="py-1.5 pr-2">{r.regime === "new" ? "115BAC" : "Old"}</td>
                      <td className="py-1.5 pr-2 text-right">{r.months_paid}</td>
                      <td className="py-1.5 pr-2 text-right">{fmt(r.gross_salary_paise)}</td>
                      <td className="py-1.5 pr-2 text-right">{fmt(r.income_under_salaries_paise)}</td>
                      <td className="py-1.5 text-right">{fmt(r.tds_deducted_paise)}</td>
                    </tr>
                  ))}
                  <tr className="font-semibold text-ps-ink">
                    <td className="py-1.5 pr-2" colSpan={4}>
                      TOTAL · {totals.employees ?? rows.length} employee(s)
                    </td>
                    <td className="py-1.5 pr-2 text-right">{fmt(totals.gross_salary_paise ?? 0)}</td>
                    <td className="py-1.5 pr-2 text-right">{fmt(totals.income_under_salaries_paise ?? 0)}</td>
                    <td className="py-1.5 text-right">{fmt(totals.tds_paise ?? 0)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

// ─── Recording an EPFO filing ────────────────────────────────────────────────
//
// Three return types, and which one a month needs is a fact about what has
// already been accepted for it rather than a preference — the ECR download says
// which, in `required_returns`. This form defaults to Regular because that is
// what an untouched month needs, and offers the other two rather than deciding:
// the CA is reading the portal and knows what they just did.
//
// SUBMITTED IS NOT APPROVED. EPFO blocks a later month unless the earlier one is
// filed AND validated, and the challan cannot be generated until the return is
// approved, so only an approved return clears a month. The two are separate
// options here for that reason, not as a workflow nicety.

// ECRFilingForm MOVED to components/payroll/StatutoryHandoff.tsx, where the
// filing it records actually happens — and gained the thing it was missing:
// the return type now DEFAULTS to what EPFO is expecting, which the server
// already decides (domain/payroll/ecr_sequence.decide_returns). This one asked
// from scratch and defaulted to Regular whatever the month needed, and a
// Supplementary recorded as a Regular leaves the real Regular outstanding.

// ─── Setup Tab — the client's own statutory registrations ─────────────────────
//
// Migration 325. Three finished returns — the ECR, the ESIC contribution file
// and Form 24Q — are returns BY AN ESTABLISHMENT, and until this screen existed
// there was nowhere to record the number that identifies it. A CA retyped the
// 24Q deductor block by hand every quarter, for every client.
//
// The field LIST comes from the API, not from here. If the form held its own
// copy the two would drift, and a registration added to the table would be
// invisible until somebody remembered this file.

type IdentityField = { name: string; label: string; used_for: string };
type IdentityValues = Record<string, string | null>;
type PTRegistration = { state: string; ptrc_number?: string | null; ptec_number?: string | null };

function StatutoryIdentityTab({ clientId }: { clientId: string }) {
  const [fields, setFields] = useState<IdentityField[]>([]);
  const [values, setValues] = useState<IdentityValues>({});
  const [pt, setPt] = useState<PTRegistration[]>([]);
  const [loading, setLoading] = useState(true);
  // A failed load must not render as "this client has no registrations" — that
  // is the same mistake the 26/26 attendance default made, in the UI.
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [ptForm, setPtForm] = useState({ state: "", ptrc_number: "", ptec_number: "" });

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<{ identity: IdentityValues; pt_registrations: PTRegistration[]; fields: IdentityField[] }>(
        `/api/payroll/statutory-identity?client_id=${clientId}`);
      if (!res?.data) { setLoadFailed(true); return; }
      setFields(res.data.fields ?? []);
      setValues(res.data.identity ?? {});
      setPt(res.data.pt_registrations ?? []);
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  /** One field at a time, and only the field that changed.
   *
   *  The endpoint is PATCH-shaped on purpose: sending the whole object back
   *  would clear anything this form has not loaded, and a form that clears a
   *  TAN because somebody edited the LIN is the silent-write failure the whole
   *  table exists to end. */
  async function saveField(name: string, raw: string) {
    setSaving(name); setSaveError(null); setSaved(null);
    try {
      const res = await apiFetch<{ identity: IdentityValues }>("/api/payroll/statutory-identity", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, [name]: raw }),
      });
      const body = res as unknown as { success?: boolean; error?: string; detail?: string };
      if (body?.success === false || !res?.data) {
        // The server's own sentence, which names WHY a TAN was refused. A
        // generic "couldn't save" would hide the only useful part.
        setSaveError(body?.error || body?.detail || "Couldn't save — the request failed.");
        return;
      }
      setValues(res.data.identity ?? {});
      setSaved(name);
    } catch (e) {
      // a request that got no answer says that it is not known whether it was saved, not that it was not (POST-A-406)
      setSaveError(failureSentence(e, "Couldn't save — the request failed or timed out.", "write"));
    } finally {
      setSaving(null);
    }
  }

  async function savePt() {
    const state = ptForm.state.trim().toUpperCase();
    if (!/^[A-Z]{2}$/.test(state)) {
      setSaveError('State must be the two-letter code, e.g. "MH" or "KA".');
      return;
    }
    if (!ptForm.ptrc_number.trim() && !ptForm.ptec_number.trim()) {
      setSaveError("Enter a PTRC or a PTEC number.");
      return;
    }
    setSaving("pt"); setSaveError(null);
    try {
      const res = await apiFetch<PTRegistration>("/api/payroll/statutory-identity/pt", {
        method: "PUT",
        body: JSON.stringify({
          client_id: clientId, state,
          ptrc_number: ptForm.ptrc_number.trim(),
          ptec_number: ptForm.ptec_number.trim(),
        }),
      });
      const body = res as unknown as { success?: boolean; error?: string; detail?: string };
      if (body?.success === false) {
        setSaveError(body?.error || body?.detail || "Couldn't save the registration.");
        return;
      }
      setPtForm({ state: "", ptrc_number: "", ptec_number: "" });
      await load();
    } catch (e) {
      setSaveError(failureSentence(e, "Couldn't save — the request failed or timed out.", "write"));
    } finally {
      setSaving(null);
    }
  }

  async function removePt(state: string) {
    setSaving("pt"); setSaveError(null);
    try {
      // THE ANSWER IS READ (POST-A-391, the tenth write of this shape and the last in the app): it was awaited and dropped, so a refused removal reloaded the list and said nothing.
      const res = await apiFetch(`/api/payroll/statutory-identity/pt?client_id=${clientId}&state=${state}`,
                                 { method: "DELETE" });
      // `success` must be TRUE to count as accepted: apiFetch throws for an answer that is not JSON (a proxy's error page; a 204 with no body comes back as null) and an answer with no `success` is not an
      // acceptance, so only a success is read as one; the sentence is the page's own reading of the refusal (a string, or the 422's list of messages).
      if ((res as { success?: boolean } | null)?.success !== true) {
        setSaveError(refusalText(res) ?? "Couldn't remove the registration.");
        return;
      }
      await load();
    } catch (e) {
      setSaveError(failureSentence(e, "Couldn't remove the registration.", "write"));
    } finally {
      setSaving(null);
    }
  }

  if (loading) return <div className="p-5"><CardGridSkeleton count={4} /></div>;

  if (loadFailed) {
    return (
      <div className="p-5">
        <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
          <p className="text-sm text-state-problem font-medium mb-2">
            Couldn&apos;t load this client&apos;s registrations — the request failed.
          </p>
          <p className="text-xs text-ps-label mb-3">
            This is not the same as having none recorded, so nothing is shown either way.
          </p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-5 space-y-4">
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <h2 className="text-sm font-semibold text-ps-ink">Statutory registrations</h2>
        <p className="text-2xs text-ps-label mt-0.5">
          The numbers this client&apos;s own returns are filed under. Form 24Q carries the TAN;
          the EPFO and ESIC portals take the establishment from the login, so those two are
          shown beside the file rather than in it.
        </p>
      </div>

      {saveError && <Callout tone="problem">{saveError}</Callout>}

      <div className="bg-white rounded-xl border border-ps-border divide-y divide-ps-border shadow-sm">
        {fields.map(f => (
          <IdentityRow
            key={f.name}
            field={f}
            value={values[f.name] ?? ""}
            saving={saving === f.name}
            justSaved={saved === f.name}
            onSave={v => saveField(f.name, v)}
          />
        ))}
      </div>

      {/* ── Professional tax, one registration per state ─────────────────── */}
      <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Professional tax registrations</h2>
          <p className="text-2xs text-ps-label mt-0.5">
            One per state: professional tax is set by each state. The PTRC is the
            employer&apos;s authority to <em>deduct</em> from employees and deposit; the PTEC is the
            entity&apos;s own enrolment. A payroll run reports any state it deducts in with no PTRC here.
          </p>
        </div>

        {pt.length > 0 && (
          <div className="ps-table-scroll"><table className="w-full text-xs">
            <thead>
              <tr className="text-left text-3xs text-ps-label border-b border-ps-border bg-ps-bg">
                <th className="py-1.5">State</th><th>PTRC</th><th>PTEC</th><th></th>
              </tr>
            </thead>
            <tbody>
              {pt.map(r => (
                <tr key={r.state} className="border-b border-ps-border">
                  <td className="py-1.5 font-medium text-ps-ink">{r.state}</td>
                  <td className="text-ps-body">{r.ptrc_number || <span className="text-ps-hint">—</span>}</td>
                  <td className="text-ps-body">{r.ptec_number || <span className="text-ps-hint">—</span>}</td>
                  <td className="text-right">
                    <Button variant="plain" size="none" onClick={() => removePt(r.state)} disabled={saving === "pt"}
                      className="text-2xs text-state-problem hover:underline disabled:opacity-50">Remove</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}

        <div className="grid grid-cols-4 gap-2 items-end">
          <Field label="State code" value={ptForm.state} placeholder="MH"
            onChange={v => setPtForm({ ...ptForm, state: v.toUpperCase().slice(0, 2) })} />
          <Field label="PTRC number" value={ptForm.ptrc_number} placeholder="27123456789P"
            onChange={v => setPtForm({ ...ptForm, ptrc_number: v })} />
          <Field label="PTEC number" value={ptForm.ptec_number} placeholder="optional"
            onChange={v => setPtForm({ ...ptForm, ptec_number: v })} />
          <Button variant="plain" size="none" onClick={savePt} disabled={saving === "pt"}
            className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">
            {saving === "pt" ? "Saving…" : "Add"}
          </Button>
        </div>
      </div>
    </div>
  );
}

/** One registration, edited and saved on its own.
 *
 *  Deliberately not part of a single Save-all button: the endpoint writes only
 *  the field it is sent, and a form that posted every field would clear the
 *  ones this screen happened not to load. */
function IdentityRow({ field, value, saving, justSaved, onSave }: {
  field: IdentityField; value: string; saving: boolean; justSaved: boolean;
  onSave: (v: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => { setDraft(value); }, [value]);
  const dirty = draft !== value;

  return (
    <div className="p-3 flex items-end gap-3">
      <div className="flex-1">
        <label className="block text-2xs font-medium text-ps-body">{field.label}</label>
        <p className="text-3xs text-ps-hint mb-1">{field.used_for}</p>
        <input aria-label={field.label}
          value={draft}
          onChange={e => setDraft(e.target.value)}
          placeholder="Not recorded"
          className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs text-ps-ink outline-none focus:border-brand"
        />
      </div>
      <button onClick={() => onSave(draft)} disabled={saving || !dirty}
        className="px-3 py-1.5 text-xs rounded-lg border border-ps-border text-ps-body hover:bg-ps-bg disabled:opacity-40 shrink-0">
        {saving ? "Saving…" : justSaved && !dirty ? "Saved" : "Save"}
      </button>
    </div>
  );
}

// ─── Shared Components ────────────────────────────────────────────────────────

function StatCard({ icon, label, value }: { icon: React.ReactNode; label: string; value: string | number }) {
  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
      <div className="flex items-center gap-1.5 mb-1">{icon}<span className="text-3xs text-ps-hint">{label}</span></div>
      <p className="text-2xl font-bold text-ps-ink">{value}</p>
    </div>
  );
}

function SummaryRow({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-3xs text-ps-hint">{label}</p>
      <p className="text-sm font-semibold text-ps-ink">{value}</p>
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    draft:     "bg-ps-muted text-ps-label",
    review:    "bg-state-attention-surface text-state-attention",
    finalized: "bg-state-working-surface text-state-working",
    paid:      "bg-state-ready-surface text-state-ready",
  };
  return <span className={cn("text-3xs font-medium px-1.5 py-0.5 rounded capitalize", map[status] || map.draft)}>{status}</span>;
}

function Field({ label, value, onChange, placeholder, type = "text" }: { label: string; value: string; onChange: (v: string) => void; placeholder?: string; type?: string }) {
  return (
    <div>
      <label className="block text-2xs text-ps-label mb-0.5">{label}</label>
      <input aria-label={label} type={type} value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder}
        className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs text-ps-ink outline-none focus:border-brand" />
    </div>
  );
}

// ─── Payroll switch (migration 332) ──────────────────────────────────────────

/** Whether this firm runs payroll for this client, and — for whoever may
 *  change that — the one control that does.
 *
 *  THIS IS WHERE THE SWITCH HAS TO LIVE. The only other one is on the firm
 *  rail's One-time Earnings tab, whose client picker lists clients that
 *  already have an EMPLOYEE — and POST /employees refuses until payroll is
 *  switched on. So a client with no employees could never be switched on from
 *  any screen: a deadlock, not an inconvenience. This page opens for every
 *  client, which is why the backend's "not switched on" refusal and the firm
 *  hub both point here.
 *
 *  THE STATE IS THE SERVER'S, from GET /client-states, and a client that
 *  endpoint does not list is OFF — the same rule assert_payroll_enabled
 *  applies ("no row means not enabled"). A read that FAILED is a third state
 *  and says so: reporting it as "off" would send a CA looking for a Partner
 *  to switch on something that may already be on.
 *
 *  WHO SEES THE BUTTON is `can("payroll", "enable")` — the caller's resolved
 *  permission, per person since migration 403, and exactly what rbac() will
 *  decide on the PUT (Partner-only by role). A role check would offer the
 *  button to a Partner whose access has been narrowed and hide it from anyone
 *  granted it. Everyone else is told who can. A refusal is still reported as
 *  itself, never as "payroll is off". */
function PayrollEnablementLine({ clientId }: { clientId: string }) {
  const { can, resolved } = usePermissions();
  const mayEnable = can("payroll", "enable");
  /** null while unknown — not yet read, or the read failed. */
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [enableSaving, setEnableSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  // A client switch in the workspace changes clientId without remounting, so
  // an answer that arrives for the previous client must not land on this one.
  const asked = useRef(clientId);

  const load = useCallback(async () => {
    if (!clientId) return;
    asked.current = clientId;
    setEnabled(null);
    setReadError(null);
    setMsg(null);
    try {
      const res = await api.payroll.payrollClientStates(undefined, clientId) as {
        success?: boolean; error?: string | null; data?: unknown;
      };
      if (asked.current !== clientId) return;
      if (res?.success === false) throw new Error(res.error || "the server refused the read");
      const payload = objectOrNull<{ clients?: unknown }>(res?.data);
      // A payload with no client LIST is a failed read, not an empty one: an
      // empty list would make every client "off", which is the false answer
      // this line exists to stop giving.
      if (!payload || !Array.isArray(payload.clients)) {
        throw new Error("the answer carried no client list");
      }
      const row = arrayOrEmpty<{ client_id?: string; payroll_enabled?: boolean }>(payload.clients)
        .find((c) => c?.client_id === clientId);
      setEnabled(Boolean(row?.payroll_enabled));
    } catch (e) {
      if (asked.current !== clientId) return;
      // Trailing full stop dropped: the sentence around it supplies its own.
      setReadError(e instanceof Error && e.message
        ? e.message.replace(/[.\s]+$/, "") : "the request failed or timed out");
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load]);

  async function switchOn() {
    setEnableSaving(true);
    setMsg(null);
    try {
      const res = await api.payroll.setPayrollEnabled({ client_id: clientId, enabled: true }) as {
        success?: boolean; error?: string | null; detail?: string;
      };
      if (res?.success === false) {
        // A refusal that came without words is reported as what happened. It used to say "Only a Partner can switch payroll on", a reason
        // nobody had read off the answer, and untrue since the switch is a permission a Partner can tick for somebody else.
        setMsg(res.error || res.detail || "Payroll could not be switched on for this client.");
        return;
      }
      setEnabled(true);
      setMsg("Payroll switched on for this client.");
    } catch (e) {
      // lib/api throws with the server's own sentence, so a 403 from rbac()
      // reads as the permission refusal it is — not as "payroll is off",
      // which would send the CA in a circle.
      setMsg(e instanceof Error ? e.message : "Could not switch payroll on for this client.");
    } finally {
      // In a finally so a thrown request cannot leave the button disabled —
      // scripts/loading-flags.test.ts checks exactly this.
      setEnableSaving(false);
    }
  }

  if (!clientId) return null;

  return (
    <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      {readError !== null ? (
        <>
          <span className="text-state-problem">
            Couldn&apos;t check whether payroll is switched on for this client: {readError}.
          </span>
          <button onClick={() => void load()}
            className="px-2 py-0.5 border border-ps-border rounded-lg text-ps-body hover:bg-ps-bg">
            Retry
          </button>
        </>
      ) : enabled === null ? (
        <LoadingRegion label="Checking whether payroll is switched on"><SkeletonText lines={3} /></LoadingRegion>
      ) : enabled ? (
        <span className="text-ps-body">Payroll is <strong>on</strong> for this client.</span>
      ) : (
        <>
          <span className="text-ps-body">
            Payroll is <strong>off</strong> for this client — nothing payroll can be
            created for them until it is switched on. Anything already recorded stays readable.
            {resolved && !mayEnable && " Switching it on needs the permission to switch payroll on, which a Partner holds and can give."}
          </span>
          {mayEnable && (
            <Button variant="plain" size="none" onClick={() => switchOn()} disabled={enableSaving}
              className="px-2.5 py-1 rounded-lg bg-gold text-brand-dark font-medium disabled:opacity-50">
              {enableSaving ? "Switching on…" : "Switch on"}
            </Button>
          )}
        </>
      )}
      {msg && <span role="status" className="text-ps-body">{msg}</span>}
    </div>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export default function PayrollPage() {
  const { clientId, client: openClient } = useClientNav();
  const [tab, setTab] = useState<Tab>("inputs");
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [openDocTab, setOpenDocTab] = useState<string | null>(null);
  const [firmId, setFirmId] = useState<string>("");

  useEffect(() => { getFirmId().then(setFirmId).catch(() => {}); }, []);

  const TABS: { id: Tab; label: string; icon: React.ElementType }[] = [
    { id: "inputs",   label: "Inputs",   icon: Users },
    { id: "register", label: "Register", icon: Play },
    { id: "release",  label: "Release",  icon: TrendingUp },
    { id: "outputs",  label: "Outputs",  icon: Download },
    // FILE — the handoff. Separate from Outputs on purpose: Outputs is a shelf
    // ("give me the file"), this is the screen a CA works from with the portal
    // open in the next tab ("what do I type in this box"). Track F, phase F3.
    { id: "file",     label: "File",     icon: Upload },
    // BONUS — annual, not monthly, which is why it is its own tab and not a
    // panel under Outputs: §19 makes it due eight months after the year's
    // close, on a date nothing else in payroll shares.
    { id: "bonus",    label: "Bonus",    icon: Scale },
    // OPENING — what a client that came over part-way through the year had already paid and withheld (POST-A-082).
    { id: "opening",  label: "Opening",  icon: History },
    { id: "setup",    label: "Setup",    icon: Settings },
  ];

  // ACC-22 — a ledger row's drill-through arrives as ?tab=<id>&doc=<uuid>. Both
  // payroll sources (the accrual and the disbursement) stamp the RUN, so the
  // Register tab is where they land. Declared AFTER TABS so the validation
  // reads the screen's own list rather than a second copy of it; read in an
  // effect because this page is part of a static export.
  // Reactive, not mount-only: a same-route drill-through (e.g. from the
  // ledger) changes only the query string and does not remount this page, so
  // reading window.location.search once on mount misses it — the tab stays
  // wherever it was and the address bar disagrees with the screen.
  // useSearchParams() re-renders this effect on every URL change, mount or
  // not, and TABS is still not a dependency: rebuilt every render with the
  // same content, it would otherwise re-run this and undo the reader's own
  // tab click.
  // apex-sales-purchases-09: keyed on the searchParams OBJECT this used to
  // re-run on every unrelated query-string write elsewhere on the page and
  // snap the tab back to whatever ?tab= still said. Keyed on the tab/doc
  // VALUES instead, so it only re-fires when one of those actually changes.
  const tabDeepLinkParams = useSearchParams();
  const tabParam = tabDeepLinkParams.get("tab");
  const docParam = tabDeepLinkParams.get("doc");
  useEffect(() => {
    const { tab: t, doc } = openedAt(tabDeepLinkParams.toString());
    if (t && TABS.some((x) => x.id === t)) setTab(t as Tab);
    setOpenDoc(doc);
    // The tab the document arrived WITH: a run's id rings a row on Register and a settlement's opens on Inputs, so one tab's id
    // must not be read as the other's when the reader moves between tabs.
    setOpenDocTab(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, docParam]);

  return (
    <div className="flex flex-col h-full bg-ps-bg">
      {/* Header */}
      <div className="bg-white border-b border-ps-border px-5 py-4 shrink-0">
        <PageHeader
          icon={<Users size={16} className="text-brand" />}
          title="Payroll"
          className="mb-3"
        />
        <PayrollEnablementLine clientId={clientId} />
        {/* POST-A-534. The firm's own practice is in no list of the firm's clients, so the firm-level payroll screens, whose
            pickers are those lists, could not be opened for it. Each takes `?client=` and offers the practice only when opened
            for it (lib/payroll/openedFor); these links are the way in, and they are shown on the practice's own page alone. */}
        {openClient?.is_internal === true && (
          <p data-own-payroll-screens className="mb-3 text-xs text-ps-label">
            For the firm&apos;s own payroll:{" "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/attendance/", clientId)}>Attendance</Link>{" · "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/statutory/", clientId)}>Statutory position</Link>{" · "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/declarations/", clientId)}>Investment declarations</Link>{" · "}
            <Link className="text-brand hover:underline" href={openedForHref("/payroll/reports/", clientId)}>Reports</Link>
          </p>
        )}
        <div className="ps-tabs flex items-center gap-0.5">
          {TABS.map(t => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg transition-colors",
                tab === t.id ? "bg-brand text-white" : "text-ps-label hover:text-ps-ink hover:bg-ps-muted"
              )}
            >
              <t.icon size={12} />
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto">
        {/* INPUTS — who is paid this month, and on what terms. The overview
            leads, because a month starts by looking at what changed. */}
        {tab === "inputs" && (
          <div className="space-y-6">
            <DashboardTab clientId={clientId} />
            <EmployeesTab clientId={clientId} />
            <SalaryStructuresTab clientId={clientId} firmId={firmId} />
          </div>
        )}
        {/* POST-A-096: a ledger row's settlement arrives as ?tab=inputs&doc=<settlement id> and opens the settlement AS RECORDED. The
            leaver's drawer computes a new one, so it is not where the document is. Closing takes the doc off the address too, so a
            reload does not open it again. */}
        {tab === "inputs" && openDoc && openDocTab === "inputs" && (
          <RecordedSettlementDialog clientId={clientId} settlementId={openDoc}
            onClose={() => {
              setOpenDoc(null);
              const q = new URLSearchParams(window.location.search);
              q.delete("doc");
              const qs = q.toString();
              window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
            }} />
        )}
        {/* REGISTER — compute the month and read it employee by employee. */}
        {tab === "register" && <RunsTab clientId={clientId} firmId={firmId} openDoc={openDoc} />}
        {/* RELEASE — lock, pay, and (rarely) reverse. One lifecycle, one place. */}
        {tab === "release"  && <ReleaseTab clientId={clientId} />}
        {/* OUTPUTS — this client-month's shelf, every file server-built. */}
        {tab === "outputs"  && <OutputsTab clientId={clientId} />}
        {/* FILE — every statutory settlement this month raises, in the order
            its portal asks for it. It transmits nothing and asks for no
            credential; see components/payroll/StatutoryHandoff.tsx. */}
        {tab === "file"     && <StatutoryHandoff clientId={clientId} />}
        {/* BONUS — the Payment of Bonus Act 1965 register for an accounting
            year. §10's minimum is a debt whether or not there is a surplus. */}
        {tab === "bonus"    && <BonusRegisterTab clientId={clientId} />}
        {tab === "opening"  && <OpeningPositionsTab clientId={clientId} />}
        {tab === "setup"    && <StatutoryIdentityTab clientId={clientId} />}
      </div>
    </div>
  );
}

// ─── Salary Structures Tab ────────────────────────────────────────────────────

function SalaryStructuresTab({ clientId, firmId }: { clientId: string; firmId: string }) {
  const [structures, setStructures] = useState<SalaryStructure[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState({ name: "", basic_percent: "40", hra_percent: "20", pf_applicable: true, esi_applicable: true });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // M17: distinguish a failed fetch from a client with no salary structures.
  const [loadFailed, setLoadFailed] = useState(false);
  // PAY-11. salary_structures has existed since migration 054 and nothing ever
  // read it — the template was a card a CA could look at while still keying
  // every employee's basic, HRA and DA in one at a time.
  const [applying, setApplying] = useState<SalaryStructure | null>(null);
  const [roster, setRoster] = useState<Employee[]>([]);
  const [applied, setApplied] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<SalaryStructure[]>(`/api/payroll/salary-structures?client_id=${clientId}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); return; }
      setStructures(res.data || []);
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // The roster is loaded once beside the structures rather than per modal
  // open: it is one query either way and the modal is opened repeatedly while
  // a CA works down a list of grades.
  useEffect(() => {
    (async () => {
      try {
        const res = await apiFetch<Employee[]>(`/api/payroll/employees?client_id=${clientId}`);
        setRoster(res?.data ?? []);
      } catch { setRoster([]); }
    })();
  }, [clientId]);

  async function addStructure() {
    // A structure's percentages are applied to every employee it is put on, so
    // one that parsed wrong is wrong for a whole client's roster, every month.
    const basicBps = bpsFromPercentInput(form.basic_percent);
    const hraBps = bpsFromPercentInput(form.hra_percent);
    if (basicBps === null || hraBps === null) {
      setSaveError("Basic % and HRA % must be plain percentages, e.g. 50 or 40.5 — without commas.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      const res = await apiFetch("/api/payroll/salary-structures", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, firm_id: firmId, ...form,
                               basic_percent: basicBps / 100, hra_percent: hraBps / 100 }),
      }) as { success?: boolean; error?: string | null } | null;
      // task #229: previously discarded — a rejected structure looked identical
      // to a saved one, and the modal closed as if it had worked.
      if (!res || res.success === false) {
        setSaveError(refusalText(res) ?? "Could not save the salary structure — the request failed.");
        return;
      }
      await load();
      setShowAdd(false);
    } catch (e) {
      setSaveError(failureSentence(e, "Could not save the salary structure — the request failed.", "write"));
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <div className="p-4 sm:p-6"><CardGridSkeleton count={4} /></div>;

  if (loadFailed) return (
    <div className="p-4 sm:p-6">
      <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
        <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load salary structures — the request failed or timed out.</p>
        <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
      </div>
    </div>
  );

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm font-semibold text-ps-ink">Reusable Salary Templates</p>
        <button onClick={() => setShowAdd(!showAdd)} className="flex items-center gap-1.5 px-3 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover">
          <Plus size={13} /> Add Structure
        </button>
      </div>
      {showAdd && (
        <div className="bg-ps-bg rounded-xl border border-ps-border p-4 space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Structure Name *" value={form.name} onChange={v => setForm(f => ({...f, name: v}))} placeholder="e.g. Standard Grade A" />
            <Field label="Basic %" value={form.basic_percent} onChange={v => setForm(f => ({...f, basic_percent: v}))} type="number" />
            <Field label="HRA %" value={form.hra_percent} onChange={v => setForm(f => ({...f, hra_percent: v}))} type="number" />
          </div>
          <div className="flex items-center gap-4">
            {(["pf_applicable", "esi_applicable"] as const).map(k => (
              <label key={k} className="flex items-center gap-1.5 text-xs text-ps-label cursor-pointer">
                <input type="checkbox" checked={form[k]} onChange={e => setForm(f => ({...f, [k]: e.target.checked}))} />
                {k === "pf_applicable" ? "PF" : "ESI"}
              </label>
            ))}
          </div>
          {saveError && <Callout tone="problem">{saveError}</Callout>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={addStructure} disabled={saving} className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">{saving ? "Saving…" : "Save"}</Button>
            <button onClick={() => setShowAdd(false)} className="px-4 py-1.5 text-xs text-ps-label border border-ps-border rounded-lg">Cancel</button>
          </div>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        {structures.length === 0 && (
          <div className="col-span-2 bg-white rounded-xl border border-ps-border shadow-sm">
            <EmptyState
              icon={<FileText size={28} />}
              className="py-10"
              title="No salary structures yet"
              description="A structure is a reusable split of pay into basic and HRA. Create one, then apply it to employees instead of keying each of them in by hand."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["payroll", "write"]} icon={<Plus size={14} />} label="Add Structure"
                    onClick={() => setShowAdd(true)} />
                </EmptyStateActions>
              }
            />
          </div>
        )}
        {structures.map(s => (
          <div key={s.id} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <p className="font-semibold text-sm text-ps-ink">{s.name}</p>
            <div className="mt-2 space-y-1 text-2xs text-ps-label">
              <p>Basic {s.basic_percent}% · HRA {s.hra_percent}%</p>
              <p>{s.pf_applicable ? "PF ✓" : "PF ✗"} · {s.esi_applicable ? "ESI ✓" : "ESI ✗"}</p>
            </div>
            <button onClick={() => { setApplying(s); setApplied(null); }}
              className="mt-3 px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
              Apply to employees
            </button>
          </div>
        ))}
      </div>

      {applied && (
        <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">{applied}</p>
      )}

      {applying && (
        <ApplyStructureModal
          structureId={applying.id}
          structureName={applying.name}
          clientId={clientId}
          employees={roster}
          onClose={() => setApplying(null)}
          onApplied={(text) => { setApplied(text); setApplying(null); }}
        />
      )}
    </div>
  );
}

// ─── Reports Tab ──────────────────────────────────────────────────────────────

export function ReportsTab({ clientId, initialMonth }: { clientId: string; initialMonth?: string }) {
  // apex-payroll-yearend-09: threaded from the Outputs shelf's own selected
  // run (see OutputsTab) rather than always defaulting to the calendar's
  // current month — an initial value only; the month control below is this
  // tab's own after the first render.
  const now = istToday();
  const defaultMonth = initialMonth
    || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const [month, setMonth] = useState(defaultMonth);
  const [data, setData] = useState<SalaryRegister | null>(null);
  const [loading, setLoading] = useState(false);
  // M17: a failed salary-register fetch must not render blank — that reads as
  // "no salary data" when the request actually failed.
  const [loadFailed, setLoadFailed] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<SalaryRegister>(`/api/payroll/reports/salary-register?client_id=${clientId}&month=${month}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); setData(null); return; }
      setData(objectWithLists<SalaryRegister>(res.data, "slips"));
    } catch {
      setLoadFailed(true); setData(null);
    } finally {
      setLoading(false);
    }
  }

  // The file is built by the SERVER, from the full slip row. This screen shows
  // eight columns; the register a CA hands over has twenty-eight — attendance,
  // employer contributions, EDLI, the admin charge and one-time earnings among
  // them. Exporting what is on screen would produce a document that does not
  // reconcile to the bank advice.
  async function downloadRegister(): Promise<void> {
    setDownloading(true); setDownloadError(null);
    try {
      await api.payroll.downloadSalaryRegister(clientId, month);
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "Could not build the register");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 max-sm:flex-wrap">
        <input aria-label="Payroll month" type="month" value={month} onChange={e => setMonth(e.target.value)}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm outline-none focus:border-brand" />
        <button onClick={load} disabled={loading} className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">
          {loading ? "Loading…" : "Load Salary Register"}
        </button>
        <button onClick={downloadRegister} disabled={downloading}
          className="px-4 py-1.5 border border-ps-border text-xs rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-50">
          {downloading ? "Building…" : "Download CSV"}
        </button>
      </div>
      {downloadError && <p className="text-2xs text-state-problem">{downloadError}</p>}
      {/* A read the Load button starts (POST-A-449): the button keeps its own label, and the place the register will be drawn
          says what is being read, and that the server may be waking up, while the read is out. */}
      {loading && (
        <LoadingRegion label="Loading the salary register" className="text-xs text-ps-hint">
          <p>Loading the salary register for {formatMonthYear(month)}…</p>
        </LoadingRegion>
      )}
      {(data?.slips?.length ?? 0) > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-4 py-3 border-b border-ps-border flex items-center justify-between">
            <p className="text-xs font-semibold text-ps-ink">Salary Register — {formatMonthYear(month)}</p>
            <span className="text-2xs text-ps-hint">{data!.slips.length} employees</span>
          </div>
          <table className="w-full text-2xs">
            <thead>
              <tr className="bg-ps-bg border-b border-ps-border">
                {["Employee", "PAN", "Gross", "PF", "ESI", "PT", "TDS", "Net"].map(h => (
                  <th key={h} className="px-3 py-2 text-left text-3xs font-semibold text-ps-label">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {data!.slips.map((s) => (
                <tr key={s.id}>
                  <td className="px-3 py-2 text-ps-ink font-medium">{s.payroll_employees?.name}</td>
                  <td className="px-3 py-2 font-mono text-ps-hint">{s.payroll_employees?.pan || "—"}</td>
                  <td className="px-3 py-2 font-mono">{fmt(s.gross_paise)}</td>
                  <td className="px-3 py-2 font-mono text-money-out">
                    {fmt(s.pf_employee_paise)}
                    {s.pf_on_actual_wages && (
                      <span title="PF on actual wages (elected) — not limited to the wage ceiling"
                        className="ml-1 text-3xs text-ps-hint">actual</span>
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono text-money-out">{fmt(s.esi_employee_paise)}</td>
                  <td className="px-3 py-2 font-mono text-money-out">{fmt(s.pt_paise)}</td>
                  <td className="px-3 py-2 font-mono text-money-out">{fmt(s.tds_paise)}</td>
                  <td className="px-3 py-2 font-mono font-semibold text-money-in">{fmt(s.net_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {loadFailed && !loading && (
        <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
          <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the salary register — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      )}
      {data && !data.slips?.length && <p className="text-center text-sm text-ps-hint py-8">No salary data for {formatMonthYear(month)}</p>}
    </div>
  );
}
