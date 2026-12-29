"use client";

/**
 * Attendance & Leave Management — PracticeSync AI
 * All leave/attendance data stored per employee per month/year.
 *
 * LOP (Loss of Pay) = Working Days - Days Present - CL - SL - EL, and the
 * SERVER is the authority on it (domain/payroll/attendance.py). This page no
 * longer writes public.attendance directly, for two reasons:
 *
 *   1. calcLOP below floors the remainder at zero, so 26 days present plus
 *      four days' casual leave in a 26-day month became "no loss of pay" and a
 *      full month's salary. The endpoint refuses that row instead; the floor
 *      survives here only to render the same number for a row that IS valid,
 *      and a negative remainder is now shown as the contradiction it is.
 *
 *   2. Save used to upsert `Object.values(attendance)` — the whole editor,
 *      which seeds a default 26/26 row for every employee that has none. One
 *      press therefore asserted a confident full month for the entire firm's
 *      roster, and payroll_slips.attendance_entered (migration 324) then read
 *      true for everybody. Only TOUCHED employees are sent now.
 */

import { useState, useEffect, useCallback, useRef } from "react";
import { CalendarCheck, Save, Upload, Download, Edit2, Check, X, Plus, Trash2, AlertTriangle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { getFirmId } from "@/lib/data/getFirmId";
import { api } from "@/lib/api";
import type { OvertimeRates, PayrollAttendanceBoard, PayrollLeaveLedger } from "@/lib/api";
import { leaveApi, type LeaveSheet, type LeaveSheetDays } from "@/lib/api/leave";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { ATTENDANCE_EXPORT_NOTE, attendanceExportRows, type AttendanceExportRow } from "@/lib/payroll/attendanceExport";
import { paiseFromRupeeInput, parseQuantity } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";
import type { Column } from "@/lib/table/types";
import { PageHeader } from "@/components/ui/page-header";
import { istToday } from "@/lib/dateMath";
import { SectionPlaceholder, PagePlaceholder } from "@/components/ui/page-frame";

// ── Types ──────────────────────────────────────────────────────────────────

type Employee = {
  id: string;
  name: string;
  designation: string;
  /** The endpoint is client-scoped, as the rest of the app is; this page is
   *  the firm-wide rail, so a save fans out one request per client. */
  client_id: string;
};

type AttendanceRow = {
  employee_id: string;
  working_days: number;
  days_present: number;
  casual_leaves: number;
  sick_leaves: number;
  earned_leaves: number;
  /** Paid leave that is none of the three: a client's own kind (migration 981). */
  other_leaves: number;
};

/** One extra amount paid in this month that is NOT a monthly rate.
 *
 *  The three booleans are three different Acts asking three different
 *  questions, and the browser must never guess any of them — the server
 *  proposes them (GET /one-time-earnings/defaults) and the row records what
 *  was saved:
 *
 *    pf_wages   from 21-11-2025, s.2(88) of the Code on Social Security
 *    esi_wages  (the same answer for both; ESIC's circular of 11-12-2025);
 *               before it, EPF Act s.2(b) and ESI Act s.2(22), whose
 *               interval test is why "paid every" is still asked.
 *    taxable    IT Act s.17(1)(iv). False only for a real reimbursement.
 *
 *  `amount_rs` is the typed string, kept as typed. It becomes paise through
 *  paiseFromRupeeInput, which REFUSES anything that is not an amount —
 *  parseFloat("1,25,000") is 1, and a CA types amounts that way.
 */
type EarningRow = {
  key: string;
  employee_id: string;
  kind: string;
  label: string;
  amount_rs: string;
  /** Hours of overtime or number of shifts, and what each is paid (₹), as typed. Where both are given the server works out the amount. */
  quantity: string;
  rate_rs: string;
  pf_wages: boolean;
  esi_wages: boolean;
  taxable: boolean;
  payment_interval_months: number | null;
  /** The sentence the server returns where a saved row disagrees with the
   *  statutory default. Shown, never enforced — a CA may know something the
   *  default cannot, but a disagreement in what the ECR is built from should
   *  not be silent. */
  divergence?: string | null;
};

const EARNING_KINDS = [
  { value: "incentive",     label: "Incentive" },
  { value: "bonus",         label: "Bonus" },
  { value: "ex_gratia",     label: "Ex-gratia" },
  { value: "arrears",       label: "Arrears" },
  { value: "commission",    label: "Commission" },
  { value: "reimbursement", label: "Reimbursement" },
  { value: "overtime",      label: "Overtime" },
  { value: "shift",         label: "Shift or night allowance" },
  { value: "other",         label: "Other" },
  { value: "joining",       label: "Paid or due before joining" },
  { value: "terms_changed", label: "Compensation for changed terms" },
  { value: "keyman",        label: "Keyman insurance policy" },
];

/** The kinds that may be a number at a rate, and what the number counts (`domain/payroll/overtime.UNIT`). */
const COUNTED: Record<string, "hours" | "shifts"> = { overtime: "hours", shift: "shifts" };
const isCounted = (r: { kind: string; quantity: string; rate_rs: string }) => r.kind in COUNTED && (r.quantity.trim() !== "" || r.rate_rs.trim() !== "");

/** So many hours or shifts at a rate, under the amount the server works out from them. A blank rate of overtime is the least rate, and the box says so. */
function CountedAtARate({ row, unit, least, disabled, onChange }: {
  row: EarningRow; unit: "hours" | "shifts"; least: number | null; disabled: boolean; onChange: (patch: Partial<EarningRow>) => void;
}) {
  const box = "border rounded px-2 py-1 text-xs text-right";
  return (
    <div className="mt-1 flex items-center gap-1 text-2xs text-ps-label">
      <input aria-label={unit === "hours" ? "Hours of overtime" : "Number of shifts"} className={`${box} w-16`} inputMode="decimal" value={row.quantity} disabled={disabled}
        placeholder={unit} onChange={e => onChange({ quantity: e.target.value, amount_rs: "" })} />
      <span>at ₹</span>
      <input aria-label={unit === "hours" ? "Rate for an hour (₹)" : "Rate for a shift (₹)"} className={`${box} w-20`} inputMode="decimal" value={row.rate_rs} disabled={disabled}
        placeholder={least === null ? "rate" : (least / 100).toFixed(2)} onChange={e => onChange({ rate_rs: e.target.value, amount_rs: "" })} />
    </div>
  );
}

type LeaveBalance = {
  id?: string;
  employee_id: string;
  year: number;
  // NULL where no leave_balances row exists for this employee and year — an
  // entitlement nobody has recorded, which is not the same fact as an
  // entitlement of zero and is certainly not the same as 12 (PAY-24). The
  // loader used to substitute 12/12/15 here, so a CA could not tell an
  // allotment their firm had agreed from one this screen had invented, and
  // "Remaining" was computed against the invention.
  casual_leave_balance: number | null;
  sick_leave_balance: number | null;
  earned_leave_balance: number | null;
  // Used — derived from attendance records
  casual_used?: number;
  sick_used?: number;
  earned_used?: number;
};

const ATTENDANCE_IMPORT_COLUMNS = [
  { key: "employee_name",  label: "Employee Name",   required: true,  hint: "Must match existing employee" },
  { key: "working_days",   label: "Working Days",    required: true,  hint: "e.g. 26" },
  { key: "days_present",   label: "Days Present",    required: true,  hint: "e.g. 24" },
  { key: "casual_leaves",  label: "Casual Leaves",   required: false, hint: "e.g. 1" },
  { key: "sick_leaves",    label: "Sick Leaves",     required: false, hint: "e.g. 0" },
  { key: "earned_leaves",  label: "Earned Leaves",   required: false, hint: "e.g. 1" },
  { key: "other_leaves",   label: "Other Paid Leaves", required: false, hint: "e.g. 0" },
];

/** The five attendance boxes' names, from the same columns the import reads, so a box and its column heading cannot be worded two ways. */
const ATTENDANCE_FIELD_LABEL: Record<string, string> = Object.fromEntries(ATTENDANCE_IMPORT_COLUMNS.map(c => [c.key, c.label]));

const ATTENDANCE_EXPORT_COLUMNS: Column<AttendanceExportRow>[] = [
  { key: "name",           header: "Employee",       accessor: (r) => r.name },
  { key: "designation",    header: "Designation",    accessor: (r) => r.designation },
  { key: "status",         header: "Status",         accessor: (r) => r.status },
  { key: "working_days",   header: "Working Days",   accessor: (r) => r.working_days },
  { key: "days_present",   header: "Days Present",   accessor: (r) => r.days_present },
  { key: "casual_leaves",  header: "CL",             accessor: (r) => r.casual_leaves },
  { key: "sick_leaves",    header: "SL",             accessor: (r) => r.sick_leaves },
  { key: "earned_leaves",  header: "EL",             accessor: (r) => r.earned_leaves },
  { key: "other_leaves",   header: "Other leave",    accessor: (r) => r.other_leaves },
  { key: "lop",            header: "LOP",            accessor: (r) => r.lop },
  { key: "net_pay_days",   header: "Net Pay Days",   accessor: (r) => r.net_pay_days },
];

// ── Helpers ────────────────────────────────────────────────────────────────

/** The remainder BEFORE the floor. Negative means the days entered add up to
 *  more than the month contains, which is a contradiction the CA has to
 *  resolve — the server refuses such a row. calcLOP's `Math.max(0, …)` used to
 *  hide it, and hiding it paid a full month. */
function rawLOP(row: AttendanceRow): number {
  return row.working_days - row.days_present - row.casual_leaves - row.sick_leaves - row.earned_leaves - row.other_leaves;
}

function calcLOP(row: AttendanceRow): number {
  return Math.max(0, rawLOP(row));
}

function calcNetPayDays(row: AttendanceRow): number {
  return Math.max(0, row.working_days - calcLOP(row));
}

// ── Main Page ─────────────────────────────────────────────────────────────

export default function AttendancePage() {
  const [firmId, setFirmId] = useState<string | null>(null);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [loading, setLoading] = useState(true);
  // M17: a swallowed load failure previously rendered as an empty roster; the
  // leave-balance loader further fabricated default 12/12/15 allocations as if
  // real on a failed query. Track both failures and offer a retry instead.
  const [loadFailed, setLoadFailed] = useState(false);
  // WHY it failed, in the server's own words (a refusal for a person blocked from payroll, a month it will not read). Null when
  // there is nothing better to say than that the request did not get an answer.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [leaveLoadFailed, setLeaveLoadFailed] = useState(false);

  // Attendance tab state
  const today = istToday();
  const [attMonth, setAttMonth] = useState(today.getMonth() + 1); // 1-12
  const [attYear, setAttYear] = useState(today.getFullYear());
  const [attendance, setAttendance] = useState<Record<string, AttendanceRow>>({});
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");
  const [showImport, setShowImport] = useState(false);

  // Leave balance tab state
  const [fromLeave, setFromLeave] = useState<{ problem: string | null; said: string[] } | null>(null);
  const [leaveYear, setLeaveYear] = useState(today.getFullYear());
  const [leaveBalances, setLeaveBalances] = useState<LeaveBalance[]>([]);
  /** Employees who genuinely HAVE a row for this month. Not the same as the
   *  editor having values for them — the editor seeds a 26/26 default for
   *  everybody, which is exactly what used to get written. */
  const [entered, setEntered] = useState<Set<string>>(new Set());
  /** Employees the CA actually edited. Only these are sent. */
  const [touched, setTouched] = useState<Set<string>>(new Set());
  /** WHICH CLIENT'S ROSTER IS ON SCREEN (PAY-15). "" is every client, which is
   *  what this page has always shown — and for a firm running payroll for
   *  several clients that is a list nobody can work through. A payroll run is
   *  per client and per month, so the gap it reports is too; arriving from one
   *  client's payroll tab has to land on that client's roster and not on the
   *  whole firm's. */
  const [attClient, setAttClient] = useState<string>("");
  // The client the screen was OPENED for (the link from a client's Payroll page), read once. The firm-wide sheet leaves the
  // firm's own practice out; handing this to the server is how a Partner sees the practice's own roster here (POST-A-532).
  const [openedFor] = useState<string>(() =>
    typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("client") ?? "");
  const [editingLeave, setEditingLeave] = useState<string | null>(null);
  const [editLeaveForm, setEditLeaveForm] = useState<Partial<LeaveBalance>>({});

  // ── One-time and variable earnings (migration 331) ───────────────────────
  // Kept per client, because that is the grain the endpoint works at and the
  // grain a payroll month has. The firm rail edits one client at a time here.
  const [earnClient, setEarnClient] = useState<string>("");
  /** client_id → client_name, so the picker names a client rather than a UUID. */
  const [clientNames, setClientNames] = useState<Record<string, string>>({});
  /** client_id -> whether the firm runs payroll for them (migration 332).
   *  Read off the attendance response, which is client-scoped, so it fills in
   *  as clients are opened rather than in one firm-wide query. */
  const [payrollOn, setPayrollOn] = useState<Record<string, boolean>>({});
  const [enabling, setEnabling] = useState(false);
  const [earnings, setEarnings] = useState<EarningRow[]>([]);
  /** Who had a payment when the month was read: somebody whose last one is taken off the screen is named to the server, or it would stay. */
  const hadEarnings = useRef<Set<string>>(new Set());
  const [overtime, setOvertime] = useState<{ how: string; least: Record<string, number> } | null>(null);
  const [earnLocked, setEarnLocked] = useState(false);
  const [earnSaving, setEarnSaving] = useState(false);
  const [earnMsg, setEarnMsg] = useState("");
  const [earnLoading, setEarnLoading] = useState(false);
  /** Why the month's earnings could not be read, or null. Its own state and
   *  not `earnMsg`, because a failed READ has consequences a failed save does
   *  not: `payrollOn[earnClient]` stays unknown (and must not be rendered as
   *  "not switched on" — that is a decision a Partner makes, not something a
   *  500 says), and Add/Save stay off, because the endpoint REPLACES per
   *  employee, so saving over a month nobody could see would overwrite rows
   *  that exist and were never shown. */
  const [earnLoadError, setEarnLoadError] = useState<string | null>(null);
  /** Why the leave-allocation upsert was refused, or null. A refused write
   *  keeps the editor open with what was typed; closing it would look saved. */
  const [leaveSaveError, setLeaveSaveError] = useState<string | null>(null);

  // ARRIVING FROM A CLIENT'S PAYROLL TAB (PAY-15). `?client=` and `?month=`
  // land the CA on the roster and the month the gap was reported for. Read off
  // `window.location` rather than `useSearchParams`, matching app/sign and the
  // client sales tab: apps/web is a static export, and useSearchParams forces
  // a Suspense boundary on a page that otherwise needs none.
  //
  // Once, on mount, and never written back: after this the pickers are the
  // CA's, and re-reading the URL would fight them.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    const client = p.get("client");
    if (client) setAttClient(client);
    const month = p.get("month");
    const m = /^(\d{4})-(\d{2})$/.exec(month || "");
    // A month outside 1-12 is not a month: the pickers cannot show it and the server refuses it, so the URL's is ignored.
    if (m && Number(m[2]) >= 1 && Number(m[2]) <= 12) {
      setAttYear(Number(m[1]));
      setAttMonth(Number(m[2]));
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    setLoadError(null);
    try {
      const fid = await getFirmId();
      setFirmId(fid);
      const sb = getSupabaseClient();

      // The employees and the month's attendance come from the server (POST-A-010): it reads them in pages of its own (a
      // response is cut at about a thousand rows without a word, and what these feed is an EXPORT) and narrows them to the
      // clients the caller is assigned to. An unreadable answer is a failed load, never an empty roster.
      const monthKey = `${attYear}-${String(attMonth).padStart(2, "0")}`;
      const [boardRes, cliRes] = await Promise.all([
        api.payroll.attendanceBoard(monthKey, openedFor || undefined),
        // Names for the clients this firm actually runs payroll for. Firm-scoped like every other read on this page.
        selectAll(() => sb.from("clients").select("id, client_name").eq("firm_id", fid).eq("is_internal", false).order("id")),
      ]);
      if (!boardRes?.success) throw new Error(boardRes?.error ?? "Could not load the attendance sheet.");
      const board = objectWithLists<PayrollAttendanceBoard>(boardRes.data, "employees", "attendance");
      if (!board) throw new Error("The attendance sheet came back in a shape this screen cannot read.");
      const emps: Employee[] = board.employees;
      setEmployees(emps);
      setClientNames({
        ...Object.fromEntries(
          (cliRes.data ?? []).map((c: { id: string; client_name: string }) =>
            [c.id, c.client_name])),
        // The practice is in no client list (it is not one of the firm's clients), so its roster is named here.
        ...(board.practice_client_id ? { [board.practice_client_id]: "My practice" } : {}),
      });
      const attRes = { data: board.attendance };

      const attMap: Record<string, AttendanceRow> = {};
      // The editor still seeds a default so the inputs have something to show.
      // What changed is that the seed is no longer indistinguishable from a
      // saved row: `entered` records which employees actually have one, and
      // only `touched` rows are ever sent.
      const have = new Set<string>();
      for (const emp of emps) {
        const existing = (attRes.data ?? []).find(a => a.employee_id === emp.id);
        if (existing) have.add(emp.id);
        attMap[emp.id] = existing
          ? {
              employee_id: emp.id,
              working_days: existing.working_days,
              days_present: existing.days_present,
              casual_leaves: existing.casual_leaves,
              sick_leaves: existing.sick_leaves,
              earned_leaves: existing.earned_leaves,
              other_leaves: existing.other_leaves ?? 0,
            }
          : {
              employee_id: emp.id,
              working_days: 26,
              days_present: 26,
              casual_leaves: 0,
              sick_leaves: 0,
              earned_leaves: 0,
              other_leaves: 0,
            };
      }
      setAttendance(attMap);
      setEntered(have);
      setTouched(new Set());
    } catch (e) {
      setLoadFailed(true);
      setLoadError(e instanceof Error && e.message ? e.message : null);
    } finally {
      setLoading(false);
    }
  }, [attMonth, attYear, openedFor]);

  const loadLeaveBalances = useCallback(async () => {
    setLeaveLoadFailed(false);
    // The entitlement recorded for the year and the leave taken in it come from the server (POST-A-010), which reads
    // every attendance row of the year in pages of its own and adds the days up: the browser used to, from a read that
    // stopped at a thousand rows without a word, and the total came out SHORT, which overstates the balance left.
    //
    // A failed read must NOT fall through to a table of default allocations as if they were real records, and an
    // entitlement nobody recorded arrives as null: nothing in this product accrues leave, so there is no figure to derive.
    try {
      const res = await api.payroll.leaveLedger(leaveYear, openedFor || undefined);
      const ledger = res?.success ? objectWithLists<PayrollLeaveLedger>(res.data, "rows") : null;
      if (!ledger) { setLeaveLoadFailed(true); setLeaveBalances([]); return; }
      setLeaveBalances(ledger.rows.map((r) => ({
        id: r.id ?? undefined,
        employee_id: r.employee_id,
        year: r.year,
        casual_leave_balance: r.casual_leave_balance,
        sick_leave_balance: r.sick_leave_balance,
        earned_leave_balance: r.earned_leave_balance,
        casual_used: r.casual_used,
        sick_used: r.sick_used,
        earned_used: r.earned_used,
      })));
    } catch {
      setLeaveLoadFailed(true);
      setLeaveBalances([]);
    }
  }, [leaveYear, openedFor]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (employees.length > 0) loadLeaveBalances(); }, [loadLeaveBalances, employees]);

  // ── One-time and variable earnings ──────────────────────────────────────

  const loadEarnings = useCallback(async () => {
    if (!earnClient) { setEarnings([]); setEarnLocked(false); setEarnLoadError(null); return; }
    const month = `${attYear}-${String(attMonth).padStart(2, "0")}`;
    setEarnLoading(true);
    setEarnLoadError(null);
    try {
      const res = await api.payroll.getOneTimeEarnings(earnClient, month) as {
        data?: {
          locked?: boolean;
          payroll_enabled?: boolean;
          rows?: Array<{
            id: string; employee_id: string; kind: string; label: string | null;
            amount_paise: number; quantity: number | string | null; rate_paise: number | null; pf_wages: boolean; esi_wages: boolean;
            taxable: boolean; payment_interval_months: number | null;
            divergence?: string | null;
          }>;
        };
        success?: boolean; error?: string | null;
      };
      // A 200 carrying no payload is a failed read too. Reading it on would
      // turn the absent `payroll_enabled` into `false` below — exactly the
      // "not switched on" this screen used to say about a request that failed.
      if (res?.success === false || !res?.data) {
        throw new Error(res?.error || "the server returned no earnings for this month");
      }
      setEarnLocked(Boolean(res?.data?.locked));
      setPayrollOn(prev => ({ ...prev, [earnClient]: Boolean(res?.data?.payroll_enabled) }));
      hadEarnings.current = new Set((res?.data?.rows ?? []).map(r => r.employee_id));
      setEarnings((res?.data?.rows ?? []).map(r => ({
        key: r.id,
        employee_id: r.employee_id,
        kind: r.kind,
        label: r.label ?? "",
        // Round-tripped through the same string form the CA types, so editing
        // an existing row and saving it back cannot change the amount.
        amount_rs: (r.amount_paise / 100).toFixed(2),
        quantity: r.quantity == null ? "" : String(Number(r.quantity)),
        rate_rs: r.rate_paise == null ? "" : (r.rate_paise / 100).toFixed(2),
        pf_wages: r.pf_wages,
        esi_wages: r.esi_wages,
        taxable: r.taxable,
        payment_interval_months: r.payment_interval_months,
        divergence: r.divergence ?? null,
      })));
    } catch (e) {
      // The previous month's rows must not stay on screen under this month's
      // heading, and `payrollOn` is deliberately left as it was: unknown stays
      // unknown (the banner is hidden), and an answer an earlier successful
      // read gave is still the answer — enablement is per client, not per month.
      setEarnings([]);
      hadEarnings.current = new Set();
      setEarnLocked(false);
      // Trailing full stop dropped: the sentence around it supplies its own.
      setEarnLoadError(e instanceof Error && e.message
        ? e.message.replace(/[.\s]+$/, "") : "the request failed or timed out");
    } finally {
      setEarnLoading(false);
    }
  }, [earnClient, attMonth, attYear]);

  useEffect(() => { loadEarnings(); }, [loadEarnings]);

  /** Ask the server what the law says about this kind and interval, for the month on screen.
   *
   *  The browser does not decide any of it. For a month from 21-11-2025 the
   *  Code on Social Security's s.2(88) answers PF and ESI alike; before it,
   *  ESI Act s.2(22)'s interval test did. The month is sent so the server can
   *  tell which, and the rule lives in one place.
   */
  async function applyStatutoryDefaults(key: string, kind: string, interval: number | null) {
    try {
      const monthKey = `${attYear}-${String(attMonth).padStart(2, "0")}`;
      const res = await api.payroll.oneTimeEarningDefaults(kind, interval, monthKey) as {
        data?: { pf_wages: boolean; esi_wages: boolean; taxable: boolean; reason: string };
      };
      const d = res?.data;
      if (!d) return;
      setEarnings(prev => prev.map(r => r.key === key
        ? { ...r, pf_wages: d.pf_wages, esi_wages: d.esi_wages, taxable: d.taxable,
            divergence: null }
        : r));
    } catch {
      /* The row keeps whatever it had; the CA can still set the three by hand,
         and the server refuses a row that has not answered them. */
    }
  }

  /** Switch payroll on or off for the selected client. PARTNER ONLY.
   *
   *  A 403 back from here is the RBAC refusal, not the enablement gate, and it
   *  is reported as itself: a Manager who is told "payroll is not switched on"
   *  and then cannot switch it on has been sent in a circle.
   */
  async function togglePayroll(next: boolean) {
    if (!earnClient) return;
    setEnabling(true);
    setEarnMsg("");
    try {
      const res = await api.payroll.setPayrollEnabled({
        client_id: earnClient, enabled: next,
      }) as { success?: boolean; error?: string | null; detail?: string };
      if (res?.success === false) {
        // A refusal that came without words is reported as what happened, in the direction that was asked (this switch goes both ways).
        setEarnMsg(res.error || res.detail
          || `Payroll could not be switched ${next ? "on" : "off"} for this client.`);
      } else {
        setPayrollOn(prev => ({ ...prev, [earnClient]: next }));
        setEarnMsg(next
          ? "Payroll switched on for this client."
          : "Payroll switched off. Existing records stay readable.");
      }
    } catch (e) {
      setEarnMsg(e instanceof Error ? e.message
        : "Could not change payroll for this client.");
    } finally {
      // In a finally so a thrown request cannot leave the control disabled —
      // scripts/loading-flags.test.ts checks exactly this.
      setEnabling(false);
    }
  }

  function addEarning() {
    const emp = employees.find(e => e.client_id === earnClient);
    setEarnings(prev => [...prev, {
      key: `new-${prev.length}-${Date.now()}`,
      employee_id: emp?.id ?? "",
      kind: "bonus",
      label: "",
      amount_rs: "", quantity: "", rate_rs: "",
      // Seeded from the statute for a bonus paid once, then re-asked whenever
      // the kind or interval changes.
      pf_wages: false, esi_wages: false, taxable: true,
      payment_interval_months: null,
    }]);
  }

  function updateEarning(key: string, patch: Partial<EarningRow>) {
    setEarnings(prev => prev.map(r => (r.key === key ? { ...r, ...patch } : r)));
  }

  /** The least rate an hour of overtime may be paid at, for everybody on the client's payroll this month: the server's figures. */
  const overtimeAsked = earnings.some(r => r.kind === "overtime");
  useEffect(() => {
    setOvertime(null);
    if (!overtimeAsked || !earnClient) return;
    let live = true;
    api.payroll.overtimeRates(earnClient, `${attYear}-${String(attMonth).padStart(2, "0")}`)
      .then(res => {
        const read = objectWithLists<OvertimeRates>(res.data, "rates");
        if (live && res.success && read) setOvertime({ how: read.how, least: Object.fromEntries(read.rates.map(r => [r.employee_id, r.least_rate_paise])) });
      })
      .catch(() => { /* the rate is a help beside the box; the server says on saving where one is below the least */ });
    return () => { live = false; };
  }, [overtimeAsked, earnClient, attMonth, attYear]);

  /** A row of overtime for everybody who has none yet, at the least rate, for the hours to be typed in. One left without hours is not saved. */
  function addOvertimeForAll() {
    const has = new Set(earnings.filter(r => r.kind === "overtime").map(r => r.employee_id));
    const missing = employees.filter(e => e.client_id === earnClient && !has.has(e.id));
    const added = missing.map((e, i): EarningRow => ({
      key: `new-ot-${i}-${Date.now()}`, employee_id: e.id, kind: "overtime", label: "", amount_rs: "", quantity: "", rate_rs: "",
      pf_wages: false, esi_wages: false, taxable: true, payment_interval_months: null,
    }));
    setEarnings(prev => [...prev, ...added]);
    added.forEach(r => { void applyStatutoryDefaults(r.key, r.kind, null); });
  }

  /** Save the month's earnings for this client.
   *
   *  The endpoint REPLACES per employee. One whose last row was removed is named in `cleared_employee_ids`, which is what makes "I
   *  deleted the bonus" expressible at all: until POST-B-148 nobody said so to the server, and the payment came back on reload.
   *
   *  Amounts go through paiseFromRupeeInput, which returns null rather than
   *  coercing. A refused amount is named here rather than sent as NaN.
   */
  async function saveEarnings() {
    const month = `${attYear}-${String(attMonth).padStart(2, "0")}`;
    const rows: Array<Record<string, unknown>> = [];
    const bad: string[] = [];

    for (const r of earnings) {
      if (!r.employee_id) { bad.push("a row has no employee"); continue; }
      if (r.key.startsWith("new-ot-") && !r.quantity.trim() && !r.amount_rs.trim()) continue;     // nobody typed any hours for them
      if (isCounted(r)) {
        const unit = COUNTED[r.kind];
        const number = parseQuantity(r.quantity);
        // An empty rate of overtime is the least rate the box shows, never nil; an empty rate of a shift is a question.
        const rate = r.rate_rs.trim() === "" ? (r.kind === "overtime" ? overtime?.least[r.employee_id] ?? null : null) : paiseFromRupeeInput(r.rate_rs);
        if (number === null || rate === null) {
          const who = employees.find(e => e.id === r.employee_id)?.name ?? "an employee";
          bad.push(`${who}: ${number === null ? `"${r.quantity}" is not a number of ${unit}` : `"${r.rate_rs}" is not a rate`}`);
          continue;
        }
        rows.push({
          employee_id: r.employee_id, kind: r.kind, label: r.label || null, quantity: number, rate_paise: rate, pf_wages: r.pf_wages, esi_wages: r.esi_wages,
          taxable: r.taxable, payment_interval_months: r.payment_interval_months,
        });
        continue;
      }
      const paise = paiseFromRupeeInput(r.amount_rs);
      if (paise === null || paise === 0) {
        const who = employees.find(e => e.id === r.employee_id)?.name ?? "an employee";
        bad.push(`${who}: "${r.amount_rs}" is not an amount`);
        continue;
      }
      rows.push({
        employee_id: r.employee_id,
        kind: r.kind,
        label: r.label || null,
        amount_paise: paise,
        pf_wages: r.pf_wages,
        esi_wages: r.esi_wages,
        taxable: r.taxable,
        payment_interval_months: r.payment_interval_months,
      });
    }

    if (bad.length > 0) {
      setEarnMsg(`Not saved — ${bad.join("; ")}.`);
      return;
    }

    setEarnSaving(true);
    setEarnMsg("");
    try {
      const res = await api.payroll.saveOneTimeEarnings({
        client_id: earnClient, month, rows,
        cleared_employee_ids: [...hadEarnings.current].filter(id => !rows.some(row => row.employee_id === id)),
      }) as { success?: boolean; error?: string | null; detail?: string };
      if (res?.success === false) {
        setEarnMsg(res.error || res.detail || "Save refused.");
      } else {
        setEarnMsg(`Saved ${rows.length} earning(s) for ${month}.`);
        await loadEarnings();
      }
    } catch (e) {
      setEarnMsg(e instanceof Error ? e.message : "Save failed.");
    } finally {
      // In a finally, so a thrown save cannot leave the button spinning
      // forever — scripts/loading-flags.test.ts checks exactly this.
      setEarnSaving(false);
    }
  }

  /** The roster on screen. ONE derivation, because the table, the CSV export
   *  and the empty state must agree — an export that quietly carried the whole
   *  firm while the table showed one client is the shape of a data leak
   *  between clients, not a cosmetic difference. Save is unaffected: it sends
   *  only `touched` rows and already groups them by their own client. */
  const rosterOnScreen = attClient
    ? employees.filter(e => e.client_id === attClient)
    : employees;

  function updateAtt(empId: string, field: keyof Omit<AttendanceRow, "employee_id">, value: number) {
    setAttendance(prev => ({
      ...prev,
      [empId]: { ...prev[empId], [field]: Math.max(0, value) },
    }));
    // Touching a row is what makes it savable. Without this the save would
    // have to guess, and the old guess was "everything".
    setTouched(prev => new Set(prev).add(empId));
  }

  /** Put the month's calendar and approved leave into the rows nobody has entered, for the CA to check and save. A row already entered or typed into is left alone,
   *  and where an entered one holds other leave than was approved it is said. */
  async function fillFromLeave() {
    setFromLeave(null);
    try {
      const res = await leaveApi.sheet(attClient, `${attYear}-${String(attMonth).padStart(2, "0")}`);
      const sheet = objectWithLists<LeaveSheet>(res.data, "lines", "differences", "holidays");
      if (!sheet) { setFromLeave({ problem: "The client's leave could not be read.", said: [] }); return; }
      const fresh = sheet.lines.filter(l => l.days && !entered.has(l.employee_id) && !touched.has(l.employee_id));
      setAttendance(prev => ({ ...prev, ...Object.fromEntries(fresh.map(({ employee_id, days }) => {
        const d = days as LeaveSheetDays;
        return [employee_id, { employee_id, working_days: d.working_days, days_present: d.days_present, casual_leaves: d.casual_leaves, sick_leaves: d.sick_leaves,
          earned_leaves: d.earned_leaves, other_leaves: d.other_leaves }];
      })) }));
      setTouched(prev => new Set([...prev, ...fresh.map(l => l.employee_id)]));
      setFromLeave({ problem: null, said: [
        fresh.length ? `Filled ${fresh.length === 1 ? "1 employee" : `${fresh.length} employees`} on ${sheet.working_days} working days. Check the rows and save them.` : "Nobody was left to fill.",
        ...sheet.lines.filter(l => l.why && !l.entered).map(l => `${l.name}: ${l.why}.`),
        ...sheet.differences,
        ...(sheet.waiting ? [`${sheet.waiting === 1 ? "1 leave in this month is" : `${sheet.waiting} leaves in this month are`} still waiting to be decided and not counted.`] : []),
      ] });
    } catch (e) {
      setFromLeave({ problem: failureSentence(e, "The client's leave could not be read.", "read"), said: [] });
    }
  }

  /** Save ONLY the employees the CA touched, through the API.
   *
   *  What this replaces upserted `Object.values(attendance)` straight into
   *  PostgREST — the whole editor, including the 26/26 default seeded for
   *  every employee that had no row. One press wrote a confident full month
   *  for the entire firm, and payroll_slips.attendance_entered (migration 324)
   *  then read true for people nobody had looked at.
   *
   *  `lop_days` is deliberately NOT sent: the server derives it, and a sent
   *  value that contradicts the others is refused rather than corrected.
   *
   *  The endpoint is client-scoped, so a firm-wide edit fans out one request
   *  per client. Each is validated and refused whole, so a client whose rows
   *  do not add up is reported by name and nothing of that client's is
   *  written — the others still save, and the message says which failed.
   */
  async function saveAttendance() {
    const month = `${attYear}-${String(attMonth).padStart(2, "0")}`;
    const toSave = employees.filter(e => touched.has(e.id) && attendance[e.id]);
    if (toSave.length === 0) {
      setSaveMsg("Nothing to save — no attendance was changed.");
      setTimeout(() => setSaveMsg(""), 3000);
      return;
    }

    const byClient: Record<string, Employee[]> = {};
    for (const emp of toSave) {
      (byClient[emp.client_id] ??= []).push(emp);
    }

    setSaving(true);
    setSaveMsg("");
    let saved = 0;
    const failures: string[] = [];

    try {
    for (const [clientId, emps] of Object.entries(byClient)) {
      const rows = emps.map(emp => {
        const row = attendance[emp.id];
        return {
          employee_id: emp.id,
          working_days: row.working_days,
          days_present: row.days_present,
          casual_leaves: row.casual_leaves,
          sick_leaves: row.sick_leaves,
          earned_leaves: row.earned_leaves,
          other_leaves: row.other_leaves,
        };
      });
      try {
        const res = await api.payroll.saveAttendance({ client_id: clientId, month, rows }) as
          { success?: boolean; error?: string | null; detail?: string; data?: { saved?: number } };
        if (res?.success === false) {
          // The server's own sentence names the employee and the field. A
          // generic "couldn't save" would throw away the only useful part.
          failures.push(res.error || res.detail || "the request was refused");
        } else {
          saved += res?.data?.saved ?? rows.length;
        }
      } catch (e) {
        failures.push(e instanceof Error ? e.message : "the request failed");
      }
    }

    } finally {
      // In a finally, per scripts/loading-flags.test.ts: a flag left raised
      // leaves the Save button permanently disabled until the page reloads,
      // and here that would look exactly like a save in progress.
      setSaving(false);
    }

    setSaveMsg(failures.length
      ? `Error: ${failures.join(" ")}`
      : `Attendance saved for ${saved} employee${saved === 1 ? "" : "s"}.`);
    if (!failures.length) {
      await load();
      // A refusal has to stay on screen long enough to read and act on; a
      // success does not.
      setTimeout(() => setSaveMsg(""), 3000);
    }
  }

  async function saveLeaveBalance(lb: LeaveBalance) {
    if (!firmId) return;
    // Nothing typed writes nothing. An upsert of three nulls would create a
    // row that says "recorded" and holds no entitlement, which is the same
    // ambiguity the invented 12/12/15 created, one table down.
    if (lb.casual_leave_balance == null
        && lb.sick_leave_balance == null
        && lb.earned_leave_balance == null) {
      setEditingLeave(null);
      return;
    }
    setLeaveSaveError(null);
    // Through the server, not straight to the table (POST-A-235): `payroll:write` and the per-person grid apply, the employee
    // is checked against the caller's clients, and the change is written to the audit log with what it replaced. A blank box
    // is NULL, "not recorded" (migration 428): writing 0 for it asserted an entitlement of none that nobody gave, and
    // omitting it let migration 027's DEFAULT put back the 12/12/15 PAY-24 took off this screen.
    try {
      const res = await api.payroll.saveLeaveBalance({
        employee_id: lb.employee_id,
        year: lb.year,
        casual_leave_balance: lb.casual_leave_balance ?? null,
        sick_leave_balance: lb.sick_leave_balance ?? null,
        earned_leave_balance: lb.earned_leave_balance ?? null,
      }) as { success?: boolean; error?: string | null; detail?: string };
      if (res?.success === false) {
        setLeaveSaveError(`Couldn't save the leave allocation: ${res.error || res.detail || "the request was refused"}`);
        return;
      }
    } catch (e) {
      // The editor stays open with what was typed. Closing it on a refused
      // write is what made a failed save look like a saved one.
      setLeaveSaveError(`Couldn't save the leave allocation: ${e instanceof Error ? e.message : "the request failed"}`);
      return;
    }
    setEditingLeave(null);
    loadLeaveBalances();
  }

  const MONTHS = [
    "January","February","March","April","May","June",
    "July","August","September","October","November","December",
  ];

  if (loading) {
    return <PagePlaceholder label="Loading attendance" shape="table" />;
  }

  if (loadFailed) {
    return (
      <div className="min-h-screen bg-ps-bg flex items-center justify-center">
        <div className="text-center">
          <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load attendance data — {loadError ?? "the request failed or timed out."}</p>
          <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-ps-bg p-8">
      <div className="max-w-ps-data mx-auto">
        <PageHeader
          back={{ href: "/payroll", label: "Payroll" }}
          title="Attendance &amp; Leave"
          subtitle="Track monthly attendance and leave balances"
          className="mb-6"
        />

        <Tabs defaultValue="attendance">
          <TabsList className="mb-6">
            <TabsTrigger value="attendance">Attendance</TabsTrigger>
            <TabsTrigger value="leave-balance">Leave Balances</TabsTrigger>
            <TabsTrigger value="earnings">One-time Earnings</TabsTrigger>
          </TabsList>

          {/* ATTENDANCE TAB */}
          <TabsContent value="attendance">
            <Card className="mb-4">
              <CardContent className="pt-5">
                <div className="flex flex-wrap gap-4 items-end justify-between">
                  <div className="flex flex-wrap gap-4 items-end min-w-0 max-w-full">
                    <div>
                      <label className="block text-xs font-medium text-ps-body mb-1">Month</label>
                      <select aria-label="Month"
                        className="border rounded-lg px-3 py-2 text-sm"
                        value={attMonth}
                        onChange={e => setAttMonth(Number(e.target.value))}
                      >
                        {MONTHS.map((m, i) => <option key={i + 1} value={i + 1}>{m}</option>)}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-ps-body mb-1">Year</label>
                      <input aria-label="Year"
                        type="number"
                        className="border rounded-lg px-3 py-2 text-sm w-24"
                        value={attYear}
                        onChange={e => setAttYear(Number(e.target.value))}
                        min={2020}
                        max={2099}
                      />
                    </div>
                    <div className="min-w-0 max-w-full">
                      <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
                      <select aria-label="Client"
                        className="border rounded-lg px-3 py-2 text-sm max-w-full"
                        value={attClient}
                        onChange={e => setAttClient(e.target.value)}
                      >
                        <option value="">All clients</option>
                        {Array.from(new Set(employees.map(e => e.client_id)))
                          .sort((a, b) => (clientNames[a] ?? a).localeCompare(clientNames[b] ?? b))
                          .map(cid => (
                            <option key={cid} value={cid}>{clientNames[cid] ?? cid}</option>
                          ))}
                      </select>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {attClient && (
                      <Button variant="outline" size="sm" onClick={() => fillFromLeave()} disabled={saving} className="flex items-center gap-1.5">
                        <CalendarCheck size={14} />Fill from leave
                      </Button>
                    )}
                    <Button variant="outline" size="sm" onClick={() => setShowImport(true)} className="flex items-center gap-1.5">
                      <Upload size={14} />Import CSV
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={rosterOnScreen.length === 0}
                      onClick={() => {
                        // POST-A-468: a row nobody entered goes out blank and says so, never as the editor's seeded 26 of 26.
                        const exportRows = attendanceExportRows(rosterOnScreen, attendance, entered, touched,
                          (row) => ({ lop: calcLOP(row), net_pay_days: calcNetPayDays(row) }));
                        downloadCsv(
                          `attendance-${attClient ? `${(clientNames[attClient] ?? attClient).replace(/[^A-Za-z0-9]+/g, "-")}-` : ""}`
                          + `${attYear}-${String(attMonth).padStart(2, "0")}.csv`,
                          toCsv(exportRows, ATTENDANCE_EXPORT_COLUMNS),
                        );
                      }}
                      className="flex items-center gap-1.5"
                    >
                      <Download size={14} />Export
                    </Button>
                    <Button size="sm" onClick={saveAttendance} disabled={saving || touched.size === 0} className="flex items-center gap-1.5">
                      <Save size={14} />
                      {saving ? "Saving..."
                        : touched.size === 0 ? "Save Attendance"
                        : `Save ${touched.size} employee${touched.size === 1 ? "" : "s"}`}
                    </Button>
                  </div>
                </div>
                <p className="mt-2 text-xs text-ps-label">{ATTENDANCE_EXPORT_NOTE}</p>
                {fromLeave && (
                  <div role="status" className={`mt-3 space-y-1 text-xs ${fromLeave.problem ? "text-state-problem" : "text-ps-body"}`}>
                    {fromLeave.problem ? <p>{fromLeave.problem}</p> : fromLeave.said.map(line => <p key={line}>{line}</p>)}
                  </div>
                )}
                {saveMsg && (
                  <p className={`mt-3 text-sm font-medium ${saveMsg.startsWith("Error") ? "text-state-problem" : "text-state-ready"}`}>
                    {saveMsg}
                  </p>
                )}
              </CardContent>
            </Card>

            {rosterOnScreen.length === 0 ? (
              <Card><CardContent className="py-12 text-center text-ps-hint">
                {employees.length === 0
                  ? "No employees found. Add employees in Payroll first."
                  : `No employees on ${clientNames[attClient] ?? "this client"}'s roster. Add them in Payroll first, or choose another client.`}
              </CardContent></Card>
            ) : (
              <Card>
                <CardContent className="p-0">
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                          <th className="text-left py-3 px-4">Employee</th>
                          <th className="text-center py-3 px-3">Working Days</th>
                          <th className="text-center py-3 px-3">Days Present</th>
                          <th className="text-center py-3 px-3">CL</th>
                          <th className="text-center py-3 px-3">SL</th>
                          <th className="text-center py-3 px-3">EL</th>
                          <th className="text-center py-3 px-3">Other leave</th>
                          <th className="text-center py-3 px-3">LOP (auto)</th>
                          <th className="text-center py-3 px-3">Net Pay Days</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rosterOnScreen.map(emp => {
                          const row = attendance[emp.id] ?? {
                            employee_id: emp.id,
                            working_days: 26, days_present: 26,
                            casual_leaves: 0, sick_leaves: 0, earned_leaves: 0, other_leaves: 0,
                          };
                          const remainder = rawLOP(row);
                          const lop = calcLOP(row);
                          const netDays = calcNetPayDays(row);
                          const isEntered = entered.has(emp.id);
                          const isTouched = touched.has(emp.id);
                          return (
                            <tr key={emp.id} className={`border-b hover:bg-ps-bg ${remainder < 0 ? "bg-state-problem-surface" : ""}`}>
                              <td className="py-3 px-4">
                                <div className="font-medium text-ps-ink">{emp.name}</div>
                                {emp.designation && <div className="text-xs text-ps-label">{emp.designation}</div>}
                                {/* The whole point of the fix, on the row. A seeded
                                    26/26 and a saved 26/26 used to look identical,
                                    and the old Save turned every one of the first
                                    kind into the second. */}
                                {!isEntered && !isTouched && (
                                  <div className="text-3xs font-medium text-state-attention mt-0.5">
                                    Not entered — the run will assume a full month
                                  </div>
                                )}
                                {isTouched && (
                                  <div className="text-3xs font-medium text-state-working mt-0.5">
                                    Edited — will be saved
                                  </div>
                                )}
                              </td>
                              {(["working_days", "days_present", "casual_leaves", "sick_leaves", "earned_leaves", "other_leaves"] as const).map(field => (
                                <td key={field} className="py-2 px-3 text-center">
                                  <input aria-label={`${ATTENDANCE_FIELD_LABEL[field]} — ${emp.name}`}
                                    type="number"
                                    min={0}
                                    max={31}
                                    step={field === "working_days" ? 1 : 0.5}
                                    value={row[field]}
                                    onChange={e => updateAtt(emp.id, field, Number(e.target.value) || 0)}
                                    className="w-16 border rounded px-2 py-1 text-center text-sm"
                                  />
                                </td>
                              ))}
                              <td className="py-3 px-3 text-center">
                                {remainder < 0 ? (
                                  // Shown rather than floored. The server refuses
                                  // this row, and quietly displaying 0 would leave
                                  // the CA wondering why the save was rejected.
                                  <span className="text-3xs font-medium text-state-problem">
                                    {row.days_present + row.casual_leaves + row.sick_leaves + row.earned_leaves + row.other_leaves} days
                                    entered vs {row.working_days} working
                                  </span>
                                ) : (
                                  <span className={`font-semibold ${lop > 0 ? "text-state-attention" : "text-ps-hint"}`}>{lop}</span>
                                )}
                              </td>
                              <td className="py-3 px-3 text-center">
                                {remainder < 0
                                  ? <span className="text-ps-hint">—</span>
                                  : <span className="font-semibold text-ps-ink">{netDays}</span>}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </CardContent>
              </Card>
            )}
          </TabsContent>

          {/* LEAVE BALANCE TAB */}
          <TabsContent value="leave-balance">
            <Card className="mb-4">
              <CardContent className="pt-5">
                <div className="flex flex-wrap gap-4 items-end">
                  <div>
                    <label className="block text-xs font-medium text-ps-body mb-1">Year</label>
                    <input aria-label="Year"
                      type="number"
                      className="border rounded-lg px-3 py-2 text-sm w-24"
                      value={leaveYear}
                      onChange={e => setLeaveYear(Number(e.target.value))}
                      min={2020}
                      max={2099}
                    />
                  </div>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Leave Balances — {leaveYear}</CardTitle>
                <p className="text-xs text-ps-label mt-0.5">
                  Used leave is aggregated from attendance records. Edit the annual allocation per employee.
                </p>
                {/* PAY-24. The screen used to fill an unrecorded entitlement
                    with 12 casual, 12 sick and 15 earned, so a CA could not
                    tell a figure their firm had agreed from one this page had
                    invented — and the invented figure was what "Remaining"
                    was measured against. It shows an em dash now, and says
                    what the product does not do rather than papering over it. */}
                <p className="text-xs text-state-attention mt-2 bg-state-attention-surface border border-state-attention-border rounded px-2 py-1.5">
                  An allocation shown as “—” has not been recorded for {leaveYear}; it is not
                  zero and it is not a default. Nothing here accrues leave monthly or carries a
                  balance into the next year — the figure is what the employment contract or
                  the firm’s policy says, entered once a year.
                </p>
                {leaveSaveError && (
                  <p role="alert" className="text-xs text-state-problem font-medium mt-2">{leaveSaveError}</p>
                )}
              </CardHeader>
              <CardContent className="p-0">
                {leaveLoadFailed ? (
                  <div className="p-8 text-center">
                    <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load leave balances — the request failed or timed out.</p>
                    <button onClick={() => loadLeaveBalances()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
                  </div>
                ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                        <th className="text-left py-3 px-4">Employee</th>
                        <th className="text-center py-3 px-3" colSpan={3}>Casual Leave</th>
                        <th className="text-center py-3 px-3" colSpan={3}>Sick Leave</th>
                        <th className="text-center py-3 px-3" colSpan={3}>Earned Leave</th>
                        <th className="py-3 px-4"></th>
                      </tr>
                      <tr className="border-b text-xs text-ps-label">
                        <th className="py-2 px-4"></th>
                        <th className="py-2 px-2 text-center font-normal">Allotted</th>
                        <th className="py-2 px-2 text-center font-normal">Used</th>
                        <th className="py-2 px-2 text-center font-normal">Rem.</th>
                        <th className="py-2 px-2 text-center font-normal">Allotted</th>
                        <th className="py-2 px-2 text-center font-normal">Used</th>
                        <th className="py-2 px-2 text-center font-normal">Rem.</th>
                        <th className="py-2 px-2 text-center font-normal">Allotted</th>
                        <th className="py-2 px-2 text-center font-normal">Used</th>
                        <th className="py-2 px-2 text-center font-normal">Rem.</th>
                        <th></th>
                      </tr>
                    </thead>
                    <tbody>
                      {leaveBalances.map(lb => {
                        const emp = employees.find(e => e.id === lb.employee_id);
                        const isEditing = editingLeave === lb.employee_id;
                        const form = isEditing ? editLeaveForm : lb;
                        // NULL where the entitlement is unrecorded. "Remaining"
                        // against an allotment nobody set is not a smaller
                        // number, it is not a number — and rendering 12 minus
                        // the days taken was the invention this replaced.
                        const rem = (allotted: number | null | undefined, used: number | undefined) =>
                          allotted == null ? null : allotted - (used ?? 0);
                        // `form` alone, with no fallback to the stored row: the
                        // editor is seeded with all three on opening, so a null
                        // there is a box the CA CLEARED, and falling back to the
                        // stored figure showed the old allocation (in the box and
                        // in "Rem.") for one about to be saved as not recorded.
                        const clRem = rem(form.casual_leave_balance, lb.casual_used);
                        const slRem = rem(form.sick_leave_balance, lb.sick_used);
                        const elRem = rem(form.earned_leave_balance, lb.earned_used);
                        return (
                          <tr key={lb.employee_id} className="border-b hover:bg-ps-bg">
                            <td className="py-3 px-4 font-medium">{emp?.name ?? lb.employee_id}</td>
                            {/* CL */}
                            <td className="py-2 px-2 text-center">
                              {isEditing ? (
                                <input aria-label={`Casual leave entitlement — ${emp?.name ?? lb.employee_id}`}
                                  type="number" min={0}
                                  value={editLeaveForm.casual_leave_balance ?? ""}
                                  placeholder="not set"
                                  onChange={e => setEditLeaveForm(f => ({ ...f, casual_leave_balance: e.target.value === "" ? null : (parseInt(e.target.value) || 0) }))}
                                  className="w-14 border rounded px-2 py-1 text-center text-xs"
                                />
                              ) : lb.casual_leave_balance == null
                                  ? <span className="text-ps-hint" title="No entitlement recorded for this year">—</span>
                                  : <span>{lb.casual_leave_balance}</span>}
                            </td>
                            <td className="py-2 px-2 text-center text-ps-label">{lb.casual_used ?? 0}</td>
                            <td className="py-2 px-2 text-center">
                              {clRem == null
                                ? <span className="text-ps-hint">—</span>
                                : <span className={clRem < 0 ? "text-state-problem font-semibold" : "text-ps-ink font-semibold"}>{clRem}</span>}
                            </td>
                            {/* SL */}
                            <td className="py-2 px-2 text-center">
                              {isEditing ? (
                                <input aria-label={`Sick leave entitlement — ${emp?.name ?? lb.employee_id}`}
                                  type="number" min={0}
                                  value={editLeaveForm.sick_leave_balance ?? ""}
                                  placeholder="not set"
                                  onChange={e => setEditLeaveForm(f => ({ ...f, sick_leave_balance: e.target.value === "" ? null : (parseInt(e.target.value) || 0) }))}
                                  className="w-14 border rounded px-2 py-1 text-center text-xs"
                                />
                              ) : lb.sick_leave_balance == null
                                  ? <span className="text-ps-hint" title="No entitlement recorded for this year">—</span>
                                  : <span>{lb.sick_leave_balance}</span>}
                            </td>
                            <td className="py-2 px-2 text-center text-ps-label">{lb.sick_used ?? 0}</td>
                            <td className="py-2 px-2 text-center">
                              {slRem == null
                                ? <span className="text-ps-hint">—</span>
                                : <span className={slRem < 0 ? "text-state-problem font-semibold" : "text-ps-ink font-semibold"}>{slRem}</span>}
                            </td>
                            {/* EL */}
                            <td className="py-2 px-2 text-center">
                              {isEditing ? (
                                <input aria-label={`Earned leave entitlement — ${emp?.name ?? lb.employee_id}`}
                                  type="number" min={0}
                                  value={editLeaveForm.earned_leave_balance ?? ""}
                                  placeholder="not set"
                                  onChange={e => setEditLeaveForm(f => ({ ...f, earned_leave_balance: e.target.value === "" ? null : (parseInt(e.target.value) || 0) }))}
                                  className="w-14 border rounded px-2 py-1 text-center text-xs"
                                />
                              ) : lb.earned_leave_balance == null
                                  ? <span className="text-ps-hint" title="No entitlement recorded for this year">—</span>
                                  : <span>{lb.earned_leave_balance}</span>}
                            </td>
                            <td className="py-2 px-2 text-center text-ps-label">{lb.earned_used ?? 0}</td>
                            <td className="py-2 px-2 text-center">
                              {elRem == null
                                ? <span className="text-ps-hint">—</span>
                                : <span className={elRem < 0 ? "text-state-problem font-semibold" : "text-ps-ink font-semibold"}>{elRem}</span>}
                            </td>
                            <td className="py-2 px-4">
                              {isEditing ? (
                                <div className="flex gap-1">
                                  <Button aria-label="Save this leave balance" size="sm" onClick={() => saveLeaveBalance({ ...lb, ...editLeaveForm })} className="h-7 px-2">
                                    <Check size={13} />
                                  </Button>
                                  <Button aria-label="Cancel the change" size="sm" variant="outline" onClick={() => { setEditingLeave(null); setLeaveSaveError(null); }} className="h-7 px-2">
                                    <X size={13} />
                                  </Button>
                                </div>
                              ) : (
                                <Button aria-label="Edit this leave balance"
                                  size="sm"
                                  variant="outline"
                                  className="h-7 px-2"
                                  onClick={() => {
                                    setEditingLeave(lb.employee_id);
                                    setLeaveSaveError(null);
                                    setEditLeaveForm({
                                      casual_leave_balance: lb.casual_leave_balance,
                                      sick_leave_balance: lb.sick_leave_balance,
                                      earned_leave_balance: lb.earned_leave_balance,
                                    });
                                  }}
                                >
                                  <Edit2 size={13} />
                                </Button>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          {/* ONE-TIME AND VARIABLE EARNINGS TAB (migration 331) */}
          <TabsContent value="earnings">
            <Card className="mb-4">
              <CardHeader>
                <CardTitle className="text-base">
                  One-time &amp; variable earnings — {MONTHS[attMonth - 1]} {attYear}
                </CardTitle>
                <p className="text-xs text-ps-label mt-1">
                  Incentive, bonus, ex-gratia, arrears. These are <strong>not</strong> prorated by
                  loss of pay — a decided amount is not a monthly rate. Each row states whether it
                  is PF wages, ESI wages and salary (IT Act s.17(1)); the answers differ between
                  payments with the same name. For a month from 21 Nov 2025, PF and ESI wages
                  both follow section 2(88) of the Code on Social Security, and &ldquo;Every
                  (months)&rdquo; decides ESI only for an earlier month.
                </p>
              </CardHeader>
              <CardContent>
                <div className="flex flex-wrap gap-4 items-end mb-4">
                  <div>
                    <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
                    <select aria-label="Client"
                      className="border rounded-lg px-3 py-2 text-sm min-w-[220px]"
                      value={earnClient}
                      onChange={e => setEarnClient(e.target.value)}
                    >
                      <option value="">Select a client…</option>
                      {Array.from(new Set(employees.map(e => e.client_id))).map(cid => (
                        <option key={cid} value={cid}>
                          {clientNames[cid] ?? cid}
                        </option>
                      ))}
                    </select>
                  </div>
                  <Button size="sm" variant="outline" onClick={addEarning}
                          disabled={!earnClient || earnLocked || !payrollOn[earnClient]
                                    || earnLoadError !== null}
                          className="flex items-center gap-1.5">
                    <Plus size={14} />Add earning
                  </Button>
                  <Button size="sm" variant="outline" onClick={addOvertimeForAll}
                          disabled={!earnClient || earnLocked || !payrollOn[earnClient] || earnLoading || earnLoadError !== null}
                          className="flex items-center gap-1.5">
                    <Plus size={14} />Overtime for everybody
                  </Button>
                  <Button size="sm" onClick={saveEarnings}
                          disabled={!earnClient || earnLocked || earnSaving
                                    || !payrollOn[earnClient] || earnLoadError !== null}
                          className="flex items-center gap-1.5">
                    <Save size={14} />{earnSaving ? "Saving…" : "Save"}
                  </Button>
                  {earnMsg && <span className="text-sm text-ps-body">{earnMsg}</span>}
                </div>

                {/* THE COST BRAKE (migration 332). Payroll is switched on per
                    client by a Partner, so a firm's cost is bounded by a
                    decision somebody made rather than by how many clients
                    happen to exist — and payroll stays off the screen for the
                    clients that have none, which is most of them.

                    Rendered only once the answer is KNOWN. `undefined` is "the
                    read failed or has not come back", and rendering it through
                    the falsy branch told a CA that payroll was switched off for
                    a client whose month had merely failed to load. */}
                {earnClient && payrollOn[earnClient] !== undefined && (
                  <div className={`mb-4 rounded-lg border px-3 py-2 text-sm flex
                                   items-start justify-between gap-3 ${
                    payrollOn[earnClient]
                      ? "border-ps-border bg-white text-ps-body"
                      : "border-ps-border-strong bg-ps-bg text-ps-body"}`}>
                    <span>
                      {payrollOn[earnClient] ? (
                        <>This firm runs payroll for{" "}
                          <strong>{clientNames[earnClient] ?? earnClient}</strong>.</>
                      ) : (
                        <>Payroll is <strong>not switched on</strong> for{" "}
                          {clientNames[earnClient] ?? earnClient}. Nothing payroll can
                          be created for them until it is switched on; anything
                          already recorded stays readable.</>
                      )}
                    </span>
                    <Button size="sm"
                            variant={payrollOn[earnClient] ? "outline" : "default"}
                            disabled={enabling}
                            onClick={() => togglePayroll(!payrollOn[earnClient])}>
                      {enabling
                        ? "Saving…"
                        : payrollOn[earnClient] ? "Switch off" : "Switch on"}
                    </Button>
                  </div>
                )}

                {earnLocked && (
                  <div className="mb-4 rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2
                                  text-sm text-state-attention flex items-start gap-2">
                    <AlertTriangle size={16} className="mt-0.5 shrink-0" />
                    <span>
                      This month&apos;s payroll is released. Its payslips already carry these
                      earnings, so changing them now would leave the inputs disagreeing with the
                      payslips, the ECR and the ledger. Reverse the run first.
                    </span>
                  </div>
                )}

                {!earnClient ? (
                  <p className="text-sm text-ps-label">Select a client to record earnings.</p>
                ) : earnLoading ? (
                  <SectionPlaceholder label="Loading the month's earnings" shape="table" rows={4} />
                ) : earnLoadError !== null ? (
                  // Before the empty state, whose sentence ("that is a real
                  // answer") would otherwise be said about a month nobody read.
                  <div className="text-sm">
                    <p role="alert" className="text-state-problem font-medium mb-2">
                      Couldn&apos;t load {MONTHS[attMonth - 1]} {attYear} for{" "}
                      {clientNames[earnClient] ?? earnClient}: {earnLoadError}. Nothing
                      is shown and Save is off until it loads — saving now would
                      replace earnings that exist but could not be read.
                    </p>
                    <Button size="sm" variant="outline" onClick={() => loadEarnings()}>Retry</Button>
                  </div>
                ) : earnings.length === 0 ? (
                  <p className="text-sm text-ps-label">
                    Nothing recorded for this month. That is a real answer, not a blank —
                    most months have none.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b text-left text-xs text-ps-label bg-ps-bg">
                          <th className="py-2 pr-3">Employee</th>
                          <th className="py-2 pr-3">Kind</th>
                          <th className="py-2 pr-3">Description</th>
                          <th className="py-2 pr-3">Amount (₹)</th>
                          <th className="py-2 pr-3">Every (months)</th>
                          <th className="py-2 pr-3">PF wages</th>
                          <th className="py-2 pr-3">ESI wages</th>
                          <th className="py-2 pr-3">Salary</th>
                          <th className="py-2" />
                        </tr>
                      </thead>
                      <tbody>
                        {earnings.map(r => (
                          <tr key={r.key} className="border-b align-top">
                            <td className="py-2 pr-3">
                              <select aria-label="Employee"
                                className="border rounded px-2 py-1 text-sm"
                                value={r.employee_id}
                                disabled={earnLocked}
                                onChange={e => updateEarning(r.key, { employee_id: e.target.value })}
                              >
                                <option value="">—</option>
                                {employees.filter(e => e.client_id === earnClient).map(e => (
                                  <option key={e.id} value={e.id}>{e.name}</option>
                                ))}
                              </select>
                            </td>
                            <td className="py-2 pr-3">
                              <select aria-label="Kind of payment"
                                className="border rounded px-2 py-1 text-sm"
                                value={r.kind}
                                disabled={earnLocked}
                                onChange={e => {
                                  updateEarning(r.key, { kind: e.target.value });
                                  applyStatutoryDefaults(r.key, e.target.value,
                                                         r.payment_interval_months);
                                }}
                              >
                                {EARNING_KINDS.map(k => (
                                  <option key={k.value} value={k.value}>{k.label}</option>
                                ))}
                              </select>
                            </td>
                            <td className="py-2 pr-3">
                              <input aria-label="Description of the payment"
                                className="border rounded px-2 py-1 text-sm w-40"
                                value={r.label}
                                disabled={earnLocked}
                                placeholder="Diwali bonus"
                                onChange={e => updateEarning(r.key, { label: e.target.value })}
                              />
                            </td>
                            <td className="py-2 pr-3">
                              <input aria-label="Amount (₹)"
                                className="border rounded px-2 py-1 text-sm w-28 text-right disabled:bg-ps-bg"
                                value={isCounted(r) ? "" : r.amount_rs}
                                disabled={earnLocked || isCounted(r)}
                                inputMode="decimal"
                                placeholder={isCounted(r) ? "worked out" : "50000"}
                                onChange={e => updateEarning(r.key, { amount_rs: e.target.value })}
                              />
                              {/* Shown only once it parses. paiseFromRupeeInput
                                  returns null rather than coercing, so a half-typed
                                  amount simply shows nothing instead of a number
                                  that is not what was typed. */}
                              {r.kind in COUNTED ? (
                                <CountedAtARate row={r} unit={COUNTED[r.kind]} least={r.kind === "overtime" ? overtime?.least[r.employee_id] ?? null : null}
                                  disabled={earnLocked} onChange={patch => updateEarning(r.key, patch)} />
                              ) : null}
                              {paiseFromRupeeInput(r.amount_rs) !== null && (
                                <div className="text-2xs text-ps-label text-right mt-0.5">
                                  {formatPaise(paiseFromRupeeInput(r.amount_rs) as number)}
                                </div>
                              )}
                            </td>
                            <td className="py-2 pr-3">
                              <input aria-label="Paid every (months)"
                                type="number" min={1} max={12}
                                className="border rounded px-2 py-1 text-sm w-16"
                                value={r.payment_interval_months ?? ""}
                                disabled={earnLocked}
                                placeholder="—"
                                onChange={e => {
                                  const v = e.target.value === "" ? null : Number(e.target.value);
                                  updateEarning(r.key, { payment_interval_months: v });
                                  applyStatutoryDefaults(r.key, r.kind, v);
                                }}
                              />
                            </td>
                            {(["pf_wages", "esi_wages", "taxable"] as const).map(f => (
                              <td key={f} className="py-2 pr-3">
                                <input aria-label={f === "pf_wages" ? "Counts as PF wages" : f === "esi_wages" ? "Counts as ESI wages" : "Part of taxable salary"}
                                  type="checkbox"
                                  checked={r[f]}
                                  disabled={earnLocked}
                                  onChange={e => updateEarning(r.key, { [f]: e.target.checked })}
                                />
                              </td>
                            ))}
                            <td className="py-2">
                              <button
                                className="text-ps-label hover:text-state-problem disabled:opacity-40"
                                disabled={earnLocked}
                                aria-label="Remove earning"
                                onClick={() => setEarnings(prev =>
                                  prev.filter(x => x.key !== r.key))}
                              >
                                <Trash2 size={14} />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>

                    {overtime ? <p className="mt-3 text-2xs text-ps-label">{overtime.how}</p> : null}
                    {earnings.some(r => r.divergence) && (
                      <div className="mt-4 space-y-1">
                        {earnings.filter(r => r.divergence).map(r => (
                          <p key={r.key} className="text-xs text-state-attention flex items-start gap-1.5">
                            <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                            {r.divergence}
                          </p>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>

      {showImport && firmId && (
        <CsvImportModal
          title="Import Attendance from CSV"
          columns={ATTENDANCE_IMPORT_COLUMNS}
          templateFilename="practicesync-attendance-template.xlsx"
          onClose={() => setShowImport(false)}
          onImport={async (rows: ImportRow[]) => {
            let imported = 0;
            const errors: string[] = [];
            for (const row of rows) {
              const emp = employees.find(e => e.name.toLowerCase() === row.employee_name?.toLowerCase());
              if (!emp) { errors.push(`Employee "${row.employee_name}" not found`); continue; }
              const empId = emp.id;
              // `|| 26` turned an unparseable working_days into a confident 26
              // and `|| 0` turned an unparseable leave count into no leave —
              // the same silent-default fault as the seeded row, one column
              // down. A number that is not a number rejects the ROW.
              const nums: Record<string, number> = {};
              let bad = false;
              for (const [field, fallback] of [["working_days", 26], ["days_present", 26],
                                               ["casual_leaves", 0], ["sick_leaves", 0],
                                               ["earned_leaves", 0], ["other_leaves", 0]] as [string, number][]) {
                const raw = (row as Record<string, string | undefined>)[field];
                if (raw === undefined || raw === "") { nums[field] = fallback; continue; }
                const n = Number(raw.trim());
                if (!Number.isInteger(field === "working_days" ? n : n * 2) || n < 0) {
                  errors.push(`${emp.name}: ${field} "${raw}" is not a number of ${field === "working_days" ? "whole days" : "whole or half days"}`);
                  bad = true;
                  break;
                }
                nums[field] = n;
              }
              if (bad) continue;
              setAttendance(prev => ({
                ...prev,
                [empId]: {
                  employee_id: empId,
                  working_days: nums.working_days,
                  days_present: nums.days_present,
                  casual_leaves: nums.casual_leaves,
                  sick_leaves: nums.sick_leaves,
                  earned_leaves: nums.earned_leaves,
                  other_leaves: nums.other_leaves,
                },
              }));
              // An imported row is an entered row: it goes to the server on the
              // next Save, and nothing else would mark it.
              setTouched(prev => new Set(prev).add(empId));
              imported++;
            }
            return { imported, errors };
          }}
          validateRow={(row) => {
            const errs: string[] = [];
            if (!row.employee_name) errs.push("employee_name is required");
            if (row.working_days && isNaN(Number(row.working_days))) errs.push("working_days must be a number");
            if (row.days_present && isNaN(Number(row.days_present))) errs.push("days_present must be a number");
            return errs;
          }}
        />
      )}
    </div>
  );
}
