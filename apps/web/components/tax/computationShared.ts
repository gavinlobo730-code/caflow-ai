/**
 * What the Tax Computation screen and its sections share (POST-A-133): the names its two final figures go by, the request helper, and the shapes the
 * server sends.
 */
import { errorMessage } from "@/lib/api";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { formatWhole } from "@/lib/money/format";
import type { AssessedLoss } from "@/components/tax/LossAssessmentModal";
import type { ChapterViaDeductions } from "@/components/tax/ChapterViaLines";
import type { BroughtForwardSetOff, CurrentYearSetOff } from "@/components/tax/LossSetOffWorking";
import type { MinimumTaxAnswerData } from "@/components/tax/MinimumTaxAnswer";

// WHAT THE PAYABLE FIGURE IS CALLED. The engine sets payable.net_payable_paise
// to total_tax_paise - tds_and_advance_paise (domain/income_tax/itr_engine.py):
// the tax less TDS and advance tax already paid, and nothing else. It carries
// no §234A/B/C interest and no §234F fee, which are worked on the Advance Tax
// screen, so a bare "Net Payable" reads as what the client pays with the return
// and is short by exactly those (IT-13). Every place this figure is shown uses
// these two labels; the figure itself is unchanged.
export const PAYABLE_LABEL = "Net payable, before interest and fee";
export const REFUND_LABEL = "Refund, before interest";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** What a snapshot's `regime` means, in words.
 *
 *  This screen used to render `regime === "new" ? "New Regime" : "Old Regime"`,
 *  which is s.115BAC's election — an INDIVIDUAL or HUF question. A company's
 *  choice is s.115BAA / s.115BAB and a firm has no election at all, so every
 *  entity snapshot read "Old Regime", a label with no statute behind it. */
export function regimeLabel(regime: string | null | undefined): string {
  switch (regime) {
    case "new": return "New Regime";
    case "old": return "Old Regime";
    case "normal": return "Company — normal rates";
    case "115BAA": return "Company — §115BAA";
    case "115BAB": return "Company — §115BAB";
    case "firm": return "Firm — flat 30%";
    case "llp": return "LLP — flat 30%";
    case "cooperative_society": return "Co-operative society — ordinary rates";
    case "115BAD": return "Co-operative society — §115BAD";
    case "115BAE": return "Co-operative society — §115BAE";
    default: return regime ? regime : "—";
  }
}

/** A refusal comes back in the envelope every caller already reads.
 *
 *  An HTTPException body is `{"detail": "..."}` with no `error` key, so every
 *  `res.error ?? "Failed"` on this screen showed the fallback word where the
 *  server had written the sentence saying what to fix. Normalised ONCE here
 *  rather than at each call site, through lib/api's `errorMessage`, which also
 *  reads a 422's array of messages. */
export async function apiFetch(path: string, opts?: RequestInit) {
  const { supabase } = await import("@/lib/supabase/client");
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${BASE}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

export const paise = formatWhole;

export interface Snapshot {
  id: string;
  version: number;
  regime: string;
  financial_year: string;
  taxable_income_paise: number;
  tax_liability_paise: number;
  net_payable_paise: number;
  is_refund: boolean;
  status: string;
  created_at: string;
}

export interface Disallowance {
  id: string;
  section: string;
  description: string;
  amount_paise: number;
  status: string;
  auto_detected: boolean;
}

export interface ComputeResult {
  income: { taxable_income_paise: number; rounding_note?: string };
  tax: { total_tax_paise: number; rebate_87a_paise: number; surcharge_paise?: number; surcharge_basis?: string };
  payable: { net_payable_paise: number; is_refund: boolean; rounding_note?: string; relief_90_90a_paise?: number; relief_91_paise?: number;
             startup_esop_tax_deferred_paise?: number; startup_esop_tax_due_now_paise?: number };
  /** An eligible start-up's shares: the two figures for the tax on them and the server's sentence. {} where there are none. */
  startup_esop?: unknown;
  warnings: string[];
  validation_errors?: string[];
  /** Where each loss went: the year's own (s.71), then the ones brought forward (IT-10, POST-A-074). */
  current_year?: CurrentYearSetOff;
  brought_forward?: BroughtForwardSetOff;
  /** WHO was assessed, and on what basis. A firm, an LLP and a company are
   *  each taxed differently from an individual and from each other; until
   *  IT-01 this screen ran individual slabs for every client, so a Private
   *  Limited company's profit was taxed nil to Rs 4 lakh with a Rs 60,000
   *  s.87A rebate against the 22%/25%/30% it actually owes. */
  assessee?: {
    kind: string;
    rate_percent: number;
    /** The year the 25%/30% turnover test looks at — two back, never the year
     *  being taxed. */
    turnover_reference_fy: string | null;
    workings: string[];
    /** False for a HUF, an AOP, a BOI and every entity — s.87A reaches only a
     *  resident individual. Absent from an older backend, which reads as the
     *  rebate line being shown as it always was. */
    rebate_87a_applies?: boolean;
    /** s.167B, for an AOP or a BOI: "maximum_marginal_rate" or "slab". */
    basis?: string;
    /** What the basis leaves out, named. */
    caveats?: string[];
  };
  /** s.115JB / s.115JC and the s.115JAA credit brought forward (POST-A-637): the server's, drawn by MinimumTaxAnswer. */
  minimum_tax?: MinimumTaxAnswerData;
  /** The capital-gains working, section by section.
   *
   *  The engine has computed `basic_exemption_absorbed_paise` and a per-bucket
   *  explanation since IT-08, documented as existing "so a CA can see WHICH
   *  gain the exemption was set against" — and a grep across the routers and
   *  the whole frontend found no reader. So this screen showed ₹20,800 of tax
   *  on a ₹5,00,000 STCG and nothing about the ₹4,00,000 that vanished.
   *
   *  The allocation is a CHOICE: the provisos to §111A(1), §112(1)(a)(ii) and
   *  §112A(2) fix no order between the three, and the engine takes the highest
   *  rate first because that is most beneficial to the assessee. A reader is
   *  entitled to check that, and cannot from a total. */
  capital_gains?: {
    lines: {
      section: string;
      gross_paise: number;
      exempt_paise: number;
      absorbed_paise: number;
      charged_paise: number;
      rate_percent: number;
      tax_paise: number;
    }[];
    tax_paise: number;
    basic_exemption_absorbed_paise: number;
    basic_exemption_absorption: string[];
  };
  deductions?: ChapterViaDeductions & { s80p_paise?: number };
  /** The 30% on a trust's specified income and anonymous donations (POST-C-104). */
  trust?: { tax_at_30_paise: number };
  /** §10 income, echoed. The field on this form was live, sent, accepted and
   *  then read by nothing — the tax is right without it (§10 income is not
   *  part of total income) but a CA typed a figure that changed nothing and
   *  nothing said so. */
  exempt_income?: { reported_paise: number; note: string };
  // The year whose rates were ACTUALLY applied, and whether they are
  // confirmed against the Finance Act. The backend has always returned both;
  // this screen used to discard them, which is how a computation at another
  // year's rates could reach a CA looking entirely normal.
  fy: string;
  rates_verified: boolean;
}

/** A loss record as the list draws it; the assessment fields are `AssessedLoss`'s (POST-A-367, migration 856). */
export type BFLoss = AssessedLoss & { original_amount_paise: number; remaining_amount_paise: number; expiry_assessment_year: string | null };
