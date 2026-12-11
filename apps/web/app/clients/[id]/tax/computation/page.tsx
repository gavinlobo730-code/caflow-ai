"use client";

import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import AisComputationLinesPanel from "@/components/tax/AisComputationLines";
import HousePropertyWorksheet from "@/components/tax/HousePropertyWorksheet";
import SalaryWorksheet from "@/components/tax/SalaryWorksheet";
import { useEffect, useRef, useState, useCallback } from "react";
import { Plus, Loader2, ChevronDown, ChevronUp, AlertTriangle, CheckCircle, Save } from "lucide-react";
import { formatWhole } from "@/lib/money/format";
import { LossUses, type LossUsesState } from "@/components/tax/LossUses";
import { LossHandEntryModal } from "@/components/tax/LossHandEntryModal";
import { lossUsesOf, type LossUse, type LossUsesView } from "@/lib/tax/lossUses";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { usePermissions } from "@/lib/auth/AuthContext";
import { assessmentYearFor } from "@/lib/dates/periods";
import { formatDate } from "@/lib/dates/format";
import { errorMessage } from "@/lib/api";
import RegimeElectionPanel from "@/components/tax/RegimeElectionPanel";
import { YearPicker } from "@/components/ui/year-picker";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { toast } from "@/components/ui/use-toast";
import { EmptyState } from "@/components/ui/states";
import Link from "next/link";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";

// WHAT THE PAYABLE FIGURE IS CALLED. The engine sets payable.net_payable_paise
// to total_tax_paise - tds_and_advance_paise (domain/income_tax/itr_engine.py):
// the tax less TDS and advance tax already paid, and nothing else. It carries
// no §234A/B/C interest and no §234F fee, which are worked on the Advance Tax
// screen, so a bare "Net Payable" reads as what the client pays with the return
// and is short by exactly those (IT-13). Every place this figure is shown uses
// these two labels; the figure itself is unchanged.
const PAYABLE_LABEL = "Net payable, before interest and fee";
const REFUND_LABEL = "Refund, before interest";

const BASE =process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// The years this build can actually compute are the server's to state — see
// GET /api/income-tax/financial-years. Hard-coding them here is what let the
// picker offer FY 2023-24 and FY 2024-25, which the engine has no rates for
// and silently computed at the current year's instead.
interface SupportedFY { fy: string; verified: boolean }

/** What GET /api/form-26as/claimable returns (IT-31).
 *
 *  FOUR figures, because the return has four lines: TDS is Schedule TDS, TCS
 *  is Schedule TCS under §206C(4), tax the client paid itself is Part C and
 *  its own line, and a refund already received is not a credit at all.
 *  Anything not booked FINAL at TRACES is `provisional_paise` and excluded —
 *  claiming an unmatched credit is what produces a §143(1) demand.
 *
 *  `available: false` is a NAMED absence, never a zero: nobody having
 *  uploaded 26AS and the client having no credit are opposite facts. */
interface ClaimableCredit {
  available: boolean;
  reason?: string;
  financial_year?: string;
  uploaded_at?: string | null;
  record_count?: number;
  tds_claimable_paise?: number;
  tcs_claimable_paise?: number;
  provisional_paise?: number;
  tax_paid_by_client_paise?: number;
  refund_already_received_paise?: number;
  by_deductor?: {
    deductor_name: string; deductor_tan: string | null; kind: string;
    claimable_paise: number; provisional_paise: number; entry_count: number;
  }[];
  caveats?: string[];
  basis?: string;
}
const SECTION_OPTIONS = ["40A(3)", "43B_pf", "43B_gst", "43B_bonus", "43B_leave", "other"];

/** What a snapshot's `regime` means, in words.
 *
 *  This screen used to render `regime === "new" ? "New Regime" : "Old Regime"`,
 *  which is s.115BAC's election — an INDIVIDUAL or HUF question. A company's
 *  choice is s.115BAA / s.115BAB and a firm has no election at all, so every
 *  entity snapshot read "Old Regime", a label with no statute behind it. */
