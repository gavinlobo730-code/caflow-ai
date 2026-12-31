/**
 * Compliance data layer — thin wrapper over the canonical backend engine
 * (compliance_records / routers/compliance_ops.py). All due-date generation,
 * status-workflow validation, and assignment-scoping happen server-side;
 * this file only fetches and adapts the response shape.
 *
 * ComplianceEntry keeps the field names/vocabulary this data layer's five
 * consumer pages have always used (filing_status: pending/in_progress/
 * filed/overdue/na; arn_number; compliance_type as the granular obligation
 * type e.g. GSTR1/GSTR3B/TDS26Q) — genuinely equivalent to the canonical
 * 8-status workflow for these pages' purposes, since none of them ever
 * exposed the intermediate review-workflow states (Awaiting Documents/
 * In Progress/Ready For Review/Ready To File) as distinct concepts; they
 * only ever needed pending vs in-progress vs filed vs overdue.
 *
 * GSTR-1 due: 11th of following month (CGST Act Section 37)
 * GSTR-3B due: 20th of following month (CGST Act Section 39)
 * GSTR-9 due: 31st December (CGST Act Section 44)
 * TDS return: 31st of month following quarter end
 * Advance tax: 15 Jun (15%), 15 Sep (45%), 15 Dec (75%), 15 Mar (100%)
 */
import { api } from "@/lib/api";
import type { ApiResp, ObligationFilingResult } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { getSupabaseClient } from "@/lib/supabase/client";
import { todayIstISO } from "@/lib/dates/format";
import { selectAll } from "@/lib/supabase/selectAll";

export interface ComplianceEntry {
  id: string;
  client_id: string;
  compliance_type: string;
  period_start: string;
  period_end: string;
  due_date: string;
  filing_status: string;
  filed_date?: string;
  arn_number?: string;
  notes?: string;
  risk_score?: number;
  /** What the server calls this obligation for this period — "GSTR-3B Jun 2026",
   *  "Tax Audit FY 2025-26". Written by the engine that generated the row, so a
   *  screen that names an obligation reads this and keeps no table of its own. */
  period_label?: string;
  /** Who prepares and who reviews it (POST-A-206): the internal user ids the obligation names (`preparer_id`, or `assigned_to` where
   *  only that is set) and the names the server resolved for them. A name is null where the server could not resolve the id. */
  preparer_id?: string | null;
  preparer_name?: string | null;
  reviewer_id?: string | null;
  reviewer_name?: string | null;
  approver_id?: string | null;
  /** POST-B-324: the date the rule gave, where a recorded extension moved `due_date`, and the extension's id; both absent otherwise. */
  statutory_due_date?: string | null;
  due_date_extension_id?: string | null;
}

interface RawObligation {
  id: string;
  client_id: string;
  compliance_type: string;
  obligation_type?: string | null;
  period_start: string;
  period_end: string;
  due_date: string;
  status: string;
  filed_date?: string | null;
  acknowledgement_no?: string | null;
  notes?: string | null;
  risk_score?: number;
  period_label?: string | null;
  preparer_id?: string | null;
  assigned_to?: string | null;
  reviewer_id?: string | null;
  approver_id?: string | null;
  preparer_name?: string | null;
  reviewer_name?: string | null;
  statutory_due_date?: string | null;
  due_date_extension_id?: string | null;
}

const STATUS_TO_FILING_STATUS: Record<string, string> = {
  "Not Started": "pending",
  "Awaiting Documents": "pending",
  "In Progress": "in_progress",
  "Ready For Review": "in_progress",
  "Ready To File": "in_progress",
  "Filed": "filed",
  "Completed": "filed",
  "Overdue": "overdue",
  // Recorded by the CA, with a reason, as not owed by this client (POST-A-267, item 4): settled, and not a filing.
  "Not Required": "na",
};

