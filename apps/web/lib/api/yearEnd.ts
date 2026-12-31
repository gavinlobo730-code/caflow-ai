/**
 * Year End API client — all calls go through the shared request() helper in
 * lib/api/index.ts (cold-start timeout + one automatic retry), not a local copy.
 */

import { request } from "./index";
import type { DivisionIiDocument } from "@/lib/accounting/divisionIi";
import type { EarningsPerShareBlock } from "@/lib/accounting/earningsPerShare";
import type { Body } from "@/lib/api/contract";

// ── Types ─────────────────────────────────────────────────────────────────

export type EngagementStatus = "draft" | "in_review" | "approved" | "locked";

export interface YearEndEngagement {
  id: string;
  client_id: string;
  financial_year: string;
  status: EngagementStatus;
  version: number;
  created_at: string;
  updated_at: string;
  /** The UDIN ICAI's portal issued for these statements, recorded here and printed on them. Never made by us. */
  udin?: string | null;
  udin_recorded_at?: string | null;
}

/** Gratuity owed to the staff at a year end (migration 979). Figures are paise. */
export type GratuityBasis = "actuary" | "formula" | "not_provided";
export type GratuityState = "nobody" | "open" | "prepared" | "settled";
export interface GratuityAnswerInput {
  basis: GratuityBasis;
  obligation_paise: number | null;
  fund_paise: number;
  valued_by: string | null;
  valued_on: string | null;
  reason: string | null;
}
export interface GratuityAnswer {
  basis: GratuityBasis;
  obligation_paise: number | null;
  fund_paise: number;
  ledger_paise: number | null;
  entry_paise: number | null;
  people: number | null;
  payable_now_paise: number | null;
  valued_by: string | null;
  valued_on: string | null;
  reason: string | null;
}
export interface GratuityPosition {
  state: GratuityState;
  said: string;
  people: number;
  answer: GratuityAnswer | null;
  notes: { formula: string; tax: string; short_term: string; company?: string };
  ledger_paise: number | null;
  ledger_name: string | null;
  ledger_gap?: string | null;
}
export interface GratuityWorking {
  rows: { employee_id: string; name: string; years: number; wages_paise: number; earned_paise: number; payable_now_paise: number }[];
  earned_paise: number;
  payable_now_paise: number;
  gaps: string[];
  changed: string | null;
}

// Matches the status CHECK on `year_end_checklist_items` (migration 252) — the
// table routers/year_end_checklist.py reads and the one production has — and
// the router's _VALID_ITEM_STATUSES. NOT the older checklist table migrations
// 067/155 declare: that one exists only in a migration-built database, and
// reading it from the browser 404'd in production. Read the checklist through
// `yearEndApi.checklist.list`, which also seeds the standard items.
export type ChecklistItemStatus = "pending" | "in_progress" | "complete" | "not_applicable";

export interface ChecklistItem {
  id: string;
  engagement_id: string;
  category: string;
  item_code: string;
  item_label: string;
  status: ChecklistItemStatus;
  notes: string | null;
  completed_by: string | null;
  completed_at: string | null;
  sequence_no: number;
}

export type AdjustmentType =
  | "accrual"
  | "prepayment"
  | "provision"
  | "reclassification"
  | "depreciation_adj"
  | "manual";

// Matches the year_end_adjustments status CHECK constraint (migration 067).
export type AdjustmentStatus = "draft" | "pending_review" | "approved" | "posted" | "rejected";

export interface Adjustment {
  id: string;
  engagement_id: string;
  adjustment_type: AdjustmentType;
  description: string;
  debit_account_id: string;
  credit_account_id: string;
  debit_account_name?: string;
  credit_account_name?: string;
  amount_paise: number;
  adjustment_date: string;
  reference_no: string | null;
  status: AdjustmentStatus;
  created_at: string;
  /** Why a reviewer turned it down, where one did. */
  rejection_reason?: string | null;
}

// Matches routers/year_end_statements.py:list_versions's actual SELECT — a
// lightweight row that deliberately omits the (potentially large)
// statement_data JSONB blob. Fetch a specific version's full data via
// getVersion() below, not from this list.
export interface FinancialStatementVersion {
  id: string;
  engagement_id: string;
  version_number: number;
  version_label: string | null;
  notes: string | null;
  trial_balance_hash: string | null;
  created_by: string | null;
  created_at: string;
}

