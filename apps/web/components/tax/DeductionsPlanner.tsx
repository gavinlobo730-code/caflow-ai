"use client";

/**
 * Section 80 Deductions Planner — Per-client ITR planning tool
 * IT Act Section 80C — limit ₹1,50,000 for various investments
 * IT Act Section 80CCD(1B) — NPS additional ₹50,000
 * IT Act Section 80D — Health insurance premiums
 * IT Act Section 80G — Donations to approved funds
 * IT Act Section 80TTA/80TTB — Savings interest deduction
 * IT Act Section 10(13A) — HRA exemption
 * IT Act Section 24(b) — Home loan interest ₹2,00,000 limit
 *
 * All tax computation (slabs, rebate, surcharge, cess, deduction eligibility,
 * HRA exemption) happens server-side via computeITR() → POST
 * /api/income-tax/compute (domain/income_tax/itr_engine.py), the FY-versioned
 * single source of truth also used by ITR filing. This page previously
 * duplicated that engine locally with its own slab tables, which had drifted
 * out of sync (audit finding F18: a paise/rupee scaling bug made every slab
 * boundary 10x too low) and incorrectly applied HRA exemption to the new
 * regime's taxable income (Section 10(13A) is old-regime-only under Section
 * 115BAC). CLAUDE.md: zero business logic in the frontend.
 */

import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { useState, useCallback, useEffect, useMemo } from "react";
import { Save, ChevronDown, ChevronUp, PiggyBank, HeartPulse, HandHeart, Home } from "lucide-react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { getClients } from "@/lib/data/clients";
import { computeITR, saveTaxPlanningRecord, type ITRComputeResult } from "@/lib/data/income-tax";
import type { Client } from "@/lib/types";
import { AskYesNo } from "@/components/ui/ask-yes-no";
import { AGE_NOT_SAID, AgeQuestion, RESIDENCE_NOT_SAID, ageAsSent, cityNotSaid, type AgeInTheYear } from "@/components/tax/WhoIsAssessed";
import { PageHeader } from "@/components/ui/page-header";

import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { actWords, halfSalaryCities } from "@/lib/incomeTax/actWords";
import { currentFinancialYearLabel } from "@/lib/dateMath";
// ─── Types ────────────────────────────────────────────────────────────────────

interface S80CItems {
  ppf: number;
  elss: number;
  lic: number;
  nsc: number;
  homeLoanPrincipal: number;
  tuitionFees: number;
  fd5yr: number;
}

interface S80DItems {
  selfFamilyPremium: number;
  selfFamilySenior: boolean;
  parentsPremium: number;
  parentsSenior: boolean;
  // The two claims that are not a premium (POST-A-862): a check-up on either side, and medical expenditure on a senior with no policy.
  selfFamilyCheckup: number;
  parentsCheckup: number;
  selfFamilyMedical: number;
  parentsMedical: number;
}

interface DeductionState {
  grossIncomePaise: number;
  // 80C items (all in paise)
  s80c: S80CItems;
  nps80ccd: number;
  // Section 80CCD(2) — employer NPS contribution. Unlike every other
  // Chapter VI-A deduction on this page, available under BOTH regimes
  // (see itr_engine.py's LIMIT_80CCD2_* constants for the cap split).
  employerNps80ccd2: number;
  // The salary the §80CCD(2) limit is a percentage of: basic pay plus dearness
  // allowance where the terms of employment count it (Explanation (ii) to
  // §80CCD). Zero is sent as "not entered", and the server then allows nothing
  // and says why (POST-A-719); it never falls back to the gross.
  salaryFor80ccd2Paise: number;
  isGovernmentEmployee: boolean;
  // 80D
  s80d: S80DItems;
  // 80G donations. THREE facts, not one: the percentage, whether the donee is
  // subject to the s.80G(4) qualifying limit (10% of adjusted GTI), and whether
  // the donation was paid in cash (s.80G(5D) bars over Rs 2,000 in cash).
  // paidInCash is TRI-STATE, matching the engine: null is "the CA has not
  // said", and nothing is deducted for a donation over Rs 2,000 until they do
  // (POST-A-998); it is a different fact from "paid by cheque". Typing it `boolean` and sending `false` when the box
  // was never ticked asserted a mode of payment nobody stated, and made the
  // engine's warning unreachable from this screen.
  donations: {
    description: string; amountPaise: number; deductionPct: 100 | 50;
    subjectToLimit: boolean; paidInCash: boolean | null;
  }[];
  // 80TTA/80TTB
  savingsInterestPaise: number;
  age: AgeInTheYear;
  isResident: boolean | null;
  // HRA (Section 10(13A))
  basicSalaryPaise: number;
  hraReceivedPaise: number;
  rentPaidPaise: number;
  cityType: "" | "metro" | "non-metro";
  // Section 24(b)
  homeLoanInterestPaise: number;
}

// ─── Display-only statutory limits (all in paise) ────────────────────────────
// Fixed reference figures for the "Limit:"/"Remaining:" UI labels only — never
// used to compute eligibility or tax. The actual eligible/capped amount for
// each section comes from computeITR()'s response (old-regime deductions),
// which is the only place these limits are applied.
const LIMIT_80C = 150000 * 100;
const LIMIT_NPS = 50000 * 100;
const LIMIT_80D_SELF = 25000 * 100;
const LIMIT_80D_SELF_SENIOR = 50000 * 100;
const LIMIT_80D_PARENTS = 25000 * 100;
const LIMIT_80D_PARENTS_SENIOR = 50000 * 100;
const LIMIT_80TTA = 10000 * 100;
const LIMIT_80TTB = 50000 * 100;
const LIMIT_24B = 200000 * 100;