// `compliance_record_service.escalate()` records escalation-tier bookkeeping
// only and never patches a record's own `status` column — nothing in the
// backend automatically writes status="Overdue" (a CA moving a record there
// by hand is the only way it is ever reached, per VALID_TRANSITIONS). So a
// genuinely overdue obligation (due_date in the past, still "Not Started")
// mapped to "pending" forever, disagreeing with the due-date text these
// pages separately colour red by comparing against `today` themselves.
// Deriving it here, once, is what keeps the badge and the due-date colour in
// agreement everywhere ComplianceEntry is read from.
const TERMINAL_FILING_STATUSES = new Set(["filed", "na"]);

function toEntry(raw: RawObligation): ComplianceEntry {
  const mapped = STATUS_TO_FILING_STATUS[raw.status] ?? "pending";
  const isOverdue = !TERMINAL_FILING_STATUSES.has(mapped)
    && !!raw.due_date && raw.due_date < todayIstISO();
  return {
    id: raw.id,
    client_id: raw.client_id,
    compliance_type: raw.obligation_type || raw.compliance_type,
    period_start: raw.period_start,
    period_end: raw.period_end,
    due_date: raw.due_date,
    filing_status: isOverdue ? "overdue" : mapped,
    filed_date: raw.filed_date ?? undefined,
    arn_number: raw.acknowledgement_no ?? undefined,
    notes: raw.notes ?? undefined,
    risk_score: raw.risk_score,
    period_label: raw.period_label ?? undefined,
    preparer_id: raw.preparer_id ?? raw.assigned_to ?? null,
    preparer_name: raw.preparer_name ?? null,
    reviewer_id: raw.reviewer_id ?? null,
    reviewer_name: raw.reviewer_name ?? null,
    approver_id: raw.approver_id ?? null,
    statutory_due_date: raw.statutory_due_date ?? null,
    due_date_extension_id: raw.due_date_extension_id ?? null,
  };
}

/** The obligation calendar as the server buckets it. */
export interface ObligationCalendar {
  upcoming: ComplianceEntry[];
  overdue: ComplianceEntry[];
  completed: ComplianceEntry[];
}

/**
 * The obligations DUE inside a window, plus every overdue one, from
 * `GET /api/compliance/obligations/calendar` — assignment-scoped and with every
 * due date computed by `services/compliance_engine`, QRMP and all. A month grid
 * asks for its month, so what crosses the wire is the answer and not every
 * obligation the firm has ever generated.
 *
 * A payload that is not the expected shape is NO DATA, not a crash
 * (`lib/api/shape`): each bucket is a list or it is empty. A refusal THROWS, so
 * the caller can tell a quiet month from a failed fetch.
 */
export async function getObligationCalendar(
  params: { dateFrom: string; dateTo: string; clientId?: string },
): Promise<ObligationCalendar> {
  const res = await api.complianceOps.calendar({
    date_from: params.dateFrom, date_to: params.dateTo,
    ...(params.clientId ? { client_id: params.clientId } : {}),
  });
  if (!res?.success) throw new Error(res?.error ?? "The calendar could not be loaded.");
  const d = objectOrNull<Record<string, unknown>>(res.data) ?? {};
  const rows = (v: unknown) => arrayOrEmpty<RawObligation>(v).map(toEntry);
  return { upcoming: rows(d.upcoming), overdue: rows(d.overdue), completed: rows(d.completed) };
}

/** One obligation on the caller's own list (`GET /api/compliance/obligations/mine`). */
export interface MyObligation {
  id: string;
  clientId: string | null;
  clientName: string | null;
  label: string;
  dueDate: string | null;
  status: string | null;
  roles: string[];
  overdue: boolean;
  /** The open task somebody else is working this obligation as (POST-A-206), or null. */
  workedAsTaskId: string | null;
}