// The generate_financial_statements() return shape (services/
// year_end_financial_service.py) — Schedule III line items come back as flat
// {line_code: amount_paise} dicts (BS_EQUITY_LIABILITY_LINES/BS_ASSET_LINES/
// PL_INCOME_LINES/PL_EXPENSE_LINES), not pre-grouped or labelled; the
// frontend maps line codes to Schedule III groups/labels for display.
/** One period's figures rounded to the Schedule III para 4 unit. Whole units,
 *  never paise — do not divide these by 100. */
export interface RoundedPeriod {
  balance_sheet: {
    equity_and_liabilities: Record<string, number>;
    assets: Record<string, number>;
    total_equity_and_liabilities: number;
    total_assets: number;
    surplus_brought_forward: number;
    profit_for_the_year: number;
    surplus_carried_forward: number;
  };
  profit_loss: {
    income: Record<string, number>;
    expenses: Record<string, number>;
    total_income: number;
    total_expense: number;
    /** Absent on a snapshot taken before the statements held exceptional items (POST-C-151). */
    profit_before_exceptional?: number;
    exceptional_items?: number;
    profit_before_tax: number;
    tax_expense: number;
    profit_after_tax: number;
  };
}

export interface FinancialStatementSnapshotData {
  balance_sheet: {
    equity_and_liabilities: Record<string, number>;
    assets: Record<string, number>;
    total_equity_and_liabilities_paise: number;
    total_assets_paise: number;
    is_balanced: boolean;
    // Schedule III's Reserves and Surplus note: opening balance, add profit
    // for the period, closing balance. reserves_and_surplus above is the
    // CLOSING figure; these say how it got there, so the equity number is
    // checkable rather than one the CA has to take on trust.
    surplus_brought_forward_paise?: number;
    profit_for_the_year_paise?: number;
    surplus_carried_forward_paise?: number;
  };
  profit_loss: {
    income: Record<string, number>;
    expenses: Record<string, number>;
    total_income_paise?: number;
    total_expense_paise?: number;
    profit_before_exceptional_paise?: number;
    exceptional_items_paise?: number;
    profit_before_tax_paise: number;
    tax_expense_paise: number;
    profit_after_tax_paise: number;
  };
  // Schedule III, Division I, General Instructions para 5: the corresponding
  // amounts for the immediately preceding reporting period must be given for
  // every item. null means there is genuinely no preceding period — the first
  // statements after incorporation, which para 5 excepts — not that it was nil.
  comparatives: {
    fy_start: string;
    fy_end: string;
    balance_sheet: FinancialStatementSnapshotData["balance_sheet"];
    profit_loss: FinancialStatementSnapshotData["profit_loss"];
  } | null;
  /** A company's earnings per share, in Division I (POST-C-151). */
  earnings_per_share?: EarningsPerShareBlock;
  // Dates in this period carrying an entry that closes Profit & Loss accounts
  // into equity. Such an entry is dated at the year end, so it sits inside
  // this year's P&L window and cancels the revenue and expenses it closes —
  // the P&L then reads nil while the balance sheet stays correct. Empty for
  // the majority of clients, who do not close their own books; non-empty means
  // the P&L needs a CA's eye before it is relied on.
  closing_entry_dates?: string[];
  // Schedule III, Division I, General Instructions para 4. Rounding is
  // MANDATORY since the 24 March 2021 amendment ("may be rounded off" became
  // "shall"), the permitted units depend on TOTAL INCOME, and the proviso
  // requires one unit uniformly across the statements — so `current` and
  // `comparative` are both struck in `unit`.
  //
  // The figures here are already rounded, in whole units, NOT paise. Absent on
  // a snapshot taken before rounding existed; those still render in rupees.
  rounding?: {
    unit: string;
    label: string;
    permitted_units: string[];
    total_income_paise: number;
    current: RoundedPeriod;
    comparative: RoundedPeriod | null;
  };
  // Trade payables in the two parts Schedule III prints on the face, micro and small enterprises and the rest (POST-A-595). A null
  // amount is not known, and `notes` says why. `rounded` is in the unit of `rounding`, so its parts add up to the printed caption.
  // Absent on a snapshot taken before the split existed.
  trade_payables_split?: {
    labels: [string, string];
    current: { msme_paise: number | null; others_paise: number | null };
    comparative: { msme_paise: number | null; others_paise: number | null } | null;
    rounded: {
      current: { msme: number | null; others: number | null } | null;
      comparative: { msme: number | null; others: number | null } | null;
    };
    notes: string[];
  };
  // The same year in the form of Division II, for a company recorded as following Ind AS (POST-B-342): what the page and the PDF then draw.
  // Absent for every other client and on a snapshot taken before it existed.
  division_ii?: DivisionIiDocument;
  trial_balance_hash: string;
  fy_start: string;
  fy_end: string;
}

