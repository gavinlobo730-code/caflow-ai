/** One return for every client, with where each stands (POST-B-328). The lists are read here; each step on a row is that module's own door, one return at a time. */
import { api, request, type ApiResp } from "@/lib/api";
import { approveTDSReturn, markTDSFiled } from "@/lib/data/tds";
import { obligationNote } from "@/lib/compliance/obligationNote";
import { objectOrNull } from "@/lib/api/shape";
import type { Body } from "@/lib/api/contract";

export type DeskKind = "gstr1" | "gstr3b" | "tds" | "mca";
export type DeskStep = "prepare" | "approve" | "record";
export type DeskState = "not_prepared" | "draft" | "ready" | "approved" | "filed" | "not_owed";

export interface DeskRow {
  key: string; client_id: string; client_name: string | null; identifiers: string[]; form: string; form_label: string; return_id: string | null;
  state: DeskState; state_label: string; only_on_the_calendar: boolean; steps: DeskStep[]; figures: Array<number | null>; notes: string[];
  /** Said where the last build left something out of the file: what it was is not kept with the return. */
  left_out: string | null;
  due_date: string | null; overdue: boolean; on_the_calendar: boolean; reference: string | null; filed_on: string | null; period_label: string;
  /** GST: the registration and the month the return is kept under. */
  gstin?: string; period?: string;
  /** A statement: its year, its quarter and how many people are on it. */
  financial_year?: string; quarter?: string; deductees?: number | null;
  /** A company form: whose, and the forms its filing may be on. */
  company_id?: string | null; company_name?: string | null; form_choices?: string[];
}
export interface DeskPage {
  period_label: string; figure_labels: string[]; beside: string[]; counts: Record<DeskState, number>; state_labels: Record<DeskState, string>;
  total: number; matching: number; limit: number; offset: number; rows: DeskRow[];
}
export interface PastedReference { row: DeskRow; reference: string; filed_on: string; form: string }
export interface PastedReferences { found: PastedReference[]; not_used: Array<{ line: string; said: string }> }

/** Which returns: the month of a GST return (MMYYYY), or the year and the quarter. */
export interface DeskPeriod { month: string; financialYear: string; quarter: string }
export interface DeskAsked { state?: DeskState; search?: string; limit: number; offset: number }

const part = (asked: DeskAsked) => ({
  limit: String(asked.limit), offset: String(asked.offset), ...(asked.state ? { state: asked.state } : {}), ...(asked.search ? { search: asked.search } : {}),
});

type Statement = Body<"POST /api/tds-workspace/returns/build">;
type Quarter = Body<"POST /api/returns-desk/tds/references">["quarter"];
/** A row of a GST list always names its month and its registration; one that did not would be refused by the server in words, and never guessed at here. */
const ofGst = (row: DeskRow) => ({ client_id: row.client_id, period: row.period ?? "", gstin: row.gstin ?? "" });

export const returnsDeskApi = {
  gst: (form: "gstr1" | "gstr3b", month: string, asked: DeskAsked) =>
    request<ApiResp<DeskPage>>(`/api/returns-desk/gst?${new URLSearchParams({ form, period: month, ...part(asked) })}`),
  tds: (financialYear: string, quarter: string, asked: DeskAsked) =>
    request<ApiResp<DeskPage>>(`/api/returns-desk/tds?${new URLSearchParams({ financial_year: financialYear, quarter, ...part(asked) })}`),
  mca: (financialYear: string, asked: DeskAsked) =>
    request<ApiResp<DeskPage>>(`/api/returns-desk/mca?${new URLSearchParams({ financial_year: financialYear, ...part(asked) })}`),
  readGstReferences: (form: "gstr1" | "gstr3b", month: string, text: string) =>
    request<ApiResp<PastedReferences>>("/api/returns-desk/gst/references", { method: "POST", body: JSON.stringify({ form, period: month, text } satisfies Body<"POST /api/returns-desk/gst/references">) }),
  readTdsReferences: (financialYear: string, quarter: string, text: string) =>
    request<ApiResp<PastedReferences>>("/api/returns-desk/tds/references", { method: "POST", body: JSON.stringify({ financial_year: financialYear, quarter: quarter as Quarter, text } satisfies Body<"POST /api/returns-desk/tds/references">) }),
  readMcaReferences: (financialYear: string, text: string) =>
    request<ApiResp<PastedReferences>>("/api/returns-desk/mca/references", { method: "POST", body: JSON.stringify({ financial_year: financialYear, text } satisfies Body<"POST /api/returns-desk/mca/references">) }),
  buildGstr1: (row: DeskRow) =>
    request<ApiResp<unknown>>("/api/gst-workspace/gstr1/build", { method: "POST", body: JSON.stringify(ofGst(row) satisfies Body<"POST /api/gst-workspace/gstr1/build">) }),
  buildGstr3b: (row: DeskRow) =>
    request<ApiResp<unknown>>("/api/gst-workspace/gstr3b/build", { method: "POST", body: JSON.stringify(ofGst(row) satisfies Body<"POST /api/gst-workspace/gstr3b/build">) }),
  buildStatement: (row: DeskRow) =>
    request<ApiResp<unknown>>("/api/tds-workspace/returns/build", {
      method: "POST", body: JSON.stringify({ client_id: row.client_id, financial_year: row.financial_year ?? "", quarter: row.quarter as Quarter, return_type: row.form as Statement["return_type"] } satisfies Body<"POST /api/tds-workspace/returns/build">) }),
};