export interface MyObligations {
  obligations: MyObligation[];
  total: number;
  overdue: number;
  /** Open obligations in the caller's reach with nobody named on them: nobody's list carries them. */
  unassigned: number;
  /** The caller's obligations they are working as their own task, shown on My Work as that task and not here (POST-A-206). */
  shownAsYourTasks: number;
}

/** The open obligations the caller is named on as preparer, reviewer or approver, soonest due first (POST-A-206). Read from the
 *  obligation store Deadlines shows. A refusal THROWS, so My Work can tell "none" from "could not be read". */
export async function getMyObligations(): Promise<MyObligations> {
  const res = await api.complianceOps.mine();
  if (!res?.success) throw new Error(res?.error ?? "Your obligations could not be loaded.");
  const d = objectOrNull<Record<string, unknown>>(res.data) ?? {};
  const str = (v: unknown) => (typeof v === "string" && v ? v : null);
  const obligations = arrayOrEmpty<Record<string, unknown>>(d.obligations).map((o) => ({
    id: String(o.id ?? ""),
    clientId: str(o.client_id),
    clientName: str(o.client_name),
    // The server's own name for the obligation and its period ("GSTR-3B Jun 2026"); the type code only where it wrote none.
    label: str(o.period_label) ?? str(o.obligation_type) ?? str(o.compliance_type) ?? "Obligation",
    dueDate: str(o.due_date)?.slice(0, 10) ?? null,
    status: str(o.status),
    roles: arrayOrEmpty<string>(o.my_roles).filter((r) => typeof r === "string"),
    overdue: o.overdue === true,
    workedAsTaskId: str(o.worked_as_task_id),
  }));
  const num = (v: unknown, fallback: number) => (typeof v === "number" && Number.isFinite(v) ? v : fallback);
  return {
    obligations,
    total: num(d.total, obligations.length),
    overdue: num(d.overdue, obligations.filter((o) => o.overdue).length),
    unassigned: num(d.unassigned_in_scope, 0),
    shownAsYourTasks: num(d.shown_as_your_tasks, 0),
  };
}

/** Fetches compliance obligations (assignment-scoped server-side), optionally
 * for one client. */
export async function getComplianceCalendar(clientId?: string): Promise<ComplianceEntry[]> {
  const params: Record<string, string> = {};
  if (clientId) params.client_id = clientId;
  const res = (await api.complianceOps.obligations(params)) as ApiResp<{ obligations: RawObligation[]; total: number }>;
  return (res.data?.obligations ?? []).map(toEntry);
}

/**
 * Direct-Supabase variant of getComplianceCalendar, for the internal-staff
 * client workspace ONLY (apps/web/app/clients/[id]/compliance/page.tsx).
 *
 * list_obligations (routers/compliance_ops.py) does a plain
 * compliance_record_service.list_records() (.eq(firm_id).eq(client_id), see
 * repositories/compliance_records_repository.py) and then applies
 * core.authz.filter_by_client() — assignment scope: Partner sees the whole
 * firm, every other role only sees clients present in their own
 * user_client_assignments rows (Module 9.0 / M2, M5).
 *
 * Migration 084_assignment_scoped_rls.sql puts the identical check
 * (public.can_access_client(), keyed off the same user_client_assignments
 * table, same Partner-is-firm-wide exception) directly on compliance_records
 * as a RESTRICTIVE policy — it ANDs with the firm-isolation policy from
 * 005_supabase_auth_rls.sql and the internal-client guardrail from
 * 074_internal_client_rls_guardrails.sql, so a browser session authenticated
 * via getSupabaseClient() (anon key + user JWT, real RLS enforcement — unlike
 * the backend's service-role key) gets a result set that is a subset-or-equal
 * of what filter_by_client() would return, never a superset. Verified safe to
 * read directly for that reason.
 *
 * NOT wired into getComplianceCalendar() itself: that function is also called
 * from app/deadlines/page.tsx, app/reports/page.tsx,
 * app/clients/[id]/overview/page.tsx, and app/client-portal/page.tsx. The
 * portal page authenticates portal users through a separate identity table
 * (client_portal_users, hardened in 163_harden_client_portal_users_rls.sql)
 * whose relationship to user_client_assignments/RLS has not been verified —
 * changing the shared function would silently change what a portal client
 * can read, which is outside what this conversion checked. Also note
 * risk_score is computed in Python (_compute_risk_score in
 * services/compliance_record_service.py), not a stored column, so it comes
 * back undefined here; the compliance page doesn't render it.
 */