function regimeLabel(regime: string | null | undefined): string {
  switch (regime) {
    case "new": return "New Regime";
    case "old": return "Old Regime";
    case "normal": return "Company — normal rates";
    case "115BAA": return "Company — §115BAA";
    case "115BAB": return "Company — §115BAB";
    case "firm": return "Firm — flat 30%";
    case "llp": return "LLP — flat 30%";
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
async function apiFetch(path: string, opts?: RequestInit) {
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

const paise = formatWhole;

interface Snapshot {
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

interface Disallowance {
  id: string;
  section: string;
  description: string;
  amount_paise: number;
  status: string;
  auto_detected: boolean;
}

interface ComputeResult {
  income: { taxable_income_paise: number };
  tax: { total_tax_paise: number; rebate_87a_paise: number };
  payable: { net_payable_paise: number; is_refund: boolean };
  warnings: string[];
  validation_errors?: string[];
  /** IT-10. What the brought-forward losses actually relieved, and the working
   *  behind it. A total with no breakdown is not checkable, and a loss the
   *  statute would not let through has to be visibly NOT set off rather than
   *  quietly absent — §71(3) and §74 deny a capital loss any relief against
   *  salary, business or other income, and a CA has to be able to see that
   *  the engine agreed. */
  brought_forward?: {
    set_off_paise: number;
    lines: {
      loss_type: string;
      section: string;
      offered_paise: number;
      set_off_paise: number;
      carried_forward_paise: number;
      against: string[];
      reasons: string[];
      /** The record this figure came from, when it came from one (POST-A-073). */
      loss_id?: string | null;
    }[];
    /** A loss whose offered figure the SERVER took from its record and not from
     *  the figure this screen sent, with the server's own sentence. Empty when
     *  every figure was as sent. */
    offered_from_record?: { loss_id: string; sent_paise: number; offered_paise: number; note: string }[];
  };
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
  /** s.115JB (a company) / s.115JC (a firm or LLP). `credit_paise` is the
   *  point: s.115JAA and s.115JD carry the excess forward for fifteen
   *  assessment years, and charging the floor without recording the credit
   *  turns a timing difference into a permanent cost. */
  minimum_tax?: {
    section: string;
    applies: boolean;
    minimum_tax_paise: number;
    applied: boolean;
    credit_paise: number;
    credit_expires_after_ay: number | null;
    reasons: string[];
  };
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
  /** IT-32. Chapter VI-A, one line per section — what was claimed, what was
   *  allowed and what limited it. This is the audit trail
   *  `other_deductions_paise` could never carry: one unlabelled figure added
   *  with no ceiling and no section attribution, on exactly the deductions an
   *  assessing officer asks about. The per-line `restricted_paise` is the part
   *  the section did NOT allow, which no total can show. */
  deductions?: {
    chapter_vi_a_paise?: number;
    chapter_vi_a_lines?: {
      section: string;
      label: string;
      claimed_paise: number;
      allowed_paise: number;
      restricted_paise: number;
      basis: string;
      caveats: string[];
    }[];
  };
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

/** One §80G donation as the form holds it. Every field is a fact about the
 *  DONEE, not a preference: §80G's four categories are the product of the
 *  percentage and whether the qualifying limit applies, and §80G(5D) bars a
 *  cash donation over ₹2,000 outright. `paidInCash` is tri-state — "" is "the
 *  CA did not say", which the engine allows with a warning, because a zero for
 *  "paid by cheque" and a zero for "nobody stated the mode" are not the same
 *  answer. */
interface DonationRow {
  description: string;
  amount: string;
  pct: number;
  subjectToLimit: boolean;
  paidInCash: "" | "yes" | "no";
}

/** What POST /api/income-tax/presumptive/{scheme} answers. `workings` is the
 *  point: a presumptive figure is a statutory computation on the turnover, not
 *  a number a CA types, and it has to be checkable. */
interface PresumptiveResult {
  section: string;
  eligible: boolean;
  presumptive_income_paise: number;
  /** What will actually be taken as the business income: the deemed figure,
   *  or a higher one the assessee declared, or ZERO where the scheme is
   *  refused — `PresumptiveResult` sets it to 0 when `eligible` is false, so
   *  it must never be read without checking that flag. */
  declared_income_paise: number;
  turnover_limit_paise: number;
  enhanced_limit_applied: boolean;
  reasons: string[];
  workings: string[];
}

interface LossTypeRule {
  loss_type: string;
  section: string;
  /** Assessment years the loss may be carried into. null where no section
   *  fixes a period, which is `other` — the head is not identified. */
  years: number | null;
  note: string;
}

interface BFLoss {
  id: string;
  assessment_year: string;
  loss_type: string;
  original_amount_paise: number;
  remaining_amount_paise: number;
  expiry_assessment_year: string;
}

export default function TaxComputationPage() {
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite
  // serves the pre-rendered "_placeholder" HTML for every real client URL, so
  // useParams().id was the literal string "_placeholder" — the load below bailed
  // on its own guard and the workspace rendered permanently empty, while Compute
  // and Add Disallowance posted "_placeholder" as client_id. useClientNav reads
  // the real UUID out of window.location.
  const { clientId } = useClientNav();

  const [fyOptions, setFyOptions] = useState<SupportedFY[]>([]);
  const [fy, setFy] = useState("");
  // DERIVED, NEVER CHOSEN. IT Act §2(9) with §3: the assessment year is the
  // financial year plus one. This was a second, independent picker, so a CA
  // could save a FY 2025-26 snapshot stamped AY 2027-28 — and the engine's
  // `assessment_year_end` was read off it. The server now refuses a mismatch.
  const ay = fy ? assessmentYearFor(fy) : "";
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [disallowances, setDisallowances] = useState<Disallowance[]>([]);
  const [bfLosses, setBfLosses] = useState<BFLoss[]>([]);
  // IT-10's other half. `brought_forward_losses` was READ by this screen and
  // written by nothing — POST /api/itr/bf-losses has existed all along with no
  // caller — so the panel below said "No carried-forward losses recorded" for
  // every client for ever, while the engine that sets them off under §72, §73,
  // §74 and §71B sat behind it fully built. §72 carries a business loss eight
  // assessment years; letting it lapse because there was nowhere to type it is
  // relief the client never gets back.
  // A DISALLOWANCE IS RECORDED `pending` AND ONLY AN `accepted` ONE REACHES
  // THE COMPUTATION — the filter a few hundred lines below says so, and its
  // own comment records that this total "used to be computed after the compute
  // call ... so accepting a disallowance changed the tax by exactly ₹0". That
  // fix moved the filter to the right side of the call and left the state it
  // filters on unreachable: PATCH /api/itr/disallowances/{id}/status had no
  // caller, so nothing could ever be accepted. Every §40A(3) cash disallowance
  // and every §43B unpaid liability a CA recorded sat amber and was silently
  // left out of the return — and §40A(3) ADDS to income, so the tax came out
  // too low.
  const { can } = usePermissions();
  const [statusBusy, setStatusBusy] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [lossTypes, setLossTypes] = useState<LossTypeRule[]>([]);
  const [lossNotModelled, setLossNotModelled] = useState<{ what: string; why: string }[]>([]);
  const [showAddLoss, setShowAddLoss] = useState(false);
  const [lossForm, setLossForm] = useState({ assessment_year: "", loss_type: "", amount: "", expiry: "" });
  const [savingLoss, setSavingLoss] = useState(false);
  const [lossError, setLossError] = useState<string | null>(null);
  // Where each loss went (POST-A-368): the server's per-record uses, read apart from the loss list so a failure to read them says so
  // and never reads as "no use". `clientShown` is the client the screen is on NOW and `lossUsesSeq` numbers the reads: an answer is drawn
  // only if it is the newest read AND for the client still shown, and a read started by a closure of an earlier render (a loss saved,
  // then the CA moved to another client) never starts at all, so it cannot point the guard back at the client the screen has left.
  const [lossUses, setLossUses] = useState<{ state: LossUsesState; byId: Record<string, LossUsesView> }>({ state: "loading", byId: {} });
  const clientShown = useRef<string | null>(null);
  const lossUsesSeq = useRef(0);
  // A correction made by hand (POST-A-368, items 2 and 3): which loss it is for and whether a year is being recorded or one use taken back.
  // The server decides every refusal; `handError` is its sentence as written.
  const [handEdit, setHandEdit] = useState<{ loss: BFLoss; take?: LossUse; takeHand?: { entry_id: string; amount_paise: number } } | null>(null);
  const [handBusy, setHandBusy] = useState(false);
  const [handError, setHandError] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<string | null>("overview");

  // The client's own entity type, read from the client record and passed
  // through UNINTERPRETED. Deciding that 'Private Limited' is a company and
  // 'Proprietorship' is an individual is statutory knowledge and lives in
  // apps/api — CLAUDE.md, "zero business logic in the frontend".
  const [entityType, setEntityType] = useState<string | null>(null);
  // WHICH ASSESSEE that entity type makes them, answered by the server. The
  // mapping is statutory — a proprietorship is an individual, a trust is
  // refused — so this screen asks rather than deciding.
  const [assesseeKind, setAssesseeKind] = useState<string | null>(null);
  const [assesseeRefusal, setAssesseeRefusal] = useState<string | null>(null);
  const isEntity = assesseeKind === "firm" || assesseeKind === "llp"
                   || assesseeKind === "domestic_company";
  const isCompany = assesseeKind === "domestic_company";
  // Whether the entity type carries business income BY DEFINITION (a
  // Proprietorship, Partnership or LLP) — answered by the SAME
  // /api/income-tax/assessee-kind call below, never decided here: a
  // Proprietorship maps to the "individual" assessee kind, the same bucket a
  // purely salaried individual falls into, so assesseeKind alone cannot tell
  // the two apart, and re-deriving the entity-type mapping in this file is
  // exactly the statutory judgment CLAUDE.md keeps out of the frontend. Used
  // so the §115BAC(6)/Form 10-IEA panel below reflects reality before any
  // figure is typed — it used to show "no Form 10-IEA needed" for a
  // Proprietorship until the CA manually entered a nonzero business-income
  // figure. `isEntity` above already routes a Partnership/LLP to the flat-rate
  // branch with no election, so only the Proprietorship case is reachable at
  // this panel today.
  const [entityImpliesBusinessIncome, setEntityImpliesBusinessIncome] = useState(false);
  // A HUF, an AOP and a BOI take the slab path WITHOUT an individual's reliefs
  // (TDS-INCOME-TAX-16). The server serves which reliefs this assessee does not
  // get, by key, from the same assessee-kind call, so the boxes it would refuse
  // are hidden rather than offered and answered with an error afterwards. This
  // screen holds no section and no list: it asks whether a key is in the answer.
  const [unavailableReliefs, setUnavailableReliefs] = useState<string[]>([]);
  const offers = (relief: string) => !unavailableReliefs.includes(relief);
  const [basisNote, setBasisNote] = useState<string | null>(null);
  // §167B asks two things about an AOP or BOI's MEMBERS, which no record holds.
  // Each is a tri-state — unanswered, yes, no — and an unanswered one is sent
  // as null, which the server refuses for these two assessees rather than
  // assuming (domain/income_tax/aop_boi.py).
  const [asksAboutMembers, setAsksAboutMembers] = useState(false);
  const [aopShares, setAopShares] = useState<"" | "yes" | "no">("");
  const [aopMemberOver, setAopMemberOver] = useState<"" | "yes" | "no">("");
  const triState = (v: "" | "yes" | "no"): boolean | null =>
    v === "" ? null : v === "yes";

  // Computation inputs
  const [regime, setRegime] = useState("new");
  // Company only: s.115BAA (22%) and s.115BAB (15%) are elections whose
  // surcharge is a flat 10% whatever the income.
  const [companyRegime, setCompanyRegime] = useState("normal");
  const [turnoverRefYear, setTurnoverRefYear] = useState("");
  const [bookProfit, setBookProfit] = useState("");
  const [claimedSpecifiedDeduction, setClaimedSpecifiedDeduction] = useState(false);
  const [salary, setSalary] = useState("");
  const [businessIncome, setBusinessIncome] = useState("");
  const [otherIncome, setOtherIncome] = useState("");
  const [tds, setTds] = useState("");
  const [advanceTax, setAdvanceTax] = useState("");
  // IT-31 — what Form 26AS actually supports, so the CA stops retyping a
  // figure they have just reconciled. `tdsTouched` is why the prefill is safe:
  // it fills an EMPTY box once and never overwrites a number somebody typed.
  const [claim, setClaim] = useState<ClaimableCredit | null>(null);
  const [tdsTouched, setTdsTouched] = useState(false);

  // IT-05. The endpoint has accepted every one of these since IT-01; this
  // screen sent six figures and nothing else, so an OLD-REGIME individual was
  // computed with zero Chapter VI-A relief — no 80C, no 80D, no house
  // property, no capital gains — and the number looked entirely reasonable.
  //
  // Held as TEXT and parsed with the one money parser at submit, never as
  // numbers: parseFloat("1,25,000") is 1, and this is exactly where an Indian
  // amount is typed with Indian grouping.
  const [housePropertyIncome, setHousePropertyIncome] = useState("");
  const [stcg, setStcg] = useState("");
  const [ltcgEquity, setLtcgEquity] = useState("");
  const [ltcgOther, setLtcgOther] = useState("");
  const [exemptIncome, setExemptIncome] = useState("");
  const [s80cTotal, setS80cTotal] = useState("");
  const [s80dSelf, setS80dSelf] = useState("");
  const [s80dSelfSenior, setS80dSelfSenior] = useState(false);
  const [s80dParents, setS80dParents] = useState("");
  const [s80dParentsSenior, setS80dParentsSenior] = useState(false);
  const [savingsInterest80tta, setSavingsInterest80tta] = useState("");
  const [homeLoanInterest24b, setHomeLoanInterest24b] = useState("");
  const [otherDeductions, setOtherDeductions] = useState("");
  // IT-32 — Chapter VI-A, SECTION BY SECTION. These used to be typed into
  // "Other deductions", one unlabelled figure the engine added with no ceiling
  // and no section attribution: exactly the deductions an assessing officer
  // asks about. `domain/income_tax/chapter_vi_a.py` holds every limit and the
  // server applies them; nothing here caps anything.
  const [s80eInterest, setS80eInterest] = useState("");
  const [s80eYear, setS80eYear] = useState("");
  const [housingExtraInterest, setHousingExtraInterest] = useState("");
  // §80EE and §80EEA are shut windows keyed on the SANCTION date, which fixes
  // the section for the life of the loan. Their limits differ by ₹1,00,000, so
  // the server allows NOTHING where no date is given rather than assuming one.
  const [housingSanctionedOn, setHousingSanctionedOn] = useState("");
  // This date alone decides which section applies, and text that is not a date read as "not given", so a loan was quietly treated as
  // having no sanction date: the date's own sentence stops the computation instead (frontend_ux-19).
  const sanctionDates = useDateProblems();
  const [hasDisabledDependant, setHasDisabledDependant] = useState(false);
  const [dependantDisabilitySevere, setDependantDisabilitySevere] = useState(false);
  const [assesseeIsDisabled, setAssesseeIsDisabled] = useState(false);
  const [assesseeDisabilitySevere, setAssesseeDisabilitySevere] = useState(false);
  const [diseaseSpend, setDiseaseSpend] = useState("");
  const [diseaseReimbursed, setDiseaseReimbursed] = useState("");
  const [patientIsSenior, setPatientIsSenior] = useState(false);
  const [s80ggRent, setS80ggRent] = useState("");

  // IT-05, the five the endpoint accepts and this screen still did not send.
  //
  // RESIDENCE IS NOT A DEDUCTION and is not gated on the regime. It decides
  // whether an unused basic exemption may be set against a capital gain —
  // the provisos to §111A(1), §112(1)(a)(ii) and §112A(2) reach a RESIDENT
  // individual only — so `is_resident` defaulting to true with no control
  // silently granted a non-resident an absorption the statute does not.
  const [isResident, setIsResident] = useState(true);
  // §10(13A) with Rule 2A. Old regime only: §115BAC(2)(i) withdraws it.
  const [hraBasic, setHraBasic] = useState("");
  const [hraReceived, setHraReceived] = useState("");
  const [hraRent, setHraRent] = useState("");
  const [hraMetro, setHraMetro] = useState(false);
  // §80CCD(1B) — the assessee's own NPS, ₹50,000 over and above §80C.
  const [nps80ccd1b, setNps80ccd1b] = useState("");
  // §80CCD(2) — the EMPLOYER's contribution, and the one Chapter VI-A head
  // §115BAC(2) leaves standing, so it is offered under both regimes.
  const [employerNps, setEmployerNps] = useState("");
  const [isGovtEmployee, setIsGovtEmployee] = useState(false);
  const [nps80ccd2Salary, setNps80ccd2Salary] = useState("");
  const [donations, setDonations] = useState<DonationRow[]>([]);

  // IT-16. §44AD / §44ADA / §44AE. The figure is COMPUTED by the server from
  // the turnover — 8%, 6% on the banked part, 50%, or the per-tonne rate — and
  // it REPLACES business income and every disallowance in the computation
  // (§44AD(2), §44ADA(3), §44AE(6) each deem the deductions already allowed).
  // So it is not a box a CA types into: they give the turnover, the server
  // says what the section deems, and the working comes back with it.
  const [presumptiveScheme, setPresumptiveScheme] = useState("");
  const [presTurnover, setPresTurnover] = useState("");
  const [presDigital, setPresDigital] = useState("");
  const [presCash, setPresCash] = useState("");
  const [presGross, setPresGross] = useState("");
  const [presDeclared, setPresDeclared] = useState("");
  const [presVehicles, setPresVehicles] = useState<{ weight: string; months: string }[]>([]);
  const [presResult, setPresResult] = useState<PresumptiveResult | null>(null);
  const [presError, setPresError] = useState<string | null>(null);
  const [presComputing, setPresComputing] = useState(false);

  const [isSenior, setIsSenior] = useState(false);
  const [isVerySenior, setIsVerySenior] = useState(false);
  const [computing, setComputing] = useState(false);
  const [computeResult, setComputeResult] = useState<ComputeResult | null>(null);
  const [computeError, setComputeError] = useState<string | null>(null);
  // A computation that worked and a snapshot that was refused are two facts,
  // so they are two messages: the figures below are right, the record is not.
  const [snapshotError, setSnapshotError] = useState<string | null>(null);

  // Disallowance form
  const [showDisallForm, setShowDisallForm] = useState(false);
  const [disallSection, setDisallSection] = useState("40A(3)");
  const [disallDesc, setDisallDesc] = useState("");
  const [disallAmount, setDisallAmount] = useState("");
  const [savingDisall, setSavingDisall] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = computing || savingDisall || presComputing || savingLoss;

  // Distinguishes "fetch failed" from "nothing recorded yet" — a masked
  // failure previously rendered the whole workspace (snapshots,
  // disallowances, brought-forward losses) as fully empty with no
  // indication anything went wrong.
  const [loadError, setLoadError] = useState<string | null>(null);
  /** IT-30. `POST /api/itr/snapshots/{id}/review` has existed since the
   *  workspace was built and NOTHING called it, so every snapshot's status was
   *  permanently "draft" — while this very panel already rendered a green tick
   *  for "reviewed", a state it had no way to reach. A filing pins a snapshot
   *  (`itr_filings.computation_snapshot_id`) and the transition now refuses to
   *  move a filing out of draft while the computation it is built on has not
   *  been checked, so the button below is what unblocks the filing workflow. */
  const [reviewing, setReviewing] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);

  // THE VOCABULARY AND EVERY PERIOD ARE THE SERVER'S. §72(3) gives eight
  // assessment years, §73(4) gives a SPECULATION loss FOUR, §74(2) and §71B
  // eight — a hardcoded dropdown here is how four silently becomes eight.
  useEffect(() => {
    (async () => {
      const res = await apiFetch("/api/itr/loss-types");
      if (res?.success && res.data) {
        setLossTypes(res.data.types ?? []);
        setLossNotModelled(res.data.not_modelled ?? []);
      }
    })();
  }, []);

  const setDisallowanceStatus = async (id: string, status: "accepted" | "rejected") => {
    setStatusError(null);
    setStatusBusy(id);
    try {
      const res = await apiFetch(`/api/itr/disallowances/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      if (res?.success) await load();
      else setStatusError(res?.error ?? "The status was not changed.");
    } catch (e) {
      setStatusError(e instanceof Error ? e.message : "The status was not changed.");
    } finally {
      setStatusBusy(null);
    }
  };

  const saveLoss = async () => {
    setLossError(null);
    const paise = paiseFromRupeeInput(lossForm.amount);
    if (paise === null || paise <= 0) { setLossError("Enter the loss amount."); return; }
    if (!lossForm.assessment_year) { setLossError("Which assessment year was the loss computed in?"); return; }
    if (!lossForm.loss_type) { setLossError("Which head is the loss under?"); return; }
    setSavingLoss(true);
    try {
      // expiry_assessment_year is sent ONLY when the CA typed one. Left out,
      // the server derives it from the head's own section — and refuses rather
      // than guessing for `other`, whose head is not identified.
      const res = await apiFetch("/api/itr/bf-losses", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          assessment_year: lossForm.assessment_year,
          loss_type: lossForm.loss_type,
          original_amount_paise: paise,
          ...(lossForm.expiry ? { expiry_assessment_year: lossForm.expiry } : {}),
        }),
      });
      if (res?.success) {
        setShowAddLoss(false);
        setLossForm({ assessment_year: "", loss_type: "", amount: "", expiry: "" });
        await load();
        void loadLossUses();
      } else {
        setLossError(res?.error ?? "The loss was not recorded.");
      }
    } catch (e) {
      setLossError(e instanceof Error ? e.message : "The loss was not recorded.");
    } finally {
      setSavingLoss(false);
    }
  };

  const load = useCallback(async () => {
    // `fy` starts at "" and is only set once GET /api/income-tax/financial-years
    // resolves; the effect below fires on `[load]`, so without this check
    // `load()` ran once with an empty/invalid `financial_year=eq.` filter (two
    // wasted queries) and again the moment the real FY resolved changed
    // `load`'s identity — doubling every query on initial page load.
    if (!clientId || clientId === "_placeholder" || !fy) return;
    // Plain reads — routed directly to Supabase (RLS: firm_isolation) instead
    // of through the FastAPI backend, which cold-starts. Mirrors the exact
    // table/columns/filters/ordering of list_snapshots, list_disallowances,
    // and list_bf_losses in apps/api/domain/income_tax/computation_workspace.py.
    // The actual computation (POST /api/income-tax/compute) stays backend-routed.
    const supabase = getSupabaseClient();
    const [
      { data: snapsData, error: snapsErr },
      { data: disallData, error: disallErr },
      { data: lossData, error: lossErr },
      { data: clientRow },
    ] = await Promise.all([
      supabase
        .from("tax_computation_snapshots")
        .select("id, version, regime, financial_year, taxable_income_paise, tax_liability_paise, net_payable_paise, is_refund, status, created_at")
        .eq("client_id", clientId)
        .eq("financial_year", fy)
        .order("version", { ascending: false }),
      supabase
        .from("tax_disallowances")
        .select("id, section, description, amount_paise, status, auto_detected")
        .eq("client_id", clientId)
        .eq("financial_year", fy)
        .order("created_at", { ascending: false }),
      supabase
        .from("brought_forward_losses")
        .select("id, assessment_year, loss_type, original_amount_paise, remaining_amount_paise, expiry_assessment_year")
        .eq("client_id", clientId)
        .order("assessment_year"),
      // Which assessee this client IS. Not interpreted here — the raw value
      // goes to the endpoint, which maps it.
      supabase.from("clients").select("entity_type").eq("id", clientId).maybeSingle(),
    ]);
    const firstError = snapsErr ?? disallErr ?? lossErr;
    if (firstError) {
      setSnapshots([]);
      setDisallowances([]);
      setBfLosses([]);
      setLoadError(firstError.message || "Couldn't load the tax computation workspace.");
      return;
    }
    setSnapshots((snapsData as Snapshot[]) ?? []);
    setDisallowances((disallData as Disallowance[]) ?? []);
    setBfLosses((lossData as BFLoss[]) ?? []);
    setEntityType(((clientRow as { entity_type?: string } | null)?.entity_type) ?? null);
    setLoadError(null);
  }, [clientId, fy]);

  const loadLossUses = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    const asked = clientId;
    if (clientShown.current !== asked) return;
    const seq = ++lossUsesSeq.current;
    try {
      const res = await apiFetch(`/api/itr/bf-losses?client_id=${encodeURIComponent(asked)}`);
      if (seq !== lossUsesSeq.current || clientShown.current !== asked) return;
      const byId = res?.success ? lossUsesOf(res.data) : null;
      setLossUses(byId ? { state: "ready", byId } : { state: "failed", byId: {} });
    } catch {
      if (seq === lossUsesSeq.current && clientShown.current === asked) setLossUses({ state: "failed", byId: {} });
    }
  }, [clientId]);

  // Both corrections go through the server, which keeps the reason and what the record held in the audit log before it changes anything.
  // They return the promise so the dialog's shared button ignores a second click made in the same moment. The new uses are read again
  // after a write: the screen never works out what the record now holds.
  async function sendHandEdit(path: string, body: Record<string, unknown>) {
    if (!handEdit) return;
    setHandBusy(true);
    setHandError(null);
    try {
      const res = await apiFetch(path, { method: "POST", body: JSON.stringify(body) });
      if (!res?.success) {
        setHandError(res?.error ?? "The loss record was not changed.");
        return;
      }
      setHandEdit(null);
      toast({ title: res.data?.message ?? "The loss record was changed." });
      await load();
      void loadLossUses();
    } catch (e) {
      setHandError(e instanceof Error ? e.message : "The loss record was not changed.");
    } finally {
      setHandBusy(false);
    }
  }

  const recordYearUse = (financialYear: string, amountPaise: number, reason: string) =>
    handEdit
      ? sendHandEdit(`/api/itr/bf-losses/${encodeURIComponent(handEdit.loss.id)}/year-use`,
        { financial_year: financialYear, amount_paise: amountPaise, reason })
      : undefined;

  const takeBackUse = (reason: string) => {
    const entryId = handEdit?.take?.entry_id ?? handEdit?.takeHand?.entry_id;
    return handEdit && entryId
      ? sendHandEdit(`/api/itr/bf-losses/${encodeURIComponent(handEdit.loss.id)}/uses/${encodeURIComponent(entryId)}/take-back`, { reason })
      : undefined;
  };

  async function markSnapshotReviewed(snapshotId: string) {
    setReviewing(snapshotId);
    setReviewError(null);
    try {
      // Through the API, not PostgREST: the endpoint is rbac("income_tax",
      // "approve") — a review is an approval and not every role may make one —
      // and it writes the client timeline entry. A browser write would do
      // neither.
      const res = await apiFetch(`/api/itr/snapshots/${snapshotId}/review`, {
        method: "POST",
      });
      if (!res.success) throw new Error(res.error ?? "Could not mark the computation reviewed.");
      await load();
    } catch (e) {
      setReviewError(e instanceof Error ? e.message : "Could not mark the computation reviewed.");
    } finally {
      setReviewing(null);
    }
  }

  useEffect(() => { load(); }, [load]);
  useEffect(() => { clientShown.current = clientId; setLossUses({ state: "loading", byId: {} }); loadLossUses(); }, [clientId, loadLossUses]);

  // The entity type -> assessee mapping, from the server. A refusal (a trust, a
  // co-operative society, a blank entity type) is shown BEFORE the CA types a
  // figure, rather than as a 422 after they have.
  useEffect(() => {
    let cancelled = false;
    if (!entityType) {
      setAssesseeKind(null); setAssesseeRefusal(null);
      setEntityImpliesBusinessIncome(false);
      setUnavailableReliefs([]); setBasisNote(null); setAsksAboutMembers(false);
      return;
    }
    (async () => {
      try {
        const r = await apiFetch(
          `/api/income-tax/assessee-kind?entity_type=${encodeURIComponent(entityType)}`);
        if (cancelled || !r.success) return;
        setAssesseeKind(r.data?.kind ?? null);
        setAssesseeRefusal(r.data?.refusal ?? null);
        setEntityImpliesBusinessIncome(Boolean(r.data?.implies_business_income));
        setUnavailableReliefs(arrayOrEmpty<string>(r.data?.unavailable_reliefs));
        setBasisNote(typeof r.data?.basis_note === "string" ? r.data.basis_note : null);
        setAsksAboutMembers(Boolean(r.data?.asks_about_members));
      } catch {
        /* leave it unresolved; the compute call answers definitively anyway */
      }
    })();
    return () => { cancelled = true; };
  }, [entityType]);

  // WHAT 26AS SUPPORTS (IT-31). Rule 37BA(1) gives credit on the basis of the
  // deductor's own statement to the department, which is what 26AS reproduces
  // — so this is the claim and the books are the check on it. Until now the CA
  // ran the reconciliation on one tab, learned exactly which credits were
  // supported, and then retyped the total into this box by hand.
  //
  // The prefill fills an EMPTY field once. It never overwrites a typed figure:
  // the CA may know something 26AS does not yet show, and silently replacing
  // their number would be worse than not helping at all. Where the two differ,
  // the panel says so rather than resolving it.
  useEffect(() => {
    let cancelled = false;
    if (!clientId || !fy) { setClaim(null); return; }
    (async () => {
      try {
        const r = await apiFetch(
          `/api/form-26as/claimable?client_id=${encodeURIComponent(clientId)}`
          + `&financial_year=${encodeURIComponent(fy)}`);
        if (cancelled || !r.success) return;
        const c = r.data as ClaimableCredit;
        setClaim(c);
        if (c?.available) {
          setTds((prev) => (prev.trim() === "" && (c.tds_claimable_paise ?? 0) > 0
            ? String((c.tds_claimable_paise ?? 0) / 100) : prev));
          setAdvanceTax((prev) => (prev.trim() === "" && (c.tax_paid_by_client_paise ?? 0) > 0
            ? String((c.tax_paid_by_client_paise ?? 0) / 100) : prev));
        }
      } catch {
        /* no claim panel; the CA types the figure as before */
      }
    })();
    return () => { cancelled = true; };
  }, [clientId, fy]);

  // Which years this build can compute is the server's answer, not a constant
  // in this file. A failed probe leaves the picker empty rather than guessing:
  // an empty picker is visibly broken, whereas a wrong year computes silently.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await apiFetch("/api/income-tax/financial-years");
        if (cancelled || !r.success) return;
        const years = (r.data?.financial_years ?? []) as SupportedFY[];
        setFyOptions(years);
        setFy((prev) => prev || r.data?.current_fy || years[0]?.fy || "");
      } catch {
        /* picker stays empty; Compute is gated on fy below */
      }
    })();
    return () => { cancelled = true; };
  }, []);

  /** IT-16. Ask the server what the section deems, and keep its working.
   *
   *  Nothing here decides eligibility or a rate: §44AD's ceiling depends on
   *  how much of the turnover came through a bank, §44ADA's on the cash
   *  receipts, and §44AE's on each vehicle's gross weight and the months it
   *  was owned. Those are the endpoint's rules — this collects the facts. */
  async function handlePresumptive() {
    const amounts: [string, string][] =
      presumptiveScheme === "44ad"
        ? [["Turnover", presTurnover], ["Digital turnover", presDigital],
           ["Cash receipts", presCash], ["Declared income", presDeclared]]
        : presumptiveScheme === "44ada"
        ? [["Gross receipts", presGross], ["Cash receipts", presCash],
           ["Declared income", presDeclared]]
        : [["Declared income", presDeclared]];
    const bad = amounts.find(([, v]) => paiseFromRupeeInput(v || "0") === null);
    if (bad) {
      setPresError(`${bad[0]} must be an amount in rupees (commas only where an amount is usually grouped, as in 1,25,000).`);
      return;
    }
    if (presumptiveScheme === "44ae" && !presVehicles.length) {
      setPresError("Add at least one goods carriage — §44AE charges per vehicle "
                   + "per month, so there is nothing to compute without one.");
      return;
    }
    const badVehicle = presVehicles.find(
      v => !(Number(v.weight) > 0) || !(Number(v.months) >= 0 && Number(v.months) <= 12));
    if (badVehicle) {
      setPresError("Every carriage needs a gross weight in kilograms and the "
                   + "months owned, 0 to 12 — a part month counts as a whole one.");
      return;
    }
    setPresComputing(true);
    setPresError(null);
    const toP = (v: string) => paiseFromRupeeInput(v || "0") as number;
    const declared = presDeclared.trim() === "" ? null : toP(presDeclared);
    // §44AD and §44ADA each name the assessee they reach and each require a
    // resident; §44AE names no kind at all, so its request carries neither.
    const who = { assessee_kind: assesseeKind, is_resident: isResident };
    const body =
      presumptiveScheme === "44ad"
        ? { fy, ...who, turnover_paise: toP(presTurnover),
            digital_turnover_paise: toP(presDigital),
            cash_receipts_paise: toP(presCash), declared_income_paise: declared }
        : presumptiveScheme === "44ada"
        ? { fy, ...who, gross_receipts_paise: toP(presGross),
            cash_receipts_paise: toP(presCash), declared_income_paise: declared }
        : { fy,
            vehicles: presVehicles.map(v => ({
              gross_vehicle_weight_kg: Number(v.weight),
              months_owned: Number(v.months),
            })),
            declared_income_paise: declared };
    try {
      const r = await apiFetch(`/api/income-tax/presumptive/${presumptiveScheme}`, {
        method: "POST", body: JSON.stringify(body),
      });
      if (!r.success) throw new Error(r.error ?? "Could not compute the presumptive income.");
      setPresResult(objectWithLists<PresumptiveResult>(r.data, "reasons", "workings"));
    } catch (err) {
      setPresResult(null);
      setPresError(err instanceof Error ? err.message : "Could not compute the presumptive income.");
    } finally {
      setPresComputing(false);
    }
  }

  async function handleCompute() {
    // Every figure read exactly BEFORE anything is computed. These five are the
    // inputs to a tax computation: a gross salary read as ₹1 because it was
    // typed "12,00,000" would produce a return that is internally consistent
    // and completely wrong.
    // EVERY amount field, not the original five. toP() below casts the parser's
    // result `as number`, so an unvalidated field that the parser refuses
    // becomes NaN and reaches the server as null — the money-parser failure
    // this codebase has already fixed twice. House property is in the list
    // like the rest: the parser accepts a leading minus, which is what a loss
    // under that head is.
    const fields: [string, string][] = [
      ["Gross salary", salary], ["Business income", businessIncome],
      ["Other income", otherIncome], ["TDS deducted", tds],
      ["Advance tax paid", advanceTax],
      ["House property income", housePropertyIncome],
      ["Short-term capital gains", stcg],
      ["Long-term capital gains (equity)", ltcgEquity],
      ["Long-term capital gains (other)", ltcgOther],
      ["Exempt income", exemptIncome],
      ["Section 80C", s80cTotal],
      ["Section 80D — self and family", s80dSelf],
      ["Section 80D — parents", s80dParents],
      ["Savings interest (80TTA)", savingsInterest80tta],
      ["Home loan interest (24b)", homeLoanInterest24b],
      ["Other deductions", otherDeductions],
      // IT-32. In the list like the rest, for the reason stated above.
      ["Section 80E — education loan interest", s80eInterest],
      ["Section 80EE/80EEA — additional housing interest", housingExtraInterest],
      ["Section 80DDB — treatment spend", diseaseSpend],
      ["Section 80DDB — reimbursed", diseaseReimbursed],
      ["Section 80GG — rent paid", s80ggRent],
      // IT-05. In the list like the rest: toP() casts the parser's answer
      // `as number`, so a field left out of this check reaches the server as
      // null the moment somebody types an amount the way Indians write one.
      ["HRA — basic salary", hraBasic],
      ["HRA received", hraReceived],
      ["Rent paid", hraRent],
      ["Section 80CCD(1B) — NPS", nps80ccd1b],
      ["Section 80CCD(2) — employer NPS", employerNps],
      ["Salary for the 80CCD(2) ceiling", nps80ccd2Salary],
      ...donations.map((d, i): [string, string] =>
        [`Donation ${i + 1}${d.description ? ` (${d.description})` : ""}`, d.amount]),
    ];
    const bad = fields.find(([, v]) => paiseFromRupeeInput(v || "0") === null);
    if (bad) {
      setComputeError(`${bad[0]} must be an amount in rupees, e.g. 1200000 or `
                      + "1200000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    // The box is hidden where the server does not offer the relief, and a hidden box is not asked.
    if (offers("s80ee") && sanctionDates.first) { sanctionDates.refuseWith(setComputeError); return; }
    setComputing(true);
    setComputeError(null);
    setSnapshotError(null);
    const toP = (v: string) => paiseFromRupeeInput(v || "0") as number;
    // Accepted disallowances are an ADD-BACK to business income, so they have
    // to reach the computation — not merely the snapshot. This total used to be
    // computed after the compute call and saved alongside a figure it had not
    // influenced, so accepting a disallowance changed the tax by exactly ₹0.
    const totalDisall = disallowances
      .filter(d => d.status === "accepted")
      .reduce((s, d) => s + d.amount_paise, 0);
    try {
      // 1. Compute tax
      const computeRes = await apiFetch("/api/income-tax/compute", {
        method: "POST",
        body: JSON.stringify({
          fy,
          gross_salary_paise: toP(salary),
          business_income_paise: toP(businessIncome),
          disallowances_paise: totalDisall,
          other_income_paise: toP(otherIncome),
          tds_deducted_paise: toP(tds),
          advance_tax_paid_paise: toP(advanceTax),
          use_new_regime: regime === "new",

          // IT-05 — the heads and deductions the endpoint has always accepted.
          house_property_income_paise: toP(housePropertyIncome),
          capital_gains_stcg_paise: toP(stcg),
          capital_gains_ltcg_paise: toP(ltcgEquity),
          capital_gains_ltcg_other_paise: toP(ltcgOther),
          exempt_income_paise: toP(exemptIncome),
          is_senior_citizen: isSenior,
          is_very_senior_citizen: isVerySenior,
          // s.167B's two questions, for an AOP or a BOI only. Null where
          // unanswered — the server refuses that rather than assuming.
          ...(asksAboutMembers ? {
            aop_shares_determinate: triState(aopShares),
            aop_any_member_over_exemption: triState(aopMemberOver),
          } : {}),
          // 80C is collected as one figure rather than nine: the sub-limits
          // are all inside the same ₹1,50,000 ceiling, and asking a CA to
          // split a total they already know adds keystrokes without changing
          // the answer. The engine's per-instrument fields stay available to
          // any caller that has the split.
          s80c: { ppf_paise: toP(s80cTotal) },
          s80d: {
            self_family_premium_paise: toP(s80dSelf),
            self_family_is_senior: s80dSelfSenior,
            parents_premium_paise: toP(s80dParents),
            parents_is_senior: s80dParentsSenior,
          },
          savings_interest_80tta_paise: toP(savingsInterest80tta),
          home_loan_interest_24b_paise: toP(homeLoanInterest24b),
          other_deductions_paise: toP(otherDeductions),

          // IT-32. Sent as CLAIMS, never as allowances: every ceiling, window
          // and flat amount is the server's, and the answer comes back as one
          // line per section saying what limited it. §80GG's own `receives_hra`
          // is derived from the HRA box rather than asked twice — the section
          // reaches only an assessee who receives none, and two controls for
          // one fact is how they come to disagree.
          chapter_vi_a: {
            education_loan_interest_paise: toP(s80eInterest),
            education_loan_year:
              s80eYear.trim() === "" ? null : Number(s80eYear),
            housing_loan_extra_interest_paise: toP(housingExtraInterest),
            housing_loan_sanctioned_on:
              housingSanctionedOn.trim() === "" ? null : housingSanctionedOn,
            has_disabled_dependant: hasDisabledDependant,
            dependant_disability_is_severe: dependantDisabilitySevere,
            assessee_is_disabled: assesseeIsDisabled,
            assessee_disability_is_severe: assesseeDisabilitySevere,
            specified_disease_spend_paise: toP(diseaseSpend),
            specified_disease_reimbursed_paise: toP(diseaseReimbursed),
            patient_is_senior: patientIsSenior,
            rent_paid_paise: toP(s80ggRent),
            receives_hra: (paiseFromRupeeInput(hraReceived || "0") ?? 0) > 0,
          },

          // IT-05. Sent under BOTH regimes and left to the server to allow or
          // withdraw: §115BAC(2) is a statutory list, and a screen that
          // decided which of these survives would be a second copy of it.
          is_resident: isResident,
          hra: {
            basic_salary_paise: toP(hraBasic),
            hra_received_paise: toP(hraReceived),
            rent_paid_paise: toP(hraRent),
            is_metro: hraMetro,
          },
          nps_80ccd1b_paise: toP(nps80ccd1b),
          employer_nps_80ccd2_paise: toP(employerNps),
          is_government_employee: isGovtEmployee,
          // Blank means "use the salary already given". §80CCD(2)'s ceiling is
          // a percentage of BASIC + DA, which is not the gross, so a client
          // whose gross carries allowances needs the base stated separately.
          salary_for_80ccd2_paise:
            nps80ccd2Salary.trim() === "" ? null : toP(nps80ccd2Salary),
          donations_80g: donations
            .filter(d => (paiseFromRupeeInput(d.amount || "0") ?? 0) > 0)
            .map(d => ({
              description: d.description,
              amount_paise: toP(d.amount),
              deduction_pct: d.pct,
              subject_to_qualifying_limit: d.subjectToLimit,
              // "" is not false. The engine treats null as "unstated" and warns,
              // which is the honest answer where nobody recorded the mode.
              paid_in_cash: d.paidInCash === "" ? null : d.paidInCash === "yes",
            })),

          // IT-16. Only what the server computed, never a typed figure — and
          // only while the scheme is still selected, so clearing the picker
          // clears the deeming with it.
          presumptive_income_paise:
            presumptiveScheme && presResult?.eligible
              ? presResult.presumptive_income_paise
              : null,

          // IT-10 — the losses this screen has always LOADED and never sent.
          // Each goes with its RECORD'S ID (POST-A-073): the server reads the
          // record and offers what that record says THIS year may use, which is
          // not always what is left, because a return already filed for this
          // very year has used part of it and a revised return must be offered
          // that part back. So every loss ever recorded is sent, a fully used
          // one included, and `amount_paise` is only what this screen holds.
          // Which head each one may reach is the server's decision
          // (§72/§73/§71B/§74), and its working comes back in `brought_forward`.
          // The client goes with them: the server accepts a recorded loss only for the client being computed.
          client_id: clientId,
          brought_forward_losses: bfLosses
            .filter(l => (l.original_amount_paise ?? 0) > 0)
            .map(l => ({
              id: l.id,
              loss_type: l.loss_type,
              amount_paise: l.remaining_amount_paise,
              assessment_year: l.assessment_year,
              expiry_assessment_year: l.expiry_assessment_year,
            })),
          // The raw client entity type. The endpoint maps it, refuses a trust
          // or a co-operative society by name, and computes the flat entity
          // rate where one applies.
          entity_type: entityType,
          company_regime: companyRegime,
          turnover_in_reference_year_paise:
            turnoverRefYear.trim() === "" ? null : toP(turnoverRefYear),
          book_profit_paise: bookProfit.trim() === "" ? null : toP(bookProfit),
          claimed_specified_deduction: claimedSpecifiedDeduction,
          assessment_year_end: Number(ay.slice(0, 4)) + 1,
        }),
      });
      if (!computeRes.success) throw new Error(computeRes.error ?? "Computation failed");
      // A refused input is not a computation. The engine returns the reasons
      // with every figure at zero, and showing a zero tax beside them would be
      // worse than showing nothing.
      const refusals = (computeRes.data?.validation_errors ?? []) as string[];
      if (refusals.length) {
        setComputeResult(null);
        setComputeError(refusals.join(" "));
        return;
      }
      setComputeResult(objectWithLists<ComputeResult>(computeRes.data, "warnings"));

      // 2. Save snapshot
      //
      // ITS RESULT IS READ. It used to be awaited and dropped, so a refusal —
      // every company, firm and LLP snapshot hit the regime CHECK — left the
      // figures on screen reading as saved while GET /api/itr/snapshots stayed
      // empty, and the filing had nothing to pin. The computation above did
      // happen, so it stays on screen; what did NOT happen is said beside it.
      const snapRes = await apiFetch("/api/itr/snapshots", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          financial_year: fy,
          assessment_year: ay,
          // The regime the SERVER applied, not the local dropdown. A company
          // is on s.115BAA/s.115BAB/normal and a firm has none, so sending the
          // s.115BAC value stamped an election on a snapshot that could not
          // have made it. Falls back to the assessee kind where there is no
          // regime, so the label is at least true.
          regime: (computeRes.data?.regime as string) || (isEntity ? assesseeKind : regime),
          income: {
            gross_salary_paise: toP(salary),
            business_income_paise: toP(businessIncome),
            other_income_paise: toP(otherIncome),
            total_disallowances_paise: totalDisall,
            advance_tax_paid_paise: toP(advanceTax),
            tds_deducted_paise: toP(tds),
            taxable_income_paise: computeRes.data?.income?.taxable_income_paise ?? 0,
            tax_liability_paise: computeRes.data?.tax?.total_tax_paise ?? 0,
            net_payable_paise: computeRes.data?.payable?.net_payable_paise ?? 0,
            is_refund: (computeRes.data?.payable?.net_payable_paise ?? 0) < 0,
          },
          computation_result: computeRes.data,
        }),
      });
      if (!snapRes?.success) {
        setSnapshotError("Computed, but the snapshot was NOT saved: "
          + (snapRes?.error ?? "the server gave no reason."));
      }
      await load();
    } catch (err) {
      setComputeError(err instanceof Error ? err.message : "Failed");
    } finally {
      setComputing(false);
    }
  }

  async function handleSaveDisallowance() {
    // A disallowance is an ADD-BACK to business income, so a mis-read amount
    // moves the tax directly.
    const disallPaise = paiseFromRupeeInput(disallAmount);
    if (disallPaise === null) {
      setComputeError("The disallowance amount must be in rupees, e.g. 50000 or "
                      + "50000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    setSavingDisall(true);
    try {
      const res = await apiFetch("/api/itr/disallowances", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          financial_year: fy,
          section: disallSection,
          description: disallDesc,
          amount_paise: disallPaise,
        }),
      });
      if (!res.success) throw new Error(res.error);
      setShowDisallForm(false);
      setDisallDesc("");
      setDisallAmount("");
      await load();
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Failed", variant: "destructive" });
    } finally {
      setSavingDisall(false);
    }
  }

  const toggle = (s: string) => setActiveSection(prev => prev === s ? null : s);
  const latestSnap = snapshots[0];

  // What is typed in a box, in paise — undefined where it is blank or not an
  // amount, which the AIS panel reads as "not typed" (and not as zero).
  const typedAmount = (text: string): number | undefined => {
    if (text.trim() === "") return undefined;
    const p = paiseFromRupeeInput(text);
    return p === null ? undefined : p;
  };
  // An AIS line accepted for a box. The panel calls this only for an EMPTY box;
  // the mapping is a server key to a local box and holds no statute.
  const applyAisLine = useCallback((target: string, paise: number) => {
    if (target === "gross_salary_paise") setSalary(rupeeInputFromPaise(paise));
    else if (target === "other_income_paise") setOtherIncome(rupeeInputFromPaise(paise));
  }, []);
  // Schedule S's answer, put in the boxes the computation already has: the one
  // salary box (the figure the engine takes) and the HRA fields.
  const useSalaryWorksheet = (e: {
    gross_salary_paise: number;
    hra: { basic_salary_paise: number; hra_received_paise: number; rent_paid_paise: number; is_metro: boolean };
  }) => {
    setSalary(rupeeInputFromPaise(e.gross_salary_paise));
    setHraBasic(rupeeInputFromPaise(e.hra.basic_salary_paise));
    setHraReceived(rupeeInputFromPaise(e.hra.hra_received_paise));
    setHraRent(rupeeInputFromPaise(e.hra.rent_paid_paise));
    setHraMetro(e.hra.is_metro);
  };

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Tax Computation Workspace</h2>
          <p className="text-xs text-ps-hint mt-0.5">IT Act 1961 — Sections 40A, 43B, 80C–80JJAA</p>
        </div>
        <select aria-label="Financial year"
          value={fy}
          onChange={e => setFy(e.target.value)}
          className="text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
        >
          {fyOptions.map(o => (
            <option key={o.fy} value={o.fy}>
              {o.fy}{o.verified ? "" : " (provisional rates)"}
            </option>
          ))}
        </select>
      </div>

      {/* CA Review Banner */}
      <div className="flex items-center gap-2 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-2.5">
        <AlertTriangle size={13} className="text-state-attention flex-shrink-0" />
        <p className="text-xs text-state-attention font-medium">CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT</p>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center justify-between gap-2 bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-2.5">
          <p className="text-xs text-state-problem font-medium">{loadError}</p>
          <button onClick={() => load()} className="text-xs px-3 py-1 border border-state-problem-border rounded hover:bg-state-problem-hover text-state-problem shrink-0">Retry</button>
        </div>
      )}

      {/* Overview Card */}
      {latestSnap && (
        <div className="bg-white border border-ps-border rounded-xl p-5 shadow-sm">
          <p className="text-xs font-semibold text-ps-body mb-3">Latest Computation (v{latestSnap.version})</p>
          <div className="grid grid-cols-3 gap-4">
            <div>
              <p className="text-3xs text-ps-hint">Taxable Income</p>
              <p className="text-sm font-semibold text-ps-ink">{paise(latestSnap.taxable_income_paise)}</p>
            </div>
            <div>
              <p className="text-3xs text-ps-hint">Tax Liability</p>
              <p className="text-sm font-semibold text-ps-ink">{paise(latestSnap.tax_liability_paise)}</p>
            </div>
            <div>
              <p className="text-3xs text-ps-hint">
                {latestSnap.is_refund ? REFUND_LABEL : PAYABLE_LABEL}
              </p>
              <p className={`text-sm font-semibold ${latestSnap.is_refund ? "text-state-ready" : "text-state-problem"}`}>
                {paise(Math.abs(latestSnap.net_payable_paise))}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 mt-3">
            <span className={`text-3xs px-2 py-0.5 rounded-full font-medium ${
              latestSnap.status === "reviewed" ? "bg-state-ready-surface text-state-ready" :
              latestSnap.status === "finalized" ? "bg-brand-surface text-brand" :
              "bg-ps-muted text-ps-label"
            }`}>{latestSnap.status}</span>
            <span className="text-3xs text-ps-hint">
              {regimeLabel(latestSnap.regime)} · FY {latestSnap.financial_year}
            </span>
          </div>
        </div>
      )}

      {/* Computation Input Section */}
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("compute")}
          aria-expanded={activeSection === "compute"}
          className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg text-left"
        >
          <p className="text-xs font-semibold text-ps-body">Run Computation</p>
          {activeSection === "compute" ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
        </button>

        {activeSection === "compute" && (
          <div className="px-5 pb-5 border-t border-ps-border space-y-4 pt-4">
            <div className="flex gap-3">
              <div className="flex-1">
                <label className="text-3xs text-ps-label mb-1 block">Assessment Year</label>
                {/* Read-only: it follows the financial year above (§2(9)). */}
                <YearPicker kind="ay" value={ay} onChange={() => {}} disabled size="sm"
                  placeholder={ay ? undefined : "Choose a financial year"} />
                <p className="text-3xs text-ps-hint mt-1">Follows the financial year — IT Act §2(9)</p>
              </div>
              <div className="flex-1">
                {/* s.115BAC's new/old election reaches an individual or HUF.
                    A company's choice is s.115BAA / s.115BAB, which is a
                    different question with different rates and a flat 10%
                    surcharge — offering "New Regime" to a Private Limited
                    company is offering an election it cannot make. */}
                {isCompany ? (
                  <>
                    <label className="text-3xs text-ps-label mb-1 block">Company Regime</label>
                    <select aria-label="Company regime" value={companyRegime} onChange={e => setCompanyRegime(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                      <option value="normal">Normal rates — 25% or 30%</option>
                      <option value="115BAA">§115BAA — 22%</option>
                      <option value="115BAB">§115BAB — 15%, new manufacturing</option>
                    </select>
                  </>
                ) : isEntity ? (
                  <>
                    <label className="text-3xs text-ps-label mb-1 block">Tax Regime</label>
                    <p className="text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-ps-bg text-ps-label">
                      Flat 30% — a firm has no regime election
                    </p>
                  </>
                ) : (
                  <>
                    <label className="text-3xs text-ps-label mb-1 block">Tax Regime</label>
                    <select aria-label="Tax regime" value={regime} onChange={e => setRegime(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                      <option value="new">New Regime (Default)</option>
                      <option value="old">Old Regime</option>
                    </select>
                    {/* WHICH REGIME IS CHEAPER IS NOT THE SAME QUESTION AS WHAT
                        CHOOSING IT REQUIRES. §115BAC(6) makes the new regime the
                        default since AY 2024-25, so the old one has to be opted
                        INTO — by Form 10-IEA where there is business income, and
                        in the return where there is not. A missed form taxes the
                        client on the new regime for a year they planned around
                        the old one and cannot be cured after the due date, and
                        the computation looks perfectly clean either way. Whether
                        there IS business income is read off the box on this same
                        screen rather than asked twice. */}
                    <div className="mt-2">
                      <RegimeElectionPanel
                        financialYear={fy}
                        wantsOldRegime={regime === "old"}
                        hasBusinessIncome={entityImpliesBusinessIncome
                          || (Boolean(businessIncome) && Number(businessIncome) !== 0)}
                      />
                    </div>
                  </>
                )}
              </div>
            </div>

            {assesseeRefusal ? (
              <p className="text-2xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg p-2.5">
                {assesseeRefusal}
              </p>
            ) : entityType ? (
              <p className="text-2xs text-ps-label">
                Assessed as recorded on the client: <strong>{entityType}</strong>.
                {isEntity && " Taxed at a flat rate from the first rupee — no slabs, no exemption limit and no §87A rebate."}
                {basisNote && ` ${basisNote}`}
              </p>
            ) : null}

            {/* §167B — an AOP or a BOI. Which basis it is charged on turns on
                two facts about its MEMBERS that no record here holds, so they
                are the CA's answers to this computation and an unanswered one
                is refused by the server, not assumed. The screen collects the
                two facts and decides nothing. */}
            {asksAboutMembers && (
              <div className="space-y-2 border border-ps-border rounded-lg p-3">
                <p className="text-2xs font-semibold text-ps-body">
                  Members of the association — §167B
                </p>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      Are the members&apos; shares determinate and known?
                    </label>
                    <select aria-label={"Are the members' shares determinate and known?"} value={aopShares}
                      onChange={e => setAopShares(e.target.value as "" | "yes" | "no")}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                      <option value="">Not stated</option>
                      <option value="yes">Yes — determinate and known</option>
                      <option value="no">No — indeterminate or unknown</option>
                    </select>
                  </div>
                  {aopShares === "yes" && (
                    <div>
                      <label className="text-3xs text-ps-label mb-1 block">
                        Is any member&apos;s own total income above the exemption limit?
                      </label>
                      <select aria-label={"Is any member's own total income above the exemption limit?"} value={aopMemberOver}
                        onChange={e => setAopMemberOver(e.target.value as "" | "yes" | "no")}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                        <option value="">Not stated</option>
                        <option value="yes">Yes</option>
                        <option value="no">No — none is</option>
                      </select>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* IT-31 — the credit Form 26AS supports, beside the box the CA
                used to retype it into. Rule 37BA(1) gives credit on the basis
                of the deductor's own statement to the department, so this is
                the claim and the books are the check on it. */}
            {claim && (
              <div className={`rounded-lg border px-4 py-3 ${
                claim.available ? "border-brand-light bg-brand-surface/50" : "border-state-attention-border bg-state-attention-surface"}`}>
                {!claim.available ? (
                  <p className="text-2xs text-state-attention">{claim.reason}</p>
                ) : (
                  <>
                    <div className="flex items-baseline justify-between gap-3">
                      <p className="text-2xs font-medium text-ps-body">
                        Form 26AS supports {paise(claim.tds_claimable_paise ?? 0)} of TDS
                        {(claim.tcs_claimable_paise ?? 0) > 0 &&
                          <> and {paise(claim.tcs_claimable_paise ?? 0)} of TCS</>}
                        {(claim.tax_paid_by_client_paise ?? 0) > 0 &&
                          <>, with {paise(claim.tax_paid_by_client_paise ?? 0)} paid by the client itself</>}
                        .
                      </p>
                      {tdsTouched && (
                        <button
                          onClick={() => { setTds(String((claim.tds_claimable_paise ?? 0) / 100)); }}
                          className="text-3xs text-brand border border-brand-light rounded-md px-2 py-0.5 hover:bg-brand-surface flex-shrink-0"
                        >
                          Use the 26AS figure
                        </button>
                      )}
                    </div>
                    {/* THE VARIANCE, STATED AND NOT RESOLVED. The CA may know
                        something 26AS does not yet show; what they must not do
                        is claim a different number without noticing. */}
                    {/* ONE money parser, and only one (CLAUDE.md).
                        `Math.round(parseFloat(tds) * 100)` reads as harmless
                        and turns a CA's "1,25,000" into ₹1 — the guard in
                        scripts/every-amount-field-uses-the-one-parser.test.ts
                        caught exactly that here. */}
                    {tdsTouched
                      && (paiseFromRupeeInput(tds || "0") ?? 0) !== (claim.tds_claimable_paise ?? 0) && (
                      <p className="text-2xs text-state-attention mt-1">
                        You have entered {paise(paiseFromRupeeInput(tds || "0") ?? 0)}, which is
                        not the 26AS figure. Under Rule 37BA(1) the department gives credit on the
                        deductor&apos;s statement — a claim above it is the one that comes back as a
                        §143(1) adjustment.
                      </p>
                    )}
                    {(claim.caveats ?? []).map((c, i) => (
                      <p key={i} className="text-3xs text-ps-label mt-1">{c}</p>
                    ))}
                    {(claim.by_deductor ?? []).length > 0 && (
                      <details className="mt-1.5">
                        <summary className="text-3xs text-brand cursor-pointer">
                          Per deductor ({(claim.by_deductor ?? []).length})
                        </summary>
                        <div className="ps-table-scroll"><table className="w-full text-3xs mt-1">
                          <tbody>
                            {(claim.by_deductor ?? []).map((d, i) => (
                              <tr key={i} className="border-t border-ps-border">
                                <td className="py-0.5 pr-2 text-ps-body">{d.deductor_name}</td>
                                <td className="py-0.5 pr-2 text-ps-hint">{d.deductor_tan ?? "—"}</td>
                                <td className="py-0.5 pr-2 uppercase text-ps-hint">{d.kind}</td>
                                <td className="py-0.5 text-right tabular-nums text-ps-body">
                                  {paise(d.claimable_paise)}
                                </td>
                                <td className="py-0.5 pl-2 text-right tabular-nums text-state-attention">
                                  {d.provisional_paise > 0 ? `+${paise(d.provisional_paise)} not final` : ""}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table></div>
                      </details>
                    )}
                  </>
                )}
              </div>
            )}

            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              {[
                { label: "Gross Salary (₹)", value: salary, set: setSalary, relief: "salary_head" },
                { label: "Business Income (₹)", value: businessIncome, set: setBusinessIncome },
                { label: "Other Income (₹)", value: otherIncome, set: setOtherIncome },
                { label: "TDS Deducted (₹)", value: tds,
                  set: (v: string) => { setTdsTouched(true); setTds(v); } },
                { label: "Advance Tax Paid (₹)", value: advanceTax, set: setAdvanceTax },
                // IT-05 — the heads the endpoint has always accepted and this
                // screen never sent. A house-property LOSS is entered with a
                // leading minus; §71(3A) caps the set-off at ₹2,00,000 under
                // the old regime and §115BAC(2) allows none at all under the
                // new one, and the server decides which.
                { label: "House Property Income (₹)", value: housePropertyIncome,
                  set: setHousePropertyIncome, hint: "Negative for a loss" },
                { label: "Short-Term Capital Gains (₹)", value: stcg, set: setStcg },
                { label: "LTCG — listed equity, §112A (₹)", value: ltcgEquity, set: setLtcgEquity },
                { label: "LTCG — property, debt etc (₹)", value: ltcgOther, set: setLtcgOther },
                { label: "Exempt Income (₹)", value: exemptIncome, set: setExemptIncome },
              ].filter(f => !f.relief || offers(f.relief)).map(({ label, value, set, hint }) => (
                <div key={label}>
                  <label className="text-3xs text-ps-label mb-1 block">{label}</label>
                  <input aria-label={label}
                    type="text"
                    inputMode="decimal"
                    value={value}
                    onChange={e => set(e.target.value)}
                    className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                    placeholder="0"
                  />
                  {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                </div>
              ))}
            </div>

            {/* IT-16 — the presumptive schemes. The engine has honoured
                `presumptive_income_paise` since IT-01 and the three endpoints
                have existed since; no screen sent any of it, so a §44AD client
                — the commonest small-business return in an Indian practice —
                had to have its deemed income worked out somewhere else and
                typed in as business income.

                The picker is offered to every assessee on purpose. §44AD and
                §44ADA name who they reach and the SERVER answers on the
                client's recorded entity type; a list of eligible kinds in this
                file would be a second copy of the section. */}
            <div className="space-y-3 border-t border-ps-border pt-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <label className="text-2xs font-semibold text-ps-body whitespace-nowrap">
                  Presumptive scheme
                </label>
                <select aria-label="Presumptive scheme" value={presumptiveScheme}
                  onChange={e => { setPresumptiveScheme(e.target.value);
                                   setPresResult(null); setPresError(null); }}
                  className="min-w-0 max-w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                  <option value="">None — books of account</option>
                  <option value="44ad">§44AD — eligible business</option>
                  <option value="44ada">§44ADA — specified profession</option>
                  <option value="44ae">§44AE — goods carriages</option>
                </select>
              </div>

              {presumptiveScheme && (
                <>
                  <p className="text-3xs text-ps-hint">
                    A presumptive figure REPLACES the business income above and
                    every accepted disallowance — §44AD(2), §44ADA(3) and
                    §44AE(6) each deem the deductions already allowed.
                  </p>
                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    {(presumptiveScheme === "44ad"
                      ? [
                          { label: "Turnover (₹)", value: presTurnover, set: setPresTurnover },
                          { label: "Of which received through a bank (₹)", value: presDigital,
                            set: setPresDigital,
                            hint: "6% on this part, 8% on the rest — §44AD(1) proviso" },
                          { label: "Cash receipts (₹)", value: presCash, set: setPresCash,
                            hint: "Within 5% of turnover raises the ceiling to ₹3 crore" },
                        ]
                      : presumptiveScheme === "44ada"
                      ? [
                          { label: "Gross receipts (₹)", value: presGross, set: setPresGross },
                          { label: "Cash receipts (₹)", value: presCash, set: setPresCash,
                            hint: "Within 5% raises the ceiling to ₹75 lakh" },
                        ]
                      : []
                    ).map(({ label, value, set, hint }) => (
                      <div key={label}>
                        <label className="text-3xs text-ps-label mb-1 block">{label}</label>
                        <input aria-label={label} type="text" inputMode="decimal" value={value}
                          onChange={e => set(e.target.value)}
                          className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                          placeholder="0" />
                        {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                      </div>
                    ))}
                    <div>
                      <label className="text-3xs text-ps-label mb-1 block">
                        Income declared, if higher (₹)
                      </label>
                      <input aria-label="Income declared, if higher (₹)" type="text" inputMode="decimal" value={presDeclared}
                        onChange={e => setPresDeclared(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="Blank uses the deemed figure" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Declaring LESS is refused — §44AD(5) then requires books
                        under §44AA and an audit under §44AB.
                      </p>
                    </div>
                  </div>

                  {presumptiveScheme === "44ae" && (
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <p className="text-2xs font-semibold text-ps-body">
                          Goods carriages
                          <span className="font-normal text-ps-hint">
                            {" "}— §44AE charges per vehicle per month
                          </span>
                        </p>
                        <button type="button"
                          onClick={() => setPresVehicles(v => [...v, { weight: "", months: "12" }])}
                          className="text-2xs text-link hover:text-link-hover flex items-center gap-1">
                          <Plus className="w-3 h-3" /> Add carriage
                        </button>
                      </div>
                      {presVehicles.map((v, i) => (
                        <div key={i} className="grid grid-cols-12 gap-2">
                          <input aria-label={`Gross vehicle weight (kg), carriage ${i + 1}`} type="text" inputMode="numeric" value={v.weight}
                            placeholder="Gross vehicle weight (kg)"
                            onChange={e => setPresVehicles(rows => rows.map((r, j) =>
                              j === i ? { ...r, weight: e.target.value } : r))}
                            className="col-span-6 text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
                          <input aria-label={`Months owned in the year, carriage ${i + 1}`} type="text" inputMode="numeric" value={v.months}
                            placeholder="Months owned"
                            onChange={e => setPresVehicles(rows => rows.map((r, j) =>
                              j === i ? { ...r, months: e.target.value } : r))}
                            className="col-span-5 text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
                          <button type="button" aria-label="Remove carriage"
                            onClick={() => setPresVehicles(rows => rows.filter((_, j) => j !== i))}
                            className="col-span-1 text-2xs text-ps-hint hover:text-state-problem">
                            ×
                          </button>
                        </div>
                      ))}
                      <p className="text-3xs text-ps-hint">
                        A part of a month counts as a whole one. Over 12,000 kg is
                        charged per tonne of gross weight; at or under, a flat rate.
                      </p>
                    </div>
                  )}

                  <Button variant="plain" size="none" type="button" onClick={handlePresumptive}
                    disabled={actionInFlight}
                    className="text-xs px-3 py-1.5 bg-brand-dark text-white rounded-lg disabled:opacity-50">
                    {presComputing ? "Computing…" : "Compute presumptive income"}
                  </Button>

                  {presError && <Callout tone="problem">{presError}</Callout>}

                  {presResult && (
                    <div className={`rounded-lg border p-3 space-y-1.5 ${
                      presResult.eligible
                        ? "border-ps-border bg-ps-bg"
                        : "border-state-attention-border bg-state-attention-surface"}`}>
                      <p className="text-xs font-semibold text-ps-ink">
                        {presResult.eligible
                          ? `${presResult.section} — ${paise(presResult.declared_income_paise)} will be taken as the business income`
                          : `${presResult.section} is not available`}
                      </p>
                      {presResult.workings.map((w, i) => (
                        <p key={i} className="text-3xs text-ps-label">{w}</p>
                      ))}
                      {presResult.reasons.map((r, i) => (
                        <p key={i} className="text-3xs text-state-attention">{r}</p>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>

            {/* WHO THE ASSESSEE IS, under BOTH regimes.
                Residence is not a deduction and §80CCD(2) is the one Chapter
                VI-A head §115BAC(2) leaves standing, so neither belongs behind
                the old-regime gate below. */}
            {!isEntity && (
              <div className="space-y-3 border-t border-ps-border pt-3">
                <p className="text-2xs font-semibold text-ps-body">
                  Residence and employer NPS
                  <span className="font-normal text-ps-hint"> — both regimes</span>
                </p>
                <label className="flex items-start gap-1.5 text-2xs text-ps-body">
                  <input type="checkbox" checked={isResident} className="mt-0.5"
                    onChange={e => setIsResident(e.target.checked)} />
                  <span>
                    Resident in India
                    <span className="block text-3xs text-ps-hint">
                      Unused basic exemption may be set against a capital gain only
                      for a RESIDENT individual — the provisos to §111A(1),
                      §112(1)(a)(ii) and §112A(2). Clearing this withdraws it.
                    </span>
                  </span>
                </label>
                {offers("s80ccd_2") && (<>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      §80CCD(2) — employer NPS contribution (₹)
                    </label>
                    <input aria-label="§80CCD(2) — employer NPS contribution (₹)" type="text" inputMode="decimal" value={employerNps}
                      onChange={e => setEmployerNps(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                      placeholder="0" />
                    <p className="text-3xs text-ps-hint mt-0.5">
                      Allowed under the new regime too — §115BAC(2) withdraws the
                      rest of Chapter VI-A and leaves this.
                    </p>
                  </div>
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      Salary for the §80CCD(2) ceiling (₹)
                    </label>
                    <input aria-label="Salary for the §80CCD(2) ceiling (₹)" type="text" inputMode="decimal" value={nps80ccd2Salary}
                      onChange={e => setNps80ccd2Salary(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                      placeholder="Blank uses the gross salary above" />
                    <p className="text-3xs text-ps-hint mt-0.5">
                      Basic + dearness allowance, not the gross.
                    </p>
                  </div>
                </div>
                <label className="flex items-center gap-1.5 text-2xs text-ps-body">
                  <input type="checkbox" checked={isGovtEmployee}
                    onChange={e => setIsGovtEmployee(e.target.checked)} />
                  Employed by the Central or a State Government
                  <span className="text-3xs text-ps-hint">(a higher §80CCD(2) ceiling)</span>
                </label>
                </>)}
              </div>
            )}

            {/* Chapter VI-A and §24(b). Shown only for an individual on the
                OLD regime, because that is the only assessee they reach:
                §115BAC(2) allows §80CCD(2) and §80JJAA and nothing else, and
                a firm or company is on the flat entity rate. Offering boxes
                that cannot change the answer is worse than not offering
                them — it reads as relief that was claimed and refused. */}
            {!isEntity && regime === "old" && (
              <div className="space-y-3 border-t border-ps-border pt-3">
                <p className="text-2xs font-semibold text-ps-body">
                  Chapter VI-A deductions
                  <span className="font-normal text-ps-hint"> — old regime only</span>
                </p>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  {[
                    { label: "Section 80C (₹)", value: s80cTotal, set: setS80cTotal,
                      hint: "PPF, ELSS, LIC, principal, tuition — ceiling ₹1,50,000",
                      relief: "s80c" },
                    { label: "80D — self and family (₹)", value: s80dSelf, set: setS80dSelf,
                      relief: "s80d" },
                    { label: "80D — parents (₹)", value: s80dParents, set: setS80dParents,
                      relief: "s80d" },
                    { label: "80TTA — savings interest (₹)", value: savingsInterest80tta,
                      set: setSavingsInterest80tta, relief: "s80tta" },
                    { label: "§24(b) — home loan interest (₹)", value: homeLoanInterest24b,
                      set: setHomeLoanInterest24b },
                    // IT-32 left this box for what the sections below do NOT
                    // reach. It is still uncapped and still unattributed, which
                    // is why the hint says so rather than the box being quietly
                    // removed: a CA with a genuine §80GGC or §80CCC claim needs
                    // somewhere to put it.
                    { label: "Other deductions (₹)", value: otherDeductions, set: setOtherDeductions,
                      hint: "Anything the sections below do not reach — added with no ceiling and no section" },
                  ].filter(f => !f.relief || offers(f.relief)).map(({ label, value, set, hint }) => (
                    <div key={label}>
                      <label className="text-3xs text-ps-label mb-1 block">{label}</label>
                      <input aria-label={label} type="text" inputMode="decimal" value={value}
                        onChange={e => set(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="0" />
                      {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                    </div>
                  ))}
                </div>
                <div className="flex flex-wrap gap-4">
                  {[
                    { label: "80D: self/family is a senior citizen", v: s80dSelfSenior, set: setS80dSelfSenior,
                      relief: "s80d" },
                    { label: "80D: parents are senior citizens", v: s80dParentsSenior, set: setS80dParentsSenior,
                      relief: "s80d" },
                    { label: "Assessee is a senior citizen (60+)", v: isSenior, set: setIsSenior,
                      relief: "senior_citizen_slab" },
                    { label: "Assessee is very senior (80+)", v: isVerySenior, set: setIsVerySenior,
                      relief: "senior_citizen_slab" },
                  ].filter(f => !f.relief || offers(f.relief)).map(({ label, v, set }) => (
                    <label key={label} className="flex items-center gap-1.5 text-2xs text-ps-body">
                      <input type="checkbox" checked={v} onChange={e => set(e.target.checked)} />
                      {label}
                    </label>
                  ))}
                </div>

                {/* IT-32 — THE SECTIONS THAT USED TO BE "OTHER DEDUCTIONS".
                    Each has its own limit and its own shape, and confusing the
                    shapes is the common error: §80DD and §80U are FLAT amounts
                    that do not depend on what was spent, §80DDB and §80EE/§80EEA
                    are capped expenditure, and §80E has no monetary limit at all.
                    Every one of those rules is the server's — this block collects
                    the facts and caps nothing. */}
                <div className="space-y-3 border-t border-ps-border pt-3">
                  <p className="text-2xs font-semibold text-ps-ink">
                    By section
                    <span className="font-normal text-ps-hint">
                      {" "}— §80E, §80EE/§80EEA, §80DD, §80DDB, §80U, §80GG
                    </span>
                  </p>

                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    <div hidden={!offers("s80e")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        §80E — education loan interest (₹)
                      </label>
                      <input aria-label="§80E — education loan interest (₹)" type="text" inputMode="decimal" value={s80eInterest}
                        onChange={e => setS80eInterest(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Interest only, and no monetary ceiling — eight assessment
                        years.
                      </p>
                    </div>
                    <div hidden={!offers("s80e")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        §80E — which of the eight years
                      </label>
                      <input aria-label="§80E — which of the eight years" type="number" min={1} value={s80eYear}
                        onChange={e => setS80eYear(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="Blank if unknown" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Left blank the claim is allowed and the gap named —
                        nothing here counts the years.
                      </p>
                    </div>
                    <div hidden={!offers("s80ee")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        §80EE / §80EEA — additional housing interest (₹)
                      </label>
                      <input aria-label="§80EE / §80EEA — additional housing interest (₹)" type="text" inputMode="decimal" value={housingExtraInterest}
                        onChange={e => setHousingExtraInterest(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Over and above the §24(b) interest above.
                      </p>
                    </div>
                    <div hidden={!offers("s80ee")}>
                      <label htmlFor="computation-loan-sanctioned-on" className="text-3xs text-ps-label mb-1 block">
                        Loan sanctioned on
                      </label>
                      <DateInput id="computation-loan-sanctioned-on" value={housingSanctionedOn}
                        onChange={setHousingSanctionedOn}
                        onStateChange={sanctionDates.watch("sanctioned", "Loan sanctioned on")}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        This date alone decides which section applies. Both
                        windows are shut, and the two limits differ by ₹1,00,000
                        — without it nothing is allowed.
                      </p>
                    </div>
                    <div hidden={!offers("s80ddb")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        §80DDB — treatment of a specified disease (₹)
                      </label>
                      <input aria-label="§80DDB — treatment of a specified disease (₹)" type="text" inputMode="decimal" value={diseaseSpend}
                        onChange={e => setDiseaseSpend(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="0" />
                    </div>
                    <div hidden={!offers("s80ddb")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        §80DDB — reimbursed by an insurer or employer (₹)
                      </label>
                      <input aria-label="§80DDB — reimbursed by an insurer or employer (₹)" type="text" inputMode="decimal" value={diseaseReimbursed}
                        onChange={e => setDiseaseReimbursed(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Subtracted from the spend before the ceiling, not after.
                      </p>
                    </div>
                    <div hidden={!offers("s80gg")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        §80GG — rent paid, where no HRA is received (₹)
                      </label>
                      <input aria-label="§80GG — rent paid, where no HRA is received (₹)" type="text" inputMode="decimal" value={s80ggRent}
                        onChange={e => setS80ggRent(e.target.value)}
                        className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        The least of ₹60,000, rent over 10% of income, and 25% of
                        income. Withheld where the HRA box above carries a figure
                        — §10(13A) is that assessee&apos;s relief.
                      </p>
                    </div>
                  </div>

                  {/* A CERTIFIED BAND, NOT A PERCENTAGE. The Act's test is 40%
                      and 80% on a Form 10-IA certificate; a typed 79 and a typed
                      80 differ by ₹50,000 of deduction, so the form must not
                      invite the number. */}
                  <div className="flex flex-wrap gap-4">
                    {[
                      { label: "§80DD: a dependant has a certified disability",
                        v: hasDisabledDependant, set: setHasDisabledDependant, relief: "s80dd" },
                      { label: "§80DD: that disability is severe (80%+)",
                        v: dependantDisabilitySevere, set: setDependantDisabilitySevere, relief: "s80dd" },
                      { label: "§80U: the assessee has a certified disability",
                        v: assesseeIsDisabled, set: setAssesseeIsDisabled, relief: "s80u" },
                      { label: "§80U: that disability is severe (80%+)",
                        v: assesseeDisabilitySevere, set: setAssesseeDisabilitySevere, relief: "s80u" },
                      { label: "§80DDB: the patient is a senior citizen",
                        v: patientIsSenior, set: setPatientIsSenior, relief: "s80ddb" },
                    ].filter(f => offers(f.relief)).map(({ label, v, set }) => (
                      <label key={label} className="flex items-center gap-1.5 text-2xs text-ps-body">
                        <input type="checkbox" checked={v} onChange={e => set(e.target.checked)} />
                        {label}
                      </label>
                    ))}
                  </div>
                  <p className="text-3xs text-ps-hint">
                    §80DD and §80U are FLAT: the amount does not depend on what
                    was spent, so there is nothing to type. §80DDB&apos;s ceiling
                    follows the PATIENT&apos;s age, not the assessee&apos;s.
                  </p>
                </div>

                {/* §80CCD(1B) — the assessee's OWN NPS, ₹50,000 over and above
                    the §80C ceiling. Separate from the employer's contribution
                    above: different sub-section, different limit, and only
                    this one is withdrawn by §115BAC(2). */}
                <div className={offers("s80ccd_1b") ? "grid grid-cols-2 gap-3" : "hidden"}>
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      §80CCD(1B) — own NPS (₹)
                    </label>
                    <input aria-label="§80CCD(1B) — own NPS (₹)" type="text" inputMode="decimal" value={nps80ccd1b}
                      onChange={e => setNps80ccd1b(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                      placeholder="0" />
                    <p className="text-3xs text-ps-hint mt-0.5">
                      Ceiling ₹50,000, in addition to §80C.
                    </p>
                  </div>
                </div>

                {/* §10(13A) with Rule 2A. The exemption is the LEAST of three
                    figures — the HRA received, rent less 10% of salary, and
                    50% or 40% of salary — so all four facts are needed and the
                    server computes it. This is the largest relief the screen
                    was not collecting: an old-regime salaried client paying
                    rent had it omitted entirely. */}
                <div className={offers("hra_10_13a") ? "space-y-2" : "hidden"}>
                  <p className="text-2xs font-semibold text-ps-body">
                    House rent allowance — §10(13A)
                  </p>
                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    {[
                      { label: "Basic salary + DA (₹)", value: hraBasic, set: setHraBasic,
                        hint: "Rule 2A reads 'salary' as basic plus dearness allowance" },
                      { label: "HRA received (₹)", value: hraReceived, set: setHraReceived },
                      { label: "Rent actually paid (₹)", value: hraRent, set: setHraRent },
                    ].map(({ label, value, set, hint }) => (
                      <div key={label}>
                        <label className="text-3xs text-ps-label mb-1 block">{label}</label>
                        <input aria-label={label} type="text" inputMode="decimal" value={value}
                          onChange={e => set(e.target.value)}
                          className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                          placeholder="0" />
                        {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                      </div>
                    ))}
                  </div>
                  <label className="flex items-center gap-1.5 text-2xs text-ps-body">
                    <input type="checkbox" checked={hraMetro}
                      onChange={e => setHraMetro(e.target.checked)} />
                    Accommodation is in Delhi, Mumbai, Kolkata or Chennai
                    <span className="text-3xs text-ps-hint">(50% of salary, else 40%)</span>
                  </label>
                </div>

                {/* §80G. Two facts about the DONEE, not one: the percentage and
                    whether the qualifying limit applies are independent, and
                    §80G(5D) bars a cash donation over ₹2,000 outright. */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-2xs font-semibold text-ps-body">
                      Donations — §80G
                    </p>
                    <button type="button"
                      onClick={() => setDonations(d => [...d, {
                        description: "", amount: "", pct: 50,
                        subjectToLimit: true, paidInCash: "",
                      }])}
                      className="text-2xs text-link hover:text-link-hover flex items-center gap-1">
                      <Plus className="w-3 h-3" /> Add donation
                    </button>
                  </div>
                  {donations.length === 0 && (
                    <p className="text-3xs text-ps-hint">
                      None recorded. §80G(4) caps the residual category at 10% of
                      adjusted gross total income, so the ceiling depends on the
                      rest of the computation and is applied last.
                    </p>
                  )}
                  {donations.map((d, i) => (
                    <div key={i} className="grid grid-cols-12 gap-2 items-start">
                      <input aria-label={`Donee, donation ${i + 1}`} type="text" value={d.description} placeholder="Donee"
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, description: e.target.value } : r))}
                        className="col-span-4 text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
                      <input aria-label={`Donation amount (₹), donation ${i + 1}`} type="text" inputMode="decimal" value={d.amount} placeholder="Amount (₹)"
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, amount: e.target.value } : r))}
                        className="col-span-2 text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
                      <select aria-label={`Share of the donation that qualifies, donation ${i + 1}`} value={d.pct}
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, pct: Number(e.target.value) } : r))}
                        className="col-span-2 text-xs px-2 py-1.5 border border-ps-border rounded-lg">
                        <option value={50}>50%</option>
                        <option value={100}>100%</option>
                      </select>
                      <select aria-label={`How the donation was paid, donation ${i + 1}`} value={d.paidInCash}
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, paidInCash: e.target.value as DonationRow["paidInCash"] } : r))}
                        className="col-span-3 text-xs px-2 py-1.5 border border-ps-border rounded-lg">
                        <option value="">Mode not stated</option>
                        <option value="no">Cheque, draft or bank</option>
                        <option value="yes">Cash</option>
                      </select>
                      <button type="button" aria-label="Remove donation"
                        onClick={() => setDonations(rows => rows.filter((_, j) => j !== i))}
                        className="col-span-1 text-2xs text-ps-hint hover:text-state-problem py-1.5">
                        ×
                      </button>
                      <label className="col-span-12 flex items-center gap-1.5 text-3xs text-ps-label -mt-1">
                        <input type="checkbox" checked={d.subjectToLimit}
                          onChange={e => setDonations(rows => rows.map((r, j) =>
                            j === i ? { ...r, subjectToLimit: e.target.checked } : r))} />
                        Subject to the §80G(4) qualifying limit
                        <span className="text-ps-hint">
                          — clear it only for a fund listed in §80G(1)(i), such as the
                          PM National Relief Fund
                        </span>
                      </label>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {isEntity && (
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                {isCompany && (
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      Turnover in {computeResult?.assessee?.turnover_reference_fy ?? "the reference year"} (₹)
                    </label>
                    <input aria-label={`Turnover in ${computeResult?.assessee?.turnover_reference_fy ?? "the reference year"} (₹)`} type="text" inputMode="decimal" value={turnoverRefYear}
                      onChange={e => setTurnoverRefYear(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                      placeholder="Leave blank for 30%" />
                    {/* The 25% concession looks at the turnover of a year TWO
                        BACK, not the year being taxed. Left blank, the higher
                        rate is used: a concession has to be established. */}
                    <p className="text-3xs text-ps-hint mt-0.5">
                      Two years back — not this year. Under ₹400 crore gives 25%.
                    </p>
                  </div>
                )}
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">
                    {isCompany ? "Book profit — §115JB (₹)" : "Adjusted total income — §115JC (₹)"}
                  </label>
                  <input aria-label={isCompany ? "Book profit — §115JB (₹)" : "Adjusted total income — §115JC (₹)"} type="text" inputMode="decimal" value={bookProfit}
                    onChange={e => setBookProfit(e.target.value)}
                    className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                    placeholder={isCompany ? "Companies Act profit as adjusted" : "Total income with §10AA/§35AD/VI-A Part C added back"} />
                  <p className="text-3xs text-ps-hint mt-0.5">
                    {isCompany
                      ? "Not taxable income — the gap between them is why §115JB exists."
                      : "Total income with the §10AA, §35AD and Chapter VI-A Part C deductions added back."}
                  </p>
                </div>
                {!isCompany && (
                  <label className="flex items-start gap-2 text-2xs text-ps-label col-span-2 max-sm:col-span-1">
                    <input type="checkbox" checked={claimedSpecifiedDeduction}
                      onChange={e => setClaimedSpecifiedDeduction(e.target.checked)}
                      className="mt-0.5" />
                    <span>
                      A §10AA, §35AD or Chapter VI-A Part C deduction was claimed.
                      §115JC applies only where one was — an assessee who claimed
                      none is outside Chapter XII-BA entirely, not below a threshold.
                    </span>
                  </label>
                )}
              </div>
            )}

            {computeError && <p className="text-xs text-state-problem">{computeError}</p>}
            {snapshotError && (
              <p role="alert" className="text-xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2">
                {snapshotError}
              </p>
            )}

            <Button variant="plain" size="none" spinner={false}
              onClick={handleCompute}
              // No year resolved means the server never told us which years it
              // can compute. Posting fy:"" would take the engine's own default
              // and put a figure on screen for a year nobody chose.
              disabled={actionInFlight || !fy || assesseeRefusal !== null}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-4 py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50"
            >
              {computing && <Loader2 size={12} className="animate-spin" />}
              <Save size={12} />
              Compute &amp; Save Snapshot
            </Button>

            {computeResult && computeResult.fy && computeResult.fy !== fy && (
              <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 mb-3">
                <p className="text-2xs text-state-attention">
                  Computed at <strong>FY {computeResult.fy}</strong> rates, not
                  FY {fy} — this build has no rate table for the year you
                  selected. Treat the figures as indicative only.
                </p>
              </div>
            )}
            {computeResult && computeResult.rates_verified === false && (
              <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 mb-3">
                <p className="text-2xs text-state-attention">
                  FY {computeResult.fy} rates are <strong>provisional</strong> —
                  carried forward pending the Finance Act.
                </p>
              </div>
            )}
            {computeResult && (
              <div className="bg-ps-bg rounded-xl p-4 space-y-2">
                <p className="text-xs font-semibold text-ps-body">Result</p>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <p className="text-ps-hint">Taxable Income</p>
                    <p className="font-medium">{paise(computeResult.income?.taxable_income_paise ?? 0)}</p>
                  </div>
                  <div>
                    <p className="text-ps-hint">Tax Liability</p>
                    <p className="font-medium">{paise(computeResult.tax?.total_tax_paise ?? 0)}</p>
                  </div>
                  {/* §87A reaches "an individual, being a resident". Showing a
                      "Rebate 87A" line reading ₹0 to a company implies a relief
                      it was never eligible for; the rate it WAS charged at is
                      the useful figure in its place. */}
                  {computeResult.assessee && computeResult.assessee.rebate_87a_applies === false
                    && computeResult.assessee.rate_percent === 0 ? (
                    // A HUF, or an AOP or BOI on the slabs: no flat rate to show
                    // and no rebate to show either — §87A never reached them.
                    // The server says so (`rebate_87a_applies`); a "Rebate 87A
                    // ₹0" line here would imply a relief that was claimed and
                    // refused.
                    <div>
                      <p className="text-ps-hint">Rebate 87A</p>
                      <p className="font-medium">Not available</p>
                    </div>
                  ) : computeResult.assessee && computeResult.assessee.kind !== "individual" ? (
                    <div>
                      <p className="text-ps-hint">Rate charged</p>
                      <p className="font-medium">
                        {computeResult.assessee.rate_percent}%
                        {computeResult.assessee.turnover_reference_fy
                          ? ` · turnover test on FY ${computeResult.assessee.turnover_reference_fy}`
                          : ""}
                      </p>
                    </div>
                  ) : (
                    <div>
                      <p className="text-ps-hint">Rebate 87A</p>
                      <p className="font-medium">{paise(computeResult.tax?.rebate_87a_paise ?? 0)}</p>
                    </div>
                  )}
                  <div>
                    <p className="text-ps-hint">{computeResult.payable?.is_refund ? REFUND_LABEL : PAYABLE_LABEL}</p>
                    <p className={`font-medium ${computeResult.payable?.is_refund ? "text-state-ready" : "text-state-problem"}`}>
                      {paise(Math.abs(computeResult.payable?.net_payable_paise ?? 0))}
                    </p>
                  </div>
                </div>
                {/* The figure above is tax less TDS and advance tax, nothing
                    more. Where the rest is worked is stated, and linked with
                    the client, because the Advance Tax screen is a firm-level
                    page that preselects from ?client_id= (as the tax hub's
                    own tool links do). The fee is said to be absent because
                    nothing in the product computes a §234F fee. */}
                <p className="text-3xs text-ps-hint">
                  This is the tax less TDS and advance tax paid. It carries no
                  §234A/B/C interest and no §234F fee: the interest and the
                  §140A self-assessment challan are worked on the{" "}
                  <Link
                    href={`/income-tax/advance-tax?client_id=${encodeURIComponent(clientId)}`}
                    className="text-brand underline"
                  >
                    Advance Tax screen
                  </Link>
                  ; a §234F fee is not computed by PracticeSync.
                </p>
                {/* §115JB / §115JC. The CREDIT is the reason this is on the
                    screen at all: §115JAA and §115JD carry the excess forward
                    for fifteen assessment years, and a floor charged without
                    the credit recorded turns a timing difference into a
                    permanent cost that is invisible in the year it arises. */}
                {computeResult.minimum_tax?.applied && (
                  <div className="mt-2 rounded-lg border border-state-attention-border bg-state-attention-surface p-2.5 space-y-1">
                    <p className="text-2xs font-medium text-state-attention">
                      §{computeResult.minimum_tax.section} minimum tax applies —{" "}
                      {paise(computeResult.minimum_tax.minimum_tax_paise)} is payable
                      instead of the ordinary computation.
                    </p>
                    <p className="text-2xs text-state-attention">
                      Credit carried forward:{" "}
                      <strong>{paise(computeResult.minimum_tax.credit_paise)}</strong>
                      {computeResult.minimum_tax.credit_expires_after_ay
                        ? ` — available until AY ${computeResult.minimum_tax.credit_expires_after_ay}`
                        : ""}
                      .
                    </p>
                    {computeResult.minimum_tax.reasons?.map((r: string, i: number) => (
                      <p key={i} className="text-3xs text-state-attention">{r}</p>
                    ))}
                  </div>
                )}
                {computeResult.assessee?.workings?.length ? (
                  <div className="mt-2 space-y-0.5">
                    {computeResult.assessee.workings.map((w: string, i: number) => (
                      <p key={i} className="text-3xs text-ps-label">{w}</p>
                    ))}
                  </div>
                ) : null}
                {/* What §167B's basis leaves out, named: an AOP or BOI answer
                    that does not say so reads as complete. */}
                {arrayOrEmpty<string>(computeResult.assessee?.caveats).length > 0 && (
                  <Callout tone="note">
                    {arrayOrEmpty<string>(computeResult.assessee?.caveats).map((c, i) => (
                      <p key={i}>{c}</p>
                    ))}
                  </Callout>
                )}
                {/* IT-08's own working, which used to stop inside the engine.
                    Only the rows that carry a figure are listed: three zero
                    rows on a return with no capital gains is noise, and the
                    absorption line below states the total whether or not a
                    row shows it. */}
                {computeResult.capital_gains?.lines?.some(
                  l => l.gross_paise > 0) ? (
                  <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5">
                    <p className="text-3xs font-semibold text-ps-body">
                      Capital gains — {paise(computeResult.capital_gains.tax_paise)} tax
                    </p>
                    {computeResult.capital_gains.lines
                      .filter(l => l.gross_paise > 0)
                      .map((l, i) => (
                        <p key={i} className="text-3xs text-ps-ink">
                          <span className="font-mono">{l.section}</span> —{" "}
                          {paise(l.gross_paise)} gain
                          {l.exempt_paise > 0 ? `, less ${paise(l.exempt_paise)} exempt` : ""}
                          {l.absorbed_paise > 0
                            ? `, less ${paise(l.absorbed_paise)} basic exemption`
                            : ""}
                          , {paise(l.charged_paise)} charged at {l.rate_percent}% ={" "}
                          {paise(l.tax_paise)}
                        </p>
                      ))}
                    {computeResult.capital_gains.basic_exemption_absorption.map((w, i) => (
                      <p key={i} className="text-3xs text-ps-label pl-3">{w}</p>
                    ))}
                    {computeResult.capital_gains.basic_exemption_absorbed_paise > 0 && (
                      <p className="text-3xs text-ps-hint pl-3">
                        The order is the engine&apos;s choice — the provisos to §111A(1),
                        §112(1)(a)(ii) and §112A(2) fix none, so the exemption is set
                        against the highest-rate gain first.
                      </p>
                    )}
                  </div>
                ) : null}
                {/* Received, not taxable — said rather than left to be inferred
                    from a figure that does not appear anywhere in the result. */}
                {(computeResult.exempt_income?.reported_paise ?? 0) > 0 && (
                  <p className="mt-2 text-3xs text-ps-label">
                    Exempt income {paise(computeResult.exempt_income!.reported_paise)} —{" "}
                    {computeResult.exempt_income!.note}
                  </p>
                )}
                {/* IT-32. ONE LINE PER SECTION, with what was claimed, what
                    was allowed and the sentence naming the ceiling that bit.
                    The figure this replaced was a single "other deductions"
                    total: a CA defending the return could see how much had been
                    deducted and not under which section, nor how much a ceiling
                    had withheld. `restricted_paise` is the part the section did
                    not allow, which is invisible in any total. */}
                {computeResult.deductions?.chapter_vi_a_lines?.length ? (
                  <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5">
                    <p className="text-3xs font-semibold text-ps-ink">
                      Chapter VI-A by section —{" "}
                      {paise(computeResult.deductions.chapter_vi_a_paise ?? 0)} allowed
                    </p>
                    {computeResult.deductions.chapter_vi_a_lines.map((ln, i) => (
                      <div key={i} className="text-3xs">
                        <p className={ln.allowed_paise > 0 ? "text-ps-ink" : "text-ps-hint"}>
                          <span className="font-mono">§{ln.section}</span> {ln.label} —{" "}
                          {paise(ln.allowed_paise)} allowed
                          {ln.restricted_paise > 0
                            ? ` of ${paise(ln.claimed_paise)} claimed, ${paise(ln.restricted_paise)} withheld`
                            : ""}
                        </p>
                        <p className="text-3xs text-ps-hint pl-3">{ln.basis}</p>
                        {ln.caveats?.map((cv, j) => (
                          <p key={j} className="text-3xs text-ps-hint pl-3">{cv}</p>
                        ))}
                      </div>
                    ))}
                  </div>
                ) : null}
                {/* IT-10. Which section reached which head, per loss — and a
                    loss that found no home shown as such, with the reason. A
                    zero beside "set off" and a loss simply missing from the
                    list are opposite statements, and the CA needs the first. */}
                {computeResult.brought_forward?.lines?.length ? (
                  <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5">
                    <p className="text-3xs font-semibold text-ps-body">
                      Brought-forward losses — {paise(computeResult.brought_forward.set_off_paise)} set off
                    </p>
                    {(computeResult.brought_forward.offered_from_record ?? []).map(n => (
                      <p key={n.loss_id} className="text-3xs text-ps-label">{n.note}</p>
                    ))}
                    {computeResult.brought_forward.lines.map((ln, i) => (
                      <div key={i} className="text-3xs">
                        <p className={ln.set_off_paise > 0 ? "text-ps-ink" : "text-ps-hint"}>
                          <span className="font-mono">{ln.section}</span>{" "}
                          {ln.loss_type.replace(/_/g, " ")} — {paise(ln.set_off_paise)} set off
                          {ln.against.length ? ` against ${ln.against.join(", ").replace(/_/g, " ")}` : ""}
                          {ln.carried_forward_paise > 0
                            ? `, ${paise(ln.carried_forward_paise)} carried forward`
                            : ""}
                        </p>
                        {ln.reasons.map((r, j) => (
                          <p key={j} className="text-3xs text-ps-hint pl-3">{r}</p>
                        ))}
                      </div>
                    ))}
                  </div>
                ) : null}
                {(computeResult.warnings?.length > 0) && (
                  <div className="mt-2 space-y-1">
                    {computeResult.warnings.map((w: string, i: number) => (
                      <p key={i} className="text-3xs text-state-attention">⚠ {w}</p>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* THE WORKING PAPERS THAT FEED THE BOXES ABOVE (TDS-INCOME-TAX-10, -14,
          -15). Salary, house property and other income were each ONE typed
          figure that was really the result of a working done on paper first.
          Each panel here asks the server, keeps the CA's inputs, and offers its
          answer to the box the computation already reads — on the CA's click,
          and never over a figure they typed. Nothing here is computed in the
          browser. */}
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("worksheets")}
          aria-expanded={activeSection === "worksheets"}
          className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg text-left"
        >
          <p className="text-xs font-semibold text-ps-body">
            Working papers — AIS, house property{offers("salary_head") && !isEntity ? ", salary" : ""}
          </p>
          {activeSection === "worksheets" ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
        </button>
        {activeSection === "worksheets" && fy && clientId && clientId !== "_placeholder" && (
          <div className="px-5 pb-5 border-t border-ps-border pt-4 space-y-6">
            <div className="space-y-2">
              <p className="text-2xs font-semibold text-ps-body">What the Annual Information Statement says</p>
              <AisComputationLinesPanel
                clientId={clientId} fy={fy}
                typedGrossSalary={typedAmount(salary)}
                typedOtherIncome={typedAmount(otherIncome)}
                onApply={applyAisLine} />
            </div>
            <div className="space-y-2 border-t border-ps-border pt-4">
              <p className="text-2xs font-semibold text-ps-body">Income from house property</p>
              <HousePropertyWorksheet
                clientId={clientId} fy={fy} useNewRegime={regime === "new"}
                onUse={p => setHousePropertyIncome(rupeeInputFromPaise(p))} />
            </div>
            {offers("salary_head") && !isEntity && (
              <div className="space-y-2 border-t border-ps-border pt-4">
                <p className="text-2xs font-semibold text-ps-body">Salary — Schedule S</p>
                <SalaryWorksheet
                  clientId={clientId} fy={fy} useNewRegime={regime === "new"}
                  onUse={useSalaryWorksheet} />
              </div>
            )}
          </div>
        )}
      </div>

      {/* Disallowances Section */}
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("disallowances")}
          aria-expanded={activeSection === "disallowances"}
          className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg"
        >
          <div className="flex items-center gap-2">
            <p className="text-xs font-semibold text-ps-body">Disallowances</p>
            <span className="text-3xs px-1.5 py-0.5 bg-state-problem-surface text-state-problem rounded-full">
              {disallowances.length}
            </span>
          </div>
          {activeSection === "disallowances" ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
        </button>

        {activeSection === "disallowances" && (
          <div className="px-5 pb-5 border-t border-ps-border pt-4 space-y-3">
            <p className="text-2xs text-ps-label">
              IT Act §40A(3): Cash payments &gt;₹10,000 | §43B: Unpaid statutory liabilities
            </p>

            {disallowances.length === 0 ? (
              <EmptyState
                className="py-4"
                title="No disallowances recorded"
                description="Record a cash payment over the limit or an unpaid statutory liability with Add Disallowance below; it is added back to business income."
              />
            ) : (
              <div className="space-y-2">
                {disallowances.map(d => (
                  <div key={d.id} className="flex items-center justify-between p-3 bg-ps-bg rounded-lg">
                    <div>
                      <p className="text-xs font-medium text-ps-ink">{d.description}</p>
                      <p className="text-3xs text-ps-hint">
                        §{d.section} · {d.auto_detected ? "Auto-detected" : "Manual"}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className="text-xs font-semibold text-state-problem">{paise(d.amount_paise)}</p>
                      <span className={`text-3xs ${d.status === "accepted" ? "text-state-ready" : d.status === "rejected" ? "text-state-problem" : "text-state-attention"}`}>
                        {d.status}
                        {d.status !== "accepted" && <span className="text-ps-hint"> · not in the computation</span>}
                      </span>
                      {/* ACCEPTING IS `income_tax: approve`, which is Manager+.
                          The tier is the server's and is read from
                          GET /api/identity/permissions rather than restated
                          here — the Team screen's own hardcoded ROLE_DEFAULTS
                          had drifted from PERMISSIONS in both directions. An
                          Executive sees who to ask instead of a button that
                          would 403. */}
                      {can("income_tax", "approve") ? (
                        <div className="flex gap-1 justify-end mt-1">
                          {d.status !== "accepted" && (
                            <Button variant="plain" size="none"
                              type="button"
                              onClick={() => setDisallowanceStatus(d.id, "accepted")}
                              disabled={statusBusy === d.id || actionInFlight}
                              className="text-3xs px-2 py-0.5 rounded border border-state-ready-border text-state-ready hover:bg-state-ready-surface disabled:opacity-40"
                            >
                              {statusBusy === d.id ? "…" : "Accept"}
                            </Button>
                          )}
                          {d.status !== "rejected" && (
                            <Button variant="plain" size="none"
                              type="button"
                              onClick={() => setDisallowanceStatus(d.id, "rejected")}
                              disabled={statusBusy === d.id || actionInFlight}
                              className="text-3xs px-2 py-0.5 rounded border border-ps-border text-ps-label hover:bg-ps-bg disabled:opacity-40"
                            >
                              {statusBusy === d.id ? "…" : "Reject"}
                            </Button>
                          )}
                        </div>
                      ) : d.status === "pending" ? (
                        <p className="text-3xs text-ps-hint mt-1">a Manager accepts this</p>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* The figure the return will actually carry. A CA looking at four
                amber rows totalling ₹4,00,000 has no way to tell, from the
                rows alone, that the computation is using none of them. */}
            {disallowances.length > 0 && (
              <p className="text-2xs text-ps-label border-t border-ps-border pt-2">
                Added back to income:{" "}
                <span className="font-mono text-ps-body">
                  {paise(disallowances.filter(d => d.status === "accepted")
                                      .reduce((t, d) => t + d.amount_paise, 0))}
                </span>{" "}
                — only an accepted disallowance reaches the computation.
              </p>
            )}

            {statusError && <Callout tone="problem">{statusError}</Callout>}

            {!showDisallForm ? (
              <button
                onClick={() => setShowDisallForm(true)}
                className="flex items-center gap-1 text-xs text-link hover:underline"
              >
                <Plus size={12} /> Add Disallowance
              </button>
            ) : (
              <div className="border border-ps-border rounded-xl p-4 space-y-3">
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">Section</label>
                    <select aria-label="Section" value={disallSection} onChange={e => setDisallSection(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg">
                      {SECTION_OPTIONS.map(s => <option key={s}>{s}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">Amount (₹)</label>
                    <input aria-label="Amount (₹)" type="number" value={disallAmount} onChange={e => setDisallAmount(e.target.value)}
                      className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg" placeholder="0" />
                  </div>
                </div>
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">Description</label>
                  <input aria-label="Description" value={disallDesc} onChange={e => setDisallDesc(e.target.value)}
                    className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg" placeholder="Payment description" />
                </div>
                <div className="flex gap-2">
                  <button onClick={() => setShowDisallForm(false)} className="text-xs px-3 py-1.5 border border-ps-border rounded">Cancel</button>
                  <Button variant="plain" size="none" spinner={false}
                    onClick={handleSaveDisallowance}
                    disabled={actionInFlight || !disallDesc || !disallAmount}
                    className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded disabled:opacity-50 flex items-center gap-1"
                  >
                    {savingDisall && <Loader2 size={10} className="animate-spin" />}
                    Save
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Brought Forward Losses */}
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("losses")}
          aria-expanded={activeSection === "losses"}
          className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg"
        >
          <div className="flex items-center gap-2">
            <p className="text-xs font-semibold text-ps-body">Brought Forward Losses</p>
            <span className="text-3xs px-1.5 py-0.5 bg-state-attention-surface text-state-attention rounded-full">
              {bfLosses.length}
            </span>
          </div>
          {activeSection === "losses" ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
        </button>

        {activeSection === "losses" && (
          <div className="px-5 pb-5 border-t border-ps-border pt-4 space-y-3">
            {/* THE PERIODS COME FROM THE SERVER, one line per head. The old
                text here read "§72 (Business, 8 yrs) · §74 (Capital, 8 yrs)"
                and was hardcoded — true of three heads and wrong about
                speculation, which §73(4) carries for FOUR years. */}
            {lossTypes.length > 0 && (
              <p className="text-2xs text-ps-label">
                IT Act{" "}
                {lossTypes.filter(t => t.years !== null).map((t, i) => (
                  <span key={t.loss_type}>
                    {i > 0 ? " · " : ""}{t.section} ({t.loss_type.replace(/_/g, " ")}, {t.years} yrs)
                  </span>
                ))}
              </p>
            )}

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => { setShowAddLoss(v => !v); setLossError(null); }}
                disabled={actionInFlight}
                className="text-2xs px-2.5 py-1 disabled:opacity-40 rounded border border-ps-border text-ps-body hover:bg-ps-bg inline-flex items-center gap-1"
              >
                <Plus size={11} /> {showAddLoss ? "Cancel" : "Record a loss"}
              </button>
            </div>

            {showAddLoss && (
              <div className="rounded-lg border border-ps-border bg-ps-bg p-3 space-y-2">
                <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
                  <label className="text-2xs text-ps-label">
                    Assessment year the loss was computed in
                    <YearPicker id="bf-loss-ay" kind="ay" count={10} placeholder="Select…" size="sm"
                    className="mt-1" value={lossForm.assessment_year}
                    onChange={v => setLossForm(f => ({ ...f, assessment_year: v }))} />
                  </label>
                  <label className="text-2xs text-ps-label">
                    Head
                    <select
                      id="bf-loss-type"
                      className="mt-1 w-full border border-ps-border rounded px-2 py-1 text-xs bg-white"
                      value={lossForm.loss_type}
                      onChange={e => setLossForm(f => ({ ...f, loss_type: e.target.value }))}
                    >
                      <option value="">Select…</option>
                      {lossTypes.map(t => (
                        <option key={t.loss_type} value={t.loss_type}>
                          {t.loss_type.replace(/_/g, " ")} — {t.section}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                {/* The head's own rule, in the server's words. A CA picking
                    "speculation" should see that it is four years and reaches
                    only speculation income before they save. */}
                {lossForm.loss_type && (
                  <p className="text-2xs text-ps-label bg-white border border-ps-border rounded px-2 py-1">
                    {lossTypes.find(t => t.loss_type === lossForm.loss_type)?.note}
                  </p>
                )}

                <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
                  <label className="text-2xs text-ps-label">
                    Loss amount (₹)
                    <input
                      id="bf-loss-amount"
                      inputMode="decimal"
                      className="mt-1 w-full border border-ps-border rounded px-2 py-1 text-xs font-mono bg-white"
                      placeholder="0"
                      value={lossForm.amount}
                      onChange={e => setLossForm(f => ({ ...f, amount: e.target.value }))}
                    />
                  </label>
                  <label className="text-2xs text-ps-label">
                    Last assessment year it may be set off in
                    <YearPicker id="bf-loss-expiry" kind="ay" count={12} size="sm" className="mt-1"
                    placeholder="Work it out from the section" value={lossForm.expiry}
                    onChange={v => setLossForm(f => ({ ...f, expiry: v }))} />
                  </label>
                </div>
                <p className="text-3xs text-ps-hint">
                  Left blank, the expiry is worked out from the head&apos;s own section.
                  Set one only where you mean to override it.
                </p>

                {lossNotModelled.length > 0 && (
                  <ul className="space-y-0.5">
                    {lossNotModelled.map(n => (
                      <li key={n.what} className="text-3xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-2 py-1">
                        <span className="font-medium">{n.what}</span> — {n.why}
                      </li>
                    ))}
                  </ul>
                )}

                {lossError && <Callout tone="problem">{lossError}</Callout>}
                <div className="flex justify-end">
                  <Button variant="plain" size="none"
                    type="button"
                    onClick={saveLoss}
                    disabled={actionInFlight}
                    className="px-3 py-1.5 rounded bg-brand-dark text-white text-xs font-medium disabled:opacity-40"
                  >
                    {savingLoss ? "Recording…" : "Record loss"}
                  </Button>
                </div>
              </div>
            )}

            {bfLosses.length === 0 ? (
              <EmptyState
                className="py-4"
                title="No carried-forward losses recorded"
                description="Record a loss brought forward from an earlier year with Record a loss above; it is then offered against this year's income."
              />
            ) : (
              <div className="space-y-2">
                {bfLosses.map(l => (
                  <div key={l.id} className="flex items-center justify-between p-3 bg-ps-bg rounded-lg">
                    <div>
                      <p className="text-xs font-medium text-ps-ink capitalize">
                        {l.loss_type.replace(/_/g, " ")} Loss — AY {l.assessment_year}
                      </p>
                      <p className="text-3xs text-ps-hint">Expires AY {l.expiry_assessment_year}</p>
                      <LossUses state={lossUses.state} view={lossUses.byId[l.id]} canEdit={can("income_tax", "compute")}
                        onRecord={() => { setHandError(null); setHandEdit({ loss: l }); }}
                        onTakeBack={(use) => { setHandError(null); setHandEdit({ loss: l, take: use }); }}
                        onTakeBackHandRecorded={(entryId, amountPaise) => { setHandError(null); setHandEdit({ loss: l, takeHand: { entry_id: entryId, amount_paise: amountPaise } }); }} />
                    </div>
                    <div className="text-right">
                      <p className="text-xs font-semibold text-ps-ink">{paise(l.remaining_amount_paise)}</p>
                      <p className="text-3xs text-ps-hint">remaining of {paise(l.original_amount_paise)}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Snapshot History */}
      {snapshots.length > 0 && (
        <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
          <button
            onClick={() => toggle("history")}
          aria-expanded={activeSection === "history"}
            className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg"
          >
            <p className="text-xs font-semibold text-ps-body">Computation History ({snapshots.length} versions)</p>
            {activeSection === "history" ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
          </button>
          {activeSection === "history" && (
            <div className="px-5 pb-5 border-t border-ps-border pt-4 space-y-2">
              {snapshots.map(s => (
                <div key={s.id} className="flex items-center justify-between p-3 bg-ps-bg rounded-lg">
                  <div>
                    <p className="text-xs font-medium text-ps-ink">Version {s.version} — {regimeLabel(s.regime)}</p>
                    <p className="text-3xs text-ps-hint">{formatDate(s.created_at)}</p>
                  </div>
                  <div className="text-right flex items-center gap-2">
                    {/* Mark reviewed asks `income_tax` `approve` (a Manager or a Partner) and was drawn to every member (POST-A-455). */}
                    {s.status !== "reviewed" && !can("income_tax", "approve") && (
                      <span className="text-3xs text-ps-label">Marking it reviewed needs permission to approve income-tax returns, so the button is not shown to you</span>
                    )}
                    {s.status !== "reviewed" && can("income_tax", "approve") && (
                      <Button variant="plain" size="none"
                        onClick={() => markSnapshotReviewed(s.id)}
                        disabled={reviewing !== null}
                        className="text-3xs px-2 py-1 border border-ps-border rounded-md text-ps-label hover:bg-white disabled:opacity-50"
                        title="A filing cannot leave draft while the computation it pins is unreviewed"
                      >
                        {reviewing === s.id ? "Marking…" : "Mark reviewed"}
                      </Button>
                    )}
                    {s.status === "reviewed" && <CheckCircle size={12} className="text-state-ready" />}
                    <div>
                      <p className="text-xs font-semibold text-ps-ink">
                        {s.is_refund ? "+" : ""}{paise(Math.abs(s.net_payable_paise))}
                      </p>
                      <p className={`text-3xs ${s.is_refund ? "text-state-ready" : "text-state-problem"}`}>
                        {s.is_refund ? REFUND_LABEL : PAYABLE_LABEL}
                      </p>
                    </div>
                  </div>
                </div>
              ))}
              {reviewError && <Callout tone="problem">{reviewError}</Callout>}
            </div>
          )}
        </div>
      )}

      {handEdit && (
        <LossHandEntryModal
          mode={handEdit.take
            ? { kind: "take_back", lossName: `${handEdit.loss.loss_type.replace(/_/g, " ")} loss, AY ${handEdit.loss.assessment_year}`,
                entryLabel: `the use for FY ${handEdit.take.financial_year}`, byAReturn: handEdit.take.return_type !== "manual" }
            : handEdit.takeHand
              ? { kind: "take_back", lossName: `${handEdit.loss.loss_type.replace(/_/g, " ")} loss, AY ${handEdit.loss.assessment_year}`,
                  entryLabel: `the ${paise(handEdit.takeHand.amount_paise)} recorded by hand with no year`, byAReturn: false }
              : { kind: "record", lossName: `${handEdit.loss.loss_type.replace(/_/g, " ")} loss, AY ${handEdit.loss.assessment_year}` }}
          busy={handBusy}
          error={handError}
          onRecord={recordYearUse}
          onTakeBack={takeBackUse}
          onClose={() => { if (!handBusy) { setHandEdit(null); setHandError(null); } }}
        />
      )}
    </div>
  );
}