export function readDesk(kind: DeskKind, at: DeskPeriod, asked: DeskAsked) {
  if (kind === "tds") return returnsDeskApi.tds(at.financialYear, at.quarter, asked);
  if (kind === "mca") return returnsDeskApi.mca(at.financialYear, asked);
  return returnsDeskApi.gst(kind, at.month, asked);
}

export function readReferences(kind: DeskKind, at: DeskPeriod, text: string) {
  if (kind === "tds") return returnsDeskApi.readTdsReferences(at.financialYear, at.quarter, text);
  if (kind === "mca") return returnsDeskApi.readMcaReferences(at.financialYear, text);
  return returnsDeskApi.readGstReferences(kind, at.month, text);
}

/** A sentence out of what a build found: some of its findings are sentences and some carry one. */
function sentenceOf(finding: unknown): string {
  if (typeof finding === "string") return finding;
  const f = objectOrNull<{ message?: string; reason?: string; reference_no?: string }>(finding);
  const said = f?.reason ?? f?.message ?? "";
  return said && f?.reference_no ? `${f.reference_no}: ${said}` : said;
}

/** Build one return from the books and keep it as a draft. Answers what the build left out of the file, which is not kept with the return. */
export async function prepareOne(kind: DeskKind, row: DeskRow): Promise<string[]> {
  const res = kind === "tds" ? await returnsDeskApi.buildStatement(row) : kind === "gstr1" ? await returnsDeskApi.buildGstr1(row) : await returnsDeskApi.buildGstr3b(row);
  if (!res?.success) throw new Error(res?.error ?? "The return was not prepared.");
  const built = objectOrNull<{ payload_gaps?: unknown }>(res.data);
  return (Array.isArray(built?.payload_gaps) ? built.payload_gaps : []).map(sentenceOf).filter(Boolean);
}

/** Approve ONE return, by the person who has just looked at it. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: it files nothing. */
export async function approveOne(kind: DeskKind, row: DeskRow): Promise<void> {
  const id = row.return_id as string;
  if (kind === "tds") { await approveTDSReturn(id); return; }
  const body = { status: "ca_approved", ca_approved: true } as const;
  const res = kind === "gstr1" ? await api.gstWorkspace.setGstr1Status(id, body) : await api.gstWorkspace.setGstr3bStatus(id, body);
  if (!res?.success) throw new Error(res?.error ?? "The return was not approved.");
}

export interface Filed { reference: string; on: string; form?: string }
/** The line a company form was given by an earlier try whose second step was refused, so that trying again does not make another. */
export interface KeptFiling { id: string | null }

/**
 * Record that ONE return was filed on the government's own site, on the day and with the number typed. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: it files nothing.
 * Answers what the compliance calendar was left saying, when that is something the CA should know.
 */
export async function recordOne(kind: DeskKind, row: DeskRow, filed: Filed, kept: KeptFiling = { id: null }): Promise<string | null> {
  const filingDate = filed.on;
  if (kind === "tds") return (await markTDSFiled(row.return_id as string, filed.reference, "", filingDate)).calendarNote;
  if (kind === "mca") return recordCompanyForm(row, filed, kept);
  const body = { status: "submitted", ca_approved: true, arn: filed.reference || undefined, filed_date: filingDate } as const;
  const res = kind === "gstr1" ? await api.gstWorkspace.setGstr1Status(row.return_id as string, body) : await api.gstWorkspace.setGstr3bStatus(row.return_id as string, body);
  if (!res?.success) throw new Error(res?.error ?? "The filing was not recorded.");
  return obligationNote(res.data);
}

/** A company form with no line of its own yet gets one, then is recorded on it. If the second step is refused the first stays, as a filing not yet recorded, and is used again. */
async function recordCompanyForm(row: DeskRow, filed: Filed, kept: KeptFiling): Promise<string | null> {
  let id = row.return_id ?? kept.id;
  if (!id) {
    const made = await api.mca.createFiling({
      client_id: row.client_id, company_id: row.company_id ?? null, form_type: filed.form ?? row.form, financial_year: row.financial_year ?? null, due_date: row.due_date ?? filed.on });
    const line = objectOrNull<{ id?: string }>(made?.data);
    if (!made?.success || !line?.id) throw new Error(made?.error ?? "The filing was not recorded.");
    id = kept.id = line.id;
  }
  const res = await api.mca.setFilingStatus(id, { status: "filed", ca_approved: true, srn: filed.reference || undefined, filing_date: filed.on });
  if (!res?.success) throw new Error(res?.error ?? "The filing was not recorded.");
  return obligationNote(res.data);
}

/** Where a row's own client page is, for everything a list does not show. */
export function clientPageOf(kind: DeskKind, row: DeskRow): string {
  if (kind === "tds") return `/clients/${row.client_id}/compliance/tds`;
  if (kind === "mca") return `/clients/${row.client_id}/compliance/mca`;
  return `/clients/${row.client_id}/compliance/gst?tab=${kind}`;
}