// GET .../versions/{id} and the snapshot-create response both return a full
// financial_statement_versions row: the lightweight fields above plus
// statement_data.
export type FinancialStatementVersionDetail = FinancialStatementVersion & {
  statement_data: FinancialStatementSnapshotData;
};

export interface NoteToAccount {
  id: string;
  engagement_id: string;
  sequence_no: number;
  note_number: number; // alias for sequence_no, set by router
  note_type: string;
  type: "auto" | "manual"; // derived from is_auto_generated
  title: string;
  content: string | null;
  is_locked: boolean;
  is_auto_generated: boolean;
  updated_at: string;
  /** The note's computed working, as the router stores it. `list_notes` has
   *  always returned it (`select("*")`) and this type never declared it, so
   *  the screen could not see the one thing Schedule III actually asks for:
   *  the fixed-assets MOVEMENT (FA-05). Loosely typed on purpose — every note
   *  type puts a different shape in here, and the movement is the only one any
   *  screen reads. */
  note_data?: NoteData | null;
}

/** The fixed-assets note's movement, per asset class. Schedule III Division I:
 *  opening gross block, additions, deductions, closing; the same four for
 *  accumulated depreciation; net block at both ends. */
export interface FixedAssetMovementClass {
  asset_class: string;
  opening_gross_paise: number;
  additions_paise: number;
  deductions_paise: number;
  closing_gross_paise: number;
  opening_accum_paise: number;
  charge_paise: number;
  accum_on_deductions_paise: number;
  closing_accum_paise: number;
  opening_net_paise: number;
  closing_net_paise: number;
  /** A revaluation or an impairment (POST-B-222): absent or nil for nearly every client. */
  revaluation_paise?: number;
  accum_on_revaluation_paise?: number;
  impairment_paise?: number;
  closing_impairment_paise?: number;
}

export interface NoteData {
  classes?: FixedAssetMovementClass[];
  totals?: Omit<FixedAssetMovementClass, "asset_class">;
  posted_depreciation_paise?: number | null;
  financial_year?: string | null;
  /** What the note says of a revaluation or an impairment (POST-B-222). */
  disclosures?: string[];
  /** What the note cannot vouch for, in sentences. Rendered beside the
   *  figures, never dropped: a movement shown without the sentence saying the
   *  ledger and the register disagree is the disclosure a reader would rely on
   *  and should not. */
  statutory_gaps?: string[];
  [key: string]: unknown;
}

export type ReviewStatus = "draft" | "in_review" | "approved" | "locked";

export interface ReviewStep {
  step: "prepared" | "reviewed" | "approved";
  user_name: string | null;
  user_role: string | null;
  completed_at: string | null;
  comment: string | null;
}

export interface ReviewHistory {
  id: string;
  engagement_id: string;
  action: string;
  performed_by: string;
  performed_at: string;
  comment: string | null;
  from_status: ReviewStatus | null;
  to_status: ReviewStatus;
}

export interface ExportRecord {
  id: string;
  engagement_id: string;
  export_type: "financial_statements" | "notes" | "complete_pack";
  version_number?: number;
  generated_by?: string;
  generated_at?: string;
  created_by: string;
  created_at: string;
  download_url: string | null;
  is_draft?: boolean;
  storage_path?: string;
  financial_year?: string;
}

export interface YearEndEvent {
  id: string;
  engagement_id: string;
  event_type: string;
  description: string;
  actor: string | null;
  created_at: string;
}

// ── API functions ─────────────────────────────────────────────────────────

