/**
 * An LLP's partners and its two yearly forms, as the server sends them (POST-A-614). Every figure, sentence and date is the server's; these are the shapes, the
 * requests and what turns a typed box into what is sent.
 */
import type { Answer } from "@/lib/api/contract";
import { apiCall, apiGet, getAuthToken } from "@/lib/invoices/shared";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

type Said<K extends "kind" | "body_type" | "identifier_kind"> = Answer<"POST /api/llp/{client_id}/partners", K>;
export interface LlpPartner {
  id: string; kind: Said<"kind">; body_type: Said<"body_type"> | null; name: string; designated: boolean; identifier_kind: Said<"identifier_kind"> | null; identifier: string | null;
  address: string | null; country: string | null; nominee_name: string | null; nominee_identifier: string | null; nominee_designation: string | null; appointed_on: string | null;
  ceased_on: string | null; designation_changed_on: string | null; previous_designation: string | null; previous_name: string | null; obligation_paise: number | null;
  received_paise: number | null; resident_in_india: boolean | null; llps_count: number | null; companies_count: number | null; notes: string | null;
}
export interface PartnersAnswer { partners: LlpPartner[]; llpin: string | null }

export interface Filing {
  client: { name: string; llpin: string | null; pan: string | null }; financial_year: string; due_date: string; small: boolean | null; steps: string[]; before: string; form_version: string; gaps: string[];
  cost: { filed_on: string; days_late: number; normal_fee_paise: number | null; late_fee_paise: number | null; total_paise: number | null; why: string | null; note: string };
  penalty: { llp_paise: number; partner_paise: number; words: string } | null;
}

export interface PenaltyRow { on: string; section: string; offence: string; penalty: string }
export interface CompoundingRow { section: string; offence: string; compounded_on: string | null }
export interface Form11 extends Filing {
  from: string; to: string; partners: LlpPartner[]; partner_count: number; designated_count: number; obligation_paise: number | null; received_paise: number | null; turnover_paise: number;
  turnover_above_five_crore: boolean; certified_by: { who: string | null; words: string; rule: string };
  summary: { key: string; label: string; partners: number; designated_resident: number; designated_others: number; total: number }[];
  answers: { partner_figures?: Record<string, { obligation_paise?: number | null; received_paise?: number | null }>; penalties?: PenaltyRow[]; compounding?: CompoundingRow[] };
}

export interface FormLine { key: string; label: string; side: "liability" | "asset" | "income" | "expense"; now_paise: number; before_paise: number }
export interface FormAccount { account_id: string; name: string; paise: number; year: string; line: string | null; chosen: boolean; asks: string | null; choices: string[] }
export type Turnover = Record<string, number | null>;
export interface Form8Answers {
  account_lines?: Record<string, string>; turnover?: Turnover; turnover_before?: Turnover; able_to_pay?: boolean | null; charges_filed?: boolean | null; has_contingent?: boolean | null;
  contingent?: { description: string; amount_paise: number }[]; to_partners_paise?: number | null; to_partners_before_paise?: number | null;
}
export interface Form8 extends Filing {
  as_at: string; year_before: string; first_statement: boolean; lines: FormLine[]; accounts: FormAccount[]; turnover_kinds: { key: string; label: string }[]; said: string[]; answers: Form8Answers;
  totals: { liabilities_paise: number; assets_paise: number; equity_paise: number; profit_after_tax_paise: number; profit_before_tax_paise: number; tax_paise: number }[];
  contribution: { agreed_paise: number | null; received_paise: number | null; received_before_paise: number | null };
  audit: { needed: boolean | null; words: string; rule: string }; appropriation: ({ to_partners_paise: number; to_reserves_paise: number } | null)[];
}

const FAILED = "That could not be done. Please try again.";

const ofYear = (year: string) => `financial_year=${encodeURIComponent(year)}`;
/** Each address written out, so what this screen asks of the server can be read off it. */
export const LLP = {
  partners: (clientId: string) => `/api/llp/${clientId}/partners`,
  partner: (clientId: string, partnerId: string) => `/api/llp/${clientId}/partners/${partnerId}`,
  llpin: (clientId: string) => `/api/llp/${clientId}/llpin`,
  "form-8": (clientId: string, year: string) => `/api/llp/${clientId}/form-8?${ofYear(year)}`,
  "form-11": (clientId: string, year: string) => `/api/llp/${clientId}/form-11?${ofYear(year)}`,
} as const;

export async function readLlp(address: string): Promise<unknown> {
  const res = await apiGet(address, await getAuthToken());
  if (!res.success) throw new Error(res.error ?? FAILED);
  return res.data;
}

export async function saveLlp(address: string, method: "POST" | "PUT" | "DELETE", body?: unknown): Promise<unknown> {
  const res = await apiCall(address, method, body, await getAuthToken());
  if (!res.success) throw new Error(res.error ?? FAILED);
  return res.data;
}

/** The kinds a partner that is not a person can be, in the order of Form 11's own table. */
export const BODY_KINDS: readonly (readonly [string, string])[] = [
  ["llp", "An LLP"], ["company", "A company"], ["foreign_llp", "A foreign LLP"], ["foreign_company", "A foreign company"], ["llp_outside_india", "An LLP incorporated outside India"],
  ["company_outside_india", "A company incorporated outside India, or registered in Sikkim"],
];
/** What the number of each kind of partner may be. */
export const NUMBER_KINDS = {
  individual: [["DPIN", "DPIN or DIN"], ["PAN", "PAN"], ["PASSPORT", "Passport"]],
  body_corporate: [["LLPIN", "LLPIN"], ["CIN", "CIN"], ["FLLPIN", "FLLPIN"], ["FCRN", "FCRN"], ["OTHER", "Another registration number"]],
} as const;

/** What a box holds for a recorded sum, and nothing where none is recorded. */
export const boxOf = (recorded: number | null | undefined): string => (recorded === null || recorded === undefined ? "" : rupeeInputFromPaise(recorded));

/** A Yes / No / not said yet, as a select holds it. */
export const saidText = (value: boolean | null | undefined): string => (value === true ? "yes" : value === false ? "no" : "");
export const saidFrom = (text: string): boolean | null => (text === "yes" ? true : text === "no" ? false : null);