export async function getComplianceCalendarDirect(clientId: string): Promise<ComplianceEntry[]> {
  // Paged (POST-A-135): a client's whole obligation history is listed oldest first, so a cut at the ~1000-row cap would drop the
  // NEWEST obligations, the ones due now.
  const supabaseForCalendar = getSupabaseClient();
  const { data, error } = await selectAll(() => supabaseForCalendar
    .from("compliance_records")
    .select(
      "id, client_id, compliance_type, obligation_type, period_start, period_end, due_date, status, filed_date, acknowledgement_no, notes, statutory_due_date, due_date_extension_id"
    )
    .eq("client_id", clientId)
    .is("deleted_at", null)
    .order("due_date")
    .order("id"));
  // Throws (rather than swallowing to []) so the caller can distinguish a
  // genuinely empty calendar from a failed fetch — the only call site
  // (clients/[id]/compliance/page.tsx) is responsible for surfacing this.
  if (error) throw error;
  return ((data ?? []) as RawObligation[]).map(toEntry);
}

/** Generates the client's statutory obligations for the current FY
 * (idempotent — safe to call every time the calendar is empty). Server-side
 * equivalent of the old client-side GST-deadline generator; also covers
 * ITR/TDS/MCA when the client has an active service engagement for them. */
export async function seedComplianceCalendar(clientId: string): Promise<void> {
  await api.complianceOps.generate({ client_id: clientId });
}

/** What the server says it will reopen. A rule that could not be read is "none": the screen then offers no Reopen, which is the
 *  cautious answer. The read is tried three times, because the first request after the API has been asleep can time out and a
 *  Manager would otherwise see no Reopen button on a screen that was open all day with nothing to say why. */
export interface ReopenRule {
  types: string[];
  maxReasonChars: number;
  /** The obligation types the server will record as NOT REQUIRED of the client (POST-A-267, item 4). Empty when it could not be read
   *  or the server is older than the field, so the screen then offers no such button. */
  notRequirableTypes: string[];
}

const REOPEN_RULE_ATTEMPTS = 3;
const REOPEN_RULE_PAUSE_MS = 2500;

export async function getReopenRule(): Promise<ReopenRule> {
  for (let attempt = 1; attempt <= REOPEN_RULE_ATTEMPTS; attempt += 1) {
    try {
      const res = await api.complianceOps.reopenableTypes();
      const d = objectOrNull<Record<string, unknown>>(res?.data) ?? {};
      const max = typeof d.max_reason_chars === "number" ? d.max_reason_chars : 500;
      return {
        types: arrayOrEmpty<string>(d.obligation_types).filter((t) => typeof t === "string"),
        maxReasonChars: max,
        notRequirableTypes: arrayOrEmpty<string>(d.not_requirable_types).filter((t) => typeof t === "string"),
      };
    } catch {
      if (attempt < REOPEN_RULE_ATTEMPTS) await new Promise((resolve) => setTimeout(resolve, REOPEN_RULE_PAUSE_MS));
    }
  }
  return { types: [], maxReasonChars: 500, notRequirableTypes: [] };
}

/** What the books hold for one monthly TDS deposit's month, in the server's words (POST-A-674). */
export interface TdsMonthBooks {
  state: "no_tax" | "tax" | "wait";
  sentence: string;
}