export const yearEndApi = {
  engagements: {
    list: (client_id: string) =>
      request<{ success: boolean; data: YearEndEngagement[]; error: string | null }>(
        `/api/year-end/engagements?client_id=${client_id}`
      ),
    create: (body: { client_id: string; financial_year: string }) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        "/api/year-end/engagements",
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/year-end/engagements">) }
      ),
    get: (id: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${id}`
      ),
  },

  checklist: {
    list: (engagementId: string) =>
      request<{ success: boolean; data: ChecklistItem[]; error: string | null }>(
        `/api/year-end/${engagementId}/checklist`
      ),
    updateItem: (engagementId: string, itemId: string, body: { status?: ChecklistItemStatus; notes?: string }) =>
      request<{ success: boolean; data: ChecklistItem; error: string | null }>(
        `/api/year-end/${engagementId}/checklist/${itemId}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/year-end/{engagement_id}/checklist/{item_id}">) }
      ),
    // There is no checklist-specific submit endpoint on the backend — "Submit
    // for Review" from the Checklist tab is the same draft -> in_review
    // transition as the Review tab's Submit button (routers/
    // year_end_reviews.py::submit_for_review), just triggered from here too.
    submitForReview: (engagementId: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews/submit-for-review`,
        { method: "POST" }
      ),
  },

  // POST-B-163: gratuity owed at the year end, and the entry it asks for.
  gratuity: {
    get: (engagementId: string) =>
      request<{ success: boolean; data: GratuityPosition; error: string | null }>(`/api/year-end/${engagementId}/gratuity-provision`),
    working: (engagementId: string) =>
      request<{ success: boolean; data: GratuityWorking; error: string | null }>(`/api/year-end/${engagementId}/gratuity-provision/working`),
    record: (engagementId: string, body: GratuityAnswerInput) =>
      request<{ success: boolean; data: GratuityAnswer; error: string | null }>(
        `/api/year-end/${engagementId}/gratuity-provision`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/year-end/{engagement_id}/gratuity-provision">) }),
    open: (clientId: string) =>
      request<{ success: boolean; data: { financial_year: string; state: GratuityState; said: string }; error: string | null }>(
        `/api/year-end/gratuity-provision/open?${new URLSearchParams({ client_id: clientId })}`),
  },

  /** The Unique Document Identification Number of the signed statements. ICAI's portal issues it to the member who signs; this keeps it
   *  and prints it on the statements. A blank takes it off. */
  recordUdin: (engagementId: string, udin: string | null) =>
    request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
      `/api/year-end/engagements/${engagementId}/udin`,
      { method: "PATCH", body: JSON.stringify({ udin } satisfies Body<"PATCH /api/year-end/engagements/{engagement_id}/udin">) }
    ),

  adjustments: {
    list: (engagementId: string) =>
      request<{ success: boolean; data: Adjustment[]; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments`
      ),
    create: (
      engagementId: string,
      body: {
        adjustment_type: AdjustmentType;
        description: string;
        debit_account_id: string;
        credit_account_id: string;
        amount_paise: number;
        adjustment_date: string;
        reference_no?: string;
      }
    ) =>
      request<{ success: boolean; data: Adjustment; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments`,
        { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/year-end/{engagement_id}/adjustments">) }
      ),
    submit: (engagementId: string, adjId: string) =>
      request<{ success: boolean; data: Adjustment; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments/${adjId}/submit`,
        { method: "POST" }
      ),
    approve: (engagementId: string, adjId: string) =>
      request<{ success: boolean; data: Adjustment; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments/${adjId}/approve`,
        { method: "POST" }
      ),
    post: (engagementId: string, adjId: string) =>
      request<{ success: boolean; data: Adjustment; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments/${adjId}/post`,
        { method: "POST" }
      ),
    /** Correct a draft. Only a draft: once it is sent for review what the reviewer read is what stands. */
    update: (engagementId: string, adjId: string, body: Body<"PATCH /api/year-end/{engagement_id}/adjustments/{adjustment_id}">) =>
      request<{ success: boolean; data: Adjustment; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments/${adjId}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/year-end/{engagement_id}/adjustments/{adjustment_id}">) }
      ),
    /** Turn down an adjustment sent for review, with the reason the person who made it will read. */
    reject: (engagementId: string, adjId: string, reason: string) =>
      request<{ success: boolean; data: Adjustment; error: string | null }>(
        `/api/year-end/${engagementId}/adjustments/${adjId}/reject`,
        { method: "POST", body: JSON.stringify({ reason } satisfies Body<"POST /api/year-end/{engagement_id}/adjustments/{adjustment_id}/reject">) }
      ),
  },

  financialStatements: {
    // Backend route is GET /api/year-end/{engagement_id}/financial-statements
    // (registered by routers/year_end_statements.py, prefix "/year-end" — it
    // never has an "engagements/" segment and there is no "/live" suffix
    // route at all). The handler itself generates the statements fresh from
    // the GL on every call (see generate_financial_statements in
    // services/year_end_financial_service.py) — it IS the live view; saved
    // snapshots are the separate /financial-statements/versions endpoint.
    getLive: (engagementId: string) =>
      request<{ success: boolean; data: FinancialStatementSnapshotData; error: string | null }>(
        `/api/year-end/${engagementId}/financial-statements`
      ),
    versions: (engagementId: string) =>
      request<{ success: boolean; data: FinancialStatementVersion[]; error: string | null }>(
        `/api/year-end/${engagementId}/financial-statements/versions`
      ),
    // versions() above deliberately omits statement_data (list_versions'
    // own SELECT excludes it) — fetch a specific version's full Balance
    // Sheet/P&L data on demand via this endpoint (get_version, which does
    // select("*")) when the CA picks it from the version dropdown.
    getVersion: (engagementId: string, versionId: string) =>
      request<{ success: boolean; data: FinancialStatementVersionDetail; error: string | null }>(
        `/api/year-end/${engagementId}/financial-statements/versions/${versionId}`
      ),
    createSnapshot: (engagementId: string) =>
      request<{ success: boolean; data: FinancialStatementVersionDetail; error: string | null }>(
        `/api/year-end/${engagementId}/financial-statements/snapshot`,
        { method: "POST" }
      ),
  },

  notes: {
    list: (engagementId: string) =>
      request<{ success: boolean; data: NoteToAccount[]; error: string | null }>(
        `/api/year-end/${engagementId}/notes`
      ),
    generateAll: (engagementId: string) =>
      request<{ success: boolean; data: NoteToAccount[]; error: string | null }>(
        `/api/year-end/${engagementId}/notes/generate`,
        { method: "POST" }
      ),
    update: (engagementId: string, noteId: string, body: { content: string }) =>
      request<{ success: boolean; data: NoteToAccount; error: string | null }>(
        `/api/year-end/${engagementId}/notes/${noteId}`,
        { method: "PATCH", body: JSON.stringify(body satisfies Body<"PATCH /api/year-end/{engagement_id}/notes/{note_id}">) }
      ),
    lock: (engagementId: string, noteId: string) =>
      request<{ success: boolean; data: NoteToAccount; error: string | null }>(
        `/api/year-end/${engagementId}/notes/${noteId}/lock`,
        { method: "POST" }
      ),
  },

  review: {
    get: (engagementId: string) =>
      request<{ success: boolean; data: { steps: ReviewStep[]; history: ReviewHistory[] }; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews`
      ),
    submitForReview: (engagementId: string, comment?: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews/submit-for-review`,
        { method: "POST", body: JSON.stringify({ comment } satisfies Body<"POST /api/year-end/engagements/{engagement_id}/reviews/submit-for-review">) }
      ),
    approve: (engagementId: string, comment?: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews/approve`,
        { method: "POST", body: JSON.stringify({ comment } satisfies Body<"POST /api/year-end/engagements/{engagement_id}/reviews/approve">) }
      ),
    requestRevision: (engagementId: string, comment?: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews/request-revision`,
        { method: "POST", body: JSON.stringify({ comment } satisfies Body<"POST /api/year-end/engagements/{engagement_id}/reviews/request-revision">) }
      ),
    finalApprove: (engagementId: string, comment?: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews/final-approve`,
        { method: "POST", body: JSON.stringify({ comment } satisfies Body<"POST /api/year-end/engagements/{engagement_id}/reviews/final-approve">) }
      ),
    /** Reopen a finalised engagement and its client's financial year (ACC-05).
     *
     *  The reason is REQUIRED and the backend refuses without it: this
     *  reverses a Partner's own final approval and lets postings back into a
     *  closed year. Until this existed, the posting kernel refused every entry
     *  for that client and year with "Reopen the year before posting to it" —
     *  an instruction to do something the product had no way to do. */
    reopen: (engagementId: string, comment: string) =>
      request<{ success: boolean; data: YearEndEngagement; error: string | null }>(
        `/api/year-end/engagements/${engagementId}/reviews/reopen`,
        { method: "POST", body: JSON.stringify({ comment } satisfies Body<"POST /api/year-end/engagements/{engagement_id}/reviews/reopen">) }
      ),
  },

  exports: {
    list: (engagementId: string) =>
      request<{ success: boolean; data: ExportRecord[]; error: string | null }>(
        `/api/year-end/${engagementId}/exports`
      ),
    // One route per document: each builds a different PDF.
    generate: (engagementId: string, exportType: "financial_statements" | "notes" | "complete_pack") => {
      const path = exportType === "financial_statements" ? `/api/year-end/${engagementId}/exports/financial-statements`
        : exportType === "notes" ? `/api/year-end/${engagementId}/exports/notes`
        : `/api/year-end/${engagementId}/exports/complete-pack`;
      return request<{ success: boolean; data: ExportRecord; error: string | null }>(path, { method: "POST" });
    },
    // Export records don't carry a download URL — generating one only
    // records the storage path; a signed URL (1hr expiry) is minted on
    // demand by this endpoint.
    download: (engagementId: string, exportId: string) =>
      request<{ success: boolean; data: { download_url: string; expires_in_seconds: number }; error: string | null }>(
        `/api/year-end/${engagementId}/exports/${exportId}/download`
      ),
  },
};
