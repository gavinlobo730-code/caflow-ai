import type { SameFile } from "@/lib/documents/sameFile";
import type { KeptDocument } from "@/lib/documents/keptDocuments";
import type { ObligationKind, ObligationStages } from "@/lib/practice/obligationStages";
import { PAPER_ROUTES, type PaperKind, type RecordPapers } from "@/lib/documents/recordPapers";
import type { IssuePreflight } from "@/lib/invoices/issueReadiness";
import type { AccountingFramework } from "@/lib/accounting/divisionIi";
import type { EquityShareFacts, EquitySharesView } from "@/lib/accounting/earningsPerShare";
import { supabase } from "@/lib/supabase/client";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";
import { LOCAL_ONLY_REASONS, closedAccountPath, closedAccountReason, isAlreadyOutside, type ClosedAccountReason } from "@/lib/auth/closedAccount";
import { signupStartedHere } from "@/lib/auth/signupStash";
import { withReference } from "@/lib/api/requestReference";
import { doingOf, errorPageSentence, fetchPlain, LONG_REQUEST_BOUND_MS, REQUEST_BOUND_MS, jsonPlain, looksLikeMarkup, modelSentence, plainFailure, stillNoAnswerSentence, timedOutSentence, type UntypedJson } from "@/lib/api/failureSentence";
import { fetchUpload, type UploadProgress } from "@/lib/api/uploadWithProgress";
import { announceRequest } from "@/lib/api/writeSignal";
import { exportQuery, type ExportFormat, type ExportParams, type ExportReport } from "@/lib/export/reportExport";
import { recordsUrl, type RecordsOf } from "@/lib/einvoice/invoiceRecords";
import type { BillingCycle } from "@/lib/billing/recurringFees";
import { completionBody, movementBody, type EwayMovement } from "@/lib/einvoice/ewayMovement";
import type { Answer, Body, Data } from "@/lib/api/contract";
// What a refusal carries beside its sentence (POST-A-033), for a page with its own fetch; `errorMessage` below says the sentence.
import { refusalData } from "@/lib/api/refusal";
export { refusalData };

export const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** What PATCH /api/compliance/calendar/{id}/filed answers.
 *
 *  `filing_recorded` is the same question as "is the period now locked".
 *  `filing_not_recorded_reason` is why not, per compliance type — a GSTR-9
 *  tick is a real thing to record and still closes no month, and a silent
 *  no-op there is the defect this replaced in a new place.
 *  `workspace_return` names a prepared GSTR-1/3B for the same client and
 *  period that is still not submitted in the client workspace: the
 *  disagreement, shown rather than resolved, because approving a return needs
 *  Manager+ and an explicit confirmation on the workspace endpoint (CGST §37).
 */
export type MarkFiledResult = {
  record: Record<string, unknown>;
  filing_recorded: boolean;
  filing_not_recorded_reason: string | null;
  period_locked_from: string | null;
  period_locked_to: string | null;
  workspace_return: { id: string; period: string; status: string; table: string } | null;
};

/** What `POST /api/compliance/obligations/{id}/mark-filed` (and `/transition`
 *  to Filed) answers — the OBLIGATION path, which is what /deadlines, a client's
 *  Compliance tab and Practice → Compliance use. The four `filing_*` /
 *  `period_locked_*` keys mean exactly what they mean on `MarkFiledResult`
 *  above and are ABSENT when the move was not to Filed.
 *
 *  For a GSTR-1 or GSTR-3B the server records the filing, and so closes the
 *  period, and REQUIRES the date it was filed on (422 without one): that date
 *  is what the lock message quotes to the next person who tries to post into the
 *  period, so it is asked for rather than assumed. */
export type ObligationFilingResult = {
  obligation: Record<string, unknown>;
  filing_recorded?: boolean;
  filing_not_recorded_reason?: string | null;
  period_locked_from?: string | null;
  period_locked_to?: string | null;
};

/** `public.firms` as the product reads it. `gstin` is RESOLVED — the row's two
 *  GSTIN columns are not both served, because choosing between them is
 *  `domain/firm/identity.py`'s job and a screen that could see both would have
 *  to repeat it. */
export type FirmProfile = {
  id?: string;
  name?: string | null;
  email?: string | null;
  gstin?: string | null;
  pan?: string | null;
  icai_mrn?: string | null;
  phone?: string | null;
  website?: string | null;
  address?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
};

/** Standard backend response envelope: { success, data, error }. */
export type ApiResp<T = unknown> = { success: boolean; data: T; error: string | null };

/** One report kind a schedule may hold (`report_schedule.REPORT_KINDS`); `reason` says why one cannot be scheduled. */
export interface ScheduledReportKind { id: string; label: string; shape: string; available: boolean; reason: string | null }
export interface ScheduledReportKinds {
  kinds: ScheduledReportKind[];
  frequencies: string[];
  min_day: number;
  max_day: number;
  max_recipients: number;
  how_it_works: string;
  mail: { enabled: boolean; sentence: string | null };
}
export interface ScheduledReportRecipient { address: string; source: string; kind: string; name: string | null }
/** One schedule, as `scheduled_report_schedule_service._view` serves it. `problem` is the rule's own sentence saying why the daily
 *  run will not prepare it (apart from its switch), or null. */
export interface ScheduledReportSchedule {
  id: string;
  client_id: string | null;
  client_name: string | null;
  report_type: string;
  report_label: string;
  frequency: string;
  day_of_month: number;
  recipients: string[];
  is_active: boolean;
  created_at: string;
  problem: string | null;
  problem_code: string | null;
}
/** One prepared (or missed, failed, sent, put aside) scheduled report, as `scheduled_report_send_service._view` serves it. */
export interface ScheduledReportRun {
  id: string;
  schedule_id: string;
  client_id: string;
  client_name: string | null;
  report_type: string;
  report_label: string;
  period_label: string;
  due_on: string;
  status: string;
  status_label: string;
  problem: string | null;
  prepared_at: string | null;
  sent_at: string | null;
  sent_to: string[];
  files: { format: "pdf" | "xlsx"; filename: string | null; bytes: number | null }[];
  can_send: boolean;
  can_dismiss: boolean;
}

/** `GET /api/payroll/attendance-board`. */
export interface PayrollAttendanceBoard {
  month: string;
  employees: { id: string; name: string; designation: string; client_id: string }[];
  attendance: {
    id: string; employee_id: string; working_days: number; days_present: number;
    casual_leaves: number; sick_leaves: number; earned_leaves: number; other_leaves?: number;
  }[];
  /** The firm's own practice client, when its roster was added to the sheet because the screen was opened for it. */
  practice_client_id?: string | null;
}

/** `GET /api/payroll/tax-certificates` (POST-B-147): a salary TDS certificate as TRACES issued it, uploaded for a client's
 *  employee and a year, matched by the PAN in its file name or assigned by a member, and held until a member shows it. */
export interface SalaryTaxCertificate {
  id: string;
  client_id: string;
  employee_id: string | null;
  employee_name: string | null;
  /** Whether the matched employee can sign in to the portal yet; null when it is not matched. */
  employee_in_portal: boolean | null;
  financial_year: string;
  /** "16" for a year under the 1961 Act, "130" under the 2025 Act: the server's, from the TDS vocabulary. */
  form: string;
  file_name: string;
  file_size_bytes: number;
  pan_in_name: string | null;
  status: "held" | "shown" | "withdrawn";
  shown_at: string | null;
  withdrawn_at: string | null;
  created_at: string;
  /** On an upload's answer only: why the file was not matched to an employee. */
  why_not_matched?: string | null;
}

export interface SalaryTaxCertificateList {
  rows: SalaryTaxCertificate[];
  total: number;
  returned: number;
  offset: number;
  limit: number;
  form: string | null;
}

export interface SalaryTaxCertificateUpload {
  rows: SalaryTaxCertificate[];
  kept: number;
  matched: number;
  not_matched: number;
  refused: { file_name: string; reason: string }[];
  form: string;
}

/** `GET /api/portal/employee/tax-certificates`: the certificates the employer has shown to the signed-in employee. */
export interface EmployeeTaxCertificate {
  id: string;
  financial_year: string;
  form: string;
  file_name: string;
  file_size_bytes: number;
  shown_at: string;
}

/** `GET /api/gst-workspace/gstr2b/ims-worksheet` (POST-B-092). `reconciled` false: there is no reconciliation to read yet. */
export interface ImsWorksheet {
  what_this_is: string;
  period: string;
  reconciled: boolean;
  gstin: string | null;
  reconciled_at?: string | null;
  document_count: number;
  counts: { accept: number; pending: number };
  rows: {
    record_id: string;
    supplier_gstin: string;
    supplier_name: string;
    document_number: string;
    document_date: string | null;
    document_type: string;
    section: string;
    taxable_paise: number;
    tax_paise: number;
    match_status: string;
    purchase_bill_id: string | null;
    suggestion: "accept" | "pending";
    reason: string;
  }[];
}

/** `GET /api/team/performance` (POST-B-344): one member's figures for the year, as the database counted them. */
export interface TeamPerformanceMember {
  user_id: string;
  name: string | null;
  email: string | null;
  role: string | null;
  is_active: boolean;
  tasks_due: number; tasks_on_time: number; tasks_late: number; tasks_done_when_unrecorded: number;
  tasks_overdue: number; tasks_open: number;
  filings_due: number; filings_on_time: number; filings_late: number; filings_filed_undated: number;
  filings_not_required: number; filings_overdue: number; filings_open: number;
  /** Filings a reviewer sent back, and how many times in all (counted from 27 December 2026). */
  filings_sent_back: number; times_sent_back: number;
  /** Null when nothing was measured: never zero days. */
  wait_median_days: number | null;
  wait_measured: number; wait_unmeasured: number;
  minutes_logged: number;
  /** Of the minutes logged, those on engagements with an hour budget; how many such engagements, and how many are over it on all their time. */
  minutes_on_budgets: number; budgets_worked: number; budgets_over: number;
  clients_carried: number;
  client_filings_late: number; client_filings_overdue: number;
}

export interface TeamPerformance {
  financial_year: string;
  from: string;
  to: string;
  as_of: string;
  scoped: boolean;
  members: TeamPerformanceMember[];
  /** Said where the year began before work sent back from review was counted. */
  sent_back_note?: string | null;
}

/** One entry of the central list of due-date extensions (POST-B-324, migration 803). */
export interface DueDateExtension {
  id: string;
  obligation_type: string;
  covers_from: string;
  covers_to: string;
  /** Two-digit GST state codes; null where it applies everywhere. */
  state_codes: string[] | null;
  extended_due_date: string;
  notification: string;
  notification_date: string;
  read_from: string;
  recorded_by_email: string | null;
  recorded_at: string;
  withdrawn_at: string | null;
  withdrawn_by_email: string | null;
  withdrawn_reason: string | null;
}

/** `GET /api/portal/employee/me`: the signed-in employee's own record. */
export interface EmployeePortalRecord {
  id: string;
  name: string;
  designation: string | null;
  department: string | null;
  pan: string | null;
  bank_account_no: string | null;
  bank_name: string | null;
  bank_ifsc: string | null;
}

/** Whether the signed-in employee is emailed when a payslip is ready, as they chose or by default (POST-B-158). */
export interface EmployeePayslipEmail {
  enabled: boolean;
  /** False until they choose: `enabled` is then what happens by default. */
  chosen: boolean;
  address: string | null;
  /** Whether any such email is being sent at all. */
  mail_on: boolean;
}

/** `GET /api/payroll/runs/{id}/payslip-emails`: how one release's emails stand (POST-B-158). No address and no figure is in it. */
export interface PayslipEmails {
  mail_on: boolean;
  released_on: string | null;
  can_send: boolean;
  /** The server's sentence for why Send does nothing now, or null. */
  why_not: string | null;
  to_send: number;
  rows: { slip_id: string; employee_id: string; name: string | null; employee_code: string | null; state: string; said: string }[];
  note: string;
}

/** `GET /api/portal/employee/payslips`: the employee's own payslips in released runs, newest first. */
export interface EmployeePortalPayslips {
  payslips: {
    id: string;
    /** The run's period as stored: "YYYY-MM", or a bare month number in older rows. */
    month: string;
    gross_paise: number | null;
    net_paise: number | null;
    created_at: string;
  }[];
}

/** `GET /api/portal/employee/leave-balances`: the entitlement recorded for the current calendar year (IST), if any. */
export interface EmployeePortalLeaveBalances {
  year: number;
  balances: {
    id: string;
    year: number;
    casual_leave_balance: number | null;
    sick_leave_balance: number | null;
    earned_leave_balance: number | null;
  }[];
}

/** One Chapter VI-A line of the employee's declaration, as the server serves it. */
export interface EmployeeDeclarationLine {
  id: string;
  section: string;
  label: string | null;
  amount_declared_paise: number;
  amount_verified_paise: number;
  status: string;
}

/** The employee's declaration for a year, as the form shows it (the server owns the employee, client and firm). */
export interface EmployeeDeclarationHead {
  id: string;
  fy: string;
  regime: "new" | "old";
  status: string;
  rent_paid_declared_paise: number;
  landlord_name: string;
  landlord_address: string;
  landlord_pan: string;
  rent_is_metro: boolean;
  lta_declared_paise: number;
  home_loan_interest_declared_paise: number;
  lender_name: string;
  lender_pan: string;
  other_income_declared_paise: number;
  house_property_loss_declared_paise: number;
  /** Tax others have already deducted (never an employer's) or collected in the year (POST-A-929). */
  other_tds_declared_paise?: number;
  other_tcs_declared_paise?: number;
  proofs_verified: boolean;
}

/** `GET/PUT /api/portal/employee/tax-declaration`: `declaration` is null when none is filed for the year. */
export interface EmployeeTaxDeclaration {
  fy: string;
  declaration: EmployeeDeclarationHead | null;
  items: EmployeeDeclarationLine[];
  /** The statement's name for the year, the server's: Form 12BB to 2025-26, Form 124 from 2026-27 (POST-A-629). */
  form_name?: string;
  /** What other income and tax already taken are reported in: Form 12BAA to 2025-26, Form 122 from 2026-27. Absent from an older server,
   *  which would take the two amounts and drop them, so the screen then offers no box for them. */
  other_form_name?: string;
}

/** The body of `PUT /api/portal/employee/tax-declaration`: what the employee states, and nothing the CA verifies. */
export interface EmployeeTaxDeclarationBody {
  fy: string;
  regime: "new" | "old";
  rent_paid_declared_paise: number;
  landlord_name: string;
  landlord_address: string;
  landlord_pan: string;
  rent_is_metro: boolean;
  lta_declared_paise: number;
  home_loan_interest_declared_paise: number;
  lender_name: string;
  lender_pan: string;
  other_income_declared_paise: number;
  house_property_loss_declared_paise: number;
  /** Tax others have already deducted (never an employer's) or collected in the year (POST-A-929). */
  other_tds_declared_paise?: number;
  other_tcs_declared_paise?: number;
  items: { section: string; amount_declared_paise: number }[];
}

/** `GET /api/payroll/leave-ledger`. */
export interface PayrollLeaveLedger {
  year: number;
  rows: {
    id: string | null; employee_id: string; year: number;
    casual_leave_balance: number | null; sick_leave_balance: number | null; earned_leave_balance: number | null;
    casual_used: number; sick_used: number; earned_used: number;
  }[];
}

/** One row of `GET /api/client-documents`: `client_documents` as the server serves it (no `firm_id`). */
/** One acceptance request for a stored document (POST-A-202), as the server answers it (never its token). */
export interface DocumentAcceptanceRequest {
  id: string;
  status: "sent" | "accepted" | "declined" | "withdrawn";
  recipient_name: string;
  expires_on: string;
  expired?: boolean;
  viewed_at: string | null;
  accepted_by_name: string | null;
  accepted_at: string | null;
  declined_at: string | null;
  declined_reason: string | null;
  created_at: string;
}

export interface ClientDocumentRow {
  id: string;
  client_id: string;
  file_name: string;
  description: string | null;
  doc_type: string;
  file_path: string;
  file_size: number | null;
  mime_type: string | null;
  expiry_date: string | null;
  financial_year: string | null;
  uploaded_by: string | null;
  version: number | null;
  parent_document_id: string | null;
  /** The folder within the client, a slash path ("Audit 2025-26/Bank"); null is the client's top level (POST-A-203). */
  folder?: string | null;
  created_at: string;
  /** Present only when the list was asked `withLinks`; null when that one link could not be made. */
  download_url?: string | null;
}

/** One row of `GET /api/client-documents/deleted` (POST-B-017): a deleted document a Partner may restore. The stored path is not
 *  served; `deleted_by_name` is null when the member is no longer on the books. */
/** What a tax audit save carries (POST-B-014). Dates are YYYY-MM-DD or null; the turnover is paise. */
export interface TaxAuditSave {
  form_type: "3CA-3CD" | "3CB-3CD";
  status: "not_started" | "in_progress" | "completed" | "filed";
  auditor_name: string | null;
  audit_date: string | null;
  filing_date: string | null;
  udin: string | null;
  ack_number: string | null;
  turnover_paise: number;
}

/** What became of a compliance obligation a recorded filing tried to close: `state` is one word a screen can branch on, and
 *  `message` is the server's sentence for the person. Only `closed` means this request moved it. */
export interface ObligationOutcome {
  state: "closed" | "already_filed" | "not_on_the_calendar" | "not_allowed" | "not_closed";
  closed: boolean;
  obligation_id: string | null;
  message: string;
}

export interface DeletedClientDocumentRow {
  id: string;
  client_id: string;
  file_name: string;
  description: string | null;
  doc_type: string;
  file_size: number | null;
  mime_type: string | null;
  financial_year: string | null;
  version: number | null;
  created_at: string;
  deleted_at: string;
  deleted_by_name: string | null;
}

/** A document type the firm added beyond the six built in (POST-A-203). */
export interface ClientDocumentType {
  id: string;
  name: string;
}

/** What a stored document's details edit may send (POST-A-203); only the fields sent change, and `folder: null` is the top level. */
export interface ClientDocumentDetails {
  description?: string;
  folder?: string | null;
  doc_type?: string;
  financial_year?: string | null;
}

/** A firm's rule for automatic reminders to clients about open document requests (POST-B-322). OFF until `automatic_on`. */
export interface ClientReminderRule {
  automatic_on: boolean;
  chase_every_days: number;
  chase_at_most: number;
  message: string | null;
  updated_at: string | null;
  saved: boolean;
  /** The kinds of filing a client is reminded of before it falls due; none until the firm chooses. */
  deadline_kinds: string[];
  deadline_days_before: number[];
  deadline_message: string | null;
}

/** The filings a firm may choose from, in groups, with their names. */
export interface DeadlineGroup { group: string; kinds: { kind: string; name: string }[] }

/** One coming deadline against the firm's rule. */
export interface DeadlineStanding {
  id: string; client_id: string; client_name: string | null; what: string; due_date: string;
  reminders_sent: number; last_reminded_on: string | null; next_on: string | null; due_today: boolean;
}

/** One open document request and where it stands against the firm's rule; every date is the server's. */
export interface ClientReminderStanding {
  id: string;
  client_id: string | null;
  client_name?: string | null;
  title: string | null;
  due_date: string | null;
  asked_on: string;
  reminders_sent: number;
  last_reminded_on: string | null;
  next_due_on: string | null;
  due_today: boolean;
}

/** One automatic reminder the rule sent, from the practice mail log. */
export interface ClientReminderLogRow {
  id: string;
  request_id: string | null;
  request_title: string | null;
  client_id: string | null;
  client_name: string | null;
  to: string | null;
  status: string | null;
  detail: string | null;
  sent_for_date: string | null;
  created_at: string | null;
}

export interface ClientRemindersOverview {
  rule: ClientReminderRule;
  mail_enabled: boolean;
  open_requests: ClientReminderStanding[];
  deadlines_offered: DeadlineGroup[];
  deadlines: DeadlineStanding[];
  log: ClientReminderLogRow[];
}

/** One books export prepared in the background (POST-A-205, slice 5); every date and figure is the server's. */
export type DataExportKind = "books" | "statements" | "payroll" | "documents" | "edit_log";

export interface DataExportJob {
  id: string;
  kind: DataExportKind;
  /** The files of a finished one: a large export is kept in several. */
  parts: { part: number; bytes: number | null; sha256: string | null }[];
  client_id: string | null;
  client_name: string | null;
  scope: "client" | "firm";
  status: "queued" | "running" | "done" | "failed" | "expired";
  requested_at: string | null;
  finished_at: string | null;
  file_bytes: number | null;
  file_sha256: string | null;
  summary: { clients?: Array<{ client_name: string; status: string; reason?: string; problems?: string[] }>; problems?: string[]; nothing?: string; left_out?: string; note?: string } | null;
  error: string | null;
  expires_at: string | null;
}

export interface ClientDocumentList {
  documents: ClientDocumentRow[];
  returned: number;
  /** With `withLinks`: how many documents have no link (their button must not look like a working one). */
  without_link: number;
  /** Every type a document may be filed under: the six built in, then the firm's own (POST-A-203). */
  categories: string[];
  built_in_categories?: string[];
  firm_types?: ClientDocumentType[];
  /** Every folder in use with its parent levels, sorted (POST-A-203). */
  folders?: string[];
  /** The largest file the server accepts, served so a screen states the real bound. */
  max_upload_bytes: number;
}

/** What a write-down to a net realisable value would do right now
 *  (`POST /api/inventory/items/{id}/writedown-preview`). Every figure is the server's, from the arithmetic that posts it:
 *  `write_down_paise` is 0 and `needed` false when NRV x quantity is not below the carrying value. */
export interface NrvWritedownPreview {
  has_stock: boolean;
  needed: boolean;
  quantity_units: string;
  carrying_value_paise: number;
  new_value_paise: number;
  write_down_paise: number;
}

/** One item of the cross-item NRV review (`POST /api/inventory/nrv-review/preview`, POST-A-111). Every figure is the server's.
 *  `nrv_per_unit_paise` is the value the CA typed, echoed back, and null where they typed none: the sheet never suggests one.
 *  `write_down_paise` and `new_value_paise` are null for an item with no value typed. */
export interface NrvReviewItem {
  service_catalogue_id: string;
  name: string;
  unit: string | null;
  quantity_units: string;
  carrying_value_paise: number;
  average_cost_paise: number;
  nrv_per_unit_paise: number | null;
  write_down_paise: number | null;
  new_value_paise: number | null;
  status: "not_entered" | "write_down" | "not_below_carrying_value" | "no_stock";
}

/** The NRV review sheet: every stock-tracked product that holds stock now, with the server's two sentences about what it is. */
export interface NrvReviewSheet {
  items: NrvReviewItem[];
  item_count: number;
  entered_count: number;
  write_down_count: number;
  carrying_value_paise: number;
  write_down_paise: number;
  measured_now: string;
  no_nrv_of_our_own: string;
}

/** What one posted part of the NRV review did (`POST /api/inventory/nrv-review/post`). `message` is the server's sentence. */
export interface NrvReviewPostResult {
  reference_no: string;
  writedown_date: string;
  posted: { service_catalogue_id: string; name: string; nrv_per_unit_paise: number; write_down_paise: number;
            movement_id: string | null; journal_posted: boolean | null }[];
  not_needed: { service_catalogue_id: string; name: string; nrv_per_unit_paise: number; why: string }[];
  failed: { service_catalogue_id: string; name: string; nrv_per_unit_paise: number; why: string }[];
  posted_count: number;
  not_needed_count: number;
  failed_count: number;
  write_down_paise: number;
  message: string;
}

/** One kind of practice mail a person can switch on or off
 *  (`GET /api/notifications/email-preferences`). The vocabulary and the
 *  defaults are the server's (`domain/practice_notices`) and this screen
 *  holds neither. `is_default` is false only where the person chose. */
export interface EmailPreferenceEvent {
  event_type: string;
  label: string;
  description: string;
  email_enabled: boolean;
  is_default: boolean;
  default_email: boolean;
}

export interface EmailLogRow {
  id: string;
  event_type: string;
  ref_type: string | null;
  ref_id: string | null;
  tier: string | null;
  sent_for_date: string;
  status: "sent" | "failed";
  created_at: string;
}

/** What a portal screen is told about the CLIENT's own notice: created and
 *  "the client knows" are two facts (`services/portal_notice_service`). */
export interface ClientNotice {
  contacts: number;
  emailed: number;
  reason: string | null;
}

/** A client's unread messages, per client (`GET /api/portal/unread`). */
export interface PortalUnreadSummary {
  unread_total: number;
  clients: { client_id: string; client_name: string | null; unread: number; latest_at: string | null }[];
}

/** `GET /api/ai-status` and `POST /api/ai-status/probe` (ai-06). Partner-only and
 *  behind the MFA guard. The server decides every word; the screen decides
 *  nothing and computes nothing. */
export type AiProviderName = "groq" | "gemini";
/** One word per provider: `ok` (answered), `failing` (the last attempt did not),
 *  `unverified` (nothing asked since this server started — NOT the same as
 *  failing) or `not_configured` (no key). An unknown word is rendered as
 *  unverified, never as ok. */
export type AiProviderStatus = "ok" | "failing" | "unverified" | "not_configured";
export interface AiSeen {
  model: string;
  outcome: string;
  at: string | null;
  latency_ms: number | null;
  total_tokens: number | null;
  http_status: number | null;
}
export interface AiFirmCall {
  model: string | null;
  feature: string | null;
  outcome: string | null;
  at: string | null;
  latency_ms: number | null;
  total_tokens: number | null;
}
export interface AiProviderState {
  provider: AiProviderName;
  label: string;
  configured: boolean;
  model: string;
  fallback_models: string[];
  status: AiProviderStatus;
  /** What the server calls the status and how it tones the chip — the browser
   *  holds neither a label table nor a tone table. */
  status_label: string;
  status_tone: "ready" | "problem" | "attention" | "neutral";
  this_process: { last_attempt: AiSeen | null; last_success: AiSeen | null };
  /** `null` with `this_firm_unread` set means the history could not be read —
   *  NOT that this firm has made no calls. */
  this_firm: { last_answered: AiFirmCall | null; last_attempt: AiFirmCall | null } | null;
  this_firm_unread: string | null;
}
export interface AiStatus {
  providers: AiProviderState[];
  not_covered: string[];
}
export interface AiProbeResult {
  provider: AiProviderName;
  /** `ok` it answered; `failed` it did not; `skipped` nothing was asked. */
  state: "ok" | "failed" | "skipped";
  model: string;
  answered_by: string | null;
  latency_ms: number | null;
  total_tokens: number | null;
  sentence: string | null;
  kind: string | null;
  http_status: number | null;
  /** The Callout tone the server chose for this result. */
  tone: "note" | "problem" | "attention";
}
export interface AiProbeAnswer {
  result: AiProbeResult;
  status: AiStatus;
}

/** `GET /api/ai-status/usage` and `PUT /api/ai-status/budget` (ai-17). Partner-only,
 *  behind the MFA guard. Tokens and pages only — the server holds no price, so neither
 *  does the screen. A limit of `null` is NO limit, never zero. */
export interface AiUsageMonth {
  key: string;
  label: string;
  starts_on: string;
  ends_before: string;
}
export interface AiUsageFigures {
  calls: number;
  attempts: number;
  answered: number;
  failed: number;
  refused: number;
  tokens: number;
  reasoning_tokens: number;
  pages: number;
}
export interface AiUsageByFeature extends AiUsageFigures {
  feature: string | null;
  provider: string | null;
  models: string[];
  /** The feature's name on a screen (POST-A-448); absent or null for a feature the server has no name for. */
  label?: string | null;
  /** The company the calls went to, by the name the status page shows. */
  provider_label?: string | null;
}
export interface AiUsageByDay extends AiUsageFigures {
  day: string;
}
export interface AiUsageFolded {
  totals: AiUsageFigures;
  by_feature: AiUsageByFeature[];
  by_day: AiUsageByDay[];
  /** A grouped answer reached the row cap, so the figures may be short. */
  truncated: boolean;
}
export interface AiAllowancePart {
  limit: number | null;
  used: number;
  remaining: number | null;
  reached: boolean;
}
/** One person's or one feature's month, and the limit it is held to, if any (POST-B-086). */
export interface AiFinerLine {
  key: string;
  label: string;
  limits: { monthly_tokens: number | null; monthly_pages: number | null };
  tokens: AiAllowancePart;
  pages: AiAllowancePart;
  reached: boolean;
}
export interface AiAllowance {
  limits: { monthly_tokens: number | null; monthly_pages: number | null };
  updated_at: string | null;
  /** The share of a limit at which the Partners are told; `null` is no notice. */
  alert_percent?: number | null;
  people?: AiFinerLine[];
  features?: AiFinerLine[];
  standing: {
    tokens: AiAllowancePart;
    pages: AiAllowancePart;
    reached: boolean;
    /** The refusal a call would get, set only when an allowance has been reached. */
    sentence: string | null;
    /** Set once the firm's use reaches the level it asked to be told at, and is not yet spent. */
    near?: string | null;
  };
}
/** Whether the firm's AI may read its clients' books (POST-B-082). `looks_figures_up` is the platform's own switch, not the firm's. */
export interface AiBooksSwitchState {
  reads_books: boolean;
  off_at: string | null;
  off_by: string | null;
  looks_figures_up: boolean;
}

export interface AiUsage {
  month: AiUsageMonth;
  current_month: AiUsageMonth;
  choices: { key: string; label: string }[];
  not_covered: string[];
  /** `null` with `unread` set means the usage could not be read — NOT that none was used. */
  usage: AiUsageFolded | null;
  allowance: AiAllowance | null;
  first_recorded_at: string | null;
  unread: string | null;
}

/** A row of `GET /api/clients`, narrowed to what a picker needs. The endpoint
 *  serves the whole `clients` row; naming only these keeps a caller from
 *  quietly depending on a column that is not part of the contract. */
export interface ClientSummary {
  id: string;
  client_name: string;
  entity_type?: string | null;
  /** The list route serves the whole client row, so the PAN is there for a picker to show (POST-A-487). */
  pan?: string | null;
  gstin?: string | null;
}

/** One hub tile, exactly as `domain/hub/tiles.describe()` serialises it.
 *
 *  THE THREE STATES ARE TOLD APART BY TWO FIELDS, and a screen must not
 *  collapse them — the backend keeps them distinct as three different dicts
 *  and `tests/test_a_hub_tile_shows_what_is_outstanding.py` asserts it:
 *
 *    signal: 0     answerable: true    nothing is outstanding
 *    signal: null  answerable: false   nobody can tell — render the reason
 *    signal: null  answerable: true    this one tile's fetch failed
 *
 *  `href` is null where this tile has no destination AT THIS SCOPE (five
 *  modules have no firm-level screen — question G3), so the card must not
 *  render as a link. */
/** ── Related parties — AS 18 ─────────────────────────────────────────────
 *  The disclosure `domain/related_party/disclosure.py` decides. Typed rather
 *  than `unknown`, because a note is read by an auditor and a field the
 *  endpoint does not serve must not be reachable from a screen. */
export interface RelatedPartyDealings {
  sales_paise: number;
  purchases_paise: number;
  receivable_paise: number;
  payable_paise: number;
}

export interface RelatedParty {
  entity_id: string;
  name: string;
  pan: string | null;
  role: string;
  ownership_percent: number | null;
  /** "included" | "excluded" | "undetermined" — three answers, and the third
   *  is the point. See the domain module. */
  standing: string;
  reason: string;
  effective_from: string | null;
  effective_to: string | null;
  /** Always present, NULL where the party carries no PAN and so could not be
   *  matched at all. Null is unknown, never nil. */
  dealings: RelatedPartyDealings | null;
}

export interface RelatedPartyDisclosure {
  client_id: string;
  /** The year the note is of, and the day its balances stand at: the year's last, or today where it has not ended. */
  financial_year: string;
  as_at: string;
  parties: RelatedParty[];
  included_count: number;
  undetermined_count: number;
  disclosure_required: boolean;
  section_185_loans: Record<string, unknown>[];
  entity_relationships: Record<string, unknown>[];
  gaps: string[];
  notes: string[];
  /** This year and the last: what was billed by a related party recorded as a non-resident supplier, in the server's sentences. Absent
   *  from an older server; an entry with no sentence found no such bill, which is not known and never "not owed". */
  transfer_pricing?: { financial_year: string; non_resident_billed_paise: number; above_documentation_threshold: boolean | null;
    sentences: string[] }[];
}

/** One person (or company) at two of the firm's clients, as the server describes it. A name is null when it could not be read, and the screen says so. */
export interface CrossClientMatch {
  id: string;
  entity_id: string;
  entity_name: string | null;
  client_id_a: string;
  client_id_b: string;
  client_a_name: string | null;
  client_b_name: string | null;
  match_type: string;
  match_value: string;
  status: "pending" | "confirmed" | "rejected";
  notes: string | null;
  created_at: string;
}

export interface ClientEntityRole {
  id: string;
  entity_id: string | null;
  client_id: string;
  role: string;
  ownership_percent: number | null;
  effective_from: string | null;
  effective_to: string | null;
  notes: string | null;
  entity_name: string | null;
  entity_type: string | null;
  pan: string | null;
  email: string | null;
}

export interface RelationshipEntity {
  id: string;
  full_name: string;
  entity_type: string;
  pan: string | null;
  email: string | null;
}

/** `GET /api/intelligence/workload-insights` — `compute_workload_insights`. */
export interface WorkloadInsight {
  /** "overload" | "idle" | "unassigned_backlog" */
  type: string;
  user_id?: string;
  user_name?: string;
  detail: string;
}

export interface WorkloadInsightsPayload {
  insights: WorkloadInsight[];
  open_tasks: number;
  team_size: number;
}

export interface HubTile {
  id: string;
  label: string;
  href: string | null;
  question: string;
  unit: "count" | "paise";
  answerable: boolean;
  no_signal_because: string | null;
  signal: number | null;
  /** A sentence the server puts beside a figure that alone would mislead (the TDS tile's unrecorded tax); null for every other tile. */
  caveat?: string | null;
}

export interface HubPayload {
  scope: "firm" | "client";
  client_id: string | null;
  tiles: HubTile[];
}

/** One client's row on a firm-level module worklist, exactly as
 *  `services/hub_worklist_service._with_names` serialises it.
 *
 *  `client_name` is null where the name could not be read. The row is STILL
 *  listed — a queue that silently omits a client is the failure the screen
 *  exists to prevent — so the screen shows the id rather than dropping it. */
export interface HubWorklistRow {
  client_id: string;
  signal: number;
  client_name: string | null;
  entity_type?: string | null;
}

/** A firm-level module worklist: which clients need work on one hub tile.
 *
 *  `question`, `unit` and `label` come off the TILE (`domain/hub/tiles.py`),
 *  never restated here, so a tile whose question is reworded cannot leave its
 *  worklist describing the old one.
 *
 *  `clients_examined` is what makes an empty `rows` readable: zero rows over
 *  forty clients is "nothing outstanding", zero rows over zero clients is
 *  "you are assigned to no clients". Same three-state discipline the hub's own
 *  tiles take. */
/** Where a client stands on its margin, or why it has none. `not_billed`: time was recorded and nothing was issued in the
 *  period. `no_time`: billed and no time recorded at all, so the cost is unknown. `unpriced`: billed, and some of the time
 *  is a member's with no cost rate. The other three are bands of a margin that is known (the product's own, not a
 *  statutory figure). */
export type ProfitabilityStatus = "healthy" | "fair" | "at_risk" | "not_billed" | "no_time" | "unpriced";

/** `GET /api/analytics/profitability`. Fee revenue (before GST, on invoices that are issued, by the invoice's own date) less what the time cost,
 *  in integer paise: each member's COST rate times the hours they recorded. A member with no cost rate is unknown and not
 *  zero: those hours are counted in `unrated_minutes`, the cost of the others is still shown, and a client's profit and
 *  margin are `null`, never revenue less nothing (POST-B-321). `firm_metrics` narrows with the caller's book on this
 *  endpoint (deliberately: the totals are summed from the very per-client rows being filtered, so leaving them
 *  firm-wide would let an Executive recover the practice's position by subtracting their own clients). */
/** Where the fee revenue behind an answer was read from (POST-B-193): the earlier fee bills and the fee bills in the firm's
 *  own books. The server also says it in words, at the end of `not_measured`. */
export interface RevenueSources {
  earlier_fee_bills_paise: number;
  practice_books_paise: number;
  /** "read", or "not_set_up" when the firm has no practice client yet. */
  practice_books: string;
  /** Billed in the firm's own books to customers that are no client of the firm; `null` for a caller who is not told. */
  unlinked_paise: number | null;
  unlinked_customers: number | null;
}

export interface ProfitabilityPayload {
  period: string;
  firm_metrics: {
    total_revenue_paise: number;
    /** What the hours that HAVE a cost rate cost: short of the whole cost while `cost_is_complete` is false, and `null`
     *  when no hour has a rate at all (a sum of nothing is not a cost of 0). */
    total_cost_paise: number | null;
    cost_is_complete: boolean;
    unrated_minutes: number;
    /** `null` while any client's cost is unknown. */
    profit_paise: number | null;
    profit_margin_pct: number | null;
    /** The profit of the `clients_with_cost` clients alone: a figure with its scope named. */
    profit_on_known_paise: number;
    clients_with_cost: number;
    clients_without_cost: number;
    num_clients_billed: number;
    num_clients_not_billed: number;
    avg_profit_per_client_paise: number | null;
    /** Hours recorded against no client: in no client's cost. `null` for a caller assigned to some clients only, who
     *  cannot see them. */
    minutes_without_client: number | null;
  };
  /** Who has hours with no cost rate that leave a client's cost short, the most first. `user_id` is null for a member
   *  who is no longer on the team. */
  cost_rates_missing: {
    user_id: string | null;
    user_name: string;
    minutes: number;
  }[];
  /** What the figures are and are not, in the server's words. Rendered beside them. */
  not_measured: string[];
  revenue_sources: RevenueSources;
  by_client?: {
    client_id: string;
    client_name: string;
    revenue_paise: number;
    /** What the hours that have a cost rate cost, or `null` when none of them has one. */
    cost_paise: number | null;
    /** True only where some time was recorded and every minute of it has a cost rate. */
    cost_is_complete: boolean;
    unrated_minutes: number;
    effort_minutes: number;
    profit_paise: number | null;
    profit_margin_pct: number | null;
    status: ProfitabilityStatus;
  }[];
}

/** One member's cost rate, as `GET /api/billing/staff-cost-rates` serves it: what an hour of their time costs the
 *  practice. `cost_rate_paise: null` means nobody has said, which is NOT that an hour costs nothing. It is not what an
 *  hour bills at (`StaffBillableRate`). */
export interface StaffCostRate {
  id: string;
  full_name: string | null;
  role?: string | null;
  is_active?: boolean;
  cost_rate_paise: number | null;
}

/** The window an analytics screen asks for: a running week, month or quarter, one whole financial year
 *  (`financialYear` is the label, e.g. `2025-26`, and only with `period: "fy"`), or any two days (`dateFrom` and `dateTo`,
 *  `YYYY-MM-DD`, and only with `period: "custom"`). The server resolves it and refuses what it cannot (POST-A-427). */
export interface AnalyticsWindow {
  period: "week" | "month" | "quarter" | "fy" | "custom";
  financialYear?: string;
  dateFrom?: string;
  dateTo?: string;
}

function analyticsWindowQuery(window: AnalyticsWindow): URLSearchParams {
  const q = new URLSearchParams({ period: window.period });
  if (window.period === "fy" && window.financialYear) q.set("financial_year", window.financialYear);
  if (window.period === "custom") {
    if (window.dateFrom) q.set("date_from", window.dateFrom);
    if (window.dateTo) q.set("date_to", window.dateTo);
  }
  return q;
}

/** `GET /api/analytics/revenue-vs-effort`. What was billed against what the billable time was worth.
 *
 *  `realization_rate` is the fee before GST invoiced on the engagements THAT HAVE BILLABLE TIME RECORDED, over the worth of
 *  that time, each entry priced from the rate it was recorded with, so 1.0 means they recovered exactly what the time was
 *  worth. THE WORTH IS NOT SHOWN WHERE IT IS NOT KNOWN: `realization_rate` is `null` while any billable minute has no rate
 *  (`unpriced_minutes` says how many), and `avg_revenue_per_hour_paise` is `null` with no billable time. A `null` is drawn
 *  as a dash and never as 0 (POST-A-426). What the ratio leaves out is named, never dropped: `revenue_without_time_paise`
 *  (fees on an engagement with no billable time, a fixed-fee return nobody timed), `revenue_without_engagement_paise`
 *  (fees on an invoice that names no engagement) and `minutes_without_engagement` (billable time that names none). */
export interface RealizationPayload {
  period: string;
  total_revenue_paise: number;
  revenue_without_time_paise: number;
  revenue_without_engagement_paise: number;
  total_billable_minutes: number;
  unpriced_minutes: number;
  billable_time_value_paise: number | null;
  minutes_without_engagement: number;
  avg_revenue_per_hour_paise: number | null;
  realization_rate: number | null;
  by_client: {
    client_id: string;
    client_name: string;
    revenue_paise: number;
    revenue_without_time_paise: number;
    revenue_without_engagement_paise: number;
    minutes_without_engagement: number;
    effort_minutes: number;
    unpriced_minutes: number;
    billable_time_value_paise: number | null;
    revenue_per_hour_paise: number | null;
    realization_rate: number | null;
  }[];
  by_engagement: {
    engagement_id: string;
    service_type: string;
    revenue_paise: number;
    revenue_without_time_paise: number;
    effort_minutes: number;
    unpriced_minutes: number;
    billable_time_value_paise: number | null;
    revenue_per_hour_paise: number | null;
    realization_rate: number | null;
  }[];
  not_measured: string[];
  revenue_sources: RevenueSources;
}

/** `GET /api/intelligence/compliance-risk`. Per-client risk of missing a
 *  filing, scored on the CLIENT'S OWN compliance records — overdue count,
 *  due-within-seven-days count, and any history of filing late. Not a money
 *  figure and not derived from task volume. */
export interface ComplianceRiskPayload {
  clients: {
    client_id: string;
    client_name: string;
    risk_score: number;
    risk_level: string;
    overdue_count: number;
    due_soon_count: number;
    late_filing_history: number;
    predicted_misses: {
      record_id?: string | null;
      compliance_type?: string | null;
      due_date?: string | null;
      reason?: string | null;
    }[];
  }[];
  high_risk_count: number;
  computed_at?: string | null;
}

/** `GET /api/cash-flow-forecast`. Every figure is integer paise and every one
 *  of them is a document somebody issued or received — nothing here is an
 *  average month or a seasonal fill. `unpriced` names the legs deliberately
 *  left out (statutory, payroll) and arrives on EVERY answer, because a dip a
 *  CA is reading has to say what it excludes. */
export interface CashFlowForecastPayload {
  as_at: string;
  /** Null, with every month's balance, where no bank or cash ledger has an entry: `gaps` says so (POST-A-998). */
  opening_paise: number | null;
  months: {
    period: string;
    label: string;
    opening_paise: number | null;
    inflows_paise: number;
    outflows_paise: number;
    closing_paise: number | null;
    by_kind: Record<string, number>;
    is_shortfall: boolean;
  }[];
  first_shortfall: string | null;
  overdue_in_paise: number;
  overdue_out_paise: number;
  undated: { amount_paise: number; kind: string; reference: string }[];
  unpriced: { leg: string; why: string }[];
  gaps: string[];
}

/** `GET /api/intelligence/relationship-health`. `outstanding_paise` is REAL
 *  money — summed off invoices with status Issued or Overdue — not a figure
 *  derived from task counts, which is the trap CLAUDE.md records and which the
 *  memory pipeline's `cash_flow_risk_months` actually was until 25-09-2026. */
export interface RelationshipHealthPayload {
  clients: {
    client_id: string;
    client_name: string;
    health_score: number;
    health_level: string;
    open_tasks: number;
    overdue_tasks: number;
    /** null (not 0) when `fees_withheld`: the practice's fees are a Partner's to read, and a count printed as 0
     *  would say a client who owes the practice money owes none. */
    overdue_invoices: number | null;
    outstanding_paise: number | null;
    recent_activity?: number;
  }[];
  at_risk_count: number;
  /** true when the caller's role may not read the practice's fees; the two figures above are then null. */
  fees_withheld?: boolean;
  computed_at?: string | null;
}

/** `GET /api/intelligence/recommendations`. What to do, ranked. */
export interface RecommendationsPayload {
  recommendations: {
    category?: string | null;
    priority: string;
    title: string;
    detail?: string | null;
    action?: string | null;
    client_id?: string | null;
  }[];
  total?: number;
  critical?: number;
  high?: number;
  medium?: number;
  low?: number;
}

/** `GET /api/intelligence/digest` — what needs attention today across the
 *  caller's own clients (ai-25). Every `count` is read off an existing check;
 *  `summary` is a model's wording of them or the plain sentence, and
 *  `summary_source` says which. `count` is null where nobody looked
 *  (`status: "unknown"`), which is not zero. */
export interface PracticeDigestPayload {
  as_of: string;
  generated_at: string;
  scoped: boolean;
  summary: string;
  summary_source: "model" | "rule-based";
  model_used: string | null;
  basis: string;
  gaps: string[];
  items: {
    key: string;
    label: string;
    status: "attention" | "clear" | "unknown";
    count: number | null;
    headline: string;
    source: string;
    clients: { client_id: string; client_name: string; count: number }[];
    clients_total: number;
  }[];
}

export interface HubWorklistPayload {
  tile: string;
  label: string;
  question: string;
  unit: "count" | "paise";
  column: string;
  opens_section: string;
  rows: HubWorklistRow[];
  clients_examined: number;
}

/** One statutory settlement on the handoff screen, exactly as
 *  domain/payroll/handoff.py serialises it. Every string here is composed on
 *  the SERVER — render them, do not rebuild them: they carry statutory
 *  reasoning (why a state's professional tax shows no due date, why a blocked EPFO month
 *  still offers its file) that a sentence written in the browser would lose. */
export type HandoffField = { label: string; value: string | null; note: string | null };
export type HandoffFigure = {
  label: string;
  /** money in integer paise; null when the figure is a count or is in rupees */
  amount_paise: number | null;
  /** whole rupees — the ECR and the ESIC return both carry rupees, because
   *  both portals work in rupees. Not converted to paise and back: that would
   *  put a unit change inside the number the CA is checking against the portal. */
  rupees: number | null;
  count: number | null;
  note: string | null;
};
export type HandoffArtefact = {
  available: boolean; filename: string | null;
  endpoint: string | null; why_not: string | null;
};
export type HandoffObligation = {
  scheme: "epf" | "esic" | "professional_tax" | "lwf";
  key: string;
  title: string;
  authority: string;
  portal: string;
  portal_host: string;
  wage_month: string;
  period_label: string;
  state: string | null;
  due_date: string | null;
  /** set only when there is NO due date, and says why there is none */
  due_note: string | null;
  statute: string | null;
  identity: HandoffField[];
  confirm: HandoffFigure[];
  artefact: HandoffArtefact;
  /** would be refused at the portal today — fix before uploading */
  blocking: string[];
  warnings: string[];
  record_back: string | null;
  /** The only thing to record is a payment: there is no return beside it. Absent from an older server. */
  payment_only?: boolean;
  /** where the acknowledgement is one of a fixed set — EPFO's return types,
   *  which the server decides from what has already been filed. The form
   *  defaults to the first, so a month that needs a Supplementary does not get
   *  recorded as a Regular. */
  record_options: string[];
  recorded: Record<string, unknown> | null;
  /** EPF only: what to write down of the PAYMENT, which is an act apart from the return, and the payment recorded (POST-A-267). Null for a
   *  scheme with one record; absent from an older server, which gets no payment form. */
  payment_record_back?: string | null;
  payment_recorded?: Remittance | null;
};
export type StatutoryHandoff = {
  run_id: string;
  client_id: string | null;
  month: string | null;
  obligations: HandoffObligation[];
  /** professional tax withheld from somebody with no state recorded — money
   *  taken from an employee that no authority will be paid */
  unattributed_pt_paise?: number;
  disclaimer?: string;
};

/** One entry that could have paid a remittance. `entry_total_paise` is what
 *  LEFT THE BANK, which is the figure a challan matches — a late challan
 *  carries interest under ESI Act s.39(5), which is an expense and not a
 *  reduction of the payable, so the liability debit is smaller. */
export type RemittanceCandidate = {
  journal_entry_id: string;
  entry_date: string;
  reference_no: string | null;
  narration: string | null;
  liability_debit_paise: number;
  entry_total_paise: number;
  days_apart: number;
  grade: "exact" | "near";
  /** composed on the server — render it, do not rebuild the sentence */
  reason: string;
};

export type Remittance = {
  id: string;
  scheme: "esic" | "professional_tax" | "epf" | "lwf";
  wage_month: string;
  state: string | null;
  contribution_period: string | null;
  challan_number: string | null;
  challan_date: string | null;
  amount_paise: number;
  status: "submitted" | "paid";
  submitted_on: string;
  paid_on: string | null;
  journal_entry_id: string | null;
  notes: string | null;
};

/** GET /api/compliance/tax-audit-due-dates — both §44AB dates for one FY.
 *  `basis` names the section and the premise, and is shown rather than
 *  paraphrased: a date on a compliance screen is only as good as what a CA can
 *  check it against. */
export interface TaxAuditDueDates {
  financial_year: string;
  report_due_date: string;
  return_due_date: string;
  /** The two dates where a transfer-pricing report (§92E) is required, in the server's own words. Absent from an older API build. */
  transfer_pricing_note?: string;
  basis: string;
}

/** GET /api/payroll/tds-projection — one employee's §192 withholding for a
 *  financial year, month by month, from the SAME `_compute_slip` the payroll
 *  run pays from.
 *
 *  It replaces `lib/services/payrollTdsEstimate.ts`, which carried its own
 *  slab ladder hard-coded to FY 2025-26 with no old regime, no declaration
 *  and no §192(3) (PAY-10). `gaps` says what a projection cannot see — a
 *  month's attendance, and a bonus nobody has decided yet. */
export interface PayrollTdsProjection {
  financial_year: string;
  employee_id: string;
  /** `opening` (POST-A-082): a month before the product ran this client's payroll. Its pay and tax are the opening
   *  position's, in total, so the month's own `gross_paise` and `tds_paise` are null (unknown), never a paid zero. */
  months: { month: string; actual: boolean; opening?: boolean; gross_paise: number | null; tds_paise: number | null;
    /** A month before the employee joined (POST-A-876): nothing is paid for it and nothing is projected, so both figures are null. */
    before_joining?: boolean }[];
  deducted_so_far_paise: number;
  months_paid: number;
  projected_monthly_paise: number;
  projected_monthly_gross_paise: number;
  estimated_annual_tds_paise: number;
  estimated_annual_gross_paise: number;
  /** What the employee had been paid and had withheld before the first month here, as the CA recorded it; null when none. */
  opening_position?: { first_month_here: string; months_paid: number; gross_paise: number; tds_paise: number } | null;
  /** What another employer reported for the year and the projected month took in (POST-A-084); null when nothing counts. */
  other_employer?: { form: string; employers: number; salary_paise: number; tds_paise: number; professional_tax_paise: number;
    tds_with_other_employer_paise: number | null; tds_on_own_salary_alone_paise: number | null; held_at_own_salary: boolean } | null;
  gaps: string[];
}

/** GET /api/income-tax/tax-audit/applicability — whether §44AB requires an
 *  audit, and on which limb.
 *
 *  THE NATURE OF THE ACTIVITY IS AN INPUT, NEVER INFERRED FROM THE AMOUNT.
 *  This screen used to read it off the turnover — above ₹1 crore "business",
 *  between ₹50 lakh and ₹1 crore "profession" — so a trader with ₹60 lakh was
 *  told an audit was mandatory when §44AB(a) does not reach them (IT-11).
 *
 *  `required` answers the clause tested and nothing else: `limbs_not_tested`
 *  names (c), (d) and (e), each of which compares DECLARED profit against a
 *  deemed figure that no turnover box carries. */
export interface TaxAuditApplicability {
  financial_year: string;
  required: boolean;
  clause: string;
  threshold_applied_paise: number;
  enhanced_limit_applied: boolean;
  basis: string;
  caveats: string[];
  limbs_not_tested: string[];
  form_type: string | null;
  /** What the report is called for the year: Form 3CA or 3CB with Form 3CD, or Form No. 26 (Part A or B) from FY 2026-27. */
  form_name?: string | null;
  report_due_date: string | null;
  return_due_date: string | null;
  /** Which of the two dates a recorded CBDT extension moved, from what and by which notification; null where neither moved. */
  due_dates_extension_note?: string | null;
}

/** GET /api/income-tax/form-3cd — the 44-clause statement of particulars
 *  annexed to a §44AB tax audit report.
 *
 *  Every DERIVED clause reuses an existing module — §32 block depreciation,
 *  §43B(h)/MSMED §16, brought-forward losses, TDS compliance, the GST
 *  registration split — this screen computes nothing itself. A clause this
 *  product cannot answer carries `derived: false` and a `note` saying why,
 *  or the CA's own recorded value where one has been saved via the PUT. */
export interface Form3cdClause {
  code: string;
  heading: string;
  derived: boolean;
  value: unknown;
  note: string;
  /** The books answer this clause in part and the CA's own answer is kept beside the figures (clause 35). */
  ca_completes?: boolean;
  /** What the CA recorded beside the figures, where the clause takes it; null when nothing is recorded. */
  ca_answer?: unknown;
  /** The items of Form No. 26 this clause's answer goes to, for a year under the 2025 Act; empty where that form does not ask
   *  it, null for a year still reported on Form 3CD. */
  form_26_items?: string[] | null;
}
/** One transfer of stock between two GST registrations of a client (POST-B-221). `invoice` is null while none answers for it. */
export interface TransferSupply {
  id: string; movement_date: string; item_name: string; quantity: string; unit: string | null; cost_paise: number;
  from_godown: string | null; to_godown: string | null; from_gstin: string; to_gstin: string; hsn_sac: string | null; gst_rate_bps: number | null;
  invoice: { id: string; invoice_no: string; status: string; taxable_amount_paise: number; value_basis: string | null } | null;
}
export interface TransferSupplies {
  rows: TransferSupply[]; owing: number; what_issuing_does: string; not_listed: string;
  /** The ways CGST Rule 28 gives of reaching the value: what each asks the CA to type, and what has to be true for it to be open. */
  bases: { code: string; label: string; asks: string | null; condition: string | null; citation: string }[];
}
export interface PrepareTransferInvoice {
  client_id: string; basis: string; confirmed: boolean; stated_paise: number | null; gst_rate_bps: number | null;
  income_account_id: string | null; invoice_date: string | null;
}

/** What is recorded for Form 3CD clause 40: the client's business, and the ledgers that are the cost of making its goods. */
/** A client's own record of the new-regime option, year by year, and what can be added to it (POST-B-130). */
export interface RegimeElectionRecord {
  recorded: {
    id: string; financial_year: string; action: string; words: string; form_10iea_filed_on: string | null; form_10iea_acknowledgement: string | null;
  }[];
  actions: { code: string; label: string }[];
  years: { financial_year: string; form_10iea: boolean }[];
}

/** What choosing a regime requires this year. The record comes with it when a client was named. */
export interface RegimeElectionAnswer extends Partial<RegimeElectionRecord> {
  financial_year: string;
  regime: "old" | "new";
  route: "form_10ie" | "form_10iea" | "in_the_return" | "in_the_return_by_due_date";
  headline: string;
  form_10iea_required: boolean;
  due_date: string | null;
  election_is_available: boolean;
  history_unknown: boolean;
  reasons: string[];
}

export interface Clause40Setup {
  concern: string | null;
  concerns: { code: string; label: string }[];
  /** The parts of the cost of goods made, and which kind of ledger each may be. */
  parts: { code: string; label: string; of_stock: boolean; of_cost: boolean }[];
  ledgers: { account_id: string; account_code: string | null; account_name: string; kind: "cost" | "stock"; part: string | null }[];
}
export interface Form3cdRegister {
  financial_year: string;
  client_id: string;
  derived_count: number;
  manual_count: number;
  clauses: Form3cdClause[];
  checklist_status?: "draft" | "review" | "finalised";
  /** For a year under the 2025 Act: which form the audit report is, in the server's words, and what that form asks that no clause
   *  here does. Null for a year reported on Form 3CD. */
  form_26?: { form: string; sentence: string; asked_only_here: { item: string; asks: string }[] } | null;
}

/** GET /api/income-tax/msme-43bh — what §43B(h) adds back this year, DERIVED
 *  from the purchase ledger rather than from a table the CA re-keys (PUR-15).
 *
 *  THE LIMIT IS FIFTEEN DAYS unless a written agreement says otherwise
 *  (MSMED §2(b)), and at most forty-five even then (the proviso to §15).
 *  Forty-five is the number every article quotes and it is the exception.
 *
 *  `allowed_on_payment_paise` is the other direction: an EARLIER year's bill
 *  that was disallowed then and was actually paid during this year comes back
 *  as a deduction now. */
export interface MSME43BHBill {
  bill_id: string;
  bill_no: string | null;
  vendor_name: string;
  bill_date: string | null;
  limit_days: number | null;
  limit_source: string;
  due_by: string | null;
  total_paise: number;
  deductible_paise: number;
  paid_in_time_paise: number;
  paid_late_paise: number;
  paid_late_in_fys: string[];
  unpaid_paise: number;
  disallowed_paise: number;
  reason: string;
  included: boolean;
}

/** One principal that missed MSMED §15, with §16's own clock on it.
 *  `interest_paise` is null where no Bank Rate could be said for its period —
 *  the working (which bills, from when, how many rests) survives the refusal. */
export interface MSMEDInterestAmount {
  bill_id: string;
  bill_no: string | null;
  vendor_name: string;
  principal_paise: number;
  /** The day AFTER the appointed day — §16 runs "from the date immediately
   *  following", so the day it fell due is not itself a day of delay. */
  from_date: string | null;
  to_date: string | null;
  /** Whole monthly rests that have FALLEN DUE. A part month is not charged. */
  months: number;
  part_days: number;
  annual_rate_bps: number | null;
  interest_paise: number | null;
  still_running: boolean;
  reason: string;
  /** The Bank Rate this amount was charged at, and whether the CA typed it
   *  ("recorded") or it came from the RBI's own notices ("rbi_notices"). */
  bank_rate_bps?: number | null;
  rate_source?: "recorded" | "rbi_notices" | null;
}

/** MSMED §16 — compound interest with monthly rests at THREE TIMES the RBI
 *  Bank Rate, which the buyer owes the SUPPLIER. A different number from
 *  §43B(h)'s add-back: that defers a deduction, §23 denies this one outright,
 *  so paying it never releases it and the two are independent.
 *
 *  `bank_rate_bps` is the rate the CA supplied, or null. With none, each
 *  monthly rest takes the rate in the RBI's own notices on its last day
 *  (`bank_rate_source` "rbi_notices"). A rest after the day those notices were
 *  last read waits for the rate since then, so a null `interest_paise` is a
 *  question naming what to look up, never a nil charge. */
export interface MSMEDInterest {
  financial_year: string;
  as_at: string | null;
  bank_rate_bps: number | null;
  bank_rate_source?: "recorded" | "rbi_notices" | null;
  /** The day the RBI's notices were last read, where the charge turns on the Bank Rate since then: the screen asks for it (POST-A-998). */
  bank_rate_asked_since?: string | null;
  charged_rate_bps: number | null;
  interest_paise: number | null;
  amounts: MSMEDInterestAmount[];
  gaps: string[];
  caveats: string[];
}

/** A bill brought over from the client's old system, and what its CA said an earlier return disallowed on it (POST-B-124). The amounts after
 *  `disallowed_paise` come only where something is stated. */
export interface CarriedOver43BHBill {
  bill_id: string;
  bill_no: string | null;
  bill_date: string;
  bill_financial_year: string;
  vendor_name: string;
  total_paise: number;
  /** null: nothing is stated. 0: none of it was disallowed. */
  disallowed_paise: number | null;
  allowed_before_paise?: number;
  allowed_this_year_paise?: number;
  left_paise?: number;
}

export interface MSME43BHWorking {
  carried_over_bills?: CarriedOver43BHBill[];
  financial_year: string;
  applicable: boolean;
  disallowed_paise: number;
  allowed_on_payment_paise: number;
  bills: MSME43BHBill[];
  /** One sentence per vendor whose MSMED classification is not recorded. */
  gaps: string[];
  caveats: string[];
  source: string;
  ca_review_required: true;
  /** MSMED §16, the debt to the supplier. Always present. */
  msmed_interest: MSMEDInterest;
}

/** One ESI return that is not on a month's deposit row: the half-year's (`half_year`) or a month's Form 8B (`form_8b`), with the server's
 *  sentence on it. */
export type EsiReturnDue = {
  kind: "half_year" | "form_8b";
  label: string; authority: string; statute: string; note: string; period_start: string; period_end: string; due_date: string;
};

/** GET /api/compliance/payroll-deposit-due-dates — what one payroll month owes.
 *  `gaps` names what is deliberately NOT dated (professional tax), because an
 *  absent row and a nil liability look the same on a calendar. */
export interface PayrollDepositDueDates {
  period: { year: number; month: number; quarter: string; financial_year_end: number };
  deposits: { label: string; authority: string; statute: string; due_date: string }[];
  returns: { label: string; quarter: string; authority: string; statute: string; due_date: string }[];
  esi_returns?: EsiReturnDue[];
  gaps: string[];
}

/** GET /api/compliance/payroll-deposit-due-dates/fy — all twelve wage months
 *  of one financial year, plus its four TDS return dates. One call, because the
 *  firm payroll report is a whole-year calendar. */
export interface PayrollDepositDueDates_FY {
  financial_year: string;
  months: { year: number; month: number; quarter: string;
            deposits: { label: string; authority: string; statute: string; due_date: string }[] }[];
  returns: { label: string; quarter: string; authority: string; statute: string; due_date: string }[];
  esi_returns?: EsiReturnDue[];
  gaps: string[];
}

/** GET /api/compliance/next-due — one kind of return or deposit, its earliest obligation not yet settled (POST-A-688). */
export type NextDueRow = {
  id: string | null;
  obligation_type: string;
  name: string;
  period_label: string | null;
  period_start: string | null;
  due_date: string;            // YYYY-MM-DD, as stored (a recorded extension already applied)
  days_left: number;           // negative when it is past
  overdue: boolean;
  status: string | null;
};
export type NextDue = {
  area: "gst" | "tds";
  state: "open" | "all_settled" | "none_on_the_calendar";
  rows: NextDueRow[];
  sentence: string | null;     // said when there is no row
  today: string;
};

/** GET /api/compliance/statutory-calendar — one row of the home page's calendar (POST-A-635). */
export type StatutoryCalendarRow = {
  name: string;
  due_date: string;            // YYYY-MM-DD, the date in force
  days_left: number;           // from India's today, never negative
  one_case: string | null;      // the case the date is for, where it depends on a fact about a client
};
/** Where a notice stands (migration 921's CHECK): the first two still want an answer. */
export type IncomeTaxNoticeStatus = "open" | "in_progress" | "responded" | "closed" | "appeal";
/** One income-tax notice as `GET /api/income-tax/notices` serves it. A field that is null was not recorded. */
export interface IncomeTaxNotice {
  id: string; client_id: string; label: string; section: string | null; assessment_year: string | null; received_on: string | null; issue_date: string | null;
  response_due_date: string | null; amount_demanded_paise: number | null; status: IncomeTaxNoticeStatus; reference_no: string | null; description: string | null;
  /** False for one the AI read and nobody has checked yet. */
  ca_approved: boolean;
  has_notice_document: boolean; has_response_document: boolean;
}
export interface IncomeTaxNoticeTyped {
  client_id: string; section: string; assessment_year: string; received_on: string; response_due_date: string | null; amount_demanded_paise: number | null;
  reference_no: string | null; notes: string | null; status: IncomeTaxNoticeStatus;
}
export type StatutoryCalendar = { today: string; rows: StatutoryCalendarRow[] };

/** GET /api/compliance/due-dates/calculate — the fields this app reads. The
 *  endpoint returns more (ITR, advance tax, and the gaps that go with them);
 *  those belong to the income-tax screens, not the GST filing tracker. */
export type GstDueDates = {
  period: string;              // "YYYY-MM"
  gstr1_due_date: string;      // CGST Act s.37 — 11th of the following month
  gstr3b_due_date: string;     // CGST Act s.39 — 20th of the following month
  gstr9_due_date: string;      // CGST Act s.44 — 31 December after the FY ends
};

/** One employee's §192 declaration, as the payroll API returns it.
 *  Every amount is integer paise. */
export type StatutoryRow = {
  employee_id: string;
  name: string | null;
  basic_paise: number;
  da_paise: number;
  gross_paise: number;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pf_employee_paise: number;
  pf_employer_paise: number;
  pf_employer_eps_paise: number;
  pf_employer_epf_paise: number;
  edli_paise: number;
  pf_admin_paise: number;
  /** null: nobody has said whether they are in the pension scheme, and the page's gaps ask it. */
  eps_eligible: boolean | null;
  /** PF is on ACTUAL wages above the ceiling by the employer's recorded
   *  election (payroll-22) — read off the run's slip, never re-decided. Always
   *  present from the server; optional here for the redeploy window. */
  pf_on_actual_wages?: boolean;
  /** How much of `pf_employee_paise` is the employee's own voluntary contribution (POST-A-806). */
  pf_voluntary_paise?: number;
  esi_employee_paise: number;
  esi_employer_paise: number;
  joining_date: string | null;
  /** null: it turns on whether the gratuity law reaches the employer, which is not recorded and is asked in the page's gaps. */
  gratuity_payable_paise: number | null;
  gratuity_eligible: boolean;
  /** The monthly wage the gratuity is worked on, at the rate of pay in force: not this month's basic and DA (POST-C-132). */
  gratuity_wages_paise?: number;
  gratuity_basis?: string;
  gratuity_years: number;
  /** Why no gratuity is payable — under five years, no joining date, no
   *  wages. A zero and "we do not know when they joined" must not look the
   *  same, which is exactly the bug this replaced. */
  gratuity_reasons: string[];
};

export type StatutorySummary = {
  month: string;
  financial_year: string | null;
  rows: StatutoryRow[];
  totals: Record<string, number>;
  gaps: string[];
};

export type ApplyStructureResult = {
  structure_id: string;
  structure_name?: string;
  effective_from?: string;
  preview: boolean;
  applied: number;
  employees: { employee_id: string; name?: string; monthly_gross_paise: number;
               [component: string]: string | number | undefined }[];
  /** Sentences the server composed — a two-decimal percentage that cannot
   *  express the structure's HRA exactly, or months already released and paid
   *  at the old figures, whose difference is arrears. */
  notes: string[];
};

// ── §37 amendments and the exception report (GST-13) ─────────────────────────
//
// CGST Act §37: a filed GSTR-1 can never be revised. A correction to it is
// declared in a LATER return's amendment tables — 9A for invoices, 9C for
// credit and debit notes, 10 for B2C-others — each naming the original
// document so GSTN knows which entry it supersedes.

/** The five money heads every GSTR-1 figure is reported under, in paise. */
export type GSTHeads = {
  taxable_paise: number; cgst_paise: number; sgst_paise: number;
  igst_paise: number; cess_paise: number;
};

export type GSTExceptionDoc = {
  doc_no?: string;
  kind?: string;
  section?: string;
  counterparty?: string;
  doc_date?: string;
  /** Which amendment table this correction is declared in — "9A", "9C", "10",
   *  or "current period" for something that was never declared at all and so
   *  has no filed entry to supersede. */
  declare_in?: string;
  filed?: GSTHeads;
  books?: GSTHeads;
  delta?: GSTHeads;
  filed_section?: string;
  books_section?: string;
  /** What else the return and the books declare differently about the document: "the place of supply", 27 as filed, 29 in the books. */
  changed?: { what: string; filed: string; books: string }[];
} & Partial<GSTHeads>;

export type GSTR1ExceptionReport = {
  /** "ok" | "not_filed" | "payload_missing" — the last means the return was
   *  marked filed before its payload was recorded, so nothing can be compared
   *  and the drift for that period cannot be detected at all. */
  status: string;
  period: string;
  message?: string;
  gstin?: string;
  filed_at?: string;
  arn?: string;
  clean?: boolean;
  finding_count?: number;
  /** GST-05 — set when the client holds several registrations: the books side
   *  of this comparison is built from ALL the client's documents, so a finding
   *  may belong to another registration's return. Null where the client holds
   *  one. */
  registration_caveat?: string | null;
  documents?: {
    /** In the books, never filed. Goes in the CURRENT period's ordinary
     *  table — there is no filed entry to amend. */
    missing_from_return: GSTExceptionDoc[];
    /** Filed, and no longer in the books. The most serious of the four. */
    missing_from_books: GSTExceptionDoc[];
    amount_changed: GSTExceptionDoc[];
    /** Now belongs to a different GSTR-1 table. Amending the value alone
     *  would leave it in the wrong one. */
    reclassified: GSTExceptionDoc[];
    /** The tax is as filed and something else declared about the document is not. Absent from a server older than this screen. */
    particulars_changed?: GSTExceptionDoc[];
  };
  b2cs?: { changed: GSTExceptionDoc[]; note?: string };
  /** Tables 14 and 15 (POST-B-094), by the other party, where the books no longer give what was filed. */
  operator_tables?: { table: string; party: string; filed_paise: number; books_paise: number }[];
  totals?: { filed: GSTHeads; books: GSTHeads; delta: GSTHeads };
  rule?: string;
  ca_review_required?: boolean;
};

export type GSTAmendmentWindow = {
  /** §37(3)/§16(4): 30 November following the FY, or the date GSTR-9 was
   *  furnished, whichever is EARLIER. */
  status?: "open" | "closing_soon" | "closed";
  closes_on?: string;
  rule?: string;
  days_left?: number;
};

export type GSTR1AmendmentsReport = {
  period: string;
  source_periods: string[];
  /** The GSTN amendment sections this period would carry, ready to merge. */
  sections?: Record<string, unknown>;
  /** NOT amendments: raised after the period was filed, so never declared —
   *  they belong in this period's ordinary tables. */
  carry_forward: Array<Record<string, unknown>>;
  /** NOT amendments either: a document cancelled after filing, one that now belongs in another table, or one whose change the portal does not
   *  let an amendment carry. Each says its own question, and nothing is added to the return for any of them. */
  needs_decision: Array<{ doc_no?: string; doc_date?: string; section?: string; question?: string } & Partial<GSTHeads>>;
  /** Periods whose correction window has already closed. Real drift that can
   *  no longer be declared — surfaced because a CA needs to know what is
   *  beyond repair. */
  expired: Array<{ period: string; window?: GSTAmendmentWindow;
                   counts?: Record<string, number> }>;
  closing_soon: Array<{ period: string; window?: GSTAmendmentWindow;
                        counts?: Record<string, number> }>;
  as_of?: string;
  counts: {
    amendments?: number; carry_forward?: number; needs_decision?: number;
    source_periods?: number; expired_periods?: number; closing_soon_periods?: number;
  };
  ca_review_required?: boolean;
};

// ── The ITC register and Table 11 advances (GST-13) ──────────────────────────

/** The four heads a reversal or reclaim is declared under. NO taxable value:
 *  Table 4 is about CREDIT, not about the supply it came from. */
export type ITCHeads = {
  igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number;
};

export type ITCRegisterRow = {
  id: string;
  kind: "reversal" | "reclaim";
  period: string;
  journal_entry_id: string;
  /** The ground: the five that can be reclaimed (Table 4(B)(2)), and the permanent ones with no document behind them (Table 4(B)(1)):
   *  Rules 38, 42 and 43 and section 17(5) on goods written off. */
  reason_code?: string;
  reverses_id?: string | null;
  purchase_bill_id?: string | null;
  notes?: string | null;
  created_at?: string;
} & Partial<ITCHeads>;

export type ITCRegisterPeriod = {
  period: string;
  /** -> GSTR-3B Table 4(B)(2) */
  reversals: ITCRegisterRow[];
  /** -> GSTR-3B Table 4(B)(1); absent from an older server. */
  permanent_reversals?: ITCRegisterRow[];
  permanent_reversal_totals?: Partial<ITCHeads>;
  /** -> GSTR-3B Table 4(D)(1) */
  reclaims: ITCRegisterRow[];
  reversal_totals: Partial<ITCHeads>;
  reclaim_totals: Partial<ITCHeads>;
  ca_review_required?: boolean;
};

export type ITCReversalInput = {
  client_id: string;
  journal_entry_id: string;
  period: string;
  reason_code: string;
  purchase_bill_id?: string;
  notes?: string;
} & Partial<ITCHeads>;

export type ITCReclaimInput = {
  client_id: string;
  journal_entry_id: string;
  period: string;
  /** The reversal this brings back. */
  reverses_id: string;
  notes?: string;
} & Partial<ITCHeads>;

export type GSTR1Advances = {
  period: string;
  unadjusted_advances: Array<{
    receipt_id: string; receipt_no?: string; receipt_date?: string;
    customer_name?: string; customer_gstin?: string | null;
    amount_paise: number; unadjusted_paise: number;
  }>;
  count: number;
  total_unadjusted_paise: number;
  /** Whether Table 11 is computed FOR THIS CLIENT — the client's own
   *  `gst_advance_tax_applicable`, not a constant. A CA reading an empty
   *  Table 11 needs to know whether it is empty because there were no
   *  advances or because tax on advances is not switched on. It was hardcoded
   *  false long after `table_11_sections` began declaring real 11A rows. */
  table_11_computed: boolean;
  why?: string;
  rule?: string;
  ca_review_required?: boolean;
};

// ── The employee drawer's shapes (PAY-11) ────────────────────────────────────
//
// Mirrors of the router's Pydantic models. Every amount is integer paise and
// every computation is the server's — these types exist so the forms send what
// the endpoints read, not so anything can be worked out here.

/** What only a human knows about a departure: why they left, what the contract
 *  says about notice, and what they still owe. Everything else — length of
 *  service, wages, the gratuity and leave formulae — comes off the master. */
export type SettlementInput = {
  client_id: string;
  leaving_date: string;
  on_death_or_disablement?: boolean | null;
  /** Only for an employee recorded as on fixed-term employment: the five years are waived where the employment ends by the expiry of
   *  the term (section 53(1), second proviso), and the server asks. Never sent for anybody else (POST-A-526). */
  fixed_term_contract_expired?: boolean;
  /** Only for a fixed-term employee who left before the term ended: the employer pays on one year of service, the Ministry's reading,
   *  where section 53(1)'s own words need five (POST-C-132). */
  fixed_term_one_year_though_left_early?: boolean;
  /** Decides §10(10AA) entirely. */
  /** Null: nobody has said, and the server asks where leave is paid out. */
  on_retirement?: boolean | null;
  is_government_employee: boolean;
  salary_to_last_day_paise?: number;
  leave_days_encashed?: number;
  leave_encashment_paise?: number;
  /** The bonus of the year named. Each fact left null is asked by the server where it moves the figure. */
  bonus_accounting_year?: string | null;
  bonus_rate_bps?: number | null;
  bonus_months_worked?: number | null;
  bonus_working_days?: number | null;
  /** Bonus is worked on ₹7,000 OR the minimum wage, whichever is HIGHER. */
  minimum_wage_monthly_paise?: number | null;
  notice_pay_recovered_paise?: number;
  /** Null: not said. The server asks where the staff-loan record shows a balance. */
  loans_outstanding_paise?: number | null;
  other_recoveries_paise?: number;
  /** §10(10) and §10(10AA) are LIFETIME limits across employers. Absent, the
   *  settlement is refused with the question. */
  gratuity_exemption_already_used_paise?: number | null;
  leave_exemption_already_used_paise?: number | null;
  gratuity_amount_actually_paid_paise?: number | null;
  average_last_ten_months_paise?: number | null;
  /** Compensation for the employment ending, retrenchment or voluntary-retirement money, a Keyman policy's sum (POST-B-166). */
  in_lieu?: InLieuPayment[];
};

/** One payment in lieu of salary, with the facts its exemption turns on. A fact nobody stated is null, which is not a no. */
export type InLieuPayment = {
  kind: string; amount_paise: number; label: string; approved_scheme: boolean | null; section_25f_paise: number; vrs_conditions_met: boolean | null;
};
/** The kinds each door offers (`domain/payroll/in_lieu.py`), with what each is and where the Act says it. */
export type InLieuKind = { key: string; label: string; hint: string; section: string };
export type InLieuKinds = { at_leaving: InLieuKind[]; after_leaving: InLieuKind[]; voluntary_retirement_limit: string; retrenchment_limit: string };

/** Money paid to somebody who has already left. `leaving_date` is asked only where no settlement of theirs is on record. */
export type AfterLeavingInput = { client_id: string; paid_on: string; leaving_date?: string | null; payments: InLieuPayment[] };
export type AfterLeavingResult = {
  financial_year?: string | null; paid_on?: string; leaving_date?: string; components: SettlementComponent[];
  gross_paise?: number; taxable_paise?: number; tds_paise?: number; net_paid_paise?: number; workings?: string[]; gaps?: string[]; problems?: string[];
};

/** Section 89 relief on gratuity, compensation or a commuted pension: Rule 21A(3) to (5), by averaging rates. */
export type InLieuReliefInput = {
  client_id: string; kind: string; receipt_fy: string; amount_in_income_paise: number; total_income_receipt_year_paise: number | null; use_new_regime: boolean | null;
  service_years: number | null; unexpired_years: number | null; voluntary_retirement_exemption_claimed: boolean | null; form_10e_acknowledgement: string | null;
  earlier: { fy: string; total_income_paise: number | null; use_new_regime: boolean | null }[];
};
export type InLieuReliefResult = {
  available?: boolean; relief_paise?: number; blocked_reason?: string; receipt_year_rate_percent?: string; average_rate_percent?: string;
  per_year: { fy: string; regime: string; income_with_its_part_paise: number; tax_paise: number; rate_percent: string }[]; gaps?: string[]; notes?: string[];
};

export type SettlementComponent = {
  label: string; gross_paise: number; exempt_paise: number;
  taxable_paise: number; statute: string;
  tax_head: string; exempt_section: string | null;
  /** `exempt_section` in the words of the Act of the leaving day. `exempt_section` is a stored key and always the 1961 Act's. */
  exempt_words?: string;
};

export type SettlementResult = {
  employee_id: string;
  employee_name?: string;
  leaving_date?: string;
  components: SettlementComponent[];
  deductions: { label: string; gross_paise: number; statute: string }[];
  totals: {
    gross_paise?: number; exempt_paise?: number;
    /** A recovery reduces what the employer PAYS and never reduces §17(1) —
     *  taking notice pay back does not un-earn the salary. */
    taxable_paise?: number; deductions_paise?: number;
    net_payable_paise?: number;
    gross_17_1_paise?: number; gross_17_3_paise?: number;
  };
  exempt_by_section?: Record<string, number>;
  gratuity_detail?: {
    eligible: boolean; completed_years: number; years_counted: number;
    payable_paise: number; exempt_paise: number;
    /** The monthly wage it was worked on: section 2(88)'s for a leaving date from 21-11-2025, basic and DA before (POST-C-132). */
    wages_paise?: number; basis?: string; payable_on_basic_and_da_paise?: number;
  };
  gaps: string[];
  problems: string[];
  /** How the exemption on retrenchment or voluntary-retirement money was worked. */
  workings?: string[];
};

/** A full-and-final settlement AS IT WAS RECORDED (POST-A-096): `GET /api/payroll/settlements/{id}`. Nothing in it is recomputed.
 *  `employee` is null when the employee's row could not be read under this client; `recorded_by` is null when nobody is named. */
export type RecordedSettlement = {
  settlement_id: string;
  employee_id: string;
  employee: { id: string; name: string | null; employee_code: string | null; status: string | null } | null;
  financial_year: string | null;
  leaving_date: string | null;
  /** Set where this is a payment made after they had left, and not the settlement itself. */
  later_payment_on?: string | null;
  gross_paise: number | null;
  exempt_paise: number | null;
  taxable_paise: number | null;
  deductions_paise: number | null;
  tds_paise: number | null;
  net_paid_paise: number | null;
  journal_entry_id: string | null;
  posted: boolean;
  recorded_at: string | null;
  recorded_by: string | null;
  components: { kind: "earning" | "deduction"; label: string; gross_paise: number; exempt_paise: number;
                tax_head: string; exempt_section: string; statute: string; head_words?: string; exempt_words?: string }[];
};

export type SalaryRevisionInput = {
  client_id: string;
  effective_from: string;
  basic_paise: number;
  hra_percent: number;
  da_percent: number;
  lta_paise: number;
  medical_paise: number;
  special_allowance_paise: number;
  other_allowances_paise: number;
  reason?: string;
};

export type SalaryRevisionRow = SalaryRevisionInput & {
  id: string; employee_id: string; created_at?: string;
};

export type EmployeeLoanInput = {
  client_id: string;
  principal_paise: number;
  monthly_instalment_paise: number;
  /** Rule 3(7)(i): below the SBI rate for the same kind of loan the shortfall
   *  is a PERQUISITE. Zero means interest-free — and an employer who records
   *  only the recovery has an unvalued perquisite in the Form 16. */
  interest_rate_bps: number;
  purpose?: string;
  started_on?: string | null;
};

export type EmployeeLoanRow = EmployeeLoanInput & {
  id: string; employee_id: string;
  outstanding_paise?: number; status?: string;
};

export type PerquisiteResult = {
  employee_id?: string;
  fy?: string;
  items?: { label: string; value_paise: number; rule: string; note?: string }[];
  total_paise?: number;
  /** Where the year's perquisites reach and which statement of them the employee is given, by the year's Act (POST-A-629). */
  statement_note?: string;
  /** What the rule needs and payroll cannot supply: the SBI rate for a low-interest loan (the gap lists SBI's own figures for
   *  the year), the actual running expenditure for a wholly private car. A gap, never a guessed number. */
  gaps?: string[];
  disclaimer?: string;
};

export type ArrearsReliefInput = {
  client_id: string;
  receipt_fy: string;
  /** null, like the regime, is not stated: the answer asks for it (POST-A-998). */
  total_income_receipt_year_paise: number | null;
  arrears: { fy: string; amount_paise: number;
             total_income_that_year_paise?: number | null;
             /** The regime of THAT year. Null: not stated, which the answer asks for. */
             use_new_regime: boolean | null }[];
  use_new_regime: boolean | null;
  /** The proviso to §89 read with Rule 21AA: no Form 10E, no relief. */
  form_10e_acknowledgement?: string | null;
};

export type ArrearsReliefResult = {
  employee_id?: string;
  receipt_fy?: string;
  relief_paise?: number;
  /** False with a reason rather than a zero: no Form 10E (the proviso to §89
   *  with Rule 21AA), or a year the statutory rate registry does not hold —
   *  §89 compares years AT THEIR OWN RATES, so a substituted year makes the
   *  whole relief a fiction that looks entirely reasonable. */
  available?: boolean;
  blocked_reason?: string | null;
  tax_with_arrears_paise?: number;
  tax_without_arrears_paise?: number;
  difference_a_paise?: number;
  difference_b_paise?: number;
  per_year?: Record<string, unknown>[];
  gaps?: string[];
  /** What the figure rests on, such as a year whose regime was not stated. Absent from an older server. */
  notes?: string[];
  disclaimer?: string;
};

/** One employee's row of 24Q Annexure II — the annual salary detail TRACES
 *  turns into Form 16 Part B (CBDT Notification 09/2019). Every figure is
 *  integer paise and every one of them is computed on the server: §16(iii)
 *  professional tax in particular is allowed only under the old regime
 *  (§115BAC(2)(i) permits clause (ia) and nothing else), which is why the
 *  allowable figure is a field of its own rather than something the screen
 *  works out. */
export type AnnexureIIRow = {
  employee_id: string;
  name: string;
  pan: string;
  months_paid: number;
  regime: "new" | "old";
  salary_17_1_paise: number;
  perquisites_17_2_paise: number;
  profits_in_lieu_17_3_paise: number;
  gross_salary_paise: number;
  exempt_under_10_paise: number;
  net_salary_paise: number;
  standard_deduction_16_ia_paise: number;
  professional_tax_16_iii_paise: number;
  allowable_professional_tax_paise: number;
  income_under_salaries_paise: number;
  chapter_vi_a_paise: number;
  tds_deducted_paise: number;
  /** What the employee furnished from another employer in the year (POST-A-084): reported, not paid or deducted here. Gross salary
   *  and TDS above stay this employer's own; the income under the head Salaries is worked on both. */
  other_employer_salary_paise?: number;
  other_employer_tds_paise?: number;
  /** What the employee reported of other income, and of tax others deducted or collected (POST-A-929). */
  reported_other_income_paise?: number;
  reported_other_tax_paise?: number;
};

export type AnnexureIIResponse = {
  client_id: string;
  financial_year: string;
  /** What the year's salary detail is called and what TRACES makes of it, by the year's Act (POST-A-629). */
  heading?: string;
  note?: string;
  rows: AnnexureIIRow[];
  /** Block filing. */
  problems: string[];
  /** Do NOT block — things only the employee holds (§17(2), the §10
   *  exemptions, Chapter VI-A). An annexure with no Chapter VI-A is correct
   *  for someone who declared none. */
  gaps: string[];
  totals: { employees?: number; gross_salary_paise?: number;
            income_under_salaries_paise?: number; tds_paise?: number;
            other_employer_salary_paise?: number; other_employer_tds_paise?: number;
            reported_other_income_paise?: number; reported_other_tax_paise?: number };
  ready: boolean;
  disclaimer?: string;
};

export type DeclarationItemRow = {
  id: string;
  section: string;
  label: string;
  amount_declared_paise: number;
  amount_verified_paise: number;
  status: "declared" | "verified" | "rejected";
  /** What the employee SAID they are producing — a policy number, a receipt
   *  number, often all there is for a proof handed over on paper. */
  proof_reference: string;
  /** What they actually PRODUCED (PAY-26, migration 410). Rule 26C's evidence
   *  half, which had nowhere to live, so a verifier set an amount against a
   *  memory of a document. The server parses and normalises every entry
   *  through `domain/attachments`: http/https only, because an employee's own
   *  upload is untrusted input; an uploaded document carries `document_id`
   *  and NO url, so a signed link cannot rot into a dead one. */
  proof_attachments: { name: string; url?: string; document_id?: string }[];
};

export type DeclarationRow = {
  id: string;
  employee_id: string;
  fy: string;
  /** The intimation to the EMPLOYER (CBDT Circular 04/2023) — withholding
   *  only. NOT the §115BAC(6) election, which is Form 10-IEA or the return. */
  regime: "new" | "old";
  status: "draft" | "submitted" | "verified";
  rent_paid_declared_paise: number;
  rent_paid_verified_paise: number;
  landlord_name: string;
  landlord_address: string;
  landlord_pan: string;
  rent_is_metro: boolean;
  lta_declared_paise: number;
  lta_verified_paise: number;
  home_loan_interest_declared_paise: number;
  home_loan_interest_verified_paise: number;
  lender_name: string;
  lender_pan: string;
  other_income_declared_paise: number;
  house_property_loss_declared_paise: number;
  /** Tax others have already deducted (never an employer's) or collected in the year (POST-A-929). */
  other_tds_declared_paise?: number;
  other_tcs_declared_paise?: number;
  proofs_verified: boolean;
  submitted_at: string | null;
  verified_at: string | null;
  items: DeclarationItemRow[];
  /** Reasons this claim cannot be allowed as it stands — a missing landlord
   *  PAN above the Rule 26C threshold, a section payroll cannot give effect
   *  to. Computed by the backend, which is where Rule 26C lives. */
  problems: string[];
  /** Things the CA must know that do NOT block — see the API docstring. */
  notices: string[];
};

/** A journal line as the editor reads and writes it. Integer paise only. */
export type JournalLineIO = {
  id?: string;
  account_id: string;
  debit_paise: number;
  credit_paise: number;
  narration?: string | null;
  /** Kept as it was saved: a correction replaces every line, so what is not sent back is lost. */
  cost_centre_id?: string | null;
  /** Whom a line on Trade Receivables or Trade Payables is for, and what it settles (migration 983). */
  customer_id?: string | null;
  vendor_id?: string | null;
  settles_invoice_id?: string | null;
  settles_bill_id?: string | null;
  /** Read only: the names of the two, on a line that has them. */
  party_name?: string | null;
  settles_no?: string | null;
};
/** A journal line as it is sent: what the route takes, without the id and the two names the answer carries. */
export type JournalLineSent = Body<"POST /api/accounting/journal">["lines"][number];

/** What the journal editor offers a line on Trade Receivables or Trade Payables. `parties` is null until one of the two kinds is asked for. */
export type JournalParties = {
  accounts: { customer: string | null; vendor: string | null };
  parties: { id: string; name: string; gstin?: string | null }[] | null;
};
export type JournalPartyDocuments = {
  documents: { id: string; number: string | null; date: string; outstanding_paise: number }[];
  in_foreign_currency: number;
  stopped_at: number | null;
};

/** INV-08 — the physical stock count. */
export type StockCountSessionRow = {
  id: string;
  client_id: string;
  count_date: string;
  reference_no: string;
  status: "open" | "posted" | "abandoned";
  notes: string | null;
  posted_at: string | null;
};

export type StockCountLine = {
  service_catalogue_id: string;
  item_name: string;
  unit: string | null;
  /** What the books said when the sheet was opened… */
  system_qty_units: string;
  /** …and what they say as at the count date NOW. The variance is measured
   *  against this one: the count is a fact about the count date, and stock
   *  moves between opening a sheet and keying it in. */
  current_qty_units: string;
  counted_qty_units: string | null;
  variance_qty_units: string | null;
  direction: "increase" | "decrease" | null;
  reason: string | null;
  reverse_itc: boolean | null;
  /** null: nobody has said where the units on no bill were bought (POST-A-998). */
  itc_reversal_is_interstate: boolean | null;
  asks_where_bought: boolean;
  /** What posting this line gives back, from the bills its oldest units came on (POST-B-223). */
  credit_to_give_back: { total_paise: number; said: string[] } | null;
  will_post: boolean;
  /** Why this line will not post. A blank count and an undecided s.17(5)(h)
   *  are the two, and both are per LINE — ninety-eight post and two are
   *  named. */
  gaps: string[];
  caveats: string[];
  notes: string;
};

export type StockCountSheet = {
  session: StockCountSessionRow;
  lines: StockCountLine[];
  counted_count: number;
  variance_count: number;
  postable_count: number;
  blocked_count: number;
  gaps: string[];
};

/** INV-04 — one item's units ON HAND, bucketed by how long they have been
 *  held. Migration 408. Everything here is the server's: the bands, the FIFO
 *  consumption, the value split and the four caveats. */
/** PAY-27 — one employee's movement between two payroll months. */
export type PayrollEmployeeVariance = {
  employee_id: string;
  name: string;
  /** `joined` | `left` | `changed` | `unchanged`. A leaver's name comes off
   *  the month that HAS them, so the one report that exists to name them
   *  never shows an unnamed row. */
  status: string;
  gross_paise: number;
  prior_gross_paise: number;
  gross_delta_paise: number;
  net_paise: number;
  prior_net_paise: number;
  net_delta_paise: number;
  /** EVERY component that moved, largest absolute first. No single cause is
   *  ever named — a payroll total moves for several reasons at once. */
  moved: { label: string; delta_paise: number }[];
  /** Days are not money and are reported apart. */
  days_moved: { label: string; delta: number }[];
  /** Gross moved with no component behind it: the figure is real and what
   *  explains it is not in the slip's own columns. */
  unexplained: boolean;
};

export type PayrollMonthOnMonth = {
  month: string;
  prior_month: string;
  /** False where the preceding month has no RELEASED run. The figures below
   *  are then this month's alone and the prior columns are nil — a draft is
   *  not a baseline, and an earlier month is not the preceding one. */
  comparable: boolean;
  gross_paise: number;
  prior_gross_paise: number;
  gross_delta_paise: number;
  net_paise: number;
  prior_net_paise: number;
  net_delta_paise: number;
  headcount: number;
  prior_headcount: number;
  employees: PayrollEmployeeVariance[];
  changed_count: number;
  notes: string[];
};

export type PayrollDepartmentCost = {
  month: string;
  rows: {
    department: string;
    headcount: number;
    gross_paise: number;
    employer_contribution_paise: number;
    cost_paise: number;
  }[];
  total_gross_paise: number;
  total_employer_contribution_paise: number;
  total_cost_paise: number;
  total_headcount: number;
  notes: string[];
};

export type PayrollBankAdvice = {
  month: string;
  /** The account number is MASKED here and whole in the FILE — a screen
   *  showing thirty account numbers in full is a shoulder-surfing surface for
   *  no gain. */
  rows: {
    employee_id: string; name: string; account_no_masked: string;
    ifsc: string; net_paise: number;
  }[];
  /** Held OUT of the file, each with what is missing. */
  excluded: {
    employee_id: string; name: string; reason: string; why: string;
    net_paise: number;
  }[];
  payable_count: number;
  excluded_count: number;
  total_paise: number;
  /** That this file moves no money, that the layout is generic, and — on an
   *  unreleased run — that a draft has paid nobody. Rendered, never
   *  re-worded here. */
  notes: string[];
};

export type ReorderLine = {
  service_catalogue_id: string;
  name: string;
  unit: string | null;
  group: string;
  /** NUMERIC(10,3) crosses the wire as a STRING and stays one. */
  on_hand_units: string;
  /** null is NOT zero — nobody has recorded a level. The server says so in
   *  `note`; do not render an absence as a number. */
  reorder_level_units: string | null;
  state: "below" | "at" | "above" | "not_set" | "unknown";
  shortfall_units: string;
  note: string | null;
};

export type ReorderGroup = {
  group: string;
  below_count: number;
  not_set_count: number;
  lines: ReorderLine[];
};

/** POST-B-217 — one component of a recipe as the server answers it: in the order written, named, with its stock unit, and the
 *  quantity as a decimal STRING ("0.25", never a float), in the component's own unit. Migration 812. */
export interface BillOfMaterialsComponent {
  line_no: number;
  component_item_id: string;
  component_item_name: string | null;
  component_item_unit: string | null;
  quantity: string;
  notes: string | null;
}

/** POST-B-217 — a recipe: what a finished good is made of. It values nothing and posts nothing. `components` is present on a
 *  single recipe and absent on the list, which carries `component_count` instead. Migration 812. */
export interface BillOfMaterials {
  id: string;
  client_id: string;
  name: string;
  finished_item_id: string;
  finished_item_name: string | null;
  finished_item_unit: string | null;
  output_quantity: string;
  notes: string | null;
  archived_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  component_count: number | null;
  components?: BillOfMaterialsComponent[];
}

/** A window of the client's recipes: the server says whether more exist beyond it (`core.list_window`). */
export interface BillsOfMaterialsWindow {
  recipes: BillOfMaterials[];
  has_more: boolean;
  limit: number;
  max_limit: number;
}

/** What a save sends. Each quantity is the number `parseQuantity` read from what was typed (three decimals at most). */
export interface BillOfMaterialsIn {
  client_id: string;
  finished_item_id: string;
  name: string;
  output_quantity: number;
  notes: string | null;
  components: { component_item_id: string; quantity: number; notes: string | null }[];
}

/** POST-B-217 — a production run as the server answers it (migration 813). Quantities are decimal STRINGS; values are paise and
 *  are null until the run is posted. `status` is draft, posting (it began and stopped: posting again finishes it) or posted. */
export interface ProductionRun {
  id: string;
  client_id: string;
  voucher_no: string;
  production_date: string;
  bill_of_materials_id: string | null;
  finished_item_id: string;
  finished_item_name: string | null;
  finished_item_unit: string | null;
  quantity_produced: string;
  status: "draft" | "posting" | "posted" | "reversing" | "reversed";
  reversal_reason?: string | null;
  reversal_journal_entry_id?: string | null;
  reversed_at?: string | null;
  components_value_paise: number | null;
  conversion_paise: number;
  output_value_paise: number | null;
  unit_cost_paise: number | null;
  journal_entry_id: string | null;
  posting_stopped: string | null;
  notes: string | null;
  created_at: string | null;
  posted_at: string | null;
  components?: { line_no: number; component_item_id: string; component_item_name: string | null;
                 component_item_unit: string | null; quantity: string; value_paise: number | null }[];
  costs?: { line_no: number; account_id: string; account_name: string | null; description: string; amount_paise: number }[];
  /** POST-B-217 (migration 814): by-products, scrap and joint products, at the value the CA stated and its basis. */
  outputs?: { line_no: number; output_item_id: string; kind: string; output_item_name: string | null; output_item_unit: string | null;
              quantity: string; value_paise: number; basis: string }[];
  other_outputs_value_paise?: number | null;
}

export interface ProductionRunsWindow { runs: ProductionRun[]; has_more: boolean; limit: number; max_limit: number }

/** What a save sends: quantities as `parseQuantity` read them, amounts in whole paise as `paiseFromRupeeInput` read them. */
export interface ProductionRunIn {
  client_id: string;
  production_date: string;
  finished_item_id: string;
  quantity_produced: number;
  bill_of_materials_id: string | null;
  notes: string | null;
  components: { component_item_id: string; quantity: number }[];
  costs: { account_id: string; description: string; amount_paise: number }[];
  outputs: { output_item_id: string; kind: string; quantity: number; value_paise: number; basis: string }[];
}

/** A recipe's components scaled to a run (the server's arithmetic, three decimals, half up). */
export interface ProductionRecipeLines {
  bill_of_materials_id: string;
  finished_item_id: string;
  quantity_produced: string;
  components: { component_item_id: string; component_item_name: string | null; component_item_unit: string | null;
                quantity: string; rounded: boolean; within_limit: boolean }[];
  rounded_note: string | null;
}

export type ReorderReport = {
  /** Worst first inside each group; the unrecorded group sorts last. */
  groups: ReorderGroup[];
  to_reorder: number;
  no_level_recorded: number;
  items_considered: number;
  note_when_no_level: string;
};

export type ExpiringEwayBill = {
  record_id: string;
  client_id: string;
  invoice_number: string;
  ewb_number: string | null;
  valid_upto: string | null;
  /** "recorded" (off the portal, authoritative) or "computed" (Rule 138(10)
   *  arithmetic on the distance). Shown, because the two are not the same
   *  claim. */
  source: "recorded" | "computed" | null;
  days_left: number | null;
  state: "expired" | "expires_today" | "expiring" | "unknown";
  /** Why the expiry could not be worked out at all. Such a bill is LISTED,
   *  never dropped — a silent omission reads as a clean answer. */
  gap: string | null;
};

/** GST-20 — an in-scope invoice with no live IRN. `domain/gst/irn_worklist.py`
 *  decides every field and sentence; this carries shapes only. */
/** `GET /api/accounting/report-basis` (POST-B-187): `is_chosen` is false while the client has none of its own and opens on accrual. */
export type ReportBasisDefault = { client_id: string; default_basis: "accrual" | "cash"; is_chosen: boolean; cash_notes: string[] };

/** One entry of the Day Book (POST-A-091): a POSTED entry with its debit and credit totals already summed by the
 *  database. `source_type` and `source_id` are always present and null where the entry carries none. */
export type DayBookEntry = {
  entry_id: string;
  entry_date: string;
  reference_no: string | null;
  /** The running number it took when posted, or null for an entry that takes none (POST-B-178). */
  voucher_no?: string | null;
  narration: string | null;
  entry_type: string | null;
  source_type: string | null;
  source_id: string | null;
  debit_paise: number;
  credit_paise: number;
};

/** One page of the Day Book and what the WHOLE period holds. `has_more` and `max_limit` are the list-window
 *  fields (apps/api/core/list_window.py); `sources` counts the entries by the document they came from over the
 *  whole period, so a filter's options are not just whatever the loaded page holds. */
export type DayBookPage = {
  start_date: string | null;
  end_date: string | null;
  entries: DayBookEntry[];
  total_entries: number;
  total_debit_paise: number;
  total_credit_paise: number;
  sources: { source_type: string | null; entries: number }[];
  /** The one kind of document the page was read for, or null for every kind (migration 821). */
  source?: string | null;
  newest_first: boolean;
  limit: number;
  offset: number;
  returned: number;
  has_more: boolean;
  max_limit: number;
};

/** A draft sales invoice that already has a live Sales entry in the ledger (POST-A-092), and what the server says stands in the way of
 *  finishing it. `blockers` is null when the server did not ask (past its limit), an empty list when nothing is in the way: the two are
 *  different statements and a screen must not read one as the other. */
export type PostedDraftRow = {
  invoice_id: string;
  client_id: string;
  invoice_no: string;
  invoice_date: string;
  total_paise: number;
  entry_id: string;
  entry_reference_no: string | null;
  entry_date: string | null;
  blockers: { code: string; message: string }[] | null;
};

export type PostedDrafts = {
  drafts: PostedDraftRow[];
  count: number;
  checked: number;
  not_checked: number;
};

/** An issued sales invoice with no ledger entry linked (the other direction), as the maintenance list serves the stored row. */
export type UnpostedInvoiceRow = {
  id: string;
  client_id: string;
  invoice_no: string;
  invoice_date: string;
  total_paise: number;
};

export type UnpostedInvoices = { unposted: UnpostedInvoiceRow[]; count: number };

/** A live document whose stock effect was not all recorded (POST-A-092), as the database function counts it. `owed_lines` are the goods
 *  lines the stock step meant to move, `moved_lines` the stock rows it wrote, `unjournalled_rows` the rows with a value and no journal. */
export type UnrecordedStockDocument = {
  kind: "sales_invoice" | "purchase_bill" | "credit_note" | "debit_note";
  document_id: string;
  reference: string | null;
  document_date: string | null;
  owed_lines: number;
  moved_lines: number;
  unjournalled_rows: number;
  /** Set by the server for a purchase bill that "Complete the stock" cannot finish (migration 780): which of the two kinds, and the sentence that says
   *  what to do by hand. Absent for every other document, which the retry can finish. */
  hand_fix?: "landed_charges" | "oversold_trueup" | null;
  hand_fix_says?: string | null;
};

export type UnrecordedStock = { total: number; documents: UnrecordedStockDocument[] };

/** A document the CA marked as settled by hand (POST-A-092, migration 620), as the server lists it. The reason is what the CA typed; `settled_by_name` and
 *  `settled_at` say who and when. The mark moves no stock: it only stops the list offering to. */
export type StockSettlement = {
  id: string;
  document_kind: UnrecordedStockDocument["kind"];
  document_id: string;
  reference: string | null;
  document_date: string | null;
  reason: string;
  settled_by_name: string | null;
  settled_at: string;
};

/** What a retry answered. `recorded` is true, false, or null when the document carries no goods line; `message` is the server's sentence. */
export type StockRetryAnswer = { recorded: boolean | null; message: string; stock_effect: Record<string, unknown> | null };

export type IrnWorklistWindow = {
  /** Six states and none stands in for another: an invoice of a client below
   *  the IRP's turnover floor OWES an IRN and has NO clock, and "not_known" has
   *  none because a fact is not recorded. */
  status: "within_window" | "last_day" | "past_window" | "no_reporting_limit" | "not_in_force" | "not_known";
  days: number;
  deadline: string | null;
  days_left: number | null;
  /** null is a THIRD state (the turnover, or whether an IRN is owed at all, is not
   *  known), never "does not apply"; no deadline is shown then. */
  applies: boolean | null;
};

export type IrnWorklistRow = {
  /** Null on a self-invoice's row, which names `rcm_document_id` instead (POST-A-711). */
  invoice_id: string | null;
  /** From 1 January 2027 a self-invoice under s.31(3)(f) owes an IRN too: such a row carries these and its supplier. */
  rcm_document_id?: string | null;
  /** The credit or debit note a row is about, and the invoice it was raised against (POST-A-067). */
  note_id?: string | null;
  against_invoice_no?: string | null;
  /** The server's sentence where the document itself is in question: a note with no GST against an invoice that charged it. */
  note?: string | null;
  document_kind?: "self_invoice" | "credit_note" | "debit_note";
  irp_supply_type?: "RCMDOM" | "RCMIMP";
  supplier_name?: string | null;
  client_id: string;
  client_name: string;
  invoice_no: string;
  invoice_date: string;
  customer_name: string | null;
  total_paise: number;
  treatment: string | null;
  irn_state: "none" | "record_prepared_not_generated" | "irn_cancelled";
  why_in_scope: string;
  turnover_unknown: boolean;
  /** null: whether an IRN is owed is not known, and `why_in_scope` says what to record. */
  owes_an_irn: true | null;
  window: IrnWorklistWindow;
};

/** One IRN record prepared for a client (`einvoice_records`). `sales_invoice_id` is
 *  null for a record that names no invoice this product holds: the server allows
 *  one (an invoice raised elsewhere), and the screen has to be able to say so. */
export type EInvoiceRecord = {
  id: string;
  client_id: string;
  invoice_number: string;
  invoice_date: string;
  sales_invoice_id?: string | null;
  /** The self-invoice this record is for, and the INV-01 supply type it is prepared under (POST-A-711, migration 844). */
  rcm_document_id?: string | null;
  irp_supply_type?: "RCMDOM" | "RCMIMP" | null;
  /** The credit or debit note to a customer this record is for (migration 860). */
  sales_credit_note_id?: string | null;
  sales_debit_note_id?: string | null;
  cancellation_reason?: string | null;
  irn: string | null;
  ack_number: string | null;
  status: string;
  gst_treatment?: string | null;
  lut_number?: string | null;
  created_at: string;
};

/** The server's window over a client's IRN records (apps/api/core/list_window.py). A bare array is what a server that
 *  predates the window answered; `readWindow` reads either. */
export type EInvoiceRecordWindow = {
  records: EInvoiceRecord[];
  returned?: number;
  has_more: boolean;
  limit: number;
  max_limit: number;
  /** Set when one document was asked about and its IRN was cancelled: why no other is prepared, and what to do (POST-A-932). */
  number_is_spent?: string | null;
  /** What the portal asks of a cancellation, said before one is recorded. */
  before_you_cancel?: string | null;
};

/** One IRN of an imported file, and what the server made of it (POST-B-117). `state` "ready" is the only one that will be recorded. */
export type ImportedIrnRow = {
  irn: string;
  ack_number: string;
  ack_date: string;
  qr_data: string | null;
  where: string;
  state: string;
  sentence: string;
  note: string | null;
  document: { kind: "invoice" | "credit_note" | "debit_note"; number: string; date: string; total_paise: number } | null;
  recorded?: string | null;
};
export type IrnImportPreview = {
  rows: ImportedIrnRow[];
  ready: number;
  /** For a CSV or Excel file: its headings, and which column each fact was read from (null where it was not found). */
  headings: string[];
  columns: { ack_number: number | null; ack_date: number | null } | null;
};

/** One document asked for in the e-invoice portal's upload file (POST-B-115). */
export type IrpUploadDocument = { kind: "invoice" | "credit_note" | "debit_note" | "self_invoice"; id: string };
/** What the server made: every document asked for, ready or left out with the server's reasons, and the files as they are to be saved. */
export type IrpUploadFiles = {
  documents: (IrpUploadDocument & { number: string | null; date: string | null; party: string | null; ready: boolean; problems: string[] })[];
  ready: number;
  left_out: number;
  files: { name: string; gstin: string; documents: number; content: string }[];
  not_proven: string;
};

export type IrnWorklist = {
  as_of?: string;
  scope: "client" | "firm";
  listed_since?: string;
  invoices: IrnWorklistRow[];
  counts: Record<string, number>;
  truncated?: boolean;
  /** Said once for the whole list: the [S]-grading of the window, which
   *  turnover it is judged on, what is not covered, the exempted classes. */
  caveats: string[];
  /** Firm-wide: clients with no recorded turnover, NAMED rather than assessed. */
  clients_not_assessed: { client_id: string; client_name: string; reason: string }[];
  clients_below_threshold?: number;
  client_status?: string | null;
  verified?: boolean;
};

export type ExpiringEwayBills = {
  as_of: string;
  horizon_days: number;
  bills: ExpiringEwayBill[];
  expired: number;
  expires_today: number;
  expiring: number;
  undeterminable: number;
  /** That the portal remains authoritative, and that the action is to EXTEND
   *  rather than to file. Rendered, never re-worded here. */
  caveats: string[];
};

export type StockAgeingItem = {
  service_catalogue_id: string;
  name: string;
  unit: string;
  /** NUMERIC(10,3) crosses the wire as a STRING and stays one — a quantity
   *  turned into a float is how a register stops footing. */
  qty_units: string;
  /** The carrying amount, which ties to the Inventory control account. */
  value_paise: number;
  band_qty: Record<string, string>;
  band_value_paise: Record<string, number>;
  oldest_holding_date: string | null;
  /** Position at or below nil: there is nothing to age, and the bands are
   *  empty for a REASON rather than because the stock is new. */
  nothing_on_hand: boolean;
};

export type StockAgeing = {
  as_of: string;
  /** Youngest to oldest. Rendered in THIS order — the server's — because the
   *  keys do not sort into it alphabetically. */
  bands: string[];
  band_labels: Record<string, string>;
  items: StockAgeingItem[];
  total_qty_by_band: Record<string, string>;
  total_value_by_band: Record<string, number>;
  total_value_paise: number;
  total_items: number;
  /** The bands are a convention, ageing is FIFO whatever the cost formula is,
   *  the value is pro-rated, and no provision is computed. Rendered, never
   *  re-worded here. */
  notes: string[];
};

export type StockCountPostResult = {
  session_id: string;
  reference_no: string;
  count_date: string;
  posted: { item: string; quantity: string; direction: string }[];
  posted_count: number;
  failed: { item: string; why: string }[];
  failed_count: number;
  not_posted_count: number;
};

/** A cheque a bank line could be the return of (POST-B-234). */
export interface ReturnedChequeCandidate {
  kind: "receipt" | "payment" | "bank_line"; id: string; no: string | null; date: string; party: string | null; reference_no: string | null;
}
export interface ReturnedChequeCandidates {
  transaction_id: string; amount_paise: number; returned_on: string; window_days: number; direction: "received" | "issued";
  cheques: ReturnedChequeCandidate[];
}
/** What recording a returned cheque answers; `charge_note` says why the bank's charge was not booked, where it was asked for and was not. */
export interface ChequeReturnedAnswer { cheque_returned_on: string; reversal_journal_id: string | null; charge_note?: string | null }
/** One transaction on a foreign-currency account, and the entry it is (POST-A-617). Amounts in the currency's minor unit; rupees in paise. */
export interface ForeignBankEntryBody {
  entry_date: string; direction: "in" | "out"; amount_minor: number; exchange_rate: string | null; counter_account_id: string;
  rupees_paise: number | null; narration: string | null;
}
export interface ForeignBankEntry {
  currency: string; minor_unit: number; amount_minor: number; rate: string; base_paise: number; rupees_paise: number | null;
  difference_paise: number; entry_date: string; notes: string[]; journal_entry_id?: string;
  lines: { account_id: string; account_name: string | null; debit_paise: number; credit_paise: number }[];
}
/** One part of a split bank line. The GST is the part's own and is inside its amount (POST-B-230). */
export interface BankSplitPart {
  account_id: string; amount_paise: number; narration?: string | null; gst_rate_bps?: number | null; gst_is_interstate?: boolean;
  gst_credit_blocked_clause?: string | null; gst_place_of_supply?: string | null; gst_recipient_class?: string | null;
  cost_centre_id?: string | null;
}

/** One entry of GET /api/banking/account-types. */
export type WorthALookException = {
  code: string;
  severity: "high" | "medium" | "low";
  message: string;
  /** The rules' own judgement that this WOULD stop a posting if anything did.
   *  Nothing acts on it — domain/banking/exceptions.py is the authority on why
   *  the default is advisory. Shown, never enforced. */
  blocking: boolean;
  detail: Record<string, unknown>;
};

export type WorthALookRow = {
  transaction_id: string;
  transaction_date: string;
  description: string | null;
  payee_name: string | null;
  debit_paise: number;
  credit_paise: number;
  matched_document_no: string | null;
  exceptions: WorthALookException[];
};

export type WorthALook = {
  from_date: string;
  to_date: string;
  bank_account_id: string | null;
  reviewed_count: number;
  flagged: WorthALookRow[];
  /** What could NOT be asked, and why. A rule that did not run looks exactly
   *  like one that passed, so these are rendered rather than swallowed. */
  gaps: { code: string; message: string }[];
  policy: Record<string, number>;
};

export type BankAccountTypeInfo = {
  value: string;
  ledger_account_type: string;
  ledger_account_subtype: string;
  owed_to_the_bank: boolean;
  balance_label: string;
};

/** GET /api/currencies/policy. `gates` is the half that matters: `active`
 *  alone could not say WHICH of three switches was down, which is why the
 *  feature was unusable (ACC-19). */
/** One row of public.fx_rates. `rate` is a STRING: NUMERIC(18,8) is exact and
 *  a JS number is not — read it, show it, never arithmetic on it here. */
export type FxRate = {
  id?: string;
  base: string;
  quote: string;
  rate_date: string;
  rate_type: string;
  rate: string;
  source: string;
  created_at?: string;
};

export type FxRateList = {
  base: string; quote: string; rate_type: string; rates: FxRate[];
};

export type CurrencyPolicy = {
  active: boolean;
  functional_currency: string;
  gates: {
    platform: { on: boolean; settable: boolean; why?: string };
    firm: { on: boolean; settable: boolean };
    client: { on: boolean; settable: boolean };
    functional_currency_supported: boolean;
    functional_currency: string;
  };
};

/**
 * GET /api/accounting/journal/{id}. Beyond the row itself this carries the two
 * fields the editor is built around:
 *   `editable`    — may this be changed at all right now
 *   `lock_reason` — null when open; otherwise the sentence to show the CA
 *                   ("Financial year 2025-26 is locked…", "GSTR-3B covering
 *                   this date was filed on 18 Jul 2026…")
 * A reason beats a boolean because "locked year" and "return filed" call for
 * different actions — unlock, versus reverse and amend in the next return.
 */
export type JournalEntryDetail = {
  id: string;
  client_id: string;
  entry_date: string;
  reference_no: string | null;
  voucher_no?: string | null;
  narration: string;
  entry_type: string;
  is_posted: boolean;
  is_reversed: boolean;
  source_type: string | null;
  created_at?: string;
  lines: JournalLineIO[];
  total_debit_paise: number;
  total_credit_paise: number;
  status: "posted" | "draft";
  editable: boolean;
  lock_reason: string | null;
  /** Supporting documents (migration 138). A name and EITHER a pasted
   *  http(s) link OR the id of a document in the firm's store — never both:
   *  the store's own URLs are signed and expire in an hour, so an uploaded
   *  document is referenced by id and a fresh link minted when someone opens
   *  it. `domain/attachments` is the rule and REFUSES anything else, including
   *  a `javascript:` or `data:` link, which is stored XSS delivered as a
   *  "receipt". */
  attachments?: JournalAttachment[];
};

export type JournalAttachment = KeptDocument;

/** PATCH body. Every field optional; `lines` replaces the whole set. */
export type JournalEntryUpdate = {
  entry_date?: string;
  reference_no?: string | null;
  narration?: string;
  entry_type?: string;
  lines?: JournalLineIO[];
  /** ACC-25. Omit to leave the documents alone; an EMPTY array removes them.
   *  Accepted on a DRAFT only — a posted entry's header is immutable outside
   *  `edit_posted_journal`, and the server refuses it with a sentence. */
  attachments?: KeptDocument[];
};

// Phase 4.5.1 — a client_portal_users row (F22 fix: invite_token is single-use,
// never re-sent to the frontend once accepted — the field is present here only
// because inviteContact()'s response carries it once, to build the invite link).
export type PortalContact = {
  id: string; client_id: string; email: string; name: string | null;
  status: "invited" | "active" | "deactivated";
  auth_user_id?: string | null; invite_token?: string | null;
  invited_at?: string | null; activated_at?: string | null; deactivated_at?: string | null;
};

// Row shape of GET /api/reports/transactions. Mirrored (not imported) from
// lib/data/transactions.ts so this module stays free of app-layer imports;
// that file re-exports it as `Transaction` for its callers.
export type ReportTransaction = {
  id: string; client_id: string; transaction_type: string; transaction_date: string;
  reference_no?: string; party_name: string;
  taxable_amount_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number;
  tds_paise: number; tds_section?: string | null;
  total_paise: number; paid_paise: number; outstanding_paise: number;
  is_interstate: boolean; place_of_supply?: string | null; status: string;
};

// Answer of GET /api/reports/party-totals: the P&L Statement of /reports, summed by the server (POST-A-469).
// `party_name` is null when the document names no party the firm holds a name for; a screen says so in words.
export type ReportPartyLine = { party_id: string | null; party_name: string | null; total_paise: number; documents: number };
export type ReportPartyTotals = {
  revenue: ReportPartyLine[]; expenses: ReportPartyLine[];
  revenue_total_paise: number; expense_total_paise: number; net_paise: number;
  sales_documents: number; purchase_documents: number;
  // How much of each side is CGST section 34 notes, signed (a credit note takes from revenue, a debit note adds), and how
  // many notes were counted (POST-A-502, migration 766). ABSENT in an answer from before that migration, which is
  // "not read" and is never drawn as nil: the screen says nothing about notes then.
  revenue_notes_paise?: number; expense_notes_paise?: number; note_documents?: number;
};

// ── The Schedule III ageing schedules ────────────────────────────────────────
// MCA Notification G.S.R. 207(E) of 24 March 2021, Division I. Every amount is
// integer paise. The two tables have DIFFERENT columns — receivables age in five
// prescribed buckets from six months, payables in four from one year — so a
// renderer must read `buckets` rather than assume one shape.

export type AgeingBucket = { key: string; label: string; prescribed: boolean };

export type AgeingRow = {
  key: string; label: string;
  amounts: Record<string, number>;
  total_paise: number;
};

export type AgeingTable = {
  title: string;
  buckets: AgeingBucket[];
  rows: AgeingRow[];
  column_totals: Record<string, number>;
  total_paise: number;
  /** Disclosed SEPARATELY, never aged — both notes end "Unbilled dues shall be
   *  disclosed separately", and an unbilled due has no due date to age from.
   *
   *  null until somebody has reviewed the chart of accounts (see
   *  `unbilled_reviewed_on`). Not zero: a zero asserts the client has no
   *  unbilled dues, and until a human looks the truth is that nobody knows. */
  unbilled_dues_paise: number | null;
  /** The marked accounts behind that figure, largest first. Empty while the
   *  figure is null. A balance can be negative — an accrual account on the
   *  wrong side is shown at its real figure and flagged, not hidden. */
  unbilled_accounts: {
    account_id: string; account_code: string; account_name: string;
    balance_paise: number;
  }[];
  /** Division II only: doubtful receivables whose kind nobody has said. In no row. */
  unsaid_paise?: number;
};

export type AgeingPayablesTable = AgeingTable & {
  /** Balances owed to vendors nobody has classified under the MSMED Act. NOT
   *  included in any row: IT Act s.43B(h) makes micro/small a taxable-income
   *  question, so a guess would change the client's tax, not just the layout. */
  unclassified_paise: number;
  unclassified_vendors: { vendor_id: string | null; vendor_name: string; outstanding_paise: number }[];
};

/** One line of a final-accounts layout (POST-B-173): a Schedule III line's total, relabelled. Paise, the server's. */
export type FinalAccountsLine = { line: string; label: string; paise: number };
/** An expense account a firm's layout moved below the net profit, read from its name. */
export type FinalAccountsTaken = { account_id: string; name: string; kind: "interest_on_capital" | "remuneration"; line: string; paise: number };
/** An owner's or a partner's account: its opening, the year's credits and debits, and its closing. */
export type FinalAccountsOwner = {
  account_id: string; name: string; kind: "capital" | "current" | "drawings" | "other";
  opening_paise: number; credits_paise: number; debits_paise: number; closing_paise: number;
};
/** The final accounts of a partnership firm, an LLP or a proprietorship, as `domain/reporting/non_corporate.py` lays them out. */
export type FinalAccounts = {
  client_id: string; financial_year: string; from: string; to: string; entity_type: string;
  kind: "partnership" | "llp" | "proprietorship"; title: string;
  trading: { credit: FinalAccountsLine[]; debit: FinalAccountsLine[]; gross_profit_paise: number };
  profit_and_loss: {
    gross_profit_paise: number; credit: FinalAccountsLine[]; debit: FinalAccountsLine[];
    net_profit_before_tax_paise: number; tax: FinalAccountsLine[]; net_profit_paise: number;
  };
  appropriation: null | {
    net_profit_paise: number; interest_on_capital: FinalAccountsTaken[]; remuneration: FinalAccountsTaken[];
    interest_on_capital_paise: number; remuneration_paise: number; balance_paise: number;
  };
  owner_accounts: FinalAccountsOwner[];
  profit_for_the_year_paise: number;
  surplus_brought_forward_paise: number;
  notes: string[];
  warnings: string[];
};
/** A workflow run as it is opened: what each step did, and what failed. */
export type WorkflowRun = {
  id: string; status: string; started_at: string | null; completed_at: string | null; error_message?: string | null;
  action_logs: { id: string; step_name: string | null; action_type: string; status: string; error_message: string | null; created_at: string }[];
  failures: { id: string; step_name: string | null; error_message: string; resolved: boolean; created_at: string }[];
};
/** A label on a task. */
export type TaskTag = { id: string; tag: string };
/** One thing that happened to a task, as its timeline holds it. */
export type TaskEvent = { id: string; event_type: string; actor_name: string | null; old_value: Record<string, unknown> | null; new_value: Record<string, unknown> | null; created_at: string };
/** One checklist item of a task, as the server replays it from the task's timeline (POST-A-199). */
export type TaskChecklistItem = {
  item_id: string; title: string; done: boolean;
  added_by: string | null; added_at: string | null; ticked_by: string | null; ticked_at: string | null;
};
export type TaskChecklist = { items: TaskChecklistItem[]; done: number; total: number;
  /** Set when ticking the last stage of a task that works an obligation (POST-A-206): whether it was sent for review, in words. */
  obligation?: { moved: boolean; note: string } };
/** One comment on a task: its words, who wrote it and the members it mentions (internal ids). */
export type TaskComment = { id: string; body: string; mentions: string[]; author_id: string | null; author_name: string | null; created_at: string | null };
/** One engagement's budget and what of it is used, as the server works it out (POST-B-325). Shares are basis points. */
export type EngagementBudget = {
  engagement_id: string; client_id: string | null; service_type: string | null; status: string | null;
  budget_minutes: number | null; budget_fee_paise: number | null; budget_alert_percent: number | null;
  entries: number; used_minutes: number; used_fee_paise: number; unpriced_entries: number; unreadable_minutes_entries: number;
  hours_used_bps: number | null; fee_used_bps: number | null; alert_reached: boolean; over_budget: boolean; sentence: string;
};
/** One member's appraisal for a year (POST-A-589): the Partner's rating and notes and the increment decided. */
/** One filing made after its due date, and what the delay cost by law. A figure that cannot be told is null, with `why`. */
export type LateFiling = {
  id: string; client_id: string; client_name: string; obligation_type: string; what: string; due_date: string; filed_date: string; days_late: number;
  members: string[];
  cost: { fee_paise: number | null; interest_paise: number | null; total_paise: number | null; basis: string | null; why: string | null };
};
export type LateFilings = {
  financial_year: string; filings: LateFiling[];
  by_member: Record<string, { late: number; with_a_figure: number; fee_paise: number; interest_paise: number; total_paise: number }>;
};
/** A client a member had until a day that has gone (POST-B-043). */
/** Who still has a client after it was taken from somebody or shortened: whoever they gave it to while leading a team, and the member themselves where a team gives it (POST-B-043). */
export type StillHaveIt = { still_have_it?: string[]; still_through_a_team?: boolean };
export type EndedAssignment = { client_id: string; ends_on: string; access: "full" | "read_only" };
export type TeamAppraisal = {
  id: string; member_id: string; financial_year: string; rating: number; notes: string | null;
  increment_monthly_paise: number | null; increment_effective_from: string | null; decided_by: string | null;
  decided_at: string | null; updated_at: string | null;
  /** Whether the increment is already the salary in the firm's own payroll. */
  in_payroll?: boolean;
};

/** What carrying an increment into the payroll would do, or in `why_not` why it cannot be done yet (POST-A-589). */
export interface IncrementPlan {
  why_not: string | null;
  in_payroll: boolean;
  increment_paise: number;
  effective_from: string | null;
  employee: { id: string; name: string } | null;
  before: { head: string; paise: number }[];
  after: { head: string; paise: number }[];
  before_total_paise: number;
  after_total_paise: number;
  notes: string[];
}
/** One row of a sales or purchase register: a month, or a customer or supplier. Every figure is the server's, in paise. */
/** One e-way bill record as the server stores it. The status is one of the four the table allows (migration 319). */
export type EwayBillRecordRow = {
  id: string;
  status: "draft" | "generated" | "extended" | "cancelled" | string;
  ewb_number: string | null;
  ewb_date: string | null;
  ewb_valid_upto: string | null;
  invoice_number: string | null;
  /** The delivery challan the goods moved on, where the bill is for one (migration 860). */
  delivery_challan_id?: string | null;
  cancellation_reason?: string | null;
  vehicle_number: string | null;
  transport_mode: string | null;
  distance_km: number | null;
  taxable_value_paise: number | null;
  ship_to: string | null;
  created_at: string | null;
  /** What a draft says of the movement, as stored: a row of the list carries every column. */
  dispatch_from?: string | null; goods_description?: string | null; hsn_code?: string | null; vehicle_type?: string | null;
  transporter_id?: string | null; transporter_name?: string | null; transport_doc_no?: string | null; transport_doc_date?: string | null;
  sub_supply_type?: number | null; sub_supply_desc?: string | null;
  dispatch_address?: string | null; dispatch_place?: string | null; dispatch_pincode?: string | null;
  ship_to_address?: string | null; ship_to_place?: string | null; ship_to_pincode?: string | null;
};
/** The e-way bill portal's bulk file, one for each GSTIN of the client, and every bill asked for with whether it is in one (POST-B-116). */
export type EwayPortalFiles = {
  ready: number; left_out: number; not_proven: string;
  documents: { id: string; number: string | null; ewb_number: string | null; party: string | null; ready: boolean; problems: string[] }[];
  files: { name: string; gstin: string; documents: number; content: string }[];
};
/** One vehicle, for the bills whose goods go on in it. */
export type EwayVehicleChange = Omit<Body<"POST /api/eway-bill/vehicle-file">, "client_id" | "record_ids">;
export type EwayBillRecordWindow = {
  records: EwayBillRecordRow[]; returned: number; has_more: boolean; limit: number; max_limit: number;
};

export type DocumentRegisterRow = {
  documents: number; taxable_paise: number; cgst_paise: number; sgst_paise: number; igst_paise: number; cess_paise: number;
  total_paise: number;
};
export type DocumentRegister = {
  kind: "sales" | "purchases";
  financial_year: string;
  from: string;
  to: string;
  by_month: (DocumentRegisterRow & { month: string })[];
  by_party: (DocumentRegisterRow & { party_id: string | null; party_name: string | null })[];
  totals: DocumentRegisterRow;
  /** Which documents are in it and which are not, in the server's words. */
  covers: string;
};

export type AgeingSchedule = {
  as_of: string;
  division: string;
  statute: string;
  ageing_from: string;
  receivables: AgeingTable;
  payables: AgeingPayablesTable;
  /** The date somebody recorded that they had been through this client's chart
   *  of accounts and marked every account holding unbilled dues. null means
   *  nobody has, which is what makes both `unbilled_dues_paise` null. IST. */
  unbilled_reviewed_on: string | null;
  gaps: { code: string; message: string }[];
  /** The two kinds of doubtful receivable Division II asks for. Absent for a client on Division I. */
  credit_risks?: { key: Answer<"POST /api/accounting/schedule-iii/ageing/classify", "credit_risk">; label: string }[];
};

export type AgeingDocument = {
  invoice_id?: string; invoice_no?: string | null; invoice_date?: string | null;
  customer_id?: string | null; customer_name?: string | null;
  bill_id?: string; bill_no?: string | null; bill_date?: string | null;
  vendor_id?: string | null; vendor_name?: string | null;
  outstanding_paise: number; days_overdue: number; aging_bucket: string;
  /** The Schedule III marks (migration 303). `considered_doubtful` is absent on
   *  bills — that row exists only on the receivables table; the payables table
   *  splits on MSME/Others, which is a property of the VENDOR. */
  is_disputed?: boolean;
  considered_doubtful?: boolean;
  /** Which of Schedule III Division II's two kinds a doubtful invoice is; null where nobody has said. */
  credit_risk?: string | null;
};

/** One payment or receipt with money no document has absorbed (PUR-24).
 *  A supplier advance is an ASSET and a customer advance a LIABILITY, so
 *  neither is inside the ageing buckets — they are their own section, and
 *  what ties the report to the control account is the ageing total LESS
 *  them. `days_old` is AGE, not lateness: an advance has no due date. */
export type AgeingAdvance = {
  /** Which note it is, where it is what is left of an issued one (POST-A-585); null or absent on a receipt or a payment. */
  kind?: "credit_note" | "debit_note" | null;
  document_id: string;
  document_no: string | null;
  party_id: string | null;
  party_name: string | null;
  document_date: string | null;
  unapplied_paise: number;
  days_old: number;
  aging_bucket: string;
  /** Present only on a non-INR document: its currency, and what is left of it in that currency's smallest unit (POST-B-192). `null` where the
   *  document records no amount in it. The rupee figure above is what ties to the ledger. */
  txn_currency?: string;
  unapplied_foreign_minor?: number | null;
  minor_unit?: number | null;
};

/** What is left of the advances in one currency. `unapplied_foreign_minor` is absent on the rupee line and `null` where one of them records no amount. */
export type AdvanceCurrencyLine = {
  currency: string; documents: number; unapplied_base_paise: number; unapplied_foreign_minor?: number | null; minor_unit?: number | null;
};

/** The per-document ageing payload. `K` names which key carries the rows. */
export type AgeingDetail<K extends "invoices" | "bills"> = {
  as_of: string | null;
  buckets: Record<string, number>;
  total_outstanding_paise: number;
  /** Where a document has no due date: its days are counted from its own date. Null where every one has. */
  no_due_date_note?: string | null;
  advances: AgeingAdvance[];
  advance_buckets: Record<string, number>;
  total_advances_paise: number;
  /** What manual journals put on a party's account against no document (POST-B-180). Positive lowers what is owed. Absent from an older server. */
  journals_on_account?: { party_id: string | null; party_name: string | null; entry_id: string; entry_no: string | null; entry_date: string; lowers_paise: number }[];
  total_journals_on_account_paise?: number;
  /** Documents outstanding LESS the advances against no document — the figure
   *  that ties to Trade Receivables / Trade Payables. Computed server-side so
   *  one number means one thing. Exactly one of the two is present, named for
   *  the side it belongs to. */
  net_receivable_paise?: number;
  net_payable_paise?: number;
  /** A stored unapplied balance that disagrees with the document's own
   *  allocation rows, stated rather than absorbed. */
  advance_gaps: string[];
  /** Only where an advance is in a foreign currency. */
  advances_by_currency?: AdvanceCurrencyLine[];
  /** One line per customer (receivables) or supplier (payables), the same buckets added up on the server (POST-A-707). */
  by_customer?: AgeingParty[];
  by_vendor?: AgeingParty[];
} & { [P in K]: AgeingDocument[] };

/** A party's open documents added up in the ageing's own buckets (POST-A-707). */
export type AgeingParty = {
  party_id: string | null;
  party_name: string | null;
  buckets: Record<string, number>;
  total_paise: number;
  documents: number;
};

// ── The Schedule III ratios ──────────────────────────────────────────────────
// Division I, General Instructions, Additional Regulatory Information item
// (xii) — MCA G.S.R. 207(E) of 24-03-2021. Amounts are integer paise; a ratio is
// basis points, 10,000 bps = 1.00, and `unit` says whether to read it as
// "x times" or as a percentage.

export type RatioComponent = { label: string; paise: number };

export type ScheduleIiiRatio = {
  key: string;
  clause: string;                       // (a) … (k), as Schedule III lists them
  label: string;
  unit: "times" | "percent";
  /** Both sides are disclosed with the ratio — item (xii) requires explaining
   *  what went into each, so the labels are part of the filing, not commentary.
   *  Absent where the ratio could not be computed. */
  numerator: RatioComponent | null;
  denominator: RatioComponent | null;
  value_bps: number | null;
  prior_value_bps: number | null;
  /** Signed change against the preceding year, in bps of the prior magnitude.
   *  null where there is no prior year, or where the prior year was zero. */
  variance_bps: number | null;
  /** Item (xii): a change of MORE than 25% needs its own explanation. */
  needs_explanation: boolean;
  unavailable_reason: string | null;
  explanation: string | null;
};

export type ScheduleIiiRatioNote = {
  fy: string;
  preceding_fy: string | null;
  period: { start: string; end: string };
  statute: string;
  variance_threshold_bps: number;
  has_prior_year: boolean;
  ratios: ScheduleIiiRatio[];
  /** Ratios that moved by more than the threshold, whether or not an
   *  explanation has been recorded — the total `needs_explanation_count` is
   *  the unexplained subset of. */
  moved_count: number;
  needs_explanation_count: number;
  /** Set only when `fy` is the current, still-open financial year — e.g.
   *  "year to date to 15 Sep 2026". Null once the year has closed, so a
   *  part-year figure is never silently compared against a prior full year
   *  without saying so. */
  current_period_label: string | null;
  gaps: { code: string; message: string }[];
};

// ── Recurring journals ───────────────────────────────────────────────────────
// Templates the FIRM owns (`recurring_journal_templates`, migration 377).
// Generating produces a DRAFT manual journal through the one posting kernel
// and never posts one. Amounts are integer paise; each line is a debit OR a
// credit, never both.

export type RecurringJournalLine = {
  id?: string;
  account_id: string;
  debit_paise: number;
  credit_paise: number;
  narration?: string | null;
  sort_order?: number;
};

export type RecurringJournalTemplate = {
  id: string;
  client_id: string;
  name: string;
  frequency: string;
  day_of_month: number;
  narration: string | null;
  start_date: string;
  end_date: string | null;
  next_run_date: string;
  status: string;
  lines: RecurringJournalLine[];
};

export type RecurringJournalRun = {
  id: string;
  template_id: string;
  occurrence_date: string;
  journal_entry_id: string | null;
  status: string;
  detail: Record<string, unknown> | null;
  created_at?: string;
};

// ── Vendors — THE supplier master ────────────────────────────────────────────
// `public.vendors` (migration 049). Every purchase path reads it. The fields a
// CA sets on the Supplier Master screen are here and NOT on the retired
// `public.suppliers`, whose column names differed on three of them:
// supplier_name -> name, payment_terms_days -> credit_days, and
// tds_rate_percent -> tds_rate_bps, which is BASIS POINTS (1000 = 10.00%).
//
// `tds_rate_bps` IS READABLE AND NOT WRITABLE FROM A SCREEN (PUR-06 = TDS-13),
// which is why `Vendor` carries it and `VendorWrite` does not. Nothing in the
// withholding engine reads the vendor's own rate — it takes the section's rate
// for the bill's financial year out of the FY-versioned registry — so a rate
// recorded here was shown to a CA, stored, and then not used. A rate BELOW the
// section's is a s.197 certificate, which is four facts (section, rate, amount,
// period) recorded against the certificate, not one number on a master.

// ── Bills of Entry ───────────────────────────────────────────────────────────
// The customs assessment on an import of goods (PUR-18, migration 389).
// IGST and compensation cess here are INPUT TAX — CGST Act s.2(62)(a) with
// Rule 36(1)(d) — and reach GSTR-3B Table 4(A)(1). Basic customs duty and the
// social welfare surcharge are recoverable from nobody and are COST (AS-2
// paragraph 6). The browser does not know which is which and must not learn:
// `domain/gst/bill_of_entry.py` decides, and every derived figure below comes
// off the wire.

export type BillOfEntry = {
  id: string;
  firm_id?: string;
  client_id: string;
  be_number: string;
  be_date: string;
  port_code: string | null;
  vendor_id: string | null;
  purchase_bill_id: string | null;
  assessable_value_paise: number;
  basic_customs_duty_paise: number;
  social_welfare_surcharge_paise: number;
  other_duty_paise: number;
  igst_paise: number;
  cess_paise: number;
  ineligible_igst_paise: number;
  ineligible_cess_paise: number;
  is_sez: boolean;
  payment_account_id: string | null;
  duty_expense_account_id: string | null;
  status: string;
  journal_entry_id: string | null;
  notes: string | null;
  /** Derived by the server, never here. */
  total_paise: number;
  creditable_igst_paise: number;
  creditable_cess_paise: number;
  non_creditable_duty_paise: number;
  gstr2b_section: string;
  can_post: boolean;
  /** Stops a posting. */
  refusals: string[];
  /** True and worth saying; stops nothing. */
  caveats: string[];
  /** The items as Customs assessed them (POST-B-197). */
  lines?: BillOfEntryLine[];
  /** A duty paid after the goods were cleared (POST-B-198). `payment_account_id` is then the account it is owed in. */
  is_deferred?: boolean;
  deferral_class?: string | null;
  returned_for_payment_on?: string | null;
  duty_due_on?: string | null;
  tax_waiting_account_id?: string | null;
  duty_paid_on?: string | null;
  duty_interest_paise?: number;
  deferral?: { due_on: string | null; paid_on: string | null; is_paid: boolean; days_late: number; sentence: string } | null;
  refund?: CustomsRefundPosition | null;
};

export type BillOfEntryLineWrite = {
  invoice_serial_no: number | null;
  item_serial_no: number | null;
  description: string | null;
  hsn_code: string | null;
  quantity: number | null;
  uqc: string | null;
  assessable_value_paise: number;
  basic_customs_duty_paise: number;
  social_welfare_surcharge_paise: number;
  other_duty_paise: number;
  igst_paise: number;
  cess_paise: number;
  ineligible_igst_paise: number;
  ineligible_cess_paise: number;
  purchase_bill_line_id: string | null;
};
export type BillOfEntryLine = BillOfEntryLineWrite & { id: string; position: number };

export type CustomsRefundClaim = {
  id: string;
  applied_on: string;
  application_reference: string | null;
  amount_paise: number;
  basis_label: string;
  reason: string;
  decided_on: string | null;
  received_on: string | null;
  received_paise: number;
  to_the_fund_paise: number;
  interest_paise: number;
  outcome: string;
  notes: string[];
};
export type CustomsRefundPosition = { left_to_claim_paise: number; apply_before: string | null; claims: CustomsRefundClaim[] };

/** A supplier's bill a Bill of Entry may name, with its lines. */
export type SupplierBillOffered = {
  id: string; bill_no: string | null; bill_date: string | null; status: string | null; vendor_name: string | null;
  lines: { id: string; description: string | null; quantity: number | string | null; is_stock: boolean }[];
};

export type BillOfEntryWrite = {
  client_id: string;
  be_number: string;
  be_date: string;
  port_code?: string | null;
  vendor_id?: string | null;
  purchase_bill_id?: string | null;
  assessable_value_paise?: number;
  basic_customs_duty_paise?: number;
  social_welfare_surcharge_paise?: number;
  other_duty_paise?: number;
  igst_paise?: number;
  cess_paise?: number;
  ineligible_igst_paise?: number;
  ineligible_cess_paise?: number;
  is_sez: boolean;
  payment_account_id?: string | null;
  duty_expense_account_id?: string | null;
  notes?: string | null;
  is_deferred: boolean;
  deferral_class?: Body<"POST /api/bills-of-entry">["deferral_class"];
  returned_for_payment_on?: string | null;
  duty_due_on?: string | null;
  tax_waiting_account_id?: string | null;
  /** Replaces the items whole. */
  lines?: BillOfEntryLineWrite[];
};

export type BillOfEntryAuthorities = {
  credit_authority: string;
  cost_authority: string;
  table_4a_row: string;
  gstr2b_sections: string[];
  not_modelled: string[];
  deferral_classes: { value: string; label: string }[];
  credit_waits: string;
  interest_is_typed: string;
  /** The first day the due dates are worked out for: before it the due date is typed. */
  due_dates_from: string;
  refund_bases: { value: string; label: string; day_label: string | null }[];
  passed_on: string;
};

// ── GST registrations ────────────────────────────────────────────────────────
// A client is one legal person and may hold several GSTINs (GST-20, migration
// 390). CGST Act s.25(1) makes registration state-wise and s.25(2) allows one
// per place of business. The PRIMARY is the GSTIN on the client record; this
// namespace manages the rest, and `domain/gst/registrations.py` presents the
// union — so the list below always starts with the primary.

// ── Opening documents ────────────────────────────────────────────────────────
// The bill-wise breakup of a client's opening balances (ACC-14, migration 391).
// The ledger's opening AR and AP are aggregates from the party masters, which
// have no dates — so on day one the whole opening receivable ages to nothing.
// An opening document supplies those dates. It posts NO journal: it is the
// breakup of the balance, not a second posting of it, so the two have to agree
// and the difference is NAMED where they do not.

// ── GSTR-9, consolidated from the year's own returns (GST-10) ───────────────
// CGST Act s.44 with Rule 80(1): the annual return consolidates the financial
// year's GSTR-1 and GSTR-3B, and the portal opens it once every one of them is
// furnished. `domain/gst/gstr9_builder.py` decides which figure belongs on
// which row and which rows it could not derive; this carries shapes only.

/** One month's Invoice Furnishing Facility — CGST Rule 59(2), GST-11.
 *
 *  `domain/gst/iff.py` decides every one of these; this carries shapes only.
 *  `available` is false for the THIRD month of a quarter, which has no
 *  facility because its documents are in the quarterly GSTR-1 itself — a
 *  refusal with a sentence, not an error. */
/** POST-A-850 — one document of a month's facility, named by the key it is recorded by. */
export interface IffDocument { key: string; kind: string; number: string; date: string; ctin: string; value_paise: number }
/** A month recorded as furnished through the facility. */
export interface IffFurnishedMonth {
  id: string; period: string; furnished_on: string; arn: string | null; note: string | null; document_count: number; value_paise: number;
  /** Said where the day recorded is after the facility's own last day. */
  notice: string | null;
}
/** What a quarter's GSTR-1 file leaves out because the facility already furnished it (CGST Rule 59(3)). */
export interface IffQuarterFile {
  months: IffFurnishedMonth[];
  left_out: (IffDocument & { furnished_for: string })[];
  changed_since: { reference_no: string; kind: string; furnished_for: string; reason: string }[];
  taxable_left_out_paise: number; tax_left_out_paise: number; taxable_in_file_paise: number; tax_in_file_paise: number;
}

export type IffWorking = {
  period: string;
  gstin?: string;
  available: boolean;
  /** Present only when `available` is false. */
  reason?: string;
  month_in_quarter?: number;
  due_date?: string | null;
  window_opens_day?: number;
  window_closes_day?: number;
  payload: Record<string, unknown>;
  summary?: {
    counts?: { b2b?: number; credit_notes_registered?: number };
    cumulative_value_rupees?: number;
    cap_rupees?: number;
  };
  document_count: number;
  cumulative_value_paise?: number;
  cap_paise?: number;
  /** Reported, never enforced: Rule 59(2) lets the supplier furnish "as he may
   *  consider necessary", so WHICH documents fit is the CA's choice and
   *  nothing is trimmed. */
  cap_exceeded: boolean;
  excess_paise?: number;
  /** A GSTR-1 section this facility does not carry, with the reason — or a
   *  single document held out of one, which carries a `reference_no` too. */
  not_carried: { section: string; reason: string; reference_no?: string }[];
  notes: string[];
  documents?: IffDocument[];
  furnished?: IffFurnishedMonth | null;
  verified?: boolean;
};

export type GSTR9Row = {
  code: string;
  label: string;
  txval_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  /** A confirmed demand's other heads (Table 15E to 15G). Absent on every other row. */
  interest_paise?: number;
  penalty_paise?: number;
  late_fee_paise?: number;
  /** Set where the figure could not be derived. A row with a note is NOT a
   *  declaration of nil — on an annual return a nil says nothing was owed. */
  note?: string;
};
/** A code of Table 17 (what was sold) or Table 18 (what was bought): one row for each unit and rate. */
export type GSTR9HsnRow = {
  hsn_sc: string; desc?: string | null; uqc: string | null; rate?: number | null; qty: number;
  txval_paise: number; igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number;
};

/** One of the CA's annual GSTR-9 figures, by tax head (POST-A-630). */
export type GSTR9Heads = {
  igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number;
  /** Only on a demand's row (POST-B-098). */
  interest_paise?: number; penalty_paise?: number; late_fee_paise?: number;
};
/** The figures the year's monthly returns do not carry, by key; a key left out is not stated. */
export type GSTR9Figures = Partial<Record<string, GSTR9Heads>>;
/** A figure the year's form asks the CA for, and the row it fills, as the server lists them. */
export type GSTR9FigureRow = {
  key: string; code: string; label: string;
  /** The heads the row takes an amount under; absent means all four. */
  heads?: (keyof GSTR9Heads)[];
  /** What the books hold for this box, in the server's words (POST-A-964). Shown beside it, never put in it. */
  books_say?: string;
};

export type GSTR9Working = {
  financial_year: string;
  gstin: string;
  /** POST-A-630: the CA's figures the working was built with, where they came from, and which the year's form asks for. */
  figures?: GSTR9Figures;
  figures_from?: "sent" | "saved draft" | "none";
  figure_rows?: GSTR9FigureRow[];
  tables: Record<string, GSTR9Row[]>;
  hsn: GSTR9HsnRow[];
  /** Table 18, and what the server says about Tables 15 to 18 (POST-B-098). */
  hsn_inward?: GSTR9HsnRow[];
  part_vi_notes?: string[];
  months: {
    period: string; gstr1_status: string | null; gstr3b_status: string | null;
    gstr1_payload_held: boolean;
  }[];
  gaps: string[];
  /** True only when every month of the year has BOTH returns filed — the
   *  condition the portal opens FORM GSTR-9 on. */
  is_complete: boolean;
  source: string;
};

/** One row of GSTR-9C Table 9, Table 11 or Part V's rate-wise array. */
export type Gstr9cRateWiseLine = {
  id?: string;
  table_ref: "9" | "11" | "partv";
  rate_description: string;
  taxable_value_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  tax_paise?: number;
};

/** One row of GSTR-9C Table 14's expense-head array. */
export type Gstr9cExpenseLine = {
  id?: string;
  expense_head: string;
  value_paise: number;
  total_itc_paise: number;
  eligible_itc_availed_paise: number;
};

/** FORM GSTR-9C — the audited-books reconciliation statement (CGST s.44,
 *  Rule 80(3), GST-25). Almost every figure is CA-recorded because the
 *  audited financial statements are not this product's own books — see
 *  `domain/gst/gstr9c.py`. `threshold_table` and `self_certification_from_fy`
 *  are REFERENCE ONLY and never decide whether a client must file this.
 *  Prepare-only; nothing here is transmitted. */
export type Gstr9cWorking = {
  financial_year: string;
  gstin: string;
  registration_type: string | null;
  reconciliation_id: string | null;
  act_name: string | null;
  table5: {
    audited_turnover_paise: number | null;
    adjustments_total_paise: number | null;
    /** 5P: the figure entered, or the one the rows give where none is (POST-A-853). */
    turnover_after_adjustments_paise: number | null;
    /** 5P as the recorded rows give it, by the form's signs. */
    worked_paise?: number | null;
    declared_turnover_paise: number;
    unreconciled_paise: number | null;
    reasons: string[];
  };
  table7: {
    taxable_turnover_after_adjustments_paise: number | null;
    worked_paise?: number | null;
    declared_taxable_turnover_paise: number;
    unreconciled_paise: number | null;
    reasons: string[];
  };
  table9: {
    lines: Gstr9cRateWiseLine[];
    total_payable_paise: Record<string, number>;
    declared: Record<string, number>;
    declared_tax_paid_paise: number;
  };
  table11: {
    lines: Gstr9cRateWiseLine[];
    total_paise: Record<string, number>;
  };
  table12: {
    itc_per_audited_fs_paise: number | null;
    booked_earlier_claimed_this_fy_paise: number | null;
    booked_this_fy_claimed_later_fy_paise: number | null;
    audited_adjusted_paise: number | null;
    itc_claim_paise: number;
    itc_claim_alternate_paise: number;
    unreconciled_paise: number | null;
    reasons: string[];
  };
  table14: {
    lines: Gstr9cExpenseLine[];
    total_value_paise: number;
    total_itc_paise: number;
    total_eligible_itc_availed_paise: number;
    itc_claim_paise: number;
    unreconciled_paise: number;
  };
  table16: {
    tax_igst_paise: number | null;
    tax_cgst_paise: number | null;
    tax_sgst_paise: number | null;
    tax_cess_paise: number | null;
    interest_paise: number | null;
    penalty_paise: number | null;
    reasons: string[];
  };
  part_v: {
    lines: Gstr9cRateWiseLine[];
    total_paise: Record<string, number>;
  };
  /** Table 17 (Notification 13/2025-Central Tax): the payable fee from the annual-return rule (CGST s.47(2)), the paid fee the CA
   *  recorded. `payable_paise` null means not worked out (the reason is in `gaps`); `paid_paise` null means not recorded. */
  table17: {
    rows: { code: "A" | "B" | "C"; head: string; payable_paise: number | null; paid_paise: number | null }[];
    days_late: number | null;
    gstr9_furnished_on: string | null;
    gstr9c_required: boolean | null;
    gstr9c_furnished_on: string | null;
    notes: string[];
    gaps: string[];
    source: string;
  };
  gaps: string[];
  threshold_table: { up_to_paise: number | null; gstr9_required: boolean;
    gstr9c_required: boolean; label: string }[];
  self_certification_from_fy: string;
  gstr9c_verified: boolean;
};

export type OpeningDocument = {
  id: string;
  kind: "receivable" | "payable";
  party_id: string;
  party_name: string | null;
  document_no: string;
  document_date: string | null;
  due_date: string | null;
  total_paise: number;
  paid_paise: number;
  outstanding_paise: number;
  status: string;
};

export type OpeningReconciliationRow = {
  party_id: string;
  party_name: string | null;
  opening_balance_paise: number;
  documents_paise: number;
  document_count: number;
  /** Balance less documents. POSITIVE means part of the balance will not age. */
  difference_paise: number;
  agrees: boolean;
  /** The server's own sentence. Null when the two agree. */
  sentence: string | null;
};

export type OpeningDocumentListing = {
  kind: "receivable" | "payable";
  documents: OpeningDocument[];
  documents_paise: number;
  opening_balance_paise: number;
  /** What the documents say of the balance, paid since or not; what no document makes up; what the old books' own vouchers added after the opening day,
   *  and the last day they run to (null where none came over). POST-A-946. */
  documents_carried_paise?: number;
  not_broken_up_paise?: number;
  moved_paise?: number;
  old_books_until?: string | null;
  reconciliation: OpeningReconciliationRow[];
  unreconciled_parties: number;
};

export type DoubleOpening = {
  account_id: string;
  account_name: string | null;
  master_paise: number;
  trial_balance_paise: number;
  /** The server's own sentence. Which of the two figures is the mistake is the
   *  CA's answer, so no difference is offered. */
  sentence: string;
};

export type OpeningReconciliation = {
  receivable: OpeningDocumentListing;
  payable: OpeningDocumentListing;
  /** Accounts the opening position was posted into TWICE — once from the party
   *  and bank masters, once from an imported trial balance. The two journal
   *  families are deliberately separate and neither corrects the other. */
  double_openings: DoubleOpening[];
};

/** One spreadsheet row on its way to the bulk import (accounting-05). Dates and the
 *  party are TEXT — reading a date and matching a name are the server's rules. */
export type OpeningDocumentImportRow = {
  /** The number the person saw in the preview. */
  row: number;
  party: string;
  party_gstin?: string | null;
  document_no: string;
  document_date: string;
  due_date?: string | null;
  /** Null where the cell is not an amount — the server refuses the row by number. */
  outstanding_paise: number | null;
  notes?: string | null;
};

/** What the server decided about one row. */
export type OpeningDocumentImportVerdict = {
  row: number;
  document_no: string;
  /** `would_create` only on a dry run. */
  status: "new" | "would_create" | "already_recorded" | "rejected";
  problems: string[];
  party_name: string | null;
  outstanding_paise: number;
  id: string | null;
};

export type OpeningDocumentBulkResult = {
  kind: "receivable" | "payable";
  dry_run: boolean;
  received: number;
  created: number;
  would_create: number;
  already_recorded: number;
  rejected: number;
  created_paise: number;
  would_create_paise: number;
  rows: OpeningDocumentImportVerdict[];
  /** Party by party, AFTER the import (projected on a dry run). */
  reconciliation: OpeningReconciliationRow[];
  unreconciled_parties: number;
  /** What the old books' own vouchers then moved on the bills just recorded (POST-A-946). */
  old_books_said?: string[];
};

/** One line of a voucher on its way to the voucher import (accounting-17). The date,
 *  type and account are TEXT — the server reads them. An amount is paise: 0 for a
 *  blank cell and null for one that is not an amount, so the row still arrives
 *  and is refused by its number. */
export type VoucherImportLeg = {
  row: number;
  voucher_no: string;
  date: string;
  voucher_type: string;
  account: string;
  debit_paise: number | null;
  credit_paise: number | null;
  narration?: string | null;
  line_narration?: string | null;
};

export type VoucherImportVerdict = {
  voucher_no: string;
  rows: number[];
  /** `would_create` only on a dry run. */
  status: "new" | "would_create" | "already_recorded" | "rejected";
  problems: string[];
  entry_date: string | null;
  entry_type: string | null;
  total_paise: number;
  id: string | null;
};

export type VoucherImportResult = {
  status: "draft" | "posted";
  dry_run: boolean;
  vouchers: number;
  created: number;
  would_create: number;
  already_recorded: number;
  rejected: number;
  created_paise: number;
  would_create_paise: number;
  results: VoucherImportVerdict[];
};

export type OpeningDocumentKinds = {
  kinds: { value: string; label: string; party: string; number: string }[];
  /** Why an opening bill contributes nothing to a section 194 FY aggregate. */
  section_194_aggregate: string;
};

export type ClientGstRegistration = {
  /** Null on the PRIMARY: it is `clients.gstin` and has no registration row. */
  id: string | null;
  gstin: string;
  state_code: string;
  /** Null where the client's record does not say; `not_recorded` is then the server's sentence (POST-A-998). */
  registration_type: string | null;
  /** Null where it is not recorded, and for a registration that files neither GSTR-1 nor GSTR-3B. */
  filing_frequency: string | null;
  not_recorded: string | null;
  is_primary: boolean;
  trade_name: string | null;
  effective_from: string | null;
  /** CGST Act s.29 cancellation or surrender. The periods it was live still
   *  owe their returns, so a cancelled registration is closed, never hidden. */
  effective_to: string | null;
  label: string;
  files_gstr1_and_3b: boolean;
  /** Same boolean shape as `files_gstr1_and_3b` — whether THIS registration
   *  owes FORM GST CMP-08 (GST-25). Never derive this from `registration_type`
   *  in a screen; that is the vocabulary this field exists to keep server-side. */
  files_cmp08: boolean;
  /** Same shape again — whether THIS registration owes FORM GSTR-8, a s.52
   *  e-commerce operator's TCS statement (GST-25). */
  files_gstr8: boolean;
  /** An Input Service Distributor files GSTR-6 (POST-B-102). Absent from a server older than this screen. */
  files_gstr6?: boolean;
  /** Whether it deducts GST from its suppliers and files GSTR-7 (POST-B-102). */
  files_gstr7?: boolean;
  /** A non-resident taxable person files GSTR-5 in place of GSTR-1 and GSTR-3B (POST-A-966). */
  files_gstr5?: boolean;
  /** Same shape again — whether THIS registration owes FORM GSTR-4 Annual,
   *  the same COMPOSITION registrations that file CMP-08 quarterly also
   *  file this annually (CGST s.39(2)/Rule 62(1)(ii), GST-25). */
  files_gstr4_annual: boolean;
  /** Set when this registration owes a DIFFERENT form — a composition dealer
   *  files CMP-08 and GSTR-4, an ISD files GSTR-6, and so on. Offering it a
   *  GSTR-3B screen offers a return it must not file. */
  other_return_form: string | null;
  /** Which s.10 rate a COMPOSITION registration pays. Meaningless otherwise;
   *  null means unrecorded rather than any particular rate (GST-25). */
  composition_category: string | null;
  /** GST-17 / GST-05 / POST-B-091 — what a return built for THIS registration does
   *  not carry: what names no registration yet is declared in the main
   *  registration's return. A sentence for any other registration, null for the
   *  main one and where the client holds one registration that files the ordinary
   *  pair. The server's words — a picker shows them beside the choice and never
   *  composes its own. */
  documents_not_split_caveat?: string | null;
};

/** One financial year's CGST s.2(6) aggregate turnover, as the CA recorded it. */
export type ClientGstTurnoverYear = {
  id: string;
  /** The year the figure MEASURES, canonical "YYYY-YY". The preceding-year hop
   *  Notification 78/2020 requires is done server-side when the return is
   *  built, so this is not the year it governs. */
  financial_year: string;
  aggregate_turnover_paise: number;
  source_note: string | null;
  updated_at?: string | null;
};

export type ClientGstTurnover = {
  years: ClientGstTurnoverYear[];
  /** Which year's figure governs a return prepared today. */
  governing_financial_year: string;
  /** NULL means no row — nobody has recorded it. Never 0, which is a client
   *  who genuinely turned over nothing, and which would make the HSN
   *  requirement read as optional. */
  governing_turnover_paise: number | null;
  /** The server's own sentence when the governing year is unrecorded. */
  note: string | null;
};

export type GstRegistrationKinds = {
  registration_types: {
    value: string;
    files_gstr1_and_3b: boolean;
    files_cmp08: boolean;
    files_gstr8: boolean;
    /** An Input Service Distributor files GSTR-6 (POST-B-102). Absent from a server older than this screen. */
    files_gstr6?: boolean;
    files_gstr7?: boolean;
    files_gstr5?: boolean;
    files_gstr4_annual: boolean;
    other_return_form: string | null;
  }[];
  filing_frequencies: string[];
  /** s.10's three categories, each with its total rate in basis points
   *  (CGST + SGST combined — there is no IGST limb on a composition dealer's
   *  outward side at all, s.10(2)(c) barring inter-State outward supply
   *  outright). GST-25. */
  composition_categories: {
    value: string; rate_bps: number;
    /** The server's name for it, with its row of Rule 7 (POST-A-742). Absent from an older server. */
    label?: string;
    /** False for the old single manufacturer-or-trader value: shown only on a registration already holding it. */
    offered?: boolean;
  }[];
  /** Where each half of the rate is read, in words (POST-A-997). Absent from an older server. */
  composition_rates_note?: string;
};

/** FORM GST CMP-08 for one quarter — a composition registration's flat-rate
 *  statement under s.10 (GST-25). Prepare-only; nothing here is transmitted. */
export type Cmp08Line = {
  taxable_value_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  tax_paise: number;
};

export type Cmp08Working = {
  period: string;
  gstin: string;
  registration_type: string;
  financial_year: string;
  quarter: string;
  /** Null means unrecorded — the statement still answers, at a nil rate, and
   *  says so in `gaps`. */
  category: string | null;
  rate_bps: number | null;
  outward_supplies: Cmp08Line;
  inward_rcm_supplies: Cmp08Line;
  tax_paid: Cmp08Line;
  interest_paise: number;
  gaps: string[];
  /** Where each half of the rate is read, in words (POST-A-997). Absent from an older server. */
  composition_rates_note?: string;
  /** Why no late fee is shown for CMP-08 (POST-A-765). Absent from an older server. */
  late_fee_note?: string;
  /** Table 3's outward rows from 1 November 2026 (POST-A-748): goods, services, and services through an e-commerce operator under
   *  s.9(5), which is not read (null). Null for a quarter that ends before then; absent from an older server. */
  outward_rows?: CompositionOutwardRowsData | null;
};

/** The outward rows CMP-08 and GSTR-4 have from 1 November 2026 (Notification 05/2026-Central Tax). */
export type CompositionOutwardRowsData = {
  goods_paise: number; services_paise: number; services_through_an_operator_paise: number | null;
  unclassified_paise: number; notes: string[]; form_from: string;
};

/** One registered seller's row on FORM GSTR-8 Table 3 (GST-25) — what THAT
 *  seller supplied through this operator's platform, never this client's own
 *  sale. `place_of_supply` is only asked from FY 2025-26 (`pos_required`
 *  on the statement says which periods). */
export type Gstr8Supply = {
  id: string;
  gstin: string;
  period: string;
  supplier_gstin: string;
  place_of_supply: string | null;
  gross_registered_paise: number;
  returns_registered_paise: number;
  gross_unregistered_paise: number;
  returns_unregistered_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  notes: string | null;
};

/** An Enrolment-number seller's row — GSTR-8 Table 3.1. A different
 *  identifier for a different kind of person, never a nullable GSTIN. */
export type Gstr8UnregisteredSupply = {
  id: string;
  gstin: string;
  period: string;
  enrolment_id: string;
  gross_value_paise: number;
  returns_paise: number;
  notes: string | null;
};

/** One row of GSTR-8 Table 4 (POST-A-056): the figures a registered seller's row of an EARLIER month is revised to. `period` is the
 *  statement it is declared in, `original_period` (MMYYYY) the month it amends; `net_liable_paise` is the server's. `action` is the
 *  offline utility's own Add / Delete choice, kept as chosen. Recorded and checked, never netted against the row it amends. */
export type Gstr8Amendment = {
  id: string;
  gstin: string;
  period: string;
  original_period: string;
  original_supplier_gstin: string;
  original_place_of_supply: string | null;
  supplier_gstin: string;
  place_of_supply: string | null;
  gross_registered_paise: number;
  returns_registered_paise: number;
  gross_unregistered_paise: number;
  returns_unregistered_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  net_liable_paise: number;
  action: "add" | "delete";
  notes: string | null;
};

/** One row of GSTR-8 Table 4.1: an Enrolment-ID seller's row of an EARLIER month, revised. */
export type Gstr8UnregisteredAmendment = {
  id: string;
  gstin: string;
  period: string;
  original_period: string;
  original_enrolment_id: string;
  enrolment_id: string;
  gross_value_paise: number;
  returns_paise: number;
  net_liable_paise: number;
  action: "add" | "delete";
  notes: string | null;
};

export type Gstr8Finding = {
  supplier_gstin: string;
  problems: string[];
};

/** FORM GSTR-8 for one month — a s.52 e-commerce operator's TCS statement
 *  (GST-25). CHECKS the IGST/CGST/SGST split recorded against each seller
 *  rather than deriving it — see `domain/gst/gstr8.py`. Prepare-only. */
export type Gstr8Working = {
  period: string;
  gstin: string;
  registration_type: string | null;
  financial_year: string;
  pos_required: boolean;
  rate_band_bps: [number, number];
  total_net_liable_paise: number;
  total_igst_paise: number;
  total_cgst_paise: number;
  total_sgst_paise: number;
  total_unregistered_net_paise: number;
  supplier_count: number;
  unregistered_supplier_count: number;
  findings: Gstr8Finding[];
  supplies: Gstr8Supply[];
  unregistered_supplies: Gstr8UnregisteredSupply[];
  /** Table 4 / 4.1 (POST-A-056): counts and findings only, never a total, and the server's sentence saying they are not netted against
   *  the rows they amend. `amendment_note` is null when the month has none. */
  amendment_count?: number;
  unregistered_amendment_count?: number;
  amendment_findings?: Gstr8Finding[];
  amendment_note?: string | null;
  amendments?: Gstr8Amendment[];
  unregistered_amendments?: Gstr8UnregisteredAmendment[];
  /** Where each rate is read, in words (POST-A-765, POST-A-997). Absent from an older server. */
  gstr8_rates_note?: string;
};

/** One counterparty/rate line — GSTR-4 Annual Table 4A or 4B (GST-25). Both
 *  share this shape; 4A is a REGISTERED supplier's non-reverse-charge supply
 *  (informational — the supplier already remitted the tax) and 4B is the
 *  reverse-charge version of the same table (self-assessed, feeds the
 *  return's own liability). */
export type Gstr4AnnualB2BSupply = {
  id: string;
  gstin: string;
  financial_year: string;
  supplier_gstin: string;
  place_of_supply: string;
  rate_bps: number;
  taxable_value_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  notes: string | null;
};

/** One unregistered supplier's line — GSTR-4 Annual Table 4C. Reverse charge
 *  is a PER-ROW fact here, unlike 4A/4B where it is the table itself that
 *  says so; `supply_type`/`rate_bps` are recorded only when it is true. */
export type Gstr4AnnualUrpSupply = {
  id: string;
  gstin: string;
  financial_year: string;
  counterparty_pan: string | null;
  reverse_charge: boolean;
  place_of_supply: string;
  supply_type: string | null;
  rate_bps: number | null;
  taxable_value_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  notes: string | null;
};

/** One rate line — GSTR-4 Annual Table 4D, import of services. No CGST/SGST
 *  field at all: IGST Act s.7(4) makes this always inter-State. */
export type Gstr4AnnualImportOfService = {
  id: string;
  gstin: string;
  financial_year: string;
  place_of_supply: string;
  rate_bps: number;
  taxable_value_paise: number;
  igst_paise: number;
  cess_paise: number;
  notes: string | null;
};

export type Gstr4AnnualFinding = {
  table: string;
  identifier: string;
  problems: string[];
};

/** Table 5 — four already-computed CMP-08 statements for the year, summed. */
export type Gstr4AnnualTable5 = {
  outward_taxable_paise: number;
  outward_tax_paise: number;
  inward_rcm_taxable_paise: number;
  inward_rcm_tax_paise: number;
  tax_paid_paise: number;
  interest_paise: number;
  gaps: string[];
  outward_rows?: CompositionOutwardRowsData | null;
};

/** GSTR-4 Annual's Table 6: the year's supplies by type and rate, and the tax they make payable against the CMP-08 statements (Table 8). */
type Gstr4TaxByHead = { igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number };
export type Gstr4AnnualTable6 = {
  rows: (Gstr4TaxByHead & { supply: "Outward" | "Inward"; rate_bps: number | null; taxable_value_paise: number; tax_paise: number })[];
  payable: Gstr4TaxByHead;
  in_cmp08: Gstr4TaxByHead;
  balance: Gstr4TaxByHead;
  gaps: string[];
};

/** FORM GSTR-4 Annual for one financial year — a COMPOSITION registration's
 *  annual return (CGST s.39(2)/Rule 62(1)(ii), GST-25). Tables 4A-4D are CHECKED
 *  against what a CA recorded, not derived from the books — see
 *  `domain/gst/gstr4_annual.py`. Prepare-only. */
export type Gstr4AnnualWorking = {
  financial_year: string;
  gstin: string;
  registration_type: string | null;
  b2b_supplies: Gstr4AnnualB2BSupply[];
  b2b_rc_supplies: Gstr4AnnualB2BSupply[];
  urp_supplies: Gstr4AnnualUrpSupply[];
  import_of_services: Gstr4AnnualImportOfService[];
  b2b_total_taxable_paise: number;
  liability_taxable_paise: number;
  liability_tax_paise: number;
  findings: Gstr4AnnualFinding[];
  table_5: Gstr4AnnualTable5;
  /** Absent from an API build older than the screen. */
  table_6?: Gstr4AnnualTable6;
  gaps: string[];
  gstr4_annual_verified: boolean;
};

/** One uploaded bill in the review queue (POST-B-083), as `services/bill_upload_service` answers it. */
export type BillUploadItem = {
  id: string;
  file_name: string;
  status: "waiting" | "reading" | "drafted" | "needs_vendor" | "failed" | "looks_entered" | "set_aside";
  reading: { extracted?: Record<string, unknown>; confidence?: number | null } | null;
  warnings: string[];
  error: string | null;
  bill_id: string | null;
  /** The draft's own status now (absent once it is deleted): it may have been received since. */
  bill_status?: string | null;
  created_at: string;
  may_read_again?: boolean;
};
/** How many uploaded bills of a client wait for a person, and for what, counted over every upload and not only the ones listed. */
export type BillUploadWaiting = { drafts: number; needs_vendor: number; looks_entered: number; failed: number };
/** One payment reminder emailed for an invoice. */
export type InvoiceReminder = { id: string; sent_to: string; status: string; error_message: string | null; created_at: string; sent_at: string | null };
/** A fee proposal as the server stores it (POST-A-201). Only what the screens read is typed. */
export type Proposal = {
  id: string;
  proposal_no: string | null;
  lead_id: string | null;
  client_id: string | null;
  title: string;
  fee_paise: number | null;
  total_value_paise: number | null;
  valid_until: string | null;
  status: "Draft" | "Sent" | "Accepted" | "Rejected" | "Expired";
  sent_at: string | null;
  viewed_at?: string | null;
  accepted_at: string | null;
  accepted_by_name?: string | null;
  created_at: string;
  /** Several prices, where it offers them (POST-A-201); one fee has none and is charged `how_often`. */
  options?: { id: string; name: string | null; fee_paise: number; how_often: string | null }[];
  how_often?: string | null;
  accepted_option?: { id: string; name: string | null; fee_paise: number; how_often: string | null } | null;
  link_emailed_to?: string | null;
  /** The engagement letter written from it, and, for who may read the practice's billing, whether that is set out and has started. */
  letter?: { id: string; number: string | null; status: string } | null;
  billing?: { started_at: string | null } | null;
};

export type Vendor = {
  id: string;
  client_id: string;
  firm_id?: string;
  name: string;
  gstin: string | null;
  pan: string | null;
  state_code?: string | null;
  email?: string | null;
  phone?: string | null;
  tds_applicable: boolean;
  tds_section: string | null;
  tds_rate_bps: number | null;
  credit_days: number | null;
  /** Migration 378. Null = no limit recorded, which is NOT a recorded zero
   *  (that means no credit at all). Recorded, never enforced — nothing blocks
   *  or warns on a bill that would exceed it. */
  credit_limit_paise: number | null;
  /** Migration 388. Is this supplier registered under GST? NULL is a real
   *  THIRD state — nobody has recorded it — and CGST Act s.31(3)(f) turns on
   *  the answer, so the self-invoice path NAMES an unrecorded vendor as a gap
   *  rather than assuming either way. */
  gst_registration_status?: string | null;
  gst_registration_ended_on?: string | null;
  /** Migration 454 (TDS-30). Which s.194A(3)(i) limit this supplier's interest
   *  is tested against — 'ordinary' | 'bank_deposit' | 'bank_deposit_senior'.
   *  NULL is "nobody said" and takes the lowest limit, as every supplier did
   *  before the column existed. */
  interest_threshold_class?: string | null;
  is_active: boolean;
  created_at?: string;
};

/** The subset the Supplier Master screen writes. Everything else on a vendor —
 *  residency, s.195 nature of income, the treaty fields, MSMED status — is set
 *  on the client workspace's Vendors tab, and a PATCH that omits a field leaves
 *  it alone. */
export type VendorWrite = {
  name?: string;
  gstin?: string | null;
  pan?: string | null;
  state_code?: string;
  tds_applicable?: boolean;
  tds_section?: string | null;
  credit_days?: number | null;
  credit_limit_paise?: number | null;
  /** 'registered' | 'unregistered'. Omit to leave it as it is — a PATCH drops
   *  nulls, so this cannot be cleared back to unrecorded from here. */
  gst_registration_status?: string | null;
  gst_registration_ended_on?: string | null;
  /** 'ordinary' | 'bank_deposit' | 'bank_deposit_senior'. Omitted leaves it as
   *  it is and null takes it back to nobody having said; 'ordinary' is an
   *  answer, and it gives the payment code from 01-04-2026 (POST-B-133). */
  interest_threshold_class?: string | null;
  is_active?: boolean;
};

// ── Billing schedules ────────────────────────────────────────────────────────
// The practice's own fee arrangements (`billing_schedules`, migration 073).
// `arrangement` is 'retainer' | 'one_time' | 'package'; the Retainer Tracker
// reads the first. `gst_rate` is a PERCENTAGE, not basis points — that is the
// column's own unit.

export type BillingSchedule = {
  id: string;
  client_id: string;
  arrangement: string;
  cadence: string;
  amount_paise: number;
  gst_rate: number;
  service_id: string | null;
  /** The service code (SAC) a Partner chose; null for a schedule made before codes were carried, which bills nothing until one is
   *  chosen (POST-A-606). */
  sac_code: string | null;
  next_run_date: string | null;
  description: string | null;
  is_active: boolean;
  /** The signed engagement letter this fee came from, as the server serves it on the list. */
  letter?: FeeLetter | null;
};

export type BillingGenerateResult = {
  invoice: { id?: string; invoice_no?: string } | null;
  period: string;
  created: boolean;
  idempotent: boolean;
};

/** What one press of "Prepare every fee that is due" did. */
export type BillingRun = {
  generated_count: number; skipped_count: number; needs_code: { schedule_id: string; client_id: string | null; reason: string }[];
  /** Fees the server would not prepare, each in its own words; they stay due. */
  refused: { schedule_id: string; client_id: string | null; reason: string }[];
};

// ── Budget versus actuals ────────────────────────────────────────────────────
// NOT a statutory statement — no return reads a budget and nothing is
// journalised from one. Amounts are integer paise.
//
// `budget_paise` is NULL where the CA has not budgeted that account, which is
// a DIFFERENT fact from a budget of zero: only the second produces a variance,
// and `variance_paise` is null alongside it. Revenue actuals arrive as
// POSITIVE magnitudes — the backend flips the debit-minus-credit sign once, by
// the account's own type — so a Revenue row and an Expense row can be compared
// against a budget typed the same way.

export type BudgetRow = {
  account_id: string;
  account_code: string | null;
  account_name: string | null;
  account_type: string | null;
  budget_paise: number | null;
  actuals: Record<string, number>;
  actual_paise: number;
  variance_paise: number | null;
};

export type BudgetVsActuals = {
  fy: string;
  client_id: string;
  quarters: { label: string; start: string; end: string }[];
  rows: BudgetRow[];
  totals: { budget_paise: number; actual_paise: number };
};

// ── The multi-year trend ─────────────────────────────────────────────────────
// NOT a statutory statement. Schedule III General Instructions para 5 requires
// the corresponding amounts for the IMMEDIATELY PRECEDING period only — one
// comparative, which the statements themselves carry. A five-year trend has no
// prescribed form and is unaudited, and `basis` says so on the document.
//
// Amounts are integer paise; ratio values are basis points (10,000 bps = 1.00);
// movements are one shorter than the values, because the first year has nothing
// to move from.

export type TrendSeries = {
  label: string;
  key: string;
  /** Presentation only — which direction to colour green. null where the
   *  answer depends on the business (borrowings are not bad). */
  higher_is_better: boolean | null;
  values_paise: number[];
  movement_paise: number[];
  /** null for a movement off a zero base: undefined, not infinite. */
  movement_bps: (number | null)[];
};

export type TrendRatioSeries = {
  key: string;
  label: string;
  unit: "times" | "percent";
  clause: string;
  values_bps: (number | null)[];
  movement_bps: (number | null)[];
  unavailable_reason: string | null;
};

export type MultiYearTrend = {
  fys: string[];
  requested_fys: string[];
  /** Years asked for that had nothing recorded. Left out rather than shown as
   *  zeros, which would assert nil revenue and nil assets. */
  dropped_fys: string[];
  /** Years that FAILED to read. Deliberately separate from dropped_fys: "the
   *  business had no 2024-25" and "2024-25 could not be read" look identical in
   *  a shortened table and mean opposite things, and only the first is a
   *  statement a CA should repeat to a client. */
  unreadable_fys: string[];
  basis: string;
  profit_and_loss: TrendSeries[];
  balance_sheet: TrendSeries[];
  ratios: TrendRatioSeries[];
  gaps: { code: string; message: string }[];
};

export type AgeingClassifyBody = {
  client_id: string;
  target: "invoice" | "bill" | "vendor" | "account";
  target_id: string;
  is_disputed?: boolean;
  considered_doubtful?: boolean;
  /** Naming a kind marks the invoice doubtful too; null un-says the kind and leaves it doubtful. */
  credit_risk?: "increased" | "impaired" | null;
  msme_status?: "micro" | "small" | "medium" | "not_registered" | null;
  msme_registration_no?: string | null;
  /** Marks a GL account as holding unbilled dues. 'receivable' is an ASSET
   *  balance (accrued income); 'payable' is a LIABILITY balance (accrued
   *  expenses). null un-marks it. The database CHECK also refuses a side that
   *  does not match the account's own type. */
  unbilled_dues_side?: "receivable" | "payable" | null;
};

export type ReportGSTSummary = {
  period: string;
  gstr1: { taxable: number; cgst: number; sgst: number; igst: number;
           total: number; lines: ReportTransaction[] };
  gstr3b: { output_cgst: number; output_sgst: number; output_igst: number;
            itc_cgst: number; itc_sgst: number; itc_igst: number;
            // The s.49(5) set-off result, per head: null, with the cash payable and the carry-forward, while what the credit
            // ledger opened with is not recorded, and `set_off_gap` says so.
            net_cgst: number | null; net_sgst: number | null; net_igst: number | null;
            set_off_gap?: string | null;
            // Reverse-charge tax under s.9(3)/(4), which the set-off cannot
            // touch: s.49(4) lets the credit ledger pay only "output tax", and
            // s.2(82) excludes "tax payable by him on reverse charge basis".
            // cash_payable is the challan figure — the set-off plus this.
            rcm_cash: number; operator_cash?: number; cash_payable: number | null;
            // Nil tax payable is true both when liability and credit cancel out
            // and when credit exceeds liability by lakhs. This says which.
            itc_carried_forward: number | null };
  tds_deducted: number;
  ca_review_required: true;
};

/** Which parties a client used most recently (`domain/party_recent`): ids newest first, read off a bounded window of its documents. */
export type RecentParties = { ids: string[]; documents_read: number; window: number };

/** A multipart POST. With a progress callback it goes through `XMLHttpRequest` (the only way to see bytes sent); without one it is `fetch`, as before. Never retried either way. */
function uploadForm(url: string, token: string | undefined, form: FormData, onProgress?: (p: UploadProgress) => void): Promise<Response> {
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (onProgress) return fetchUpload(url, { headers, body: form }, "write", onProgress);
  return fetchPlain(url, { method: "POST", headers, body: form }, "write");
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// Perf/UX: bound every request so a cold-starting/unreachable backend fails
// fast with a clear message instead of hanging the UI indefinitely. 45s covers
// a Render cold start; the warm-up ping (AuthContext) usually avoids hitting it.
async function fetchWithTimeout(path: string, options: RequestInit | undefined, token: string | undefined): Promise<Response> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_BOUND_MS);
  try {
    return await fetch(`${BASE_URL}${path}`, {
      ...options,
      signal: options?.signal ?? controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(options?.headers ?? {}),
      },
    });
  } finally {
    clearTimeout(timeoutId);
    announceRequest(options?.method, path);
  }
}

// getSession() has no timeout of its own — nothing bounds
// `await this.initializePromise` inside auth-js — so a stalled auth client
// (lock contention across many concurrent tabs on one session is the
// observed case) left every call to request() awaiting forever before it
// ever reached fetchWithTimeout's own 45s budget: no request issued, no
// error thrown, and the caller's try/finally never ran because nothing had
// settled. Racing it against a bounded wait means this always resolves or
// rejects with a readable error.
const SESSION_TIMEOUT_MS = 10_000;

async function sessionTokenWithTimeout(): Promise<string | undefined> {
  let timeoutId: ReturnType<typeof setTimeout>;
  const timeout = new Promise<never>((_, reject) => {
    timeoutId = setTimeout(() => reject(new Error(
      "Could not verify your session — please retry.")), SESSION_TIMEOUT_MS);
  });
  try {
    const { data: { session } } = await Promise.race([supabase.auth.getSession(), timeout]);
    return session?.access_token;
  } finally {
    clearTimeout(timeoutId!);
  }
}

/**
 * What a caller may add to a request. `asked: "read"` says that a POST only ASKS (POST-A-414): it changes nothing, so a failure is said as a
 * question that got no answer, and after a cold start it is sent once more, as a GET is. A POST is otherwise a change, said as "it is not known
 * whether it went through" and never sent twice (POST-A-412). Only the POSTs on the named list in
 * `scripts/a-post-that-only-asks-is-on-the-named-list.test.ts` may carry it: each was read on the server and writes nothing.
 */
export type RequestOptions = RequestInit & { asked?: "read" };

export async function request<T>(path: string, requestOptions?: RequestOptions): Promise<T> {
  // `asked` is ours, not fetch's: it is taken off before the request is made.
  const { asked, ...rest } = requestOptions ?? {};
  const options: RequestInit | undefined = requestOptions ? rest : undefined;
  // getSession() itself can fail on the FIRST call of a page's lifetime — not
  // only by hanging (the 10s bound above), but by rejecting outright: the auth
  // client's own one-time startup (reading the stored session, and racing a
  // background token refresh against it) can throw on a cold read that a
  // repeat read right after does not. Nothing has been sent to the backend
  // yet at this point — this runs BEFORE fetchWithTimeout — so a retry costs
  // nothing extra and is not a duplicate write, unlike retrying the fetch
  // itself below. Without this, the FIRST click of a session (e.g. Post
  // Entry on a fresh page load) surfaced "Could not verify your session —
  // please retry." with no request ever reaching the network, and the exact
  // same click, unchanged, worked immediately after: the transient failure
  // had already cleared by then. Only one retry, immediately (no sleep — this
  // is the auth client resolving itself, not a sleeping backend to wait out);
  // a second failure in a row is a real problem and the original error is
  // what the CA should see.
  let token: string | undefined;
  try {
    token = await sessionTokenWithTimeout();
  } catch (firstError) {
    try {
      token = await sessionTokenWithTimeout();
    } catch {
      throw firstError;
    }
  }

  const doing = asked === "read" ? "read" : doingOf(options?.method);
  let res: Response;
  try {
    res = await fetchWithTimeout(path, options, token);
  } catch (e) {
    // A sleeping Render free-tier instance takes 30-60s to cold-start, and the
    // connection fails outright before any response comes back (TypeError
    // "Failed to fetch" — the same underlying symptom the browser reports as
    // a misleading CORS error, since there's no response to carry a CORS
    // header). For a request that only ASKS, one retry after a short delay is
    // safe: by then the instance has usually finished waking up. A CHANGE IS NOT
    // SENT A SECOND TIME (POST-A-412): a rejected fetch does not prove that the
    // server saw nothing, because the connection can drop after it has written
    // and before the answer arrives, and then a second request records an
    // invoice, a receipt or a challan again. Nothing keys a create, so the
    // server cannot tell the second from a second document. A change that got no
    // answer says that it is not known whether it went through (below), and the
    // keep-awake ping (lib/api/keepAwake) is what keeps the instance up for the
    // first change of a session.
    //
    // A TIMEOUT IS NOT RETRIED, and that is a deliberate change.
    //
    // It used to be. In production /api/accounting/cash-flow takes 53-57s for a
    // client with a 12,836-entry ledger, which is longer than the 45s budget
    // above — so every call aborted at exactly 45.00s, slept 5s, and fired
    // again. The network panel showed it plainly: one cancelled request at
    // 45.00s followed by a successful one at 57.26s. The retry never had a
    // chance of being faster; all it did was put a second copy of the slowest
    // query in the app onto an already-struggling instance, which makes the
    // next caller slower still.
    //
    // A connection that never opened and a server that answered too slowly are
    // different failures. Only the first one is worth trying again.
    const isTimeout = e instanceof DOMException && e.name === "AbortError";
    const isNetworkFailure = e instanceof TypeError;
    // What the person is told depends on what the request was: "please try again" is no advice for a change that may have gone through before the bound ran out (POST-A-406).
    if (isTimeout) throw new Error(timedOutSentence(doing));
    if (!isNetworkFailure) throw e;
    if (doing === "write") throw plainFailure(e, doing);
    await sleep(5_000);
    try {
      res = await fetchWithTimeout(path, options, token);
    } catch {
      throw new Error(stillNoAnswerSentence(doing));
    }
  }
  // A long-running bulk action (hundreds of sequential/concurrent calls) can
  // outlive the access token fetched at its start — refresh once and retry
  // rather than surfacing a raw "Token expired" mid-batch. Safe to retry: a
  // 401 means auth rejected the request before any handler ran, so nothing
  // was processed server-side.
  if (res.status === 401) {
    const { data: refreshed } = await supabase.auth.refreshSession();
    const newToken = refreshed.session?.access_token;
    if (newToken && newToken !== token) {
      try {
        res = await fetchWithTimeout(path, options, newToken);
      } catch (e) {
        // the re-send is a request like any other: a dropped connection or the bound running out is said in the product's words, not the browser's
        throw e instanceof DOMException && e.name === "AbortError" ? new Error(timedOutSentence(doing)) : plainFailure(e, doing);
      }
    }
  }
  if (!res.ok) {
    const beside = await refusalData(res);
    const message = await errorMessage(res);
    // The server says the account is closed (a firm suspended or deleted, a person removed or signed out): sign the
    // person out at once and say so, instead of leaving them on a screen that can load nothing (POST-A-482).
    const closed = closedAccountReason(res.status, message);
    if (closed) void endSessionBecause(closed);
    throw new ApiRefusal(message, typeof beside?.code === "string" ? beside.code : null, beside);
  }
  // A proxy's page that arrives with a 200 is not JSON, and the browser's own "Unexpected token '<'…" is not a sentence for a person
  // (POST-A-406): `jsonPlain` says that the answer was not the product's, and for a change that it is not known whether it went through.
  return jsonPlain<T>(res, doing);
}

/** Many calls fail at once when an account is closed; the sign-out and the move happen once. */
let endingSession = false;

/** Sign the person out and send them to the page that says why (POST-A-482). Never from the page itself or the
 *  sign-in, and never twice. A hard navigation, so nothing the closed account loaded stays on screen. */
async function endSessionBecause(reason: ClosedAccountReason): Promise<void> {
  if (endingSession || typeof window === "undefined") return;
  if (isAlreadyOutside(window.location.pathname, signupStartedHere())) return;
  endingSession = true;
  try {
    // A person who signed out their OTHER sessions keeps the one that asked: this device ends itself and nothing else.
    await supabase.auth.signOut(LOCAL_ONLY_REASONS.includes(reason) ? { scope: "local" } : undefined);
  } catch {
    /* the session is refused by the server whatever the browser holds; the page below says so */
  }
  window.location.assign(closedAccountPath(reason));
}

/**
 * The sentence out of an error response, without the envelope.
 *
 * FastAPI answers a refusal as {"detail": "..."} and the backend writes those
 * for the CA — "GSTR-3B covering this date was filed on 18 Jul 2026." Rendering
 * the raw body instead put that sentence inside a JSON blob behind a status
 * code, which is what a CA actually saw the first time a journal discard was
 * refused. A message someone has to excavate is a message that did not get read.
 *
 * Falls back to the raw text, then to the status line: an ugly error beats a
 * blank one, and this must never itself throw while reporting a failure.
 *
 * EXPORTED because a handful of screens still call `fetch` directly rather than
 * going through this module, and each of them had its own `j.error ?? "Failed"`
 * — which reads NOTHING out of a FastAPI refusal, because a 422 body is
 * `{"detail": "..."}` and carries no `error` key at all. The CA saw the word
 * "Failed" where the server had written a sentence naming the four months of
 * depreciation it was waiting for.
 */
export async function errorMessage(res: Response): Promise<string> {
  // A server-side failure names the request it was, so a CA can quote it (the id is on every response).
  return withReference(await errorSentence(res), res.status, res.headers);
}

async function errorSentence(res: Response): Promise<string> {
  let body = "";
  try {
    body = await res.text();
  } catch {
    return `API error ${res.status}`;
  }
  try {
    const parsed = JSON.parse(body);
    const detail = parsed?.detail ?? parsed?.error;
    if (typeof detail === "string" && detail.trim()) return explainMfaRefusal(detail.trim());
    // A validation error's detail is an array of {loc, msg, ...}. A sentence a validator raised arrives with the framework's label in front of it ("Value error, …"),
    // which is a label for a programmer and not part of what the CA is told (POST-A-392).
    if (Array.isArray(detail)) {
      const msgs = detail.map((d) => d?.msg).filter((m) => typeof m === "string").map(modelSentence).filter((m) => m !== "");
      if (msgs.length) return msgs.join(" · ");
    }
    if (detail && typeof detail === "object" && typeof detail.message === "string") {
      // A refusal that names WHICH rows is worth more than its headline. The
      // employee bulk import returns {message, problems[]} and the problems are
      // the whole point — a file fixed one error at a time is a file uploaded
      // nineteen times. Capped, because a fifty-row file of nonsense produces
      // fifty problems and a toast is not a report.
      const problems = Array.isArray(detail.problems)
        ? (detail.problems as unknown[]).filter((p): p is string => typeof p === "string")
        : [];
      if (problems.length) {
        const shown = problems.slice(0, 10).join(" · ");
        const rest = problems.length > 10 ? ` · and ${problems.length - 10} more` : "";
        return `${detail.message} ${shown}${rest}`;
      }
      return detail.message;
    }
  } catch {
    /* not JSON — fall through to the raw body */
  }
  // A gateway's error page (a 502 while the API wakes, a proxy's 413) is a document, and printing its markup over a screen says nothing a person can use.
  if (looksLikeMarkup(body)) return errorPageSentence(res.status);
  return body.trim() ? `API error ${res.status}: ${body}` : `API error ${res.status}`;
}

/** A refusal the server sent, as `request()` throws it: its sentence, its code, and whatever else it carried beside them.
 *
 *  `errorMessage` flattens a structured detail for DISPLAY, which is what most
 *  screens need. A screen that can offer the way past a refusal needs to know
 *  WHICH refusal it was, and matching on the wording of a sentence written for
 *  a human is how a message becomes unfixable — change the sentence and the
 *  behaviour silently changes with it. So the code travels beside the text, and
 *  so does the rest: what stands in the way of a client's permanent delete is a
 *  list, and the screen that took it out of the error's TEXT went on finding
 *  nothing from the day that text became the sentence alone (POST-A-033). */
export class ApiRefusal extends Error {
  readonly code: string | null;
  readonly data: Record<string, unknown> | null;
  constructor(message: string, code: string | null, data: Record<string, unknown> | null = null) {
    super(message);
    this.name = "ApiRefusal";
    this.code = code;
    this.data = data;
  }
}

/** Read a failed Response ONCE and produce the refusal it describes. */
export async function refusalFrom(res: Response): Promise<ApiRefusal> {
  const body = await res.text().catch(() => "");
  let message = looksLikeMarkup(body)
    ? errorPageSentence(res.status)
    : body.trim() ? `API error ${res.status}: ${body}` : `API error ${res.status}`;
  let code: string | null = null;
  try {
    const detail = JSON.parse(body)?.detail;
    if (typeof detail === "string" && detail.trim()) message = explainMfaRefusal(detail.trim());
    else if (detail && typeof detail === "object") {
      if (typeof detail.message === "string") message = detail.message;
      if (typeof detail.code === "string") code = detail.code;
    }
  } catch {
    /* not JSON — the raw body is the best we have */
  }
  return new ApiRefusal(message, code);
}

/** Fetch a binary endpoint with auth and trigger a browser blob download. */
export async function downloadFile(path: string, fallbackFilename: string, extraHeaders?: Record<string, string>, asked?: unknown): Promise<Headers> {
  const { blob, filename, headers } = await fetchFile(path, fallbackFilename, extraHeaders, asked);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  // The headers go back to the caller because a file body cannot carry a
  // message: the bulk-payslip zip reports the employees it could not render on
  // X-Payslip-Problems. Both that and Content-Disposition are only readable
  // because main.py names them in the CORS expose_headers list.
  return headers;
}

/** Fetch a binary endpoint with auth and hand back the file, for a screen that sends it on (sharing a report to the client's portal)
 *  rather than saving it. A refusal is the server's sentence, as for `downloadFile`. `asked` is what the file is to be made of, where that is too
 *  much for an address: it is sent as a POST that changes nothing. */
async function fetchFile(path: string, fallbackFilename: string, extraHeaders?: Record<string, string>, asked?: unknown):
    Promise<{ blob: Blob; filename: string; headers: Headers }> {
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;

  const res = await fetchPlain(`${BASE_URL}${path}`, {
    ...(asked === undefined ? {} : { method: "POST", body: JSON.stringify(asked) }),
    headers: {
      ...(asked === undefined ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(extraHeaders ?? {}),
    },
  }, "read");
  // A failed download is read like any other failed request: the server's sentence (or a gateway's page said as one), not `API error 422: {"detail": …}` with the JSON around it.
  if (!res.ok) throw new Error(await errorMessage(res));

  // Prefer the filename from Content-Disposition, fall back to the provided one
  let filename = fallbackFilename;
  const disposition = res.headers.get("Content-Disposition");
  const match = disposition?.match(/filename="?([^";]+)"?/);
  if (match?.[1]) filename = match[1];

  let blob: Blob;
  try {
    blob = await res.blob();
  } catch (e) {
    // the connection can drop while the file is coming
    throw plainFailure(e, "read");
  }
  return { blob, filename, headers: res.headers };
}

/**
 * A bank matching rule (Banking B.2.3). Mirrors models/banking.MatchingRuleIn.
 *
 * The backend requires at least one CONDITION (pattern, amount bound, or a
 * debit/credit restriction) and at least one SUGGESTION — a rule with neither
 * would fire on every transaction and propose nothing, masking every rule
 * created after it. Amounts are integer paise.
 */
export interface BankRuleInput {
  client_id: string;
  rule_name: string;
  description_pattern?: string | null;
  amount_min_paise?: number | null;
  amount_max_paise?: number | null;
  txn_type?: "debit" | "credit" | "any";
  suggested_account_id?: string | null;
  suggested_category?: string | null;
  suggested_narration?: string | null;
  /**
   * The GST hiding INSIDE a bank charge, in basis points (1800 = 18%). Charges
   * from a given bank always carry the same treatment, so it is stated once on
   * the rule instead of on every ₹590 debit. null means the rule says nothing
   * about GST; 0 means it says the charge carries none — a different answer, so
   * do not collapse the two. Requires suggested_account_id (the split books the
   * ex-tax amount there) and a rule that is not credit-only.
   */
  suggested_gst_rate_bps?: number | null;
  /** true when this bank's supply is inter-state for the client (IGST rather
   *  than CGST + SGST). Never inferred — an IFSC does not encode a state. */
  suggested_is_interstate?: boolean;
  is_active?: boolean;
  /** Migration 322 — a TRUSTED rule passes its lines with no click, as the
   *  person who trusted it. Promotion needs a Manager or Partner; the server
   *  refuses anyone else and refuses a rule that names no ledger. */
  is_trusted?: boolean;
  /** POST-A-339 — present on an active trusted rule whose person can no longer let it pass, which is then NOT passing. The reason is
   *  the same neutral sentence whatever the cause; it names no person. A trusted rule that does not say its GST waits too, and its
   *  reason says that (POST-A-496). */
  trusted_waiting?: boolean;
  trusted_waiting_reason?: string;
  /** POST-A-496 — the rule books money out to an expense ledger and says nothing about GST: its lines wait for a person, and an
   *  edit of its ledger or GST, or trusting it, asks for the answer. */
  gst_answer_needed?: boolean;
  gst_answer_reason?: string;
}

/** One state of a bank line — docs/architecture/09-bank-entries.md. Maintained
 *  by a database trigger; the browser never decides it. */
export type EntryState = "needs_you" | "proposed" | "ready" | "covered" | "passed" | "set_aside";
export type EntryListState = EntryState | "to_do" | "all";

/** GST rates a bank charge can carry, in basis points. Mirrors the backend's
 *  domain/banking/charge_gst.ALLOWED_RATES_BPS and migration 254's CHECK. */
export const BANK_CHARGE_GST_RATES_BPS = [0, 500, 1200, 1800, 2800] as const;

/** One band of a firm-recorded professional-tax slab set (migration 327).
 *  `to_paise` null is the top band — "and above"; `months` null is every
 *  month. The notification is carried with the figure because that is the only
 *  reason a hand-entered number may drive a statutory deduction. */
export type PTSlabRow = {
  id: string;
  state: string;
  effective_from: string;
  basis: string;
  from_paise: number;
  to_paise: number | null;
  amount_paise: number;
  months: number[] | null;
  notification_reference: string;
  notification_date: string;
  note: string | null;
};

export interface TreatyRateRow {
  id: string;
  country_code: string;
  nature: string;
  rate_bps: number | null;
  /** The agreement has no article for this nature — some have no
   *  fees-for-technical-services article; it is read off the agreement. That makes the
   *  income Article 7 business profits, not taxable in India without a PE, so
   *  it is an ANSWER rather than a missing rate. */
  no_article: boolean;
  article_ref: string | null;
  notes: string | null;
  verified_on: string | null;
  /** An article with two rates: what `rate_bps` is for, the other rate, and what that one is for. All three or none. */
  rate_condition: string | null;
  second_rate_bps: number | null;
  second_rate_condition: string | null;
}

/** One year's XBRL package on the list (POST-C-170). `taxonomy_notice` says whether a file made here has been run through MCA's own tool. */
export interface XbrlPackageRow {
  id: string;
  financial_year: string;
  taxonomy_version: string;
  taxonomy_notice: string | null;
  status: string;
  created_at: string;
}

/** Whether a company files Form AOC-4 XBRL for a year. `must_file` null: not settled, and `needed` says what would settle it. */
export interface XbrlClass {
  must_file: boolean | null;
  words: string;
  needed: string[];
  limbs: { key: string; limb: string; words: string; holds: boolean | null; paise: number | null; from_books: boolean }[];
  taxonomy: { annexure: string; words: string; made_here: boolean } | null;
  rule: string | null;
  not_checked: string | null;
  follows_ind_as: boolean | null;
  answers: { listed_or_subsidiary: boolean | null; business: string | null; ind_as_by_choice: boolean | null };
  answered_for: string | null;
  businesses: { value: string; label: string }[];
  capital_from: "books" | "record" | null;
  capital_differs: string | null;
}

/** A package opened: the server's lines for both years, what it asks the CA to state, and what its last check found. */
export interface XbrlPackage extends XbrlPackageRow {
  taxonomy_title: string;
  /** null where the books hold no earlier year. */
  previous_year: string | null;
  lines: { code: string; name: string; label: string; statement: "balance_sheet" | "profit_loss"; is_total: boolean; current_paise: number; previous_paise: number | null }[];
  questions: { key: string; label: string; what: string; years: { when: "current" | "previous"; financial_year: string; part_of_paise: number; paise: number | null }[] }[];
  validation_errors: string[];
  missing_tags: string[];
  not_carried: string;
  may_make_file: boolean;
}

/** What a stored treaty text says about one nature of income (POST-C-119): for the CA to check and record, never withheld from. */
export interface TreatyArticleRead {
  country_code: string;
  country: string;
  nature: string;
  article: string;
  rate_bps: number | null;
  rate_condition: string | null;
  second_rate_bps: number | null;
  second_rate_condition: string | null;
  no_article: boolean;
  note: string;
  /** The day the stored text was read. */
  read_on: string;
}

/**
 * PATCH body for a GST return's status route (services/gst_workspace's
 * UpdateStatusRequest).
 *
 * `ca_approved` is NOT a convenience flag: the backend refuses `ca_approved`
 * and `submitted` outright without it, because CLAUDE.md's rule is that a
 * return only moves on an explicit CA confirmation.
 * `acknowledge_stale` is the deliberate override when the books have moved
 * since the return was computed — it is never defaulted true, since the whole
 * point is that the refusal gets seen.
 * `filed_date` matters because marking a return here can lag the portal by
 * days and the period lock keys on the REAL filing date. It is REQUIRED when
 * `status` is "submitted" (PRE-A-007) and the type says so: the server stamped
 * today when it was left out, so a request to mark a return filed that carries
 * no date is a type error here rather than a wrong date in the lock message.
 * It means nothing on any other status, where nothing has been filed.
 */
type GSTStatusUpdateBase = {
  ca_approved?: boolean;
  acknowledge_stale?: boolean;
  arn?: string;
};
export type GSTStatusUpdate =
  | (GSTStatusUpdateBase & {
      status: "draft" | "validated" | "ca_approved";
      filed_date?: string;
    })
  | (GSTStatusUpdateBase & {
      status: "submitted";
      /** The date the CA filed it on the portal, YYYY-MM-DD, as they typed it. */
      filed_date: string;
    });

/**
 * gst-12 — a PROBABLE pair the 2B reconciliation could not tie together.
 *
 * A suggestion and never a link: `changes_credit` is always false, the bill
 * stays `missing_in_2b` and its credit stays withheld until the CA corrects the
 * document and runs the reconciliation again. The screen shows the sentences
 * the server wrote and decides nothing about which pairs are probable.
 */
export interface ProbableMatch2B {
  grade: "strong" | "possible";
  kind: "supplier_gstin_differs" | "document_number_differs" | "amount_and_date_only";
  evidence: string[];
  action: string;
  changes_credit: false;
  bill_id: string;
  bill_no: string;
  bill_date: string | null;
  bill_supplier_gstin: string;
  book_taxable_paise: number;
  book_tax_paise: number;
  document_section: string;
  document_type: string;
  document_number: string;
  document_date: string | null;
  document_supplier_gstin: string;
  document_supplier_name: string;
  portal_taxable_paise: number;
  portal_tax_paise: number;
  itc_available: string;
}

/** gst-13 — the address of a GSTR-2B document, and nothing else. No amount, no
 *  date and no rate is sent: the server reads them off the stored row and the
 *  file it kept. */
export interface Gstr2bDraftBillRequest {
  client_id: string;
  period: string;
  section: string;
  document_type: string;
  supplier_gstin: string;
  document_number: string;
}

/** gst-13 — what creating the draft answered. */
export interface Gstr2bDraftBill {
  bill: { id: string; bill_no: string; bill_date: string; status: string;
          total_paise: number };
  status: string;
  /** Does the books' own arithmetic reproduce what the supplier filed? */
  agrees_with_2b: boolean;
  /** Every head where it does not, in words. Never corrected, only reported. */
  differences: string[];
  caveats: string[];
}

/**
 * gst-10 — several clients' GSTR-2B files reconciled in one action, each routed
 * to its client by the GSTIN inside it.
 *
 * One row per file, every key always present and null where it does not apply.
 * The server decides the status and writes the reason; the screen shows both
 * and decides nothing about whose a file is.
 */
export type Gstr2bBulkStatus =
  | "reconciled" | "unmatched_gstin" | "ambiguous_gstin"
  | "refused" | "unreadable" | "failed";

export interface Gstr2bBulkResult {
  name: string;
  status: Gstr2bBulkStatus;
  reason: string | null;
  gstin: string;
  period: string | null;
  client_id: string | null;
  client_name: string | null;
  needs_attention: boolean;
  summary: {
    matched_count: number;
    amount_mismatch_count: number;
    missing_in_2b_count: number;
    missing_in_books_count: number;
    itc_at_risk_paise: number;
    itc_blocked_by_2b_paise: number;
    probable_match_count: number;
  } | null;
  problems: string[];
  registration_caveat: string | null;
  /** Set when this file REPLACED an earlier reconciliation of the same month. */
  replaced_earlier: {
    reconciled_at: string | null;
    generated_on: string | null;
    /** How this download stands to the one it replaced (`same`, `newer`, `older`,
     *  `unknown`), decided by the server from the dates the portal generated each. */
    relation?: string;
    /** The server's sentence for that relation. Absent from an older backend,
     *  which the panel reads as "check this is the newer file". */
    note?: string;
  } | null;
}

export interface Gstr2bBulkAnswer {
  results: Gstr2bBulkResult[];
  totals: Record<Gstr2bBulkStatus, number>;
  needs_attention: number;
  /** POST-A-057: the drop this request was recorded under (the next request of
   *  the same drop sends it back), and whether it was recorded. Absent from an
   *  older backend, which the panel reads as "not recorded". */
  drop_id?: string | null;
  recorded?: boolean;
  not_recorded?: string | null;
}

/** One row of a drop read back (POST-A-057): the answer's own row, with
 *  `client_hidden` set when its client is not one the reader can see now
 *  (the client and what was found are then not shown, and `reason` says so). */
export interface Gstr2bBulkDropResult extends Gstr2bBulkResult {
  client_hidden: boolean;
}

export interface Gstr2bBulkDrop {
  id: string;
  created_at: string | null;
  /** Files the record holds. */
  file_count: number;
  /** Files of the drop that reached the server and are NOT in the record, and
   *  the server's sentence for them (null when there are none). */
  unrecorded_files: number;
  unrecorded: string | null;
  totals: Partial<Record<Gstr2bBulkStatus, number>>;
  needs_attention: number;
  results: Gstr2bBulkDropResult[];
}

/** The caller's own latest drops, newest first (POST-A-057). `recorded` false
 *  means the record could not be read, never that there were no drops. */
export interface Gstr2bBulkDrops {
  drops: Gstr2bBulkDrop[];
  limited_to: number;
  more: boolean;
  recorded: boolean;
  not_recorded?: string | null;
  /** What the record cannot hold: files the browser never sent. */
  browser_only: string;
}

/**
 * gst-15 — credit not yet claimed, each row with the date CGST §16(4) takes it
 * away. Read-only. The SERVER holds the rule (`domain/gst/itc_time_bar`, over
 * `correction_window`, the one place that knows the date and its "whichever is
 * earlier"); this is its answer and the screen computes no date.
 */
export type ItcTimeBarStatus = "open" | "closing_soon" | "closed";

export interface ItcTimeBarItem {
  /** A received bill whose credit §16(2)(aa) withholds, a 2B document the
   *  books have no bill for, or a withheld bill the supplier furnished in a
   *  LATER month's 2B, shown as one row (POST-A-062). */
  kind: "withheld_bill" | "not_booked" | "furnished_later";
  closes_on: string;
  days_left: number;
  status: ItcTimeBarStatus;
  financial_year: string;
  shortened_by_annual_return: boolean;
  document_id: string | null;
  label: string;
  supplier: string;
  supplier_gstin?: string;
  document_date: string;
  return_period?: string;
  verdict: string;
  reason: string;
  credit_at_risk_paise: number;
  /** On a `furnished_later` row: the tax the later month's GSTR-2B carries on the bill. */
  furnished_credit_paise?: number;
}

export interface ItcTimeBar {
  as_of: string;
  scanned_financial_years: string[];
  rule: string;
  items: ItcTimeBarItem[];
  by_financial_year: Array<{
    financial_year: string; closes_on: string; days_left: number;
    status: ItcTimeBarStatus; shortened_by_annual_return: boolean;
    count: number; credit_at_risk_paise: number;
  }>;
  /** Months with no GSTR-2B reconciled: nothing in them has been judged. */
  periods_not_reconciled: Array<{
    period: string; financial_year: string; closes_on: string; days_left: number;
    status: ItcTimeBarStatus; shortened_by_annual_return: boolean;
  }>;
  blocked_by_2b_count: number;
  not_assessed_count: number;
  totals: {
    credit_at_risk_paise: number; open_paise: number;
    closing_soon_paise: number; lapsed_paise: number;
  };
  closing_soon_days: number;
  notes: string[];
}

/** SALES-21 — the sales cycle before the tax invoice. */
export interface SalesCycleVocabulary {
  quote_kinds: { value: string; label: string }[];
  quote_statuses: string[];
  order_statuses: string[];
  challan_statuses: string[];
  challan_reasons: { value: string; label: string; is_a_supply: boolean; can_deliver_an_order?: boolean }[];
  goods_kinds: { value: string; label: string }[];
  not_a_tax_invoice: string;
  no_tax_on_a_non_supply: string;
  job_work_keeps_the_rate?: string;
  job_work_exclusion: string;
  rule_55_5_steps: string[];
  copies: { copy: string; legend: string }[];
  itc_04: { decided: boolean; readings: string[]; refusal: string };
}

/** accounting-22 — interest on an overdue customer balance. Shapes only: which invoices
 *  are late, for how many days and what that comes to are the server's. */
export interface LateInterestTerms {
  customer_id: string;
  customer_name: string | null;
  /** Annual rate in basis points. `null` is "nobody has stated one", which is
   *  not the same fact as 0 ("interest is waived"). */
  rate_bps: number | null;
  grace_days: number;
  basis: "due_date" | "invoice_date";
}

export interface LateInterestDocument {
  invoice_id: string;
  invoice_no: string | null;
  invoice_date?: string | null;
  due_date?: string | null;
  outstanding_paise: number;
  status: string;
  counted_from?: string | null;
  start_note?: string | null;
  days_late: number;
  days_charged: number;
  period_from?: string | null;
  period_to?: string | null;
  already_charged_through?: string | null;
  interest_paise: number;
  note?: string | null;
  /** "history": the base on each late day was the balance on that day; "today": today's balance over the whole period. */
  balance_basis?: "history" | "today" | null;
  /** Why this row is on today's balance (its records did not account for what it shows as settled, or could not be read). */
  balance_note?: string | null;
  balance_reason?: "untied" | "unread" | null;
}

export interface LateInterestParty {
  customer_id: string;
  customer_name: string | null;
  terms_set: boolean;
  terms: { rate_bps: number; grace_days: number; basis: string } | null;
  overdue_outstanding_paise: number;
  interest_paise: number;
  documents: LateInterestDocument[];
}

export interface LateInterestStatement {
  convention: { statement: string; day_count: string; as_of: string };
  statutory_reading: { section: string; grade: string; text: string };
  caveats: string[];
}

export interface LateInterestPreview extends LateInterestStatement {
  as_of: string;
  parties: LateInterestParty[];
  totals: {
    interest_paise: number; parties_with_interest: number;
    parties_without_terms: number; overdue_outstanding_paise: number;
  };
  gaps: string[];
}

/** What the interest is prepared on: one sales invoice, or a debit note against each late invoice (POST-B-209). */
export type LateInterestDocumentKind = "invoice" | "debit_note";

export interface LateInterestDrafts extends LateInterestStatement {
  as_of: string;
  drafts: {
    document: LateInterestDocumentKind; id: string; number: string | null; status: string;
    total_paise: number | null; interest_paise: number; gst_rate_bps: number;
    is_interstate: boolean; invoice_nos: string[];
  }[];
  not_drafted: {
    invoice_id: string; invoice_no: string | null; interest_paise: number;
    reason_code: string; reason: string;
  }[];
  failed: { reason: string; invoice_nos: string[] }[];
}

/** accounting-21 — the post-dated cheque register. A MEMORANDUM: nothing here is in the
 *  books until a due cheque is converted, and conversion is an ordinary receipt
 *  or vendor payment made by the server. `state`, `is_due` and `is_stale` are the
 *  server's answers, worked out against the firm's own (IST) day. */
export type PostDatedChequeDirection = "received" | "issued";
export type PostDatedChequeState = "not_due" | "due" | "converted" | "cancelled";

export interface PostDatedCheque {
  id: string;
  direction: PostDatedChequeDirection;
  customer_id: string | null;
  vendor_id: string | null;
  party_name: string | null;
  cheque_no: string;
  cheque_date: string;
  amount_paise: number;
  /** Tax the customer withheld from what this cheque pays (received cheques only). */
  tds_paise: number;
  /** The day the bank returned it, where the receipt or payment it became was recorded as returned. */
  cheque_returned_on: string | null;
  drawee_bank: string | null;
  bank_account_id: string | null;
  allocations: { sales_invoice_id?: string; purchase_bill_id?: string; allocated_paise: number }[];
  status: "held" | "converted" | "cancelled";
  state: PostDatedChequeState;
  is_due: boolean;
  is_stale: boolean;
  stale_note: string | null;
  stale_after: string | null;
  notes: string | null;
  converted_receipt_id: string | null;
  converted_payment_id: string | null;
  cancel_reason: string | null;
  /** Always present; null where the posting would be attributable. */
  posting_account_notice: string | null;
}

export interface PostDatedChequeRegister {
  as_of: string;
  cheques: PostDatedCheque[];
  summary: Record<PostDatedChequeDirection,
    Record<PostDatedChequeState, { count: number; amount_paise: number }>>;
  notes: string[];
  includes_finished: boolean;
}

export interface PostDatedChequeOptions {
  parties: { id: string; name: string | null; gstin: string | null }[];
  bank_accounts: { id: string; name: string }[];
  documents: {
    id: string; number: string | null; date: string | null; due_date: string | null;
    outstanding_paise: number;
  }[];
}

export interface PostDatedChequeConversion {
  cheque: PostDatedCheque;
  document: {
    kind: "receipt" | "payment"; id: string; number: string | null; date: string;
    amount_paise: number; journal_entry_id: string | null; unallocated_paise: number | null;
    posting_account_notice: string | null;
    /** What the TDS register said about the tax a payment withheld. Absent from an older server. */
    tds_notes?: string[];
  };
  stale_note: string | null;
}

export interface PostDatedChequeWrite {
  cheque_no?: string;
  cheque_date?: string;
  amount_paise?: number;
  tds_paise?: number;
  drawee_bank?: string | null;
  bank_account_id?: string | null;
  notes?: string | null;
  allocations?: { sales_invoice_id?: string; purchase_bill_id?: string; allocated_paise: number }[];
}

/** accounting-20 — price lists. A PRE-FILL source for an invoice line's rate and nothing
 *  else: it changes no tax and posts nothing, and an invoice keeps whatever rate it
 *  was given. The browser holds no pricing rule; `resolve` is the server's answer. */
export interface PriceList {
  id: string;
  client_id: string;
  name: string;
  description: string | null;
  is_active: boolean;
}

export interface PriceListItemRow {
  id: string;
  service_catalogue_id: string;
  name: string | null;
  hsn_sac: string | null;
  unit: string | null;
  is_active: boolean | null;
  rate_paise: number;
  /** The catalogue's own rate, beside the list's. null where the catalogue has none. */
  catalogue_rate_paise: number | null;
}

export interface PriceListCustomerRow {
  customer_id: string;
  customer_name: string | null;
  is_active: boolean;
  price_list_id: string | null;
  price_list_name: string | null;
  price_list_archived: boolean;
  customer_group_id: string | null;
  customer_group_name: string | null;
}

/** A GST rate the firm recorded for one of its HSN or SAC codes, from a day and, where it ended, to a day (POST-B-200). */
export interface RecordedHsnRate {
  id: string; gst_rate_pct: number | string; effective_from: string; effective_to: string | null; notes: string | null;
}

/** Customers that share a price list (POST-B-205). */
export interface CustomerGroup { id: string; name: string; price_list_id: string | null }

/** Where a pre-filled rate came from. `none` carries a null rate, never 0. */
export interface ResolvedRate {
  rate_paise: number | null;
  source: "price_list" | "catalogue" | "none";
  price_list_id: string | null;
  price_list_name: string | null;
  note: string | null;
}

export interface PreInvoiceLine {
  description: string;
  hsn_sac?: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_percent: number;
  is_service?: boolean;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  order_line_id?: string | null;
  quantity_is_provisional?: boolean;
}

export interface SalesQuotation {
  id: string;
  kind: string;
  title?: string;
  document_no: string;
  document_date: string;
  valid_until?: string | null;
  status: string;
  customer_id: string;
  customer_name?: string | null;
  taxable_paise: number;
  total_paise: number;
  is_expired: boolean | null;
}

export interface SalesOrder {
  id: string;
  document_no: string;
  document_date: string;
  status: string;
  customer_id: string;
  customer_name?: string | null;
  customer_po_no?: string | null;
  expected_delivery_date?: string | null;
  taxable_paise: number;
  total_paise: number;
}

export interface DeemedSupplyClock {
  applies: boolean;
  statute: string;
  months: number | null;
  sent_on: string | null;
  due_back_by: string | null;
  overdue: boolean | null;
  days_remaining: number | null;
  consequence: string;
  gaps: string[];
}

export interface DeliveryChallan {
  id: string;
  document_no: string;
  document_date: string;
  reason: string;
  reason_label?: string;
  status: string;
  goods_kind?: string | null;
  received_back_on?: string | null;
  consignee_name?: string | null;
  consignee_gstin?: string | null;
  consignee_address?: string | null;
  place_of_supply?: string | null;
  is_inter_state?: boolean;
  taxable_paise: number;
  total_paise: number;
  clock: DeemedSupplyClock;
}

export interface ChallanParticulars {
  challan: DeliveryChallan | null;
  lines: Record<string, unknown>[];
  rule: string;
  reason_label: string;
  particulars: { clause: string; label: string; value: string | null; required: boolean }[];
  missing: string[];
  copies: { copy: string; legend: string }[];
  clock: DeemedSupplyClock;
  rule_55_5: { steps: string[]; gaps: string[] };
  itc_04: { decided: boolean; readings: string[]; refusal: string };
  /** Rule 138(1) on this challan (POST-A-439). Absent only from a server that predates it. */
  eway?: { verdict: "required" | "not_required" | "undetermined"; reason: string; gaps: string[]; consignment_value_paise: number };
  ca_review_required: boolean;
}

/** GST-30 — FORM GST ITC-04 (Rule 45(3)), derived from the job-work challans.
 *  Every figure and every sentence is the server's; quantities are TEXT with
 *  three decimals and are never turned into a number here. */
export interface Itc04Window {
  cadence: string;
  key: string;
  label: string;
  start: string;
  end: string;
  due_date: string;
  table_4_rows?: number;
  table_5a_rows?: number;
  table_5b_rows?: number;
  table_5c_rows?: number;
}

export interface Itc04Reading {
  cadence: string;
  label: string;
  /** True for the one reading the server chose from the recorded turnover; all false when none is recorded. */
  chosen: boolean;
  windows: Itc04Window[];
}

export interface Itc04JobWorker {
  name: string | null;
  gstin: string | null;
  state_code: string | null;
  identified: boolean;
}

export interface Itc04Gap { challan_no: string | null; kind: string; reason: string }

export interface Itc04Table4Row {
  challan_id: string;
  challan_line_id: string;
  job_worker: Itc04JobWorker;
  challan_no: string | null;
  challan_date: string;
  type_of_goods: string | null;
  description: string | null;
  hsn_sac: string | null;
  uqc: string | null;
  quantity: string;
  taxable_value_paise: number;
  igst_rate: string;
  cgst_rate: string;
  sgst_rate: string;
}

/** One row of Table 5: 5A, 5B and 5C have the same shape. `job_worker` is the one the row is about, which on 5B is not the one the goods were sent to. */
export interface Itc04Table5Row {
  /** The lot's own id, which a retraction names; null for a row derived from a whole-challan return (POST-A-418). */
  lot_id?: string | null;
  challan_id: string;
  challan_line_id: string;
  job_worker: Itc04JobWorker;
  original_challan_no: string | null;
  original_challan_date: string;
  job_worker_challan_no: string | null;
  job_worker_challan_date: string | null;
  /** The client's own invoice, on a Table 5C row (goods supplied from the job worker's premises). */
  supply_invoice_no: string | null;
  supply_invoice_date: string | null;
  nature_of_job_work: string | null;
  returned_on: string;
  description: string | null;
  uqc: string | null;
  quantity: string;
  lost_or_wasted_quantity: string;
  derived_from_whole_challan_return: boolean;
}

export interface Itc04Balance {
  challan_id: string;
  challan_no: string | null;
  challan_date: string;
  job_worker: Itc04JobWorker;
  goods_kind: string | null;
  lines: {
    challan_line_id: string;
    description: string | null;
    uqc: string | null;
    sent: string;
    returned: string;
    supplied: string;
    lost_or_wasted: string;
    outstanding: string;
    taxable_value_at_stake_paise: number;
  }[];
  taxable_value_at_stake_paise: number;
  clock: DeemedSupplyClock;
}

export interface Itc04Table5 { title: string; rows: Itc04Table5Row[]; count: number; gaps: Itc04Gap[] }

/** Goods on one challan that CGST s.143(3)/(4) treat as supplied on the day they were sent out, with the tax and interest worked by the server. */
export interface Itc04DeemedSupply {
  challan_id: string;
  challan_no: string | null;
  supplied_on: string;
  last_day_of_the_period: string;
  job_worker: Itc04JobWorker;
  lines: { challan_line_id: string; description: string | null; uqc: string | null; quantity: string;
           taxable_value_paise: number; gst_rate: string; rate_not_held: boolean }[];
  taxable_value_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  tax_paise: number;
  interest_paise: number;
  interest_days: number;
  interest_note: string;
  gaps: string[];
}

export interface Itc04Statement {
  client_id: string;
  financial_year: string;
  as_of: string;
  period: {
    decided: boolean;
    /** The reading Rule 45(3) gives this client, chosen by the server; null when none is. */
    cadence: string | null;
    readings: string[];
    /** Why none is chosen; null when one is. */
    refusal: string | null;
    /** What was read and, when chosen, why this reading. */
    basis: string;
    preceding_year_aato_paise: number | null;
    verified: boolean;
  };
  readings: Itc04Reading[];
  selected_window: Itc04Window | null;
  table_4: { title: string; rows: Itc04Table4Row[]; count: number;
             taxable_value_paise: number; gaps: Itc04Gap[] } | null;
  table_5a: Itc04Table5 | null;
  table_5b: Itc04Table5 | null;
  table_5c: Itc04Table5 | null;
  deemed_supplies: Itc04DeemedSupply[];
  outstanding: Itc04Balance[];
  gaps: string[];
  nothing_is_filed: boolean;
  verified: boolean;
  ca_review_required: boolean;
}

/** One lot coming back from a job worker. Quantities go as numbers parsed by
 *  `lib/money/rupeeInput.parseQuantity`, never by `parseFloat`. */
export interface ChallanReturnBody {
  client_id: string;
  challan_line_id: string;
  returned_on: string;
  quantity_returned: number;
  quantity_lost_or_wasted: number;
  job_worker_challan_no?: string | null;
  job_worker_challan_date?: string | null;
  nature_of_job_work?: string | null;
  lot_kind: LotKind;
  other_worker_name?: string | null;
  other_worker_gstin?: string | null;
  other_worker_state_code?: string | null;
  supply_invoice_no?: string | null;
  supply_invoice_date?: string | null;
  notes?: string | null;
}

/** Which part of ITC-04's Table 5 a lot belongs in: 5A, 5B or 5C. */
export type LotKind = "back_from_the_same_worker" | "back_from_another_worker" | "supplied_from_the_premises";

export interface OrderOpenLine {
  order_line_id: string;
  description: string;
  ordered_qty: string;
  delivered_qty: string;
  invoiced_qty: string;
  undelivered_qty: string;
  unbilled_qty: string;
}

export interface OrderPosition {
  order: SalesOrder | null;
  lines: OrderOpenLine[];
  status_would_be: string;
  /** What a person may do with the order as it stands: the server's statuses and the words on their buttons. */
  moves: OrderMove[];
  gaps: string[];
}

/** One thing a person may do with a sales or purchase order: the status it moves to, the button's words and what follows. */
export interface OrderMove { status: string; label: string; says: string }

/** POST-A-104 — the server's answer to "raise an invoice from this order": the lines still unbilled, each naming the order line it
 *  bills, and the sentences the CA should read first (what is not delivered, what is not carried). */
export interface OrderInvoiceSeedLine {
  description: string;
  hsn_sac: string | null;
  /** As the order's NUMERIC(10,3) holds it, written as text. */
  quantity: string;
  unit: string | null;
  rate_paise: number;
  gst_rate_bps: number | null;
  is_service: boolean | null;
  service_catalogue_id: string | null;
  discount_percent_bps: number | null;
  cess_rate_bps: number | null;
  cess_specific_paise_per_unit: number | null;
  sales_order_line_id: string;
}

/** A client's saved narration for its manual journals (POST-A-093): the id, the words, and when it was saved. */
export interface NarrationTemplate {
  id: string;
  narration: string;
  created_at: string | null;
}

export interface OrderInvoiceSeed {
  order: { id: string; document_no: string | null };
  seed: {
    customer_id: string | null;
    supply_state_code: string | null;
    is_interstate: boolean;
    lines: OrderInvoiceSeedLine[];
  };
  notes: string[];
}

/** PUR-25 — the purchase cycle before the bill. */
export interface PurchaseCycleVocabulary {
  order_statuses: string[];
  order_open_statuses: string[];
  receipt_statuses: string[];
  posts_nothing: string;
  section_16_2_b: string;
  bill_to_ship_to: string;
  msmed_acceptance: string;
  no_tolerance: string;
}

export interface PurchaseOrder {
  id: string;
  document_no: string;
  document_date: string;
  expected_date?: string | null;
  status: string;
  vendor_id: string;
  vendor_name?: string | null;
  taxable_paise: number;
  total_paise: number;
}

export interface GoodsReceipt {
  id: string;
  document_no: string;
  received_on: string;
  status: string;
  order_id?: string | null;
  vendor_id: string;
  vendor_challan_no?: string | null;
  objection_raised_on?: string | null;
  objection_removed_on?: string | null;
  /** The bill a delivery nobody ordered was billed on, where somebody has said. */
  billed_on_bill_id?: string | null;
}

export interface PurchaseOrderOpenLine {
  order_line_id: string;
  description: string;
  ordered_qty: string;
  received_qty: string;
  billed_qty: string;
  unreceived_qty: string;
  unbilled_qty: string;
}

/** Something a person may do with a purchase order as it stands, in the server's words (POST-B-210). */
export type PurchaseOrderMove = OrderMove;

/** What a new bill for an order starts with, and what to read first (POST-B-210). */
export interface OrderBillSeedLine {
  description: string; hsn_sac: string | null; quantity: string; unit: string | null; rate_paise: number; gst_rate_bps: number | null; is_service: boolean;
  service_catalogue_id: string | null; expense_account_id: string | null; itc_eligible: boolean; blocked_credit_reason: string | null;
  cess_rate_bps: number | null; cess_specific_paise_per_unit: number | null; purchase_order_line_id: string;
}
export interface OrderBillSeed { order: { id: string; document_no: string | null; currency: string }; seed: { vendor_id: string | null; lines: OrderBillSeedLine[] }; notes: string[] }

/** What had arrived by a day and was not billed by it, beside what the books hold for that day (POST-B-210). */
export interface NotBilledRow {
  key: string; ordered: boolean; receipt_id: string | null; document_no: string | null; vendor_name: string | null; description: string; unit: string | null;
  received: string; billed: string; unbilled: string; last_received_on: string | null; rate_paise: number | null; currency: string; exchange_rate: string | null;
  amount_paise: number; gap: string | null;
  parts: { goes_to: string; says: string; quantity: string; value_paise: number; blocked_tax_paise: number; account_id: string | null }[];
}
export interface NotBilledRead {
  as_at: string; taken_back_on: string; rows: NotBilledRow[]; total_paise: number; gaps: string[]; notes: string[]; currencies: string[]; days: { as_at: string; runs: string[] }[];
  standing: { total_paise: number; run_no: number; finished: boolean; made_at: string | null } | null;
  changed: string | null; ledgers: { id: string; name: string; code: string | null }[]; said?: string;
}
export interface NotBilledAsked { as_at: string; answers: { key: string; rate_paise?: number | null; account_id?: string | null }[]; rates: Record<string, string> }

export interface PurchaseOrderPosition {
  order: PurchaseOrder | null;
  moves: PurchaseOrderMove[];
  lines: PurchaseOrderOpenLine[];
  status_would_be: string;
  posts_nothing: string;
}

export interface ThreeWayMatchLine {
  bill_line_id: string;
  description: string;
  billed_qty: string;
  billed_rate_paise: number;
  order_line_id: string | null;
  ordered_qty: string | null;
  ordered_rate_paise: number | null;
  received_qty: string | null;
  quantity_difference: string | null;
  rate_difference_paise: number | null;
}

export interface ThreeWayMatch {
  bill_id: string;
  matched: boolean;
  has_order: boolean;
  has_receipt: boolean;
  lines: ThreeWayMatchLine[];
  differences: string[];
  gaps: string[];
  caveats: string[];
  acceptance_date: string | null;
  acceptance_source: string;
  ca_review_required: boolean;
}

/** One of the letters `GET /api/engagement-letters` answers with, as far as a billing schedule needs it. */
export interface SignedLetter {
  id: string;
  client_id: string | null;
  engagement_number: string;
  title: string;
  fee_amount_paise: number;
}

/** The signed engagement letter a fee came from, and the server's sentence when the fee is not the signed one (POST-B-332). */
export interface FeeLetter {
  id: string;
  number: string | null;
  title: string | null;
  fee_paise: number | null;
  difference: string | null;
}

/** A task that repeats (`public.task_recurring_configs`). `assignee_problem` is the server's sentence when the person named will not be given it. */
export interface RecurringTask {
  id: string;
  client_id: string | null;
  client_name: string | null;
  template_id: string | null;
  template_name: string | null;
  title: string | null;
  description: string | null;
  priority: string;
  frequency: string;
  next_due_date: string;
  is_active: boolean;
  assignee_id: string | null;
  assignee_name: string | null;
  assignee_problem: string | null;
}

export interface RecurringTaskBody {
  client_id?: string;
  template_id?: string;
  title: string;
  description?: string | null;
  priority: string;
  frequency: string;
  next_due_date: string;
  assignee_id?: string | null;
  is_active?: boolean;
}

/** A row of `public.fee_engagements`. `status` is migration 108's CHECK,
 *  verbatim — the billing screen used to declare `"Active" | "Paused"`, and
 *  "Paused" is not in it. */
export type FeeEngagementStatus =
  | "Draft" | "Active" | "In Progress" | "Review" | "Completed" | "Closed" | "Inactive";

export interface FeeEngagement {
  id: string;
  client_id: string;
  service_type: string;
  fee_paise: number;
  /** Null where nobody recorded how often the fee is charged. */
  billing_cycle: BillingCycle | null;
  start_date: string;
  end_date?: string | null;
  status: FeeEngagementStatus;
  notes?: string | null;
  letter?: FeeLetter | null;
  /** The billing-rate OVERRIDE for time recorded against this engagement
   *  (practice_management-11), in paise. null is "none" — and 0 is a stated
   *  rate ("these hours bill at nothing"), which is a different thing. */
  billable_rate_paise?: number | null;
}

/** One person's billing rate, as `GET /api/billing/staff-billable-rates` serves
 *  it. `default_billable_rate_paise: null` means nobody has said what an hour of
 *  this person bills at — NOT that it bills at nothing. */
export interface StaffBillableRate {
  user_id: string;
  full_name: string | null;
  role?: string | null;
  is_active?: boolean;
  default_billable_rate_paise: number | null;
}

/** gst-06 — the electronic credit ledger's opening balance for one GSTR-3B window.
 *  Every figure and every sentence is the server's (`domain/gst/credit_ledger.py`):
 *  which source won, whether the balance was KNOWN, and what to do when it was not.
 *  `known: false` has no balance at all, and the return then has no cash figure (POST-A-998). */
export interface CreditBalanceFigures {
  igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number;
  total_paise: number;
}
export type CreditOpeningSource =
  "recorded" | "previous_return" | "not_recorded" | "unreadable";
export interface CreditOpening {
  source: CreditOpeningSource;
  /** The source in the server's own words — the browser holds no vocabulary. */
  label: string;
  known: boolean;
  window_start: string;
  balance: CreditBalanceFigures | null;
  chain: { balance: CreditBalanceFigures; period: string; status: string;
           as_of: string; is_filed: boolean } | null;
  recorded: { balance: CreditBalanceFigures; note: string | null;
              recorded_at: string | null } | null;
  recorded_minus_chain: Record<string, number> | null;
  sentences: string[];
}
/** The block `POST /api/gst/gstr3b/from-books` carries as `credit_ledger`. */
export interface CreditLedgerBlock {
  opening: CreditOpening;
  closing: CreditBalanceFigures | null;
  closing_as_of: string;
  note: string;
}
export interface CreditLedgerOpeningAnswer {
  gstin: string;
  window: { key: string; frequency: string; start: string; end: string;
            months: string[]; label: string };
  opening: CreditOpening;
  return_is_filed?: boolean;
  removed?: boolean;
}
export interface CreditLedgerOpeningWrite {
  client_id: string;
  period: string;
  gstin?: string;
  igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number;
  note?: string;
}

/** POST-C-031 — one of the portal's two running statements as a GSTR-3B's period opens, every figure and sentence the server's
 *  (`domain/gst/portal_statements.py`). `opening` and `closing` are null while the balance is not known: not recorded, never nil. */
export type PortalStatementName = "credit_reclaim" | "reverse_charge";
export interface PortalStatementFigures {
  igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number; total_paise: number;
}
export interface PortalStatementBlock {
  statement: PortalStatementName; name: string; where: string; adds_label: string; uses_label: string;
  source: "recorded" | "carried" | "not_recorded" | "unreadable"; known: boolean; provisional_periods: string[]; sentence: string;
  opening: PortalStatementFigures | null; adds: PortalStatementFigures; uses: PortalStatementFigures; closing: PortalStatementFigures | null;
  short_by: PortalStatementFigures | null; recorded_here: boolean; note: string | null;
}
type RefundHeads = Record<"igst" | "cgst" | "sgst" | "cess", number>;
export interface RefundAsk {
  client_id: string;
  claim: "exports" | "sez" | "inverted";
  /** The month box's own value, YYYY-MM. */
  from_month: string;
  to_month: string;
  gstin?: string;
  take_off_goods_paise: number;
  /** Goods the law gives no refund on (export duty, drawback of central tax); they stay in the total turnover. */
  not_claimed_goods_paise: number;
  /** A head left out is nothing where another is given; all four left out is what the bills say. */
  capital_goods: Partial<RefundHeads>;
  /** The credit on services from before 1 November 2026, which an inverted claim leaves out. Read as `capital_goods` is. */
  services: Partial<RefundHeads>;
  /** The part of the capital goods' credit that counts from April 2027. Read as `capital_goods` is; it has no cess. */
  capital_share: Partial<RefundHeads>;
  rates_bps: number[];
}
export interface RefundWorking {
  claim: RefundAsk["claim"];
  period_words: string;
  rates: { rate_bps: number; taxable_paise: number; tax_paise: number; inverted: boolean }[];
  /** True until the CA has said which rates are inverted; there is no result before that. */
  asks_for_rates: boolean;
  result: {
    claimed_goods_paise: number;
    claimed_services_paise: number;
    adjusted_total_paise: number;
    credit_4c: RefundHeads;
    capital_goods: RefundHeads;
    services: RefundHeads;
    /** True where the claim takes in months whose credit on services is left out. */
    services_apply: boolean;
    capital_share: RefundHeads;
    /** True where the claim reaches a month a sixtieth of the capital goods' credit counts for. */
    capital_goods_count: boolean;
    net_itc: RefundHeads;
    net_itc_total_paise: number;
    refund_by_head: RefundHeads;
    before_tax_payable_paise: number | null;
    tax_payable_paise: number | null;
    refund_paise: number;
  } | null;
  goods: { id: string }[];
  payments: { invoice_id: string }[];
  apply_by?: { day: string | null; why: string };
  to_check: string[];
}

function refundQuery(ask: RefundAsk): string {
  const month = (m: string) => `${m.slice(5, 7)}${m.slice(0, 4)}`;
  const q = new URLSearchParams({ client_id: ask.client_id, claim: ask.claim, from_month: month(ask.from_month), to_month: month(ask.to_month) });
  if (ask.gstin) q.set("gstin", ask.gstin);
  if (ask.take_off_goods_paise) q.set("take_off_goods_paise", String(ask.take_off_goods_paise));
  if (ask.not_claimed_goods_paise) q.set("not_claimed_goods_paise", String(ask.not_claimed_goods_paise));
  for (const [box, heads] of [["capital", ask.capital_goods], ["services", ask.services], ["share", ask.capital_share]] as const) {
    for (const [head, paise] of Object.entries(heads)) q.set(`${box}_${head}_paise`, String(paise));
  }
  for (const bps of ask.rates_bps) q.append("rate_bps", String(bps));
  return q.toString();
}

export interface PortalStatementWrite {
  client_id: string; period: string; gstin?: string; statement: PortalStatementName;
  igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number; note?: string;
}

/** The upload pack for one annual MCA form, as `domain/mca/annual_filing_pack` serves it. */
export interface McaFilingPack {
  form: string; financial_year: string; what: string; period: string; due_date: string | null; due_date_basis: string;
  late_fee: string; penalty: string; who: string; steps: { text: string; source: string }[]; payment: string; registrar: string;
  not_confirmed: string; notes: string[]; ca_review_required: true;
}

export const api = {
  /** The firm's own reading of the DTAA rates it withholds under, per country
   *  and nature of income. Ships empty and is never seeded: India has
   *  agreements with over ninety countries, MFN clauses need their own §90(1)
   *  notification, and a wrong rate too low disallows the whole expenditure
   *  under IT Act §40(a)(i). */
  // The firm's own reading of the state professional-tax notifications
  // (migration 327). FIRM-scoped, not client-scoped, and that is the point:
  // PT is a state levy, so one recorded slab set serves every client of the
  // firm with staff in that state.
  statutoryValues: {
    list: () => request<ApiResp<{
      pt_slabs: PTSlabRow[];
      pt_levying_states: Record<string, string>;
      /** Every State and union territory, by the code payroll keeps. */
      states: Record<string, string>;
      pt_modelled_states: string[];
      pt_recorded_states: string[];
      pt_conflicts: string[];
    }>>("/api/payroll/statutory-values"),
    // The WHOLE set in one call. The bands must start at zero and meet end to
    // start; a per-band call would let a half-recorded state exist between two
    // requests, and a wage in the hole would come out as a silent nil.
    savePtSlabs: (body: {
      state: string; effective_from: string;
      notification_reference: string; notification_date: string;
      bands: Array<{ from_paise: number; to_paise: number | null; amount_paise: number;
                     basis: string; months?: number[] | null }>;
      note?: string | null;
    }) => request<ApiResp<{ state: string; effective_from: string; bands: number }>>(
      "/api/payroll/statutory-values/pt", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/statutory-values/pt">) }),
    removePtSlabs: (state: string, effectiveFrom: string) =>
      request<ApiResp<{ deleted: boolean }>>(
        `/api/payroll/statutory-values/pt?state=${encodeURIComponent(state)}` +
        `&effective_from=${encodeURIComponent(effectiveFrom)}`, { method: "DELETE" }),
  },
  treatyRates: {
    list: () => request<ApiResp<{ rates: TreatyRateRow[]; natures: string[]; articles_read?: TreatyArticleRead[] }>>(
      "/api/tds/treaty-rates"),
    upsert: (body: {
      country_code: string; nature: string; rate_bps?: number | null;
      no_article: boolean; article_ref?: string | null; notes?: string | null;
      rate_condition?: string | null; second_rate_bps?: number | null; second_rate_condition?: string | null;
    }) => request<ApiResp<TreatyRateRow>>("/api/tds/treaty-rates", {
      method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/tds/treaty-rates">),
    }),
    remove: (id: string) => request<ApiResp<{ deleted: string }>>(
      `/api/tds/treaty-rates/${id}`, { method: "DELETE" }),
  },
  /** Firm-level analytics. `rbac("analytics", "read")` on every one, and each
   *  narrows its per-client rows to the caller's assigned book — so these are
   *  safe to render for any role that holds the permission, and a screen that
   *  gated them on Partner would throw that narrowing away. */
  analytics: {
    profitability: (window: AnalyticsWindow, opts?: { byClient?: boolean }) => {
      const q = analyticsWindowQuery(window);
      if (opts?.byClient === false) q.set("include_by_client", "false");
      return request<ApiResp<ProfitabilityPayload>>(
        `/api/analytics/profitability?${q}`);
    },
    revenueVsEffort: (window: AnalyticsWindow) =>
      request<ApiResp<RealizationPayload>>(
        `/api/analytics/revenue-vs-effort?${analyticsWindowQuery(window)}`),
    /* 3c-3. The question `/profitability`'s own list cannot answer: if the
       largest client leaves, what happens. Same two reads, narrowed the same
       way — the other half of one fetch, so the two cannot disagree. */
    concentration: (window: AnalyticsWindow) =>
      request<ApiResp<ConcentrationPayload>>(
        `/api/analytics/concentration?${analyticsWindowQuery(window)}`),
    /* 3c-1/2/4/5, the TAX half of the same question — where a client sits in
       the firm's own distribution of effective tax rate, ITC-to-purchases and
       the rest. It reads `client_period_metrics` (migration 417), which the
       nightly sweep fills, rather than every client's ledger: computing these
       live for one client so it can be compared against fifty is CLAUDE.md's
       reporting rule broken twice over. `client_id` asks where ONE client
       sits; omitting it returns the distribution alone. */
    benchmark: (financialYear?: string, clientId?: string) => {
      const q = new URLSearchParams();
      if (financialYear) q.set("financial_year", financialYear);
      if (clientId) q.set("client_id", clientId);
      const qs = q.toString();
      return request<ApiResp<BenchmarkPayload>>(
        `/api/analytics/benchmark${qs ? `?${qs}` : ""}`);
    },
  },

  hub: {
    /** Every tile, with its figure, in ONE request — fifteen browser fetches
     *  would be fifteen Singapore-to-Mumbai round trips for fifteen numbers.
     *  Omit `clientId` for the firm hub. */
    get: (clientId?: string) =>
      request<ApiResp<HubPayload>>(
        `/api/hub${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`),
    /** Which clients need work on one tile. The firm hub's answer to "7 assets
     *  with depreciation outstanding" — WHICH seven. A tile with no firm-level
     *  worklist answers 422 with the reason. */
    worklist: (tile: string) =>
      request<ApiResp<HubWorklistPayload>>(
        `/api/hub/worklist?tile=${encodeURIComponent(tile)}`),
  },

  relatedParties: {
    /** A client's recorded entity roles, with the entity joined server-side.
     *  There was no endpoint for this at all, which is why the screen showed
     *  "Associated Entities (0)" on every client for ever. */
    roles: (clientId: string) =>
      request<ApiResp<ClientEntityRole[]>>(
        `/api/relationships/roles?client_id=${encodeURIComponent(clientId)}`),
    /** The AS 18 note. Prepare-only — nothing is filed, signed or posted. */
    disclosure: (clientId: string, financialYear: string) =>
      request<ApiResp<RelatedPartyDisclosure>>(
        `/api/relationships/related-party-report?${new URLSearchParams({ client_id: clientId, financial_year: financialYear })}`),
    /** A window of the firm's entity register by name (`{ entities, has_more, limit, max_limit }`; read it with
     *  `lib/lists/readWindow`). The role form used to ask a CA to paste a UUID copied from another screen. */
    entities: (search?: string, limit: number = 200) =>
      request<ApiResp<unknown>>(
        `/api/relationships/entities?limit=${limit}${search ? `&search=${encodeURIComponent(search)}` : ""}`),
    /** A link between two of the register's people or companies, and one recorded by mistake taken off (POST-A-162). */
    addOwnership: (body: Body<"POST /api/relationships/entity-to-entity">) =>
      request<ApiResp<unknown>>("/api/relationships/entity-to-entity", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/relationships/entity-to-entity">) }),
    addLink: (body: Body<"POST /api/relationships/relationships">) =>
      request<ApiResp<unknown>>("/api/relationships/relationships", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/relationships/relationships">) }),
    removeOwnership: (id: string) => request<ApiResp<unknown>>(`/api/relationships/entity-to-entity/${encodeURIComponent(id)}`, { method: "DELETE" }),
    removeLink: (id: string) => request<ApiResp<unknown>>(`/api/relationships/relationships/${encodeURIComponent(id)}`, { method: "DELETE" }),
    addRole: (entityId: string, body: Body<"POST /api/relationships/entities/{entity_id}/roles">) =>
      request<ApiResp<ClientEntityRole>>(
        `/api/relationships/entities/${encodeURIComponent(entityId)}/roles`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/relationships/entities/{entity_id}/roles">) }),
    removeRole: (roleId: string) =>
      request<ApiResp<unknown>>(
        `/api/relationships/roles/${encodeURIComponent(roleId)}`, { method: "DELETE" }),
    /** The people who appear at two clients: one person's, or the firm's, reviewed and not (`status` says which). */
    crossClientMatches: (entityId?: string) =>
      request<ApiResp<CrossClientMatch[]>>(
        `/api/relationships/cross-client-matches${entityId ? `?entity_id=${encodeURIComponent(entityId)}` : "?every=true"}`),
    reviewCrossClientMatch: (matchId: string, isConfirmed: boolean) =>
      request<ApiResp<CrossClientMatch>>(
        `/api/relationships/cross-client-matches/${encodeURIComponent(matchId)}/review`,
        { method: "PATCH", body: JSON.stringify({ is_confirmed: isConfirmed } satisfies Body<"PATCH /api/relationships/cross-client-matches/{match_id}/review">) }),
    detectMatches: () =>
      request<ApiResp<unknown>>("/api/relationships/cross-client-matches/detect", { method: "POST" }),
  },

  /** Scheduled reports (PRE-B-002): what a schedule may hold, who a client's report may go to, and the reports the daily run
   *  PREPARED, which a person opens, sends or puts aside. Nothing is mailed except by `send`, and the server judges the
   *  recipients again when it is pressed. `runs` answers a window (`{ runs, has_more, limit, max_limit }`; read it with
   *  `lib/lists/readWindow`). */
  scheduledReports: {
    kinds: () => request<ApiResp<ScheduledReportKinds>>("/api/scheduled-reports/kinds"),
    recipients: (clientId: string) =>
      request<ApiResp<{ recipients: ScheduledReportRecipient[]; max_recipients: number }>>(
        `/api/scheduled-reports/recipients?client_id=${encodeURIComponent(clientId)}`),
    runs: (limit: number = 100) => request<ApiResp<unknown>>(`/api/scheduled-reports/runs?limit=${limit}`),
    openFile: (runId: string, format: "pdf" | "xlsx") =>
      request<ApiResp<{ url: string; filename: string | null; expires_in: number }>>(
        `/api/scheduled-reports/runs/${encodeURIComponent(runId)}/files/${format}`),
    send: (runId: string) =>
      request<ApiResp<{ status: string; sent_to: string[]; not_reached: string[]; problem: string | null }>>(
        `/api/scheduled-reports/runs/${encodeURIComponent(runId)}/send`, { method: "POST", body: JSON.stringify({} satisfies Body<"POST /api/scheduled-reports/runs/{run_id}/send">) }),
    dismiss: (runId: string) =>
      request<ApiResp<{ status: string }>>(
        `/api/scheduled-reports/runs/${encodeURIComponent(runId)}/dismiss`, { method: "POST" }),
    /** The schedules themselves, written by the server only: the client, the report, the frequency, the day and every recipient
     *  are judged before a schedule is made, and one is switched on only where the daily run would prepare it. */
    schedules: () => request<ApiResp<{ schedules: ScheduledReportSchedule[] }>>("/api/scheduled-reports/schedules"),
    createSchedule: (body: {
      client_id: string; report_type: string; frequency: string; day_of_month: number; recipients: string[];
    }) => request<ApiResp<ScheduledReportSchedule>>("/api/scheduled-reports/schedules",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/scheduled-reports/schedules">) }),
    switchSchedule: (scheduleId: string, isActive: boolean) =>
      request<ApiResp<ScheduledReportSchedule>>(`/api/scheduled-reports/schedules/${encodeURIComponent(scheduleId)}`,
        { method: "PATCH", body: JSON.stringify({ is_active: isActive } satisfies Body<"PATCH /api/scheduled-reports/schedules/{schedule_id}">) }),
    deleteSchedule: (scheduleId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(`/api/scheduled-reports/schedules/${encodeURIComponent(scheduleId)}`,
        { method: "DELETE" }),
  },

  clients: {
    /** The caller's OWN clients: `rbac("client","read")` plus
     *  `effective_client_ids`, so an Executive or Reviewer gets the ones they
     *  are assigned to. Read straight from PostgREST the SELECT policy is
     *  firm-scoped with no assignment test, which is why the client switcher
     *  goes through here. Typed rather than `{}` so a caller is not free to
     *  read a field the endpoint does not serve. */
    list: () => request<ApiResp<{ clients: ClientSummary[]; total: number }>>("/api/clients"),
    getWorkspace: (id: string) => request(`/api/clients/${id}`),
    create: (body: Body<"POST /api/clients">) => request("/api/clients", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/clients">) }),
    update: (id: string, body: Body<"PATCH /api/clients/{client_id}">) => request(`/api/clients/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/clients/{client_id}">) }),
    archive: (id: string) => request(`/api/clients/${id}/archive`, { method: "POST" }),
    restore: (id: string) => request(`/api/clients/${id}/restore`, { method: "POST" }),
    permanentDelete: (id: string) => request(`/api/clients/${id}`, { method: "DELETE" }),
  },
  // ── FEE ENGAGEMENTS (G2) ───────────────────────────────────────────────
  //
  // This namespace did not exist, and nothing under `apps/web` mentioned
  // `/api/engagements`, so all seven endpoints of `routers/engagements.py`
  // were unreachable from the product. The billing screen INSERTed and
  // SELECTed `fee_engagements` straight over PostgREST instead, which means
  // `rbac()` never ran and — this is the half that mattered — `POST
  // /{id}/transition`, which validates against the server's own state machine and
  // writes both `audit_log` and the client timeline, had never been called.
  // An engagement was created `Active` and could never change.
  //
  // The screen's own TypeScript said `status: "Active" | "Paused"`, and
  // "Paused" is not a status `fee_engagements` can hold: migration 108's CHECK
  // allows Draft, Active, In Progress, Review, Completed, Closed and Inactive
  // and nothing else. So the one status the type offered besides Active was
  // one the database would have refused.
  engagements: {
    list: (params?: { client_id?: string; status?: string }) => {
      const q = new URLSearchParams();
      if (params?.client_id) q.set("client_id", params.client_id);
      if (params?.status) q.set("status", params.status);
      const qs = q.toString();
      return request<ApiResp<{ engagements: FeeEngagement[]; total: number }>>(
        `/api/engagements${qs ? `?${qs}` : ""}`);
    },
    create: (body: {
      client_id: string; service_type: string; fee_paise: number;
      billing_cycle: string; start_date: string; status?: string;
      notes?: string | null;
    }) => request<ApiResp<{ engagement: FeeEngagement }>>("/api/engagements", {
      method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/engagements">),
    }),
    update: (id: string, body: Body<"PATCH /api/engagements/{engagement_id}">) =>
      request<ApiResp<{ engagement: FeeEngagement }>>(`/api/engagements/${id}`, {
        method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/engagements/{engagement_id}">),
      }),
    // The billing-rate OVERRIDE for time recorded against this engagement
    // (practice_management-11). Its own door because PATCH drops every null, so
    // an override set once could never be taken off again; `null` clears it and
    // 0 is a stated rate.
    setBillableRate: (id: string, billableRatePaise: number | null) =>
      request<ApiResp<{ engagement_id: string; billable_rate_paise: number | null }>>(
        `/api/engagements/${id}/billable-rate`, {
          method: "PUT", body: JSON.stringify({ billable_rate_paise: billableRatePaise } satisfies Body<"PUT /api/engagements/{engagement_id}/billable-rate">),
        }),
    /** Every engagement the caller can see with its hour and fee budget, what of each its time entries have used and whether it
     *  has reached its alert level (POST-B-325). Use is worked out by the server on this read. */
    budgets: () => request<ApiResp<{ budgets: EngagementBudget[]; total: number }>>("/api/engagements/budgets"),
    /** Set or clear an engagement's budget: minutes, paise and a percentage, each null to clear. */
    setBudget: (id: string, body: { budget_minutes: number | null; budget_fee_paise: number | null; budget_alert_percent: number | null }) =>
      request<ApiResp<{ engagement_id: string; budget_minutes: number | null; budget_fee_paise: number | null; budget_alert_percent: number | null }>>(
        `/api/engagements/${encodeURIComponent(id)}/budget`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/engagements/{engagement_id}/budget">) }),
  },
  compliance: {
    // Recording that a calendar obligation was filed — and, for a GST return,
    // closing its period.
    //
    // GST-14. /gst used to write filing_status / filed_date / arn_number
    // straight into compliance_calendar over PostgREST, single-row and bulk.
    // rbac() never ran, gst_filing_record_service.record_filing never ran, and
    // public.filings — the ONLY table journal_period_lock_reason (migration
    // 266) reads — stayed empty. A return marked filed from the tracker did
    // NOT lock its period, so the books could still move under a return
    // already at the portal, while the client GST workspace showed the same
    // return as a draft.
    /** Every obligation one firm-level tracker lists (POST-A-208, POST-B-326): `gst` = GSTR-1, GSTR-3B and GSTR-9, `itr` = the income-tax
     *  return, each row with its client's name (and GSTIN, or PAN and entity type) under `clients`. The one deadline list, the obligations
     *  Deadlines shows; `filing_status` is filed, na or pending, derived by the server from the obligation's state. The server reads every
     *  page and narrows to the caller's clients. */
    trackerRows: (family: "gst" | "itr") => request<ApiResp<Array<Record<string, unknown>>>>(
      `/api/compliance/calendar/tracker?family=${family}`),
    /** Add one return to the deadline list as an ordinary obligation, not started (POST-A-208, POST-B-326). Never created filed: `markFiled`
     *  records that, through the obligation's own door. A second for the same client, return and period start is a 409 in a sentence. */
    addCalendarEntry: (body: {
      client_id: string;
      compliance_type: "GSTR1" | "GSTR3B" | "GSTR9" | "ITR";
      period_start: string;
      period_end: string;
      due_date: string;
      /** The ITR form the CA picked: the obligation's kind is the bare "ITR". */
      notes?: string | null;
    }) => request<ApiResp<Record<string, unknown>>>("/api/compliance/calendar", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/compliance/calendar">) }),
    markFiled: (recordId: string, body: { filed_date: string; arn?: string | null }) =>
      request<ApiResp<MarkFiledResult>>(
        `/api/compliance/calendar/${encodeURIComponent(recordId)}/filed`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/compliance/calendar/{record_id}/filed">) }),
    /** Every GST due date for one period, from services/compliance_engine.py —
     *  the single source CLAUDE.md names for every date in this product. The
     *  method existed and nothing called it, while app/gst/page.tsx computed
     *  its own; that copy had GSTR-9 a year late for January, February and
     *  March, because it read the calendar year off the period and a financial
     *  year is April to March. */
    /** Every statutory deposit one payroll month gives rise to, and the four
     *  TDS return dates of its financial year — from services/compliance_engine.py,
     *  the single source CLAUDE.md names for every date in this product.
     *
     *  The same story as calculateDueDates below, one subsystem over (PAY-19).
     *  Two payroll calendars built their own lists in the browser: both
     *  INVENTED a monthly Professional Tax row dated the last day of the month
     *  and labelled with Maharashtra's rule for every client — the engine
     *  deliberately has no PT date, because it is per state and this app models
     *  four states of twenty-two — and both OMITTED the ESI deposit (the 15th)
     *  and the salary TDS deposit (the 7th, 30 April for March), which are the
     *  two that attract interest. */
    payrollDepositDueDates: (year: number, month: number) =>
      request<ApiResp<PayrollDepositDueDates>>(
        `/api/compliance/payroll-deposit-due-dates?year=${year}&month=${month}`),
    /** The same, for a whole financial year — the firm payroll report's
     *  calendar is twelve months wide and would otherwise make twelve calls. */
    payrollDepositDueDatesForFy: (financialYear: string) =>
      request<ApiResp<PayrollDepositDueDates_FY>>(
        `/api/compliance/payroll-deposit-due-dates/fy?financial_year=${encodeURIComponent(financialYear)}`),
    calculateDueDates: (year: number, month: number) =>
      request<ApiResp<GstDueDates>>(
        `/api/compliance/due-dates/calculate?year=${year}&month=${month}`),
    /** The next statutory dates of the firm's year, nearest first, for the home page (POST-A-635). Built on the server from the
     *  dates in force; a row whose date depends on a client's facts says which case it shows in `one_case`. */
    statutoryCalendar: (limit = 6) =>
      request<ApiResp<StatutoryCalendar>>(`/api/compliance/statutory-calendar?limit=${limit}`),
    /** When the §44AB audit report and the return that follows it are due.
     *
     *  TWO DATES, A MONTH APART: Explanation (ii) to §44AB makes the report's
     *  "specified date" one month BEFORE the §139(1) date — 30 September and
     *  31 October. The Tax Audit Tracker used to state "Due: 30 November" as a
     *  hardcoded string, wrong against both, and unfixable by any backend
     *  change because no backend was involved (IT-12). */
    taxAuditDueDates: (financialYear: string) =>
      request<ApiResp<TaxAuditDueDates>>(
        `/api/compliance/tax-audit-due-dates?financial_year=${encodeURIComponent(financialYear)}`),
  },
  incomeTax: {
    /** The firm's income-tax notices the caller reaches, or one client's: the ones a CA typed and the ones the AI read, from the one register
     *  of notices (POST-B-123). */
    notices: (clientId?: string) =>
      request<ApiResp<{ notices: IncomeTaxNotice[] }>>(`/api/income-tax/notices${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`),
    recordNotice: (body: IncomeTaxNoticeTyped) =>
      request<ApiResp<{ notice: IncomeTaxNotice & { task_created: boolean; task_wanted: boolean } }>>("/api/income-tax/notices", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/income-tax/notices">) }),
    setNoticeStatus: (noticeId: string, status: IncomeTaxNoticeStatus) =>
      request<ApiResp<{ notice: IncomeTaxNotice & { response_task_open: boolean } }>>(`/api/income-tax/notices/${noticeId}`, { method: "PATCH", body: JSON.stringify({ status } satisfies Body<"PATCH /api/income-tax/notices/{notice_id}">) }),
    removeNotice: (noticeId: string) =>
      request<ApiResp<{ deleted: boolean; documents_left_behind: number; response_task_open: boolean }>>(`/api/income-tax/notices/${noticeId}`, { method: "DELETE" }),
    /** File the notice's own document (`slot` "notice") or the reply to it ("response") against a tax notice. The server
     *  stores the file, names it and writes the path onto the notice; multipart, so the browser sets the boundary. */
    attachToNotice: async (noticeId: string, slot: "notice" | "response", file: File, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const form = new FormData();
      form.append("file", file);
      form.append("slot", slot);
      const res = await uploadForm(`${BASE_URL}/api/income-tax/notices/${noticeId}/attachment`, token, form, onProgress);
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<ApiResp<{ slot: string; storage_path: string }>>(res, "write");
    },
    /** A signed link to a notice's document or its reply, minted now. */
    noticeAttachmentUrl: (noticeId: string, slot: "notice" | "response") =>
      request<ApiResp<{ download_url: string; expires_in_seconds: number }>>(
        `/api/income-tax/notices/${noticeId}/attachment-url?slot=${slot}`),
    /** Does §44AB require an audit? Asked, never decided here — the browser
     *  copy of the thresholds (lib/income-tax/taxAuditThresholds.ts) is
     *  deleted, and with it the rule that read the nature of the activity off
     *  the amount.
     *
     *  The three cash figures are optional together: the proviso to §44AB(a)
     *  reads the clause as ₹10 crore only where cash receipts AND cash
     *  payments are each within 5% of their own aggregate, and the payments
     *  side has its own denominator that turnover cannot supply. Send none of
     *  them and the base figure applies, which is the safe direction. */
    /** GET /api/income-tax/regime-election — §115BAC(6) with Rule 21AGA.
     *
     *  What choosing the old regime actually REQUIRES, which is not the same
     *  question as which regime produces less tax. A client WITH business or
     *  professional income must file Form 10-IEA by the §139(1) due date and
     *  gets one return journey for life; a client without files in the return
     *  and may choose afresh every year.
     *
     *  With a client named, the earlier years come from the client's own record
     *  (`regime_elections`, POST-B-130), and the answer carries that record and
     *  the years that can be added. Without one they are repeated `prior`
     *  parameters (`2024-25:withdrew`). None at all is answered as
     *  `history_unknown`, a different answer from "the option is available". */
    regimeElection: (q: {
      wants_old_regime: boolean;
      has_business_income: boolean;
      financial_year: string;
      form_10iea_filed_on?: string;
      is_audit?: boolean;
      has_transfer_pricing_report?: boolean;
      business_income_ceased?: boolean;
      prior?: string[];
      client_id?: string;
    }) => {
      const p = new URLSearchParams({
        wants_old_regime: String(q.wants_old_regime),
        has_business_income: String(q.has_business_income),
        financial_year: q.financial_year,
      });
      if (q.form_10iea_filed_on) p.set("form_10iea_filed_on", q.form_10iea_filed_on);
      if (q.is_audit) p.set("is_audit", "true");
      if (q.has_transfer_pricing_report) p.set("has_transfer_pricing_report", "true");
      if (q.business_income_ceased) p.set("business_income_ceased", "true");
      for (const one of q.prior ?? []) p.append("prior", one);
      if (q.client_id) p.set("client_id", q.client_id);
      return request<ApiResp<RegimeElectionAnswer>>(`/api/income-tax/regime-election?${p.toString()}`);
    },
    /** Record what a client did about the regime option in one year, or replace what was recorded for it. Files nothing. */
    recordRegimeElection: (body: Body<"PUT /api/income-tax/regime-election">) => request<ApiResp<RegimeElectionRecord>>("/api/income-tax/regime-election", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/income-tax/regime-election">) }),
    removeRegimeElection: (client_id: string, financial_year: string) =>
      request<ApiResp<RegimeElectionRecord>>(
        `/api/income-tax/regime-election?${new URLSearchParams({ client_id, financial_year })}`, { method: "DELETE" }),
    taxAuditApplicability: (q: {
      nature: "business" | "profession";
      turnover_paise: number;
      financial_year?: string;
      cash_receipts_paise?: number;
      cash_payments_paise?: number;
      total_payments_paise?: number;
      is_company?: boolean;
      /** Whether profits are declared on the presumptive basis; omitted means not stated (POST-A-720). */
      declares_presumptive?: boolean;
      /** The presumptive-income limbs (POST-A-611): the regime and the three facts, each omitted when not stated. */
      presumptive_regime?: string;
      claims_lower?: boolean;
      income_exceeds_exemption?: boolean;
      opted_out_within_five_years?: boolean;
    }) => {
      const p = new URLSearchParams({
        nature: q.nature,
        turnover_paise: String(q.turnover_paise),
      });
      if (q.financial_year) p.set("financial_year", q.financial_year);
      if (q.cash_receipts_paise != null) p.set("cash_receipts_paise", String(q.cash_receipts_paise));
      if (q.cash_payments_paise != null) p.set("cash_payments_paise", String(q.cash_payments_paise));
      if (q.total_payments_paise != null) p.set("total_payments_paise", String(q.total_payments_paise));
      if (q.is_company) p.set("is_company", "true");
      if (q.declares_presumptive != null) p.set("declares_presumptive", String(q.declares_presumptive));
      if (q.presumptive_regime) p.set("presumptive_regime", q.presumptive_regime);
      if (q.claims_lower != null) p.set("claims_lower", String(q.claims_lower));
      if (q.income_exceeds_exemption != null) p.set("income_exceeds_exemption", String(q.income_exceeds_exemption));
      if (q.opted_out_within_five_years != null) p.set("opted_out_within_five_years", String(q.opted_out_within_five_years));
      return request<ApiResp<TaxAuditApplicability>>(
        `/api/income-tax/tax-audit/applicability?${p.toString()}`);
    },
    /** The §43B(h) working for one client and one previous year.
     *
     *  Derived from purchase_bills, their payment allocations and
     *  vendors.msme_status — the screen renders it and computes nothing. The
     *  browser used to hold the whole rule and read a hand-keyed side table
     *  (PUR-15). */
    /** `bankRateBps` is the RBI Bank Rate over the delay, which MSMED §16
     *  charges THREE TIMES. It is the CA's own figure — nothing here holds it —
     *  and omitting it still returns the §16 working with the charge refused
     *  and named, rather than a nil that reads as "nothing is owed". */
    msme43bh: (client_id: string, fy: string, bankRateBps?: number, bankRateSinceBps?: number) =>
      request<ApiResp<MSME43BHWorking>>(
        `/api/income-tax/msme-43bh?client_id=${encodeURIComponent(client_id)}` +
        `&fy=${encodeURIComponent(fy)}` +
        (bankRateBps === undefined ? "" : `&bank_rate_bps=${bankRateBps}`) +
        (bankRateSinceBps === undefined ? "" : `&bank_rate_since_bps=${bankRateSinceBps}`)),
    /** A saved computation as the sheet a client approves (POST-A-068). */
    computationSheet: (snapshotId: string, format: "pdf" | "xlsx") =>
      downloadFile(`/api/itr/snapshots/${encodeURIComponent(snapshotId)}/sheet?format=${format}`, `computation.${format}`),
    /** State what an earlier return disallowed on a carried-over bill; null takes the statement back. */
    stateEarlierDisallowance: (body: { client_id: string; bill_id: string; disallowed_paise: number | null }) =>
      request<ApiResp<{ bill_id: string; disallowed_paise: number | null }>>(
        "/api/income-tax/msme-43bh/carried-over", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/income-tax/msme-43bh/carried-over">) }),
    /** The same working as a server-made PDF or spreadsheet (POST-B-171), headed by the practice and the client. */
    msme43bhExport: (client_id: string, fy: string, format: "pdf" | "xlsx", bankRateBps?: number, bankRateSinceBps?: number) =>
      downloadFile(
        `/api/income-tax/msme-43bh/export?client_id=${encodeURIComponent(client_id)}&fy=${encodeURIComponent(fy)}&format=${format}` +
        (bankRateBps === undefined ? "" : `&bank_rate_bps=${bankRateBps}`) +
        (bankRateSinceBps === undefined ? "" : `&bank_rate_since_bps=${bankRateSinceBps}`),
        `msme-43bh-${fy}.${format}`),
    /** The Form 3CD register for one client and one previous year.
     *
     *  `nature` (business|profession) is needed only to resolve clause 8 —
     *  never inferred from turnover — and `bankRateBps` only for clause 22's
     *  MSMED §16 interest. Both are optional; the clauses that need them are
     *  simply named unresolved without them. */
    form3cd: (client_id: string, fy: string, opts?: {
      nature?: "business" | "profession";
      bankRateBps?: number;
      bankRateSinceBps?: number;
    }) => {
      const p = new URLSearchParams({ client_id, fy });
      if (opts?.nature) p.set("nature", opts.nature);
      if (opts?.bankRateBps !== undefined) p.set("bank_rate_bps", String(opts.bankRateBps));
      if (opts?.bankRateSinceBps !== undefined) p.set("bank_rate_since_bps", String(opts.bankRateSinceBps));
      return request<ApiResp<Form3cdRegister>>(`/api/income-tax/form-3cd?${p.toString()}`);
    },
    /** The register above as a printable working paper (PDF) or a spreadsheet, built by the server from the same function the
     *  register's own read calls, so the file is what the screen shows. It carries what is SAVED on the register. A working paper,
     *  not the portal's Form 3CD, and nothing is filed. A refusal is a thrown `API error 422: {"detail": …}`; read it with
     *  `exportErrorMessage`. */
    form3cdWorkingPaper: (client_id: string, fy: string, format: "pdf" | "xlsx", opts?: {
      nature?: "business" | "profession";
      bankRateBps?: number;
      bankRateSinceBps?: number;
    }) => {
      const p = new URLSearchParams({ client_id, fy, format });
      if (opts?.nature) p.set("nature", opts.nature);
      if (opts?.bankRateBps !== undefined) p.set("bank_rate_bps", String(opts.bankRateBps));
      if (opts?.bankRateSinceBps !== undefined) p.set("bank_rate_since_bps", String(opts.bankRateSinceBps));
      return downloadFile(`/api/income-tax/form-3cd/export?${p.toString()}`, `form-3cd-working-paper-${fy}.${format}`);
    },
    /** What is recorded for clause 40's ratios, and the ledgers that may be marked (POST-A-750). */
    clause40Setup: (client_id: string) =>
      request<ApiResp<Clause40Setup>>(`/api/income-tax/form-3cd/clause-40?${new URLSearchParams({ client_id })}`),
    /** What the client's business is, or null to take it back. */
    recordClause40Concern: (body: Body<"PUT /api/income-tax/form-3cd/clause-40">) =>
      request<ApiResp<Clause40Setup>>("/api/income-tax/form-3cd/clause-40", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/income-tax/form-3cd/clause-40">) }),
    /** Mark one ledger as a part of the cost of making goods, or null to take the mark away. */
    recordClause40Ledger: (body: Body<"PUT /api/income-tax/form-3cd/clause-40/ledger">) =>
      request<ApiResp<Clause40Setup>>("/api/income-tax/form-3cd/clause-40/ledger", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/income-tax/form-3cd/clause-40/ledger">) }),
    /** Record the CA's own answer for a clause this product does not derive.
     *  A code that IS derivable is stored but never rendered in its place —
     *  the GET only reads a manual entry for a code it could not resolve. */
    saveForm3cdManualClauses: (client_id: string, fy: string, body: {
      clauses: Record<string, unknown>;
      status?: "draft" | "review" | "finalised";
    }) =>
      request<ApiResp<{ clauses_json: Record<string, unknown>; status: string }>>(
        `/api/income-tax/form-3cd?client_id=${encodeURIComponent(client_id)}&fy=${encodeURIComponent(fy)}`,
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/income-tax/form-3cd">) }),
  },
  /** The batch bill upload and its review queue (POST-B-083): each file is read in the background into a DRAFT bill. */
  billUploads: {
    upload: async (form: FormData, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const res = await uploadForm(`${BASE_URL}/api/purchase-bills/uploads`, token, form, onProgress);
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<UntypedJson>(res, "write");
    },
    list: (clientId: string) => request<ApiResp<{ items: BillUploadItem[]; waiting: BillUploadWaiting }>>(`/api/purchase-bills/uploads?${new URLSearchParams({ client_id: clientId })}`),
    pickVendor: (itemId: string, vendorId: string) => request<ApiResp<BillUploadItem>>(
      `/api/purchase-bills/uploads/${encodeURIComponent(itemId)}/vendor`, { method: "POST", body: JSON.stringify({ vendor_id: vendorId } satisfies Body<"POST /api/purchase-bills/uploads/{item_id}/vendor">) }),
    readAgain: (itemId: string) => request<ApiResp<BillUploadItem>>(
      `/api/purchase-bills/uploads/${encodeURIComponent(itemId)}/read-again`, { method: "POST" }),
    /** A person's answer about a bill that looks already entered: another bill (its draft is made), or the same one (it is set aside). */
    differentBill: (itemId: string) => request<ApiResp<BillUploadItem>>(
      `/api/purchase-bills/uploads/${encodeURIComponent(itemId)}/different-bill`, { method: "POST" }),
    sameBill: (itemId: string) => request<ApiResp<BillUploadItem>>(
      `/api/purchase-bills/uploads/${encodeURIComponent(itemId)}/same-bill`, { method: "POST" }),
  },
  /** A client's documents: the vault, the Documents tab and the files shared to the portal (`/api/client-documents`).
   *  The server stores the file, names it, bounds it and writes the record; the browser holds neither the bucket nor the table. */
  /** A client accepts a stored PDF from a link (POST-A-202): ask (the link is shown once), list, withdraw, the signed copy. */
  documentAcceptance: {
    ask: (documentId: string, body: { recipient_name: string; days: number }) =>
      request<ApiResp<{ request: DocumentAcceptanceRequest; link: string | null; note: string }>>(
        `/api/document-acceptance/documents/${encodeURIComponent(documentId)}`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/document-acceptance/documents/{document_id}">) }),
    list: (documentId: string) =>
      request<ApiResp<{ requests: DocumentAcceptanceRequest[] }>>(`/api/document-acceptance/documents/${encodeURIComponent(documentId)}`),
    withdraw: (requestId: string) =>
      request<ApiResp<DocumentAcceptanceRequest>>(`/api/document-acceptance/${encodeURIComponent(requestId)}/withdraw`, { method: "POST" }),
    signedCopy: (requestId: string) =>
      request<ApiResp<{ url: string | null }>>(`/api/document-acceptance/${encodeURIComponent(requestId)}/signed-copy`),
  },
  /** The papers kept behind a record (POST-A-736). Every answer is the whole list as it now stands. */
  keptDocuments: {
    of: (kind: PaperKind, recordId: string) => request<ApiResp<RecordPapers>>(PAPER_ROUTES[kind].papers(recordId)),
    keep: (kind: PaperKind, recordId: string, paper: KeptDocument) =>
      request<ApiResp<RecordPapers>>(PAPER_ROUTES[kind].papers(recordId),
        { method: "POST", body: JSON.stringify(paper satisfies Body<`POST /api/kept-documents/${PaperKind}/{record_id}`>) }),
    takeOff: (kind: PaperKind, recordId: string, paper: KeptDocument) =>
      request<ApiResp<RecordPapers>>(PAPER_ROUTES[kind].takeOff(recordId), { method: "POST",
        body: JSON.stringify({ url: paper.url ?? null, document_id: paper.document_id ?? null } satisfies Body<`POST /api/kept-documents/${PaperKind}/{record_id}/remove`>) }),
  },
  clientDocuments: {
    /** Newest first. `withLinks` signs a link for every document in one request (the vault shows them all). */
    list: (clientId: string, withLinks = false) =>
      request<ApiResp<ClientDocumentList>>(
        `/api/client-documents?client_id=${encodeURIComponent(clientId)}${withLinks ? "&with_links=true" : ""}`),
    /** Multipart, so the browser sets the boundary and Content-Type is not ours to send. Throws the server's sentence. */
    upload: async (form: FormData, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const res = await uploadForm(`${BASE_URL}/api/client-documents/upload`, token, form, onProgress);
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<ApiResp<{ document: ClientDocumentRow; same_file_as?: SameFile[] }>>(res, "write");
    },
    /** Every document of every client the caller reaches, newest first (the practice's Documents page, POST-B-303). */
    all: () => request<ApiResp<ClientDocumentList>>("/api/client-documents/all"),
    /** A signed link, minted now. */
    downloadUrl: (docId: string) =>
      request<ApiResp<{ download_url: string; expires_in_seconds: number }>>(`/api/client-documents/${docId}/download-url`),
    /** Delete a document (Partner only). Since POST-B-017 it is kept, with who deleted it and when, and a Partner can restore it;
     *  the file is not removed. Throws the server's sentence when nothing was deleted. */
    remove: (docId: string) =>
      request<ApiResp<{ deleted: boolean; restorable?: boolean }>>(`/api/client-documents/${docId}`, { method: "DELETE" }),
    /** The client's deleted documents, most recently deleted first (Partner only: the permission a delete asks). */
    deleted: (clientId: string) =>
      request<ApiResp<{ documents: DeletedClientDocumentRow[]; returned: number }>>(
        `/api/client-documents/deleted?client_id=${encodeURIComponent(clientId)}`),
    /** Restore a deleted document: it is live again in every list and, where it was shared, in the client's portal. */
    restore: (docId: string) =>
      request<ApiResp<{ restored: boolean }>>(`/api/client-documents/${docId}/restore`, { method: "POST" }),
    /** Rename, move, retype or re-year a document; the server makes the change to every live version of it (POST-A-203). */
    update: (docId: string, details: ClientDocumentDetails) =>
      request<ApiResp<{ document: ClientDocumentRow; versions_changed: number }>>(`/api/client-documents/${docId}`, {
        method: "PATCH", body: JSON.stringify(details satisfies Body<"PATCH /api/client-documents/{doc_id}">),
      }),
    /** The six built-in types and the firm's own. */
    types: () => request<ApiResp<{ built_in: string[]; firm_types: ClientDocumentType[] }>>(`/api/client-documents/types`),
    addType: (name: string) =>
      request<ApiResp<{ type: ClientDocumentType }>>(`/api/client-documents/types`, { method: "POST", body: JSON.stringify({ name } satisfies Body<"POST /api/client-documents/types">) }),
    removeType: (typeId: string) =>
      request<ApiResp<{ removed: ClientDocumentType }>>(`/api/client-documents/types/${encodeURIComponent(typeId)}`, { method: "DELETE" }),
  },
  /** A firm's automatic reminders to clients about open document requests (POST-B-322). */
  clientReminders: {
    overview: () => request<ApiResp<ClientRemindersOverview>>("/api/client-reminders"),
    saveRule: (rule: { automatic_on: boolean; chase_every_days: number; chase_at_most: number; message: string | null;
      deadline_kinds: string[]; deadline_days_before: number[]; deadline_message: string | null }) =>
      request<ApiResp<{ firm_id: string; rule: ClientReminderRule }>>("/api/client-reminders/rule", {
        method: "PUT", body: JSON.stringify(rule satisfies Body<"PUT /api/client-reminders/rule">),
      }),
  },
  /** The Tax Audit tracker (POST-B-014). The server asks the approver rule, the dates and the one-audit-per-year rule, and an
   *  audit that becomes filed closes the calendar's Tax Audit obligation; `obligation` says what became of it. */
  taxAudits: {
    list: (financialYear: string) =>
      request<ApiResp<{ audits: unknown[] }>>(`/api/income-tax/tax-audits?financial_year=${encodeURIComponent(financialYear)}`),
    existing: (clientId: string, financialYear: string) =>
      request<ApiResp<{ audit: unknown | null }>>(
        `/api/income-tax/tax-audits/existing?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(financialYear)}`),
    create: (body: TaxAuditSave & { client_id: string; financial_year: string }) =>
      request<ApiResp<{ audit: unknown; obligation: ObligationOutcome | null }>>("/api/income-tax/tax-audits",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/income-tax/tax-audits">) }),
    update: (auditId: string, body: TaxAuditSave) =>
      request<ApiResp<{ audit: unknown; obligation: ObligationOutcome | null }>>(
        `/api/income-tax/tax-audits/${encodeURIComponent(auditId)}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/income-tax/tax-audits/{audit_id}">) }),
  },
  /** A client's loans and fixed deposits (POST-B-014): listed for the clients the caller reaches and recorded by the server. */
  loansAndDeposits: {
    loans: () => request<ApiResp<{ loans: unknown[] }>>("/api/accounting/loans"),
    deposits: () => request<ApiResp<{ deposits: unknown[] }>>("/api/accounting/fixed-deposits"),
    /** A loan's repayment schedule, kept or worked out by the server (POST-B-240). */
    schedule: (loanId: string) => request<ApiResp<unknown>>(`/api/accounting/loans/${encodeURIComponent(loanId)}/schedule`),
    keepSchedule: (loanId: string, body: Body<"PUT /api/accounting/loans/{loan_id}/schedule">) =>
      request<ApiResp<unknown>>(`/api/accounting/loans/${encodeURIComponent(loanId)}/schedule`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/accounting/loans/{loan_id}/schedule">) }),
    removeSchedule: (loanId: string) => request<ApiResp<unknown>>(`/api/accounting/loans/${encodeURIComponent(loanId)}/schedule`, { method: "DELETE" }),
    atTheYearEnd: (clientId: string, financialYear: string) =>
      request<ApiResp<unknown>>(`/api/accounting/loans/year-end?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(financialYear)}`),
    recordLoan: (body: Body<"POST /api/accounting/loans">) =>
      request<ApiResp<{ loan: unknown }>>("/api/accounting/loans", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/accounting/loans">) }),
    /** What the deposit's own terms give, by the rule the record is made with; a 422 names the term still needed. */
    depositMaturity: (p: { principal_paise: number; annual_rate_bps: number; start_date: string; maturity_date: string; interest_terms: string;
      compounding_months: number | null; days_left_terms: string | null }) => {
      const q = new URLSearchParams();
      for (const [k, v] of Object.entries(p)) if (v !== null) q.set(k, String(v));
      return request<ApiResp<{ maturity_amount_paise: number; whole_periods: number; days_left: number; worked: string }>>(
        `/api/accounting/fixed-deposits/maturity?${q.toString()}`);
    },
    recordDeposit: (body: Body<"POST /api/accounting/fixed-deposits">) =>
      request<ApiResp<{ deposit: unknown }>>("/api/accounting/fixed-deposits", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/accounting/fixed-deposits">) }),
  },
  /** A client's saved Section 80 plan, one per client and financial year (POST-B-014). */
  taxPlanning: {
    get: (clientId: string, financialYear: string) =>
      request<ApiResp<{ plan: unknown | null }>>(
        `/api/income-tax/tax-planning?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(financialYear)}`),
    save: (body: Body<"PUT /api/income-tax/tax-planning">) =>
      request<ApiResp<{ plan: { id: string } }>>("/api/income-tax/tax-planning", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/income-tax/tax-planning">) }),
  },
  assistant: {
    /** With a client, the chat is kept on the server (POST-A-677): pass its `conversation_id`, or none to start one. */
    ask: (body: Body<"POST /api/assistant">) =>
      request("/api/assistant", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/assistant">) }),
    /** The invoice on a draft card worked out again after a change (POST-B-087): the server's figures, no AI, nothing written. */
    draftFigures: (body: Body<"POST /api/assistant/draft-figures">) => request<ApiResp<unknown>>("/api/assistant/draft-figures", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/assistant/draft-figures">) }),
  },
  tasks: {
    list: (params?: { client_id?: string; status?: string; assigned_to?: string; kanban?: boolean }) => {
      const q = new URLSearchParams(params as Record<string, string>).toString();
      return request(`/api/tasks${q ? `?${q}` : ""}`);
    },
    kanban: () => request("/api/tasks?kanban=true"),
    create: (body: Body<"POST /api/tasks">) => request("/api/tasks", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/tasks">) }),
    update: (id: string, body: Body<"PATCH /api/tasks/{task_id}">) => request(`/api/tasks/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/tasks/{task_id}">) }),
    /** Delete a task. A task still linked to a reminder or a compliance record is refused (409) with a sentence that says so. */
    delete: (id: string) => request(`/api/tasks/${id}`, { method: "DELETE" }),
    /** Which status a task may move to from each status: the server's machine, so a screen offers only moves it accepts. */
    transitions: () => request("/api/tasks/transitions"),
  },
  /** Tasks that repeat (POST-B-334): the server makes each one on the day it falls due, and says when the person named will not be given it. */
  recurringTasks: {
    list: () => request<ApiResp<{ configs: RecurringTask[]; total: number }>>("/api/task-recurring"),
    create: (body: RecurringTaskBody) =>
      request<ApiResp<{ config: RecurringTask }>>("/api/task-recurring", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/task-recurring">) }),
    /** A field left out is kept; `null` takes away the description or the person. */
    update: (id: string, body: Body<"PUT /api/task-recurring/{config_id}">) =>
      request<ApiResp<{ config: RecurringTask | null }>>(`/api/task-recurring/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/task-recurring/{config_id}">) }),
    delete: (id: string) => request<ApiResp<{ deleted: boolean }>>(`/api/task-recurring/${encodeURIComponent(id)}`, { method: "DELETE" }),
    /** Make whatever has fallen due now, for the clients the caller may open. The nightly run does the same. */
    makeDue: () => request<ApiResp<{ generated: number }>>("/api/task-recurring/generate", { method: "POST" }),
  },
  timeline: {
    /** Record an event on a client's activity feed AS THE SIGNED-IN PERSON. The firm and the actor are the server's to
     *  set (POST-A-228): there is deliberately no field here for either. */
    write: (body: Body<"POST /api/timeline/events">) => request("/api/timeline/events", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/timeline/events">) }),
    /** Pin or unpin an event through the server (POST-A-619): it asks the person's permission and the client's scope, where
     *  the feed used to write `is_pinned` over PostgREST. */
    pin: (eventId: string, pinned: boolean) =>
      request<ApiResp<{ id: string; is_pinned: boolean }>>(`/api/timeline/events/${encodeURIComponent(eventId)}/pin`, {
        method: "PATCH", body: JSON.stringify({ pinned } satisfies Body<"PATCH /api/timeline/events/{event_id}/pin">),
      }),
  },
  /** POST-B-324: the central list of due-date extensions, as a firm reads it. */
  dueDateExtensions: {
    list: (includeWithdrawn = false) =>
      request<ApiResp<{ rows: DueDateExtension[]; total: number }>>(
        `/api/due-date-extensions${includeWithdrawn ? "?include_withdrawn=true" : ""}`),
  },
  team: {
    list: () => request("/api/team"),
    /** The names and roles of the firm's people, for every member of staff (POST-A-924): read through `lib/data/tasks.getTeamMembers`. */
    people: () => request<ApiResp<{ people: Array<{
      id: string; auth_user_id?: string | null; full_name: string; role?: string; is_active: boolean; removed: boolean; can_be_given_work: boolean;
    }> }>>("/api/team/people"),
    /** POST-B-344: each member's work for a financial year, counted by the server for the caller's own clients. */
    performance: (financialYear: string) =>
      request<ApiResp<TeamPerformance>>(`/api/team/performance?${new URLSearchParams({ financial_year: financialYear })}`),
    /** The filings counted late on each member's clients, each with the fee and interest the delay cost (POST-B-344). */
    lateFilings: (financialYear: string) =>
      request<ApiResp<LateFilings>>(`/api/team/performance/late-filings?${new URLSearchParams({ financial_year: financialYear })}`),
    /** Every member's appraisal for a year (POST-A-589), for whoever may manage the team. */
    appraisals: (financialYear: string) =>
      request<ApiResp<{ financial_year: string; appraisals: TeamAppraisal[]; payroll_note: string }>>(
        `/api/team/appraisals?${new URLSearchParams({ financial_year: financialYear })}`),
    /** What carrying this member's increment into the firm's own payroll would do, and doing it (POST-A-589). */
    incrementPlan: (memberId: string, financialYear: string) =>
      request<ApiResp<IncrementPlan>>(`/api/payroll/increments/${encodeURIComponent(memberId)}?${new URLSearchParams({ financial_year: financialYear })}`),
    carryIncrement: (memberId: string, financialYear: string) =>
      request<ApiResp<{ revision_id: string }>>(`/api/payroll/increments/${encodeURIComponent(memberId)}`,
        { method: "POST", body: JSON.stringify({ financial_year: financialYear } satisfies Body<"POST /api/payroll/increments/{member_id}">) }),
    /** The signed-in person's own appraisals, every year, newest first. */
    myAppraisals: () => request<ApiResp<{ appraisals: TeamAppraisal[]; payroll_note: string }>>("/api/team/appraisals/mine"),
    /** Record or change one member's appraisal for a year. */
    saveAppraisal: (memberId: string, financialYear: string, body: {
      rating: number; notes: string | null; increment_monthly_paise: number | null; increment_effective_from: string | null;
    }) => request<ApiResp<{ appraisal: TeamAppraisal }>>(
      `/api/team/appraisals/${encodeURIComponent(memberId)}?${new URLSearchParams({ financial_year: financialYear })}`,
      { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/team/appraisals/{member_id}">) }),
  },
  mca: {
    // ADT-1 / AOC-4 / MGT-7 across the caller's clients, counted from each
    // company's REAL last_agm_date. The calendar built these in the browser off
    // an assumed 30 September AGM, a day early on both — see the endpoint's
    // docstring. A company with no AGM date recorded comes back in
    // `without_agm_date` rather than being given a plausible one.
    firmCalendar: () => request("/api/mca-workspace/calendar/firm"),
    /** How an annual form is filed with the Registrar (POST-A-476): `domain/mca/annual_filing_pack`, every sentence the server's. */
    annualFilingPack: (form: string, financialYear: string) => request<ApiResp<McaFilingPack>>(
      `/api/mca-workspace/annual-filing-pack?form=${encodeURIComponent(form)}&financial_year=${encodeURIComponent(financialYear)}`),
    /** The client's active companies and the years the compliance calendar holds the form's obligation open in, for a new filing
     *  (POST-A-291). Read the answer with `lib/mca/filingChoices.readFilingChoices`. */
    filingChoices: (clientId: string, formType: string) => request<ApiResp<unknown>>(
      `/api/mca-workspace/filing-choices?client_id=${encodeURIComponent(clientId)}&form_type=${encodeURIComponent(formType)}`),
    /**
     * Create an MCA filing through the route the client tab uses (POST-A-442), which asks `mca:write` and the client's access,
     * checks the company is the client's, stores the category the Annual and Event tabs list by, and writes the audit event. The
     * firm-level form used to insert the row straight into `mca_filings`. A filing is created Not started or Overdue, never
     * Filed: that is `setFilingStatus`. A refusal is an error status, which this client throws with the server's sentence.
     */
    createFiling: (body: {
      client_id: string;
      company_id?: string | null;
      form_type: string;
      financial_year?: string | null;
      period?: string | null;
      due_date: string;
      /** The CIN as typed, read only where no company named holds one of its own. */
      cin?: string | null;
      status?: "not_started" | "overdue";
      description?: string | null;
    }) => request<ApiResp<Record<string, unknown>>>("/api/mca-workspace/filings", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/mca-workspace/filings">) }),
    /**
     * Record an MCA filing's status through the route that asks `mca:approve` (Manager and above) for "filed" and
     * the CA's explicit confirmation (POST-A-225). The screen used to write `status: "filed"` with the SRN and date
     * straight into `mca_filings`, so an Executive could record a statutory filing as done, the confirmation and
     * the audit event never ran, and the date was whatever the page supplied. The route answers a refusal with an
     * error status since POST-A-033, which `request` throws with the server's sentence.
     *
     * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records a filing the CA made on MCA21, it files nothing.
     */
    setFilingStatus: (filingId: string, body: {
      status: "not_started" | "in_progress" | "filed" | "overdue";
      ca_approved?: boolean;
      srn?: string;
      /** The date the CA filed it on MCA21, YYYY-MM-DD, as they typed it. */
      filing_date?: string;
    }) => request<ApiResp<Record<string, unknown>>>(
      `/api/mca-workspace/filings/${encodeURIComponent(filingId)}/status`,
      { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/mca-workspace/filings/{filing_id}/status">) }),
  },
  accounting: {
    accounts: () => request("/api/accounting/accounts"),
    /** Add an imported chart to the firm's shared chart in one statement (POST-A-619): codes already held are skipped and
     *  counted, a code given twice is refused before anything is written. */
    importAccounts: (accounts: Body<"POST /api/accounting/accounts/import">["accounts"]) =>
      request<ApiResp<{ inserted: number; attempted: number; skipped: number }>>("/api/accounting/accounts/import", {
        method: "POST", body: JSON.stringify({ accounts } satisfies Body<"POST /api/accounting/accounts/import">),
      }),
    // `client_id` is a QUERY param on the backend (POST /api/accounting/accounts),
    // never part of the body — omitting it creates a firm-level account every
    // client shares, which is the right default for nothing a CA types from a
    // client's own Chart of Accounts screen.
    createAccount: (data: Body<"POST /api/accounting/accounts">, clientId?: string) => request(
      `/api/accounting/accounts${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`,
      { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/accounting/accounts">) }),
    /** The accounts this client used most recently on a manual journal (`journal`) or a bill line (`bill`), newest first: ids
     *  only, for the top of the account picker (POST-A-155). */
    recentJournalAccounts: (clientId: string) =>
      request<ApiResp<RecentParties>>(`/api/accounting/accounts/recent?${new URLSearchParams({ client_id: clientId, used_on: "journal" })}`),
    /** The two accounts whose lines can name somebody and, with a kind, the client's customers or suppliers (POST-B-180). */
    journalParties: (clientId: string, kind?: "customer" | "vendor") =>
      request<ApiResp<JournalParties>>(`/api/accounting/journal-parties?${new URLSearchParams({ client_id: clientId, ...(kind ? { kind } : {}) })}`),
    /** The open invoices or bills a line for this party can settle (POST-B-186). */
    journalPartyDocuments: (clientId: string, kind: "customer" | "vendor", partyId: string) =>
      request<ApiResp<JournalPartyDocuments>>(
        `/api/accounting/journal-parties/${encodeURIComponent(partyId)}/open-documents?${new URLSearchParams({ client_id: clientId, kind })}`),
    recentBillAccounts: (clientId: string) =>
      request<ApiResp<RecentParties>>(`/api/accounting/accounts/recent?${new URLSearchParams({ client_id: clientId, used_on: "bill" })}`),
    updateAccount: (id: string, data: Body<"PATCH /api/accounting/accounts/{account_id}">) => request(`/api/accounting/accounts/${id}`, { method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/accounting/accounts/{account_id}">) }),
    /** What the product posts by itself and the practice's ledger it finds for each (POST-B-174). */
    ledgerUses: () => request<ApiResp<LedgerUse[]>>("/api/accounting/ledger-uses"),
    sayWhatALedgerIsFor: (key: string, accountId: string) =>
      request<ApiResp<LedgerUse[]>>("/api/accounting/ledger-uses", { method: "PUT", body: JSON.stringify({ key, account_id: accountId } satisfies Body<"PUT /api/accounting/ledger-uses">) }),
    /** The Day Book: every POSTED entry of one client in a period, one page of it, newest first by default
     *  (POST-A-091). The page is cut in the database and the PDF and Excel files read the same function, so
     *  the screen and the file cannot disagree. */
    dayBook: (clientId: string, opts: { start?: string; end?: string; limit?: number; offset?: number;
                                        newestFirst?: boolean; source?: string } = {}) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (opts.start) q.set("start_date", opts.start);
      if (opts.end) q.set("end_date", opts.end);
      if (opts.limit !== undefined) q.set("limit", String(opts.limit));
      if (opts.offset !== undefined) q.set("offset", String(opts.offset));
      if (opts.newestFirst !== undefined) q.set("newest_first", String(opts.newestFirst));
      // One kind of document (POST-A-707): the server lists and adds up only its entries.
      if (opts.source) q.set("source", opts.source);
      return request<ApiResp<DayBookPage>>(`/api/accounting/day-book?${q.toString()}`);
    },
    // The Schedule III captions a mapping may be set to, served by the module
    // that does the classifying. The mapping screen used to carry its own
    // hardcoded list, which had drifted in both directions — it offered five
    // captions the engine could not honour, and spelled five others
    // differently, which is how nine live mappings were being discarded.
    scheduleIiiCaptions: () => request("/api/accounting/schedule-iii/captions"),
    /** The loans screen's EMI calculator: worked on the server in exact decimal arithmetic (POST-A-266). A guide; nothing stores it. */
    emi: (principalPaise: number, annualRateBps: number, months: number) =>
      request<ApiResp<{ emi_paise: number; principal_paise: number; annual_rate_bps: number; months: number; basis: string }>>(
        `/api/accounting/emi?${new URLSearchParams({ principal_paise: String(principalPaise), annual_rate_bps: String(annualRateBps), months: String(months) })}`),
    // GET /api/accounting/journal (a date-windowed LIST across every entry) is
    // retired (apex-sales-purchases-01) — it read mock data only, in every
    // deployment, and this helper's one caller (six document-view drawers'
    // journal drill-through) now calls getJournalEntry below with the
    // document's own journal_entry_id instead of searching a date window.
    /** `saveKey`: the editor's key (POST-B-279), so a second press after a lost answer posts no second journal. */
    createJournalEntry: (data: Body<"POST /api/accounting/journal">, saveKey?: string) => request("/api/accounting/journal", {
      method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/accounting/journal">), ...(saveKey ? { headers: { "Idempotency-Key": saveKey } } : {}) }),
    /** A spreadsheet of journals, payments, receipts and contras, posted voucher
     *  by voucher through the one posting kernel (accounting-17). `status` is required
     *  and has no default — `posted` goes on the books now, `draft` stays off
     *  them. Send a few vouchers per call: each post is several round trips and
     *  the browser gives up at 45 seconds without retrying. */
    importVouchers: (body: {
      client_id: string;
      status: "draft" | "posted";
      legs: VoucherImportLeg[];
      dry_run?: boolean;
    }) => request<ApiResp<VoucherImportResult>>("/api/accounting/vouchers/import",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/accounting/vouchers/import">) }),
    /* ACC-13, migration 418. Cost centres are a DIMENSION on a journal line —
       they change no figure, no total and no statutory output — so they live
       under their own prefix rather than on /api/accounting, which is the
       ledger. A line's `cost_centre_id` travels on the ordinary journal
       payload; these are the master and the departmental result. */
    costCentres: (clientId: string, includeRetired = false) =>
      request<ApiResp<CostCentreListPayload>>(
        `/api/cost-centres?client_id=${encodeURIComponent(clientId)}` +
        (includeRetired ? "&include_retired=true" : "")),
    createCostCentre: (data: Body<"POST /api/cost-centres">) =>
      request<ApiResp<CostCentre>>("/api/cost-centres",
        { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/cost-centres">) }),
    updateCostCentre: (centreId: string, clientId: string, data: Body<"PATCH /api/cost-centres/{centre_id}">) =>
      request<ApiResp<CostCentre>>(
        `/api/cost-centres/${encodeURIComponent(centreId)}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/cost-centres/{centre_id}">) }),
    costCentreAllocation: (clientId: string, financialYear: string) =>
      request<ApiResp<CostCentreAllocationPayload>>(
        `/api/cost-centres/allocation?client_id=${encodeURIComponent(clientId)}` +
        `&financial_year=${encodeURIComponent(financialYear)}`),
    // One entry with its lines, plus whether it may still be edited. `editable`
    // and `lock_reason` are resolved by the same database function the write
    // path enforces with (journal_period_lock_reason, migration 266), so the
    // editor cannot show "open" for a period the ledger will refuse.
    getJournalEntry: (id: string) =>
      request<ApiResp<Data<"GET /api/accounting/journal/{entry_id}">>>(`/api/accounting/journal/${id}`),
    // Correct an entry, draft or posted. A POSTED entry must send its FULL set
    // of lines — the backend rewrites them wholesale inside edit_posted_journal
    // rather than diffing, so a partial line list would silently drop legs.
    updateJournalEntry: (id: string, data: Body<"PATCH /api/accounting/journal/{entry_id}">) =>
      request<ApiResp<JournalEntryDetail>>(`/api/accounting/journal/${id}`, {
        method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/accounting/journal/{entry_id}">),
      }),
    ledger: (params: Record<string, string>) => request<ApiResp<Data<"GET /api/accounting/ledger">>>(`/api/accounting/ledger?${new URLSearchParams(params)}`),
    /** Who a control account is owed BY, or owed TO (ACC-13's other half).
     *  The ledger names the DOCUMENT behind each row (ACC-22); this names the
     *  PARTY behind the account. `client_id` is required — a breakdown
     *  spanning several clients would sum parties across unrelated books. */
    ledgerParties: (params: { client_id: string; account_id: string; as_of?: string }) =>
      request<ApiResp<PartyBreakdownPayload>>(
        `/api/accounting/ledger/parties?${new URLSearchParams(
          Object.entries(params).filter(([, v]) => v) as [string, string][])}`),
    // The basis this client's statements open on, and what the server says of this client on cash (POST-B-187).
    reportBasis: (clientId: string) => request<ApiResp<ReportBasisDefault>>(`/api/accounting/report-basis?client_id=${encodeURIComponent(clientId)}`),
    setReportBasis: (clientId: string, basis: "accrual" | "cash") =>
      request<ApiResp<ReportBasisDefault>>("/api/accounting/report-basis", { method: "PUT", body: JSON.stringify({ client_id: clientId, basis } satisfies Body<"PUT /api/accounting/report-basis">) }),
    trialBalance: (params?: Record<string, string>) => request<ApiResp<Data<"GET /api/accounting/trial-balance">>>(`/api/accounting/trial-balance${params ? "?" + new URLSearchParams(params) : ""}`),
    // Bring an imported trial balance into a client's ledger as one balanced
    // opening journal. `preview: true` validates and returns totals without
    // writing anything, so the wizard can show what is wrong before committing.
    // Amounts are integer paise; the backend refuses an unbalanced trial balance.
    importTrialBalance: (data: {
      client_id: string;
      rows: { account_name: string; account_type: string;
              debit_paise: number; credit_paise: number; account_code?: string | null }[];
      opening_date?: string | null;
      preview?: boolean;
    }) => request<ApiResp<{
      posted?: boolean; reason?: string; journal_entry_id?: string;
      opening_date?: string; accounts?: number; adjustment_lines?: number;
      total_debit_paise?: number; total_credit_paise?: number;
      valid?: boolean; rows?: number;
    }>>("/api/accounting/trial-balance/import", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/accounting/trial-balance/import">) }),
    // First/last posted entry dates — what "All Time" resolves to on the
    // reporting screens, so a period split by month/quarter covers the books
    // rather than the 1900–2999 placeholder.
    ledgerSpan: (params?: Record<string, string>) => request(`/api/accounting/ledger-span${params ? "?" + new URLSearchParams(params) : ""}`),
    profitLoss: (params?: Record<string, string>) => request<ApiResp<Data<"GET /api/accounting/profit-loss">>>(`/api/accounting/profit-loss${params ? "?" + new URLSearchParams(params) : ""}`),
    balanceSheet: (params?: Record<string, string>) => request<ApiResp<Data<"GET /api/accounting/balance-sheet">>>(`/api/accounting/balance-sheet${params ? "?" + new URLSearchParams(params) : ""}`),
    scheduleIii: (params?: Record<string, string>) => request(`/api/accounting/schedule-iii${params ? "?" + new URLSearchParams(params) : ""}`),
    /** Record which standards a client's statements follow (POST-B-342). The Schedule III report itself says what is recorded. */
    recordFramework: (data: { client_id: string; framework: "as" | "ind_as" | null; ind_as_from_fy: string | null }) =>
      request<ApiResp<AccountingFramework>>("/api/accounting/framework", { method: "PUT", body: JSON.stringify(data satisfies Body<"PUT /api/accounting/framework">) }),
    /** What is recorded of a company's shares for its earnings per share in one year, and the year before (POST-C-151). */
    equityShares: (clientId: string, fy: string) =>
      request<ApiResp<EquitySharesView>>(`/api/accounting/equity-shares?${new URLSearchParams({ client_id: clientId, fy })}`),
    /** Record them, or take them back with `facts: null`. */
    recordEquityShares: (data: { client_id: string; fy: string; facts: EquityShareFacts | null }) =>
      request<ApiResp<EquitySharesView>>("/api/accounting/equity-shares", { method: "PUT", body: JSON.stringify(data satisfies Body<"PUT /api/accounting/equity-shares">) }),
    /**
     * PUBLISH ONE STATEMENT TO A CLIENT'S PORTAL.
     *
     * The screen used to do both privileged writes itself — upload the workbook
     * to Supabase Storage and insert into `shared_reports` over PostgREST — so
     * `rbac()` ran on neither, and what it publishes is a client's P&L, Balance
     * Sheet or Trial Balance to that client's own portal. Both writes are the
     * server's now; the browser still BUILDS the workbook, which is formatting
     * of figures the server already computed.
     *
     * `report_id` is this screen's own id (pl / bs / trial). What the table
     * calls it is resolved in `domain/reporting/shared_report.py`, so the
     * browser cannot post a value the CHECK refuses — which is exactly what
     * made the Trial Balance button fail for as long as it existed.
     */
    /** A signed link to a report shared to a client's portal, minted now (the browser no longer signs it). */
    sharedReportUrl: (sharedReportId: string) =>
      request<ApiResp<{ download_url: string; expires_in_seconds: number }>>(
        `/api/accounting/shared-reports/${sharedReportId}/download-url`),
    shareReport: async (form: FormData, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      // No Content-Type — the browser sets the multipart boundary.
      const res = await uploadForm(`${BASE_URL}/api/accounting/shared-reports`, token, form, onProgress);
      // A 422 is a sentence written for the CA (an unknown report, an empty or
      // oversized workbook), so surface it rather than the status line.
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<UntypedJson>(res, "write");
    },
    /**
     * The Schedule III ageing schedules — the notes to the balance sheet added
     * by MCA Notification G.S.R. 207(E) of 24 March 2021. Twenty-four figures,
     * computed by public.schedule_iii_ageing (migration 303) rather than by
     * shipping every open document to the client. Division I row sets; the two
     * tables have DIFFERENT columns, so read them off `buckets` rather than
     * assuming one shape.
     */
    /** A client's sales register (its invoices) or purchase register (its bills) for a financial year, summed by the server per
     *  month, per customer or supplier and in all (POST-A-681, migration 820). */
    /** A partnership firm's, an LLP's or a proprietorship's final accounts in the practice layout (POST-B-173). A company is
     *  refused with a sentence: its statements are the Schedule III ones. */
    finalAccounts: (clientId: string, fy: string) => {
      const q = new URLSearchParams({ client_id: clientId, fy });
      return request<ApiResp<FinalAccounts>>(`/api/accounting/final-accounts?${q}`);
    },
    documentRegister: (kind: "sales" | "purchases", clientId: string, fy: string) => {
      const q = new URLSearchParams({ client_id: clientId, fy });
      return request<ApiResp<DocumentRegister>>(`/api/accounting/registers/${kind}?${q}`);
    },
    scheduleIiiAgeing: (clientId: string, asOf?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (asOf) q.set("as_of", asOf);
      return request<ApiResp<AgeingSchedule>>(`/api/accounting/schedule-iii/ageing?${q}`);
    },
    /**
     * Record the disputed / doubtful / MSMED classification the note needs.
     * Manager+ server-side: the MSMED one is a judgement with a tax consequence
     * under IT Act s.43B(h), not a display preference. Send msme_status: null to
     * put a vendor back into the unclassified gap.
     */
    classifyForAgeing: (body: AgeingClassifyBody) =>
      request<ApiResp<{ target: string; target_id: string; set: Record<string, unknown> }>>(
        "/api/accounting/schedule-iii/ageing/classify",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/accounting/schedule-iii/ageing/classify">) }),
    /**
     * Record — or withdraw — the review that lets the unbilled-dues disclosure
     * be printed at all. Marking accounts says "these hold unbilled dues"; only
     * this says "and there are no others", which is what the note claims and
     * what makes a nil printable.
     */
    reviewUnbilledDues: (body: { client_id: string; reviewed: boolean; note?: string | null }) =>
      request<ApiResp<{ reviewed: boolean; reviewed_on: string | null; note: string | null }>>(
        "/api/accounting/schedule-iii/ageing/unbilled-review",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/accounting/schedule-iii/ageing/unbilled-review">) }),
    /**
     * The eleven Schedule III ratios (Division I item (xii)). Both years are
     * computed server-side, so the 25% variance test the statute requires is a
     * fact rather than something the CA re-derives.
     */
    /**
     * Budget versus actuals for one client-year. The ACTUALS come from
     * `account_period_balances` server-side — one bucket read covering all
     * four quarters. The screen used to compute them itself with four unpaged
     * reads of `journal_lines`, which PostgREST truncates at ~1000 rows
     * without saying so, and it did that across every client at once (ACC-06).
     * `client_id` is required: the buckets are per client.
     */
    budgets: (clientId: string, fy?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (fy) q.set("fy", fy);
      return request<ApiResp<BudgetVsActuals>>(`/api/accounting/budgets?${q}`);
    },
    /**
     * Record or clear one account's budget. `budget_paise: null` DELETES it —
     * "not budgeted" and "budgeted at nil" are different statements and only
     * the second produces a variance.
     */
    saveBudget: (body: {
      client_id: string; fy: string; account_id: string; budget_paise: number | null;
    }) => request<ApiResp<{ account_id: string; fy: string; budget_paise: number | null }>>(
      "/api/accounting/budgets", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/accounting/budgets">) }),
    scheduleIiiRatios: (clientId: string, fy?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (fy) q.set("fy", fy);
      return request<ApiResp<ScheduleIiiRatioNote>>(`/api/accounting/schedule-iii/ratios?${q}`);
    },
    /** Record why a ratio moved more than 25%. `explanation: null` clears it. */
    saveRatioExplanation: (body: {
      client_id: string; fy: string; ratio_key: string; explanation: string | null;
    }) => request<ApiResp<{ fy: string; ratio_key: string; explanation: string | null }>>(
      "/api/accounting/schedule-iii/ratios/explanation",
      { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/accounting/schedule-iii/ratios/explanation">) }),
    /**
     * The principal repaid on long-term borrowings during the year — the one
     * figure Debt Service Coverage needs that the ledger cannot supply, because
     * the movement in the borrowing balance is drawdowns less repayments.
     * `null` puts the ratio back into its gap; 0 is a real answer.
     */
    saveRatioInputs: (body: {
      client_id: string; fy: string; principal_repaid_paise: number | null;
    }) => request<ApiResp<{ fy: string; principal_repaid_paise: number | null }>>(
      "/api/accounting/schedule-iii/ratios/inputs",
      { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/accounting/schedule-iii/ratios/inputs">) }),
    /**
     * Several financial years of Schedule III captions and item (xii) ratios
     * side by side. One backend call for the whole window: the service reads
     * the client's buckets once and projects every year from them, so ten years
     * costs what one costs. Asking for the years one at a time would undo that.
     */
    scheduleIiiTrend: (clientId: string, years?: number, toFy?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (years) q.set("years", String(years));
      if (toFy) q.set("to_fy", toFy);
      return request<ApiResp<MultiYearTrend>>(`/api/accounting/schedule-iii/trend?${q}`);
    },
    cashFlow: (params?: Record<string, string>) => request<ApiResp<Data<"GET /api/accounting/cash-flow">>>(`/api/accounting/cash-flow${params ? "?" + new URLSearchParams(params) : ""}`),
    statementAnalysis: (params: Record<string, string>) => request(`/api/accounting/statement-analysis?${new URLSearchParams(params)}`),
    // Phase 3.5 — journal approval queue (Draft → Approve → Post)
    journalsQueue: (params?: Record<string, string>) => request<ApiResp<Data<"GET /api/accounting/journals">>>(`/api/accounting/journals${params ? "?" + new URLSearchParams(params) : ""}`),
    postDraftJournal: (journalId: string) => request(`/api/accounting/journals/${journalId}/post`, { method: "POST" }),
    /**
     * Whether this firm has a Partner approve every manual journal, and what the CALLER may do under it (POST-A-456). The posting
     * doors ask the same function, so a screen offers Post only where `may_post` is true.
     */
    journalApproval: () => request<ApiResp<JournalApprovalRule>>("/api/accounting/journal-approval"),
    /** A Partner turns the firm's manual-journal approval on or off (`settings` `write`). */
    setJournalApproval: (approvalRequired: boolean) =>
      request<ApiResp<JournalApprovalRule>>("/api/accounting/journal-approval",
        { method: "PUT", body: JSON.stringify({ approval_required: approvalRequired } satisfies Body<"PUT /api/accounting/journal-approval">) }),
    /**
     * Delete a manual journal entry — a draft always, a POSTED one while its
     * period is still open (migration 275, the same gate that governs editing
     * one). The server refuses an auto-posted entry, or a period closed by a
     * lock or a filed return, each with a sentence written for the CA. Surface
     * that sentence; do not replace it.
     *
     * withPair deletes a reversed entry together with its reversal (migration
     * 276). The pair nets to zero, so no balance moves; half a pair alone is
     * refused either way round, because it would strand the other half.
     *
     * Returns deleted_ids — one call can remove two rows.
     */
    discardJournalEntry: (entryId: string, withPair = false) =>
      request(`/api/accounting/journal/${entryId}${withPair ? "?with_pair=true" : ""}`,
              { method: "DELETE" }),
    /**
     * Post an equal-and-opposite entry against a POSTED one; the original is
     * never modified. Partner-only (rbac accounting.approve). Refuses a
     * Receipt/Payment journal, which must be reversed through its own
     * document's cascade so the allocations roll back too.
     */
    reverseJournalEntry: (entryId: string, reversalDate: string, narration?: string) =>
      request(`/api/accounting/journal/${entryId}/reverse`, {
        method: "POST",
        body: JSON.stringify({ reversal_date: reversalDate, narration } satisfies Body<"POST /api/accounting/journal/{entry_id}/reverse">),
      }),
    // Multi-Currency Phase 5 — read-only FX reports (empty for INR-only clients).
    fxReports: {
      realized: (params: Record<string, string>) => request(`/api/fx-reports/realized?${new URLSearchParams(params)}`),
      unrealized: (params: Record<string, string>) => request(`/api/fx-reports/unrealized?${new URLSearchParams(params)}`),
      exposure: (params: Record<string, string>) => request(`/api/fx-reports/exposure?${new URLSearchParams(params)}`),
      rateAudit: (params: Record<string, string>) => request(`/api/fx-reports/rate-audit?${new URLSearchParams(params)}`),
      openBalances: (params: Record<string, string>) => request(`/api/fx-reports/open-balances?${new URLSearchParams(params)}`),
    },
    /** AS 11 period-end revaluation of open foreign monetary items.
     *
     * A POST for the PREVIEW as well, because the closing rates are a map and
     * a query string is the wrong place for one — the same shape as
     * `/api/filing-demo/{flow}/preview`. The preview writes nothing; `run`
     * posts through the one kernel and auto-reverses on day 1 of the next
     * period. `closing_rates` may be omitted from the preview, which is the
     * useful first call: the answer names the currencies that need one. */
    fxRevaluation: {
      preview: (clientId: string, body: { period_end: string; closing_rates?: Record<string, string> }) =>
        request(`/api/fx-revaluation/preview?client_id=${encodeURIComponent(clientId)}`, {
          method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/fx-revaluation/preview">), asked: "read",
        }),
      run: (clientId: string, body: { period_end: string; closing_rates: Record<string, string> }) =>
        request(`/api/fx-revaluation/run?client_id=${encodeURIComponent(clientId)}`, {
          method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/fx-revaluation/run">),
        }),
    },
  },
  einvoice: {
    /** GST-20 — in-scope invoices that have no live IRN, oldest first, with the
     *  IRP's reporting-window clock. Per client when `clientId` is given, else
     *  across the caller's own clients. Reports only: no IRN is generated and no
     *  portal is reached. */
    missingIrn: (clientId?: string | null, since?: string | null) => {
      const q = new URLSearchParams();
      if (clientId) q.set("client_id", clientId);
      if (since) q.set("since", since);
      const qs = q.toString();
      return request<ApiResp<IrnWorklist>>(
        `/api/einvoice/missing-irn${qs ? `?${qs}` : ""}`);
    },
    /** The IRN records prepared for one client, newest first, as a WINDOW (`{records, has_more, limit, max_limit}`; read it
     *  through `readWindow(data, "records", limit)`), optionally those of one invoice. Reads only: a record is prepared and
     *  its IRN recorded on the invoice itself. */
    records: (clientId: string, opts: RecordsOf = {}) =>
      request<ApiResp<EInvoiceRecordWindow | EInvoiceRecord[]>>(recordsUrl("einvoice", clientId, opts)),
    /** POST-A-067 — a draft IRN record for an issued credit or debit note to a customer, under the note's own number and date. */
    prepareForNote: (clientId: string, kind: "credit_note" | "debit_note", note: { id: string; number: string; date: string }) =>
      request<ApiResp<EInvoiceRecord>>("/api/einvoice/records", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, invoice_number: note.number, invoice_date: note.date.slice(0, 10),
                               [kind === "credit_note" ? "sales_credit_note_id" : "sales_debit_note_id"]: note.id } satisfies Body<"POST /api/einvoice/records">),
      }),
    /** POST-B-115 — the portal's own bulk upload file for the documents named. Written and handed back; nothing is sent, and no IRN is recorded. */
    uploadFile: (clientId: string, documents: IrpUploadDocument[]) =>
      request<ApiResp<IrpUploadFiles>>("/api/einvoice/upload-file", {
        method: "POST", body: JSON.stringify({ client_id: clientId, documents } satisfies Body<"POST /api/einvoice/upload-file">),
      }),
    /** Records that the IRN was cancelled on the IRP. */
    cancel: (recordId: string, reason: string) =>
      request<ApiResp<EInvoiceRecord>>(`/api/einvoice/records/${encodeURIComponent(recordId)}/cancel`, {
        method: "POST", body: JSON.stringify({ cancellation_reason: reason } satisfies Body<"POST /api/einvoice/records/{record_id}/cancel">),
      }),
    /** POST-B-117 — the IRNs in a file, each with the document it belongs to. Stores nothing. */
    previewImport: async (form: FormData, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const res = await uploadForm(`${BASE_URL}/api/einvoice/import/preview`, session?.access_token, form, onProgress);
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<ApiResp<IrnImportPreview>>(res, "write");
    },
    /** Records the confirmed ones. The server matches each IRN to its document again, so no document is named here. */
    importIrns: (clientId: string, rows: { irn: string; ack_number: string; ack_date: string; qr_data: string | null }[]) =>
      request<ApiResp<{ rows: ImportedIrnRow[]; recorded: number }>>("/api/einvoice/import", {
        method: "POST", body: JSON.stringify({ client_id: clientId, rows } satisfies Body<"POST /api/einvoice/import">),
      }),
    /** POST-A-711 — a draft IRN record for an issued s.31(3)(f) self-invoice. The server reads the document's own number and
     *  date, refuses one dated before the IRP takes it (15 December 2026), and derives the supply type (RCMDOM or RCMIMP)
     *  from the supplier. Nothing is generated or sent: the IRN is obtained on the IRP and recorded with `recordIrn`. */
    prepareForSelfInvoice: (clientId: string, doc: { id: string; document_no: string; document_date: string }) =>
      request<ApiResp<EInvoiceRecord>>("/api/einvoice/records", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, rcm_document_id: doc.id, invoice_number: doc.document_no,
                               invoice_date: String(doc.document_date).slice(0, 10) } satisfies Body<"POST /api/einvoice/records">),
      }),
    /** Records the IRN the IRP gave for a prepared record (# CA REVIEW REQUIRED — recorded, not submitted). */
    recordIrn: (recordId: string, f: { irn: string; ack_number: string; ack_date: string; qr_data?: string }) =>
      request<ApiResp<EInvoiceRecord>>(`/api/einvoice/records/${encodeURIComponent(recordId)}/irn-generated`, {
        method: "POST", body: JSON.stringify(f satisfies Body<"POST /api/einvoice/records/{record_id}/irn-generated">),
      }),
  },
  // Stock register + per-item ledger (migration 188). Read-only — all
  // movements are written as a side effect of issuing/receiving documents.
  ewayBill: {
    /** SALES-28 — live bills at or past their Rule 138(10) validity, across
     *  the caller's own clients. Firm-wide by nature: the deadlines screen
     *  shows every client at once, so there is no client_id and the caller's
     *  assigned book is the scope.
     *
     *  NOT a compliance obligation and deliberately not rendered as one —
     *  nothing is FILED for an e-way bill, the action is to extend it on the
     *  NIC portal under the proviso to Rule 138(10). Which bills appear, which
     *  bucket each is in, whether the date was recorded off the portal or
     *  computed from the distance, and both caveats are all the server's. */
    /** A client's e-way bill records, newest first, as a window (`{records, returned, has_more, limit, max_limit}`): what was
     *  prepared here and what the CA recorded from the NIC portal. Reports' e-way bill register reads it. */
    records: (clientId: string, limit?: number) =>
      request<ApiResp<EwayBillRecordWindow>>(recordsUrl("eway-bill", clientId, { limit })),
    /** One delivery challan's own e-way bills (POST-A-439). */
    forChallan: (clientId: string, challanId: string) =>
      request<ApiResp<EwayBillRecordWindow>>(recordsUrl("eway-bill", clientId, { deliveryChallanId: challanId })),
    /** A draft record for the goods on a delivery challan. The number and the value are the challan's own; the server checks both. */
    prepareForChallan: (clientId: string, challan: { id: string; document_no: string; taxable_paise: number }, f: EwayMovement) =>
      request<ApiResp<EwayBillRecordRow>>("/api/eway-bill/records", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, delivery_challan_id: challan.id, invoice_number: challan.document_no,
                               taxable_value_paise: challan.taxable_paise, ...movementBody(f, "Goods per challan") } satisfies Body<"POST /api/eway-bill/records">),
      }),
    /** A draft completed or corrected; the server refuses a bill the portal has numbered. */
    complete: (recordId: string, f: EwayMovement, goodsIfBlank: string) =>
      request<ApiResp<EwayBillRecordRow>>(`/api/eway-bill/records/${encodeURIComponent(recordId)}`, {
        method: "PATCH", body: JSON.stringify(completionBody(f, goodsIfBlank) satisfies Body<"PATCH /api/eway-bill/records/{record_id}">),
      }),
    /** The portal's file for the drafts ticked (# CA REVIEW REQUIRED — the CA loads it on the portal). */
    uploadFile: (clientId: string, recordIds: string[]) =>
      request<ApiResp<EwayPortalFiles>>("/api/eway-bill/upload-file", { method: "POST", body: JSON.stringify({ client_id: clientId, record_ids: recordIds } satisfies Body<"POST /api/eway-bill/upload-file">) }),
    /** The portal's file that puts the bills ticked on another vehicle. */
    vehicleFile: (clientId: string, recordIds: string[], change: EwayVehicleChange) =>
      request<ApiResp<EwayPortalFiles>>("/api/eway-bill/vehicle-file", { method: "POST", body: JSON.stringify({ client_id: clientId, record_ids: recordIds, ...change } satisfies Body<"POST /api/eway-bill/vehicle-file">) }),
    /** Records the number the NIC portal gave (# CA REVIEW REQUIRED — recorded, not submitted). */
    recordGenerated: (recordId: string, f: { ewb_number: string; ewb_date: string; ewb_valid_upto: string }) =>
      request<ApiResp<EwayBillRecordRow>>(`/api/eway-bill/records/${encodeURIComponent(recordId)}/generated`, {
        method: "POST", body: JSON.stringify({ ...f, ewb_number: f.ewb_number.trim() } satisfies Body<"POST /api/eway-bill/records/{record_id}/generated">),
      }),
    cancel: (recordId: string, reason: string) =>
      request<ApiResp<EwayBillRecordRow>>(`/api/eway-bill/records/${encodeURIComponent(recordId)}/cancel`, {
        method: "POST", body: JSON.stringify({ cancellation_reason: reason } satisfies Body<"POST /api/eway-bill/records/{record_id}/cancel">),
      }),
    expiring: (withinDays = 2) =>
      request<ApiResp<ExpiringEwayBills>>(
        `/api/eway-bill/expiring?within_days=${withinDays}`),
    /** RECORD an extension obtained on the NIC portal — this product reaches
     *  no portal. The endpoint has existed since the module was written and
     *  had no caller until 24-09-2026, so the one action the expiring panel
     *  exists to prompt could not be taken anywhere in the product.
     *
     *  The server refuses a date that does not extend the bill's own current
     *  validity, so this is not the place to re-check it. */
    extend: (recordId: string, newValidUpto: string, reason: string) =>
      request(`/api/eway-bill/records/${recordId}/extend`, {
        method: "POST",
        body: JSON.stringify({ new_valid_upto: newValidUpto, extension_reason: reason } satisfies Body<"POST /api/eway-bill/records/{record_id}/extend">),
      }),
  },

  /** POST-B-217 — production runs: goods made from their components (migration 813). Every refusal is the server's sentence. */
  productionRuns: {
    list: (params: { client_id: string; limit?: number; offset?: number }) =>
      request<ApiResp<ProductionRunsWindow>>(`/api/production-runs?${new URLSearchParams({
        client_id: params.client_id,
        ...(params.limit ? { limit: String(params.limit) } : {}),
        ...(params.offset ? { offset: String(params.offset) } : {}),
      })}`),
    get: (runId: string, clientId: string) =>
      request<ApiResp<ProductionRun>>(`/api/production-runs/${encodeURIComponent(runId)}?${new URLSearchParams({ client_id: clientId })}`),
    recipeLines: (clientId: string, recipeId: string, quantityProduced: string) =>
      request<ApiResp<ProductionRecipeLines>>(`/api/production-runs/recipe-lines?${new URLSearchParams({
        client_id: clientId, bill_of_materials_id: recipeId, quantity_produced: quantityProduced })}`),
    create: (body: ProductionRunIn) =>
      request<ApiResp<ProductionRun>>(`/api/production-runs`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/production-runs">) }),
    update: (runId: string, body: ProductionRunIn) =>
      request<ApiResp<ProductionRun>>(`/api/production-runs/${encodeURIComponent(runId)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/production-runs/{run_id}">) }),
    remove: (runId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/production-runs/${encodeURIComponent(runId)}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
    post: (runId: string, clientId: string) =>
      request<ApiResp<ProductionRun>>(`/api/production-runs/${encodeURIComponent(runId)}/post`,
        { method: "POST", body: JSON.stringify({ client_id: clientId } satisfies Body<"POST /api/production-runs/{run_id}/post">) }),
    /** Undo a posted run (or finish a reversal that stopped), with the reason. */
    reverse: (runId: string, clientId: string, reason: string) =>
      request<ApiResp<ProductionRun>>(`/api/production-runs/${encodeURIComponent(runId)}/reverse`,
        { method: "POST", body: JSON.stringify({ client_id: clientId, reason } satisfies Body<"POST /api/production-runs/{run_id}/reverse">) }),
    /** The client's accounts and the firm-level ones it shares (`GET /api/accounting/accounts`), for the conversion-cost picker. */
    accounts: (clientId: string) =>
      request<ApiResp<{ id: string; account_name: string; account_type: string | null; is_active: boolean | null }[]>>(
        `/api/accounting/accounts?${new URLSearchParams({ client_id: clientId })}`),
  },
  /** POST-B-217 — what a client's finished goods are made of (migration 812). Every refusal is the server's sentence. */
  billsOfMaterials: {
    list: (params: { client_id: string; finished_item_id?: string; include_archived?: boolean; limit?: number; offset?: number }) =>
      request<ApiResp<BillsOfMaterialsWindow>>(`/api/bills-of-materials?${new URLSearchParams({
        client_id: params.client_id,
        ...(params.finished_item_id ? { finished_item_id: params.finished_item_id } : {}),
        ...(params.include_archived ? { include_archived: "true" } : {}),
        ...(params.limit ? { limit: String(params.limit) } : {}),
        ...(params.offset ? { offset: String(params.offset) } : {}),
      })}`),
    get: (recipeId: string, clientId: string) =>
      request<ApiResp<BillOfMaterials>>(
        `/api/bills-of-materials/${encodeURIComponent(recipeId)}?${new URLSearchParams({ client_id: clientId })}`),
    create: (body: BillOfMaterialsIn) =>
      request<ApiResp<BillOfMaterials>>(`/api/bills-of-materials`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/bills-of-materials">) }),
    update: (recipeId: string, body: BillOfMaterialsIn) =>
      request<ApiResp<BillOfMaterials>>(`/api/bills-of-materials/${encodeURIComponent(recipeId)}`,
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/bills-of-materials/{recipe_id}">) }),
    archive: (recipeId: string, clientId: string) =>
      request<ApiResp<BillOfMaterials>>(`/api/bills-of-materials/${encodeURIComponent(recipeId)}/archive`,
        { method: "POST", body: JSON.stringify({ client_id: clientId } satisfies Body<"POST /api/bills-of-materials/{recipe_id}/archive">) }),
  },
  inventory: {
    items: (params: Record<string, string>) => request(`/api/inventory/items?${new URLSearchParams(params)}`),
    /** POST-B-221: stock moved between two GST registrations of the client, the transfers still owing a tax invoice first. */
    transferSupplies: (clientId: string) =>
      request<ApiResp<TransferSupplies>>(`/api/inventory/transfer-supplies?${new URLSearchParams({ client_id: clientId })}`),
    /** The DRAFT tax invoice for one of them, at the value the way chosen under Rule 28 gives. Posts and issues nothing. */
    prepareTransferInvoice: (supplyId: string, body: PrepareTransferInvoice) =>
      request<ApiResp<{ invoice_id: string; invoice_no: string | null; working: string }>>(
        `/api/inventory/transfer-supplies/${encodeURIComponent(supplyId)}/invoice`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/transfer-supplies/{supply_id}/invoice">) }),
    /** POST-A-092 — the client's issued documents whose stock was not all recorded. A failed read is a failure and never an empty list. */
    unrecordedStock: (clientId: string) =>
      request<ApiResp<UnrecordedStock>>(`/api/inventory/stock-effects/unrecorded?${new URLSearchParams({ client_id: clientId })}`),
    /** POST-A-092 — complete the stock effect of one issued document. The server moves the lines that did not move and journals what has
     *  no journal; a line already recorded is not recorded twice. */
    retryStockEffect: (body: { client_id: string; kind: UnrecordedStockDocument["kind"]; document_id: string }) =>
      request<ApiResp<StockRetryAnswer>>(`/api/inventory/stock-effects/retry`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/stock-effects/retry">) }),
    /** POST-A-092 — the client's documents marked as settled by hand, newest first. A failed read is a failure and never an empty list. */
    settledStock: (clientId: string) =>
      request<ApiResp<{ settlements: StockSettlement[] }>>(`/api/inventory/stock-effects/settled?${new URLSearchParams({ client_id: clientId })}`),
    /** POST-A-092 — mark ONE listed document's stock as settled by hand, with the reason the CA gives. It moves no stock and posts no journal. */
    settleStockEffect: (body: { client_id: string; kind: UnrecordedStockDocument["kind"]; document_id: string; reason: string }) =>
      request<ApiResp<StockSettlement & { message: string }>>(`/api/inventory/stock-effects/settle`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/stock-effects/settle">) }),
    /** POST-A-092 — take a mark back: the document is listed again if its stock is still not all recorded. */
    unsettleStockEffect: (settlementId: string) =>
      request<ApiResp<{ removed: boolean; message: string }>>(`/api/inventory/stock-effects/settled/${encodeURIComponent(settlementId)}`, { method: "DELETE" }),
    /** Closing stock AS AT a date — the statement that ties to the Inventories
     *  line on the balance sheet. Distinct from `items`, which is the CURRENT
     *  position and takes no date: the two answer different questions, and only
     *  this one can answer for an earlier date, because the ledger's stored
     *  running totals are chained in insertion order. Migration 363. */
    stockSummary: (params: Record<string, string>) =>
      request(`/api/inventory/stock-summary?${new URLSearchParams(params)}`),
    /** INV-04 — the units ON HAND bucketed by how long they have been held,
     *  first-in-first-out. A DIFFERENT question from Days Idle, which is about
     *  the ITEM: an item selling steadily has a recent last-movement date and
     *  may still be carrying stock bought three years ago behind the units
     *  that keep turning over, and those are the AS-2 paragraphs 5 and 20
     *  obsolescence the write-down endpoint exists for. Every band, every
     *  caveat and the value split are the server's. Migration 408. */
    stockAgeing: (params: Record<string, string>) =>
      request<ApiResp<StockAgeing>>(
        `/api/inventory/stock-ageing?${new URLSearchParams(params)}`),
    /** INV-03 — what is at or below its reorder level, grouped by item group.
     *  An ABSENT level is its own state and is never rendered as zero: zero is
     *  a real answer meaning "tell me when it runs out". The on-hand figure is
     *  the ledger's, not the cached `stock_qty_units`. Migration 409. */
    reorder: (params: Record<string, string>) =>
      request<ApiResp<ReorderReport>>(
        `/api/inventory/reorder?${new URLSearchParams(params)}`),
    /** The item groups this client already uses, most-used first — so the
     *  picker offers what exists rather than an empty box. A suggestion and
     *  never a constraint. */
    itemGroups: (params: Record<string, string>) =>
      request<ApiResp<{ groups: { group: string; items: number }[] }>>(
        `/api/inventory/item-groups?${new URLSearchParams(params)}`),
    ledger: (serviceCatalogueId: string, params: Record<string, string>) =>
      request(`/api/inventory/items/${serviceCatalogueId}/ledger?${new URLSearchParams(params)}`),
    /** The item and the day of one movement, for a ledger row posted for it. */
    movement: (movementId: string, params: Record<string, string>) =>
      request<ApiResp<Data<"GET /api/inventory/movements/{movement_id}">>>(`/api/inventory/movements/${encodeURIComponent(movementId)}?${new URLSearchParams(params)}`),
    adjust: (serviceCatalogueId: string, body: Body<"POST /api/inventory/items/{service_catalogue_id}/adjust">) =>
      request(`/api/inventory/items/${serviceCatalogueId}/adjust`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/items/{service_catalogue_id}/adjust">) }),
    writedown: (serviceCatalogueId: string, body: Body<"POST /api/inventory/items/{service_catalogue_id}/writedown">) =>
      request(`/api/inventory/items/${serviceCatalogueId}/writedown`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/items/{service_catalogue_id}/writedown">) }),
    // What the write-down above would do for this NRV right now, asked without doing it. The amount comes from the
    // server's own arithmetic (the function the posting uses), so the modal shows no figure it worked out itself.
    writedownPreview: (serviceCatalogueId: string, body: { client_id: string; nrv_per_unit_paise: number }) =>
      request<ApiResp<NrvWritedownPreview | null>>(
        `/api/inventory/items/${serviceCatalogueId}/writedown-preview`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/items/{service_catalogue_id}/writedown-preview">), asked: "read" }),
    // POST-A-111 — the cross-item NRV review. The sheet is a read (what each typed NRV would write down, from the function the
    // posting runs) and the post writes each line down through the single-item door's function, under one reference.
    nrvReview: (body: { client_id: string; lines: { service_catalogue_id: string; nrv_per_unit_paise: number }[] }) =>
      request<ApiResp<NrvReviewSheet>>("/api/inventory/nrv-review/preview",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/nrv-review/preview">), asked: "read" }),
    postNrvReview: (body: {
      client_id: string; writedown_date: string; lines: { service_catalogue_id: string; nrv_per_unit_paise: number }[];
      reference_no?: string; notes?: string;
    }) =>
      request<ApiResp<NrvReviewPostResult>>("/api/inventory/nrv-review/post",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/nrv-review/post">) }),
    // INV-08 — the physical count. One sheet, not a hundred adjustments. The
    // VARIANCE is derived on the server against the position as at the count
    // date and is never sent up; so is which line may post and why.
    openCountSession: (body: Body<"POST /api/inventory/count-sessions">) =>
      request<ApiResp<{ id: string }>>("/api/inventory/count-sessions",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/count-sessions">) }),
    countSessions: (params: Record<string, string>) =>
      request<ApiResp<StockCountSessionRow[]>>(
        `/api/inventory/count-sessions?${new URLSearchParams(params)}`),
    countSession: (sessionId: string) =>
      request<ApiResp<StockCountSheet>>(
        `/api/inventory/count-sessions/${encodeURIComponent(sessionId)}`),
    saveCountSession: (sessionId: string, body: Body<"PATCH /api/inventory/count-sessions/{session_id}">) =>
      request<ApiResp<StockCountSheet & { saved: number }>>(
        `/api/inventory/count-sessions/${encodeURIComponent(sessionId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/inventory/count-sessions/{session_id}">) }),
    postCountSession: (sessionId: string) =>
      request<ApiResp<StockCountPostResult>>(
        `/api/inventory/count-sessions/${encodeURIComponent(sessionId)}/post`,
        { method: "POST" }),
    // INV-02 — which of AS-2 paragraph 16's two cost formulas prices an
    // issue. The formula is a per-CLIENT policy (AS-2 par. 16), the answer
    // for a client with nothing recorded is the weighted average, and a
    // change is prospective (AS-5 par. 29/32). Every sentence in the response
    // is the server's; nothing here decides.
    costingPolicy: (params: Record<string, string>) =>
      request<ApiResp<InventoryCostingPolicy>>(
        `/api/inventory/costing-policy?${new URLSearchParams(params)}`),
    setCostingPolicy: (body: {
      client_id: string; method: string; effective_from: string | null;
    }) =>
      request<ApiResp<InventoryCostingPolicy>>("/api/inventory/costing-policy",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/inventory/costing-policy">) }),
  },
  // Multi-Currency (Phase 1/5) — currency master + resolved policy (gates FX UI).
  currencies: {
    list: (params?: Record<string, string>) => request(`/api/currencies${params ? "?" + new URLSearchParams(params) : ""}`),
    policy: (params: Record<string, string>) =>
      request<ApiResp<CurrencyPolicy>>(`/api/currencies/policy?${new URLSearchParams(params)}`),
    // ACC-19 — the two gates that were READ by six routers and WRITTEN BY
    // NOTHING. `setEntitlement` is the firm switch (L2), `setClientPolicy` the
    // per-client one (L3). The platform gate is an environment kill switch and
    // deliberately has no setter.
    // The firm gate on its own, with no client in the request — a firm with no
    // clients yet cannot read it off a client's policy, and that firm is
    // exactly the one a Partner is switching this on for.
    entitlement: () =>
      request<ApiResp<{ platform: { on: boolean; why?: string }; firm: { on: boolean } }>>(
        "/api/currencies/entitlement"),
    setEntitlement: (enabled: boolean) =>
      request<ApiResp<{ multi_currency_entitled: boolean }>>("/api/currencies/entitlement",
        { method: "PUT", body: JSON.stringify({ enabled } satisfies Body<"PUT /api/currencies/entitlement">) }),
    /** The four rate types the fx_rates CHECK admits, and what each is for.
     *  Served rather than spelled here: a browser copy is a second vocabulary
     *  one migration away from disagreeing with the database. */
    rateTypes: () =>
      request<ApiResp<{ rate_types: { code: string; meaning: string }[] }>>(
        "/api/currencies/rate-types"),
    /** The most recent rates for one (base, quote, rate_type), newest first. */
    rates: (params: { base: string; quote: string; rate_type: string; limit?: string }) =>
      request<ApiResp<FxRateList>>(
        `/api/currencies/rates?${new URLSearchParams(params as Record<string, string>)}`),
    /** Record one rate. Partner-only, and SHARED ACROSS THE PLATFORM — a rate
     *  is a fact about the world, so the tenancy answer is on the write side.
     *  The rate travels as a STRING: the column is NUMERIC(18,8) precisely so
     *  it is exact, and a JSON number would put a float round trip in front of
     *  that. `source` is not settable — it is the provider identifier
     *  ManualRateProvider matches on and half the unique key. */
    recordRate: (body: { base: string; quote: string; rate_date: string;
                         rate: string; rate_type: string }) =>
      request<ApiResp<FxRate & { replaced: boolean }>>("/api/currencies/rates",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/currencies/rates">) }),
    setClientPolicy: (clientId: string, enabled: boolean) =>
      request<ApiResp<{ multi_currency_enabled: boolean }>>(
        `/api/currencies/policy?client_id=${encodeURIComponent(clientId)}`,
        { method: "PUT", body: JSON.stringify({ enabled } satisfies Body<"PUT /api/currencies/policy">) }),
  },
  // Banking (Phase B.0): all bank mutations go through the backend banking
  // service — the frontend never writes bank rows or journals to Supabase.
  banking: {
    /** BANK — "Worth a look": the posted lines of ONE PERIOD carrying a reason
     *  for a partner to look, worst first, with what could not be asked.
     *  Read-only and advisory: nothing it returns blocks or reverses a posting.
     *  `from_date` and `to_date` are required by the server and are not
     *  defaulted here either — an optional period is how a report comes to read
     *  the whole ledger. */
    worthALook: (params: { client_id: string; from_date: string; to_date: string;
                           bank_account_id?: string }) =>
      request<ApiResp<WorthALook>>(
        `/api/banking/worth-a-look?${new URLSearchParams(params as Record<string, string>)}`),
    // BANK-21 — the five kinds of account and what each one is. The TYPE
    // decides whether the ledger is an asset or a liability and, for a card,
    // which way up its balance reads, so the form must not hold its own list.
    bankAccountTypes: () =>
      request<ApiResp<{ account_types: BankAccountTypeInfo[] }>>("/api/banking/account-types"),
    /** POST-A-492. The ledgers a bank account of this client may be linked to (the server's rule: never another bank's, never a
     *  cash ledger; an edited account keeps its own), and the name a new ledger would be given. */
    ledgerChoices: (params: { client_id: string; bank_name?: string; account_no?: string; account_id?: string }) =>
      request<ApiResp<{ ledgers: { id: string; account_code: string; account_name: string; account_type: string; account_subtype?: string | null }[];
                       new_ledger_name: string | null }>>(
        `/api/banking/accounts/ledger-choices?${new URLSearchParams(Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== "")) as Record<string, string>)}`),
    listBankAccounts: (params?: Record<string, string>) => request(`/api/banking/accounts${params ? "?" + new URLSearchParams(params) : ""}`),
    createBankAccount: (data: Body<"POST /api/banking/accounts">) => request("/api/banking/accounts", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/accounts">) }),
    updateBankAccount: (id: string, data: Body<"PATCH /api/banking/accounts/{account_id}">) => request(`/api/banking/accounts/${id}`, { method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/banking/accounts/{account_id}">) }),
    /** Which bank accounts have no footprint and can be permanently deleted, and
     *  what is blocking the rest. Separate from the list so pickers stay cheap. */
    bankAccountsDeletable: (params: Record<string, string>) => request(`/api/banking/accounts/deletable?${new URLSearchParams(params)}`),
    /** Permanently delete a bank account. Refused (409) unless it has no
     *  statements, no reconciliations, no payroll and no posted journal lines. */
    deleteBankAccount: (id: string) => request(`/api/banking/accounts/${id}`, { method: "DELETE" }),
    listStatements: (params?: Record<string, string>) => request(`/api/banking/statements${params ? "?" + new URLSearchParams(params) : ""}`),
    /** Remove a statement imported by mistake (BANK-06) — the wrong file, the
     *  wrong client, the wrong month. HARD, and the lines go with it, because
     *  the import dedupes on a unique (client_id, import_hash) and rows left
     *  behind would silently skip every line of the re-import.
     *
     *  Refused with a sentence where anything has been posted, matched,
     *  ignored or reconciled off it: a statement lines were posted off is the
     *  voucher for those entries, which Companies Act s. 128(5) reaches
     *  expressly (the same statute services/bank_erasure.py names). */
    deleteStatement: (id: string) => request(`/api/banking/statements/${id}`, { method: "DELETE" }),
    /** Upload a CSV/XLSX statement — parsed, normalized & deduped SERVER-SIDE (B.1). */
    uploadStatement: async (form: FormData, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      // No Content-Type — the browser sets the multipart boundary.
      const res = await uploadForm(`${BASE_URL}/api/banking/statements/upload`, token, form, onProgress);
      // A 422 here is an answer written for the CA — the statement does not add
      // up, the format is unmappable — and it used to reach the screen as the
      // raw JSON body inside "API error 422: {...}". It now arrives as its
      // sentence, with the server's code where there is one, so the import
      // dialog can offer the acknowledgement rather than leaving a dead end.
      if (!res.ok) throw await refusalFrom(res);
      return jsonPlain<UntypedJson>(res, "write");
    },
    /** Tier 3.2 — a multipart POST that returns JSON, same shape as uploadStatement. */
    postStatementForm: async (path: string, form: FormData, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      // No Content-Type — the browser sets the multipart boundary.
      const res = await uploadForm(`${BASE_URL}${path}`, token, form, onProgress);
      // A 422 here is a real answer (an unmappable file, a contradictory
      // mapping) and its message is written for the CA, so surface the body
      // rather than the status line. It is thrown as an ApiRefusal — still an
      // Error — so the server's CODE survives beside the sentence: a locked PDF
      // is refused here with the password-required code and the dialog asks for
      // the password on that, not on the wording (accounting-23). The body is read
      // twice, through a clone, because `errorMessage` flattens for display and
      // `refusalFrom` keeps the code.
      if (!res.ok) {
        const forCode = res.clone();
        const message = await errorMessage(res);
        throw new ApiRefusal(message, (await refusalFrom(forCode)).code);
      }
      return jsonPlain<UntypedJson>(res, "write");
    },
    /** Read a statement's header row + first rows so the CA can map the columns. */
    inspectStatement: (form: FormData, onProgress?: (p: UploadProgress) => void) =>
      api.banking.postStatementForm("/api/banking/statements/inspect", form, onProgress),
    /** Parse with a mapping and show the result WITHOUT importing. */
    previewStatement: (form: FormData, onProgress?: (p: UploadProgress) => void) =>
      api.banking.postStatementForm("/api/banking/statements/preview", form, onProgress),
    listColumnMappings: (params?: Record<string, string>) =>
      request(`/api/banking/statements/column-mappings${params ? "?" + new URLSearchParams(params) : ""}`),
    deleteColumnMapping: (id: string) =>
      request(`/api/banking/statements/column-mappings/${id}`, { method: "DELETE" }),
    listTransactions: (params?: Record<string, string>) => request(`/api/banking/transactions${params ? "?" + new URLSearchParams(params) : ""}`),
    setTransactionAccount: (txnId: string, data: Body<"PATCH /api/banking/transactions/{txn_id}">) => request(`/api/banking/transactions/${txnId}`, { method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/banking/transactions/{txn_id}">) }),
    ignoreTransaction: (txnId: string) => request(`/api/banking/transactions/${txnId}/ignore`, { method: "POST" }),
    /** Undo an ignore — the transaction returns to the work queue. */
    unignoreTransaction: (txnId: string) => request(`/api/banking/transactions/${txnId}/unignore`, { method: "POST" }),
    /** The clauses of CGST Act s.17(5) and GSTR-3B Table 3.2's recipients, for a line carrying GST (POST-A-615). */
    gstFacts: () => request<ApiResp<{ blocked_clauses: { key: string; label: string }[];
                                      recipient_classes: { key: string; label: string }[] }>>("/api/banking/gst-facts"),
    /** How many of the client's bank lines have no match yet, over every account: the accounting
     *  dashboard's "Unmatched Bank Txns" tile. Answered behind banking:read, so a person who may not
     *  read Banking gets a refusal (an error here), never a zero. */
    unmatchedCount: (params: { client_id: string }) =>
      request(`/api/banking/unmatched-count?${new URLSearchParams(params)}`),
    // Bank ENTRIES (migration 322, docs/architecture/09-bank-entries.md): the
    // draft is on the row, the state is a stored column, and the verb is Pass.
    entries: {
      /** One page of lines in a state, with the total. */
      list: (params: { client_id: string; state?: EntryListState; bank_account_id?: string;
                       limit?: string; offset?: string; q?: string;
                       /** D19 — lines a rule flagged for a withholding decision that
                        *  nobody has answered. It REPLACES `state` rather than
                        *  narrowing it: a flagged line is always `passed`, so ANDing
                        *  the two would answer empty for every client. The server
                        *  decides that, not the caller. */
                       tds_pending?: string }) =>
        request(`/api/banking/entries?${new URLSearchParams(params as Record<string, string>)}`),
      /** One number per state, plus undrafted (redraft while non-zero) and
       *  trusted_pending (pass these with a progress bar). SQL counts. */
      counts: (params: { client_id: string; bank_account_id?: string }) =>
        request(`/api/banking/entries/counts?${new URLSearchParams(params as Record<string, string>)}`),
      /** The one line the CA opened: live candidates, history, transfer counterpart. */
      get: (txnId: string) => request(`/api/banking/entries/${txnId}`),
      /** Propose for one chunk of open lines; returns `remaining`. Pass the
       *  returned stale_before back on every chunk of a forced refresh. */
      redraft: (data: { client_id: string; limit?: number; stale_before?: string | null;
                        transaction_ids?: string[] }) =>
        request("/api/banking/entries/redraft", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/entries/redraft">) }),
      /** One chunk of "Pass N ready". Every line comes back with its outcome. */
      passReady: (data: { client_id: string; limit?: number; only_trusted?: boolean;
                          bank_account_id?: string; transaction_ids?: string[];
                          /** POST-A-489. The person's GST answer for the lines in this pass that they coded and that can
                           *  carry GST: a rate in basis points, or 0 for "carries none". Absent, those lines are HELD on their
                           *  rows, not posted, and the pass's last chunk names them in `gst_unanswered` ({id, category, money_in}). */
                          gst_rate_bps?: number; is_interstate?: boolean }) =>
        request("/api/banking/entries/pass-ready", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/entries/pass-ready">) }),
      /** Pass ONE line — the click is the CA accepting its draft. A refusal is a 422. */
      pass: (txnId: string, data?: { gst_rate_bps?: number | null; is_interstate?: boolean; gst_credit_blocked_clause?: string | null;
                                       gst_place_of_supply?: string | null; gst_recipient_class?: string | null }) =>
        request(`/api/banking/transactions/${txnId}/pass`, { method: "POST", body: JSON.stringify((data ?? {}) satisfies Body<"POST /api/banking/transactions/{txn_id}/pass">) }),
      /** D19 — record that a person answered the withholding question on this
       *  line. NO BODY, deliberately: it records that somebody LOOKED, never
       *  what they decided. A section or a rate here would undo migration
       *  404's refusal to let a rule carry a TDS treatment. */
      resolveTdsDecision: (txnId: string) =>
        request(`/api/banking/transactions/${txnId}/tds-decision/resolve`, { method: "POST" }),
    },
    // B.1.6 — "Find other matches". suggestions() ranks the best five WITHIN an
    // amount band; this searches everything the direction permits, so a CA who
    // knows which invoice it is can simply find it. Read only — picking a result
    // still goes through matchEntity.
    candidateSearch: (txnId: string, params?: Record<string, string>) =>
      request(`/api/banking/transactions/${txnId}/candidate-search${params ? "?" + new URLSearchParams(params) : ""}`),
    matchEntity: (txnId: string, data: { matched_entity_type: string; matched_entity_id: string; category?: string }) => request(`/api/banking/transactions/${txnId}/match`, { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/transactions/{txn_id}/match">) }),
    // Multi-invoice bank allocation — match ONE transaction to MULTIPLE sales
    // invoices / purchase bills in a single settlement. Immediately creates the
    // settling receipt/purchase_payment and posts its journal (unlike matchEntity,
    // which only links — posting is a separate later step for the 1:1 flow).
    matchMulti: (txnId: string, data: {
      entity_type: "sales_invoice" | "purchase_bill";
      allocations: { entity_id: string; allocated_paise: number }[];
      reference_no?: string; notes?: string; tds_paise?: number;
      currency?: string; exchange_rate?: string;
    }) => request(`/api/banking/transactions/${txnId}/match-multi`, { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/transactions/{txn_id}/match-multi">) }),
    unmatch: (txnId: string) => request(`/api/banking/transactions/${txnId}/unmatch`, { method: "POST" }),
    /** POST-B-229. The CA's own words on a line, and whether the voucher takes them. */
    setMemo: (txnId: string, data: { memo: string | null; use_as_narration: boolean }) =>
      request<ApiResp<{ memo: string | null; memo_is_narration: boolean; note: string | null }>>(
        `/api/banking/transactions/${txnId}/memo`, { method: "PUT", body: JSON.stringify(data satisfies Body<"PUT /api/banking/transactions/{txn_id}/memo">) }),
    /** POST-A-965. The cost centre of the ledger a line will be passed to; null takes it off. Refused once the line is in the books. */
    setCostCentre: (txnId: string, data: { cost_centre_id: string | null }) =>
      request<ApiResp<{ id: string; cost_centre_id: string | null }>>(
        `/api/banking/transactions/${txnId}/cost-centre`, { method: "PUT", body: JSON.stringify(data satisfies Body<"PUT /api/banking/transactions/{txn_id}/cost-centre">) }),
    /** POST-B-234. The cheques this line could be the return of, and saying which one it was. */
    returnedChequeCandidates: (txnId: string) =>
      request<ApiResp<ReturnedChequeCandidates>>(`/api/banking/transactions/${txnId}/returned-cheque-candidates`),
    recordReturnedCheque: (txnId: string, data: { kind: ReturnedChequeCandidate["kind"]; document_id: string; reason: string | null }) =>
      request<ApiResp<ChequeReturnedAnswer>>(`/api/banking/transactions/${txnId}/returned-cheque`, { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/transactions/{txn_id}/returned-cheque">) }),
    /** The same from the receipt's or the payment's own row, on the day given. */
    chequeReturned: (kind: "receipt" | "payment", id: string, data: { returned_on: string; reason: string | null; charge_paise: number }) => kind === "receipt"
      ? request<ApiResp<ChequeReturnedAnswer>>(`/api/receipts/${id}/cheque-returned`,
        { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/receipts/{receipt_id}/cheque-returned">) })
      : request<ApiResp<ChequeReturnedAnswer>>(`/api/purchase-payments/${id}/cheque-returned`,
        { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/purchase-payments/{payment_id}/cheque-returned">) }),
    /** POST-A-617. One transaction on an account held in a foreign currency: what it would post, and posting it. */
    foreignEntries: {
      preview: (accountId: string, data: ForeignBankEntryBody) =>
        request<ApiResp<ForeignBankEntry>>(`/api/banking/accounts/${accountId}/foreign-entries/preview`, { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/accounts/{bank_account_id}/foreign-entries/preview">) }),
      record: (accountId: string, data: ForeignBankEntryBody) =>
        request<ApiResp<ForeignBankEntry>>(`/api/banking/accounts/${accountId}/foreign-entries`, { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/accounts/{bank_account_id}/foreign-entries">) }),
    },
    /** POST-A-660. The entries ALREADY in the books that this line could be (a salary payment, an asset paid for, a journal):
     *  each moved this bank by exactly the line's amount and direction within a week, and is no other line's. Read only. */
    tieCandidates: (txnId: string) => request(`/api/banking/transactions/${txnId}/entries-that-moved-it`),
    /** Tie the line to one of them. Posts NO journal: the line is marked in the books against the entry that is there, so
     *  the bank reconciles without booking the money twice. Undo unties it and reverses nothing. */
    tie: (txnId: string, data: { journal_entry_id: string }) =>
      request(`/api/banking/transactions/${txnId}/tie`, { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/transactions/{txn_id}/tie">) }),
    /** Undo a POSTED transaction: reverses its journal, un-settles its document
     *  and puts the row back in the queue. `unmatch` refuses a posted row — it
     *  clears a MATCH, which is a different thing. */
    undoPost: (txnId: string) => request(`/api/banking/transactions/${txnId}/undo`, { method: "POST" }),
    // B.2.3 — matching rules. A rule annotates the work queue with a suggested
    // category / counter account / narration; it never posts and never writes to
    // a transaction on its own. Precedence is creation order. (These endpoints
    // existed server-side from the start but had no client method, so
    // bank_matching_rules could only ever be empty and the rule engine never
    // fired — see docs/audits/2026-08-02-bank-module-quickbooks-gap-audit.md.)
    rules: {
      list: (clientId: string) => request(`/api/banking/rules?client_id=${encodeURIComponent(clientId)}`),
      create: (data: Body<"POST /api/banking/rules">) => request("/api/banking/rules", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/rules">) }),
      update: (ruleId: string, data: Body<"PATCH /api/banking/rules/{rule_id}">) =>
        request(`/api/banking/rules/${ruleId}`, { method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/banking/rules/{rule_id}">) }),
      remove: (ruleId: string) => request(`/api/banking/rules/${ruleId}`, { method: "DELETE" }),
    },
    /** Tier 1.1 — the ledger view of ONE bank account: every line the bank
     *  sent, in bank order, with the running balance after each and its
     *  cleared status. Read-only; the running balance is computed server-side
     *  over the whole account, so a filtered view still shows true balances. */
    register: (params: {
      bank_account_id: string; client_id?: string;
      date_from?: string; date_to?: string;
      status?: "all" | "uncleared" | "pending" | "reconciled" | "unposted";
      q?: string; sort?: "date" | "amount" | "description" | "balance" | "cleared";
      desc?: string; limit?: string; offset?: string;
    }) => request(`/api/banking/register?${new URLSearchParams(params as Record<string, string>)}`),
    batchExclude: (transactionIds: string[]) =>
      request("/api/banking/transactions/batch-exclude", {
        method: "POST", body: JSON.stringify({ transaction_ids: transactionIds } satisfies Body<"POST /api/banking/transactions/batch-exclude">),
      }),
    batchInclude: (transactionIds: string[]) =>
      request("/api/banking/transactions/batch-include", {
        method: "POST", body: JSON.stringify({ transaction_ids: transactionIds } satisfies Body<"POST /api/banking/transactions/batch-include">),
      }),
    /** Tier 1.8 — supporting documents. The link must be http or https; the
     *  server refuses anything that could run code. */
    attachments: {
      list: (txnId: string) => request(`/api/banking/transactions/${txnId}/attachments`),
      /** EITHER a pasted link OR a document already in the firm's store, by
       *  id — never both. The store's own link expires within the hour, so a
       *  document is held by reference and resolved when it is opened. */
      add: (txnId: string, body: { name: string; url?: string; document_id?: string }) =>
        request(`/api/banking/transactions/${txnId}/attachments`, {
          method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/banking/transactions/{txn_id}/attachments">),
        }),
      remove: (txnId: string, body: { url?: string; document_id?: string }) =>
        request(`/api/banking/transactions/${txnId}/attachments/remove`, {
          method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/banking/transactions/{txn_id}/attachments/remove">),
        }),
    },
    /** Confirm a transfer. `txnId` is the PRIMARY (outflow) side — the one that
     *  will carry the journal. The counterpart never posts one of its own. */
    pairTransfer: (txnId: string, counterpartId: string) =>
      request(`/api/banking/transactions/${txnId}/transfer-pair`, {
        method: "POST", body: JSON.stringify({ counterpart_id: counterpartId } satisfies Body<"POST /api/banking/transactions/{txn_id}/transfer-pair">),
      }),
    unpairTransfer: (txnId: string) =>
      request(`/api/banking/transactions/${txnId}/transfer-pair`, { method: "DELETE" }),
    /** Tier 1.3 — name who the money went to or came from, optionally linking
     *  a customer or vendor. An empty payee_name clears the payee AND its link. */
    setPayee: (txnId: string, data: { payee_name: string; payee_type?: string; payee_id?: string }) =>
      request(`/api/banking/transactions/${txnId}/payee`, { method: "PUT", body: JSON.stringify(data satisfies Body<"PUT /api/banking/transactions/{txn_id}/payee">) }),
    /** Tier 1.2 — allocate ONE bank line across several GL accounts. The splits
     *  must sum exactly to what the bank moved; the server refuses anything else
     *  (there is no rounding plug). PUT with an empty list clears the split. */
    splits: {
      get: (txnId: string) => request(`/api/banking/transactions/${txnId}/splits`),
      replace: (txnId: string, splits: BankSplitPart[]) =>
        request(`/api/banking/transactions/${txnId}/splits`, {
          method: "PUT", body: JSON.stringify({ splits } satisfies Body<"PUT /api/banking/transactions/{txn_id}/splits">),
        }),
    },
    // B.4 — reconciliation engine (sessions, manual reconcile, tie-out, report)
    reconciliations: {
      list: (params?: Record<string, string>) => request(`/api/banking/reconciliations${params ? "?" + new URLSearchParams(params) : ""}`),
      create: (data: { client_id: string; bank_account_id: string; statement_start_date: string; statement_end_date: string; opening_balance_paise: number; closing_balance_paise: number }) => request("/api/banking/reconciliations", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/banking/reconciliations">) }),
      /** Where a new reconciliation should start, plus the beginning-balance
       *  mismatch check. Read-only — opens nothing. */
      openingSuggestion: (params: { client_id: string; bank_account_id: string }) =>
        request(`/api/banking/reconciliations/opening-suggestion?${new URLSearchParams(params)}`),
      get: (id: string) => request(`/api/banking/reconciliations/${id}`),
      update: (id: string, data: { opening_balance_paise?: number; closing_balance_paise?: number }) => request(`/api/banking/reconciliations/${id}`, { method: "PATCH", body: JSON.stringify(data satisfies Body<"PATCH /api/banking/reconciliations/{recon_id}">) }),
      /** The documented difference the reconciled lines do not explain.
       *  MANAGER+ , and a reason is mandatory for any non-zero figure: this is
       *  the one number that can force a period to tie out, and it is printed
       *  on the certified reconciliation (BANK-05). Send 0 with no reason to
       *  clear it. */
      setAdjustment: (id: string, adjustments_paise: number, reason: string | null) =>
        request(`/api/banking/reconciliations/${id}/adjustment`,
                { method: "PUT", body: JSON.stringify({ adjustments_paise, reason } satisfies Body<"PUT /api/banking/reconciliations/{recon_id}/adjustment">) }),
      report: (id: string) => request(`/api/banking/reconciliations/${id}/report`),
      /** The two-sided Bank Reconciliation Statement (BANK-04) — the document,
       *  as against `report`, which is the tie-out. Cash Book balance, cheques
       *  issued not presented, deposits not credited, the bank's own entries not
       *  yet in the books, and the Pass Book balance they reach. */
      brs: (id: string) => request(`/api/banking/reconciliations/${id}/brs`),
      reconcile: (id: string, transaction_ids: string[]) => request(`/api/banking/reconciliations/${id}/reconcile`, { method: "POST", body: JSON.stringify({ transaction_ids } satisfies Body<"POST /api/banking/reconciliations/{recon_id}/reconcile">) }),
      unreconcile: (id: string, transaction_ids: string[]) => request(`/api/banking/reconciliations/${id}/unreconcile`, { method: "POST", body: JSON.stringify({ transaction_ids } satisfies Body<"POST /api/banking/reconciliations/{recon_id}/unreconcile">) }),
      complete: (id: string) => request(`/api/banking/reconciliations/${id}/complete`, { method: "POST" }),
      /** Undo a completion so a certified period can be corrected. Partner-only;
       *  a substantive reason is required and the frozen snapshot is preserved. */
      reopen: (id: string, reason: string) =>
        request(`/api/banking/reconciliations/${id}/reopen`, { method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/banking/reconciliations/{recon_id}/reopen">) }),
      exportCsv: (id: string) => downloadFile(`/api/banking/reconciliations/${id}/report.csv`, `reconciliation-${id}.csv`),
      exportPdf: (id: string) => downloadFile(`/api/banking/reconciliations/${id}/report.pdf`, `reconciliation-${id}.pdf`),
      /** Tie-out AS IF these transactions were also reconciled. Read-only —
       *  computed by the same tie-out the real reconcile uses, so the preview
       *  can never disagree with the result. */
      preview: (id: string, transaction_ids: string[]) =>
        request(`/api/banking/reconciliations/${id}/preview`, { method: "POST", body: JSON.stringify({ transaction_ids } satisfies Body<"POST /api/banking/reconciliations/{recon_id}/preview">), asked: "read" }),
      /** Every certification this session has carried, newest first. */
      history: (id: string) => request(`/api/banking/reconciliations/${id}/history`),
    },
  },
  // Phase 4.4 — Compliance & Engagement operations (canonical = compliance_records).
  // Thin wrappers; all due-date/aggregation/workflow logic is server-side.
  // Never auto-submits to any government portal — markFiled records that a
  // CA has confirmed a return was filed, it never files anything itself.
  complianceOps: {
    dashboard: () => request("/api/compliance/dashboard"),
    /** Unfiled GST returns at or near the three-year bar (CGST Act ss.37(5), 39(11), 44(2); POST-B-095). The server decides which,
     *  and its words are shown. */
    gstFilingBar: (clientId?: string) =>
      request<ApiResp<GstFilingBar>>(`/api/compliance/obligations/gst-filing-bar${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`),
    /** What one client's calendar does not list for the year, or assumes (POST-A-852). The server's sentences. */
    obligationNotes: (clientId: string) =>
      request<ApiResp<{ notes: string[] }>>(`/api/compliance/obligations/notes?client_id=${encodeURIComponent(clientId)}`),
    obligations: (params?: Record<string, string>) =>
      request(`/api/compliance/obligations${params ? "?" + new URLSearchParams(params) : ""}`),
    // The obligations bucketed upcoming / overdue / completed. `date_from` and
    // `date_to` (YYYY-MM-DD, both or neither) bound upcoming and completed by due
    // date so a month grid asks for a month; the overdue bucket is never bounded,
    // because an obligation is overdue whichever month the screen shows.
    calendar: (params?: { client_id?: string; date_from?: string; date_to?: string }) => {
      const q = new URLSearchParams();
      if (params?.client_id) q.set("client_id", params.client_id);
      if (params?.date_from) q.set("date_from", params.date_from);
      if (params?.date_to) q.set("date_to", params.date_to);
      const qs = q.toString();
      return request<ApiResp<unknown>>(`/api/compliance/obligations/calendar${qs ? `?${qs}` : ""}`);
    },
    // The same obligations as an iCalendar file (one all-day event each) for Outlook, Google Calendar or a phone: overdue ones are
    // always in it, filed ones only with include_completed, and with no window it covers today and a year ahead. The server builds
    // the file; the browser only saves it.
    exportCalendar: (params?: { client_id?: string; date_from?: string; date_to?: string; include_completed?: boolean }) => {
      const q = new URLSearchParams();
      if (params?.client_id) q.set("client_id", params.client_id);
      if (params?.date_from) q.set("date_from", params.date_from);
      if (params?.date_to) q.set("date_to", params.date_to);
      if (params?.include_completed) q.set("include_completed", "true");
      const qs = q.toString();
      return downloadFile(`/api/compliance/obligations/calendar.ics${qs ? `?${qs}` : ""}`, "compliance-calendar.ics");
    },
    // The same obligations as a spreadsheet (one row each, oldest due date first) for a CA who sorts, filters or sends them: the same
    // selection as the file above, because the server picks both from one function. The server builds the file; the browser only saves it.
    exportCalendarCsv: (params?: { client_id?: string; date_from?: string; date_to?: string; include_completed?: boolean }) => {
      const q = new URLSearchParams();
      if (params?.client_id) q.set("client_id", params.client_id);
      if (params?.date_from) q.set("date_from", params.date_from);
      if (params?.date_to) q.set("date_to", params.date_to);
      if (params?.include_completed) q.set("include_completed", "true");
      const qs = q.toString();
      return downloadFile(`/api/compliance/obligations/calendar.csv${qs ? `?${qs}` : ""}`, "compliance-calendar.csv");
    },
    generate: (params?: Record<string, string>) =>
      request(`/api/compliance/obligations/generate${params ? "?" + new URLSearchParams(params) : ""}`, { method: "POST" }),
    /** Who prepares, reviews and approves it. A person left out stays; null takes them off. */
    assign: (id: string, body: { preparer_id?: string | null; reviewer_id?: string | null; approver_id?: string | null }) =>
      request<ApiResp<unknown>>(`/api/compliance/obligations/${id}/assign`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/compliance/obligations/{record_id}/assign">) }),
    transition: (id: string, status: string) =>
      request<ApiResp<ObligationFilingResult>>(`/api/compliance/obligations/${id}/transition`, {
        method: "POST", body: JSON.stringify({ status } satisfies Body<"POST /api/compliance/obligations/{record_id}/transition">),
      }),
    /** `filedDate` (YYYY-MM-DD) is REQUIRED by the server for a GSTR-1/3B —
     *  see ObligationFilingResult. Sent for every obligation, because the CA is
     *  always asked for it. */
    markFiled: (id: string, opts: { acknowledgementNo?: string; filedDate?: string } = {}) =>
      request<ApiResp<ObligationFilingResult>>(`/api/compliance/obligations/${id}/mark-filed`, {
        method: "POST",
        body: JSON.stringify({
          acknowledgement_no: opts.acknowledgementNo ?? null,
          filed_date: opts.filedDate ?? null,
        } satisfies Body<"POST /api/compliance/obligations/{record_id}/mark-filed">),
      }),
    /** Takes back a recorded filing on a statutory DEPOSIT (`POST /obligations/{id}/reopen`, `compliance.approve`). The reason is
     *  required by the server. A refusal (422 for a type with a filing record behind it, 403 without the right) is thrown as an
     *  Error carrying the server's sentence. */
    reopen: (id: string, reason: string) =>
      request<ApiResp<{ obligation: Record<string, unknown>; message: string }>>(`/api/compliance/obligations/${id}/reopen`, {
        method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/compliance/obligations/{record_id}/reopen">),
      }),
    /** Records, with a reason, that an advance-tax obligation is not owed by the client (`compliance.approve`, POST-A-267 item 4). */
    notRequired: (id: string, reason: string) =>
      request<ApiResp<{ obligation: Record<string, unknown>; message: string }>>(`/api/compliance/obligations/${id}/not-required`, {
        method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/compliance/obligations/{record_id}/not-required">),
      }),
    /** What the books hold for each of a client's open monthly TDS deposits whose month has ended, keyed by obligation id
     *  (POST-A-674): `no_tax`, `tax` or `wait`, with the server's sentence. It records nothing. */
    tdsMonthBooks: (clientId: string) =>
      request<ApiResp<{ months: Record<string, { state: string; sentence: string; deducted_paise: number | null }>; caution: string }>>(
        `/api/compliance/tds-month-books?client_id=${encodeURIComponent(clientId)}`),
    /** Takes a "not required" record back, with a reason; the obligation returns to Not Started. */
    requiredAgain: (id: string, reason: string) =>
      request<ApiResp<{ obligation: Record<string, unknown>; message: string }>>(`/api/compliance/obligations/${id}/required-again`, {
        method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/compliance/obligations/{record_id}/required-again">),
      }),
    /** Which obligation types the reopen door accepts (and the not-required door, `not_requirable_types`), so the screen offers each
     *  only on those and holds no list of its own. */
    reopenableTypes: () =>
      request<ApiResp<{ obligation_types: string[]; not_requirable_types?: string[]; max_reason_chars: number }>>(`/api/compliance/reopenable-types`),
    /** What each obligation key is called on a screen ("GSTR3B" is "GSTR-3B"), the server's one list (POST-A-687). */
    obligationNames: () => request<ApiResp<{ names: Record<string, string> }>>(`/api/compliance/obligation-names`),
    /** What one client has due next in GST or TDS, from the calendar's own records (POST-A-688). */
    nextDue: (clientId: string, area: "gst" | "tds") =>
      request<ApiResp<NextDue>>(`/api/compliance/next-due?client_id=${encodeURIComponent(clientId)}&area=${area}`),
    runEscalations: () => request("/api/compliance/run-escalations", { method: "POST" }),
    /** The caller's own open obligations, the ones they are named on as preparer, reviewer or approver (POST-A-206). */
    mine: () => request<ApiResp<Record<string, unknown>>>(`/api/compliance/obligations/mine`),
    /** Work an obligation as one task with its stages as a checklist; the open one it already has, if any (POST-A-206). */
    workAsTask: (recordId: string) => request<ApiResp<{ task: { id: string; title: string }; checklist: TaskChecklist; created: boolean }>>(
      `/api/compliance/obligations/${encodeURIComponent(recordId)}/work`, { method: "POST" }),
    /** The stages each kind of obligation is worked in at this firm, and when its task is made (POST-A-206). */
    stages: () => request<ApiResp<ObligationStages>>("/api/compliance/obligation-stages"),
    saveStages: (kind: string, body: { stages: string[] | null; make_task_days_before: number | null }) =>
      request<ApiResp<ObligationKind>>(`/api/compliance/obligation-stages/${encodeURIComponent(kind)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/compliance/obligation-stages/{obligation_type}">) }),
  },
  // R3.13c — canonical client health engine (Product Bible Ch.16, routers/health.py).
  // Replaces the frontend's direct-Supabase health-score-compute.ts.
  health: {
    client: (clientId: string) => request(`/api/health/clients/${clientId}`),
    scores: () => request("/api/health/scores"),
    calculate: (clientId: string) => request(`/api/health/scores/${clientId}/calculate`, { method: "POST" }),
  },
  // Note: the unversioned `documentIntelligence` wrapper (client-side, unused
  // by any page) that pointed at the /api/document-intelligence paths was removed in
  // the R2.8 fix phase — that backend router was a retired, undisclosed 4th
  // extraction generation serving hardcoded fabricated data. Real document
  // extraction lives at /api/document-intelligence-v1 and
  // /api/document-intelligence-v2 (called directly via fetch() from the
  // pages that use them, e.g. app/clients/[id]/purchases/page.tsx).
  risks: {
    // The firm-wide statutory register, and the only route on this prefix: the five over the risks recorded against
    // documents (list, stats, one client's, the firm's score and the update) were retired on 22-11-2026 (POST-A-548).
    // No screen called them and nothing records such a risk; see routers/risks.py.
    register: () => request("/api/risks/register"),
  },
  aiInsights: {
    list: (params?: Record<string, string>) => request(`/api/ai-insights${params ? "?" + new URLSearchParams(params) : ""}`),
    generate: (clientId: string) => request(`/api/ai-insights/generate/${clientId}`, { method: "POST" }),
    acknowledge: (id: string) => request(`/api/ai-insights/${id}/acknowledge`, { method: "PATCH" }),
    dismiss: (id: string) => request(`/api/ai-insights/${id}/dismiss`, { method: "PATCH" }),
  },
  notifications: {
    list: (unreadOnly?: boolean) => request(`/api/notifications${unreadOnly ? "?unread_only=true" : ""}`),
    markRead: (id: string) => request(`/api/notifications/${id}/read`, { method: "PATCH" }),
    markAllRead: () => request("/api/notifications/read-all", { method: "PATCH" }),
    /** Which of the practice's own mail THIS person gets, event by event, and
     *  whether they chose it or it is the event's default. */
    emailPreferences: () =>
      request<ApiResp<{ events: EmailPreferenceEvent[]; mail_enabled?: boolean }>>("/api/notifications/email-preferences"),
    setEmailPreference: (event_type: string, email_enabled: boolean) =>
      request<ApiResp<{ events: EmailPreferenceEvent[]; mail_enabled?: boolean }>>("/api/notifications/email-preferences", {
        method: "PUT", body: JSON.stringify({ event_type, email_enabled } satisfies Body<"PUT /api/notifications/email-preferences">),
      }),
    /** The mails the product sent THIS person: "why did I not get it?". */
    emailLog: (limit = 50) =>
      request<ApiResp<{ sent: EmailLogRow[] }>>(`/api/notifications/email-log?limit=${limit}`),
  },
  // `copilot.chat` (the chat route of the ai-copilot router) was removed with ai-10: no screen
  // called it — /copilot uses `copilotV2` — and its only product was an answer
  // plus a keyword-matched list of "suggested actions" with no link behind any of
  // them. `clientChat` went before it: that endpoint posted a single client's
  // name, GSTIN and PAN to Groq and now returns 410. An unused helper that still
  // builds the URL is the thing someone wires a button to next.
  payroll: {
    /** POST-B-147: the salary TDS certificates uploaded from TRACES, shown to employees in the portal once a member shows them. */
    taxCertificates: {
      list: (clientId: string, financialYear: string) =>
        request<ApiResp<SalaryTaxCertificateList>>(
          `/api/payroll/tax-certificates?${new URLSearchParams({ client_id: clientId, financial_year: financialYear, limit: "500" })}`),
      /** Multipart (client_id, financial_year, files), so the browser sets the boundary: it cannot go through `request`. */
      upload: async (form: FormData, onProgress?: (p: UploadProgress) => void) => {
        const { data: { session } } = await supabase.auth.getSession();
        const res = await uploadForm(`${BASE_URL}/api/payroll/tax-certificates`, session?.access_token, form, onProgress);
        if (!res.ok) throw new Error(await errorMessage(res));
        return jsonPlain<ApiResp<SalaryTaxCertificateUpload>>(res, "write");
      },
      assign: (id: string, employeeId: string | null) =>
        request<ApiResp<SalaryTaxCertificate>>(`/api/payroll/tax-certificates/${encodeURIComponent(id)}`,
          { method: "PATCH", body: JSON.stringify({ employee_id: employeeId } satisfies Body<"PATCH /api/payroll/tax-certificates/{certificate_id}">) }),
      show: (certificateIds: string[]) =>
        request<ApiResp<{ shown: string[]; not_shown: { id: string; reason: string }[];
          register?: { id: string; register: string; why: string | null }[] }>>(
          "/api/payroll/tax-certificates/show", { method: "POST", body: JSON.stringify({ certificate_ids: certificateIds } satisfies Body<"POST /api/payroll/tax-certificates/show">) }),
      withdraw: (id: string) =>
        request<ApiResp<SalaryTaxCertificate>>(`/api/payroll/tax-certificates/${encodeURIComponent(id)}/withdraw`,
          { method: "POST" }),
      remove: (id: string) =>
        request<ApiResp<{ deleted: string }>>(`/api/payroll/tax-certificates/${encodeURIComponent(id)}`, { method: "DELETE" }),
      downloadUrl: (id: string) =>
        request<ApiResp<{ download_url: string | null }>>(`/api/payroll/tax-certificates/${encodeURIComponent(id)}/download-url`),
    },
    /** The papers kept with an employee (POST-A-736), the payroll tier's alone. Read through `lib/payroll/employeePapers`. */
    employeePapers: {
      list: (employeeId: string) => request<ApiResp<unknown>>(`/api/payroll/employee-papers/${encodeURIComponent(employeeId)}`),
      /** Multipart (file, kind, name), so the browser sets the boundary: it cannot go through `request`. */
      add: async (employeeId: string, form: FormData, onProgress?: (p: UploadProgress) => void) => {
        const { data: { session } } = await supabase.auth.getSession();
        const res = await uploadForm(`${BASE_URL}/api/payroll/employee-papers/${encodeURIComponent(employeeId)}`, session?.access_token, form, onProgress);
        if (!res.ok) throw new Error(await errorMessage(res));
        return jsonPlain<ApiResp<unknown>>(res, "write");
      },
      link: (employeeId: string, paperId: string) =>
        request<ApiResp<{ download_url: string }>>(`/api/payroll/employee-papers/${encodeURIComponent(employeeId)}/${encodeURIComponent(paperId)}/download-url`),
      takeOff: (employeeId: string, paperId: string) =>
        request<ApiResp<unknown>>(`/api/payroll/employee-papers/${encodeURIComponent(employeeId)}/${encodeURIComponent(paperId)}/remove`, { method: "POST" }),
    },
    /** POST-A-082 — what each employee had been paid and had deducted this financial year BEFORE the client's payroll ran
     *  here. A record the CA enters, not a run. The server says what it carries and what it does not. */
    openingPositions: (clientId: string, financialYear: string) =>
      request<ApiResp<OpeningPositions>>(
        `/api/payroll/opening-positions?${new URLSearchParams({ client_id: clientId, financial_year: financialYear })}`),
    saveOpeningPositions: (body: { client_id: string; rows: OpeningPositionInput[] }) =>
      request<ApiResp<{ saved: number; does_not_carry: string }>>(
        "/api/payroll/opening-positions", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/opening-positions">) }),
    /** A spreadsheet of opening positions, its cells as text, read and refused whole by the server (POST-A-082, part 2). */
    importOpeningPositions: (clientId: string, rows: Record<string, string>[], dryRun = false) =>
      request<ApiResp<{ ok: boolean; problems: string[]; recorded?: number; would_record?: number; does_not_carry?: string }>>(
        "/api/payroll/opening-positions/import", {
          method: "POST",
          body: JSON.stringify({ client_id: clientId, rows, dry_run: dryRun } satisfies Body<"POST /api/payroll/opening-positions/import">),
        }),
    deleteOpeningPosition: (clientId: string, employeeId: string, financialYear: string) =>
      request<ApiResp<{ deleted: number }>>(
        `/api/payroll/opening-positions/${encodeURIComponent(employeeId)}?${new URLSearchParams({ client_id: clientId, financial_year: financialYear })}`,
        { method: "DELETE" }),
    /** POST-A-084 — salary an employee reported from ANOTHER employer in the same year and the tax that employer deducted
     *  (Form 12B, or Form 122 from tax year 2026-27). A record the CA enters; the server says which figure to enter, what the
     *  record does and what it does not. */
    otherEmployerSalary: (clientId: string, financialYear: string) =>
      request<ApiResp<OtherEmployerSalaryList>>(
        `/api/payroll/other-employer-salary?${new URLSearchParams({ client_id: clientId, financial_year: financialYear })}`),
    recordOtherEmployerSalary: (body: OtherEmployerSalaryInput) =>
      request<ApiResp<OtherEmployerSalaryRow>>(
        "/api/payroll/other-employer-salary", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/other-employer-salary">) }),
    changeOtherEmployerSalary: (id: string, body: OtherEmployerSalaryInput) =>
      request<ApiResp<OtherEmployerSalaryRow>>(
        `/api/payroll/other-employer-salary/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/other-employer-salary/{record_id}">) }),
    deleteOtherEmployerSalary: (clientId: string, id: string) =>
      request<ApiResp<{ deleted: number }>>(
        `/api/payroll/other-employer-salary/${encodeURIComponent(id)}?${new URLSearchParams({ client_id: clientId })}`,
        { method: "DELETE" }),
    /** POST-A-806 — provident fund an employee pays above what the employer matches: recorded from a salary month, stopped, or removed when a mistake. */
    voluntaryPf: (clientId: string, employeeId: string) =>
      request<ApiResp<VoluntaryPfList>>(`/api/payroll/voluntary-pf?${new URLSearchParams({ client_id: clientId, employee_id: employeeId })}`),
    recordVoluntaryPf: (body: ContributionInput) =>
      request<ApiResp<ContributionRow>>("/api/payroll/voluntary-pf", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/voluntary-pf">) }),
    stopVoluntaryPf: (clientId: string, id: string, lastMonth: string) =>
      request<ApiResp<ContributionRow>>(
        `/api/payroll/voluntary-pf/${encodeURIComponent(id)}/stop`, { method: "POST", body: JSON.stringify({ client_id: clientId, last_month: lastMonth } satisfies Body<"POST /api/payroll/voluntary-pf/{choice_id}/stop">) }),
    removeVoluntaryPf: (clientId: string, id: string) =>
      request<ApiResp<{ removed: number }>>(
        `/api/payroll/voluntary-pf/${encodeURIComponent(id)}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
    /** POST-B-155 — what the employer pays into an employee's National Pension System account: recorded from a salary month, stopped, or removed when a mistake. */
    employerNps: (clientId: string, employeeId: string) =>
      request<ApiResp<EmployerNpsList>>(`/api/payroll/employer-nps?${new URLSearchParams({ client_id: clientId, employee_id: employeeId })}`),
    recordEmployerNps: (body: ContributionInput) =>
      request<ApiResp<ContributionRow>>("/api/payroll/employer-nps", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employer-nps">) }),
    stopEmployerNps: (clientId: string, id: string, lastMonth: string) =>
      request<ApiResp<ContributionRow>>(
        `/api/payroll/employer-nps/${encodeURIComponent(id)}/stop`, { method: "POST", body: JSON.stringify({ client_id: clientId, last_month: lastMonth } satisfies Body<"POST /api/payroll/employer-nps/{choice_id}/stop">) }),
    removeEmployerNps: (clientId: string, id: string) =>
      request<ApiResp<{ removed: number }>>(
        `/api/payroll/employer-nps/${encodeURIComponent(id)}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
    /** POST-A-086 — the client's own allowances and deductions, and what each employee has of them. */
    payHeads: (clientId: string) =>
      request<ApiResp<PayHeadList>>(`/api/payroll/pay-heads?${new URLSearchParams({ client_id: clientId })}`),
    addPayHead: (body: PayHeadInput) =>
      request<ApiResp<PayHead>>("/api/payroll/pay-heads", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/pay-heads">) }),
    changePayHead: (id: string, body: PayHeadInput) =>
      request<ApiResp<PayHead>>(`/api/payroll/pay-heads/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/pay-heads/{head_id}">) }),
    removePayHead: (clientId: string, id: string) =>
      request<ApiResp<{ removed: number }>>(
        `/api/payroll/pay-heads/${encodeURIComponent(id)}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
    givePayHead: (id: string, body: { client_id: string; employee_ids: string[]; amount_paise: number | null; from_month: string; last_month?: string | null }) =>
      request<ApiResp<{ given: number }>>(`/api/payroll/pay-heads/${encodeURIComponent(id)}/give`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/pay-heads/{head_id}/give">) }),
    employeePayHeads: (clientId: string, employeeId: string) =>
      request<ApiResp<EmployeePayHeads>>(
        `/api/payroll/pay-heads/employee/${encodeURIComponent(employeeId)}?${new URLSearchParams({ client_id: clientId })}`),
    endPayHeadAmount: (clientId: string, id: string, lastMonth: string) =>
      request<ApiResp<EmployeePayHeadAmount>>(
        `/api/payroll/pay-heads/amounts/${encodeURIComponent(id)}/end`, { method: "POST", body: JSON.stringify({ client_id: clientId, last_month: lastMonth } satisfies Body<"POST /api/payroll/pay-heads/amounts/{amount_id}/end">) }),
    removePayHeadAmount: (clientId: string, id: string) =>
      request<ApiResp<{ removed: number }>>(
        `/api/payroll/pay-heads/amounts/${encodeURIComponent(id)}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
    /** POST-B-152 — how often the client files professional tax in one state, and the year that answer is for; null clears both. The
     *  answer puts that year's dates on the compliance calendar, and `calendar` is the server's sentence about what it did. */
    savePtFilingFrequency: (body: Body<"PUT /api/payroll/statutory-identity/pt">) =>
      request<ApiResp<{ calendar?: string | null }>>("/api/payroll/statutory-identity/pt", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/statutory-identity/pt">) }),
    /** PAY-23 — the annual statutory bonus register (Payment of Bonus Act
     *  1965). Who is owed, who is out and why, §19's due date and the
     *  employer's own §10/§11 rate. Every sentence is the server's; the
     *  browser spells no section and no threshold. */
    bonusRegister: (params: Record<string, string>) =>
      request<ApiResp<BonusRegister>>(
        `/api/payroll/bonus-register?${new URLSearchParams(params)}`),
    /** `rate_bps` null applies the statutory minimum: §10's figure lives on the server only, and a default here would be a second copy of it.
     *  `governing_law` is which law is followed, for the one year that can be under either; null is not recorded. */
    saveBonusDeclaration: (body: Body<"PUT /api/payroll/bonus-declaration">) =>
      request<ApiResp<unknown>>("/api/payroll/bonus-declaration",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/bonus-declaration">) }),
    /** Forfeiture of the WHOLE bonus on DISMISSAL for one of the grounds the
     *  law names. The ground list comes back on the register as
     *  `section_9_grounds`; the browser holds none of its own. */
    saveBonusDisqualification: (body: {
      client_id: string; employee_id: string; accounting_year: string;
      ground: string; dismissed_on: string; notes?: string | null;
    }) =>
      request<ApiResp<unknown>>("/api/payroll/bonus-disqualification",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/bonus-disqualification">) }),
    removeBonusDisqualification: (params: Record<string, string>) =>
      request<ApiResp<unknown>>(
        `/api/payroll/bonus-disqualification?${new URLSearchParams(params)}`,
        { method: "DELETE" }),
    /** One employee's §192 projection for a financial year. Served, never
     *  computed here — the browser's own ladder went stale the day the
     *  Finance Act moved and said nothing. */
    tdsProjection: (clientId: string, employeeId: string, financialYear: string) =>
      request<ApiResp<PayrollTdsProjection>>(
        `/api/payroll/tds-projection?client_id=${encodeURIComponent(clientId)}` +
        `&employee_id=${encodeURIComponent(employeeId)}` +
        `&financial_year=${encodeURIComponent(financialYear)}`),
    // client_id omitted -> every client in the firm (firm-wide dashboard);
    // client_id given -> scoped to one client (per-client workspace).
    listEmployees: (clientId?: string, includeInactive?: boolean) => {
      const p = new URLSearchParams();
      if (clientId) p.set("client_id", clientId);
      if (includeInactive) p.set("include_inactive", "true");
      const qs = p.toString();
      return request(`/api/payroll/employees${qs ? `?${qs}` : ""}`);
    },
    createEmployee: (body: Body<"POST /api/payroll/employees">) =>
      request("/api/payroll/employees", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees">) }),
    updateEmployee: (id: string, body: Body<"PATCH /api/payroll/employees/{employee_id}">) =>
      request(`/api/payroll/employees/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/payroll/employees/{employee_id}">) }),
    deleteEmployee: (id: string) =>
      request(`/api/payroll/employees/${id}`, { method: "DELETE" }),
    /** The firm's OWN payroll as the Team screen needs it (POST-A-540): is there one, is it switched on, and each employee with
     *  the team member they are linked to. A Partner's alone; no pay, identifier or bank detail is in the answer. */
    practiceStaff: () => request("/api/payroll/practice-staff"),
    /** Say which team member an employee of the firm's own payroll is, or (null) that they are none. A link, never a merge. */
    linkStaff: (employeeId: string, staffUserId: string | null) =>
      request(`/api/payroll/employees/${employeeId}/staff-link`, { method: "PUT", body: JSON.stringify({ staff_user_id: staffUserId } satisfies Body<"PUT /api/payroll/employees/{employee_id}/staff-link">) }),
    listRuns: (clientId?: string) =>
      request(`/api/payroll/runs${clientId ? `?client_id=${clientId}` : ""}`),
    createRun: (body: { client_id: string; month: string }) =>
      request("/api/payroll/runs", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/runs">) }),
    getRunSlips: (runId: string) => request(`/api/payroll/runs/${runId}/slips`),
    /** The statutory table's five figures PER RUN, in one call.
     *
     *  What this replaced was one getRunSlips per run, issued concurrently on
     *  mount for a tab that is not the default, each returning every column of
     *  every payslip — to render a count, a gross, a TDS and two member
     *  counts. CLAUDE.md: what crosses the wire is the size of the ANSWER. */
    runSummaries: (params?: { client_id?: string; financial_year?: string }) => {
      const q = new URLSearchParams(
        Object.entries(params ?? {})
          .filter(([, v]) => v != null && v !== "")
          .map(([k, v]) => [k, String(v)]),
      ).toString();
      return request<ApiResp<{ runs: PayrollRunSummary[] }>>(
        `/api/payroll/runs/summary${q ? `?${q}` : ""}`);
    },
    /** One row per EMPLOYEE for a financial year, aggregated by the server,
     *  plus the years the firm has payroll for.
     *
     *  The year-end tab used to build this in the browser from every payslip
     *  the firm had ever produced. It is the one report tab whose ANSWER is
     *  smaller than its rows: a hundred employees over twelve months is 1,200
     *  payslips to render a hundred lines. */
    yearEndSummary: (params: { financial_year: string; client_id?: string }) => {
      const q = new URLSearchParams(
        Object.entries(params)
          .filter(([, v]) => v != null && v !== "")
          .map(([k, v]) => [k, String(v)]),
      ).toString();
      return request<ApiResp<{ rows: EmployeeYearTotalsRow[]; financial_years: string[] }>>(
        `/api/payroll/reports/year-end?${q}`);
    },
    /** Payslips for ONE run, ONE month or ONE employee.
     *
     *  Naming none of them is REFUSED with a 422 — see
     *  services/payroll_report_service.assert_narrowed. Both firm-level
     *  screens used to ask for every payslip the firm had ever produced. */
    slips: (params: {
      run_id?: string; month?: string; employee_id?: string;
      financial_year?: string; client_id?: string;
    }) => {
      const q = new URLSearchParams(
        Object.entries(params)
          .filter(([, v]) => v != null && v !== "")
          .map(([k, v]) => [k, String(v)]),
      ).toString();
      return request<ApiResp<{ slips: unknown[]; runs?: unknown[] }>>(
        `/api/payroll/slips?${q}`);
    },

    // Attendance goes through the API, not straight to PostgREST. The direct
    // write this replaced saved the page's WHOLE editor — which seeded a
    // confident 26/26 default row for every employee that had none — so one
    // Save asserted a full month for people nobody had looked at and
    // payroll_slips.attendance_entered (migration 324) then read true for all
    // of them. See domain/payroll/attendance.py.
    /** The firm-wide attendance sheet for one month ("2026-08"): every employee the caller may see (four columns, leavers
     *  included) and the rows entered. The server reads them in pages of its own and narrows them to the caller's clients. */
    attendanceBoard: (month: string, clientId?: string) =>
      // `clientId` is the client the screen was opened for (the link from a client's Payroll page). The firm-wide sheet leaves
      // the firm's own practice out; naming it is how a Partner reaches the practice's own roster (POST-A-532).
      request<ApiResp<PayrollAttendanceBoard>>(
        `/api/payroll/attendance-board?month=${encodeURIComponent(month)}${clientId ? `&client_id=${encodeURIComponent(clientId)}` : ""}`),
    /** One line per employee the caller may see: the entitlement recorded for a calendar year (null when none) and the leave
     *  taken in it, added up by the server. */
    // `clientId` as for `attendanceBoard`: the client the screen was opened for, so the practice's own staff are on the list.
    leaveLedger: (year: number, clientId?: string) =>
      request<ApiResp<PayrollLeaveLedger>>(`/api/payroll/leave-ledger?year=${year}${clientId ? `&client_id=${encodeURIComponent(clientId)}` : ""}`),
    getAttendance: (clientId: string, month: string) =>
      request(`/api/payroll/attendance?client_id=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`),
    // `rows` must carry ONLY the employees the CA actually touched. lop_days is
    // omitted and derived server-side; sending one that contradicts the others
    // is refused rather than corrected.
    saveAttendance: (body: Body<"PUT /api/payroll/attendance">) =>
      request("/api/payroll/attendance", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/attendance">) }),
    /** One employee's leave ALLOTMENT for a calendar year. A box left empty is `null`, "not recorded", and is stored as
     *  that; at least one of the three must be given. Through the API so that `payroll:write` and the per-person grid
     *  apply (POST-A-235); the browser no longer writes `leave_balances`. */
    saveLeaveBalance: (body: {
      employee_id: string;
      year: number;
      casual_leave_balance: number | null;
      sick_leave_balance: number | null;
      earned_leave_balance: number | null;
    }) => request("/api/payroll/leave-balance", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/leave-balance">) }),
    /** One-time and variable earnings — incentive, bonus, ex-gratia, arrears.
     *
     *  Through the API, never straight to PostgREST, because saving one is not
     *  saving a number: each row has to answer three separate questions that
     *  the browser must not guess — is it PF wages (EPF Act s.2(b)), is it ESI
     *  wages (ESI Act s.2(22), an INTERVAL test), is it salary (IT Act
     *  s.17(1)). `defaults` asks the server what the statute says; the row
     *  stores what was actually saved.
     */
    getOneTimeEarnings: (clientId: string, month: string) =>
      request(`/api/payroll/one-time-earnings?client_id=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`),
    /** Replaces the month's earnings FOR THE EMPLOYEES NAMED, in a row or in `cleared_employee_ids` (whose own are taken away); one not sent is untouched. */
    saveOneTimeEarnings: (body: Body<"PUT /api/payroll/one-time-earnings">) =>
      request("/api/payroll/one-time-earnings", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/one-time-earnings">) }),
    /** The least an hour of overtime may be paid at for each employee that month (section 14 of the Code on Wages, 2019), and how it is worked. */
    overtimeRates: (clientId: string, month: string) =>
      request<{ success: boolean; data: OvertimeRates; error: string | null }>(
        `/api/payroll/one-time-earnings/overtime-rates?client_id=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`),
    /** `month` ("YYYY-MM") decides which law answers: the Code on Social Security's s.2(88) from 21-11-2025. */
    oneTimeEarningDefaults: (kind: string, intervalMonths?: number | null, month?: string) =>
      request(`/api/payroll/one-time-earnings/defaults?kind=${encodeURIComponent(kind)}`
        + (intervalMonths ? `&payment_interval_months=${intervalMonths}` : "")
        + (month ? `&month=${encodeURIComponent(month)}` : "")),
    /** Where every client of this firm stands on one payroll month.
     *
     *  The FIRM grain — every other payroll read answers for one client. Two
     *  queries server-side for the whole firm, and scoped to the caller's own
     *  clients rather than merely their firm, so an Executive assigned to four
     *  does not read the headcount and net pay of forty.
     */
    /** THE EXCEPTION INDEX — which employees will make a statutory output fail.
     *
     *  Every statutory file payroll builds already refuses the rows it cannot
     *  honestly carry (the ECR a member with no UAN, Form 24Q a deductee with
     *  no valid PAN under §206AA). Each refusal is correct and each lands at
     *  FILE-BUILD time — on the 7th, with the run finalised and the journal
     *  posted. The information was on the employee master all along.
     */
    payrollEmployeeExceptions: (financialYear?: string) =>
      request(`/api/payroll/employee-exceptions${financialYear ? `?financial_year=${encodeURIComponent(financialYear)}` : ""}`),
    // `clientId` is the client whose own Payroll page is asking. The firm-wide answer leaves the firm's own practice out;
    // naming it is how the practice's page reads its own line (POST-A-532). Any other id changes nothing.
    payrollClientStates: (month?: string, clientId?: string) => {
      const q = [month ? `month=${encodeURIComponent(month)}` : "", clientId ? `client_id=${encodeURIComponent(clientId)}` : ""].filter(Boolean).join("&");
      return request(`/api/payroll/client-states${q ? `?${q}` : ""}`);
    },
    /** Switch payroll on or off for one client. PARTNER ONLY (migration 332).
     *
     *  Through the API and NOT PostgREST, and that is not a convention here —
     *  migration 332 revokes the column from `authenticated` outright, so a
     *  direct write is refused by PostgreSQL whatever the policies say. This is
     *  the only door, and rbac("payroll", "enable") is Partner-only behind it.
     */
    setPayrollEnabled: (body: { client_id: string; enabled: boolean; note?: string }) =>
      request("/api/payroll/enablement", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/enablement">) }),
    savePayrollSettings: (body: { client_id: string; inputs_due_day?: number | null; employer_pf_in_half_test?: boolean | null }) =>
      request<ApiResp<{ employer_pf_in_half_test?: boolean | null }>>("/api/payroll/attendance/settings", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/attendance/settings">) }),

    /** The one point the definition of wages leaves to the employer (POST-A-768): the question, the two answers and what each rests on. */
    wageDefinition: (clientId: string) =>
      request<ApiResp<WageDefinition>>(`/api/payroll/wage-definition?client_id=${encodeURIComponent(clientId)}`),
    /** Whether the client pays provident fund at 12% or is one of the few at 10%, and from which salary month (POST-A-933). */
    pfRate: (clientId: string) => request<ApiResp<PfRate>>(`/api/payroll/pf-rate?client_id=${encodeURIComponent(clientId)}`),
    savePfRate: (body: { client_id: string; kind: string | null; first_month: string | null; last_month: string | null }) =>
      request<ApiResp<PfRate>>("/api/payroll/pf-rate", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/pf-rate">) }),
    /** Every State an employee may work in, and what payroll works out there and what it does not (POST-A-996). */
    workStates: () => request<ApiResp<Data<"GET /api/payroll/work-states">>>("/api/payroll/work-states"),
    /** Whether the Labour Welfare Fund Act of each State held reaches the client (POST-A-934). */
    labourWelfareFund: (clientId: string) => request<ApiResp<LwfAnswer>>(`/api/payroll/labour-welfare-fund?client_id=${encodeURIComponent(clientId)}`),
    saveLabourWelfareFund: (body: { client_id: string; state: string; reached: boolean; since: string | null; number: string | null }) =>
      request<ApiResp<LwfAnswer>>("/api/payroll/labour-welfare-fund", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/labour-welfare-fund">) }),
    /** The amounts a firm recorded for a State whose Act is not held here (POST-B-159). */
    labourWelfareFundAmounts: () => request<ApiResp<LwfFirmAnswer>>("/api/payroll/labour-welfare-fund/amounts"),
    saveLabourWelfareFundAmounts: (body: LwfAmountsBody) =>
      request<ApiResp<LwfFirmAnswer>>("/api/payroll/labour-welfare-fund/amounts", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/labour-welfare-fund/amounts">) }),
    removeLabourWelfareFundAmounts: (state: string, effectiveFrom: string) =>
      request<ApiResp<LwfFirmAnswer>>(`/api/payroll/labour-welfare-fund/amounts?state=${encodeURIComponent(state)}&effective_from=${encodeURIComponent(effectiveFrom)}`, { method: "DELETE" }),
    finalizeRun: (runId: string) =>
      request(`/api/payroll/runs/${runId}/finalize`, { method: "POST" }),
    /** Who has been emailed that their payslip is ready, and the send to whoever was missed (POST-B-158). */
    payslipEmails: (runId: string) => request<ApiResp<PayslipEmails>>(`/api/payroll/runs/${runId}/payslip-emails`),
    sendPayslipEmails: (runId: string) => request<ApiResp<PayslipEmails>>(`/api/payroll/runs/${runId}/payslip-emails`, { method: "POST" }),
    disburseRun: (runId: string, body: { bank_account_id: string; payment_date?: string; payment_reference?: string }) =>
      request(`/api/payroll/runs/${runId}/disburse`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/runs/{run_id}/disburse">) }),
    /** Reverse a finalized or paid run. PARTNER ONLY.
     *
     *  The endpoint has existed and been complete since the payroll module was
     *  built — it reverses the disbursement journal, then the accrual, and
     *  reopens the run at 'review' — and NOTHING in the frontend called it. So
     *  every refusal that ends "Reverse the run first" (attendance, one-time
     *  earnings) pointed at something a CA had no way to do.
     */
    reverseRun: (runId: string, reason?: string) =>
      request(`/api/payroll/runs/${runId}/reverse`, {
        method: "POST",
        // The reason the CA wrote in the prompt. It used to be asked for, checked for length and then dropped:
        // the request carried no body, and the screen said the server records it. The body is optional, so a
        // caller with nothing to say still posts exactly what it always did.
        ...(reason && reason.trim() ? { body: JSON.stringify({ reason: reason.trim() }) } : {}),
      }),
    /** Finish the loan write-down a release did not complete (POST-A-253). PARTNER ONLY.
     *
     *  A release claims the run and writes each borrower's balance down afterwards. If that was interrupted the run
     *  carries `loan_writedown_owed_at`, and this finishes it: safe to press twice, it skips every loan already on
     *  record for the run. */
    writeDownLoans: (runId: string) =>
      request(`/api/payroll/runs/${runId}/loan-writedown`, { method: "POST" }),
    /** THE MONTH-END PACK, in one action.
     *
     *  downloadPayslip below is right for one employee asking for theirs. This
     *  is for the CA who has thirty and was clicking thirty times — and getting
     *  thirty files called `payslip-2026-08.pdf`, because that endpoint's
     *  filename carries the month and not the person.
     *
     *  Returns the employees whose payslip could not be rendered. The zip still
     *  holds the ones that worked — twenty-nine payslips are worth having — but
     *  a zip quietly one file short is a trap nobody counts their way out of,
     *  so the names come back and the caller has to say them.
     */
    downloadRunPayslips: async (runId: string, month?: string): Promise<string[]> => {
      const headers = await downloadFile(
        `/api/payroll/runs/${runId}/payslips.zip`,
        `payslips-${month ?? runId}.zip`);
      const problems = headers.get("X-Payslip-Problems");
      return problems ? problems.split("; ").filter(Boolean) : [];
    },
    /** The salary register as a file. It goes to the client, into the audit
     *  file, and beside the bank advice; the JSON endpoint could only be read
     *  on a screen and retyped. */
    downloadSalaryRegister: (clientId: string, month: string) =>
      downloadFile(
        `/api/payroll/reports/salary-register.csv?client_id=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`,
        `salary-register-${month}.csv`),
    /** PAY-27 — why is this month bigger than last month, and by whom. The
     *  BASELINE must be a released run and the month being looked at need not
     *  be; every reason, every threshold and the comparison itself are the
     *  server's. */
    monthOnMonth: (params: Record<string, string>) =>
      request<ApiResp<PayrollMonthOnMonth>>(
        `/api/payroll/reports/month-on-month?${new URLSearchParams(params)}`),
    /** PAY-27 — what each department cost. Gross and the EMPLOYER's own
     *  contributions apart, because they are two debits and two accounts
     *  (PAY-25); net pay is not cost and is deliberately absent. */
    departmentCost: (params: Record<string, string>) =>
      request<ApiResp<PayrollDepartmentCost>>(
        `/api/payroll/reports/department-cost?${new URLSearchParams(params)}`),
    /** PAY-27 — who this run pays and who it CANNOT. Prepare-only: the file
     *  below is uploaded to the firm's own bank by a person. */
    bankAdvice: (params: Record<string, string>) =>
      request<ApiResp<PayrollBankAdvice>>(
        `/api/payroll/reports/bank-advice?${new URLSearchParams(params)}`),
    /** The payment file itself. Only the payable rows: an employee who cannot
     *  be paid by transfer is named in `bankAdvice` above and is NOT a row
     *  with blanks, because some banks drop such a row silently and leave the
     *  CA believing everybody was paid. */
    downloadBankAdvice: (clientId: string, month: string) =>
      downloadFile(
        `/api/payroll/reports/bank-advice.csv?client_id=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`,
        `bank-advice-${month}.csv`),
    /** THE EMPLOYEE MASTER, AS ONE FILE AND ONE DECISION.
     *
     *  This replaces a browser-side validator (`buildEmployees`) and a loop
     *  that POSTed /employees once per row. Three problems with that, and the
     *  third is the one that hurt: business logic in the frontend; one
     *  Singapore-to-Mumbai round trip per employee; and IT ACCEPTED PART OF A
     *  FILE — thirty-one of fifty employees landed and the CA had no way to
     *  tell which nineteen were missing. Re-importing the corrected file then
     *  made a second copy of the thirty-one.
     *
     *  Migration 333's `employee_code` is what fixed that: a row whose code is
     *  already on file UPDATES rather than duplicates.
     *
     *  A refusal is a 422 whose message names every offending row. `dryRun`
     *  shows what a clean file would do before anything is written.
     */
    importEmployees: (clientId: string, rows: Record<string, string>[], dryRun = false) =>
      request<{ success: boolean; data: {
        ok: boolean; problems: string[];
        created?: number; updated?: number;
        would_create?: number; would_update?: number;
        /** What went in as it stands and is worth a second look, a sentence a row (POST-A-937). */
        notices?: string[];
      } }>(`/api/payroll/employees/import`, {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, rows, dry_run: dryRun } satisfies Body<"POST /api/payroll/employees/import">),
      }),
    /** THE 24Q WORKING PAPER, BUILT BY THE SERVER.
     *
     *  It used to be built in the browser — `generateTds24QData` on the payroll
     *  page — from whatever payslips that screen had loaded, and it disagreed
     *  with domain/payroll/form24q on the thing that matters: it wrote
     *  "PAN NOT AVAILABLE" into the PAN column and carried on. §206AA requires
     *  tax at the HIGHER of the specified rate or 20% where PAN is not
     *  furnished, so a row declaring tax deducted at slab rates against no PAN
     *  declares a SHORT deduction, and the employer carries it. It also never
     *  looked for a §192 challan and never checked the runs were finalised.
     *
     *  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working paper, not a
     *  return; nothing here files anything.
     */
    download24QWorkingPaper: (clientId: string, financialYear: string, quarter: string) =>
      downloadFile(
        `/api/payroll/24q-source.csv?client_id=${encodeURIComponent(clientId)}`
        + `&financial_year=${encodeURIComponent(financialYear)}`
        + `&quarter=${encodeURIComponent(quarter)}`,
        `24Q-${financialYear}-${quarter}.csv`),
    downloadEmployeeImportTemplate: () =>
      downloadFile("/api/payroll/employees/import-template.csv",
                   "employee-import-template.csv"),
    downloadPayslip: (slipId: string, fallbackFilename = `payslip-${slipId}.pdf`) =>
      downloadFile(`/api/payroll/salary-slips/${slipId}/pdf`, fallbackFilename),

    /** The EPFO ECR and the ESIC return, BUILT BY THE SERVER.
     *
     *  Both used to be generated in the browser, and the browser's rules were
     *  the ones the backend had already fixed: NCP_DAYS hardcoded to 0, PAN in
     *  the MEMBER_ID field that wants a UAN, EPF wages on basic alone rather
     *  than basic + DA (EPF Act s.6), and ESI eligibility from the current
     *  month's gross instead of the Rule 50 contribution period. A statutory
     *  remittance file is the last place a second implementation belongs.
     *
     *  Neither returns a file. Both return the text WITH `problems` and
     *  `filable`, because a CA needs to see which members the file cannot
     *  carry BEFORE the portal rejects the batch — and a run that is not
     *  finalised is refused outright (409), since the ECR reports
     *  contributions actually made. */
    runEcr: (runId: string) => request(`/api/payroll/runs/${runId}/ecr`),
    runEsic: (runId: string) => request(`/api/payroll/runs/${runId}/esic`),

    /** THE HANDOFF (Track F, phase F3) — what a CA types, where, with the
     *  portal open in the next tab.
     *
     *  Of the seven steps between correct books and a closed obligation, six
     *  are ours; step 4 is this one and nothing did it. The CA used to open the
     *  register for the figures, Setup for the establishment code, Outputs for
     *  the file, three government portals and a spreadsheet to track which of
     *  them were done.
     *
     *  ASSEMBLED ON THE SERVER, and this client only renders it. Which
     *  obligations a month raises, in what order, with which warnings, is a
     *  statutory judgement: professional tax has a due date only for a state whose
     *  own text has been read, ESI's period is not the wage month, and EPFO's blocking rule can
     *  make a correct file unacceptable today. See domain/payroll/handoff.py.
     *
     *  It carries NO credential field and NO OTP field, and both the domain
     *  tests and the endpoint tests assert that structurally. */
    runHandoff: (runId: string) =>
      request<ApiResp<StatutoryHandoff>>(`/api/payroll/runs/${runId}/handoff`),

    /** Record a remittance the CA made AT THE PORTAL, after they made it.
     *  Transmits nothing. Recording the payment updates the filing rather than
     *  adding a row: filing the return and paying the challan are two entries
     *  about one remittance. */
    recordRemittance: (clientId: string, body: {
      scheme: "esic" | "professional_tax" | "epf" | "lwf"; wage_month: string;
      state?: string | null; status?: "submitted" | "paid";
      submitted_on?: string | null; paid_on?: string | null;
      challan_number?: string | null; challan_date?: string | null;
      amount_paise?: number; run_id?: string | null; notes?: string | null;
    }) => request<ApiResp<{
      client_id: string; remittance: Remittance;
      /** What became of the wage month's deposit obligation (ESI, EPF or a state's professional tax) on the compliance calendar (POST-A-267): the server's sentence,
       *  shown as written, and its own judgement of whether somebody has something to do about it. Empty when there is nothing
       *  to say (a professional-tax remittance, one only submitted, or an obligation already filed). */
      compliance_obligations?: { message: string; needs_action?: boolean; closed?: boolean; month?: string | null }[];
    }>>(
      `/api/payroll/clients/${clientId}/remittances`,
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/clients/{client_id}/remittances">) }),

    /** Who ESIC has mapped, against who is in this month's file (Track F, F1).
     *
     *  ESIC's manual makes the upload ALL OR NOTHING — "successful transaction
     *  only when all the Employees' (who are currently mapped in the system)
     *  details are entered perfectly". A file missing one insured person is not
     *  partially imported; the whole thing is rejected, after the CA has
     *  assembled it and waited.
     *
     *  The list is PASTED TEXT, not a file. ESIC forbids uploading any sheet but
     *  the portal's own Excel 97-2003 template, and reading one would need
     *  xlrd/xlwt/xlutils — two without a release since 2017, one parsing an
     *  untrusted upload inside the service that holds every client's ledger.
     *  A list of insurance numbers is a list of numbers.
     *
     *  Nothing is stored: the list is compared and discarded. */
    esicMappedIpCheck: (runId: string, mappedIps: string) =>
      request<ApiResp<{ run_id: string; month: string;
                        reconciliation: EsicMappedIpCheck | null }>>(
        `/api/payroll/runs/${runId}/esic/mapped-ips`,
        { method: "POST", body: JSON.stringify({ mapped_ips: mappedIps } satisfies Body<"POST /api/payroll/runs/{run_id}/esic/mapped-ips">), asked: "read" }),

    /** THE MONTH-END LIST (Track F, phase F4). Every ESI / professional-tax
     *  remittance recorded as PAID with no journal entry tied to it, each with
     *  the entries that could be its payment.
     *
     *  The question it answers is the reason migration 365 carries a
     *  journal_entry_id at all: on the ledger, a statutory liability NOBODY HAS
     *  PAID and one that was PAID AND NEVER TIED BACK look identical — both sit
     *  uncleared on ESI Payable at year end.
     *
     *  Candidates are RANKED AND EXPLAINED on the server
     *  (domain/payroll/remittance_match.py). Each carries a grade — "exact" or
     *  "near" — and a sentence, never a score: a CA who paid two identical
     *  challans in one week has two exact candidates and is the only one who
     *  can say which is which. */
    remittanceReconciliation: (clientId: string) =>
      request<ApiResp<{ client_id: string; window_days: number;
                        unmatched: UnmatchedRemittance[];
                        /** Remittances TIED to an entry that no longer records the payment (reversed, deleted, a draft, a reversal,
                         *  gone, or not checked just now), each with the server's label and note. Absent from an older server. */
                        stale_links?: StaleRemittanceLink[] }>>(
        `/api/payroll/clients/${clientId}/remittance-reconciliation`),

    /** Take back the link between a remittance and a ledger entry (POST-A-272). Nothing else changes: the remittance reads "paid, not
     *  tied to an entry" again and is offered its candidates. */
    unlinkRemittancePayment: (clientId: string, remittanceId: string) =>
      request<ApiResp<{ remittance_id: string; unlinked: boolean; was: string }>>(
        `/api/payroll/clients/${clientId}/remittances/${remittanceId}/payment`,
        { method: "DELETE" }),

    /** Tie a remittance to the journal entry that paid it. A LINK, never a
     *  posting: bank_posting_service already writes Dr liability / Cr Bank when
     *  the CA passes the bank statement line, and posting from here as well
     *  would debit the statutory liability twice. */
    linkRemittancePayment: (clientId: string, remittanceId: string,
                            journalEntryId: string) =>
      request<ApiResp<{ remittance_id: string; linked: boolean }>>(
        `/api/payroll/clients/${clientId}/remittances/${remittanceId}/payment`,
        { method: "PATCH",
          body: JSON.stringify({ journal_entry_id: journalEntryId } satisfies Body<"PATCH /api/payroll/clients/{client_id}/remittances/{remittance_id}/payment">) }),

    /** Retract one recorded in error — a SOFT delete. The challan number, the
     *  date and the amount that left the bank are held nowhere else. */
    retractRemittance: (clientId: string, remittanceId: string) =>
      request<ApiResp<{
        remittance_id: string; retracted: boolean;
        /** Set when the wage month's ESI deposit obligation still reads Filed on the compliance calendar: a retraction cannot
         *  reopen it, and the sentence says where to correct it. Null when there is nothing to say. */
        calendar_note?: string | null;
      }>>(
        `/api/payroll/clients/${clientId}/remittances/${remittanceId}`,
        { method: "DELETE" }),

    /** The revamped ECR (EPFO circulars 26-09-2025 and 08-10-2025) enforces
     *  MONTH-WISE SEQUENCE: October cannot be filed while September is pending.
     *  This is the client's queue — which wage months EPFO is still waiting
     *  for, oldest first, which is the order they must be filed in.
     *
     *  `note` is composed on the SERVER, in domain/payroll/ecr_sequence.py.
     *  Render it; do not rebuild the sentence here. It carries the limit that
     *  makes the list safe to read — only months run in PracticeSync are
     *  counted, and a month run elsewhere will still block the upload. */
    ecrSequence: (clientId: string) =>
      request<ApiResp<EpfoOrder>>(`/api/payroll/clients/${clientId}/ecr-sequence`),

    /** Declare a wage month run elsewhere, or one with no employees. Files nothing: it is the CA's statement, so the filing order can count it. */
    declareEcrMonth: (clientId: string, body: {
      wage_month: string; kind: string; done: boolean; done_on: string | null; return_file_id: string | null; trrn: string | null;
    }) => request<ApiResp<unknown>>(`/api/payroll/clients/${clientId}/ecr-months`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/clients/{client_id}/ecr-months">) }),

    /** Withdraw a declaration made by mistake. Offered for a declared month only, never for a return filed from here. */
    withdrawEcrDeclaration: (filingId: string) =>
      request<ApiResp<unknown>>(`/api/payroll/ecr-filings/${filingId}/retract`, { method: "POST" }),

    /** APPLY A NAMED STRUCTURE to a set of employees, from a date (PAY-11).
     *
     *  public.salary_structures has existed since migration 054 and nothing
     *  ever read it: a CA could create "Junior — 40/20", see it listed, and
     *  still key every employee's basic, HRA and DA in one at a time.
     *
     *  It writes a REVISION, not a link — so a structure applied from 1 October
     *  starts in October and does not restate September, which is posted to the
     *  ledger. `preview: true` computes and reports everything and writes
     *  nothing; the server refuses the whole request if it does not fit one
     *  employee, because half a roster on each scale is worse than neither.
     */
    applySalaryStructure: (structureId: string, body: {
      client_id: string; effective_from: string; reason?: string; preview?: boolean;
      assignments: { employee_id: string; monthly_gross_paise: number }[];
    }) =>
      request<{ success: boolean; data: ApplyStructureResult; error: string | null }>(
        `/api/payroll/salary-structures/${structureId}/apply`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/salary-structures/{structure_id}/apply">) }),

    // ── The employee drawer (PAY-11) ──────────────────────────────────────
    //
    // Six finished capabilities that no screen reached. Each is a real
    // statutory computation living in apps/api; nothing below computes
    // anything, and the shapes are the router's own.

    /** What a leaver is owed. READ-ONLY — recording is a separate call,
     *  because settling ends employment, releases money, posts to the GL and
     *  fixes the employee's §17(1) for the year. */
    previewSettlement: (employeeId: string, body: SettlementInput) =>
      request<{ success: boolean; data: SettlementResult; error: string | null }>(
        `/api/payroll/employees/${employeeId}/settlement`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/settlement">), asked: "read" }),

    /** Record it: store, withhold under §192, post to the ledger, close the
     *  employee. `payroll:finalize`, not `write`. */
    recordSettlement: (employeeId: string,
                       body: SettlementInput & { new_status: string; payment_date?: string }) =>
      request<{ success: boolean; data: SettlementResult & { settlement_id?: string };
                error: string | null }>(
        `/api/payroll/employees/${employeeId}/settlement/record`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/settlement/record">) }),

    /** The payments in lieu of salary a settlement may hold, and what may be paid to somebody who has already left (POST-B-166). */
    profitsInLieuKinds: () => request<{ success: boolean; data: InLieuKinds; error: string | null }>("/api/payroll/profits-in-lieu/kinds"),
    previewPaidAfterLeaving: (employeeId: string, body: AfterLeavingInput) =>
      request<{ success: boolean; data: AfterLeavingResult; error: string | null }>(
        `/api/payroll/employees/${employeeId}/after-leaving`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/after-leaving">), asked: "read" }),
    /** Keeps it, deducts the tax and posts it. `payroll:finalize`, as a settlement is. */
    recordPaidAfterLeaving: (employeeId: string, body: AfterLeavingInput) =>
      request<{ success: boolean; data: AfterLeavingResult; error: string | null }>(
        `/api/payroll/employees/${employeeId}/after-leaving/record`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/after-leaving/record">) }),
    inLieuRelief: (employeeId: string, body: InLieuReliefInput) =>
      request<{ success: boolean; data: InLieuReliefResult; error: string | null }>(
        `/api/payroll/employees/${employeeId}/in-lieu-relief`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/in-lieu-relief">), asked: "read" }),

    /** A settlement already recorded, as it was stored: what a ledger row's drill-through opens (POST-A-096). */
    getSettlement: (settlementId: string, clientId: string) =>
      request<{ success: boolean; data: RecordedSettlement; error: string | null }>(
        `/api/payroll/settlements/${encodeURIComponent(settlementId)}?client_id=${encodeURIComponent(clientId)}`),

    listSalaryRevisions: (employeeId: string, clientId: string) =>
      request<{ success: boolean; data: { revisions: SalaryRevisionRow[] };
                error: string | null }>(
        `/api/payroll/employees/${employeeId}/salary-revisions`
        + `?client_id=${encodeURIComponent(clientId)}`),

    /** THE WHOLE COMPONENT SET as at a date, never a delta — deltas compose,
     *  and composing them across a backdated revision gives a different answer
     *  depending on the order they were entered. */
    addSalaryRevision: (employeeId: string, body: SalaryRevisionInput) =>
      request(`/api/payroll/employees/${employeeId}/salary-revisions`,
              { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/salary-revisions">) }),

    listEmployeeLoans: (employeeId: string, clientId: string) =>
      request<{ success: boolean; data: { loans: EmployeeLoanRow[] };
                error: string | null }>(
        `/api/payroll/employees/${employeeId}/loans`
        + `?client_id=${encodeURIComponent(clientId)}`),

    addEmployeeLoan: (employeeId: string, body: EmployeeLoanInput) =>
      request<{ success: boolean; data: { loan?: EmployeeLoanRow; notes?: string[] };
                error: string | null }>(
        `/api/payroll/employees/${employeeId}/loans`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/loans">) }),

    /** Rule 3 valuation. Computes only — recording it is the call below,
     *  because what Rule 3 says a benefit is worth and whether the firm
     *  accepts that valuation for the year are two decisions. */
    valuePerquisites: (employeeId: string, body: Body<"POST /api/payroll/employees/{employee_id}/perquisites/value">) =>
      request<{ success: boolean; data: PerquisiteResult; error: string | null }>(
        `/api/payroll/employees/${employeeId}/perquisites/value`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/perquisites/value">) }),

    /** Replaces the YEAR'S SET wholesale rather than merging — a car returned
     *  in June must not stay valued for the full year. */
    recordPerquisites: (employeeId: string, body: Body<"PUT /api/payroll/employees/{employee_id}/perquisites">) =>
      request(`/api/payroll/employees/${employeeId}/perquisites`,
              { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/employees/{employee_id}/perquisites">) }),

    /** §89(1) relief under Rule 21A(2). Refuses rather than guessing where the
     *  rate registry does not hold a year, or where no Form 10E was filed
     *  (the proviso to §89 with Rule 21AA). */
    arrearsRelief: (employeeId: string, body: ArrearsReliefInput) =>
      request<{ success: boolean; data: ArrearsReliefResult; error: string | null }>(
        `/api/payroll/employees/${employeeId}/arrears-relief`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/employees/{employee_id}/arrears-relief">) }),

    /** 24Q ANNEXURE II — THE YEAR-END DELIVERABLE, AND THE THING THAT MAKES
     *  FORM 16.
     *
     *  Not a Form 16 generator, deliberately: CBDT Notification 09/2019 makes
     *  Part B a TRACES download, so an employer who prints their own has
     *  issued nothing. TRACES builds Part B from exactly one input — this
     *  annexure, filed with Q4 — which is why it is the honest deliverable.
     *
     *  The endpoint has existed and finished since the payroll module was
     *  built and NO SCREEN CALLED IT (PAY-11). A CA closing a year had to do
     *  the annual salary detail somewhere else.
     */
    annexureII: (clientId: string, financialYear: string) =>
      request<{ success: boolean; data: AnnexureIIResponse; error: string | null }>(
        `/api/payroll/24q-annexure-ii?client_id=${encodeURIComponent(clientId)}`
        + `&financial_year=${encodeURIComponent(financialYear)}`),

    /** The same annexure as the file. Built on the SERVER — the column order
     *  and the §16 treatment are statutory, and a CSV assembled in the browser
     *  from the JSON above would be a second answer to "what is income under
     *  the head Salaries". */
    downloadAnnexureII: (clientId: string, financialYear: string) =>
      downloadFile(
        `/api/payroll/24q-annexure-ii.csv?client_id=${encodeURIComponent(clientId)}`
        + `&financial_year=${encodeURIComponent(financialYear)}`,
        `annual-salary-detail-${financialYear}.csv`),

    /** Record that a run's ECR was filed. This transmits NOTHING and files
     *  nothing: there is no EPFO API, so the product cannot observe a filing
     *  and can only be told about one, after a human did it on the portal.
     *  Without this the sequence never advances and every month stays
     *  outstanding for ever. */
    recordEcrFiled: (runId: string, body: {
      return_type: string; status: string;
      submitted_on?: string; approved_on?: string;
      /** The RETURN's own reference: the Return File ID the portal gives when the file passes its checks. */
      return_file_id?: string;
      /** The CHALLAN's reference, issued when the dues are prepared for payment after the return is approved. */
      trrn?: string;
    }) => request(`/api/payroll/runs/${runId}/ecr/filed`,
                  { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/runs/{run_id}/ecr/filed">) }),

    // ── Employee portal provisioning ──────────────────────────────────────
    // The activation link is returned to NOBODY (POST-A-552): it signs its holder in as the invitation's
    // address, so the server mails it and says here only whether that mail went. Sending again makes a
    // new link and stops the earlier one.
    invitePortal: (employeeId: string, email: string) =>
      request<ApiResp<{ employee_id: string; email: string;
                        mail?: { sent: boolean; problem: string | null } }>>(
        `/api/payroll/employees/${employeeId}/portal-invite`,
        { method: "POST", body: JSON.stringify({ email } satisfies Body<"POST /api/payroll/employees/{employee_id}/portal-invite">) }),
    revokePortal: (employeeId: string) =>
      request<ApiResp<{ employee_id: string; portal_enabled: boolean }>>(
        `/api/payroll/employees/${employeeId}/portal-revoke`, { method: "POST" }),
    portalStatus: (employeeId: string) =>
      request<ApiResp<{ employee_id: string; email: string | null;
                        portal_enabled: boolean; activated: boolean;
                        invite_pending: boolean; invited_at: string | null;
                        invite_expires_at: string | null;
                        activated_at: string | null }>>(
        `/api/payroll/employees/${employeeId}/portal-status`),

    // ── Employee income-tax declarations (§192, Rule 26C / Form 12BB) ──────
    // The `notices` on each row are the reason this list exists rather than a
    // plain table: they are where a CA sees who intimated the old regime and
    // may still need Form 10-IEA, who claimed something the new regime does
    // not allow, and whose proofs are outstanding with Q4 approaching.
    listDeclarations: (clientId: string, fy: string) =>
      request<ApiResp<{ declarations: DeclarationRow[]; provisions?: Record<string, string> }>>(
        `/api/payroll/declarations?client_id=${encodeURIComponent(clientId)}` +
        `&fy=${encodeURIComponent(fy)}`),
    saveDeclaration: (body: Body<"PUT /api/payroll/declarations">) =>
      request<ApiResp<{ declaration_id: string; problems: string[]; notices: string[] }>>(
        "/api/payroll/declarations", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/declarations">) }),
    // PF, ESI and gratuity for a client's employees as at a month. Computed in
    // apps/api — the page used to carry its own TypeScript copies of all three,
    // which had drifted four ways (see the endpoint's docstring).
    statutoryPosition: (clientId: string, month: string) =>
      request<ApiResp<StatutorySummary>>(
        `/api/payroll/statutory-position?client_id=${encodeURIComponent(clientId)}` +
        `&month=${encodeURIComponent(month)}`),
    verifyDeclaration: (declarationId: string, body: Body<"POST /api/payroll/declarations/{declaration_id}/verify">) =>
      request<ApiResp<{ declaration_id: string; problems: string[] }>>(
        `/api/payroll/declarations/${declarationId}/verify`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/declarations/{declaration_id}/verify">) }),
  },
  invoices: {
    downloadPdf: (id: string) => downloadFile(`/api/invoices/${id}/pdf`, `invoice-${id}.pdf`),
  },
  /** The credit note or debit note a client gives its customer, as a PDF (POST-A-922). An issued note only. */
  notePdf: {
    credit: (id: string) => downloadFile(`/api/credit-notes/${id}/pdf`, "credit-note.pdf"),
    debit: (id: string) => downloadFile(`/api/sales-debit-notes/${id}/pdf`, "debit-note.pdf"),
  },
  /** Weeks of time (POST-B-325): the caller's own, and the team's for whoever may approve time. Read through `lib/time/timesheets`. */
  timesheets: {
    mine: (week: string | null) => request<ApiResp<unknown>>(`/api/timesheets/mine${week ? `?week=${encodeURIComponent(week)}` : ""}`),
    submitMine: (weekStart: string) => request<ApiResp<unknown>>("/api/timesheets/mine/submit", { method: "POST", body: JSON.stringify({ week_start: weekStart } satisfies Body<"POST /api/timesheets/mine/submit">) }),
    takeMineBack: (weekStart: string) => request<ApiResp<unknown>>("/api/timesheets/mine/take-back", { method: "POST", body: JSON.stringify({ week_start: weekStart } satisfies Body<"POST /api/timesheets/mine/take-back">) }),
    team: (week: string | null) => request<ApiResp<unknown>>(`/api/timesheets/team${week ? `?week=${encodeURIComponent(week)}` : ""}`),
    decide: (body: { user_id: string; week_start: string; decision: "approve" | "return"; note: string | null; submitted_at: string | null }) =>
      request<ApiResp<unknown>>("/api/timesheets/team/decide", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/timesheets/team/decide">) }),
  },
  timeEntries: {
    exportEntries: (params: { fmt: "csv" | "xlsx"; user_id?: string; client_id?: string; date_from?: string; date_to?: string }) => {
      const q = new URLSearchParams(
        Object.fromEntries(Object.entries(params).filter(([, v]) => v != null && v !== "")) as Record<string, string>
      ).toString();
      return downloadFile(`/api/time-entries/export?${q}`, `time-entries.${params.fmt}`);
    },
  },
  /** The CA practice's OWN profile — name, GSTIN, PAN, address.
   *
   *  It goes through the API rather than PostgREST because `public.firms`
   *  carries TWO columns for the GSTIN and both screens used to write the one
   *  no backend reader reads: the fee invoice then printed no supplier GSTIN
   *  (CGST Rule 46(a)) and the CGST/SGST-versus-IGST fallback put the whole tax
   *  on a LOCAL supply into IGST. The endpoint also runs the GSTIN CHECK DIGIT,
   *  which the column's own CHECK constraint cannot. `domain/firm/identity.py`
   *  is the authority; the served `gstin` is already resolved, so there is
   *  nothing here to choose between. */
  firm: {
    profile: () => request<ApiResp<FirmProfile>>("/api/firms/profile"),
    saveProfile: (body: Body<"PATCH /api/firms/profile">) =>
      request<ApiResp<FirmProfile>>("/api/firms/profile",
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/firms/profile">) }),
  },
  // The FIRM's first-run checklist (market_and_trust-16), not a client's onboarding
  // workflow (that is `onboarding` below). `data.first_run` is built server-side from the
  // firm's own rows; read it with `readFirstRun` (lib/onboarding/firstRun.ts), because
  // `data` is `unknown` here on purpose.
  firstRun: {
    status: () => request<ApiResp<unknown>>("/api/onboarding/status"),
    /** The caller dismisses the checklist for good (POST-A-002): a fact about the PERSON, kept on their `users` row. */
    dismiss: () => request<ApiResp<{ dismissed: boolean; dismissed_at: string }>>(
      "/api/onboarding/first-run/dismiss", { method: "POST" }),
  },
  // "Where is…?" (POST-A-538): which screens answer a person's question. `offered` is the ids of the screens the person is
  // offered (lib/guide/whereIs.offeredIds); the answer is at most three of those ids, read with the guide's own reader.
  guide: {
    where: (question: string, offered: string[]) =>
      request<ApiResp<unknown>>("/api/guide/where", { method: "POST", body: JSON.stringify({ question, offered } satisfies Body<"POST /api/guide/where">) }),
  },
  /** Fee proposals to a lead or client (POST-A-201): list, create, and the link the client accepts it through (shown once). */
  proposals: {
    list: (params?: { lead_id?: string; status?: string }) => {
      const q = new URLSearchParams();
      if (params?.lead_id) q.set("lead_id", params.lead_id);
      if (params?.status) q.set("status", params.status);
      return request<ApiResp<Proposal[]>>(`/api/lifecycle/proposals${q.toString() ? `?${q}` : ""}`);
    },
    create: (body: Body<"POST /api/lifecycle/proposals">) =>
      request<ApiResp<Proposal>>("/api/lifecycle/proposals", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/lifecycle/proposals">) }),
    /** Make the link, and mail it where an address is given and the practice's own mail is switched on: `note` says which. */
    makeLink: (id: string, emailTo?: string) =>
      request<ApiResp<{ id: string; status: string; link: string | null; mailed: boolean; note: string }>>(
        `/api/lifecycle/proposals/${encodeURIComponent(id)}/link`, { method: "POST", body: JSON.stringify({ email_to: emailTo || null } satisfies Body<"POST /api/lifecycle/proposals/{proposal_id}/link">) }),
    /** Draft the engagement letter of an accepted proposal; the one there is comes back if there is one. */
    /** The client's answer, given another way than the link: accepted (naming the option where there are several) or declined. */
    recordAnswer: (id: string, body: Body<"PATCH /api/lifecycle/proposals/{proposal_id}/status">) =>
      request<ApiResp<Proposal>>(`/api/lifecycle/proposals/${encodeURIComponent(id)}/status`, {
        method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/lifecycle/proposals/{proposal_id}/status">),
      }),
    writeLetter: (id: string) => request<ApiResp<{ id: string; engagement_number: string }>>(`/api/lifecycle/proposals/${encodeURIComponent(id)}/letter`, { method: "POST" }),
    letterTemplates: () => request<ApiResp<{ templates: { id: string; name: string }[] }>>("/api/engagement-letters/templates"),
  },
  onboarding: {
    /** Start a 10-step Product Bible Ch. 7 onboarding checklist for a client. */
    start: (body: { client_id: string; notes?: string }) =>
      request("/api/lifecycle/onboarding/checklist", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/lifecycle/onboarding/checklist">) }),
    /** Get full onboarding progress for a specific checklist workflow. */
    get: (workflowId: string) =>
      request(`/api/lifecycle/onboarding/checklist/${workflowId}`),
    /** Update a single step in an onboarding checklist. */
    updateStep: (workflowId: string, stepNumber: number, data: { status: string; notes?: string }) =>
      request(`/api/lifecycle/onboarding/checklist/${workflowId}/step/${stepNumber}`, {
        method: "PUT",
        body: JSON.stringify(data satisfies Body<"PUT /api/lifecycle/onboarding/checklist/{workflow_id}/step/{step_number}">),
      }),
    /** Trigger go-live verification — completes the onboarding and activates the client. */
    complete: (workflowId: string) =>
      request(`/api/lifecycle/onboarding/checklist/${workflowId}/complete`, { method: "POST" }),
    /** List all active (non-completed) onboarding checklists for the firm. */
    listActive: (firmId?: string) =>
      request(`/api/lifecycle/onboarding/checklist/active${firmId ? `?firm_id=${firmId}` : ""}`),
  },
  /** Which return form a client may use for a year (POST-C-073): the rule's answer for every form, with the questions the record leaves open. `yes` is
   *  the codes that are true of the client, `restChecked` whether every other was checked and is a no. A read; nothing is kept. */
  itrFormCheck: (params: { clientId: string; financialYear: string; snapshotId?: string | null; yes: string[]; restChecked: boolean }) => {
    const q = new URLSearchParams({ client_id: params.clientId, financial_year: params.financialYear, form_facts_checked: String(params.restChecked) });
    if (params.snapshotId) q.set("computation_snapshot_id", params.snapshotId);
    for (const code of params.yes) q.append("form_facts", code);
    return request<ApiResp<ItrFormCheckPayload>>(`/api/itr/form-check?${q.toString()}`);
  },
  /** Which head of the return's trading, manufacturing or profit and loss account each account is (POST-A-343); null takes one away. */
  itrReturnHeads: {
    save: (filingId: string, heads: Record<string, string | null>) =>
      request<ApiResp<{ changed: number }>>(`/api/itr/filings/${filingId}/return-heads`, { method: "PUT", body: JSON.stringify({ heads } satisfies Body<"PUT /api/itr/filings/{filing_id}/return-heads">) }),
  },
  /* POST-A-908. Whether a filed return is recorded as verified, and the days left. */
  itrVerification: {
    get: (filingId: string) => request<ApiResp<ItrVerificationPayload>>(`/api/itr/filings/${filingId}/verification`),
    record: (filingId: string, body: Body<"POST /api/itr/filings/{filing_id}/verification">) =>
      request<ApiResp<ItrVerificationChange>>(`/api/itr/filings/${filingId}/verification`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/itr/filings/{filing_id}/verification">) }),
    takeBack: (filingId: string, body: { reason: string }) =>
      request<ApiResp<ItrVerificationChange>>(`/api/itr/filings/${filingId}/verification/take-back`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/itr/filings/{filing_id}/verification/take-back">) }),
  },
  /* POST-C-170. A company's XBRL file: made from its year-end statements, checked by this product, downloaded. Nothing goes to MCA. */
  xbrl: {
    /** Whether the company files Form AOC-4 XBRL for the year, and what is still not known (POST-B-256). */
    filingClass: (clientId: string, financialYear: string) =>
      request<ApiResp<XbrlClass>>(`/api/xbrl/filing-class?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(financialYear)}`),
    recordFilingClass: (body: Body<"PUT /api/xbrl/filing-class">) =>
      request<ApiResp<XbrlClass>>("/api/xbrl/filing-class", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/xbrl/filing-class">) }),
    list: (clientId: string) => request<ApiResp<XbrlPackageRow[]>>(`/api/xbrl/packages?client_id=${encodeURIComponent(clientId)}`),
    create: (body: { client_id: string; financial_year: string }) =>
      request<ApiResp<XbrlPackage>>("/api/xbrl/packages", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/xbrl/packages">) }),
    get: (id: string) => request<ApiResp<XbrlPackage>>(`/api/xbrl/packages/${id}`),
    answer: (id: string, answers: Record<string, { current: number | null; previous: number | null }>) =>
      request<ApiResp<XbrlPackage>>(`/api/xbrl/packages/${id}/data`, { method: "PUT", body: JSON.stringify({ answers } satisfies Body<"PUT /api/xbrl/packages/{package_id}/data">) }),
    check: (id: string) => request<ApiResp<XbrlPackage>>(`/api/xbrl/packages/${id}/validate`, { method: "POST" }),
    makeFile: (id: string) => request<ApiResp<{ xbrl_xml: string; file_name: string }>>(`/api/xbrl/packages/${id}/generate-xml`, { method: "POST" }),
    review: (id: string) => request<ApiResp<XbrlPackage>>(`/api/xbrl/packages/${id}/review`, { method: "POST" }),
  },
  /* POST-A-068. The income-tax filing season at firm level: every client's return for a year by stage, and a bulk re-run of the
     saved computations. Read-only list; the run saves DRAFT computations only and moves no return. */
  itrSeason: {
    list: (params: { financial_year: string; stage?: string; papers?: "waiting"; search?: string; limit?: number; offset?: number }) => {
      const q = new URLSearchParams({ financial_year: params.financial_year });
      if (params.stage) q.set("stage", params.stage);
      if (params.search) q.set("search", params.search);
      if (params.papers) q.set("papers", params.papers);
      if (params.limit != null) q.set("limit", String(params.limit));
      if (params.offset != null) q.set("offset", String(params.offset));
      return request<ApiResp<ItrSeasonPayload>>(`/api/itr/season?${q.toString()}`);
    },
    compute: (body: { financial_year: string; chosen_clients: string[] }) =>
      request<ApiResp<ItrSeasonComputePayload>>(`/api/itr/season/compute`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/itr/season/compute">) }),
    /** Say the day a client's papers were all in hand; a null day takes the statement back. */
    papers: (body: { client_id: string; financial_year: string; received_on: string | null; note: string | null }) =>
      request<ApiResp<{ client_id: string; papers: ItrSeasonRow["papers"] }>>(`/api/itr/season/papers`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/itr/season/papers">) }),
  },
  workload: {
    capacityList: () => request("/api/workload/capacity"),
    setCapacity: (body: { user_id: string; weekly_capacity_hours: number; max_concurrent_tasks: number }) =>
      request("/api/workload/capacity", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/workload/capacity">) }),
    /* 3b-4. The FORWARD-looking half: `/api/workload` and
       `/api/intelligence/workload-insights` both describe today, and neither
       can say that the week of 8 December is four times an ordinary week. */
    capacityRisk: (weeksAhead = 13) =>
      request<ApiResp<CapacityRiskPayload>>(
        `/api/workload/capacity-risk?weeks_ahead=${weeksAhead}`),
    /** How long one filing of each obligation type takes in this practice, as the firm stated it (POST-A-212). Nothing is defaulted. */
    obligationEstimates: () =>
      request<ApiResp<{
        estimates: { compliance_type: string; estimated_minutes: number; updated_at?: string | null }[];
        types_without_an_estimate: string[];
        max_minutes: number;
      }>>(`/api/workload/obligation-estimates`),
    setObligationEstimate: (body: { compliance_type: string; estimated_minutes: number }) =>
      request<ApiResp<{ estimate: { compliance_type: string; estimated_minutes: number } }>>(
        `/api/workload/obligation-estimates`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/workload/obligation-estimates">) }),
    clearObligationEstimate: (complianceType: string) =>
      request<ApiResp<{ cleared: string }>>(
        `/api/workload/obligation-estimates?compliance_type=${encodeURIComponent(complianceType)}`, { method: "DELETE" }),
  },
  /* 3b-2. Its own prefix rather than an /api/accounting/reports entry: that
     one serves the AS-3 cash flow STATEMENT (what happened), this is a
     projection (what is expected to). */
  cashFlowForecast: (clientId: string, months = 6) =>
    request<ApiResp<CashFlowForecastPayload>>(
      `/api/cash-flow-forecast?client_id=${encodeURIComponent(clientId)}&months=${months}`),

  intelligence: {
    /* Typed for the Insights screen (Phase 3a-5). The three client-facing
       reads narrow their rows to the caller's assigned book inside the router,
       each with its own comment saying why — every row NAMES its client. */
    complianceRisk: () =>
      request<ApiResp<ComplianceRiskPayload>>("/api/intelligence/compliance-risk"),
    relationshipHealth: () =>
      request<ApiResp<RelationshipHealthPayload>>("/api/intelligence/relationship-health"),
    recommendations: () =>
      request<ApiResp<RecommendationsPayload>>("/api/intelligence/recommendations"),
    /** The morning digest: counts from the existing checks, worded by a model
     *  only when something needs attention, plain text otherwise. */
    digest: () =>
      request<ApiResp<PracticeDigestPayload>>("/api/intelligence/digest"),
    /** The capacity engine's own judgements. Typed rather than `unknown`
     *  because one of them — the unassigned backlog — is the only thing on it
     *  that no other screen can say. */
    workloadInsights: () =>
      request<ApiResp<WorkloadInsightsPayload>>("/api/intelligence/workload-insights"),
  },
  taskExtras: {
    dependencies: (taskId: string) => request(`/api/tasks/${taskId}/dependencies`),
    addDependency: (taskId: string, dependsOnTaskId: string) =>
      request(`/api/tasks/${taskId}/dependencies`, { method: "POST", body: JSON.stringify({ depends_on_task_id: dependsOnTaskId } satisfies Body<"POST /api/tasks/{task_id}/dependencies">) }),
    removeDependency: (taskId: string, dependencyId: string) =>
      request(`/api/tasks/${taskId}/dependencies/${dependencyId}`, { method: "DELETE" }),
    /** The labels on a task, and what has happened to it, newest first (POST-A-162). */
    tags: (taskId: string) => request<ApiResp<{ tags: TaskTag[] }>>(`/api/tasks/${encodeURIComponent(taskId)}/tags`),
    addTag: (taskId: string, tag: string) =>
      request<ApiResp<{ tag: TaskTag }>>(`/api/tasks/${encodeURIComponent(taskId)}/tags`, { method: "POST", body: JSON.stringify({ tag } satisfies Body<"POST /api/tasks/{task_id}/tags">) }),
    removeTag: (taskId: string, tag: string) =>
      request<ApiResp<{ removed: boolean }>>(`/api/tasks/${encodeURIComponent(taskId)}/tags/${encodeURIComponent(tag)}`, { method: "DELETE" }),
    timeline: (taskId: string) => request<ApiResp<{ events: TaskEvent[]; total: number }>>(`/api/tasks/${encodeURIComponent(taskId)}/timeline`),
    /** A task's checklist, replayed by the server from its timeline (POST-A-199): the items, and the count done of the total. */
    checklist: (taskId: string) => request<ApiResp<TaskChecklist>>(`/api/tasks/${taskId}/checklist`),
    addChecklistItem: (taskId: string, title: string) =>
      request<ApiResp<TaskChecklist>>(`/api/tasks/${taskId}/checklist`, { method: "POST", body: JSON.stringify({ title } satisfies Body<"POST /api/tasks/{task_id}/checklist">) }),
    tickChecklistItem: (taskId: string, itemId: string, done: boolean) =>
      request<ApiResp<TaskChecklist>>(`/api/tasks/${taskId}/checklist/${encodeURIComponent(itemId)}`, { method: "PATCH", body: JSON.stringify({ done } satisfies Body<"PATCH /api/tasks/{task_id}/checklist/{item_id}">) }),
    removeChecklistItem: (taskId: string, itemId: string) =>
      request<ApiResp<TaskChecklist>>(`/api/tasks/${taskId}/checklist/${encodeURIComponent(itemId)}`, { method: "DELETE" }),
    /** A task's comments, oldest first. A mention names members by their internal id; the server asks each is the firm's and
     *  can open the task's client, and notifies them. */
    comments: (taskId: string) => request<ApiResp<{ comments: TaskComment[]; total: number }>>(`/api/tasks/${taskId}/comments`),
    addComment: (taskId: string, body: string, mentions: string[]) =>
      request<ApiResp<{ comment: TaskComment | null }>>(`/api/tasks/${taskId}/comments`, { method: "POST", body: JSON.stringify({ body, mentions } satisfies Body<"POST /api/tasks/{task_id}/comments">) }),
  },
  // Phase 10 — Workflow Automation Engine
  workflowEngine: {
    listTemplates: (params?: Record<string, string>) =>
      request(`/api/workflows/templates${params ? "?" + new URLSearchParams(params) : ""}`),
    getTemplate: (id: string) => request(`/api/workflows/templates/${id}`),
    createTemplate: (body: Body<"POST /api/workflows/templates">) =>
      request("/api/workflows/templates", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/workflows/templates">) }),
    updateTemplate: (id: string, body: Body<"PATCH /api/workflows/templates/{template_id}">) =>
      request(`/api/workflows/templates/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/workflows/templates/{template_id}">) }),
    deleteTemplate: (id: string) =>
      request(`/api/workflows/templates/${id}`, { method: "DELETE" }),
    toggleTemplate: (id: string) =>
      request(`/api/workflows/templates/${id}/toggle`, { method: "POST" }),
    triggerTemplate: (id: string, body?: Body<"POST /api/workflows/templates/{template_id}/trigger">) =>
      request(`/api/workflows/templates/${id}/trigger`, { method: "POST", body: JSON.stringify((body || {}) satisfies Body<"POST /api/workflows/templates/{template_id}/trigger">) }),
    // POST-A-200: what the builder may offer, the six starters, archive and restore.
    builderOptions: () => request("/api/workflows/builder-options"),
    installStarters: () => request("/api/workflows/starters/install", { method: "POST" }),
    /** A copy of a workflow, paused, to change into another (POST-A-200). */
    duplicateTemplate: (id: string) => request<ApiResp<{ id: string; name: string }>>(`/api/workflows/templates/${encodeURIComponent(id)}/duplicate`, { method: "POST" }),
    archiveTemplate: (id: string) => request(`/api/workflows/templates/${id}/archive`, { method: "POST" }),
    restoreTemplate: (id: string) => request(`/api/workflows/templates/${id}/restore`, { method: "POST" }),
    listInstances: (params?: Record<string, string>) =>
      request(`/api/workflows/instances${params ? "?" + new URLSearchParams(params) : ""}`),
    /** One run: its steps in order and what failed (POST-A-162). */
    getInstance: (id: string) => request<ApiResp<WorkflowRun>>(`/api/workflows/instances/${encodeURIComponent(id)}`),
    cancelInstance: (id: string) =>
      request<ApiResp<unknown>>(`/api/workflows/instances/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
    listApprovals: (params?: Record<string, string>) =>
      request(`/api/workflows/approvals${params ? "?" + new URLSearchParams(params) : ""}`),
    respondApproval: (id: string, body: Body<"POST /api/workflows/approvals/{approval_id}/respond">) =>
      request(`/api/workflows/approvals/${id}/respond`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/workflows/approvals/{approval_id}/respond">) }),
    analytics: (params?: Record<string, string>) =>
      request(`/api/workflows/analytics${params ? "?" + new URLSearchParams(params) : ""}`),
    resolveFailure: (id: string) =>
      request<ApiResp<unknown>>(`/api/workflows/failures/${encodeURIComponent(id)}/resolve`, { method: "POST" }),
  },
  // Phase 13 — AI Memory & Intelligence
  memory: {
    listProfiles: (params?: Record<string, string>) =>
      request("/api/memory/profiles", { params } as RequestInit),
    listTriggers: (params?: Record<string, string>) =>
      request(`/api/memory/triggers${params ? "?" + new URLSearchParams(params) : ""}`),
    acknowledgeTrigger: (id: string) =>
      request(`/api/memory/triggers/${id}/acknowledge`, { method: "POST" }),
    dismissTrigger: (id: string) =>
      request(`/api/memory/triggers/${id}/dismiss`, { method: "POST" }),
    listAnomalies: (params?: Record<string, string>) =>
      request(`/api/memory/anomalies${params ? "?" + new URLSearchParams(params) : ""}`),
    updateAnomalyStatus: (id: string, status: string) =>
      request(`/api/memory/anomalies/${id}/status`, { method: "PATCH", body: JSON.stringify({ status } satisfies Body<"PATCH /api/memory/anomalies/{anomaly_id}/status">) }),
    runPipeline: () =>
      request("/api/memory/pipeline/run", { method: "POST" }),
  },
  // Client Portal
  portal: {
    getDocumentRequests: (firmId: string, clientId: string) =>
      request(`/api/portal/document-requests?firm_id=${firmId}&client_id=${clientId}`),
    createDocumentRequest: (data: Body<"POST /api/portal/document-requests">) =>
      request("/api/portal/document-requests", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/portal/document-requests">) }),
    completeDocumentRequest: (id: string) =>
      request<ApiResp<unknown>>(`/api/portal/document-requests/${id}/complete`, { method: "PUT" }),
    /** Withdraw a request. `success: false` means no row went (not the caller's, or already gone). */
    deleteDocumentRequest: (id: string) =>
      request<ApiResp<{ deleted: boolean } | null>>(`/api/portal/document-requests/${id}`, { method: "DELETE" }),
    getMessages: (firmId: string, clientId: string) =>
      request(`/api/portal/messages?firm_id=${firmId}&client_id=${clientId}`),
    /** Firm-wide: how many client messages nobody at the firm has opened. */
    unreadMessages: () => request<ApiResp<PortalUnreadSummary>>("/api/portal/unread"),
    /** The firm has opened this client's thread. */
    markThreadRead: (clientId: string) =>
      request<ApiResp<{ marked_read: number }>>("/api/portal/messages/read", {
        method: "POST", body: JSON.stringify({ client_id: clientId } satisfies Body<"POST /api/portal/messages/read">),
      }),
    sendMessage: (data: Body<"POST /api/portal/messages">) =>
      request("/api/portal/messages", { method: "POST", body: JSON.stringify(data satisfies Body<"POST /api/portal/messages">) }),
    getDues: (firmId: string, clientId: string) =>
      request(`/api/portal/dues?firm_id=${firmId}&client_id=${clientId}`),
    // Phase 4.5.1 — CA-side multi-contact management
    listContacts: (clientId: string) =>
      request<ApiResp<{ contacts: PortalContact[] }>>(`/api/portal/clients/${clientId}/contacts`),
    inviteContact: (clientId: string, body: { email: string; name?: string }) =>
      request<ApiResp<{ contact: PortalContact }>>(
        `/api/portal/clients/${clientId}/contacts`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/portal/clients/{client_id}/contacts">) }),
    deactivateContact: (contactId: string) =>
      request<ApiResp<{ contact: PortalContact }>>(`/api/portal/contacts/${contactId}/deactivate`, { method: "POST" }),
  },
  // Phase 4.5.1 — client-facing portal self surface (auth = the client's own
  // Supabase session, resolved server-side via get_current_portal_client).
  portalSelf: {
    // All client memberships for the signed-in identity (client switcher source).
    memberships: () => request("/api/portal/memberships"),
    // F22 fix: bind ONE client_portal_users invite by its single-use token.
    // Must be called before that client shows up in memberships().
    acceptInvite: (token: string) =>
      request<ApiResp<{ client_id: string; name?: string }>>(
        "/api/portal/accept-invite", { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/portal/accept-invite">) }),
    // The EMPLOYEE equivalent. A separate endpoint, not a variant of the one
    // above: an employee is neither firm staff nor a client contact, so it is
    // guarded by the JWT alone and the token is what authorises the bind.
    acceptEmployeeInvite: (token: string) =>
      request<ApiResp<{ employee_id: string; name?: string; client_id?: string;
                        /** True when this sign-in is already a member of staff (POST-A-549): no password is asked for. */
                        staff_sign_in?: boolean }>>(
        "/api/portal/employee/accept-invite",
        { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/portal/employee/accept-invite">) }),
    // Turns a bare invite token into the ingredients for a real Supabase
    // session (supabase.auth.verifyOtp({ token_hash, type })) — no session
    // required to call this, since the token itself is what authorises it.
    // See services/employee_portal_service.mint_activation_session.
    mintEmployeeActivationSession: (token: string) =>
      request<ApiResp<{ token_hash: string; verification_type: string }>>(
        "/api/portal/employee/activation-session",
        { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/portal/employee/activation-session">) }),
    // The EMPLOYEE's own payslip (payroll-01). The portal's Download button used
    // to call api.payroll.downloadPayslip — the STAFF route, `rbac("payroll",
    // "read")`, which needs a `users` row an employee does not have, so it was
    // a 403 for every employee and every slip. This is the employee's door onto
    // the same renderer. Only the slip is named: who is asking comes from the
    // session, and the server resolves the slip within that employee's own
    // released payslips (a colleague's, a draft run's or a made-up id are all
    // the same 404).
    employeePayslipPdf: (slipId: string, fallbackFilename = `payslip-${slipId}.pdf`) =>
      downloadFile(`/api/portal/employee/payslips/${encodeURIComponent(slipId)}/pdf`,
                   fallbackFilename),
    // The employee's own record, payslip list, leave balance and tax declaration (POST-A-010). They were read, and the
    // declaration written, straight from the browser under the database's row security. Nothing about WHO is in any of
    // these requests: the server resolves the employee from the session, so there is no parameter to tamper with.
    /** Is this identity an activated employee? Never an error for someone who is not one: `{enabled: false}`. */
    employeeAccess: () => request<ApiResp<{ enabled: boolean }>>("/api/portal/employee/access"),
    employeeMe: () => request<ApiResp<{ employee: EmployeePortalRecord; payslip_email?: EmployeePayslipEmail }>>("/api/portal/employee/me"),
    /** Switch the "your payslip is ready" email on or off for the caller themselves (POST-B-158). */
    choosePayslipEmail: (enabled: boolean) =>
      request<ApiResp<EmployeePayslipEmail>>("/api/portal/employee/payslip-email", { method: "PUT", body: JSON.stringify({ enabled } satisfies Body<"PUT /api/portal/employee/payslip-email">) }),
    employeePayslips: () => request<ApiResp<EmployeePortalPayslips>>("/api/portal/employee/payslips"),
    employeeLeaveBalances: () => request<ApiResp<EmployeePortalLeaveBalances>>("/api/portal/employee/leave-balances"),
    /** The salary TDS certificates the employer has shown to this employee (POST-B-147). Who is asking comes from the session. */
    employeeTaxCertificates: () =>
      request<ApiResp<{ rows: EmployeeTaxCertificate[] }>>("/api/portal/employee/tax-certificates"),
    /** The firm's notice about a person's data rights (POST-B-261), and a request about the caller's own data (POST-A-760). */
    employeeDataRights: () => request<ApiResp<PortalDataRights>>("/api/portal/employee/data-rights"),
    sendEmployeeDataRequest: (body: PortalDataRequestBody) =>
      request<ApiResp<PortalDataRequestSent>>("/api/portal/employee/data-rights/requests", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/portal/employee/data-rights/requests">) }),
    employeeTaxCertificatePdf: (certificateId: string, fallbackFilename = "tds-certificate.pdf") =>
      downloadFile(`/api/portal/employee/tax-certificates/${encodeURIComponent(certificateId)}/pdf`, fallbackFilename),
    employeeTaxDeclaration: (financialYear: string) =>
      request<ApiResp<EmployeeTaxDeclaration>>(
        `/api/portal/employee/tax-declaration?financial_year=${encodeURIComponent(financialYear)}`),
    /** File (or replace) the declaration. Throws the server's sentence when it is refused, locked or invalid. */
    fileEmployeeTaxDeclaration: (body: EmployeeTaxDeclarationBody) =>
      request<ApiResp<EmployeeTaxDeclaration>>(
        "/api/portal/employee/tax-declaration", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/portal/employee/tax-declaration">) }),
    // me/dashboard select the active client explicitly via X-Portal-Client-Id when
    // the identity belongs to more than one client (no implicit switching).
    me: (clientId?: string) =>
      request("/api/portal/me", clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    dashboard: (clientId?: string) =>
      request("/api/portal/dashboard", clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    /** The firm's notice about a person's data rights, and a request about the caller's own data (POST-B-261). */
    dataRights: (clientId?: string) =>
      request<ApiResp<PortalDataRights>>("/api/portal/data-rights",
        clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    sendDataRequest: (body: PortalDataRequestBody, clientId?: string) =>
      request<ApiResp<PortalDataRequestSent>>("/api/portal/data-rights/requests",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/portal/data-rights/requests">), ...(clientId ? { headers: { "X-Portal-Client-Id": clientId } } : {}) }),
    // Phase 4.5.2 — client-facing data surfaces. Each carries the active client
    // via X-Portal-Client-Id (explicit selection; no implicit switching). All
    // data is the firm↔client fee relationship + the client's compliance status.
    invoices: (clientId?: string) =>
      request("/api/portal/self/invoices", clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    invoicePdf: (invoiceId: string, clientId?: string) =>
      downloadFile(`/api/portal/self/invoices/${invoiceId}/pdf`, `invoice-${invoiceId}.pdf`,
        clientId ? { "X-Portal-Client-Id": clientId } : undefined),
    dues: (clientId?: string) =>
      request("/api/portal/self/dues", clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    statement: (clientId?: string, start?: string, end?: string) => {
      const q = new URLSearchParams();
      if (start) q.set("start", start);
      if (end) q.set("end", end);
      const qs = q.toString();
      return request(`/api/portal/self/statement${qs ? `?${qs}` : ""}`,
        clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined);
    },
    statementPdf: (clientId?: string, start?: string, end?: string) => {
      const q = new URLSearchParams();
      if (start) q.set("start", start);
      if (end) q.set("end", end);
      const qs = q.toString();
      return downloadFile(`/api/portal/self/statement/pdf${qs ? `?${qs}` : ""}`, "statement.pdf",
        clientId ? { "X-Portal-Client-Id": clientId } : undefined);
    },
    reminders: (clientId?: string) =>
      request("/api/portal/self/reminders", clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    compliance: (clientId?: string) =>
      request("/api/portal/self/compliance", clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    // Phase 4.6 — Pay Now: create/reuse a payment link for the client's own invoice.
    payInvoice: (invoiceId: string, clientId?: string) =>
      request(`/api/portal/self/invoices/${invoiceId}/pay`,
        { method: "POST", ...(clientId ? { headers: { "X-Portal-Client-Id": clientId } } : {}) }),
    /* 2.4 — the three sections `_DASHBOARD_SECTIONS` advertised and nothing
       served, so the dashboard filtered them out of its own tab row with a
       browser-side set. Served now; the browser keeps no list. */
    documents: (clientId?: string) =>
      request<ApiResp<{ documents: PortalDocument[] }>>("/api/portal/self/documents",
        clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    /* Answers a SIGNED URL rather than the bytes: a 60-second link the browser
       follows directly, instead of the whole file through Singapore. */
    documentDownload: (documentId: string, clientId?: string) =>
      request<ApiResp<{ url: string; file_name: string | null }>>(
        `/api/portal/self/documents/${documentId}/download`,
        clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    documentRequests: (clientId?: string) =>
      request<ApiResp<{ requests: PortalDocumentRequest[]; upload?: PortalUploadPolicy }>>(
        "/api/portal/self/document-requests",
        clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    /** Send one file against one of this client's own requests (POST-B-327). Multipart, so it cannot go through `request`; never
     *  retried, bounded by the long upload bound, and a refusal comes back as the server's own sentence. */
    uploadToRequest: async (requestId: string, file: File, clientId?: string, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const form = new FormData();
      form.append("file", file);
      const headers: Record<string, string> = {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(clientId ? { "X-Portal-Client-Id": clientId } : {}),
      };
      const res = await fetchUpload(`${BASE_URL}/api/portal/self/document-requests/${encodeURIComponent(requestId)}/upload`,
        { headers, body: form, timeoutMs: LONG_REQUEST_BOUND_MS }, "write", onProgress);
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<ApiResp<PortalUploadAnswer>>(res, "write");
    },
    messages: (clientId?: string) =>
      request<ApiResp<{ messages: PortalMessage[] }>>("/api/portal/self/messages",
        clientId ? { headers: { "X-Portal-Client-Id": clientId } } : undefined),
    postMessage: (body: string, clientId?: string) =>
      request<ApiResp<{ message: PortalMessage }>>("/api/portal/self/messages", {
        method: "POST",
        body: JSON.stringify({ body } satisfies Body<"POST /api/portal/self/messages">),
        ...(clientId ? { headers: { "X-Portal-Client-Id": clientId } } : {}),
      }),
  },
  // Phase 4.6 — Online Payments (staff, accounting-gated). The gateway never does
  // accounting; receipts are created by the existing engine on a verified capture.
  payments: {
    createLink: (invoiceId: string) =>
      request("/api/payments/links", { method: "POST", body: JSON.stringify({ invoice_id: invoiceId } satisfies Body<"POST /api/payments/links">) }),
    listLinks: (invoiceId: string) => request(`/api/payments/links?invoice_id=${invoiceId}`),
    sendLink: (linkId: string) => request(`/api/payments/links/${linkId}/send`, { method: "POST" }),
    history: (invoiceId: string) => request(`/api/payments?invoice_id=${invoiceId}`),
  },
  // Phase 11 — AI Copilot Platform
  copilotV2: {
    listConversations: (params?: Record<string, string>) =>
      request(`/api/copilot/conversations${params ? "?" + new URLSearchParams(params) : ""}`),
    createConversation: (body: Body<"POST /api/copilot/conversations">) =>
      request("/api/copilot/conversations", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/copilot/conversations">) }),
    getConversation: (id: string) => request(`/api/copilot/conversations/${id}`),
    /** Delete the caller's own conversation and its messages (POST-A-645). */
    deleteConversation: (id: string) =>
      request(`/api/copilot/conversations/${id}`, { method: "DELETE" }),
    /** The caller's own open tasks, numbered as the general AI is given them (POST-A-677). */
    myTasks: () => request("/api/copilot/my-tasks"),
    /** Rename the caller's own conversation (POST-A-677). */
    renameConversation: (id: string, title: string) =>
      request(`/api/copilot/conversations/${id}`, { method: "PATCH", body: JSON.stringify({ title } satisfies Body<"PATCH /api/copilot/conversations/{conversation_id}">) }),
    sendMessage: (conversationId: string, body: Body<"POST /api/copilot/conversations/{conversation_id}/messages">) =>
      request(`/api/copilot/conversations/${conversationId}/messages`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/copilot/conversations/{conversation_id}/messages">) }),
    rateMessage: (messageId: string, body: Body<"POST /api/copilot/messages/{message_id}/feedback">) =>
      request(`/api/copilot/messages/${messageId}/feedback`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/copilot/messages/{message_id}/feedback">) }),
    suggestions: (context_type?: string) =>
      request(`/api/copilot/suggestions${context_type ? `?context_type=${context_type}` : ""}`),
    executiveDashboard: () => request("/api/copilot/executive-dashboard"),
    // `listRecommendations`, `actRecommendation` and `executeAction` were removed
    // with the three routes they called (ai-10): nothing generated a
    // recommendation, and the action route marked itself `executed` without
    // executing anything. An unused wrapper that still builds the URL is the
    // thing someone wires a button to next.
  },

  // ── Amendment v1.1 (Batch 7) — Practice / Revenue Operations / Knowledge ──
  // Thin fetch wrappers only. All computation (aging, GST, overdue, visibility)
  // is performed server-side; the frontend fetches + displays.
  practice: {
    get: () => request("/api/practice"),
    provision: () => request("/api/practice/provision", { method: "POST" }),
    /** Partner-only maintenance of the practice client's tax identity (PAN/GSTIN/state) and legal form. */
    updateIdentity: (body: Body<"PATCH /api/practice/identity">) =>
      request("/api/practice/identity", { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/practice/identity">) }),
  },
  account: {
    /**
     * Bootstrap a brand-new firm + first Partner user. Runs server-side
     * (service-role) so it is not blocked by the firm-isolation RLS that forbids
     * a firm-less user from inserting a firms row. Seeds the master CoA and
     * provisions the internal client when a PAN is supplied.
     */
    createFirm: (body: Body<"POST /api/onboarding/firm">) => request<ApiResp<{ firm: { id: string; name: string } }>>(
      "/api/onboarding/firm",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/onboarding/firm">) },
    ),
    /** Idempotently seed the firm's canonical master CoA (backend = single source of truth). */
    seedCoa: () => request<ApiResp<{ seeded: number; skipped: boolean }>>(
      "/api/onboarding/seed-coa",
      { method: "POST" },
    ),
  },
  /**
   * Recurring journal templates (ACC-06). The screen used to keep these in
   * localStorage, work out the next due date in the browser, and post
   * nothing. Generating now raises a DRAFT manual journal through the one
   * posting kernel; nothing is ever posted unprompted.
   */
  recurringJournals: {
    list: (params?: { client_id?: string; status?: string }) => {
      const q = new URLSearchParams();
      if (params?.client_id) q.set("client_id", params.client_id);
      if (params?.status) q.set("status", params.status);
      const qs = q.toString();
      return request<ApiResp<RecurringJournalTemplate[]>>(
        `/api/recurring-journals${qs ? `?${qs}` : ""}`);
    },
    create: (body: Body<"POST /api/recurring-journals">) =>
      request<ApiResp<RecurringJournalTemplate>>("/api/recurring-journals",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/recurring-journals">) }),
    get: (id: string) =>
      request<ApiResp<RecurringJournalTemplate>>(`/api/recurring-journals/${id}`),
    update: (id: string, body: Body<"PATCH /api/recurring-journals/{template_id}">) =>
      request<ApiResp<RecurringJournalTemplate>>(`/api/recurring-journals/${id}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/recurring-journals/{template_id}">) }),
    remove: (id: string) =>
      request<ApiResp<{ deleted: boolean; id: string }>>(`/api/recurring-journals/${id}`,
        { method: "DELETE" }),
    history: (id: string) =>
      request<ApiResp<RecurringJournalRun[]>>(`/api/recurring-journals/${id}/history`),
    /** The next few dates this template will generate on. Writes nothing. */
    preview: (id: string, count = 5) =>
      request<ApiResp<{ template_id: string; occurrences: string[] }>>(
        `/api/recurring-journals/${id}/preview?count=${count}`),
    /** One occurrence, on demand. Idempotent — a second call returns the first draft. */
    generate: (id: string, occurrence?: string) =>
      request<ApiResp<{ created: boolean; journal_entry_id: string | null; reason: string | null }>>(
        `/api/recurring-journals/${id}/generate${occurrence ? `?occurrence=${occurrence}` : ""}`,
        { method: "POST" }),
    /** Every due template. Idempotent; the daily sweep calls the same service. */
    runDue: (clientId?: string) =>
      request<ApiResp<{ generated_count: number; skipped_count: number; failed_count: number;
                        failed: { template_id: string; occurrence: string; error: string }[] }>>(
        `/api/recurring-journals/run${clientId ? `?client_id=${clientId}` : ""}`,
        { method: "POST" }),
  },
  billing: {
    /** Every SIGNED engagement letter the caller may see, for a schedule to name the one that agreed its fee (POST-B-332). */
    signedLetters: () =>
      request<ApiResp<{ engagements: SignedLetter[]; total: number }>>("/api/engagement-letters?status=Signed"),
    listSchedules: (activeOnly?: boolean) =>
      request<ApiResp<BillingSchedule[]>>(
        `/api/billing/schedules${activeOnly ? "?active_only=true" : ""}`),
    createSchedule: (body: Body<"POST /api/billing/schedules">) =>
      request<ApiResp<BillingSchedule>>("/api/billing/schedules",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/billing/schedules">) }),
    /**
     * Change a schedule's fee, cadence, service or active flag. There was no
     * update path at all until ACC-06 — a retainer whose fee went up could
     * only be recorded as a SECOND schedule, which then bills twice.
     * `client_id` is deliberately not updatable.
     */
    updateSchedule: (scheduleId: string, body: Body<"PATCH /api/billing/schedules/{schedule_id}">) =>
      request<ApiResp<BillingSchedule>>(`/api/billing/schedules/${scheduleId}`, {
        method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/billing/schedules/{schedule_id}">),
      }),
    /**
     * The practice's OWN service catalogue — what a retainer can bill for.
     * `billing_schedules.service_id` is mandatory (migration 206) and the
     * catalogue is client-owned, so the server resolves the firm's internal
     * client and answers from that one. `internal_client_id: null` means the
     * practice client is not provisioned, which is what `generate` 409s on.
     */
    serviceOptions: () => request<ApiResp<{
      internal_client_id: string | null;
      services: { id: string; name: string; hsn_sac: string | null;
                  default_rate_paise: number | null; gst_rate_bps: number | null }[];
    }>>("/api/billing/service-options"),
    /** The service codes (SAC) a Partner chooses a fee's code from, and the sentence a schedule with none shows (POST-A-606). Read it
     *  through `lib/billing/practiceSac.readSacOptions`. */
    sacOptions: () => request<ApiResp<unknown>>("/api/billing/sac-options"),
    generate: (scheduleId: string) =>
      request<ApiResp<BillingGenerateResult>>(
        `/api/billing/schedules/${scheduleId}/generate`, { method: "POST" }),
    /** Every schedule that is due, one draft each. A schedule with no service code is named and stays due. */
    prepareDue: () => request<ApiResp<BillingRun>>("/api/billing/run", { method: "POST" }),
    arAging: () => request("/api/billing/ar-aging"),
    dashboard: (params?: Record<string, string>) =>
      request(`/api/billing/collections/dashboard${params ? "?" + new URLSearchParams(params) : ""}`),
    sweep: () => request("/api/billing/collections/sweep", { method: "POST" }),
    // Flags the practice's OWN overdue fee invoices for internal follow-up. It
    // emails nobody — the customer-facing reminder is salesInvoices remind().
    // Named `sendReminders` against `/collections/send-reminders` until
    // 18-09-2026, when both were found to send nothing (migration 405).
    flagOverdueForFollowup: () =>
      request("/api/billing/collections/flag-followups", { method: "POST" }),
    // Billable, not-yet-billed time: what is worth money, and — apart — the time
    // that has NO rate (`no_rate`), which is never counted as zero. Read it with
    // `readUnbilledWork` (lib/time/unbilledWork), not as a bare payload.
    unbilledWork: (clientId?: string) =>
      request<ApiResp<unknown>>(
        `/api/billing/unbilled-work${clientId ? `?client_id=${clientId}` : ""}`),
    /** Hourly billing (POST-B-194). One client's unbilled time entry by entry, each priced by the server and each saying
     *  why it cannot be billed yet when it cannot. Read through `lib/billing/timeInvoice.readUnbilledEntries`. */
    unbilledEntries: (clientId: string) =>
      request<ApiResp<unknown>>(`/api/billing/unbilled-work/entries?client_id=${encodeURIComponent(clientId)}`),
    /** The lines a draft would carry for the chosen entries. Writes nothing. */
    previewTimeInvoice: (body: { client_id: string; entry_ids: string[]; group_by: string; write_down_paise: number | null }) =>
      request<ApiResp<unknown>>("/api/billing/time-invoices/preview", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/billing/time-invoices/preview">) }),
    /** Make ONE draft sales invoice in the practice's own books for the chosen entries and mark them billed by it. The
     *  rate of GST, the practice's service and the service code are stated here; the server holds no default for any of them. */
    createTimeInvoice: (body: { client_id: string; entry_ids: string[]; group_by: string; service_id: string; gst_rate_percent: number; sac_code: string; write_down_paise: number | null; write_down_reason: string | null }) =>
      request<ApiResp<unknown>>("/api/billing/time-invoices", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/billing/time-invoices">) }),
    // What an hour of each PERSON bills at (practice_management-11) — not
    // `cost_rate_paise`, which is what the hour costs the firm. null clears it.
    listBillableRates: () =>
      request<ApiResp<{ staff: StaffBillableRate[] }>>("/api/billing/staff-billable-rates"),
    setBillableRate: (userId: string, defaultBillableRatePaise: number | null) =>
      request<ApiResp<{ user_id: string; default_billable_rate_paise: number | null }>>(
        `/api/billing/staff-billable-rates/${userId}`, {
          method: "PUT",
          body: JSON.stringify({ default_billable_rate_paise: defaultBillableRatePaise } satisfies Body<"PUT /api/billing/staff-billable-rates/{user_id}">),
        }),
    // What an hour of each PERSON costs the practice (POST-B-321): the cost `/api/analytics/profitability` is built from.
    // Not `listBillableRates`, which is what an hour bills at. null clears it, and an unset rate is unknown, not zero.
    listCostRates: () => request<ApiResp<StaffCostRate[]>>("/api/billing/staff-cost-rates"),
    setCostRate: (userId: string, costRatePaise: number | null) =>
      request<ApiResp<{ user_id: string; cost_rate_paise: number | null }>>(
        `/api/billing/staff-cost-rates/${userId}`, {
          method: "PUT", body: JSON.stringify({ cost_rate_paise: costRatePaise } satisfies Body<"PUT /api/billing/staff-cost-rates/{user_id}">),
        }),
  },
  salesInvoices: {
    list: (clientId: string, params?: Record<string, string>) =>
      request(`/api/sales-invoices/?client_id=${clientId}${params ? "&" + new URLSearchParams(params) : ""}`),
    get: (id: string) => request(`/api/sales-invoices/${id}`),
    /** Make a draft invoice, by the route the invoice form saves through. The same key sent again returns the first answer and makes no second one. */
    create: (body: Body<"POST /api/sales-invoices/">, saveKey: string) => request<ApiResp<{ id: string; invoice_no: string }>>("/api/sales-invoices/", {
      method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/sales-invoices/">), headers: { "Idempotency-Key": saveKey } }),
    /** Email the customer a reminder for one overdue invoice, now. */
    remind: (id: string) => request<ApiResp<{ sent: boolean; to: string }>>(`/api/sales-invoices/${id}/remind`, { method: "POST" }),
    /** The reminders already emailed for it, newest first. */
    reminders: (id: string) => request<ApiResp<InvoiceReminder[]>>(`/api/sales-invoices/${encodeURIComponent(id)}/reminders`),
    /** What to look at where the boxes that decide an invoice's GSTR-1 table disagree, or null. `question` is
     *  `lib/invoices/classification.classificationQuestion`'s query string. */
    classificationNotice: (question: string) =>
      request<ApiResp<{ notice: string | null; operator_notice?: string | null }>>(`/api/sales-invoices/classification-notice?${question}`),
    /** Which sales of a day may collect income tax at source from the buyer (Income-tax Act 2025, s.394; POST-A-590), with each rate and who is left out. */
    tcsChoices: (invoiceDate: string) =>
      request<ApiResp<Data<"GET /api/sales-invoices/tcs-choices">>>(`/api/sales-invoices/tcs-choices?invoice_date=${encodeURIComponent(invoiceDate)}`),
    /** The tax on an invoice still being typed, and what the buyer then owes, by the rule the save uses. It writes nothing. */
    tcsPreview: (question: Body<"POST /api/sales-invoices/tcs-preview">) =>
      request<ApiResp<Data<"POST /api/sales-invoices/tcs-preview">>>("/api/sales-invoices/tcs-preview", {
        method: "POST", body: JSON.stringify(question satisfies Body<"POST /api/sales-invoices/tcs-preview">) }),
    /** The unit rate before GST that a GST-inclusive price stands for, as the invoice will compute the line (POST-A-490).
     *  Computes and writes nothing; a figure it cannot work back is refused in a sentence. */
    inclusiveRate: (question: {
      client_id: string; inclusive_paise: number; basis: "unit" | "line"; quantity: number; gst_rate_bps: number;
      discount_percent_bps: number | null; has_cess: boolean;
    }) => request<ApiResp<unknown>>("/api/sales-invoices/inclusive-rate", { method: "POST", body: JSON.stringify(question satisfies Body<"POST /api/sales-invoices/inclusive-rate">) }),
    /** Everything that would stop `issue` right now, as the server lists it (POST-A-125). Reads and writes nothing. */
    issuePreflight: (id: string) =>
      request<ApiResp<IssuePreflight>>(`/api/sales-invoices/${id}/issue-preflight`),
    /** Issued invoices with no ledger entry linked (POST-A-092). */
    unposted: (clientId?: string) =>
      request<ApiResp<UnpostedInvoices>>(`/api/sales-invoices/maintenance/unposted${clientId ? `?client_id=${clientId}` : ""}`),
    /** Draft invoices that already have a live Sales entry in the ledger, and what stands in the way of finishing each (POST-A-092).
     *  Reads and writes nothing. */
    postedDrafts: (clientId?: string) =>
      request<ApiResp<PostedDrafts>>(`/api/sales-invoices/maintenance/posted-drafts${clientId ? `?client_id=${clientId}` : ""}`),
    /** Post the ledger entry of an issued invoice that has none linked and link it (the server asks the locked year and refuses in words). */
    repostJournal: (id: string) =>
      request<ApiResp<{ invoice_id: string; journal_entry_id: string; already_posted: boolean }>>(
        `/api/sales-invoices/${id}/repost-journal`, { method: "POST" }),
    downloadPdf: (id: string, invoiceNo?: string) =>
      downloadFile(`/api/sales-invoices/${id}/pdf`, `invoice-${invoiceNo ?? id}.pdf`),
    send: (id: string, toEmail?: string) =>
      request(`/api/sales-invoices/${id}/send`, { method: "POST", body: JSON.stringify({ to_email: toEmail ?? null } satisfies Body<"POST /api/sales-invoices/{invoice_id}/send">) }),
    resend: (id: string, toEmail?: string) =>
      request(`/api/sales-invoices/${id}/resend`, { method: "POST", body: JSON.stringify({ to_email: toEmail ?? null } satisfies Body<"POST /api/sales-invoices/{invoice_id}/resend">) }),
    deliveries: (id: string) => request(`/api/sales-invoices/${id}/deliveries`),
  },
  purchaseBills: {
    /** The unit rate before GST that a GST-inclusive price on a supplier's bill stands for, as the bill will compute the line
     *  (POST-A-587). The same rule as the sales invoice's; a bill line has no discount, so none is sent. Computes and writes
     *  nothing; a figure it cannot work back is refused in a sentence. */
    inclusiveRate: (question: {
      client_id: string; inclusive_paise: number; basis: "unit" | "line"; quantity: number; gst_rate_bps: number; has_cess: boolean;
    }) => request<ApiResp<unknown>>("/api/purchase-bills/inclusive-rate", { method: "POST", body: JSON.stringify(question satisfies Body<"POST /api/purchase-bills/inclusive-rate">) }),
  },
  hsn: {
    // Smart HSN/SAC lookup — the firm's own library + firm history. Never
    // reads a Caflow-shipped master (HSN/SAC redesign). See routers/hsn.py.
    search: (q: string, opts?: { client_id?: string; type?: string; limit?: number }) => {
      const params = new URLSearchParams({ q });
      if (opts?.client_id) params.set("client_id", opts.client_id);
      if (opts?.type) params.set("type", opts.type);
      if (opts?.limit) params.set("limit", String(opts.limit));
      return request(`/api/hsn/search?${params.toString()}`);
    },
    /** Whether a document of this date can still carry the compensation cess typed on it (POST-A-764). `question` is
     *  `lib/gst/cessInForce.cessQuestion`'s query string. */
    cessInForce: (question: string) => request<ApiResp<{ notice: string | null }>>(`/api/hsn/cess-in-force?${question}`),
    /** What the GST rate list says of each line's code and rate (POST-B-107). `question` is `lib/gst/rateList.rateQuestion`'s query string. */
    rateList: (question: string) => request<ApiResp<{ lines: unknown[] }>>(`/api/hsn/rate-list?${question}`),
  },
  serviceCatalogue: {
    // Product & Service master (goods + services) — client-owned
    // (migration 182: "Client B must never inherit Client A's products").
    // hsn_sac must be a code from the firm-wide firmHsnLibrary. See
    // routers/service_catalogue.py.
    /** The active products whose GST rate the rate list does not give their code today (POST-B-107). */
    rateCheck: (clientId: string) => request<ApiResp<{ rows: { id: string; hsn: string; rate_bps: number; warning: string }[] }>>(`/api/service-catalogue/rate-check?client_id=${clientId}`),
    list: (clientId: string, opts?: { q?: string; include_archived?: boolean; limit?: number }) => {
      const p = new URLSearchParams({ client_id: clientId });
      if (opts?.q) p.set("q", opts.q);
      if (opts?.include_archived) p.set("include_archived", "true");
      if (opts?.limit) p.set("limit", String(opts.limit));
      return request(`/api/service-catalogue/?${p.toString()}`);
    },
    create: (body: Body<"POST /api/service-catalogue/">) =>
      request("/api/service-catalogue/", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/service-catalogue/">) }),
    // One request for a whole CSV import instead of one POST per row.
    // openingBalanceDate is ONE "as of" date for the whole batch (an
    // opening-stock import is a single conversion event, not N independent
    // ones) — omit to let the backend default to each row's client's
    // financial-year start.
    bulkCreate: (services: object[], openingBalanceDate?: string) =>
      request("/api/service-catalogue/bulk", {
        method: "POST",
        body: JSON.stringify({ services, opening_balance_date: openingBalanceDate || undefined } satisfies Body<"POST /api/service-catalogue/bulk">),
      }),
    update: (id: string, body: Body<"PATCH /api/service-catalogue/{service_id}">) =>
      request(`/api/service-catalogue/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/service-catalogue/{service_id}">) }),
    // Only succeeds when the item has never been picked into a transaction
    // line (use_count === 0) — the backend refuses otherwise,
    // with a message pointing at Archive instead. See routers/service_catalogue.py.
    delete: (id: string) =>
      request(`/api/service-catalogue/${id}`, { method: "DELETE" }),
    recordUsed: (id: string) =>
      request(`/api/service-catalogue/${id}/used`, { method: "POST" }),
  },
  firmHsnLibrary: {
    // The firm's own CA-owned, CA-curated HSN/SAC codes — the only source
    // Products/Services and invoice lines select from. Caflow ships no
    // shared master here. See routers/firm_hsn_library.py.
    /** The active codes whose GST rate the rate list does not give them today (POST-B-107). */
    rateCheck: () => request<ApiResp<{ rows: { id: string; hsn: string; rate_bps: number; warning: string }[] }>>("/api/firm-hsn-library/rate-check"),
    // Answers a WINDOW (`{codes, has_more, limit, max_limit}`; read it through `readWindow(data, "codes", limit)`).
    // `archived_only` lists only the retired codes, so the Archived tab is a window over them.
    list: (opts?: { q?: string; hsn_type?: string; include_archived?: boolean; archived_only?: boolean; limit?: number }) => {
      const p = new URLSearchParams();
      if (opts?.q) p.set("q", opts.q);
      if (opts?.hsn_type) p.set("hsn_type", opts.hsn_type);
      if (opts?.include_archived) p.set("include_archived", "true");
      if (opts?.archived_only) p.set("archived_only", "true");
      if (opts?.limit) p.set("limit", String(opts.limit));
      const qs = p.toString();
      return request(`/api/firm-hsn-library/${qs ? `?${qs}` : ""}`);
    },
    add: (body: Body<"POST /api/firm-hsn-library/">) =>
      request("/api/firm-hsn-library/", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/firm-hsn-library/">) }),
    // One request for a whole CSV import instead of one POST per row.
    bulkAdd: (codes: object[]) =>
      request("/api/firm-hsn-library/bulk", { method: "POST", body: JSON.stringify({ codes } satisfies Body<"POST /api/firm-hsn-library/bulk">) }),
    update: (id: string, body: Body<"PATCH /api/firm-hsn-library/{library_id}">) =>
      request(`/api/firm-hsn-library/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/firm-hsn-library/{library_id}">) }),
    retire: (id: string) =>
      request(`/api/firm-hsn-library/${id}`, { method: "DELETE" }),
    // Permanent delete — blocked server-side if the code is still referenced
    // anywhere (Product/Service catalogue, any invoice/note/bill line).
    purge: (id: string) =>
      request(`/api/firm-hsn-library/${id}/purge`, { method: "DELETE" }),
    bulkPurge: (ids: string[]) =>
      request("/api/firm-hsn-library/bulk-delete", { method: "POST", body: JSON.stringify({ ids } satisfies Body<"POST /api/firm-hsn-library/bulk-delete">) }),
  },
  firmHsnRateHistory: {
    // CA-entered, validity-dated GST rate versions per library code
    // (Decision D: mechanism only, never a Caflow-authoritative rate).
    // See routers/firm_hsn_rate_history.py.
    list: (firmHsnLibraryId: string) =>
      request<ApiResp<RecordedHsnRate[]>>(`/api/firm-hsn-rate-history/?firm_hsn_library_id=${encodeURIComponent(firmHsnLibraryId)}`),
    /** What the firm recorded for these codes on a date: a hint, and only for the codes with something recorded. */
    resolve: (codes: string[], asOf: string) =>
      request<ApiResp<{ codes: { hsn_code: string; rates: RecordedHsnRate[] }[] }>>(
        `/api/firm-hsn-rate-history/resolve?codes=${encodeURIComponent(codes.join(","))}&as_of=${encodeURIComponent(asOf)}`,
      ),
    add: (body: { firm_hsn_library_id: string; supply_type: string; gst_rate_pct: number; effective_from: string; effective_to: string | null; notes: string | null }) =>
      request<ApiResp<RecordedHsnRate>>("/api/firm-hsn-rate-history/", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/firm-hsn-rate-history/">) }),
    remove: (id: string) =>
      request<ApiResp<unknown>>(`/api/firm-hsn-rate-history/${encodeURIComponent(id)}`, { method: "DELETE" }),
  },
  receipts: {
    // `create` is gone (POST-A-620): nothing called it, and a receipt create without a save key is the second-press hole every
    // screen that records a receipt has closed. The Sales page's form and import call the route through `apiCall` with a key.

    /** APPLY AN ADVANCE TO INVOICES (SALES-14).
     *
     *  The endpoint has existed and been correct since task H3 — it reverses
     *  this receipt's prior allocations, re-validates each new one against the
     *  invoice's LIVE outstanding, re-applies, and rewrites
     *  `receipts.unallocated_paise` — and no screen called it. A customer who
     *  paid in advance had money in the books that could never be applied to
     *  the invoice it was for, from anywhere in the product.
     *
     *  It REPLACES the receipt's whole allocation set; send every line, not
     *  just the new one.
     */
    allocate: (receiptId: string, allocations: {
      sales_invoice_id: string; allocated_paise: number;
    }[]) =>
      request<{ success: boolean; data: { receipt_id: string; unallocated_paise?: number };
                error: string | null }>(
        `/api/receipts/${receiptId}/allocate`,
        { method: "PATCH", body: JSON.stringify({ allocations } satisfies Body<"PATCH /api/receipts/{receipt_id}/allocate">) }),
  },
  purchasePayments: {
    /** APPLY A STRANDED VENDOR ADVANCE TO BILLS — the AP mirror of SALES-14.
     *
     *  `PATCH /api/purchase-payments/{id}/allocate` was written at the same
     *  time as the AR one — `update_allocations_core`'s own docstring calls
     *  itself "the AP mirror of receipts.py" — and no screen called it either.
     *  It exists for two cases the service names: an advance left over by a
     *  bank-match settlement that exceeded the bills it was told about, and a
     *  payment recorded before the bill it is meant for existed. Neither could
     *  be resolved anywhere in the product.
     *
     *  It REPLACES the payment's whole allocation set; send every line, not
     *  just the new one. The server reverses the prior allocations first, so a
     *  bill this payment already cleared still has room for it.
     */
    allocate: (paymentId: string, allocations: {
      purchase_bill_id: string; allocated_paise: number;
    }[]) =>
      request<{ success: boolean; data: { payment_id: string; unallocated_paise?: number };
                error: string | null }>(
        `/api/purchase-payments/${paymentId}/allocate`,
        { method: "PATCH", body: JSON.stringify({ allocations } satisfies Body<"PATCH /api/purchase-payments/{payment_id}/allocate">) }),
  },
  knowledge: {
    listArticles: (params?: Record<string, string>) =>
      request(`/api/knowledge/articles${params ? "?" + new URLSearchParams(params) : ""}`),
    createArticle: (body: Body<"POST /api/knowledge/articles">) =>
      request("/api/knowledge/articles", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/knowledge/articles">) }),
    getArticle: (id: string) => request(`/api/knowledge/articles/${id}`),
    listVersions: (id: string) => request(`/api/knowledge/articles/${id}/versions`),
    editArticle: (id: string, content: string) =>
      request(`/api/knowledge/articles/${id}/versions`, { method: "POST", body: JSON.stringify({ content } satisfies Body<"POST /api/knowledge/articles/{article_id}/versions">) }),
    restoreVersion: (id: string, version: number) =>
      request(`/api/knowledge/articles/${id}/restore/${version}`, { method: "POST" }),
    archiveArticle: (id: string) =>
      request(`/api/knowledge/articles/${id}/archive`, { method: "POST" }),
    clientArticles: (clientId: string, query?: string) =>
      request(`/api/clients/${clientId}/knowledge${query ? `?query=${encodeURIComponent(query)}` : ""}`),
  },
  instructions: {
    list: (clientId: string) => request(`/api/clients/${clientId}/instructions`),
    create: (clientId: string, body: Body<"POST /api/clients/{client_id}/instructions">) =>
      request(`/api/clients/${clientId}/instructions`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/clients/{client_id}/instructions">) }),
    update: (clientId: string, id: string, body: Body<"PATCH /api/clients/{client_id}/instructions/{instruction_id}">) =>
      request(`/api/clients/${clientId}/instructions/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/clients/{client_id}/instructions/{instruction_id}">) }),
    archive: (clientId: string, id: string) =>
      request(`/api/clients/${clientId}/instructions/${id}/archive`, { method: "POST" }),
  },
  // M2: authorization-scoped global search (server enforces client assignment).
  search: (q: string) =>
    request(`/api/search?q=${encodeURIComponent(q)}`) as Promise<
      ApiResp<{ results: { id: string; category: string; title: string; subtitle?: string; href: string }[] }>
    >,
  // M3: client-assignment administration (Partner writes; Manager+ reads).
  assignments: {
    listForUser: (userId: string) =>
      request(`/api/assignments/users/${userId}`) as Promise<
        ApiResp<{ user_id: string; client_ids: string[]; read_only_client_ids?: string[]; last_days?: Record<string, string>; ended?: EndedAssignment[];
          /** The clients the member has through a team and by no assignment of their own (POST-B-043). */
          through_teams?: { client_id: string; ends_on: string | null; access: "full" | "read_only" }[] }>>,
    /** Make a member's access to one assigned client read-only, or full again (POST-B-345, a Partner's). A read-only member reads
     *  the client and changes nothing in it; the server refuses every change in words. */
    setAccess: (user_id: string, client_id: string, access: "full" | "read_only") =>
      request<ApiResp<{ user_id: string; client_id: string; access: string } & StillHaveIt>>("/api/assignments/access",
        { method: "PATCH", body: JSON.stringify({ user_id, client_id, access } satisfies Body<"PATCH /api/assignments/access">) }),
    /** Write, move or clear (null) the last day a member has a client (POST-B-043): the day is included, and the client goes back by itself the day
     *  after. On an assignment that has ended it gives the client again. */
    setLastDay: (user_id: string, client_id: string, ends_on: string | null) =>
      request<ApiResp<{ user_id: string; client_id: string; ends_on: string | null } & StillHaveIt>>("/api/assignments/last-day",
        { method: "PATCH", body: JSON.stringify({ user_id, client_id, ends_on } satisfies Body<"PATCH /api/assignments/last-day">) }),
    create: (user_id: string, client_id: string) =>
      request("/api/assignments", { method: "POST", body: JSON.stringify({ user_id, client_id } satisfies Body<"POST /api/assignments">) }),
    remove: (user_id: string, client_id: string) =>
      request<ApiResp<{ removed: boolean } & StillHaveIt>>(`/api/assignments?user_id=${encodeURIComponent(user_id)}&client_id=${encodeURIComponent(client_id)}`,
              { method: "DELETE" }),
  },
  /** Teams of the practice's people (POST-B-043): what a team has, everybody in it has. Whoever may assign clients makes them; whoever leads one gives it clients of their own list. */
  staffTeams: {
    list: () => request<ApiResp<{ may_make_teams: boolean; teams: unknown[] }>>("/api/staff-teams"),
    create: (body: { name: string; led_by: string | null; member_ids: string[] }) =>
      request<ApiResp<{ id: string }>>("/api/staff-teams", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/staff-teams">) }),
    /** The team as the form shows it, whole: a person left out is taken out of it. */
    change: (id: string, body: { name: string; led_by: string | null; member_ids: string[] }) =>
      request<ApiResp<{ id: string }>>(`/api/staff-teams/${id}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/staff-teams/{team_id}">) }),
    remove: (id: string) => request<ApiResp<{ removed: boolean }>>(`/api/staff-teams/${id}`, { method: "DELETE" }),
    /** `user_id` is one person in the team, or null for everybody in it. */
    giveClient: (id: string, body: { client_id: string; access: "full" | "read_only"; ends_on: string | null; user_id: string | null }) =>
      request<ApiResp<{ client_id: string }>>(`/api/staff-teams/${id}/clients`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/staff-teams/{team_id}/clients">) }),
    takeClientBack: (id: string, clientId: string, userId: string | null) =>
      request<ApiResp<{ removed: boolean }>>(`/api/staff-teams/${id}/clients/${clientId}${userId ? `?user_id=${encodeURIComponent(userId)}` : ""}`, { method: "DELETE" }),
  },
  // M4: governance approval workflows (maker-checker). Executive+ requests;
  // Partner approves/rejects; Manager+ reads.
  approvals: {
    list: (status?: string) =>
      request(`/api/approvals${status ? `?status=${status}` : ""}`) as Promise<
        ApiResp<{ requests: ApprovalRequest[] }>
      >,
    create: (request_type: string, payload: Record<string, unknown>) =>
      request<ApiResp<ApprovalRequest>>("/api/approvals", { method: "POST", body: JSON.stringify({ request_type, payload } satisfies Body<"POST /api/approvals">) }),
    /** `choice` is for a request that asks the approver to choose: which client is given, its last day (null: no end) and how (POST-B-043). */
    approve: (id: string, choice?: { client_id: string; ends_on: string | null; access: "full" | "read_only" }) =>
      request<ApiResp<ApprovalRequest>>(`/api/approvals/${id}/approve`, { method: "POST", ...(choice ? { body: JSON.stringify(choice) } : {}) }),
    reject: (id: string, reason?: string) =>
      request(`/api/approvals/${id}/reject`, { method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/approvals/{request_id}/reject">) }),
    cancel: (id: string) => request(`/api/approvals/${id}/cancel`, { method: "POST" }),
    /** Ask the firm's Partners for one permission (POST-A-543). Any member of staff may; the server says what may be
     *  asked for and that nobody approves their own. `asked_from` and `note` are the asker's own words, shown as such. */
    requestAccess: (body: { resource: string; action: string; asked_from?: string; note?: string }) =>
      request<ApiResp<{ id: string; status: string; asked_at: string | null }>>(
        "/api/approvals/access-requests", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/approvals/access-requests">) }),
    /** The caller's OWN requests for access and what became of each, newest first. Read through `readMine`. */
    myAccessRequests: () => request<ApiResp<unknown>>("/api/approvals/access-requests/mine"),
    /** Ask the firm's Partners for a client, by the name the person writes (POST-B-043). The answer never says whether the firm has such a client. */
    requestClient: (body: { client_name: string; access: "full" | "read_only"; until: string | null; note?: string }) =>
      request<ApiResp<{ id: string; status: string; asked_at: string | null }>>(
        "/api/approvals/client-requests", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/approvals/client-requests">) }),
    /** The caller's OWN requests for a client and what became of each, newest first. Read through `readMyClientRequests`. */
    myClientRequests: () => request<ApiResp<unknown>>("/api/approvals/client-requests/mine"),
  },
  // Module 9.0/M1: authoritative, append-only audit trail (Partner-only read).
  // Backed by the audit_log table, written server-side by audit_service.log_event
  // across every sensitive mutation (journals, invoices, compliance, clients,
  // users/roles, year-end, GST/TDS, platform actions, …).
  /** The Rule 3(1) edit log, queried.
   *
   *  Every filter is applied server-side and the log is paged with a cursor.
   *  What this replaced returned the most recent 200 rows firm-wide with no
   *  date range and no paging, and the screen filtered those 200 in the
   *  browser — so "show me April" showed whatever fell inside the last 200
   *  events. Dates are IST dates; the server converts the bounds.
   */
  audit: {
    list: (params?: {
      entity_type?: string; entity_id?: string; actor_id?: string;
      action?: string; date_from?: string; date_to?: string;
      cursor?: string; limit?: number;
    }) => {
      const q = new URLSearchParams(
        Object.entries(params ?? {})
          .filter(([, v]) => v != null && v !== "")
          .map(([k, v]) => [k, String(v)]),
      ).toString();
      return request(`/api/audit${q ? `?${q}` : ""}`) as Promise<ApiResp<AuditPage>>;
    },
    /** Everything that ever happened to ONE row.
     *
     *  For a journal entry pass "journal_entry,journal_line": migration 266
     *  keys a LINE's audit row to its parent entry id, and an entry's history
     *  that omits its lines omits the amounts. */
    entityHistory: (entityType: string, entityId: string,
                    params?: { cursor?: string; limit?: number }) => {
      const q = new URLSearchParams(
        Object.entries(params ?? {})
          .filter(([, v]) => v != null && v !== "")
          .map(([k, v]) => [k, String(v)]),
      ).toString();
      return request(
        `/api/audit/entity/${encodeURIComponent(entityType)}/` +
        `${encodeURIComponent(entityId)}${q ? `?${q}` : ""}`,
      ) as Promise<ApiResp<AuditPage>>;
    },
    /** Who opened one client's payroll, bank or document records, or exported them, newest first (POST-B-008). A window of
     *  `limit` rows from `offset` with the total. */
    personalDataReads: (clientId: string, params?: { limit?: number; offset?: number }) =>
      request<ApiResp<PersonalDataReadsPage>>(
        `/api/audit/personal-data-reads?client_id=${encodeURIComponent(clientId)}` +
        `&limit=${params?.limit ?? 50}&offset=${params?.offset ?? 0}`,
      ),
  },
  /** The data-protection registers (POST-B-009): people's requests about their data and breaches of personal data, and the record of
   *  processing. Every date is one the firm records; the product computes no statutory deadline. */
  dataProtection: {
    requests: (params?: { status?: string; limit?: number; offset?: number }) =>
      request<ApiResp<DataProtectionPage<DataPrincipalRequest>>>(`/api/data-protection/requests?${new URLSearchParams(
        Object.entries(params ?? {}).filter(([, v]) => v != null && v !== "").map(([k, v]) => [k, String(v)]),
      ).toString()}`),
    recordRequest: (body: DataPrincipalRequestIn) =>
      request<ApiResp<DataPrincipalRequest>>("/api/data-protection/requests", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/data-protection/requests">) }),
    changeRequest: (id: string, body: Body<"PATCH /api/data-protection/requests/{request_id}">) =>
      request<ApiResp<DataPrincipalRequest>>(`/api/data-protection/requests/${encodeURIComponent(id)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/data-protection/requests/{request_id}">) }),
    /** The records that may be the person who asked (POST-A-954). Which of them are is the firm's answer. */
    findPeople: (id: string, asked: { name: string; email: string; phone: string; pan: string }) =>
      request<ApiResp<PeopleFound>>(`/api/data-protection/requests/${encodeURIComponent(id)}/people?${new URLSearchParams(asked).toString()}`),
    /** What is held in the records ticked and who it may have been shared with. Nothing is stored or sent. */
    prepareAnswer: (id: string, people: PersonPicked[]) =>
      request<ApiResp<PersonAnswer>>(`/api/data-protection/requests/${encodeURIComponent(id)}/answer`, { method: "POST", body: JSON.stringify({ people } satisfies Body<"POST /api/data-protection/requests/{request_id}/answer">) }),
    answerLetter: (id: string, body: { people: PersonPicked[]; ticked: string[]; others: { who: string; what: string }[] }) =>
      downloadFile(`/api/data-protection/requests/${encodeURIComponent(id)}/answer.pdf`, "answer-to-a-data-request.pdf", undefined, body),
    breaches: (params?: { status?: string; limit?: number; offset?: number }) =>
      request<ApiResp<DataProtectionPage<PersonalDataBreach>>>(`/api/data-protection/breaches?${new URLSearchParams(
        Object.entries(params ?? {}).filter(([, v]) => v != null && v !== "").map(([k, v]) => [k, String(v)]),
      ).toString()}`),
    recordBreach: (body: PersonalDataBreachIn) =>
      request<ApiResp<PersonalDataBreach>>("/api/data-protection/breaches", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/data-protection/breaches">) }),
    changeBreach: (id: string, body: Body<"PATCH /api/data-protection/breaches/{breach_id}">) =>
      request<ApiResp<PersonalDataBreach>>(`/api/data-protection/breaches/${encodeURIComponent(id)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/data-protection/breaches/{breach_id}">) }),
    processingRecord: () => downloadFile("/api/data-protection/processing-record.csv", "processing-record.csv"),
    /** What the firm publishes about a person's data rights (DPDP Rules 2025, rules 9 and 14; POST-B-261), in its own words. */
    notice: () => request<ApiResp<DataRightsNoticeView>>("/api/data-protection/notice"),
    saveNotice: (body: DataRightsNoticeIn) =>
      request<ApiResp<DataRightsNoticeView>>("/api/data-protection/notice", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/data-protection/notice">) }),
  },
  // "Verify Books" (task #244) — on-demand books-integrity check, mirroring
  // QuickBooks' Verify/Rebuild. Same engine as the nightly scheduled sweep
  // (services/reconciliation_service.py); this just triggers it live.
  reconciliation: {
    verify: (client_id: string) =>
      request(`/api/reconciliation/verify`, {
        method: "POST", body: JSON.stringify({ client_id } satisfies Body<"POST /api/reconciliation/verify">),
      }) as Promise<ApiResp<ReconciliationRunResult>>,
    listRuns: (client_id: string, limit = 20) =>
      request(`/api/reconciliation/runs?client_id=${client_id}&limit=${limit}`) as Promise<
        ApiResp<{ runs: ReconciliationRun[] }>
      >,
    getRun: (run_id: string) =>
      request(`/api/reconciliation/runs/${run_id}`) as Promise<
        ApiResp<{ run: ReconciliationRun; findings: ReconciliationFinding[] }>
      >,
    resolveFinding: (finding_id: string, resolution_note?: string) =>
      request(`/api/reconciliation/findings/${finding_id}/resolve`, {
        method: "POST", body: JSON.stringify({ resolution_note } satisfies Body<"POST /api/reconciliation/findings/{finding_id}/resolve">),
      }) as Promise<ApiResp<{ finding: ReconciliationFinding }>>,
    checks: () =>
      request(`/api/reconciliation/checks`) as Promise<ApiResp<ReconciliationCheckCatalogue>>,
  },
  // Firm Branding & Document Customization
  branding: {
    get: () => request("/api/settings/branding"),
    update: (body: Body<"PUT /api/settings/branding">) =>
      request("/api/settings/branding", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/settings/branding">) }),
    uploadLogo: async (file: File, onProgress?: (p: UploadProgress) => void) => {
      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const form = new FormData();
      form.append("file", file);
      const res = await uploadForm(`${BASE_URL}/api/settings/branding/logo`, token, form, onProgress);
      // A refusal (a file too large, not a picture) is said in the server's sentence, never as its raw body (POST-A-650).
      if (!res.ok) throw new Error(await errorMessage(res));
      return jsonPlain<UntypedJson>(res, "write");
    },
  },
  invoiceSettings: {
    get: () => request("/api/settings/invoice-settings"),
    update: (body: Body<"PUT /api/settings/invoice-settings">) =>
      request("/api/settings/invoice-settings", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/settings/invoice-settings">) }),
  },
  invoiceTemplates: {
    list: () => request("/api/settings/invoice-templates"),
    create: (body: Body<"POST /api/settings/invoice-templates">) =>
      request("/api/settings/invoice-templates", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/settings/invoice-templates">) }),
    update: (id: string, body: Body<"PATCH /api/settings/invoice-templates/{template_id}">) =>
      request(`/api/settings/invoice-templates/${id}`, { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/settings/invoice-templates/{template_id}">) }),
    delete: (id: string) =>
      request(`/api/settings/invoice-templates/${id}`, { method: "DELETE" }),
    setDefault: (id: string) =>
      request(`/api/settings/invoice-templates/${id}/set-default`, { method: "POST" }),
    /** Stop using this template as the default — invoices go back to the
     *  built-in layout (sweep-settings-hub-1-06). */
    unsetDefault: (id: string) =>
      request(`/api/settings/invoice-templates/${id}/unset-default`, { method: "POST" }),
  },
  emailTemplates: {
    list: () => request("/api/settings/email-templates"),
    upsert: (body: Body<"POST /api/settings/email-templates">) =>
      request("/api/settings/email-templates", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/settings/email-templates">) }),
    delete: (id: string) =>
      request(`/api/settings/email-templates/${id}`, { method: "DELETE" }),
  },
  // M6: identity administration (audited, server-side; Partner-only writes).
  // The unified transaction feed replacing the `transactions` table migration
  // 139 dropped. Guarded by accounting:read server-side — the same permission
  // the sales-invoice and purchase-bill list endpoints use, so this is not a
  // looser route to the same rows.
  /**
   * Per-document ageing — the operational view behind the Schedule III note.
   * These endpoints have existed since migration 278 made outstanding_paise a
   * generated column (so the query returns what is OWED rather than everything
   * ever billed) and until now nothing in this app called them. Guarded by
   * accounting:read server-side, the same permission the invoice and bill list
   * endpoints use.
   *
   * Their buckets are OPERATIONAL (not due / 0-30 / 31-60 / 61-90 / 90+ days),
   * deliberately not the statutory ones — a collections view and a balance-sheet
   * note answer different questions.
   */
  ageing: {
    receivables: (clientId: string, asOf?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (asOf) q.set("as_of", asOf);
      return request<ApiResp<AgeingDetail<"invoices">>>(`/api/customers/ar-aging?${q}`);
    },
    payables: (clientId: string, asOf?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (asOf) q.set("as_of", asOf);
      return request<ApiResp<AgeingDetail<"bills">>>(`/api/vendors/ap-aging?${q}`);
    },
  },

  /**
   * A live report as a server-made PDF or spreadsheet (accounting-16). The file is
   * built in apps/api from the SAME report function the screen calls, headed by
   * the practice and naming the client, so what is downloaded is what is on
   * screen. A refusal (a ledger too long to print, a report that does not foot)
   * arrives as a thrown `API error 422: {"detail": …}` — read it with
   * `exportErrorMessage` from `lib/export/reportExport`.
   */
  reportExports: {
    download: (report: ExportReport, format: ExportFormat, clientId: string,
               params: ExportParams = {}) =>
      downloadFile(`/api/report-exports/${report}?${exportQuery(clientId, format, params)}`,
                   `${report}.${format}`),
    /** The same file, handed back rather than saved: the export page shares it to the client's portal (POST-B-171). */
    file: (report: ExportReport, format: ExportFormat, clientId: string, params: ExportParams = {}) =>
      fetchFile(`/api/report-exports/${report}?${exportQuery(clientId, format, params)}`, `${report}.${format}`),
  },

  /**
   * POST-A-205 slice 1 — one client's books as a ZIP of CSV files with a manifest (a Partner's, behind two-factor). The file is built on the server, one page of
   * each table at a time; it resolves to the response headers so the screen can say when the build found a problem in itself (`X-Export-Problems`: the list is in
   * `manifest.json` inside the file). A refusal (too large to read in one request, ran out of time, the audit log could not be written) is a thrown sentence.
   */
  dataExport: {
    clientBooks: (clientId: string) =>
      downloadFile(`/api/data-export/client-books?${new URLSearchParams({ client_id: clientId })}`, "books-export.zip"),
    /** Queue an export prepared in the background (POST-A-205): one client, or the whole firm when `clientId` is null. */
    askJob: (clientId: string | null, kind: DataExportKind) =>
      request<ApiResp<{ job: DataExportJob }>>("/api/data-export/jobs", {
        method: "POST", body: JSON.stringify((clientId ? { client_id: clientId, kind } : { kind }) satisfies Body<"POST /api/data-export/jobs">),
      }),
    jobs: () => request<ApiResp<{ jobs: DataExportJob[]; available: boolean; keep_days?: number }>>("/api/data-export/jobs"),
    /** A link to one part of a finished export for ten minutes. */
    jobLink: (jobId: string, part = 1) =>
      request<ApiResp<{ url: string; expires_in_seconds: number }>>(`/api/data-export/jobs/${encodeURIComponent(jobId)}/link?${new URLSearchParams({ part: String(part) })}`),
  },

  /** accounting-22 — interest on an overdue customer balance. The preview reads and
   *  writes nothing; `prepareDrafts` makes an ordinary DRAFT sales invoice
   *  (posts no journal, issues nothing, emails nothing). Every figure is the
   *  server's: a request carries a date and ids, never an amount. */
  lateInterest: {
    preview: (clientId: string, asOf?: string, customerId?: string) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (asOf) q.set("as_of", asOf);
      if (customerId) q.set("customer_id", customerId);
      return request<ApiResp<LateInterestPreview>>(`/api/late-interest/preview?${q}`);
    },
    terms: (clientId: string) =>
      request<ApiResp<{ customers: LateInterestTerms[] }>>(
        `/api/late-interest/terms?client_id=${encodeURIComponent(clientId)}`),
    setTerms: (body: {
      client_id: string; customer_id: string; rate_bps: number | null;
      grace_days: number; basis: string;
    }) =>
      request<ApiResp<LateInterestTerms>>("/api/late-interest/terms",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/late-interest/terms">) }),
    prepareDrafts: (body: {
      client_id: string; customer_id: string; as_of_date?: string; invoice_ids?: string[]; document: LateInterestDocumentKind;
    }) =>
      request<ApiResp<LateInterestDrafts>>("/api/late-interest/drafts",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/late-interest/drafts">) }),
  },

  // POST-A-093 — a client's saved narrations for its manual journals (routers/narration_templates.py). The words only: the journal
  // stores the words it is saved with, never a template.
  narrationTemplates: {
    list: (clientId: string) =>
      request<ApiResp<NarrationTemplate[]>>(`/api/narration-templates?client_id=${encodeURIComponent(clientId)}`),
    save: (clientId: string, narration: string) =>
      request<ApiResp<{ template: NarrationTemplate; created: boolean }>>("/api/narration-templates",
        { method: "POST", body: JSON.stringify({ client_id: clientId, narration } satisfies Body<"POST /api/narration-templates">) }),
    archive: (id: string, clientId: string) =>
      request<ApiResp<{ id: string; archived: boolean }>>(
        `/api/narration-templates/${encodeURIComponent(id)}?client_id=${encodeURIComponent(clientId)}`, { method: "DELETE" }),
  },
  /** accounting-20 — price lists. Every call keeps a list or a customer's pointer to one;
   *  none of them touches an invoice. `resolve` is asked when a catalogue item is
   *  picked and its answer lands in the rate box, where it stays editable. */
  priceLists: {
    list: (clientId: string, includeArchived = false) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (includeArchived) q.set("include_archived", "true");
      return request<ApiResp<{ price_lists: PriceList[] }>>(`/api/price-lists?${q}`);
    },
    customers: (clientId: string) =>
      request<ApiResp<{ customers: PriceListCustomerRow[] }>>(
        `/api/price-lists/customers?client_id=${encodeURIComponent(clientId)}`),
    resolve: (clientId: string, customerId: string, serviceCatalogueId: string) => {
      const q = new URLSearchParams({
        client_id: clientId, customer_id: customerId, service_catalogue_id: serviceCatalogueId });
      return request<ApiResp<ResolvedRate>>(`/api/price-lists/resolve?${q}`);
    },
    items: (listId: string, clientId: string) =>
      request<ApiResp<{ price_list: PriceList; items: PriceListItemRow[] }>>(
        `/api/price-lists/${encodeURIComponent(listId)}/items?client_id=${encodeURIComponent(clientId)}`),
    create: (clientId: string, name: string, description?: string) =>
      request<ApiResp<PriceList>>("/api/price-lists", { method: "POST",
        body: JSON.stringify({ client_id: clientId, name, description: description || null } satisfies Body<"POST /api/price-lists">) }),
    update: (listId: string, clientId: string,
             body: { name?: string; description?: string | null; is_active?: boolean }) =>
      request<ApiResp<PriceList>>(`/api/price-lists/${encodeURIComponent(listId)}`, {
        method: "PATCH", body: JSON.stringify({ ...body, client_id: clientId } satisfies Body<"PATCH /api/price-lists/{list_id}">) }),
    setItem: (listId: string, serviceCatalogueId: string, clientId: string, ratePaise: number) =>
      request<ApiResp<unknown>>(
        `/api/price-lists/${encodeURIComponent(listId)}/items/${encodeURIComponent(serviceCatalogueId)}`,
        { method: "PUT", body: JSON.stringify({ client_id: clientId, rate_paise: ratePaise } satisfies Body<"PUT /api/price-lists/{list_id}/items/{service_catalogue_id}">) }),
    removeItem: (listId: string, serviceCatalogueId: string, clientId: string) =>
      request<ApiResp<unknown>>(
        `/api/price-lists/${encodeURIComponent(listId)}/items/${encodeURIComponent(serviceCatalogueId)}`
        + `?client_id=${encodeURIComponent(clientId)}`, { method: "DELETE" }),
    assign: (clientId: string, customerId: string, priceListId: string | null) =>
      request<ApiResp<unknown>>("/api/price-lists/assign", { method: "PUT",
        body: JSON.stringify({ client_id: clientId, customer_id: customerId, price_list_id: priceListId } satisfies Body<"PUT /api/price-lists/assign">) }),
    groups: (clientId: string) =>
      request<ApiResp<{ groups: CustomerGroup[] }>>(`/api/price-lists/groups?client_id=${encodeURIComponent(clientId)}`),
    createGroup: (clientId: string, name: string) =>
      request<ApiResp<CustomerGroup>>("/api/price-lists/groups", { method: "POST", body: JSON.stringify({ client_id: clientId, name } satisfies Body<"POST /api/price-lists/groups">) }),
    /** Only what is sent changes; a price list sent as null is taken away. */
    updateGroup: (groupId: string, clientId: string, body: { name?: string; price_list_id?: string | null }) =>
      request<ApiResp<CustomerGroup>>(`/api/price-lists/groups/${encodeURIComponent(groupId)}`, {
        method: "PATCH", body: JSON.stringify({ ...body, client_id: clientId } satisfies Body<"PATCH /api/price-lists/groups/{group_id}">) }),
    deleteGroup: (groupId: string, clientId: string) =>
      request<ApiResp<unknown>>(
        `/api/price-lists/groups/${encodeURIComponent(groupId)}?client_id=${encodeURIComponent(clientId)}`, { method: "DELETE" }),
    putInGroup: (clientId: string, customerId: string, groupId: string | null) =>
      request<ApiResp<unknown>>("/api/price-lists/group-member", { method: "PUT",
        body: JSON.stringify({ client_id: clientId, customer_id: customerId, customer_group_id: groupId } satisfies Body<"PUT /api/price-lists/group-member">) }),
  },

  /** accounting-21 — the post-dated cheque register. `create`, `update` and `cancel`
   *  post nothing; `convert` is the one call that reaches the books, and the
   *  server does it through the ordinary receipt or payment engine. The browser
   *  never builds a receipt and never decides whether a cheque is due. */
  postDatedCheques: {
    list: (clientId: string, direction: PostDatedChequeDirection, includeFinished = false) => {
      const q = new URLSearchParams({ client_id: clientId, direction });
      if (includeFinished) q.set("include_finished", "true");
      return request<ApiResp<PostDatedChequeRegister>>(`/api/post-dated-cheques?${q}`);
    },
    options: (clientId: string, direction: PostDatedChequeDirection, partyId?: string) => {
      const q = new URLSearchParams({ client_id: clientId, direction });
      if (partyId) q.set("party_id", partyId);
      return request<ApiResp<PostDatedChequeOptions>>(`/api/post-dated-cheques/options?${q}`);
    },
    create: (body: PostDatedChequeWrite & {
      client_id: string; direction: PostDatedChequeDirection;
      customer_id?: string; vendor_id?: string;
      cheque_no: string; cheque_date: string; amount_paise: number;
    }) =>
      request<ApiResp<PostDatedCheque>>("/api/post-dated-cheques",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/post-dated-cheques">) }),
    update: (id: string, clientId: string, body: PostDatedChequeWrite) =>
      request<ApiResp<PostDatedCheque>>(`/api/post-dated-cheques/${encodeURIComponent(id)}`,
        { method: "PATCH", body: JSON.stringify({ ...body, client_id: clientId } satisfies Body<"PATCH /api/post-dated-cheques/{cheque_id}">) }),
    convert: (id: string, clientId: string, presentedOn?: string) =>
      request<ApiResp<PostDatedChequeConversion>>(
        `/api/post-dated-cheques/${encodeURIComponent(id)}/convert`,
        { method: "POST", body: JSON.stringify({
          client_id: clientId, ...(presentedOn ? { presented_on: presentedOn } : {}) } satisfies Body<"POST /api/post-dated-cheques/{cheque_id}/convert">) }),
    cancel: (id: string, clientId: string, reason?: string) =>
      request<ApiResp<PostDatedCheque>>(
        `/api/post-dated-cheques/${encodeURIComponent(id)}/cancel`,
        { method: "POST", body: JSON.stringify({ client_id: clientId, reason: reason || null } satisfies Body<"POST /api/post-dated-cheques/{cheque_id}/cancel">) }),
  },

  /** Is the AI answering? (ai-06) Partner-only (`firm:admin`), behind the MFA
   *  guard. `get` is free; `probe` makes ONE small real call to ONE provider and
   *  is rate limited, so the screen asks twice rather than once for both (a
   *  failing provider can spend the gateway's forty seconds, and `request`
   *  abandons at forty-five). */
  aiStatus: {
    get: () => request<ApiResp<AiStatus>>("/api/ai-status"),
    probe: (provider: AiProviderName) =>
      request<ApiResp<AiProbeAnswer>>(
        `/api/ai-status/probe?${new URLSearchParams({ provider })}`, { method: "POST" }),
    /** What the firm's AI use came to in an IST month (`YYYY-MM`; the current month when
     *  absent), and the allowance it is held to. Free: it reads two small aggregates. */
    usage: (month?: string) => {
      const url = month
        ? "/api/ai-status/usage?" + new URLSearchParams({ month }).toString()
        : "/api/ai-status/usage";
      return request<ApiResp<AiUsage>>(url);
    },
    booksSwitch: () => request<ApiResp<AiBooksSwitchState>>("/api/ai-status/books"),
    setBooksSwitch: (readsBooks: boolean) =>
      request<ApiResp<AiBooksSwitchState>>("/api/ai-status/books", { method: "PUT", body: JSON.stringify({ reads_books: readsBooks } satisfies Body<"PUT /api/ai-status/books">) }),
    /** Whether the assistant is given the books, for whoever is asking it. */
    readsTheBooks: () => request<ApiResp<{ reads_books: boolean; why_not: string | null }>>("/api/assistant/books"),
    /** Replace the allowance. EVERY key travels and `null` is no limit (or no notice), so what is sent is
     *  what the allowance is afterwards. The server judges the figures and answers a
     *  refusal in words. */
    setBudget: (monthlyTokenLimit: number | null, monthlyPageLimit: number | null, alertPercent: number | null) =>
      request<ApiResp<AiUsage>>("/api/ai-status/budget", {
        method: "PUT",
        body: JSON.stringify({
          monthly_token_limit: monthlyTokenLimit,
          monthly_page_limit: monthlyPageLimit,
          alert_percent: alertPercent,
        } satisfies Body<"PUT /api/ai-status/budget">),
      }),
    /** Set, change or (both `null`) take away the monthly limit of one member or one feature. */
    setLimit: (on: { member_id: string } | { feature: string }, monthlyTokenLimit: number | null, monthlyPageLimit: number | null) =>
      request<ApiResp<AiUsage>>("/api/ai-status/limits", {
        method: "PUT",
        body: JSON.stringify({ ...on, monthly_token_limit: monthlyTokenLimit, monthly_page_limit: monthlyPageLimit } satisfies Body<"PUT /api/ai-status/limits">),
      }),
  },

  /** gst-06 — the opening balance of the electronic credit ledger, keyed from the
   *  portal. It is an INPUT to the GSTR-3B set-off: nothing is posted or filed. */
  gstPortalStatements: {
    record: (body: PortalStatementWrite) =>
      request<ApiResp<{ gstin: string; statement: PortalStatementName }>>(
        "/api/gst-workspace/portal-statements/opening", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/gst-workspace/portal-statements/opening">) }),
    forget: (clientId: string, period: string, statement: PortalStatementName, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, period, statement });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<{ removed: boolean }>>(`/api/gst-workspace/portal-statements/opening?${q}`, { method: "DELETE" });
    },
  },
  /** POST-C-039: the refund of unused credit (Rule 89), worked from the books and the saved returns. Read only: Form RFD-01 is filed on the portal. */
  gstRefund: {
    working: (ask: RefundAsk) => request<ApiResp<RefundWorking>>(`/api/gst-workspace/refund/working?${refundQuery(ask)}`),
    file: (ask: RefundAsk, format: "pdf" | "xlsx") =>
      downloadFile(`/api/gst-workspace/refund/export?${refundQuery(ask)}&format=${format}`, `gst-refund.${format}`),
  },
  gstCreditLedger: {
    opening: (clientId: string, period: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, period });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<CreditLedgerOpeningAnswer>>(
        `/api/gst-workspace/credit-ledger/opening?${q}`);
    },
    setOpening: (body: CreditLedgerOpeningWrite) =>
      request<ApiResp<CreditLedgerOpeningAnswer>>(
        "/api/gst-workspace/credit-ledger/opening",
        { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/gst-workspace/credit-ledger/opening">) }),
    clearOpening: (clientId: string, period: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, period });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<CreditLedgerOpeningAnswer>>(
        `/api/gst-workspace/credit-ledger/opening?${q}`, { method: "DELETE" });
    },
  },

  /** THE supplier master. `public.suppliers` (migration 030) looked like a
   *  second one and was written only by /accounting/suppliers; migration 378
   *  retired it. Every purchase path — bill creation, TDS withholding, AP
   *  ageing, the Schedule III payables note, GSTR-2B matching, s.43B(h) —
   *  reads `vendors`, so a TDS section recorded anywhere else withholds nothing
   *  and s.40(a)(ia) disallows 30% of the payment. PUR-16. */
  customers: {
    /** The client's customers. `/api/customers/` has served this since the
     *  first sales work; the frontend reached it over PostgREST instead, which
     *  is why there was no helper here. */
    list: (clientId: string, includeInactive = false) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (includeInactive) q.set("include_inactive", "true");
      return request<ApiResp<{ id: string; name: string }[]>>(`/api/customers/?${q}`);
    },
    /** The customers this client invoiced most recently, newest first: ids only, for the top of the picker (POST-A-155). */
    recent: (clientId: string) =>
      request<ApiResp<RecentParties>>(`/api/customers/recent?${new URLSearchParams({ client_id: clientId })}`),
    /** Switch a customer off or on, through the server's edit (POST-A-619): it asks the person's permission and scopes the
     *  write to the firm, where the screen used to write `customers.is_active` over PostgREST. History is untouched. */
    setActive: (customerId: string, active: boolean) =>
      request<ApiResp<unknown>>(`/api/customers/${encodeURIComponent(customerId)}`, {
        method: "PATCH", body: JSON.stringify({ is_active: active } satisfies Body<"PATCH /api/customers/{customer_id}">),
      }),
  },

  vendors: {
    list: (clientId: string, includeInactive = false) => {
      const q = new URLSearchParams({ client_id: clientId });
      if (includeInactive) q.set("include_inactive", "true");
      return request<ApiResp<Vendor[]>>(`/api/vendors/?${q}`);
    },
    /** The suppliers this client billed against most recently, newest first: ids only, for the top of the picker (POST-A-155). */
    recent: (clientId: string) =>
      request<ApiResp<RecentParties>>(`/api/vendors/recent?${new URLSearchParams({ client_id: clientId })}`),
    create: (body: Body<"POST /api/vendors/">) =>
      request<ApiResp<Vendor & { duplicate?: boolean }>>("/api/vendors/",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/vendors/">) }),
    /** PATCH. NOTE: the server drops nulls (`model_dump(exclude_none=True)`),
     *  so an optional field cannot be CLEARED back to unset through here — a
     *  pre-existing property of every optional vendor field, not of this one. */
    update: (id: string, body: VendorWrite) =>
      request<ApiResp<Vendor>>(`/api/vendors/${id}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/vendors/{vendor_id}">) }),
  },

  /** One month's Invoice Furnishing Facility — CGST Rule 59(2), GST-11.
   *
   *  `period` is a CALENDAR MONTH (MMYYYY) and never the return period: a
   *  QRMP client's GSTR-1 period is the QUARTER, and the whole point of this
   *  facility is to furnish one month of it early. */
  iff: {
    compute: (clientId: string, period: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, period });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<IffWorking>>(`/api/gst-workspace/iff/compute?${q}`);
    },
    recordFurnished: (body: { client_id: string; period: string; gstin?: string; furnished_on: string; arn?: string; documents: string[] }) =>
      request<ApiResp<{ furnished: IffFurnishedMonth }>>(
        "/api/gst-workspace/iff/furnished", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/iff/furnished">) }),
    takeBackFurnished: (recordId: string, reason: string) =>
      request<ApiResp<{ id: string }>>(
        `/api/gst-workspace/iff/furnished/${recordId}/take-back`, { method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/gst-workspace/iff/furnished/{record_id}/take-back">) }),
  },

  /** FORM GST CMP-08 for one quarter — a COMPOSITION registration's flat-rate
   *  statement under s.10 (GST-25), never GSTR-1/GSTR-3B. `period` is any
   *  month of the quarter; the server always resolves it quarterly (Rule 62). */
  cmp08: {
    compute: (clientId: string, period: string, gstin?: string,
              interestPaise?: number) => {
      const q = new URLSearchParams({ client_id: clientId, period });
      if (gstin) q.set("gstin", gstin);
      if (interestPaise) q.set("interest_paise", String(interestPaise));
      return request<ApiResp<Cmp08Working>>(`/api/gst-workspace/cmp08/compute?${q}`);
    },
  },

  /** FORM GSTR-8 for one month — a s.52 e-commerce operator's TCS statement
   *  (GST-25), built from `ecommerceOperator`'s recorded seller rows. */
  gstr8: {
    compute: (clientId: string, period: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, period });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr8Working>>(`/api/gst-workspace/gstr8/compute?${q}`);
    },
  },

  /** What an e-commerce operator's sellers supplied through it — the rows
   *  GSTR-8 is built from, never this client's own sale (GST-25). */
  ecommerceOperator: {
    listSupplies: (clientId: string, period: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, period });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<{
        registered: Gstr8Supply[]; unregistered: Gstr8UnregisteredSupply[];
        amendments?: Gstr8Amendment[]; unregistered_amendments?: Gstr8UnregisteredAmendment[];
      }>>(`/api/ecommerce-operator/supplies?${q}`);
    },
    recordSupply: (body: {
      client_id: string; gstin?: string; period: string; supplier_gstin: string;
      place_of_supply?: string | null; gross_registered_paise?: number;
      returns_registered_paise?: number; gross_unregistered_paise?: number;
      returns_unregistered_paise?: number; igst_paise?: number;
      cgst_paise?: number; sgst_paise?: number; notes?: string | null;
    }) =>
      request<ApiResp<Gstr8Supply>>("/api/ecommerce-operator/supplies",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/ecommerce-operator/supplies">) }),
    deleteSupply: (supplyId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/ecommerce-operator/supplies/${supplyId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    recordUnregisteredSupply: (body: {
      client_id: string; gstin?: string; period: string; enrolment_id: string;
      gross_value_paise?: number; returns_paise?: number; notes?: string | null;
    }) =>
      request<ApiResp<Gstr8UnregisteredSupply>>("/api/ecommerce-operator/unregistered-supplies",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/ecommerce-operator/unregistered-supplies">) }),
    deleteUnregisteredSupply: (supplyId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/ecommerce-operator/unregistered-supplies/${supplyId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    /** GSTR-8 Table 4 — an amendment of a registered seller's row of an EARLIER month (POST-A-056). */
    recordAmendment: (body: {
      client_id: string; gstin?: string; period: string; original_period: string;
      original_supplier_gstin: string; original_place_of_supply?: string | null;
      supplier_gstin: string; place_of_supply?: string | null;
      gross_registered_paise?: number; returns_registered_paise?: number;
      gross_unregistered_paise?: number; returns_unregistered_paise?: number;
      igst_paise?: number; cgst_paise?: number; sgst_paise?: number;
      action: "add" | "delete"; notes?: string | null;
    }) =>
      request<ApiResp<Gstr8Amendment>>("/api/ecommerce-operator/amendments",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/ecommerce-operator/amendments">) }),
    deleteAmendment: (amendmentId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/ecommerce-operator/amendments/${amendmentId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    /** GSTR-8 Table 4.1 — an amendment of an Enrolment-ID seller's row of an EARLIER month. */
    recordUnregisteredAmendment: (body: {
      client_id: string; gstin?: string; period: string; original_period: string;
      original_enrolment_id: string; enrolment_id: string;
      gross_value_paise?: number; returns_paise?: number;
      action: "add" | "delete"; notes?: string | null;
    }) =>
      request<ApiResp<Gstr8UnregisteredAmendment>>("/api/ecommerce-operator/unregistered-amendments",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/ecommerce-operator/unregistered-amendments">) }),
    deleteUnregisteredAmendment: (amendmentId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/ecommerce-operator/unregistered-amendments/${amendmentId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
  },

  /** FORM GSTR-4 Annual for one financial year — a COMPOSITION
   *  registration's annual return (CGST s.39(2)/Rule 62(1)(ii), GST-25), built
   *  from `gstr4Annual`'s recorded Tables 4A-4D plus Table 5 (four summed
   *  CMP-08 statements). */
  gstr4Annual: {
    compute: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr4AnnualWorking>>(`/api/gst-workspace/gstr4-annual/compute?${q}`);
    },
    listB2BSupplies: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr4AnnualB2BSupply[]>>(`/api/gstr4-annual/b2b-supplies?${q}`);
    },
    recordB2BSupply: (body: {
      client_id: string; gstin?: string; financial_year: string; supplier_gstin: string;
      place_of_supply: string; rate_bps?: number; taxable_value_paise?: number;
      igst_paise?: number; cgst_paise?: number; sgst_paise?: number;
      cess_paise?: number; notes?: string | null;
    }) =>
      request<ApiResp<Gstr4AnnualB2BSupply>>("/api/gstr4-annual/b2b-supplies",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr4-annual/b2b-supplies">) }),
    deleteB2BSupply: (supplyId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/gstr4-annual/b2b-supplies/${supplyId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    listB2BRcSupplies: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr4AnnualB2BSupply[]>>(`/api/gstr4-annual/b2b-rc-supplies?${q}`);
    },
    recordB2BRcSupply: (body: {
      client_id: string; gstin?: string; financial_year: string; supplier_gstin: string;
      place_of_supply: string; rate_bps?: number; taxable_value_paise?: number;
      igst_paise?: number; cgst_paise?: number; sgst_paise?: number;
      cess_paise?: number; notes?: string | null;
    }) =>
      request<ApiResp<Gstr4AnnualB2BSupply>>("/api/gstr4-annual/b2b-rc-supplies",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr4-annual/b2b-rc-supplies">) }),
    deleteB2BRcSupply: (supplyId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/gstr4-annual/b2b-rc-supplies/${supplyId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    listUrpSupplies: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr4AnnualUrpSupply[]>>(`/api/gstr4-annual/urp-supplies?${q}`);
    },
    recordUrpSupply: (body: {
      client_id: string; gstin?: string; financial_year: string;
      counterparty_pan?: string | null; reverse_charge: boolean;
      place_of_supply: string; supply_type?: string | null; rate_bps?: number | null;
      taxable_value_paise?: number; igst_paise?: number; cgst_paise?: number;
      sgst_paise?: number; cess_paise?: number; notes?: string | null;
    }) =>
      request<ApiResp<Gstr4AnnualUrpSupply>>("/api/gstr4-annual/urp-supplies",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr4-annual/urp-supplies">) }),
    deleteUrpSupply: (supplyId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/gstr4-annual/urp-supplies/${supplyId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    listImportOfServices: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr4AnnualImportOfService[]>>(`/api/gstr4-annual/import-of-services?${q}`);
    },
    recordImportOfService: (body: {
      client_id: string; gstin?: string; financial_year: string; place_of_supply: string;
      rate_bps?: number; taxable_value_paise?: number; igst_paise?: number;
      cess_paise?: number; notes?: string | null;
    }) =>
      request<ApiResp<Gstr4AnnualImportOfService>>("/api/gstr4-annual/import-of-services",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr4-annual/import-of-services">) }),
    deleteImportOfService: (supplyId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/gstr4-annual/import-of-services/${supplyId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
  },

  /** The annual return's working (GST-10). */
  gstr9: {
    compute: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId,
                                      financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<GSTR9Working>>(`/api/gst-workspace/gstr9/compute?${q}`);
    },
  },

  /** FORM GSTR-9C — the audited-books reconciliation statement (CGST s.44,
   *  Rule 80(3), GST-25), built from `gstr9c`'s recorded Tables 5/7/12/16
   *  plus the rate-wise (9/11/Part V) and expense-head (14) child rows. */
  gstr9c: {
    compute: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Gstr9cWorking>>(`/api/gst-workspace/gstr9c/compute?${q}`);
    },
    getReconciliation: (clientId: string, financialYear: string, gstin?: string) => {
      const q = new URLSearchParams({ client_id: clientId, financial_year: financialYear });
      if (gstin) q.set("gstin", gstin);
      return request<ApiResp<Record<string, unknown> | null>>(`/api/gstr9c/reconciliation?${q}`);
    },
    saveReconciliation: (body: {
      client_id: string; gstin?: string; financial_year: string;
      act_name?: string | null;
      gstr9c_required?: boolean | null;
      gstr9c_furnished_on?: string | null;
      late_fee_paid_igst_paise?: number | null;
      late_fee_paid_cgst_paise?: number | null;
      late_fee_paid_sgst_paise?: number | null;
      turnover_in_state_paise?: number | null;
      turnover_per_audited_fs_paise?: number | null;
      unbilled_revenue_begin_paise?: number | null;
      unadjusted_advances_end_paise?: number | null;
      deemed_supply_paise?: number | null;
      credit_notes_issued_post_fy_paise?: number | null;
      trade_discount_not_permissible_paise?: number | null;
      unbilled_revenue_end_paise?: number | null;
      unadjusted_advances_begin_paise?: number | null;
      credit_notes_in_fs_not_permissible_paise?: number | null;
      sez_dta_adjustment_paise?: number | null;
      composition_period_turnover_paise?: number | null;
      section_15_adjustment_paise?: number | null;
      forex_adjustment_paise?: number | null;
      other_turnover_adjustment_paise?: number | null;
      turnover_after_adjustments_paise?: number | null;
      turnover_reasons?: string[];
      exempt_nil_nongst_turnover_paise?: number | null;
      zero_rated_no_tax_turnover_paise?: number | null;
      reverse_charge_turnover_paise?: number | null;
      ecommerce_9_5_turnover_paise?: number | null;
      taxable_turnover_after_adjustments_paise?: number | null;
      taxable_turnover_reasons?: string[];
      itc_per_audited_fs_paise?: number | null;
      itc_booked_earlier_fy_claimed_this_fy_paise?: number | null;
      itc_booked_this_fy_claimed_later_fy_paise?: number | null;
      itc_reasons?: string[];
      unreconciled_itc_tax_igst_paise?: number | null;
      unreconciled_itc_tax_cgst_paise?: number | null;
      unreconciled_itc_tax_sgst_paise?: number | null;
      unreconciled_itc_tax_cess_paise?: number | null;
      unreconciled_itc_interest_paise?: number | null;
      unreconciled_itc_penalty_paise?: number | null;
      itc_reasons_16?: string[];
      notes?: string | null;
    }) =>
      request<ApiResp<Record<string, unknown>>>("/api/gstr9c/reconciliation",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr9c/reconciliation">) }),
    listRateWiseLines: (clientId: string, reconciliationId: string, tableRef?: "9" | "11" | "partv") => {
      const q = new URLSearchParams({ client_id: clientId, reconciliation_id: reconciliationId });
      if (tableRef) q.set("table_ref", tableRef);
      return request<ApiResp<Gstr9cRateWiseLine[]>>(`/api/gstr9c/rate-wise-lines?${q}`);
    },
    addRateWiseLine: (body: {
      client_id: string; reconciliation_id: string; table_ref: "9" | "11" | "partv";
      rate_description: string; taxable_value_paise?: number; igst_paise?: number;
      cgst_paise?: number; sgst_paise?: number; cess_paise?: number;
    }) =>
      request<ApiResp<Gstr9cRateWiseLine>>("/api/gstr9c/rate-wise-lines",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr9c/rate-wise-lines">) }),
    deleteRateWiseLine: (lineId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/gstr9c/rate-wise-lines/${lineId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    listExpenseLines: (clientId: string, reconciliationId: string) =>
      request<ApiResp<Gstr9cExpenseLine[]>>(
        `/api/gstr9c/expense-lines?client_id=${encodeURIComponent(clientId)}` +
        `&reconciliation_id=${encodeURIComponent(reconciliationId)}`),
    addExpenseLine: (body: {
      client_id: string; reconciliation_id: string; expense_head: string;
      value_paise?: number; total_itc_paise?: number;
      eligible_itc_availed_paise?: number;
    }) =>
      request<ApiResp<Gstr9cExpenseLine>>("/api/gstr9c/expense-lines",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr9c/expense-lines">) }),
    deleteExpenseLine: (lineId: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/gstr9c/expense-lines/${lineId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
  },

  /** Saving the year's working as the GSTR-9 draft, apart from the GSTR-9 read: the SERVER builds it (no computed figure is sent; only the CA's annual figures, POST-A-630), and
   *  refuses in words while any month's monthly returns are not furnished. */
  /** The year's working with the CA's annual figures (POST-A-630). It writes nothing; it is a POST because the figures travel in
   *  the body. With none sent, the year's draft's own are used, if it holds any. */
  gstr9WithFigures: {
    working: (clientId: string, financialYear: string, figures?: GSTR9Figures, gstin?: string) =>
      request<ApiResp<GSTR9Working>>("/api/gst-workspace/gstr9/working", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, financial_year: financialYear, ...(figures ? { figures } : {}),
          ...(gstin ? { gstin } : {}) } satisfies Body<"POST /api/gst-workspace/gstr9/working">),
      }),
  },

  gstr9Draft: {
    save: (clientId: string, financialYear: string, figures?: GSTR9Figures, gstin?: string) =>
      request<ApiResp<Record<string, unknown>>>("/api/gst-workspace/gstr9/save-working",
        { method: "POST", body: JSON.stringify({ client_id: clientId, financial_year: financialYear, ...(figures ? { figures } : {}),
          ...(gstin ? { gstin } : {}) } satisfies Body<"POST /api/gst-workspace/gstr9/save-working">) }),
  },

  /** The bill-wise breakup of a client's opening balances (ACC-14). */
  /** PUR-25 — purchase order, goods receipt, three-way match. */
  purchaseCycle: {
    vocabulary: () =>
      request<ApiResp<PurchaseCycleVocabulary>>("/api/purchase-cycle/vocabulary"),
    orders: (clientId: string, onlyOpen = false) =>
      request<ApiResp<PurchaseOrder[]>>(
        `/api/purchase-cycle/orders?client_id=${encodeURIComponent(clientId)}`
        + `&only_open=${onlyOpen ? "true" : "false"}`),
    orderLines: (id: string, clientId: string) =>
      request<ApiResp<Record<string, unknown>[]>>(
        `/api/purchase-cycle/orders/${id}/lines`
        + `?client_id=${encodeURIComponent(clientId)}`),
    orderPosition: (id: string, clientId: string) =>
      request<ApiResp<PurchaseOrderPosition>>(
        `/api/purchase-cycle/orders/${id}/position`
        + `?client_id=${encodeURIComponent(clientId)}`),
    createOrder: (body: Body<"POST /api/purchase-cycle/orders">) =>
      request<ApiResp<PurchaseOrder>>("/api/purchase-cycle/orders",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/purchase-cycle/orders">) }),
    updateOrder: (id: string, clientId: string, body: Body<"PATCH /api/purchase-cycle/orders/{order_id}">) =>
      request<ApiResp<PurchaseOrder>>(
        `/api/purchase-cycle/orders/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/purchase-cycle/orders/{order_id}">) }),
    receipts: (clientId: string) =>
      request<ApiResp<GoodsReceipt[]>>(
        `/api/purchase-cycle/receipts?client_id=${encodeURIComponent(clientId)}`),
    receiptLines: (id: string, clientId: string) =>
      request<ApiResp<Record<string, unknown>[]>>(
        `/api/purchase-cycle/receipts/${id}/lines`
        + `?client_id=${encodeURIComponent(clientId)}`),
    createReceipt: (body: Body<"POST /api/purchase-cycle/receipts">) =>
      request<ApiResp<GoodsReceipt>>("/api/purchase-cycle/receipts",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/purchase-cycle/receipts">) }),
    updateReceipt: (id: string, clientId: string, body: Body<"PATCH /api/purchase-cycle/receipts/{receipt_id}">) =>
      request<ApiResp<GoodsReceipt>>(
        `/api/purchase-cycle/receipts/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/purchase-cycle/receipts/{receipt_id}">) }),
    matchBill: (billId: string, clientId: string) =>
      request<ApiResp<ThreeWayMatch>>(
        `/api/purchase-cycle/bills/${billId}/match`
        + `?client_id=${encodeURIComponent(clientId)}`),
    /** What a new bill for this order starts with. Writes nothing. */
    orderBillSeed: (id: string, clientId: string) =>
      request<ApiResp<OrderBillSeed>>(`/api/purchase-cycle/orders/${id}/bill-seed?client_id=${encodeURIComponent(clientId)}`),
    billedOn: (receiptId: string, clientId: string, billId: string | null) =>
      request<ApiResp<unknown>>(`/api/purchase-cycle/receipts/${receiptId}/billed-on?client_id=${encodeURIComponent(clientId)}`,
        { method: "PUT", body: JSON.stringify({ bill_id: billId } satisfies Body<"PUT /api/purchase-cycle/receipts/{receipt_id}/billed-on">) }),
    /** Works the figure out and writes nothing. */
    notBilled: (clientId: string, asked: NotBilledAsked) =>
      request<ApiResp<NotBilledRead>>(`/api/purchase-cycle/received-not-billed/working?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST", body: JSON.stringify(asked satisfies Body<"POST /api/purchase-cycle/received-not-billed/working">), asked: "read" }),
    recordNotBilled: (clientId: string, asked: NotBilledAsked) =>
      request<ApiResp<NotBilledRead>>(`/api/purchase-cycle/received-not-billed?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST", body: JSON.stringify(asked satisfies Body<"POST /api/purchase-cycle/received-not-billed">) }),
    takeBackNotBilled: (clientId: string, asAt: string) =>
      request<ApiResp<NotBilledRead>>(`/api/purchase-cycle/received-not-billed?client_id=${encodeURIComponent(clientId)}&as_at=${encodeURIComponent(asAt)}`,
        { method: "DELETE" }),
  },

  /** SALES-21 — quotation, proforma invoice, sales order, Rule 55 challan. */
  salesCycle: {
    /** The unit rate before GST that a price including GST on a quotation, order or challan line stands for (POST-A-587 (2)),
     *  by the invoice editor's rule, under the permission that writes these documents. Computes and writes nothing. */
    inclusiveRate: (question: { client_id: string; inclusive_paise: number; quantity: number; gst_rate_bps: number }) =>
      request<ApiResp<unknown>>("/api/sales-cycle/inclusive-rate", { method: "POST", body: JSON.stringify(question satisfies Body<"POST /api/sales-cycle/inclusive-rate">) }),
    vocabulary: () =>
      request<ApiResp<SalesCycleVocabulary>>("/api/sales-cycle/vocabulary"),
    quotations: (clientId: string, kind?: string) =>
      request<ApiResp<SalesQuotation[]>>(
        `/api/sales-cycle/quotations?client_id=${encodeURIComponent(clientId)}`
        + (kind ? `&kind=${encodeURIComponent(kind)}` : "")),
    quotationLines: (id: string, clientId: string) =>
      request<ApiResp<Record<string, unknown>[]>>(
        `/api/sales-cycle/quotations/${id}/lines`
        + `?client_id=${encodeURIComponent(clientId)}`),
    createQuotation: (body: Body<"POST /api/sales-cycle/quotations">) =>
      request<ApiResp<SalesQuotation>>("/api/sales-cycle/quotations",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/sales-cycle/quotations">) }),
    updateQuotation: (id: string, clientId: string, body: Body<"PATCH /api/sales-cycle/quotations/{quotation_id}">) =>
      request<ApiResp<SalesQuotation>>(
        `/api/sales-cycle/quotations/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/sales-cycle/quotations/{quotation_id}">) }),
    orders: (clientId: string, onlyOpen = false) =>
      request<ApiResp<SalesOrder[]>>(
        `/api/sales-cycle/orders?client_id=${encodeURIComponent(clientId)}`
        + `&only_open=${onlyOpen ? "true" : "false"}`),
    orderPosition: (id: string, clientId: string) =>
      request<ApiResp<OrderPosition>>(
        `/api/sales-cycle/orders/${id}/position`
        + `?client_id=${encodeURIComponent(clientId)}`),
    /** What a new invoice raised from this order starts with (POST-A-104). Writes nothing. */
    orderInvoiceSeed: (id: string, clientId: string) =>
      request<ApiResp<OrderInvoiceSeed>>(
        `/api/sales-cycle/orders/${id}/invoice-seed`
        + `?client_id=${encodeURIComponent(clientId)}`),
    createOrder: (body: Body<"POST /api/sales-cycle/orders">) =>
      request<ApiResp<SalesOrder>>("/api/sales-cycle/orders",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/sales-cycle/orders">) }),
    updateOrder: (id: string, clientId: string, body: Body<"PATCH /api/sales-cycle/orders/{order_id}">) =>
      request<ApiResp<SalesOrder>>(
        `/api/sales-cycle/orders/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/sales-cycle/orders/{order_id}">) }),
    challans: (clientId: string) =>
      request<ApiResp<DeliveryChallan[]>>(
        `/api/sales-cycle/challans?client_id=${encodeURIComponent(clientId)}`),
    challan: (id: string, clientId: string) =>
      request<ApiResp<ChallanParticulars>>(
        `/api/sales-cycle/challans/${id}?client_id=${encodeURIComponent(clientId)}`),
    /** The issued challan in the three marked copies of CGST Rule 55(2) (POST-A-922). */
    challanPdf: (id: string, clientId: string) =>
      downloadFile(`/api/sales-cycle/challans/${id}/pdf?client_id=${encodeURIComponent(clientId)}`, "delivery-challan.pdf"),
    createChallan: (body: Body<"POST /api/sales-cycle/challans">) =>
      request<ApiResp<DeliveryChallan>>("/api/sales-cycle/challans",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/sales-cycle/challans">) }),
    updateChallan: (id: string, clientId: string, body: Body<"PATCH /api/sales-cycle/challans/{challan_id}">) =>
      request<ApiResp<DeliveryChallan>>(
        `/api/sales-cycle/challans/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/sales-cycle/challans/{challan_id}">) }),
    /** POST-A-417 — cancel a challan whose goods did not leave (a draft keeps its number and is cancelled, not deleted). The server's status table
     *  (`delivery_challan.AMENDMENT_MAY_MAKE`) decides what may be cancelled and answers a refusal in a sentence. Its own wrapper because the amendment wrapper above is never
     *  given a status (a source guard holds that): the one status this screen asks for is this one, and it is the only body this sends. A write: not sent again after a dropped connection. */
    cancelChallan: (id: string, clientId: string) =>
      request<ApiResp<DeliveryChallan>>(
        `/api/sales-cycle/challans/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify({ status: "cancelled" } satisfies Body<"PATCH /api/sales-cycle/challans/{challan_id}">) }),
    /** POST-A-398 — issue a draft challan: the goods leave on it. The one door that makes a challan issued; the server asks what a challan must hold and answers a refusal in a sentence.
     *  A write: it is not sent again after a dropped connection. */
    issueChallan: (id: string, clientId: string) =>
      request<ApiResp<DeliveryChallan>>(
        `/api/sales-cycle/challans/${id}/issue?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST" }),
    /** GST-30 — FORM GST ITC-04 derived from the job-work challans entered.
     *  With no `window`, every reading's windows are listed and none is chosen. */
    itc04: (clientId: string, financialYear: string, window?: string | null) =>
      request<ApiResp<Itc04Statement>>(
        `/api/sales-cycle/itc-04?client_id=${encodeURIComponent(clientId)}`
        + `&financial_year=${encodeURIComponent(financialYear)}`
        + (window ? `&window=${encodeURIComponent(window)}` : "")),
    /** One lot of goods coming back from a job worker, against its challan line. */
    recordChallanReturn: (challanId: string, body: ChallanReturnBody) =>
      request<ApiResp<{ id: string; challan_marked_received_back: boolean }>>(
        `/api/sales-cycle/challans/${challanId}/returns`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/sales-cycle/challans/{challan_id}/returns">) }),
    /** POST-A-418 — take back a lot recorded by mistake: a soft delete that keeps the day, the person and the reason. A write: not sent again after a dropped connection. */
    retractChallanReturn: (challanId: string, lotId: string, clientId: string, reason: string) =>
      request<ApiResp<{ id: string; challan_back_to_issued: boolean }>>(
        `/api/sales-cycle/challans/${challanId}/returns/${lotId}/retract`,
        { method: "POST", body: JSON.stringify({ client_id: clientId, reason } satisfies Body<"POST /api/sales-cycle/challans/{challan_id}/returns/{lot_id}/retract">) }),
  },

  openingDocuments: {
    kinds: () =>
      request<ApiResp<OpeningDocumentKinds>>("/api/opening-documents/kinds"),
    list: (clientId: string, kind: "receivable" | "payable") =>
      request<ApiResp<OpeningDocumentListing>>(
        `/api/opening-documents?client_id=${encodeURIComponent(clientId)}`
        + `&kind=${encodeURIComponent(kind)}`),
    create: (body: {
      client_id: string;
      kind: "receivable" | "payable";
      party_id: string;
      document_no: string;
      document_date: string;
      due_date?: string | null;
      outstanding_paise: number;
      notes?: string | null;
    }) => request<ApiResp<OpeningDocument>>("/api/opening-documents",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/opening-documents">) }),
    remove: (id: string, clientId: string, kind: "receivable" | "payable") =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/opening-documents/${id}?client_id=${encodeURIComponent(clientId)}`
        + `&kind=${encodeURIComponent(kind)}`,
        { method: "DELETE" }),
    /** A spreadsheet of open invoices or bills, judged row by row (accounting-05).
     *  Bad rows come back by number, good ones land, a re-upload records
     *  nothing twice. `dryRun` judges and writes nothing. */
    bulkImport: (body: {
      client_id: string;
      kind: "receivable" | "payable";
      rows: OpeningDocumentImportRow[];
      dry_run?: boolean;
    }) => request<ApiResp<OpeningDocumentBulkResult>>("/api/opening-documents/bulk",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/opening-documents/bulk">) }),
    /** Both sides at once — what the Opening Balances tab opens on. */
    reconciliation: (clientId: string) =>
      request<ApiResp<OpeningReconciliation>>(
        `/api/opening-documents/reconciliation?client_id=${encodeURIComponent(clientId)}`),
  },

  /** Which GST registrations a client holds (GST-20). */
  clientGstRegistrations: {
    kinds: () =>
      request<ApiResp<GstRegistrationKinds>>("/api/client-gst-registrations/kinds"),
    list: (clientId: string) =>
      request<ApiResp<ClientGstRegistration[]>>(
        `/api/client-gst-registrations?client_id=${encodeURIComponent(clientId)}`),
    create: (body: {
      client_id: string;
      gstin: string;
      registration_type: string;
      filing_frequency: string | null;
      trade_name?: string | null;
      effective_from?: string | null;
      composition_category?: string | null;
    }) => request<ApiResp<ClientGstRegistration>>("/api/client-gst-registrations",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/client-gst-registrations">) }),
    /** Records a s.29 cancellation. NOT a delete — the returns for every period
     *  the registration was live are still owed. */
    close: (id: string, clientId: string, effectiveTo: string) =>
      request<ApiResp<ClientGstRegistration>>(
        `/api/client-gst-registrations/${id}/close`,
        { method: "POST",
          body: JSON.stringify({ client_id: clientId, effective_to: effectiveTo } satisfies Body<"POST /api/client-gst-registrations/{registration_id}/close">) }),
    /** For a registration recorded in ERROR. The server refuses once a return
     *  has been prepared under it. */
    remove: (id: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/client-gst-registrations/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    /** The client's CGST s.2(6) aggregate turnover per financial year (GST-17).
     *
     *  Notification 78/2020-Central Tax sets the GSTR-1 Table 12 HSN digit
     *  requirement from the PRECEDING year's figure, and nothing in this
     *  product can derive it: s.2(6) is computed on the PAN, all-India, and
     *  includes exempt supplies and exports, so a second registration's
     *  supplies count toward it. `governing_turnover_paise` is `null` when
     *  nobody has recorded the year that governs — never 0, which is a client
     *  who genuinely turned over nothing. */
    turnover: (clientId: string) =>
      request<ApiResp<ClientGstTurnover>>(
        `/api/client-gst-registrations/turnover?client_id=${encodeURIComponent(clientId)}`),
    recordTurnover: (body: {
      client_id: string;
      financial_year: string;
      aggregate_turnover_paise: number;
      source_note?: string | null;
    }) => request<ApiResp<ClientGstTurnoverYear>>(
      "/api/client-gst-registrations/turnover",
      { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/client-gst-registrations/turnover">) }),
  },

  /** The customs assessment on an import of goods (PUR-18).
   *
   *  A Bill of Entry is NOT the supplier's invoice under another name: the
   *  duty is assessed and collected by CUSTOMS (IGST Act s.5(1) proviso with
   *  Customs Tariff Act s.3(7)), so it touches no accounts payable. Which part
   *  of it is input tax and which is cost is the server's answer. */
  billsOfEntry: {
    authorities: () =>
      request<ApiResp<BillOfEntryAuthorities>>("/api/bills-of-entry/authorities"),
    list: (params: { client_id: string; date_from?: string; date_to?: string }) =>
      request<ApiResp<BillOfEntry[]>>(
        `/api/bills-of-entry?${new URLSearchParams(params as Record<string, string>)}`),
    create: (body: BillOfEntryWrite) =>
      request<ApiResp<BillOfEntry>>("/api/bills-of-entry",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/bills-of-entry">) }),
    update: (id: string, clientId: string, body: Body<"PATCH /api/bills-of-entry/{be_id}">) =>
      request<ApiResp<BillOfEntry>>(
        `/api/bills-of-entry/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/bills-of-entry/{be_id}">) }),
    post: (id: string, clientId: string) =>
      request<ApiResp<BillOfEntry>>(
        `/api/bills-of-entry/${id}/post?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST" }),
    supplierBills: (clientId: string, q?: string) =>
      request<ApiResp<{ bills: SupplierBillOffered[]; more: boolean }>>(
        `/api/bills-of-entry/supplier-bills?${new URLSearchParams({ client_id: clientId, ...(q ? { q } : {}) })}`),
    /** The day a deferred duty was paid. Posts it, and the document's tax is credit from that day. */
    payDuty: (id: string, clientId: string, body: { paid_on: string; paid_from_account_id: string; interest_paise: number; interest_account_id: string | null; reference: string | null }) =>
      request<ApiResp<BillOfEntry>>(
        `/api/bills-of-entry/${id}/duty-payment?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/bills-of-entry/{be_id}/duty-payment">) }),
    claimRefund: (id: string, clientId: string, body: Body<"POST /api/bills-of-entry/{be_id}/refunds">) =>
      request<ApiResp<{ id: string }>>(
        `/api/bills-of-entry/${id}/refunds?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/bills-of-entry/{be_id}/refunds">) }),
    decideRefund: (id: string, refundId: string, clientId: string, body: {
      decided_on: string; received_on: string | null; received_paise: number; to_the_fund_paise: number; interest_paise: number;
      received_in_account_id: string | null; credit_account_id: string | null; interest_account_id: string | null }) =>
      request<ApiResp<{ id: string }>>(
        `/api/bills-of-entry/${id}/refunds/${refundId}/outcome?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/bills-of-entry/{be_id}/refunds/{refund_id}/outcome">) }),
    withdrawRefund: (id: string, refundId: string, clientId: string) =>
      request<ApiResp<{ id: string }>>(
        `/api/bills-of-entry/${id}/refunds/${refundId}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
    remove: (id: string, clientId: string) =>
      request<ApiResp<{ id: string; deleted: boolean }>>(
        `/api/bills-of-entry/${id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" }),
  },

  /** The two documents a reverse-charge purchase owes (PUR-19).
   *
   *  CGST Act s.31(3)(f) makes the RECIPIENT issue a self-invoice for a
   *  reverse-charge supply from an UNREGISTERED supplier; s.31(3)(g) makes them
   *  issue a payment voucher at the time of payment on EVERY s.9(3)/(4)
   *  liability, registered or not. The browser does not know that difference
   *  and must not learn it — `domain/gst/rcm_documents.py` decides, and the
   *  preview carries the answer with its reasons. */
  /** An advance's receipt voucher and refund voucher: CGST Act s.31(3)(d) and (e) (POST-A-770). */
  itcReversals: {
    preview: (params: ReversalEntryAsk) =>
      request<ApiResp<ReversalEntryPreview>>(`/api/gst-workspace/itc/reversal-entry?${new URLSearchParams(
        Object.entries(params).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [k, String(v)]))}`),
    post: (body: ReversalEntryIn, saveKey?: string) =>
      request<ApiResp<ReversalEntryPosted>>("/api/gst-workspace/itc/reversal-entry", {
        method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/itc/reversal-entry">), ...(saveKey ? { headers: { "Idempotency-Key": saveKey } } : {}) }),
    /** What the CA found on the portal of a supplier's GSTR-3B: true filed, false not filed, null clears it. */
    recordSupplierFiling: (body: { client_id: string; supplier_gstin: string; periods: string[]; filed: boolean | null }) =>
      request<ApiResp<{ periods: string[]; checked_on: string | null }>>("/api/gst-workspace/itc/rule37a/supplier-filing", {
        method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/itc/rule37a/supplier-filing">) }),
    supplierReliability: (financialYear: string) =>
      request<ApiResp<SupplierReliability>>(`/api/gst-workspace/suppliers/reliability?financial_year=${encodeURIComponent(financialYear)}`),
  },

  advanceVouchers: {
    preview: (body: AdvanceVoucherAsk) => request<ApiResp<AdvanceVoucherPreview>>("/api/advance-vouchers/preview", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/advance-vouchers/preview">) }),
    issue: (body: AdvanceVoucherAsk) => request<ApiResp<AdvanceVoucherRow>>("/api/advance-vouchers", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/advance-vouchers">) }),
    downloadPdf: (clientId: string, voucherId: string, documentNo: string) =>
      downloadFile(`/api/advance-vouchers/${voucherId}/pdf?client_id=${encodeURIComponent(clientId)}`, `${documentNo.replaceAll("/", "-")}.pdf`),
  },

  rcmDocuments: {
    /** The three answers to "is this supplier registered". Served rather than
     *  spelled here: `unrecorded` is a real third state, and a screen that
     *  knows only two turns a named gap into a silent guess. */
    registrationStates: () =>
      request<ApiResp<string[]>>("/api/rcm-documents/registration-states"),
    /** The reverse-charge bills with no self-invoice yet, and the days left of CGST Rule 47A's thirty (POST-B-109). */
    selfInvoicesToIssue: (clientId: string) =>
      request<ApiResp<SelfInvoicesToIssue>>(`/api/rcm-documents/self-invoices-to-issue?client_id=${encodeURIComponent(clientId)}`),
    list: (params: { client_id: string; kind?: string }) =>
      request<ApiResp<RcmDocumentRow[]>>(
        `/api/rcm-documents?${new URLSearchParams(params as Record<string, string>)}`),
    previewSelfInvoice: (params: { client_id: string; purchase_bill_id: string }) =>
      request<ApiResp<RcmDocumentPreview>>(
        `/api/rcm-documents/preview/self-invoice?${new URLSearchParams(params)}`),
    previewPaymentVoucher: (params: { client_id: string; purchase_payment_id: string }) =>
      request<ApiResp<RcmDocumentPreview>>(
        `/api/rcm-documents/preview/payment-voucher?${new URLSearchParams(params)}`),
    issue: (body: {
      client_id: string;
      kind: "self_invoice" | "payment_voucher";
      purchase_bill_id?: string;
      purchase_payment_id?: string;
      document_no?: string;
      document_date?: string;
      notes?: string;
    }) => request<ApiResp<RcmDocumentRow>>("/api/rcm-documents",
      { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/rcm-documents">) }),
  },

  reports: {
    transactions: (clientId?: string, dateFrom?: string, dateTo?: string) => {
      const q = new URLSearchParams();
      if (clientId) q.set("client_id", clientId);
      if (dateFrom) q.set("date_from", dateFrom);
      if (dateTo) q.set("date_to", dateTo);
      const qs = q.toString();
      return request<ApiResp<{ transactions: ReportTransaction[] }>>(
        `/api/reports/transactions${qs ? `?${qs}` : ""}`);
    },
    partyTotals: (clientId?: string, dateFrom?: string, dateTo?: string) => {
      const q = new URLSearchParams();
      if (clientId) q.set("client_id", clientId);
      if (dateFrom) q.set("date_from", dateFrom);
      if (dateTo) q.set("date_to", dateTo);
      const qs = q.toString();
      return request<ApiResp<ReportPartyTotals>>(`/api/reports/party-totals${qs ? `?${qs}` : ""}`);
    },
    gstSummary: (clientId: string, month: string) =>
      request<ApiResp<ReportGSTSummary>>(
        `/api/reports/gst-summary?client_id=${encodeURIComponent(clientId)}` +
        `&month=${encodeURIComponent(month)}`),
  },
  /**
   * Moving a GST return's status. This is a BACKEND route and has to stay one.
   *
   * The screens used to write `status: "submitted"` straight into
   * gstr1_returns / gstr3b_returns over PostgREST. Two things were lost by
   * going round the API:
   *
   *   * `record_filing` never ran, so `public.filings` stayed empty — and that
   *     table is the ONLY thing journal_period_lock_reason (migrations 266 and
   *     267) reads to decide whether a filed return freezes the period behind
   *     it. A filed GSTR-3B locked nothing; entries inside a filed period
   *     stayed editable (CGST Act §37(3)/§39(9)).
   *   * `rbac()` never runs on a PostgREST call, so any role that could reach
   *     the screen could mark a return filed. The backend requires
   *     Manager-or-above plus an explicit `ca_approved` for submitted.
   *
   * The CA still files on gst.gov.in and records the ARN here afterwards; this
   * writes down what happened, it does not transmit anything.
   * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
   */
  gstWorkspace: {
    /** POST-B-092 — the IMS worksheet for a reconciled month: a suggestion per supplier document, read from the reconciliation. */
    imsWorksheet: (clientId: string, period: string, gstin: string | null) =>
      request<ApiResp<ImsWorksheet>>(
        `/api/gst-workspace/gstr2b/ims-worksheet?${new URLSearchParams({ client_id: clientId, period, ...(gstin ? { gstin } : {}) })}`),
    downloadImsWorksheet: (clientId: string, period: string, gstin: string | null) =>
      downloadFile(
        `/api/gst-workspace/gstr2b/ims-worksheet.csv?${new URLSearchParams({ client_id: clientId, period, ...(gstin ? { gstin } : {}) })}`,
        `ims-worksheet-${period}.csv`),
    /** The entries of a GSTR-1A as a list to type from (POST-B-097). It is not a file the portal takes. */
    downloadGstr1a: (clientId: string, period: string, gstin: string | null) =>
      downloadFile(
        `/api/gst-workspace/gstr1a.csv?${new URLSearchParams({ client_id: clientId, period, ...(gstin ? { gstin } : {}) })}`,
        `gstr-1a-${period}.csv`),

    /** Every GSTR-1 / GSTR-3B row for a client — the read that turns a
     *  (client, period) into the return id the status route addresses. */
    listReturns: (clientId: string, returnType?: "gstr1" | "gstr9") => {
      const q = new URLSearchParams({ client_id: clientId, limit: "500" });
      if (returnType) q.set("return_type", returnType);
      return request<ApiResp<{
        gstr1: Array<Record<string, unknown>>;
        gstr3b: Array<Record<string, unknown>>;
      }>>(`/api/gst-workspace/returns?${q.toString()}`);
    },
    setGstr1Status: (returnId: string, body: GSTStatusUpdate) =>
      request<ApiResp<Record<string, unknown>>>(
        `/api/gst-workspace/gstr1/${encodeURIComponent(returnId)}/status`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/gst-workspace/gstr1/{return_id}/status">) }),
    setGstr3bStatus: (returnId: string, body: GSTStatusUpdate) =>
      request<ApiResp<Record<string, unknown>>>(
        `/api/gst-workspace/gstr3b/${encodeURIComponent(returnId)}/status`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/gst-workspace/gstr3b/{return_id}/status">) }),

    // ── §37: a filed GSTR-1 can never be revised (GST-13) ─────────────────
    //
    // Three finished capabilities that no screen reached. The corrections a
    // filed period needs are declared in a LATER return's amendment tables —
    // 9A for invoices, 9C for notes, 10 for B2C-others — and until now a CA
    // could neither see the drift nor produce the return that carries it.

    /** What the books say NOW against what the filed GSTR-1 actually said.
     *  Reports drift; drafts no amendment and alters no return. */
    gstr1Exceptions: (clientId: string, period: string, gstin?: string) =>
      request<ApiResp<GSTR1ExceptionReport>>(
        `/api/gst-workspace/gstr1/exceptions?client_id=${encodeURIComponent(clientId)}`
        + `&period=${encodeURIComponent(period)}`
        // Which registration (GST-04). Omitted means the primary; the server
        // refuses a GSTIN the client does not hold rather than answering as
        // the primary.
        + (gstin ? `&gstin=${encodeURIComponent(gstin)}` : "")),

    /** What THIS period's GSTR-1 must carry from earlier filed periods, for one registration (POST-B-091: each files its own;
     *  omitted means the main one). */
    gstr1Amendments: (clientId: string, period: string, gstin?: string) =>
      request<ApiResp<GSTR1AmendmentsReport>>(
        `/api/gst-workspace/gstr1/amendments?client_id=${encodeURIComponent(clientId)}`
        + `&period=${encodeURIComponent(period)}`
        + (gstin ? `&gstin=${encodeURIComponent(gstin)}` : "")),

    // ── The reclaimable half of Table 4 (GST-13) ──────────────────────────
    //
    // Table 4(B)(2) reversals and their 4(D)(1) reclaims. The register does
    // NOT post anything: giving credit back is a real movement and it goes
    // through the one posting kernel like every other entry. What was missing
    // was never a way to POST the reversal — it was a way to say WHAT IT WAS,
    // because a journal crediting GST Input could be a Rule 37 reversal, a
    // cancelled bill or a plain correction, and the return has to tell them
    // apart.

    itcRegister: (clientId: string, period: string) =>
      request<ApiResp<ITCRegisterPeriod>>(
        `/api/gst-workspace/itc/register?client_id=${encodeURIComponent(clientId)}`
        + `&period=${encodeURIComponent(period)}`),

    /** Classify an ALREADY-POSTED journal as a Table 4(B)(2) reversal.
     *  Refused if it claims more than that journal actually moved — a return
     *  figure the ledger cannot support is the failure this prevents. */
    itcRegisterReversal: (body: ITCReversalInput) =>
      request<ApiResp<Record<string, unknown>>>(
        "/api/gst-workspace/itc/register/reversal",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/itc/register/reversal">) }),

    /** Classify an already-posted journal as a Table 4(D)(1) reclaim.
     *  Refused if it would reclaim more than the reversal it names still has
     *  outstanding — credit can only come back once. */
    itcRegisterReclaim: (body: ITCReclaimInput) =>
      request<ApiResp<Record<string, unknown>>>(
        "/api/gst-workspace/itc/register/reclaim",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/itc/register/reclaim">) }),

    /** gst-15 — the credit not yet claimed, with the date CGST §16(4) takes it
     *  away. Read-only; claims, posts and files nothing. */
    itcTimeBar: (clientId: string) =>
      request<ApiResp<ItcTimeBar>>(
        `/api/gst-workspace/itc/time-bar?client_id=${encodeURIComponent(clientId)}`),

    /** gst-10 — reconcile GSTR-2B files for many clients, each routed to its
     *  client by the GSTIN inside it. NO client and NO period is sent: the file
     *  says whose it is and which month. At most five files a request — the
     *  caller sends them in turn, because this module aborts a request at 45
     *  seconds and never retries it. */
    reconcileGstr2bFiles: (files: { name: string; raw_data: Record<string, unknown> }[],
                           dropId?: string | null) =>
      request<ApiResp<Gstr2bBulkAnswer>>(
        "/api/gst-workspace/gstr2b/bulk",
        { method: "POST", body: JSON.stringify((dropId ? { files, drop_id: dropId } : { files }) satisfies Body<"POST /api/gst-workspace/gstr2b/bulk">) }),

    /** POST-A-057 — what the caller's latest bulk drops did to each file, read
     *  back from the server after the screen that sent them was closed. */
    gstr2bBulkDrops: () =>
      request<ApiResp<Gstr2bBulkDrops>>("/api/gst-workspace/gstr2b/bulk/drops"),

    /** gst-13 — a DRAFT purchase bill from a GSTR-2B document the books have no
     *  bill for. Never receives, never posts, never claims credit; the server
     *  refuses what it cannot draft and says why in a sentence. */
    createDraftBillFrom2b: (body: Gstr2bDraftBillRequest) =>
      request<ApiResp<Gstr2bDraftBill>>(
        "/api/purchase-bills/from-2b",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/purchase-bills/from-2b">) }),

    /** Advances received against no invoice — GSTR-1 Table 11.
     *  NAMES them and computes no tax; see `why` on the response. */
    gstr1Advances: (clientId: string, period: string) =>
      request<ApiResp<GSTR1Advances>>(
        `/api/gst-workspace/gstr1/advances?client_id=${encodeURIComponent(clientId)}`
        + `&period=${encodeURIComponent(period)}`),
  },

  gstReturns: {
    /** GSTR-1 from the books WITH the amendment tables this period carries.
     *
     *  The route's own docstring records why it exists: the amendment service
     *  had worked out which corrections were outstanding since it was built,
     *  and merge_into_payload had been able to fold them into a payload for
     *  just as long — and NOTHING CONNECTED THE TWO. The route was added to
     *  connect them and still had no caller, so a CA could see an amendment
     *  was due and had no way to file it.
     */
    gstr1WithAmendments: (body: {
      client_id: string; period: string; aggregate_turnover_paise?: number; gstin?: string;
    }) =>
      request<ApiResp<Data<"POST /api/gst/gstr1/with-amendments">>>(
        "/api/gst/gstr1/with-amendments",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst/gstr1/with-amendments">) }),
  },
  security: {
    /** REQUIRE_MFA, the roles it covers, and whether it covers the caller —
     *  mounted OUTSIDE the MFA guard, because the person who needs the
     *  answer is by construction at aal1. Read by AuthContext only. */
    mfaPolicy: () =>
      request<ApiResp<unknown>>("/api/security/mfa-policy"),
    // The deployment's posture answer has had no screen since 7-12-2026 (POST-A-642): a CA cannot act on the deployment's switches. The
    // server keeps the answer for the operator's own checks.
  },
  /** The sign-up link, kept and mailed by the SERVER (POST-A-485, 497). Public: the person has no account yet, so none of these carries a session. */
  signup: {
    /** Ask for a link that starts a new practice. The server mails it to `email`; it throws the server's own sentence when it refuses
     *  (a wait, a blank name, a mail that did not go). It answers the same whether or not the address has an account. */
    requestLink: (body: { email: string; firm_name: string; full_name: string }) =>
      request<ApiResp<{ sent: boolean; valid_until: string; wait_seconds: number }>>(
        "/api/signup/link", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/signup/link">) }),
    /** What a link is for, signing nobody in: the address, the firm name and the person's name it was asked for with, and when it ends.
     *  A POST that only ASKS (see the named list in scripts/a-post-that-only-asks-is-on-the-named-list.test.ts). */
    look: (token: string) =>
      request<ApiResp<{ email: string; firm_name: string; full_name: string; valid_until: string }>>(
        "/api/signup/link/look", { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/signup/link/look">), asked: "read" }),
    /** A sign-in for the link's own address, opened at the press, with the names the link was asked for. Redeemed with
     *  `supabase.auth.verifyOtp({ token_hash, type })`. Nothing is used up: pressing again signs in again. */
    session: (token: string) =>
      request<ApiResp<{ token_hash: string; verification_type: string; email: string; firm_name: string; full_name: string }>>(
        "/api/signup/link/session", { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/signup/link/session">) }),
  },
  identity: {
    listUsers: () => request<ApiResp<{
      users: Array<{
        id: string; full_name: string; email: string; role: string;
        is_active?: boolean; created_at?: string; auth_user_id?: string; firm_id?: string;
        /** PRE-A-020: the server's word for the member (active, invited, invite_expired, inactive). */
        member_state?: string; invite_expires_at?: string | null;
      }>;
    }>>("/api/identity/users"),
    /** Invite a member. The SERVER mails the invitation, naming the practice and the Partner, and the answer says
     *  what the mail service did with it; it never carries the invitation's token (POST-A-445). */
    createUser: (full_name: string, email: string, role: string) =>
      request<ApiResp<InvitedMember>>(
        "/api/identity/users", { method: "POST", body: JSON.stringify({ full_name, email, role } satisfies Body<"POST /api/identity/users">) }),
    /** Send a member's invitation again: a fresh link replaces the old one, which stops working (POST-A-445). */
    resendInvite: (userId: string) =>
      request<ApiResp<InvitedMember>>(`/api/identity/users/${userId}/resend-invite`, { method: "POST" }),
    // F21 fix: the only way a users row's auth_user_id can be set. The token comes
    // from the invitation's own link, never from anything else in the URL.
    acceptInvite: (token: string) =>
      request<ApiResp<{ firm_id: string; role: string; full_name?: string; already_joined?: boolean }>>(
        "/api/identity/accept-invite", { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/identity/accept-invite">) }),
    /** A sign-in for the invitation's own address, opened from its link with no session (POST-A-445). Redeemed with
     *  `supabase.auth.verifyOtp({ token_hash, type })`; nothing is used up until acceptInvite. */
    inviteSession: (token: string) =>
      request<ApiResp<{ token_hash: string; verification_type: string; email: string }>>(
        "/api/identity/accept-invite/session", { method: "POST", body: JSON.stringify({ token } satisfies Body<"POST /api/identity/accept-invite/session">) }),
    /** Whose invitation this is (its address), opening NO sign-in: asked when the browser is signed in as somebody
     *  else, so merely looking creates nothing (POST-A-445). */
    inviteAddress: (token: string) =>
      request<ApiResp<{ email: string }>>(
        "/api/identity/accept-invite/session",
        { method: "POST", body: JSON.stringify({ token, open_sign_in: false } satisfies Body<"POST /api/identity/accept-invite/session">) }),
    changeRole: (userId: string, role: string) =>
      request(`/api/identity/users/${userId}/role`, { method: "PATCH", body: JSON.stringify({ role } satisfies Body<"PATCH /api/identity/users/{user_id}/role">) }),
    suspend: (userId: string) => request(`/api/identity/users/${userId}/suspend`, { method: "POST" }),
    reactivate: (userId: string) => request(`/api/identity/users/${userId}/reactivate`, { method: "POST" }),
    /** What removing a person would leave behind, asked before the question is (POST-A-924). */
    beforeRemoval: (userId: string) => request<ApiResp<BeforeRemoval>>(`/api/identity/users/${userId}/removal`),
    /** Takes a person off the firm's team (POST-A-705, POST-A-924): deleted when they never signed in, else marked removed with their name
     *  staying on what they did. The server refuses, in words, the caller themselves and the only Partner who can sign in. */
    removeFromTeam: (userId: string) =>
      request<ApiResp<{ id: string; removed: boolean; kept_on_records: boolean }>>(`/api/identity/users/${userId}`, { method: "DELETE" }),
    forceLogout: (userId: string) => request(`/api/identity/users/${userId}/force-logout`, { method: "POST" }),
    forceLogoutAll: () => request("/api/identity/force-logout-all", { method: "POST" }),
    /** The firm's latest login events as a WINDOW (`{events, has_more, limit, max_limit}`; read it through
     *  `readWindow(data, "events", limit)`). */
    loginHistory: (limit?: number) =>
      request(`/api/identity/login-history${limit ? `?limit=${limit}` : ""}`) as Promise<ApiResp<{ events: LoginEvent[]; has_more?: boolean; limit?: number; max_limit?: number }>>,
    recordLoginEvent: (event: "login" | "logout") =>
      request("/api/identity/login-event", { method: "POST", body: JSON.stringify({ event } satisfies Body<"POST /api/identity/login-event">) }),
    /** A tab somebody is using says it is still there (every few minutes, lib/auth/deviceSeen). Best-effort. */
    sessionSeen: () => request("/api/identity/session-seen", { method: "POST" }),
    /** The devices the CALLER's login is signed in on now (POST-A-486). Takes no id: the person is the verified token's. */
    myDevices: () => request<ApiResp<DeviceSummary>>("/api/identity/my-devices"),
    /** Who in the firm is signed in on which devices now (Partner or Manager). */
    firmDevices: () =>
      request<ApiResp<{ members: FirmDeviceMember[]; live_window_minutes: number }>>("/api/identity/devices"),
    /** End every other session of the caller's login, not this one. The browser then asks the sign-in service to end their
     *  refresh tokens too (`signOut({ scope: "others" })`): this call is what stops them at the API. */
    signOutOtherSessions: () =>
      request<ApiResp<{ ended: number }>>("/api/identity/sign-out-other-sessions", { method: "POST" }),
    // The caller's own display name. Deliberately takes no user id — the row is
    // addressed server-side from the verified token, so this can only ever edit
    // the caller's own profile.
    updateMyProfile: (full_name: string) =>
      request<ApiResp<{ id: string; full_name: string }>>(
        "/api/identity/me", { method: "PATCH", body: JSON.stringify({ full_name } satisfies Body<"PATCH /api/identity/me">) }),
    // The caller's own resource→actions map, served straight from the backend's
    // PERMISSIONS matrix. Consumed by AuthContext so the UI has one source of
    // truth for action gating instead of role lists copied beside each button.
    myPermissions: () =>
      request<ApiResp<{ role: string | null; permissions: Record<string, string[]>; read_only_clients?: string[] }>>(
        "/api/identity/permissions"),
    /** What EVERY role can reach — the Team screen's access matrix.
     *
     *  myPermissions above answers for the caller, which is what a screen
     *  needs to decide whether to render a control. This answers for all five
     *  roles, which is what a Partner needs to see what each member's role
     *  actually grants.
     *
     *  `app/team/page.tsx` carried its own copy of this and it had drifted
     *  badly in the direction that matters: it told a Partner an Executive
     *  could reach only Clients and Tasks, when the backend grants them
     *  Accounting, GST, Income Tax, MCA, Reports and TDS as well. */
    roleMatrix: () =>
      request<ApiResp<{ roles: string[]; matrix: Record<string, Record<string, string[]>> }>>(
        "/api/identity/role-matrix"),

    /** Every (resource, action) pair that exists, with the two flags a grid needs.
     *
     *  Served rather than spelled here for the reason roleMatrix is: the last
     *  hardcoded copy of a backend vocabulary in this app drifted in BOTH
     *  directions at once and nine of fifty mapped accounts were silently
     *  discarded as a result.
     *
     *  `notice` is the server's own sentence about what a block here reaches
     *  and what it does not (POST-A-005). Optional on purpose: a frontend that
     *  is live before the backend that serves it, or one talking to an older
     *  backend, gets no field, and an absent field is "not told" — the drawer
     *  then says nothing rather than something it made up. */
    permissionVocabulary: () =>
      request<ApiResp<{ permissions: Array<{
        resource: string; action: string;
        privilege_changing: boolean; unrevokable_for_partner: boolean; partners_alone?: boolean;
      }>; notice?: string }>>("/api/identity/permission-vocabulary"),

    /** One member's access: the role template, the stored overrides, the effective answer.
     *
     *  All three, because showing only the last makes an inherited permission
     *  and a deliberately granted one look identical — so a Partner could not
     *  tell which of their firm's access was a decision. */
    memberPermissions: (userId: string) =>
      request<ApiResp<MemberAccessGrid>>(`/api/identity/users/${userId}/permissions`),

    /** Change one member's access. Partner-only, audited, validated before any write.
     *
     *  `changes` is {"resource:action": true | false | null}. **null DELETES the
     *  override**, which is not the same as false: absence means "whatever the
     *  role says" and false means "refused however senior". A caller that could
     *  only send the second could never hand a permission back to the role. */
    setMemberPermissions: (userId: string, changes: Record<string, boolean | null>) =>
      request<ApiResp<MemberAccessGrid>>(`/api/identity/users/${userId}/permissions`,
        { method: "PUT", body: JSON.stringify({ changes } satisfies Body<"PUT /api/identity/users/{user_id}/permissions">) }),
  },
  /** The Annual Information Statement — IT Act §285BB.
   *
   *  Everything here is server-side on purpose. The screen used to parse the
   *  portal's JSON in the browser and hold the whole reconciliation in React
   *  state, so it was gone on refresh; migration 352 and
   *  services/ais_service.py keep it. The browser sends the file's TEXT and
   *  renders what comes back — there is no second parser.
   */
  ais: {
    meta: () => request<ApiResp<{ transaction_types: string[]; statuses: string[] }>>(
      "/api/ais/meta"),
    // assessment_year, not financial year: AIS is published per AY.
    statement: (clientId: string, assessmentYear: string, uploadId?: string) =>
      request<ApiResp<AISStatement>>(
        `/api/ais/statement?client_id=${encodeURIComponent(clientId)}` +
        `&assessment_year=${encodeURIComponent(assessmentYear)}` +
        (uploadId ? `&upload_id=${encodeURIComponent(uploadId)}` : "")),
    /** The AIS review as a server-made PDF or spreadsheet (POST-B-171). */
    statementExport: (clientId: string, assessmentYear: string, format: "pdf" | "xlsx", uploadId?: string) =>
      downloadFile(
        `/api/ais/statement/export?client_id=${encodeURIComponent(clientId)}&assessment_year=${encodeURIComponent(assessmentYear)}` +
        `&format=${format}` + (uploadId ? `&upload_id=${encodeURIComponent(uploadId)}` : ""),
        `ais-review-ay-${assessmentYear}.${format}`),
    upload: (body: { client_id: string; assessment_year: string; raw: string;
                     file_name?: string }) =>
      request<ApiResp<AISStatement>>(
        "/api/ais/uploads", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/ais/uploads">) }),
    // books_amount_paise NULL is "nobody has looked" and is NOT 0. The server
    // derives matched/amount_mismatch from the two figures and refuses a
    // status that contradicts them.
    saveWorking: (recordId: string, body: {
      client_id: string; books_amount_paise: number | null;
      status?: string | null; note?: string | null;
    }) => request<ApiResp<AISWorking>>(
      `/api/ais/records/${recordId}/working`,
      { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/ais/records/{record_id}/working">) }),
    addRecord: (body: {
      client_id: string; upload_id: string; transaction_type: string;
      payer: string; amount_paise: number; tds_deducted_paise?: number;
      information_label?: string | null;
    }) => request<ApiResp<AISLine>>(
      "/api/ais/records", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/ais/records">) }),
    deleteRecord: (recordId: string) =>
      request<ApiResp<{ deleted: string }>>(
        `/api/ais/records/${recordId}`, { method: "DELETE" }),
  },
};

/** One line of the statement, with the CA's working against it. */
export type AISLine = {
  id: string;
  information_source: string | null;
  information_label: string | null;
  transaction_type: string;
  payer: string | null;
  amount_paise: number;
  tds_deducted_paise: number;
  source: "json" | "manual";
  /** NULL means nobody has looked. It is not nil. */
  books_amount_paise: number | null;
  status: "not_reviewed" | "matched" | "amount_mismatch" | "not_in_books" | "explained";
  note: string | null;
  reviewed_at: string | null;
};

export type AISWorking = {
  record_id: string;
  books_amount_paise: number | null;
  status: string;
  note: string | null;
  reviewed_at: string | null;
};

export type AISUpload = {
  id: string;
  assessment_year: string;
  pan: string | null;
  taxpayer_name: string | null;
  file_name: string | null;
  record_count: number;
  total_amount_paise: number;
  total_tds_paise: number;
  /** Sentences about what the parser could not read. A file that parsed with
   *  problems is not a file that parsed. */
  problems: string[];
  created_at: string | null;
};

/** NOTE THE ABSENCE. There is no tax figure on this type and there is not
 *  meant to be: the screen this replaced showed "Est. Tax Impact (30%)" in
 *  rupees, and nothing here knows the client's regime, entity type or slab.
 *  `tax_impact_refused` is the sentence the screen prints instead. */
export type AISSummary = {
  line_count: number;
  total_amount_paise: number;
  total_tds_paise: number;
  by_status: Record<string, number>;
  not_reviewed_count: number;
  not_in_books_paise: number;
  shortfall_paise: number;
  open_paise: number;
  tax_impact_refused: string;
  by_type: Array<{ transaction_type: string; line_count: number;
                   amount_paise: number; tds_paise: number }>;
};

export type AISStatement = {
  upload: AISUpload | null;
  records: AISLine[];
  summary: AISSummary;
  uploads: AISUpload[];
};

/** One page of the log. NO total, deliberately: a COUNT over the whole log to
 *  render one page is the cost the server-side query exists to remove, and
 *  `has_more` is what a "Load more" control needs. */
/** One run's aggregate — the shape the statutory table renders.
 *  `pf_count` and `esi_count` are slips that CARRIED the contribution, never a
 *  re-derived ceiling test: ESI Rule 50 keeps a member in past the ceiling
 *  until the contribution period ends, and re-applying the rule afterwards
 *  read "no ESI-applicable employees" for people the firm had deducted from. */
export type PayrollRunSummary = {
  id: string;
  client_id: string;
  month: string;
  status: string;
  financial_year: string | null;
  slip_count: number;
  gross_paise: number;
  net_paise: number;
  tds_paise: number;
  pf_count: number;
  esi_count: number;
  pf_employee_paise: number;
  pf_employer_paise: number;
  esi_employee_paise: number;
  esi_employer_paise: number;
};

/** One employee's whole financial year, summed server-side. Mirrors
 *  lib/payroll/types.EmployeeYearTotals — declared here because this module is
 *  where the wire shapes live. */
export type EmployeeYearTotalsRow = {
  employee_id: string;
  employee: { name: string; pan: string; designation: string } | null;
  months: number;
  gross_paise: number;
  net_paise: number;
  tds_paise: number;
  pt_paise: number;
  pf_employee_paise: number;
  esi_employee_paise: number;
};

/** One unfiled GST return at or near the three-year bar (POST-B-095). Every word and date is the server's. */
export interface GstFilingBarRow {
  obligation_id: string | null;
  client_id: string | null;
  client_name: string | null;
  obligation_type: string;
  return_name: string;
  period_label: string | null;
  period_start: string | null;
  due_date: string;
  last_day: string;
  last_day_if_extended: string | null;
  state: "past" | "within_reach";
  days_left: number;
  provision: string;
  sentence: string;
}
export interface GstFilingBar {
  rows: GstFilingBarRow[];
  within_days: number;
  source: string;
  extension_note: string | null;
}

/** The data-protection registers (POST-B-009, migration 800). */
export type DataPrincipalRequestKind = "access" | "correction" | "erasure" | "grievance" | "consent_withdrawn" | "nomination";
export interface DataPrincipalRequestIn {
  kind: DataPrincipalRequestKind;
  client_id?: string | null;
  requester_name: string;
  requester_contact?: string | null;
  about: string;
  received_on: string;
  respond_by?: string | null;
}
export interface PersonPicked { kind: string; id: string }

/** The records that may be a person who asked about their data; every word of it is the server's (POST-A-954). */
export interface PeopleFound {
  people: { kind: string; kind_label: string; id: string; name: string; client_id: string | null; client_name: string | null; matched_on: string[]; shows: string }[];
  more_of: string[];
  not_looked_at: string[];
  not_searched: string;
  narrowed: string | null;
}

/** What is held about them, and who it may have been shared with: `ticked` where a record shows it. */
export interface PersonAnswer {
  records: {
    kind: string; id: string; title: string; client_name: string | null; held: { label: string; value: string }[]; also: string[]; doing: string;
  }[];
  shared: { key: string; who: string; what: string; evidence: string | null; ticked: boolean }[];
  contact: string | null;
  gaps: string[];
  not_looked_at: string[];
  not_searched: string;
}

export interface DataPrincipalRequest extends DataPrincipalRequestIn {
  id: string;
  status: "open" | "answered" | "refused" | "withdrawn";
  outcome: string | null;
  closed_on: string | null;
  /** The door the request came through (migration 849): recorded by the firm, or made on a portal. */
  raised_through?: "firm" | "client_portal" | "employee_portal";
  /** On a newly recorded grievance only: where its answer-by day came from, when the firm gave none. */
  respond_by_note?: string | null;
  created_at: string;
  updated_at: string;
}
/** What a firm publishes about a person's data rights (DPDP Rules 2025, rules 9 and 14; migration 849). Every word is the firm's. */
export interface DataRightsNoticeIn {
  request_means: string;
  identifying_particulars?: string | null;
  questions_contact: string;
  grievance_days: number;
}
export interface DataRightsNotice extends DataRightsNoticeIn {
  firm_id: string;
  updated_at: string | null;
}
export interface DataRightsNoticeView {
  notice: DataRightsNotice | null;
  in_force_from: string;
  in_force: boolean;
  max_grievance_days: number;
  in_force_note: string;
  periods_note: string;
  employee_portal_note: string;
  rule_9_note: string;
}
/** What a portal shows a person about their data rights: the firm's own words, or that it has published nothing. */
export interface PortalDataRights {
  published: boolean;
  in_force: boolean;
  in_force_from: string;
  request_means?: string | null;
  identifying_particulars?: string | null;
  questions_contact?: string | null;
  grievance_days?: number | null;
  sentence: string;
  /** Who receives a request sent from this portal, where the portal itself does not make it plain (the employee's). */
  goes_to?: string | null;
}
export interface PortalDataRequestBody {
  kind: DataPrincipalRequestKind;
  about: string;
}
export interface PortalDataRequestSent {
  id: string;
  kind: DataPrincipalRequestKind;
  received_on: string;
  respond_by: string | null;
  status: "open";
}
export interface PersonalDataBreachIn {
  client_id?: string | null;
  discovered_at: string;
  what_happened: string;
  data_affected?: string | null;
  people_affected?: number | null;
  notes?: string | null;
}
export interface PersonalDataBreach extends PersonalDataBreachIn {
  id: string;
  board_intimated_at: string | null;
  people_intimated_at: string | null;
  certin_reported_at: string | null;
  status: "open" | "closed";
  closed_on: string | null;
  created_at: string;
  updated_at: string;
}
export interface DataProtectionPage<T> {
  rows: T[];
  total: number;
  returned: number;
  offset: number;
  limit: number;
}

/** One row of the personal-data access log (POST-B-008, migration 799). */
export interface PersonalDataRead {
  id: string;
  client_id: string | null;
  read_by: string;
  reader_email: string | null;
  reader_role: string | null;
  kind: "payroll" | "bank" | "document" | "export";
  what: string;
  route: string;
  record_type: string | null;
  record_id: string | null;
  created_at: string;
}

export interface PersonalDataReadsPage {
  rows: PersonalDataRead[];
  total: number;
  returned: number;
  offset: number;
  limit: number;
}

export type AuditPage = {
  entries: AuditEntry[];
  next_cursor: string | null;
  has_more: boolean;
  limit: number;
  /** The UTC instants the IST dates were converted to, for display. */
  window: { from: string | null; to: string | null };
};

export type AuditEntry = {
  id: string;
  firm_id: string;
  actor_id?: string | null;
  actor_email?: string | null;
  entity_type: string;
  entity_id?: string | null;
  action: string;
  old_data?: Record<string, unknown> | null;
  new_data?: Record<string, unknown> | null;
  metadata?: Record<string, unknown> | null;
  created_at: string;
};

export type ReconciliationFinding = {
  id: string;
  run_id: string;
  check_name: string;
  severity: "critical" | "warning";
  summary: string;
  details: Record<string, unknown>;
  amount_paise: number | null;
  created_at: string;
  resolved_at?: string | null;
  resolved_by?: string | null;
  resolution_note?: string | null;
};

export type ReconciliationRun = {
  id: string;
  firm_id: string;
  client_id: string;
  trigger: "scheduled" | "manual";
  status: "running" | "completed" | "failed";
  started_at: string;
  completed_at?: string | null;
  checks_run: number;
  findings_count: number;
  triggered_by?: string | null;
  error?: string | null;
};

/**
 * One entry of the Verify Books check catalogue, served by
 * `GET /api/reconciliation/checks`.
 *
 * SERVED, NOT SPELLED HERE. The accounting tab used to keep its own
 * `CHECK_LABEL` map — six entries against the sixteen check names the engine
 * emits — so a CA reading a real finding on a bank reconciliation, an orphan
 * money journal or the fixed-asset register got the raw snake_case identifier.
 * The Schedule III caption lesson: the module that owns the checks is the only
 * place that can stay right about their names.
 */
/** One week of `GET /api/workload/capacity-risk`. */
/** One client's place in the firm's fee book. `share_bps` is BASIS POINTS —
 *  a proportion of money is money arithmetic, and these are read against an
 *  independence threshold, where a float hides which way it rounded. */
/** A document the firm has filed against this client. No `uploaded_by` (a
 *  staff user) and no storage path — the client-safe projection. */
export type PortalDocument = {
  id: string;
  file_name: string;
  description: string | null;
  file_size: number | null;
  mime_type: string | null;
  created_at: string | null;
};

/** What the firm has asked this client for. A file is sent against one through the server (POST-B-327), never straight into storage. */
export type PortalDocumentRequest = {
  id: string;
  title: string;
  description: string | null;
  is_urgent: boolean | null;
  status: string | null;
  fulfilled_at: string | null;
  created_at: string | null;
};

/** What the server takes from a client against a request (POST-B-327), served with the list so the screen keeps no copy. */
export type PortalUploadPolicy = {
  accepted: string[];
  max_bytes: number;
  files_per_request: number;
  scanned_for_viruses: boolean;
  sentence: string;
};

/** The server's answer to a file sent against a request. */
export type PortalUploadAnswer = {
  document: { id: string | null; file_name: string; file_size: number; created_at: string | null };
  request: { id: string; status: string; fulfilled_at: string | null };
  files_sent: number;
};

export type PortalMessage = {
  id: string;
  /** 'ca' or 'client'. Stamped by the server on a post and never sent — a
   *  caller-supplied value would let a client post as their accountant. */
  sender_type: string;
  sender_name: string | null;
  body: string;
  created_at: string | null;
};

export type ClientFeeShare = {
  client_id: string;
  client_name: string;
  revenue_paise: number;
  share_bps: number;
  rank: number;
  /** Null where the client's cost is not known (no time recorded, or time with no cost rate). */
  profit_paise: number | null;
  /** Null, never 0, where there was no fee: a margin on nil revenue is
   *  undefined, and 0 would rank an unbilled client below a loss-making one.
   *  Null too where the profit is. */
  margin_bps: number | null;
};

export type ConcentrationPayload = {
  period: string;
  shares: ClientFeeShare[];
  total_revenue_paise: number;
  clients_billed: number;
  largest_share_bps: number;
  top_3_share_bps: number;
  top_5_share_bps: number;
  median_revenue_paise: number | null;
  median_margin_bps: number | null;
  /** The ICAI fee-dependence threat, NAMED with no threshold stated — the
   *  proportion could not be read from icai.org in this environment, and a
   *  figure from memory on an independence question would give a firm a clean
   *  bill of health nobody issued. */
  icai_fee_dependence: string;
  not_measured: string[];
  revenue_sources: RevenueSources;
};

/** One figure or ratio across the firm's clients for one financial year.
 *
 *  ⚠️ `median`, `lowest` and `highest` are null when NOBODY answered, and a
 *  client that answered nothing for this key is in `not_measured` rather than
 *  counted as nil. The backend excludes it; see `domain/practice/
 *  client_metrics` for why an absent figure read as zero moves every median it
 *  is in. Do not fill these in with 0. */
export type BenchmarkDistribution = {
  key: string;
  /** How many clients actually answered this key — NOT the client count. */
  n: number;
  median: number | null;
  lowest: number | null;
  highest: number | null;
  not_measured: string[];
};

/** Where one client sits. `rank` 1 is the LOWEST, which on an effective tax
 *  rate is not obviously the best — the module ranks and never judges. */
export type BenchmarkPosition = {
  key: string;
  value: number | null;
  rank: number | null;
  of: number;
};

export type BenchmarkPayload = {
  financial_year: string;
  clients: number;
  figures: BenchmarkDistribution[];
  ratios: BenchmarkDistribution[];
  subject_client_id: string | null;
  subject_positions: BenchmarkPosition[];
  /** Served, never held here — the Schedule III caption lesson. */
  figure_meaning: Record<string, string>;
  money_figures: string[];
  notes: string[];
};

/** One party, or one kind of entry that names no party. Never both — the
 *  server sets exactly one of `party_id` and `unattributed_source`. */
export type PartyBreakdownRow = {
  party_id: string | null;
  party_name: string;
  party_kind: "customer" | "vendor" | null;
  unattributed_source: string | null;
  /** Why this kind of entry names no party. Five different sentences, because
   *  what the CA does next differs — a manual journal and an opening balance
   *  are not the same problem. */
  unattributed_reason: string | null;
  debit_paise: number;
  credit_paise: number;
  balance_paise: number;
};

export type PartyBreakdownPayload = {
  as_of: string;
  account_id: string;
  rows: PartyBreakdownRow[];
  attributed_paise: number;
  /** ⚠️ PART OF THE ANSWER, not a gap in it. Together with the attributed
   *  figure this equals the account's own balance, so it IS the difference
   *  between this control account and the per-party statements. */
  unattributed_paise: number;
  total_paise: number;
  notes: string[];
};

export type CostCentre = {
  id: string;
  client_id: string;
  code: string;
  name: string;
  description?: string | null;
  /** RETIRED, never deleted: posted lines point at it and migration 251 makes
   *  a posted line immutable. A retired centre stops being offered. */
  is_active: boolean;
};

export type CostCentreListPayload = {
  cost_centres: CostCentre[];
  a_dimension_not_a_ledger: string;
};

export type CostCentreAccount = {
  account_id: string;
  account_name: string;
  account_kind: string;
  /** Credit-positive for income, debit-positive for expense — each read the
   *  way its own side of the P&L is read, so both are positive when the
   *  business is doing the ordinary thing. */
  amount_paise: number;
};

export type CostCentreResult = {
  cost_centre_id: string | null;
  name: string;
  income_paise: number;
  expense_paise: number;
  /** Income less expenditure. NOT profit: it is before everything that is not
   *  divided by department, so the centres do not sum to the P&L. */
  result_paise: number;
  accounts: CostCentreAccount[];
};

export type CostCentreAllocationPayload = {
  financial_year: string;
  centres: CostCentreResult[];
  /** ⚠️ PART OF THE ANSWER, not a gap. Most lines carry no cost centre by
   *  design — a bank leg and a tax leg belong to no department — so this is
   *  expected to be large. Never merge it into a centre and never drop it. */
  unallocated: CostCentreResult | null;
  centres_with_no_activity: string[];
  notes: string[];
  /** The centres from the top down with shares, budgets and totals (lib/api/costCentres, POST-B-182). */
  tree?: import("./costCentres").CentreTree;
};

export type CapacityWeek = {
  week_start: string;
  items_due: number;
  tasks_due: number;
  compliance_due: number;
  /** Recorded effort only — `workflow_steps.estimated_hours`. Never imputed
   *  across the tasks below, which carry none. */
  estimated_hours: number;
  items_without_an_estimate: number;
  /** Against the practice's own median week. Null where too few weeks carried
   *  work for a median to mean anything. */
  vs_median_pct: number | null;
  is_peak: boolean;
};

export type CapacityRiskPayload = {
  weeks: CapacityWeek[];
  /** Already late. Not in any week — it is on top of all of them. */
  overdue_items: number;
  undated_items: number;
  obligations_folded_into_tasks: number;
  median_week_items: number | null;
  peak_weeks: string[];
  /** Headcount and the hours somebody recorded for them (null where nobody's are), BESIDE the load and never
   *  multiplied into it: `max_concurrent_tasks` is a limit on what may be open, not a weekly throughput. */
  people: number;
  configured_weekly_hours: number | null;
  /** How many of them have no weekly hours recorded. Absent from an older server. */
  people_without_hours?: number;
  peak_multiple: number;
  not_forecast: string[];
};

export type ReconciliationCheck = {
  check_name: string;
  label: string;
  looks_for: string;
  /** Three of the sixteen say "go and look" rather than asserting an
   *  invariant. A CA shown sixteen equal chips reads the judgement calls as
   *  defects and then discounts the invariants too. */
  is_heuristic: boolean;
};

export type ReconciliationCheckCatalogue = {
  checks: ReconciliationCheck[];
  /** What the scan cannot see, so a clean run is not read as clean books. */
  not_checked: string[];
};

export type ReconciliationRunResult = {
  run_id: string;
  status: "completed" | "failed";
  checks_run?: number;
  findings_count?: number;
  findings?: ReconciliationFinding[];
  error?: string;
};

/** A member as the server answers an invitation or a resend (POST-A-445): its state, the instant the invitation stops
 *  working, and what the mail service did with the email. `invite_mail.problem` is the sentence to show when it did
 *  not go. The invitation's token is never in it. */
export type InvitedMember = {
  id: string; full_name?: string; email?: string; role?: string;
  member_state?: string; invite_expires_at?: string | null;
  invite_mail: { sent: boolean; problem: string | null };
  /** True when the address was somebody's who had been removed from this team: they are back at once, with no invitation to accept (POST-A-924). */
  brought_back?: boolean;
};

/** GET /api/identity/users/{id}/removal (POST-A-924). `work` is worded by the server and holds only what there is any of. */
export type BeforeRemoval = {
  id: string; has_signed_in: boolean; refused: string | null; work: string[]; clients: number;
};

export type LoginEvent = {
  id: string; user_id?: string; email?: string; event: string;
  ip?: string | null; user_agent?: string; created_at?: string;
  /** True when the address recorded was the host's own network, not the person's (POST-A-676). */
  ip_not_known?: boolean;
  /** The browser in words ("Chrome on Windows"), made by the server from `user_agent`; null where none was recorded. */
  browser?: string | null;
};

/** One device a login is signed in on now (POST-A-486), as the server describes it. The sign-in service's session id is never sent. */
export type LiveDevice = {
  id: string;
  browser: string;
  address: string | null;
  /** True when the address recorded was the host's own network, not the person's (POST-A-676); the screen says it is not known. */
  address_not_known?: boolean;
  started_at: string | null;
  last_seen_at: string | null;
  /** True for the caller's own device on `my-devices`; null where the question does not apply (a Partner reading a member's). */
  is_current: boolean | null;
};

/** The devices of one login that are signed in now, with the server's sentence ("Signed in on 2 devices"). */
export type DeviceSummary = {
  devices: LiveDevice[];
  count: number;
  sentence: string;
  more_than_one: boolean;
  /** The server last heard from each listed session within this many minutes. */
  window_minutes: number;
  /** `my-devices` only: whether this sign-in names its session, which "sign out my other sessions" needs. */
  can_keep_this_session?: boolean;
  /** `my-devices` only: whether the caller's own session is on the list. False means the count leaves this device out. */
  this_device_listed?: boolean;
};

export type FirmDeviceMember = DeviceSummary & { user_id: string; name: string; is_you: boolean };

/** One staff member's access, as the server resolves it (migration 403).
 *
 *  THREE maps, and they answer three different questions. `role_defaults` is
 *  what the person's ROLE gives them — the template. `overrides` is what the
 *  firm decided about this person specifically, keyed "resource:action".
 *  `effective` is what rbac() will actually do, which is the first with the
 *  second applied. A screen that rendered only `effective` could not show
 *  which of the firm's access was a decision and which was inherited. */
export type MemberAccessGrid = {
  user_id: string;
  full_name?: string | null;
  email?: string | null;
  role: string | null;
  role_defaults: Record<string, string[]>;
  overrides: Record<string, boolean>;
  effective: Record<string, string[]>;
};

export type ApprovalRequest = {
  id: string;
  request_type: string;
  summary?: string;
  status: "pending" | "approved" | "rejected" | "cancelled";
  payload?: Record<string, unknown>;
  requested_by_email?: string;
  decided_by_email?: string;
  reason?: string;
  created_at?: string;
};

export type UnmatchedRemittance = Remittance & {
  candidates: RemittanceCandidate[];
};

/** A remittance tied to an entry that no longer records the payment. `ledger_link` is the server's reading of that entry, in its own
 *  words: the screen draws `label` and `note` and decides nothing. */
export type StaleRemittanceLink = Remittance & {
  ledger_link: {
    state: "reversed" | "deleted" | "draft" | "reversal" | "missing" | "unknown" | "not_debiting";
    label: string;
    note: string | null;
    /** The server's judgement that taking the link back is worth offering (false when the ledger could not be read). */
    can_take_back: boolean;
  };
};

/** ESIC's mapped-IP list against this month's contribution file. The two
 *  directions are DIFFERENT PROBLEMS: `missing_from_file` fails the whole
 *  upload, `not_mapped_at_esic` is a number to check or somebody to get mapped.
 *  `what_it_means` is composed on the server — render it. */
export type EsicMappedIpCheck = {
  mapped_count: number;
  file_count: number;
  missing_from_file: string[];
  not_mapped_at_esic: string[];
  matched: string[];
  would_be_rejected: boolean;
  what_it_means: string;
};

// ── The two documents a reverse-charge purchase owes (PUR-19) ───────────────
//
// Shapes only. Which document is due, what it says and what could not be
// stated are `domain/gst/rcm_documents.py`'s answers — in particular the one
// difference that matters, that s.31(3)(f) reaches only an UNREGISTERED
// supplier while s.31(3)(g) reaches every reverse-charge payment, is nowhere
// in this file and must not be.

export type RcmDocumentKind = {
  kind: "self_invoice" | "payment_voucher";
  section: string;
  rule: string;
  hangs_off: "purchase_bill" | "purchase_payment";
  only_when_supplier_unregistered: boolean;
};

export type RcmParty = {
  name: string;
  address: string;
  gstin: string | null;
  state_code: string | null;
};

export type RcmParticulars = {
  kind: string;
  section: string;
  rule: string;
  document_no: string;
  document_date: string;
  supplier: RcmParty;
  recipient: RcmParty;
  lines: {
    description: string;
    hsn_sac: string | null;
    quantity: string | null;
    unit: string | null;
    taxable_paise: number;
  }[];
  taxable_paise: number;
  amount_paid_paise: number;
  taxes: { head: string; amount_paise: number }[];
  total_tax_paise: number;
  place_of_supply: [string, string];
  tax_payable_on_reverse_charge: boolean;
  gaps: string[];
  caveats: string[];
};

export type RcmDocumentRow = {
  id: string;
  kind: string;
  document_no: string;
  document_date: string;
  purchase_bill_id: string | null;
  purchase_payment_id: string | null;
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  cess_paise: number;
  amount_paid_paise: number;
};

/** The four grounds a reversal can be prepared under (`domain/gst/itc_reversal_entry`, POST-B-101). */
export type ReversalGround = "rule_37" | "rule_37a" | "rule_42" | "rule_43";
export type ReversalHeads = { igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number };
/** What a reversal is about: the bill of a Rule 37 one, the supplier and year of a Rule 37A one, the working's own figure for 42 and 43. */
export interface ReversalEntryAsk extends Partial<ReversalHeads> {
  client_id: string; ground: ReversalGround; period: string;
  purchase_bill_id?: string; supplier_gstin?: string; financial_year?: string;
}
export interface ReversalEntryPreview extends ReversalHeads {
  ground: ReversalGround; ground_text: string; table: string; period: string; entry_date: string; narration: string; about: string;
  total_paise: number; credit_lines: { account_id: string; account_name: string; credit_paise: number }[];
  debit_accounts: { id: string; account_code: string | null; account_name: string | null; account_type: string | null }[];
  suggested_debit_account_id: string | null; already_reversed_paise: number; debit_hint: string; notes: string[];
}
export interface ReversalEntryIn extends ReversalEntryAsk {
  entry_date: string; debit_account_id: string; narration?: string; in_addition?: boolean;
}
export interface ReversalEntryPosted { journal: { id: string; reference_no: string }; register: { id: string }; table: string }

/** One supplier who puts credit at risk, across the clients the caller may see (`GET /api/gst-workspace/suppliers/reliability`). */
export interface SupplierAtRisk {
  supplier_gstin: string; supplier_name: string | null; client_count: number; documents_filed: number;
  unfiled_count: number; unfiled_paise: number; short_count: number; short_paise: number; furnished_later_count: number;
  unpaid_months: number; unpaid_paise: number; at_risk_paise: number;
  clients: { client_id: string; client_name: string; unfiled_count: number; unfiled_paise: number; short_count: number; short_paise: number;
    unpaid_months: number; unpaid_paise: number; at_risk_paise: number }[];
}
export interface SupplierReliability {
  financial_year: string; suppliers: SupplierAtRisk[]; supplier_count: number; shown: number; list_is_cut: boolean; at_risk_paise: number;
  no_gstin: { bill_count: number; credit_paise: number; client_count: number }; clients_in_scope: number; clients_reconciled: number;
  scoped: boolean; how_it_is_counted: string[];
}

export type AdvanceVoucherKind = "receipt_voucher" | "refund_voucher";
/** What the CA has typed about one voucher; everything left out is the server's to offer. */
export type AdvanceVoucherAsk = {
  client_id: string; receipt_id: string; kind: AdvanceVoucherKind;
  amount_paise?: number; description: string; reverse_charge: boolean; document_no?: string; document_date?: string;
};
type AdvanceVoucherParty = { name: string; address: string; gstin: string | null; state_code: string | null };
/** The document as the server wrote it: the same object the screen shows, the row stores and the PDF prints. */
export type AdvanceVoucherParticulars = {
  kind: AdvanceVoucherKind; title: string; section: string; rule: string; document_no: string; document_date: string;
  supplier: AdvanceVoucherParty; recipient: AdvanceVoucherParty; description: string;
  amount_paise: number; taxable_paise: number; rate_bps: number | null; taxes: { head: string; amount_paise: number }[]; total_tax_paise: number;
  place_of_supply: { code: string; name: string } | null; tax_payable_on_reverse_charge: boolean;
  receipt: { no: string; date: string }; receipt_voucher: { no: string; date: string } | null;
  gaps: string[]; caveats: string[];
};
export type AdvanceVoucherRow = { id: string; kind: AdvanceVoucherKind; document_no: string; document_date: string; amount_paise: number; particulars_json: AdvanceVoucherParticulars };
export type AdvanceVoucherPreview = {
  kind: AdvanceVoucherKind; title: string; section: string; rule: string; due: boolean;
  /** The Act asks for no such voucher. */
  reasons: string[];
  /** Something has to be recorded first. */
  gaps: string[];
  /** Why what is typed cannot be issued: a date or an amount. */
  problems: string[];
  existing: AdvanceVoucherRow | null; receipt_voucher: AdvanceVoucherRow | null; left_paise: number; particulars: AdvanceVoucherParticulars | null;
};

/** Where a self-invoice stands against CGST Rule 47A's thirty days. Every word is the server's (`domain/gst/self_invoice_clock.py`). */
export type SelfInvoiceClock = {
  received_on: string;
  basis: "receipt_note" | "bill_date";
  state: "in_time" | "last_day" | "late" | "no_limit";
  last_day: string | null;
  days: number;
  says: string;
  /** Said where the day it came in is not recorded and the bill's date stands in. */
  stands_in: string | null;
};
export type SelfInvoiceToIssue = SelfInvoiceClock & {
  bill_id: string; bill_no: string; vendor_id: string | null; supplier: string; bill_date: string; tax_paise: number;
};
export type SelfInvoicesNotDecided = { vendor_id: string | null; supplier: string; bills: number; tax_paise: number; why: string };
export type SelfInvoicesToIssue = {
  to_issue: SelfInvoiceToIssue[]; not_decided: SelfInvoicesNotDecided[]; counts: Record<string, number>; as_of: string; rests_on_it: string;
};

export type RcmDocumentPreview = {
  kind: "self_invoice" | "payment_voucher";
  section: string;
  rule: string;
  /** The Act asks for this document. */
  due: boolean;
  /** Why it is NOT due — a settled answer about the statute. */
  reasons: string[];
  /** What nobody has recorded yet. DIFFERENT from `reasons`: this one is
   *  actionable, and a screen that renders the two the same way turns a named
   *  gap into a refusal. */
  gaps: string[];
  vendor_registration: "registered" | "unregistered" | "unrecorded";
  existing: RcmDocumentRow | null;
  /** For a self-invoice that is due; absent on a payment voucher and from an older server. */
  clock?: SelfInvoiceClock | null;
  particulars: RcmParticulars | null;
};


/** INV-02 — a client's cost formula and what changing it would mean.
 *
 *  `method` is always one of the two AS-2 paragraph 16 permits and is never
 *  null: a client with nothing recorded IS on the weighted average, because
 *  it was the only formula this product had. `is_recorded` is the separate
 *  fact of whether anybody has chosen, and `unrecorded_means` carries the
 *  sentence saying so — present only when they have not.
 *
 *  `methods_used` is DERIVED from `inventory_stock_ledger.costing_method`,
 *  the stamp on every movement, which is what makes the AS-5 paragraph 32
 *  disclosure a property of the ledger rather than something remembered.
 */
export type InventoryCostingPolicy = {
  client_id: string;
  method: string;
  label: string;
  is_recorded: boolean;
  unrecorded_means: string | null;
  methods: { value: string; label: string }[];
  standard_cost_refused: string;
  as5_disclosure: string;
  earliest_date_a_change_can_take_effect: string | null;
  methods_used: {
    method: string; label: string;
    first_movement: string; last_movement: string;
  }[];
};


export interface WageDefinition {
  employer_pf_in_half_test: boolean | null;
  question: string;
  readings: { value: boolean; label: string; source: string }[];
  note: string;
}

/** GET /api/accounting/ledger-uses: one thing the product posts by itself. `problem` is the server's sentence where two ledgers could be it;
 *  `goes_to` names the use whose ledger takes it where it has none of its own. */
export interface LedgerUse {
  key: string; what: string; name: string; account_type: string;
  account: { id: string; account_code: string; account_name: string } | null;
  marked: boolean; problem: string | null; goes_to: string | null;
}

/** GET /api/payroll/labour-welfare-fund: each State held in the server's own words, and what was answered for the client. */
export type LwfState = {
  state: string; name: string; act: string; owed: string; reaches: string;
  leaves_out: { value: string; label: string }[];
  /** How many of the client's active employees work there. */
  staff: number;
  recorded: { reached: boolean; since: string | null; number: string } | null;
};
export type LwfAnswer = { states: LwfState[] };

/** GET /api/payroll/labour-welfare-fund/amounts: what the firm recorded of other States, and which it may record. */
export type LwfAmountsBody = Body<"PUT /api/payroll/labour-welfare-fund/amounts">;
export type LwfAmounts = LwfAmountsBody & { name: string; paid: string };
export type LwfFirmAnswer = {
  recorded: LwfAmounts[]; may_be_recorded: Record<string, string>; held_here: string[]; leaves_out: { value: string; label: string }[];
};

/** Which of the employers left at 10% a client was recorded as, if any. The list and every sentence are the server's. */
export interface PfRate {
  recorded: { kind: string; first_month: string; last_month: string | null } | null;
  kinds: { value: string; label: string }[];
  question: string;
  note: string;
  from_month: string;
}

/** The order EPFO takes a client's PF returns in (POST-B-165 adds the declared months). Every sentence is the server's. */
export interface EpfoOrder {
  outstanding: string[];
  months_known_from: string | null;
  /** Months between two known ones that were neither run here nor declared. */
  unknown_between: string[];
  note: string;
  filings: { id: string; wage_month: string; description: string; declared_kind: string | null }[];
  declared_kinds: { value: string; label: string; done: string; pending: string; takes_return_file_id: boolean }[];
}

/** PAY-23 — the annual statutory bonus register for one client-year.
 *
 *  `rate_bps` is null until the employer's rate is recorded, and `rate_question` asks for it: the minimum is due whatever the surplus is, and more
 *  may be (POST-A-998). A figure that waits for an answer is null and `questions` on the line says for what; a total is null while any line waits.
 *
 *  `working_days` is `null` where the year's attendance is not recorded — NOT
 *  zero. §8 needs thirty working days, and reading absence as nil would
 *  disqualify every employee at a client who runs payroll without attendance,
 *  hiding a debt. The server asks.
 */
export type BonusRegister = {
  accounting_year: string;
  rate_bps: number | null;
  rate_is_the_statutory_minimum: boolean;
  rate_question: string | null;
  minimum_wage_monthly_paise: number | null;
  scheduled_employment: string | null;
  due_date: string;
  employees: {
    employee_id: string;
    employee_name: string;
    monthly_salary_paise: number;
    months_worked: number;
    working_days: number | null;
    eligible: boolean;
    payable_paise: number | null;
    minimum_paise: number | null;
    maximum_paise: number | null;
    calculation_base_monthly_paise: number | null;
    /** The year's wages the rate is applied to. */
    wages_counted_paise: number | null;
    law: string | null;
    other_law: string | null;
    other_payable_paise: number | null;
    reasons: string[];
    gaps: string[];
    questions: string[];
  }[];
  /** The law of the year, or both for the year the Code commenced inside, with the question that then has to be answered. */
  laws: { value: string; label: string }[];
  law_question: string | null;
  governing_law: string | null;
  disqualified: { employee_id: string; ground: string }[];
  total_payable_paise: number | null;
  total_minimum_paise: number | null;
  total_maximum_paise: number | null;
  eligible_count: number;
  excluded_count: number;
  waiting_count: number;
  gaps: string[];
  notes: string[];
  declaration: {
    id: string;
    accounting_year: string;
    rate_bps: number;
    allocable_surplus_paise: number | null;
    minimum_wage_monthly_paise: number | null;
    scheduled_employment: string | null;
    notes: string | null;
  } | null;
  section_9_grounds: { value: string; label: string }[];
};


export interface OpeningPositionInput {
  employee_id: string;
  first_month_here: string;
  months_paid: number;
  gross_paise: number;
  tds_paise: number;
  pf_employee_paise: number;
  pf_employer_paise: number;
  esi_employee_paise: number;
  esi_employer_paise: number;
  pt_paise: number;
  esi_contributed_earlier_in_period: boolean | null;
  source_note: string | null;
}

export interface OpeningPositions {
  client_id: string;
  financial_year: string;
  rows: (OpeningPositionInput & { id: string; employee_name: string | null; first_month_here: string })[];
  without: { employee_id: string; employee_name: string | null; joining_date: string | null }[];
  carries: string;
  does_not_carry: string;
}

/** Salary an employee reported from another employer in the year (POST-A-084, `POST /api/payroll/other-employer-salary`). */
export interface OtherEmployerSalaryInput {
  client_id: string;
  employee_id: string;
  financial_year: string;
  employer_name: string;
  employer_tan: string | null;
  period_from: string;
  period_to: string;
  salary_paise: number;
  tds_paise: number;
  professional_tax_paise: number;
  furnished_on: string;
  source_note: string | null;
}

/** One of the client's own pay heads (POST-A-086). */
export interface PayHeadInput {
  client_id: string;
  name: string;
  side: "earning" | "deduction";
  nature: string;
  pf_wages: boolean;
  esi_wages: boolean;
  taxable: boolean;
  /** The first is asked of an allowance and the second of a deduction; null on the other side, or where nobody has said it. */
  follows_attendance: boolean | null;
  carries_forward: boolean | null;
  is_active?: boolean;
}
export interface PayHead extends Omit<PayHeadInput, "client_id"> {
  id: string;
  follows_attendance: boolean;
  carries_forward: boolean;
  /** How many people have it this month, and whether anybody ever had it: one that was given is switched off and not removed. */
  people?: number;
  ever_given?: boolean;
  /** What works the head out, each from its month (POST-B-153). */
  formulas?: { id: string; head_id: string; from_month: string; formula: string }[];
}
/** What a head can be: the server's own words for the law's clause, and the answers it proposes. */
export interface PayHeadNature { key: string; label: string; rule: string; pf_wages: boolean; esi_wages: boolean; taxable: boolean }
export interface PayHeadList {
  heads: PayHead[];
  earning_natures: PayHeadNature[];
  deduction_natures: PayHeadNature[];
  deduction_note: string;
  carry_note: string;
  not_a_head: string;
  formula?: { how: string; examples: string[]; names: { name: string; what: string }[] };
}
/** One employee's monthly amount of one head, null where the head's formula works it out. Months are YYYY-MM. */
export interface EmployeePayHeadAmount { id: string; head_id: string; amount_paise: number | null; from_month: string; last_month: string | null }
export interface EmployeePayHeads { amounts: EmployeePayHeadAmount[]; heads: PayHead[] }

/** A contribution recorded from a salary month: the voluntary provident fund, or the employer's NPS. */
export interface OvertimeRates { month: string; how: string; rates: { employee_id: string; least_rate_paise: number }[] }

export interface ContributionInput {
  client_id: string;
  employee_id: string;
  /** YYYY-MM. */
  first_month: string;
  /** Basis points of what the kind is a rate on, or a fixed amount a month: one of the two. */
  rate_bps: number | null;
  amount_paise: number | null;
  note?: string | null;
}
export interface ContributionRow {
  id: string;
  /** The first day of the first and of the last salary month. No last month: it goes on. */
  first_month: string;
  last_month: string | null;
  rate_bps: number | null;
  amount_paise: number | null;
  note: string | null;
}
export interface VoluntaryPfList {
  rows: ContributionRow[];
  /** The earliest month one may start in, YYYY-MM. */
  from_month: string;
  notes: { what: string; admin: string; file: string; tax: string; stop: string };
}
export interface EmployerNpsList {
  rows: ContributionRow[];
  notes: { what: string; tax: string; wages: string; declared: string; stop: string };
}

export interface OtherEmployerSalaryRow extends Omit<OtherEmployerSalaryInput, "client_id"> {
  id: string;
  employee_name?: string | null;
}

export interface OtherEmployerSalaryList {
  client_id: string;
  financial_year: string;
  rows: OtherEmployerSalaryRow[];
  /** Who a record can be made for: the client's active roster, and anyone who already has a record. */
  employees: { employee_id: string; employee_name: string | null; joining_date: string | null }[];
  /** The year's own form, rule and section, and the server's sentences: nothing of them is spelled in the browser. */
  form: string;
  rule: string;
  section: string;
  which_figure: string;
  carries: string;
  does_not_carry: string;
  open_reading: string | null;
}

/** Where a filed income-tax return stands on verification (`GET /api/itr/filings/{id}/verification`); every sentence is the server's. */
export interface ItrVerification {
  state: "signed" | "verified" | "verified_late" | "waiting" | "lapsed" | "no_limit_held";
  label: string;
  sentence: string;
  last_day: string | null;
  days_left: number | null;
  /** The day the return counts as filed on, once it is verified. */
  counts_as_filed_on: string | null;
  how: string | null;
  verified_on: string | null;
}
export interface ItrVerificationPayload {
  verification: ItrVerification | null;
  ways: { how: string; label: string; day_label: string }[];
}
export interface ItrVerificationChange {
  verification: ItrVerification | null;
  compliance_obligation: { state: string; closed: boolean; message: string } | null;
}

/** One client's row of `GET /api/itr/season`. */
export interface ItrSeasonRow {
  client_id: string;
  client_name: string | null;
  entity_type: string | null;
  stage: string;
  stage_label: string;
  itr_form: string | null;
  filing_status: string | null;
  acknowledgement_number: string | null;
  filing_date: string | null;
  verification: ItrVerification | null;
  /** The day somebody said the client's papers were all in hand; null when nobody has said so. */
  papers: { received_on: string; note: string | null } | null;
  computation_id: string | null;
  computation_version: number | null;
  computation_status: string | null;
  net_payable_paise: number | null;
  is_refund: boolean | null;
}

/** One return form against one client and year (`GET /api/itr/form-check`). */
export interface ItrFormAnswer {
  form: string;
  status: "fits" | "not_told" | "ruled_out";
  /** Why it is ruled out, in the server's words. */
  because: string[];
  /** Every question the record leaves open for this form, answered on this request or not. */
  questions: { code: string; ask: string }[];
}
export interface ItrFormCheckPayload {
  /** The rule the conditions of the two short forms were read from; null for a year they are not held for. */
  rule: string | null;
  recommended: string | null;
  note: string | null;
  forms: ItrFormAnswer[];
}

export interface ItrSeasonPayload {
  financial_year: string;
  total_clients: number;
  counts: Record<string, number>;
  stage_labels: Record<string, string>;
  matching: number;
  limit: number;
  offset: number;
  rows: ItrSeasonRow[];
  filed_without_a_verification: number;
  /** Clients nobody has said that of, the filed ones left out: a filed return waits for no papers. */
  papers_not_in_hand: number;
  max_bulk_clients: number;
}

/** One client's answer from `POST /api/itr/season/compute`. */
export interface ItrSeasonComputeResult {
  client_id: string;
  client_name: string | null;
  state: string;
  message: string;
  version?: number;
  previous_version?: number;
}

export interface ItrSeasonComputePayload {
  financial_year: string;
  results: ItrSeasonComputeResult[];
  tally: Record<string, number>;
  did_not: string[];
}

/** `GET /api/accounting/journal-approval` (POST-A-456): the firm's setting and what the caller may do under it. */
export interface JournalApprovalRule {
  approval_required: boolean;
  may_post: boolean;
  may_approve: boolean;
  may_change_setting: boolean;
}