/** What the books hold for each of the client's open monthly TDS deposits whose month has ended, keyed by obligation id. A month
 *  the server did not answer for is simply absent, and an answer that could not be read is thrown: the screen then says nothing
 *  about the books rather than guessing. */
export async function getTdsMonthBooks(clientId: string): Promise<Record<string, TdsMonthBooks>> {
  const res = await api.complianceOps.tdsMonthBooks(clientId);
  if (!res?.success) throw new Error(res?.error ?? "What the books hold for the TDS months could not be read.");
  const months = objectOrNull<Record<string, unknown>>(res.data?.months) ?? {};
  const out: Record<string, TdsMonthBooks> = {};
  for (const [id, value] of Object.entries(months)) {
    const v = objectOrNull<Record<string, unknown>>(value);
    if (v && (v.state === "no_tax" || v.state === "tax" || v.state === "wait") && typeof v.sentence === "string") {
      out[id] = { state: v.state, sentence: v.sentence };
    }
  }
  return out;
}

/** Records, with the CA's written reason, that an obligation is not owed by this client (`POST /obligations/{id}/not-required`,
 *  `compliance.approve`), or takes that back (`/required-again`). Returns the server's sentence; a refusal is thrown carrying it. */
export async function setObligationRequired(id: string, required: boolean, reason: string): Promise<string> {
  const res = required
    ? await api.complianceOps.requiredAgain(id, reason)
    : await api.complianceOps.notRequired(id, reason);
  if (!res?.success) throw new Error(res?.error ?? "The obligation could not be changed.");
  return typeof res.data?.message === "string" ? res.data.message : "Saved.";
}

/** Takes back a recorded filing on a statutory deposit (POST-A-267, item 3). Returns the server's sentence, which says what the
 *  reopen did not touch: the payment record that closed the obligation is still there, and for some deposits the next save of that
 *  register can close it again. A refusal is thrown as an Error carrying the server's sentence: the caller shows it as written. */
export async function reopenObligation(id: string, reason: string): Promise<string> {
  const res = await api.complianceOps.reopen(id, reason);
  if (!res?.success) throw new Error(res?.error ?? "The obligation could not be reopened.");
  return typeof res.data?.message === "string" ? res.data.message : "Reopened.";
}

/** Marks an obligation filed, walking the canonical workflow's remaining
 * steps server-side. Optionally records an ARN/acknowledgement number.
 *
 * `filedDate` is the date the return was filed on the portal. For a GSTR-1 or
 * GSTR-3B the server requires it and, with it, records the filing and closes
 * the period — the answer says whether it did, and this returns it so the
 * screen can tell the CA, rather than discarding it the way this function used
 * to. A refusal (422) is thrown as an Error carrying the server's sentence. */
export async function markFiled(
  id: string,
  opts: { arn?: string; filedDate?: string } = {},
): Promise<ObligationFilingResult> {
  const res = await api.complianceOps.markFiled(id, {
    acknowledgementNo: opts.arn, filedDate: opts.filedDate,
  });
  return res.data;
}

/** What each obligation key is called on a screen, from the server's one list (POST-A-687). An empty map when it could not be read,
 *  so a screen falls back to the key rather than to nothing. */
export async function getObligationNames(): Promise<Record<string, string>> {
  try {
    const res = await api.complianceOps.obligationNames();
    const names = objectOrNull<Record<string, unknown>>(objectOrNull<Record<string, unknown>>(res?.data)?.names) ?? {};
    return Object.fromEntries(Object.entries(names).filter(([, v]) => typeof v === "string")) as Record<string, string>;
  } catch {
    // The names only label rows: without them each row shows its key, as before, and nothing else on the screen depends on them,
    // so a failed read is not worth a message of its own.
    return {};
  }
}

/** An obligation's name from that map, or its key where the map holds none. */
export function obligationName(names: Record<string, string>, key: string | null | undefined): string {
  return (key && names[key]) || key || "";
}