/** Integer paise to ₹ display */
function fmtP(paise: number): string {
  const rupees = Math.floor(Math.abs(paise) / 100);
  const p = Math.abs(paise) % 100;
  const s = rupees.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return (paise < 0 ? "-₹" : "₹") + s + "." + String(p).padStart(2, "0");
}

/** ₹ input → paise, or null when the text is not an amount.
 *
 *  Through the one parser. `Math.round(parseFloat(rs || "0") * 100)` read
 *  "1,25,000" as ₹1 and — because the field was `type="number"`, which reports
 *  an empty string for anything the browser cannot parse — read it as ₹0 in
 *  practice. A deduction silently reading zero is the expensive direction: the
 *  CA sees the section they filled in and the tax computed as though they had
 *  not. */
function rsToPaise(rs: string): number | null {
  const p = paiseFromRupeeInput(rs.replace(/[\s₹]/g, ""));
  return p === null || p < 0 ? null : p;
}

/** paise → ₹ string for input */
function paiseToRsStr(p: number): string {
  return p === 0 ? "" : rupeeInputFromPaise(p);
}

// ─── Input ────────────────────────────────────────────────────────────────────
function PaiseInput({ label, valuePaise, onChange, note }: {
  label: string; valuePaise: number; onChange: (p: number) => void; note?: string;
}) {
  const [raw, setRaw] = useState(paiseToRsStr(valuePaise));
  // An unreadable amount is SHOWN, not swallowed. It does not reach onChange,
  // so the figure the page computes on is the last one that was an amount —
  // and the red field says which box disagrees with it.
  const [bad, setBad] = useState(false);
  return (
    <div className="flex items-center justify-between gap-4 py-2 border-b border-ps-border last:border-0">
      <div>
        <span className="text-sm text-ps-body">{label}</span>
        {note && <span className="block text-xs text-ps-hint">{note}</span>}
        {bad && <span className="block text-xs text-state-problem">Not an amount — enter rupees, like 150000 or 150000.50.</span>}
      </div>
      <div className="flex items-center gap-1 shrink-0">
        <span className="text-sm text-ps-hint">₹</span>
        <Input aria-label={label}
          type="text" inputMode="decimal" value={raw}
          onChange={e => {
            setRaw(e.target.value);
            const p = rsToPaise(e.target.value);
            setBad(p === null);
            if (p !== null) onChange(p);
          }}
          invalid={bad}
          className="w-28 text-right px-2 py-1"
          placeholder="0"
        />
      </div>
    </div>
  );
}

/** A heading over the sections that belong together. */
function SectionHeading({ icon: Icon, children }: { icon: typeof PiggyBank; children: React.ReactNode }) {
  return (
    <h2 className="flex items-center gap-2.5 pt-1 text-sm font-bold text-ps-ink">
      <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-brand-light bg-brand-surface">
        <Icon size={15} className="text-brand" aria-hidden />
      </span>
      {children}
    </h2>
  );
}

function SectionCard({ title, children, eligible, limit, entered }: {
  title: string; children: React.ReactNode;
  /** Null where no answer has been worked out: a nil here read as nothing allowed. */
  eligible?: number | null; limit?: number; entered?: number;
}) {
  // A section starts closed and says what it is worth in its header (POST-A-681, the owner's choice of 11-12-2026, IST), so the
  // planner reads as its headings and the person opens the ones the client claims.
  const [open, setOpen] = useState(false);
  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open}
        className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left hover:bg-ps-bg">
        <span className="font-medium text-ps-ink text-sm">{title}</span>
        <div className="flex shrink-0 items-center gap-3">
          {eligible !== undefined && (
            <span className="whitespace-nowrap text-xs text-state-ready font-medium">Eligible: {eligible === null ? "—" : fmtP(eligible)}</span>
          )}
          {open ? <ChevronUp size={15} className="text-ps-hint" /> : <ChevronDown size={15} className="text-ps-hint" />}
        </div>
      </button>
      {open && (
        <div className="px-4 pb-4">
          {(limit !== undefined || entered !== undefined) && (
            <div className="flex gap-4 text-xs text-ps-label mb-3">
              {limit !== undefined && <span>Limit: {fmtP(limit)}</span>}
              {entered !== undefined && <span>Entered: {fmtP(entered)}</span>}
              {eligible !== undefined && eligible !== null && limit !== undefined && (
                <span className="text-brand">Remaining: {fmtP(Math.max(0, limit - eligible))}</span>
              )}
            </div>
          )}
          {children}
        </div>
      )}
    </div>
  );
}

// ─── Main ─────────────────────────────────────────────────────────────────────

const DEFAULT_STATE: DeductionState = {
  grossIncomePaise: 0,
  s80c: { ppf: 0, elss: 0, lic: 0, nsc: 0, homeLoanPrincipal: 0, tuitionFees: 0, fd5yr: 0 },
  nps80ccd: 0,
  employerNps80ccd2: 0,
  salaryFor80ccd2Paise: 0,
  isGovernmentEmployee: false,
  s80d: { selfFamilyPremium: 0, selfFamilySenior: false, parentsPremium: 0, parentsSenior: false,
    selfFamilyCheckup: 0, parentsCheckup: 0, selfFamilyMedical: 0, parentsMedical: 0 },
  donations: [],
  savingsInterestPaise: 0,
  age: "",
  isResident: null,
  basicSalaryPaise: 0,
  hraReceivedPaise: 0,
  rentPaidPaise: 0,
  cityType: "",
  homeLoanInterestPaise: 0,
};

/** The Section 80 deductions planner for one client. The firm page passes no client and keeps its picker; a client's Tax passes the client, and the picker and
 *  the page's own heading are not drawn (the owner's rule of 11-12-2026, IST: a tool opens where the client is). */
export default function DeductionsPlanner({ clientId: fixedClientId }: { clientId?: string }) {
  const [clients, setClients] = useState<Client[]>([]);
  const [pickedClientId, setClientId] = useState("");
  const clientId = fixedClientId ?? pickedClientId;
  const [state, setState] = useState<DeductionState>(DEFAULT_STATE);
  const [saving, setSaving] = useState(false);
  // What the last save said, and whether it was a refusal: a refused save was drawn in the "saved" green (POST-A-669).
  const [saveMsg, setSaveMsg] = useState<{ text: string; refused: boolean } | null>(null);
  const [notes, setNotes] = useState("");

  const [oldResult, setOldResult] = useState<ITRComputeResult | null>(null);
  const [newResult, setNewResult] = useState<ITRComputeResult | null>(null);
  const [computing, setComputing] = useState(false);
  const [computeError, setComputeError] = useState<string | null>(null);

  useEffect(() => {
    getClients().then(c => {
      setClients(c);
      // sweep-income-tax-hub-04/05: preselect from ?client_id= when arriving
      // from a client's own workspace; otherwise start on "Select client…"
      // rather than silently defaulting to the first client in the list.
      const presetId = new URLSearchParams(window.location.search).get("client_id");
      if (presetId && c.some(x => x.id === presetId)) setClientId(presetId);
    }).catch(() => {});
  }, []);

  const upd = useCallback((patch: Partial<DeductionState>) => setState(s => ({ ...s, ...patch })), []);

  // Raw entered totals — plain sums of user input for display, not eligibility decisions.
  const total80cRaw = Object.values(state.s80c).reduce((a, b) => a + b, 0);

  // ── Server-side computation ───────────────────────────────────────────────
  // Two calls (old/new regime) since /api/income-tax/compute takes one regime
  // at a time — same pattern as clients/[id]/tax/computation/page.tsx.
  //
  // Debounced AND keyed on the REQUEST, not on `state` (IT-34). The effect
  // used to depend on the whole of `state`, which changes on every keystroke
  // in every field — so typing a donation's DESCRIPTION, which no computation
  // reads (`Donation80G.description` is carried on the dataclass and never
  // referenced in itr_engine.py), fired two RBAC-gated backend calls per
  // character 400ms later. The debounce made that survivable and did not make
  // it right: a description typed slowly is one round trip per word.
  //
  // The dependency is the request itself, serialised — the RULE, not a list of
  // twenty field names that would go stale the first time a field is added.
  const baseReq = useMemo(() => {
    return {
      gross_salary_paise: state.grossIncomePaise,
      ...ageAsSent(state.age),
      is_resident: state.isResident === true,
      s80c: {
        ppf_paise: state.s80c.ppf,
        elss_paise: state.s80c.elss,
        lic_paise: state.s80c.lic,
        nsc_paise: state.s80c.nsc,
        home_loan_principal_paise: state.s80c.homeLoanPrincipal,
        tuition_fees_paise: state.s80c.tuitionFees,
        fd_5yr_paise: state.s80c.fd5yr,
      },
      nps_80ccd1b_paise: state.nps80ccd,
      employer_nps_80ccd2_paise: state.employerNps80ccd2,
      salary_for_80ccd2_paise: state.salaryFor80ccd2Paise > 0 ? state.salaryFor80ccd2Paise : null,
      is_government_employee: state.isGovernmentEmployee,
      s80d: {
        self_family_premium_paise: state.s80d.selfFamilyPremium,
        self_family_is_senior: state.s80d.selfFamilySenior,
        parents_premium_paise: state.s80d.parentsPremium,
        parents_is_senior: state.s80d.parentsSenior,
        self_family_preventive_paise: state.s80d.selfFamilyCheckup,
        parents_preventive_paise: state.s80d.parentsCheckup,
        // Counted for a senior citizen alone, so its box shows, and it is sent, only for a side marked senior.
        self_family_medical_paise: state.s80d.selfFamilySenior ? state.s80d.selfFamilyMedical : 0,
        parents_medical_paise: state.s80d.parentsSenior ? state.s80d.parentsMedical : 0,
      },
      donations_80g: state.donations.map(d => ({
        description: d.description,
        amount_paise: d.amountPaise,
        deduction_pct: d.deductionPct,
        subject_to_qualifying_limit: d.subjectToLimit,
        paid_in_cash: d.paidInCash,
      })),
      savings_interest_80tta_paise: state.savingsInterestPaise,
      hra: {
        basic_salary_paise: state.basicSalaryPaise,
        hra_received_paise: state.hraReceivedPaise,
        rent_paid_paise: state.rentPaidPaise,
        is_metro: state.cityType === "metro",
      },
      home_loan_interest_24b_paise: state.homeLoanInterestPaise,
    };
  }, [state]);

  // What the SERVER's answer actually depends on. The donation descriptions
  // are stripped because nothing downstream reads them — see the note above —
  // so an edit to one must not re-fire the computation. They are still SENT,
  // because the request shape is the API's and this is a dependency key, not
  // a payload.
  const computeKey = useMemo(() => JSON.stringify({
    ...baseReq,
    donations_80g: baseReq.donations_80g.map(d => ({
      amount_paise: d.amount_paise,
      deduction_pct: d.deduction_pct,
      subject_to_qualifying_limit: d.subject_to_qualifying_limit,
      paid_in_cash: d.paid_in_cash,
    })),
  }), [baseReq]);

  // What the tax turns on and no record holds: nothing is worked out, and no figure is shown, until it is said (POST-A-998).
  const unsaid = state.isResident === null ? RESIDENCE_NOT_SAID : !state.age ? AGE_NOT_SAID : state.rentPaidPaise > 0 && !state.cityType ? cityNotSaid(currentFinancialYearLabel()) : null;
  useEffect(() => {
    let cancelled = false;
    if (unsaid) { setOldResult(null); setNewResult(null); setComputeError(null); setComputing(false); return; }

    const timer = setTimeout(() => {
      if (cancelled) return;
      setComputing(true);
      setComputeError(null);
      Promise.all([
        computeITR({ ...baseReq, use_new_regime: false }),
        computeITR({ ...baseReq, use_new_regime: true }),
      ]).then(([oldR, newR]) => {
        if (cancelled) return;
        setOldResult(oldR);
        setNewResult(newR);
      }).catch(e => {
        if (cancelled) return;
        // No figure stands over what could not be worked out: nil tax under both regimes, and "both come to the same", was what a refusal showed (POST-A-998).
        setOldResult(null); setNewResult(null);
        setComputeError(e instanceof Error ? e.message : "Computation failed");
      }).finally(() => {
        if (!cancelled) setComputing(false);
      });
    }, 400);

    return () => { cancelled = true; clearTimeout(timer); };
    // `baseReq` is intentionally absent: it is rebuilt on every `state` change
    // and `computeKey` is the part of it the server's answer depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [computeKey, unsaid]);

  // Old regime is the only response with non-zero Chapter VI-A deductions —
  // the new regime disallows all of these except the standard deduction AND
  // Section 80CCD(2) (see itr_engine.py's regime-conditional deduction block).
  const elig80c = oldResult?.deductions?.s80c_paise ?? 0;
  const eligNps = oldResult?.deductions?.s80ccd_paise ?? 0;
  // 80CCD(2) is identical in both regime responses (survives 115BAC) — read
  // from newResult so it's populated even before an old-regime call resolves.
  const eligCcd2 = newResult?.deductions?.s80ccd2_paise ?? 0;
  const elig80d = oldResult?.deductions?.s80d_paise ?? 0;
  const elig80g = oldResult?.deductions?.s80g_paise ?? 0;
  const eligTta = oldResult?.deductions?.s80tta_paise ?? 0;
  const hraExemption = oldResult?.deductions?.hra_paise ?? 0;
  const elig24b = oldResult?.deductions?.s24b_paise ?? 0;
  const standardDed = newResult?.income?.standard_deduction_paise ?? 0;
  const totalDeductions = oldResult?.income?.total_deductions_paise ?? 0;

  const netTaxableNew = newResult?.income?.taxable_income_paise ?? 0;
  const netTaxableOld = oldResult?.income?.taxable_income_paise ?? 0;
  const newRegimeTax = newResult?.tax?.total_tax_paise ?? 0;
  const oldRegimeTax = oldResult?.tax?.total_tax_paise ?? 0;
  const fy = newResult?.fy || oldResult?.fy || "";
  const say = actWords(fy);
  const ratesVerified = (newResult?.rates_verified ?? true) && (oldResult?.rates_verified ?? true);

  const worked = oldResult !== null && newResult !== null;
  const eligibleNow = (paise: number) => (worked ? paise : null);
  const recommended = newRegimeTax <= oldRegimeTax ? "new" : "old";

  /** IT-20. WHAT THE SERVER SAID, on the second screen that computes.
   *
   *  `itr_engine` raises a sentence wherever an unverified conservative
   *  choice actually costs the client something. IT-20 named §80CCD(2)'s 10%
   *  cap on the new regime, which went when the proviso giving 14% from FY
   *  2024-25 was read (17-12-2026); the rule stands for every other warning.
   *
   *  The computation tab has rendered these since IT-05. This planner read
   *  `deductions.*` and dropped `warnings` on the floor, so a CA planning a
   *  salary package here saw the smaller deduction and no reason for it. It is
   *  the whole list rather than that one sentence: a screen filtering the
   *  server's warnings decides which of them a CA may see, which is a second
   *  copy of the engine's judgement.
   *
   *  BOTH regimes are computed here and several warnings are common to the
   *  two, so they are deduplicated — and the ORDER is the engine's, new regime
   *  first, because a regime-specific sentence reads oddly ahead of a general
   *  one. */
  const serverWarnings = useMemo(() => {
    const seen = new Set<string>();
    return [...(newResult?.warnings ?? []), ...(oldResult?.warnings ?? [])]
      .filter(w => (seen.has(w) ? false : (seen.add(w), true)));
  }, [newResult, oldResult]);

  const selfLimit = state.s80d.selfFamilySenior ? LIMIT_80D_SELF_SENIOR : LIMIT_80D_SELF;
  const parentsLimit = state.s80d.parentsSenior ? LIMIT_80D_PARENTS_SENIOR : LIMIT_80D_PARENTS;
  const isSenior = state.age === "60_to_80" || state.age === "80_or_more";
  const ttaLimit = isSenior ? LIMIT_80TTB : LIMIT_80TTA;

  async function handleSave() {
    if (!clientId || !oldResult || !newResult) return;
    setSaving(true);
    try {
      await saveTaxPlanningRecord({
        client_id: clientId,
        financial_year: fy,
        gross_income_paise: state.grossIncomePaise,
        ppf_paise: state.s80c.ppf,
        elss_paise: state.s80c.elss,
        lic_paise: state.s80c.lic,
        nsc_paise: state.s80c.nsc,
        home_loan_principal_paise: state.s80c.homeLoanPrincipal,
        tuition_fees_paise: state.s80c.tuitionFees,
        other_80c_paise: state.s80c.fd5yr,
        hra_paise: hraExemption,
        nps_80ccd_paise: state.nps80ccd,
        // What was entered for section 80D, in all, as the other fields of this record are.
        health_insurance_80d_paise: baseReq.s80d.self_family_premium_paise + baseReq.s80d.parents_premium_paise
          + baseReq.s80d.self_family_preventive_paise + baseReq.s80d.parents_preventive_paise
          + baseReq.s80d.self_family_medical_paise + baseReq.s80d.parents_medical_paise,
        home_loan_interest_24b_paise: state.homeLoanInterestPaise,
        regime: recommended,
        tax_paise: recommended === "new" ? newRegimeTax : oldRegimeTax,
      });
      setSaveMsg({ text: "Saved successfully", refused: false });
      setTimeout(() => setSaveMsg(null), 3000);
    } catch (e) {
      setSaveMsg({ text: e instanceof Error ? e.message : "Save failed", refused: true });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 md:p-6 max-w-6xl mx-auto space-y-5"}>
      {!fixedClientId && (
      <PageHeader
        title={say("Chapter VI-A Deductions Planner")}
        subtitle="IT Act — Compute deductions and compare tax regimes"
        actions={
          <div className="flex items-center gap-2">
            <ClientLookup
              clients={clients}
              value={clientId}
              onChange={setClientId}
              ariaLabel="Client"
              placeholder="Select client…"
            />
          </div>
        }
      />
      )}

      {!ratesVerified && fy && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3 text-sm text-state-attention">
          FY {fy} statutory rates are carried forward from the last verified year, pending confirmation
          against the official Finance Act / CBDT circulars for {fy}. Do not rely on these figures for
          filing until verified.
        </div>
      )}

      {/* IT-20 — the engine's own sentences, which this screen used to drop.
          Beside the rates banner rather than at the bottom: a §80CCD(2) cap
          that costs money changes what a CA plans, so it belongs where they
          make the decision, not under the result. */}
      {serverWarnings.length > 0 && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3 space-y-1.5">
          {serverWarnings.map((w, i) => (
            <p key={i} className="text-xs text-state-attention">⚠ {w}</p>
          ))}
        </div>
      )}

      {/* The sections on the left under four headings and the tax they add up to beside them, kept in view while a figure is
          typed (POST-A-681, 11-12-2026, IST); on a phone the summary follows the sections and a bar at the bottom keeps the two
          regimes' tax in view. */}
      <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_22rem] lg:items-start lg:gap-5">
      <div className="space-y-5">
      {/* Gross Income */}
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <PaiseInput label="Gross Total Income (₹)" valuePaise={state.grossIncomePaise}
          onChange={v => upd({ grossIncomePaise: v })}
          note="Before any deductions" />
        <div className="mt-3 grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <AgeQuestion value={state.age} onChange={age => upd({ age })} />
          <AskYesNo label="Resident in India in the year" value={state.isResident} onChange={isResident => upd({ isResident })} />
        </div>
      </div>

      {/* Standard Deduction */}
      <div className="bg-brand-surface border border-brand-light rounded-xl px-4 py-3 flex items-center justify-between">
        <span className="text-sm text-brand-dark">Standard Deduction (New Regime, FY {fy || "—"})</span>
        <span className="font-semibold text-brand-dark">{worked ? fmtP(standardDed) : "—"}</span>
      </div>

      <SectionHeading icon={PiggyBank}>Investments and pension</SectionHeading>
      {/* 80C */}
      <SectionCard title={say("Section 80C — Investments & Payments")} eligible={eligibleNow(elig80c)} limit={LIMIT_80C} entered={total80cRaw}>
        {(Object.keys(state.s80c) as (keyof S80CItems)[]).map(k => {
          const labels: Record<keyof S80CItems, string> = {
            ppf: "PPF", elss: "ELSS", lic: "LIC Premium", nsc: "NSC",
            homeLoanPrincipal: "Home Loan Principal Repayment",
            tuitionFees: "Tuition Fees (2 children)", fd5yr: "5-Year Tax Saver FD",
          };
          return (
            <PaiseInput key={k} label={labels[k]} valuePaise={state.s80c[k]}
              onChange={v => upd({ s80c: { ...state.s80c, [k]: v } })} />
          );
        })}
      </SectionCard>

      {/* 80CCD(1B) NPS */}
      <SectionCard title={say("Section 80CCD(1B) — NPS (additional)")} eligible={eligibleNow(eligNps)} limit={LIMIT_NPS} entered={state.nps80ccd}>
        <PaiseInput label={say("NPS Contribution (over 80C)")} valuePaise={state.nps80ccd}
          onChange={v => upd({ nps80ccd: v })} />
      </SectionCard>

      {/* 80CCD(2) Employer NPS — available under BOTH regimes */}
      <SectionCard
        title={say("Section 80CCD(2) — Employer NPS (both regimes)")}
        eligible={eligibleNow(eligCcd2)} entered={state.employerNps80ccd2}
      >
        <PaiseInput label="Employer's NPS Contribution" valuePaise={state.employerNps80ccd2}
          onChange={v => upd({ employerNps80ccd2: v })}
          note="Capped at a percentage of the salary below, which the computation applies for the regime and the year" />
        <PaiseInput label="Salary for this limit (basic pay plus DA)" valuePaise={state.salaryFor80ccd2Paise}
          onChange={v => upd({ salaryFor80ccd2Paise: v })}
          note="DA counts only where the terms of employment say so; other allowances are left out. Without it, nothing is allowed" />
        <div className="flex items-center justify-between py-2">
          <span className="text-sm text-ps-body">Government Employee</span>
          <input type="checkbox" aria-label="Government employee" checked={state.isGovernmentEmployee}
            onChange={e => upd({ isGovernmentEmployee: e.target.checked })} />
        </div>
        <p className="text-xs text-ps-hint mt-1">
          {say("Unlike every other deduction on this page, Section 80CCD(2) reduces tax under both the old and new regime.")}
        </p>
      </SectionCard>

      <SectionHeading icon={HeartPulse}>Health insurance</SectionHeading>
      {/* 80D */}
      <SectionCard title={say("Section 80D — Health Insurance")} eligible={eligibleNow(elig80d)}>
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm text-ps-body">Self + Family Premium</span>
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-1 text-xs text-ps-label">
                <input type="checkbox" checked={state.s80d.selfFamilySenior}
                  onChange={e => upd({ s80d: { ...state.s80d, selfFamilySenior: e.target.checked } })} />
                Senior (₹50k limit)
              </label>
            </div>
          </div>
          <PaiseInput label="Premium Amount" valuePaise={state.s80d.selfFamilyPremium}
            onChange={v => upd({ s80d: { ...state.s80d, selfFamilyPremium: v } })}
            note={`Limit: ${fmtP(selfLimit)}`} />
          <PaiseInput label="Health Check-up, Self + Family" valuePaise={state.s80d.selfFamilyCheckup}
            onChange={v => upd({ s80d: { ...state.s80d, selfFamilyCheckup: v } })}
            note="₹5,000 in all with the parents' check-up, inside the limit" />
          {state.s80d.selfFamilySenior && (
            <PaiseInput label="Medical Expenditure, Self + Family" valuePaise={state.s80d.selfFamilyMedical}
              onChange={v => upd({ s80d: { ...state.s80d, selfFamilyMedical: v } })}
              note="On a senior citizen with no health insurance; shares the limit with the premium" />
          )}
          <div className="flex items-center justify-between">
            <span className="text-sm text-ps-body">Parents Premium</span>
            <label className="flex items-center gap-1 text-xs text-ps-label">
              <input type="checkbox" checked={state.s80d.parentsSenior}
                onChange={e => upd({ s80d: { ...state.s80d, parentsSenior: e.target.checked } })} />
              Senior parents (₹50k limit)
            </label>
          </div>
          <PaiseInput label="Parents Premium Amount" valuePaise={state.s80d.parentsPremium}
            onChange={v => upd({ s80d: { ...state.s80d, parentsPremium: v } })}
            note={`Limit: ${fmtP(parentsLimit)}`} />
          <PaiseInput label="Health Check-up, Parents" valuePaise={state.s80d.parentsCheckup}
            onChange={v => upd({ s80d: { ...state.s80d, parentsCheckup: v } })}
            note="₹5,000 in all with your own side's check-up, inside the limit" />
          {state.s80d.parentsSenior && (
            <PaiseInput label="Medical Expenditure, Parents" valuePaise={state.s80d.parentsMedical}
              onChange={v => upd({ s80d: { ...state.s80d, parentsMedical: v } })}
              note="On a senior citizen parent with no health insurance; shares the limit with the premium" />
          )}
        </div>
      </SectionCard>

      <SectionHeading icon={HandHeart}>Donations and interest</SectionHeading>
      {/* 80G */}
      <SectionCard title={say("Section 80G — Donations")} eligible={eligibleNow(elig80g)}>
        <div className="space-y-2">
          {state.donations.map((d, i) => (
            // A phone wraps a donation over several lines and lets a long choice shrink to the card: in one line the five
            // boxes ran about 600 pixels past a phone's edge (POST-B-280).
            <div key={i} className="flex gap-2 items-center max-lg:flex-wrap">
              <Input aria-label={`Fund or trust name, donation ${i + 1}`} type="text" value={d.description}
                onChange={e => { const ds = [...state.donations]; ds[i].description = e.target.value; upd({ donations: ds }); }}
                placeholder="Fund/Trust name"
                className="flex-1 max-lg:min-w-[12rem] px-2 py-1 w-auto" />
              <Input aria-label={`Donation amount (₹), donation ${i + 1}`} type="number" min="0" value={d.amountPaise / 100}
                onChange={e => {
                  // A s.80G donation deducted at 100% or 50% of a mis-read
                  // amount is a deduction claimed on a number nobody entered.
                  // Keeping the previous value is right for a live field: the
                  // CA is mid-keystroke, not submitting.
                  const paise = paiseFromRupeeInput(e.target.value || "0");
                  if (paise === null) return;
                  const ds = [...state.donations]; ds[i].amountPaise = paise; upd({ donations: ds });
                }}
                placeholder="₹"
                className="w-24 px-2 py-1" />
              <Select value={d.deductionPct}
                onChange={e => { const ds = [...state.donations]; ds[i].deductionPct = parseInt(e.target.value) as 100 | 50; upd({ donations: ds }); }}
                aria-label={`Donation ${i + 1} deduction percentage`}
                className="max-lg:max-w-full pl-2 py-1 w-auto">
                <option value={100}>100%</option>
                <option value={50}>50%</option>
              </Select>
              {/* The other half of s.80G, which the form never asked for. The
                  percentage and the qualifying limit are independent facts
                  about the DONEE, and the section's four categories are their
                  product. Without this every donation was deducted at its
                  percentage uncapped: Rs 9,00,000 at 50% gave a Rs 4,50,000
                  deduction against a Rs 10,00,000 salary. */}
              <Select value={d.subjectToLimit ? "limited" : "unlimited"}
                onChange={e => { const ds = [...state.donations]; ds[i].subjectToLimit = e.target.value === "limited"; upd({ donations: ds }); }}
                aria-label={`Donation ${i + 1} qualifying limit`}
                title={say("Section 80G(4) caps donations in the residual category at 10% of adjusted gross total income. A donee that section does not name, such as the PM National Relief Fund, is not capped.")}
                className="max-lg:max-w-full pl-2 py-1 w-auto">
                <option value="limited">Subject to 10% limit</option>
                <option value="unlimited">No qualifying limit</option>
              </Select>
              {/* s.80G(5D): no deduction for a cash donation over Rs 2,000.
                  THREE options, not a checkbox. An unticked box said "not paid
                  in cash" about a donation nobody had asked the mode of. */}
              <Select value={d.paidInCash === null ? "unstated" : d.paidInCash ? "cash" : "not-cash"}
                onChange={e => {
                  const v = e.target.value;
                  const ds = [...state.donations];
                  ds[i].paidInCash = v === "unstated" ? null : v === "cash";
                  upd({ donations: ds });
                }}
                aria-label={`Donation ${i + 1} mode of payment`}
                title={say("Section 80G(5D) — no deduction for a donation over Rs 2,000 paid in cash. Nothing is deducted for it until you say how it was paid.")}
                className="max-lg:max-w-full pl-2 py-1 w-auto">
                <option value="unstated">How was it paid?</option>
                <option value="not-cash">Not paid in cash</option>
                <option value="cash">Paid in cash</option>
              </Select>
              <button onClick={() => upd({ donations: state.donations.filter((_, j) => j !== i) })}
                aria-label={`Remove donation ${i + 1}`}
                className="text-ps-hint hover:text-state-problem text-xs max-lg:p-2">✕</button>
            </div>
          ))}
          <button onClick={() => upd({ donations: [...state.donations, { description: "", amountPaise: 0, deductionPct: 100, subjectToLimit: true, paidInCash: null }] })}
            className="text-xs text-link hover:underline">+ Add Donation</button>
          <p className="text-2xs text-ps-label pt-1">
            {say("Section 80G(4) caps the total of the limited donations at 10% of adjusted gross total income. Section 80G(5D) disallows a cash donation over ₹2,000 outright. Both are applied server-side; the computed figure shows what was allowed. A donation over ₹2,000 whose mode of payment is left unstated is still deducted — and the computation comes back with a warning saying so, because a zero for &ldquo;paid by cheque&rdquo; and a zero for &ldquo;nobody said&rdquo; must not be the same number.")}
          </p>
        </div>
      </SectionCard>

      {/* 80TTA / 80TTB */}
      <SectionCard title={isSenior ? say("Section 80TTB — Interest Income (Senior)") : say("Section 80TTA — Savings Interest")}
        eligible={eligibleNow(eligTta)} limit={ttaLimit} entered={state.savingsInterestPaise}>
        <PaiseInput label="Savings Account Interest" valuePaise={state.savingsInterestPaise}
          onChange={v => upd({ savingsInterestPaise: v })} />
      </SectionCard>

      <SectionHeading icon={Home}>Housing</SectionHeading>
      {/* HRA — IT Act Section 10(13A) */}
      <SectionCard title={say("HRA Exemption — Section 10(13A) (Old Regime Only)")} eligible={eligibleNow(hraExemption)}>
        <div className="space-y-1">
          <PaiseInput label="Basic Salary" valuePaise={state.basicSalaryPaise}
            onChange={v => upd({ basicSalaryPaise: v })} />
          <PaiseInput label="HRA Received from Employer" valuePaise={state.hraReceivedPaise}
            onChange={v => upd({ hraReceivedPaise: v })} />
          <PaiseInput label="Actual Rent Paid" valuePaise={state.rentPaidPaise}
            onChange={v => upd({ rentPaidPaise: v })} />
          <div className="py-2 flex items-center gap-4">
            <span className="text-sm text-ps-body">Where the rented house is</span>
            <label className="flex items-center gap-1 text-sm text-ps-label">
              <input type="radio" name="city" value="metro" checked={state.cityType === "metro"}
                onChange={() => upd({ cityType: "metro" })} /> {halfSalaryCities(currentFinancialYearLabel(), "or")} (50% of salary)
            </label>
            <label className="flex items-center gap-1 text-sm text-ps-label">
              <input type="radio" name="city" value="non-metro" checked={state.cityType === "non-metro"}
                onChange={() => upd({ cityType: "non-metro" })} /> Elsewhere (40%)
            </label>
          </div>
        </div>
      </SectionCard>

      {/* Section 24(b) */}
      <SectionCard title={say("Section 24(b) — Home Loan Interest (Self-Occupied)")} eligible={eligibleNow(elig24b)} limit={LIMIT_24B} entered={state.homeLoanInterestPaise}>
        <PaiseInput label="Home Loan Interest Paid" valuePaise={state.homeLoanInterestPaise}
          onChange={v => upd({ homeLoanInterestPaise: v })} />
      </SectionCard>

      </div>

      {/* Summary */}
      <div className="mt-5 lg:mt-0 lg:sticky lg:top-4 bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
        <h2 className="font-semibold text-ps-ink text-sm">Tax Summary</h2>
        {computeError && <p className="text-xs text-state-problem">{computeError}</p>}
        {unsaid && <p className="text-xs text-state-attention">{unsaid}</p>}
        {!worked && computing && (
          <LoadingRegion label="Computing both regimes" className="rounded-lg border border-ps-border px-4 py-3">
            <SkeletonText lines={2} />
          </LoadingRegion>
        )}
        {worked && (<>
        <div className="space-y-2 text-sm">
          <div className="flex justify-between"><span className="text-ps-label">Gross Total Income</span><span className="font-mono">{fmtP(state.grossIncomePaise)}</span></div>
          <div className="flex justify-between"><span className="text-ps-label">Total Deductions (Old Regime)</span><span className="font-mono text-state-ready">— {fmtP(totalDeductions)}</span></div>
          <div className="flex justify-between border-t pt-2"><span className="font-medium">Net Taxable Income (Old Regime)</span><span className="font-mono font-semibold">{fmtP(netTaxableOld)}</span></div>
          <div className="flex justify-between border-t pt-2"><span className="font-medium">Net Taxable Income (New Regime)</span><span className="font-mono font-semibold">{fmtP(netTaxableNew)}</span></div>
        </div>

        <div className="grid grid-cols-2 gap-3 mt-3">
          <div className={`rounded-lg p-3 border-2 ${recommended === "new" ? "border-state-ready bg-state-ready-surface" : "border-ps-border bg-ps-bg"}`}>
            <p className="text-xs font-medium text-ps-label mb-1">New Regime Tax {recommended === "new" && "✓ Recommended"}</p>
            <p className="text-xl font-bold font-mono text-ps-ink">{fmtP(newRegimeTax)}</p>
            <p className="text-xs text-ps-label mt-1">Taxable: {fmtP(netTaxableNew)}</p>
            {newResult && newRegimeTax === 0 && netTaxableNew > 0 && <p className="text-xs text-state-ready mt-1">{say("Rebate under §87A — NIL tax")}</p>}
          </div>
          <div className={`rounded-lg p-3 border-2 ${recommended === "old" ? "border-state-ready bg-state-ready-surface" : "border-ps-border bg-ps-bg"}`}>
            <p className="text-xs font-medium text-ps-label mb-1">Old Regime Tax {recommended === "old" && "✓ Recommended"}</p>
            <p className="text-xl font-bold font-mono text-ps-ink">{fmtP(oldRegimeTax)}</p>
            <p className="text-xs text-ps-label mt-1">Taxable: {fmtP(netTaxableOld)}</p>
          </div>
        </div>

        {computing ? (
          <LoadingRegion label="Computing both regimes" className="rounded-lg border border-ps-border px-4 py-3">
            <SkeletonText lines={2} />
          </LoadingRegion>
        ) : (
          <div className="rounded-lg px-4 py-3 text-sm font-medium bg-state-ready-surface text-state-ready">
            {/* Equal tax is not a saving: "saves ₹0.00 more" read as a recommendation where there is none. */}
            {newRegimeTax === oldRegimeTax
              ? <>Both regimes come to the same tax.</>
              : <>Recommendation: <strong>{recommended === "new" ? "New Regime" : "Old Regime"}</strong> saves {fmtP(Math.abs(newRegimeTax - oldRegimeTax))} more in taxes.</>}
          </div>
        )}
        </>)}

        <div>
          <label className="text-xs font-medium text-ps-body block mb-1">Notes</label>
          <Textarea aria-label="Notes" rows={2} value={notes} onChange={e => setNotes(e.target.value)}
            className="resize-none"
            placeholder="Planning notes…" />
        </div>

        <Button variant="plain" size="none" onClick={handleSave} disabled={saving || !clientId || computing || !oldResult || !newResult}
          className="flex items-center gap-2 px-4 py-2 bg-gold text-brand-dark text-sm rounded-lg hover:bg-gold-hover disabled:opacity-60">
          <Save size={15} /> {saving ? "Saving…" : "Save for Client"}
        </Button>
        {saveMsg && (saveMsg.refused
          ? <p role="alert" className="text-xs text-state-problem">{saveMsg.text}</p>
          : <p role="status" className="text-xs text-state-ready">{saveMsg.text}</p>)}
      </div>
      </div>

      {/* On a phone the summary is below the sections, so the two regimes' tax stays in view at the bottom of the screen. */}
      {/* Only once both regimes are computed: a figure not yet worked out is never shown as one. */}
      {oldResult && newResult && !computing && (
        <div className="sticky bottom-0 z-10 -mx-4 border-t border-ps-border bg-white px-4 py-2.5 lg:hidden print:hidden">
          <div className="flex items-center justify-between gap-3 text-xs">
            <span className="text-ps-label">New regime <strong className="font-mono text-ps-ink">{fmtP(newRegimeTax)}</strong></span>
            <span className="text-ps-label">Old regime <strong className="font-mono text-ps-ink">{fmtP(oldRegimeTax)}</strong></span>
            <span className="font-semibold text-state-ready">
              {newRegimeTax === oldRegimeTax ? "The same under both" : `${newRegimeTax < oldRegimeTax ? "New" : "Old"} is lower`}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
