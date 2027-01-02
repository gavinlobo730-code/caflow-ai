"use client";

import dynamic from "next/dynamic";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { GoodsCarriagesEditor, type Carriage } from "@/components/tax/GoodsCarriagesEditor";
import { HowThisScreenWorks } from "@/components/help/HelpProvider";
import { PartnerPaymentsEditor } from "@/components/tax/PartnerPaymentsEditor";
import { partnerPaymentsBody, type PartnerRow } from "@/lib/tax/partnerPayments";
import type { DonationRow } from "@/lib/tax/donations";
import type { PresumptiveResult } from "@/lib/tax/presumptive";
import { NO_80D_CLAIMS, section80dAmounts, section80dBody, section80dFields } from "@/lib/tax/section80dClaims";
import { MatCreditRows, matCreditPayload, matCreditProblem, type MatCreditRow } from "@/components/tax/MinimumTaxAnswer";
import AisComputationLinesPanel from "@/components/tax/AisComputationLines";
import HousePropertyWorksheet from "@/components/tax/HousePropertyWorksheet";
import SalaryWorksheet from "@/components/tax/SalaryWorksheet";
import ForeignTaxCreditWorksheet from "@/components/tax/ForeignTaxCreditWorksheet";
import ForeignAssetsWorksheet from "@/components/tax/ForeignAssetsWorksheet";
import { AskedWorksheet } from "@/components/tax/AskedWorksheet";
import { StartupSharesPanel, useStartupShares } from "@/components/tax/StartupShares";
import { AskYesNo } from "@/components/ui/ask-yes-no";
import { AGE_NOT_SAID, AgeQuestion, RESIDENCE_NOT_SAID, ageAsSent, cityNotSaid, type AgeInTheYear } from "@/components/tax/WhoIsAssessed";
import { CompanyQuestions, CompanyRegimePicker, useCompanyRegime } from "@/components/tax/CompanyRegime";
import { SocietyRegimePicker, TrustAndSocietyQuestions, useTrustAndSociety } from "@/components/tax/TrustAndSociety";
import { useEffect, useRef, useState, useCallback } from "react";
import { Plus, Loader2, ChevronDown, ChevronUp, AlertTriangle, CheckCircle, Save } from "lucide-react";
import { LossUses, type LossUsesState } from "@/components/tax/LossUses";
import { LossAssessment } from "@/components/tax/LossAssessmentModal";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { LossPeriods, RecordLossForm, lossLabel, type LossTypeRule } from "@/components/tax/RecordLossForm";
import { GAINS_BOXES, LossesAgainstGains, NO_GAINS_CHOICE } from "@/components/tax/LossSetOffWorking";
import { lossUsesOf, type LossUse, type LossUsesView } from "@/lib/tax/lossUses";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { usePermissions } from "@/lib/auth/AuthContext";
import { assessmentYearFor } from "@/lib/dates/periods";
import { formatDate } from "@/lib/dates/format";
import { api } from "@/lib/api";
import RegimeElectionPanel from "@/components/tax/RegimeElectionPanel";
import { YearPicker } from "@/components/ui/year-picker";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { toast } from "@/components/ui/use-toast";
import { EmptyState } from "@/components/ui/states";
import type { ClaimableCredit } from "@/lib/tax/claimableCredit";
import { statusWords } from "@/lib/text/statusWords";

import { RETURN_YEAR_LABEL, returnYearText } from "@/lib/income-tax/assessmentYear";
import { useGainsBeforeSplit, type GainBox, type SupportedFY } from "@/lib/tax/gainsBeforeSplit"; // the years offered are the server's
import { ClaimableCreditPanel } from "@/components/tax/ClaimableCreditPanel";
import { DisallowancesSection } from "@/components/tax/DisallowancesSection";
import { PAYABLE_LABEL, REFUND_LABEL, apiFetch, paise, regimeLabel, type BFLoss, type ComputeResult, type Disallowance, type Snapshot } from "@/components/tax/computationShared";
import { actWords, halfSalaryCities } from "@/lib/incomeTax/actWords";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Modal } from "@/components/ui/modal";
import type { Answer, Body } from "@/lib/api/contract";

// Loaded when it is opened (POST-A-133), in the shared dialog's own frame: this page is at the ceiling of what a page may load before it can be used.
const LossHandEntryModal = dynamic(() => import("@/components/tax/LossHandEntryModal").then((m) => m.LossHandEntryModal), {
  ssr: false, loading: () => <Modal title="Correct the record by hand" onClose={() => {}}><LoadingRegion label="Opening the form"><SkeletonText lines={4} /></LoadingRegion></Modal>,
});
const ComputationResult = dynamic(() => import("@/components/tax/ComputationResult").then((m) => m.ComputationResult), {
  ssr: false, loading: () => <LoadingRegion label="Opening the computation"><SkeletonText lines={6} /></LoadingRegion>,
});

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
  // The regime of a person who chose nothing, as the server names it for the year: the old one before FY 2023-24 (POST-A-959).
  const regimeByDefault = (year: string) => fyOptions.find(o => o.fy === year)?.default_regime ?? "new";
  const say = actWords(fy);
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
  const { can } = usePermissions();
  const [lossTypes, setLossTypes] = useState<LossTypeRule[]>([]);
  const [showAddLoss, setShowAddLoss] = useState(false);
  const [againstGains, setAgainstGains] = useState(NO_GAINS_CHOICE);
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
  const [assesseeKind, setAssesseeKind] = useState<Answer<"POST /api/income-tax/presumptive/44ad", "assessee_kind"> | null>(null);
  const [assesseeRefusal, setAssesseeRefusal] = useState<string | null>(null);
  const isEntity = assesseeKind === "firm" || assesseeKind === "llp"
                   || assesseeKind === "domestic_company" || assesseeKind === "cooperative_society";
  const isCompany = assesseeKind === "domestic_company";
  const isFirm = assesseeKind === "firm" || assesseeKind === "llp";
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
  // A trust's deed and which kind a society is: the same shape, asked and refused by the server (POST-C-104).
  const trustOrSociety = useTrustAndSociety();
  const { societyKind, take: takeTrustOrSociety } = trustOrSociety;
  const triState = (v: "" | "yes" | "no"): boolean | null =>
    v === "" ? null : v === "yes";

  // Computation inputs
  const [regime, setRegime] = useState("new");
  const company = useCompanyRegime(); // its rates, what it did not make, and whether it is a registered charity
  const [turnoverRefYear, setTurnoverRefYear] = useState("");
  const [bookProfit, setBookProfit] = useState("");
  const [matCredits, setMatCredits] = useState<MatCreditRow[]>([]); // §115JAA credit brought forward (POST-A-637)
  const [claimedSpecifiedDeduction, setClaimedSpecifiedDeduction] = useState(false);
  const [salary, setSalary] = useState("");
  const [businessIncome, setBusinessIncome] = useState("");
  const [otherIncome, setOtherIncome] = useState("");
  const [dividend, setDividend] = useState(""); // the dividend inside other income; blank is "not said"
  const [tds, setTds] = useState("");
  const [advanceTax, setAdvanceTax] = useState("");
  // The credit for tax paid abroad, in the return's own two boxes (POST-C-103).
  const [reliefTreaty, setReliefTreaty] = useState("");
  const [reliefNoTreaty, setReliefNoTreaty] = useState("");
  const startupShares = useStartupShares();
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
  const [s80dClaims, setS80dClaims] = useState(NO_80D_CLAIMS);
  const s80dSeniors = { self: s80dSelfSenior, parents: s80dParentsSenior };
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
  // individual only — and no record holds it, so it starts unanswered and nothing is worked out until it is said (POST-A-998).
  const [isResident, setIsResident] = useState<boolean | null>(null);
  // §10(13A) with Rule 2A. Old regime only: §115BAC(2)(i) withdraws it.
  const [hraBasic, setHraBasic] = useState("");
  const [hraReceived, setHraReceived] = useState("");
  const [hraRent, setHraRent] = useState("");
  const [hraMetro, setHraMetro] = useState<boolean | null>(null);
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
  // (§44AD(2), §44ADA(2), §44AE(3) each deem the deductions already allowed).
  // So it is not a box a CA types into: they give the turnover, the server
  // says what the section deems, and the working comes back with it.
  const [presumptiveScheme, setPresumptiveScheme] = useState<"" | "44ad" | "44ada" | "44ae">("");
  const [presTurnover, setPresTurnover] = useState("");
  const [presDigital, setPresDigital] = useState("");
  const [presCash, setPresCash] = useState("");
  const [presGross, setPresGross] = useState("");
  const [presDeclared, setPresDeclared] = useState("");
  const [presVehicles, setPresVehicles] = useState<Carriage[]>([]);
  const [presMostOwned, setPresMostOwned] = useState("");
  const [presPartners, setPresPartners] = useState<PartnerRow[]>([]);
  const [presBookProfit, setPresBookProfit] = useState("");
  const [presResult, setPresResult] = useState<PresumptiveResult | null>(null);
  const [presError, setPresError] = useState<string | null>(null);
  const [presComputing, setPresComputing] = useState(false);

  const [age, setAge] = useState<AgeInTheYear>("");
  const [computing, setComputing] = useState(false);
  const [computeResult, setComputeResult] = useState<ComputeResult | null>(null);
  const [computeError, setComputeError] = useState<string | null>(null);
  // A computation that worked and a snapshot that was refused are two facts,
  // so they are two messages: the figures below are right, the record is not.
  const [snapshotError, setSnapshotError] = useState<string | null>(null);

  const [savingDisall, setSavingDisall] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  // A loss from the business head beside a capital gain: the only case in which how much of one goes against the other is the CA's to say.
  const typed = (v: string) => paiseFromRupeeInput(v || "0") ?? 0;
  const gainsSplit = useGainsBeforeSplit(fyOptions, fy, { stcg, ltcgEquity, ltcgOther }); // FY 2024-25: two rates, by day of transfer
  const lossMayMeetAGain = !isEntity && [stcg, ltcgEquity, ltcgOther].some(v => typed(v) > 0)
    && ([businessIncome, housePropertyIncome, otherIncome].some(v => typed(v) < 0)
      || bfLosses.some(l => l.loss_type === "unabsorbed_depreciation" && l.remaining_amount_paise > 0));
  const actionInFlight = computing || savingDisall || presComputing;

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
      }
    })();
  }, []);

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
        .select("id, assessment_year, loss_type, original_amount_paise, remaining_amount_paise, expiry_assessment_year, assessed_amount_paise, assessment_order_reference")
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
  async function sendHandEdit(path: string, body: object) {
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
        { financial_year: financialYear, amount_paise: amountPaise, reason } satisfies Body<"POST /api/itr/bf-losses/{loss_id}/year-use">)
      : undefined;

  const takeBackUse = (reason: string) => {
    const entryId = handEdit?.take?.entry_id ?? handEdit?.takeHand?.entry_id;
    return handEdit && entryId
      ? sendHandEdit(`/api/itr/bf-losses/${encodeURIComponent(handEdit.loss.id)}/uses/${encodeURIComponent(entryId)}/take-back`,
        { reason } satisfies Body<"POST /api/itr/bf-losses/{loss_id}/uses/{entry_id}/take-back">)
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
      setUnavailableReliefs([]); setBasisNote(null); setAsksAboutMembers(false); takeTrustOrSociety(null);
      return;
    }
    (async () => {
      try {
        const r = await apiFetch(
          `/api/income-tax/assessee-kind?entity_type=${encodeURIComponent(entityType)}${societyKind ? `&society_kind=${societyKind}` : ""}`);
        if (cancelled || !r.success) return;
        setAssesseeKind(r.data?.kind ?? null);
        setAssesseeRefusal(r.data?.refusal ?? null);
        setEntityImpliesBusinessIncome(Boolean(r.data?.implies_business_income));
        setUnavailableReliefs(arrayOrEmpty<string>(r.data?.unavailable_reliefs));
        setBasisNote(typeof r.data?.basis_note === "string" ? r.data.basis_note : null);
        setAsksAboutMembers(Boolean(r.data?.asks_about_members)); takeTrustOrSociety(r.data ?? null);
      } catch {
        /* leave it unresolved; the compute call answers definitively anyway */
      }
    })();
    return () => { cancelled = true; };
  }, [entityType, societyKind, takeTrustOrSociety]);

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
    if (!presumptiveScheme) return;
    if (presumptiveScheme !== "44ae" && !assesseeKind) {
      setPresError(assesseeRefusal ?? "What kind of taxpayer the client is has not been read, so who the section reaches cannot be told.");
      return;
    }
    if (presumptiveScheme !== "44ae" && isResident === null) {
      setPresError("Say whether this client was resident in India in the year: the scheme is a resident's alone.");
      return;
    }
    if (presumptiveScheme === "44ae" && !presVehicles.length) {
      setPresError(say("Add at least one goods carriage — §44AE charges per vehicle ")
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
    // The proviso to §44AE(3) is a firm's alone, so rows typed before the assessee was changed are not sent.
    const partners = partnerPaymentsBody(isFirm ? presPartners : [], presBookProfit);
    if (presumptiveScheme === "44ae" && "problem" in partners) {
      setPresError(partners.problem);
      return;
    }
    setPresComputing(true);
    setPresError(null);
    const toP = (v: string) => paiseFromRupeeInput(v || "0") as number;
    const declared = presDeclared.trim() === "" ? null : toP(presDeclared);
    // §44AD and §44ADA each name the assessee they reach and each require a
    // resident; §44AE names no kind at all, so its request carries neither.
    // Asked above, before either of the two is worked out.
    const who = { assessee_kind: assesseeKind as NonNullable<typeof assesseeKind>, is_resident: isResident === true };
    // One request for each scheme, each held to what that scheme's own route takes.
    const ask = {
      "44ad": () => apiFetch("/api/income-tax/presumptive/44ad", { method: "POST", body: JSON.stringify({
        fy, ...who, turnover_paise: toP(presTurnover), digital_turnover_paise: toP(presDigital),
        cash_receipts_paise: toP(presCash), declared_income_paise: declared,
      } satisfies Body<"POST /api/income-tax/presumptive/44ad">) }),
      "44ada": () => apiFetch("/api/income-tax/presumptive/44ada", { method: "POST", body: JSON.stringify({
        fy, ...who, gross_receipts_paise: toP(presGross), cash_receipts_paise: toP(presCash), declared_income_paise: declared,
      } satisfies Body<"POST /api/income-tax/presumptive/44ada">) }),
      "44ae": () => apiFetch("/api/income-tax/presumptive/44ae", { method: "POST", body: JSON.stringify({
        fy,
        vehicles: presVehicles.map(v => ({ gross_vehicle_weight_kg: Number(v.weight), months_owned: Number(v.months) })),
        most_owned_at_once: presVehicles.length > 10 && Number(presMostOwned) > 0 ? Number(presMostOwned) : null,
        ...("body" in partners ? partners.body : {}),
        declared_income_paise: declared,
      } satisfies Body<"POST /api/income-tax/presumptive/44ae">) }),
    };
    try {
      const r = await ask[presumptiveScheme]();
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
      ["Other income", otherIncome], ["Dividend", dividend], ["TDS deducted", tds],
      ["Advance tax paid", advanceTax],
      ["Credit for tax paid abroad, treaty country", reliefTreaty], ["Credit for tax paid abroad, no treaty", reliefNoTreaty], ...startupShares.typed,
      ["House property income", housePropertyIncome],
      ["Short-term capital gains", stcg],
      ["Long-term capital gains (equity)", ltcgEquity],
      ["Long-term capital gains (other)", ltcgOther], ...gainsSplit.fields,
      ...(lossMayMeetAGain ? GAINS_BOXES.map((b): [string, string] => [`Losses ${b.label.replace(" (₹)", "").toLowerCase()}`, againstGains[b.key]]) : []),
      ["Exempt income", exemptIncome],
      [say("Section 80C"), s80cTotal],
      [say("Section 80D — self and family"), s80dSelf],
      [say("Section 80D — parents"), s80dParents],
      ...section80dAmounts(s80dClaims, s80dSeniors).map(([name, typed]): [string, string] => [say(name), typed]),
      [say("Savings interest (§80TTA)"), savingsInterest80tta],
      ["Home loan interest (24b)", homeLoanInterest24b],
      ["Other deductions", otherDeductions],
      // IT-32. In the list like the rest, for the reason stated above.
      [say("Section 80E — education loan interest"), s80eInterest],
      [say("§80EE/§80EEA — additional housing interest"), housingExtraInterest],
      [say("Section 80DDB — treatment spend"), diseaseSpend],
      [say("Section 80DDB — reimbursed"), diseaseReimbursed],
      [say("Section 80GG — rent paid"), s80ggRent],
      // IT-05. In the list like the rest: toP() casts the parser's answer
      // `as number`, so a field left out of this check reaches the server as
      // null the moment somebody types an amount the way Indians write one.
      ["HRA — basic salary", hraBasic],
      ["HRA received", hraReceived],
      ["Rent paid", hraRent],
      [say("Section 80CCD(1B) — NPS"), nps80ccd1b],
      [say("Section 80CCD(2) — employer NPS"), employerNps],
      [say("Salary for the §80CCD(2) ceiling"), nps80ccd2Salary],
      ...trustOrSociety.typed, ...(isCompany ? company.typed : []),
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
    // What the tax turns on and no record holds is asked before anything is worked out (POST-A-998).
    const unsaid = isCompany && !company.regime ? "Choose the rates this company is taxed at: the ordinary ones, or the 22% or 15% it has opted for."
      : trustOrSociety.isSociety && !trustOrSociety.societyRegime ? "Choose the rates this society is taxed at: the ordinary ones, or the 22% or 15% it has opted for."
      : isEntity ? null
      : isResident === null ? RESIDENCE_NOT_SAID
      : regime === "old" && offers("senior_citizen_slab") && !age ? AGE_NOT_SAID
      : regime === "old" && paiseFromRupeeInput(hraRent || "0") && hraMetro === null ? cityNotSaid(fy) : null;
    if (unsaid) { setComputeError(unsaid); return; }
    const unreadableCredit = isCompany ? matCreditProblem(matCredits) : null; // never sent as nothing (POST-A-637)
    if (unreadableCredit) { setComputeError(unreadableCredit); return; }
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
          ...(!isEntity && dividend.trim() ? { dividend_income_paise: toP(dividend) } : {}),
          tds_deducted_paise: toP(tds),
          advance_tax_paid_paise: toP(advanceTax),
          relief_90_90a_paise: toP(reliefTreaty), relief_91_paise: toP(reliefNoTreaty), ...(offers("salary_head") && !isEntity ? startupShares.payload(toP) : {}),
          use_new_regime: regime === "new",

          // IT-05 — the heads and deductions the endpoint has always accepted.
          house_property_income_paise: toP(housePropertyIncome),
          capital_gains_stcg_paise: toP(stcg),
          capital_gains_ltcg_paise: toP(ltcgEquity),
          capital_gains_ltcg_other_paise: toP(ltcgOther), ...gainsSplit.payload(toP),
          exempt_income_paise: toP(exemptIncome),
          ...ageAsSent(age),
          // s.167B's two questions, for an AOP or a BOI only. Null where
          // unanswered — the server refuses that rather than assuming.
          ...(asksAboutMembers ? {
            aop_shares_determinate: triState(aopShares),
            aop_any_member_over_exemption: triState(aopMemberOver),
          } : {}),
          ...trustOrSociety.payload(toP),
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
            ...section80dBody(s80dClaims, s80dSeniors, toP),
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
          is_resident: isEntity || isResident === true,   // an entity's tax does not turn on it; of anybody else it was asked above
          hra: {
            basic_salary_paise: toP(hraBasic),
            hra_received_paise: toP(hraReceived),
            rent_paid_paise: toP(hraRent),
            is_metro: hraMetro === true,   // asked above wherever there is rent to work with
          },
          nps_80ccd1b_paise: toP(nps80ccd1b),
          employer_nps_80ccd2_paise: toP(employerNps),
          is_government_employee: isGovtEmployee,
          // §80CCD(2)'s ceiling is a percentage of BASIC + DA, which is not the
          // gross. Blank is sent as "not entered": the server then allows
          // nothing and names the gap, and never uses the gross (POST-A-719).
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
              ? presResult.business_income_paise ?? presResult.declared_income_paise
              : null,

          losses_against_gains: lossMayMeetAGain
            ? { stcg_paise: toP(againstGains.stcg), ltcg_paise: toP(againstGains.ltcg), ltcg_other_paise: toP(againstGains.ltcg_other) }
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
          // The raw client entity type. The endpoint maps it, asks which of two
          // a society is, and computes the entity's own rate where one applies.
          entity_type: entityType,
          ...(isCompany ? company.payload(toP) : {}),
          turnover_in_reference_year_paise:
            turnoverRefYear.trim() === "" ? null : toP(turnoverRefYear),
          book_profit_paise: bookProfit.trim() === "" ? null : toP(bookProfit),
          claimed_specified_deduction: claimedSpecifiedDeduction,
          assessment_year_end: Number(ay.slice(0, 4)) + 1,
          mat_credit_brought_forward: isCompany ? matCreditPayload(matCredits) : [], // the server says which limb applied
        } satisfies Body<"POST /api/income-tax/compute">),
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
          regime: ((computeRes.data?.regime as string) || (isEntity ? assesseeKind : regime)) as Answer<"POST /api/itr/snapshots", "regime">,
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
        } satisfies Body<"POST /api/itr/snapshots">),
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
    else if (target === "dividend_income_paise") setDividend(rupeeInputFromPaise(paise));
  }, []);
  // Schedule S's answer, put in the boxes the computation already has: the one
  // salary box (the figure the engine takes) and the HRA fields.
  const useSalaryWorksheet = (e: {
    gross_salary_paise: number; startup_esop_perquisite_paise?: number;
    hra: { basic_salary_paise: number; hra_received_paise: number; rent_paid_paise: number; is_metro: boolean };
  }) => {
    setSalary(rupeeInputFromPaise(e.gross_salary_paise));
    setHraBasic(rupeeInputFromPaise(e.hra.basic_salary_paise));
    setHraReceived(rupeeInputFromPaise(e.hra.hra_received_paise));
    setHraRent(rupeeInputFromPaise(e.hra.rent_paid_paise));
    setHraMetro(e.hra.is_metro);
    startupShares.takePerquisite(e.startup_esop_perquisite_paise);
  };

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <div className="flex flex-wrap items-baseline gap-x-3">
            <h2 className="text-sm font-semibold text-ps-ink">Tax Computation Workspace</h2>
            <HowThisScreenWorks />
          </div>
          <p className="text-xs text-ps-hint mt-0.5">{say("IT Act §40A, §43B and §80C to §80JJAA")}</p>
        </div>
        <Select aria-label="Financial year"
          value={fy}
          onChange={e => {
            const year = e.target.value;
            if (regimeByDefault(year) !== regimeByDefault(fy)) setRegime(regimeByDefault(year));
            setFy(year);
          }}
          size="sm" className="w-auto"
        >
          {fyOptions.map(o => (
            <option key={o.fy} value={o.fy}>
              {o.fy}{o.verified ? "" : " (provisional rates)"}
            </option>
          ))}
        </Select>
      </div>

      {/* CA Review Banner */}
      <div className="flex items-center gap-2 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-2.5">
        <AlertTriangle size={13} className="text-state-attention shrink-0" />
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
          <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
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
            }`}>{statusWords(latestSnap.status)}</span>
            <span className="text-3xs text-ps-hint">
              {regimeLabel(latestSnap.regime)} · FY {latestSnap.financial_year}
            </span>
          </div>
        </div>
      )}

      {can("income_tax", "compute") && (  /* the boxes a computation is run from; the saved ones below are read by anybody (POST-A-447) */
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("compute")} aria-expanded={activeSection === "compute"}
          className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg text-left"
        >
          <p className="text-xs font-semibold text-ps-body">Run Computation</p>
          {activeSection === "compute" ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
        </button>

        {activeSection === "compute" && (
          <div className="px-5 pb-5 border-t border-ps-border space-y-4 pt-4">
            <div className="flex gap-3 max-sm:flex-col">
              <div className="flex-1">
                <label className="text-3xs text-ps-label mb-1 block">{RETURN_YEAR_LABEL}</label>
                {/* Read-only: it follows the financial year above (§2(9)). */}
                <YearPicker kind="ay" value={ay} onChange={() => {}} disabled size="sm"
                  placeholder={ay ? undefined : "Choose a financial year"} />
                <p className="text-3xs text-ps-hint mt-1">{say("Follows the financial year — IT Act §2(9)")}</p>
              </div>
              <div className="flex-1">
                {/* s.115BAC's new/old election reaches an individual or HUF.
                    A company's choice is s.115BAA / s.115BAB, which is a
                    different question with different rates and a flat 10%
                    surcharge — offering "New Regime" to a Private Limited
                    company is offering an election it cannot make. */}
                {isCompany ? (
                  <CompanyRegimePicker state={company} fy={fy} />
                ) : trustOrSociety.isSociety ? <SocietyRegimePicker state={trustOrSociety} fy={fy} /> : isEntity ? (
                  <>
                    <label className="text-3xs text-ps-label mb-1 block">Tax Regime</label>
                    <p className="text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-ps-bg text-ps-label">
                      Flat 30% — a firm has no regime election
                    </p>
                  </>
                ) : (
                  <>
                    <label className="text-3xs text-ps-label mb-1 block">Tax Regime</label>
                    <Select aria-label="Tax regime" value={regime} onChange={e => setRegime(e.target.value)}
                      size="sm">
                      <option value="new">New Regime{regimeByDefault(fy) === "new" ? " (Default)" : ""}</option>
                      <option value="old">Old Regime{regimeByDefault(fy) === "old" ? " (Default)" : ""}</option>
                    </Select>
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
                        clientId={clientId}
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
                {isEntity && !trustOrSociety.isSociety && say(" Taxed at a flat rate from the first rupee — no slabs, no exemption limit and no §87A rebate.")}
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
                  {say("Members of the association — §167B")}
                </p>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      Are the members&apos; shares determinate and known?
                    </label>
                    <Select aria-label={"Are the members' shares determinate and known?"} value={aopShares}
                      onChange={e => setAopShares(e.target.value as "" | "yes" | "no")}
                      size="sm">
                      <option value="">Not stated</option>
                      <option value="yes">Yes — determinate and known</option>
                      <option value="no">No — indeterminate or unknown</option>
                    </Select>
                  </div>
                  {aopShares === "yes" && (
                    <div>
                      <label className="text-3xs text-ps-label mb-1 block">
                        Is any member&apos;s own total income above the exemption limit?
                      </label>
                      <Select aria-label={"Is any member's own total income above the exemption limit?"} value={aopMemberOver}
                        onChange={e => setAopMemberOver(e.target.value as "" | "yes" | "no")}
                        size="sm">
                        <option value="">Not stated</option>
                        <option value="yes">Yes</option>
                        <option value="no">No — none is</option>
                      </Select>
                    </div>
                  )}
                </div>
              </div>
            )}

            <TrustAndSocietyQuestions state={trustOrSociety} fy={fy} />
            {isCompany && <CompanyQuestions state={company} fy={fy} />}

            {claim && <ClaimableCreditPanel claim={claim} typed={tds} touched={tdsTouched} onUse={setTds} />}

            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              {([
                { label: "Gross Salary (₹)", value: salary, set: setSalary, relief: "salary_head" },
                { label: "Business Income (₹)", value: businessIncome, set: setBusinessIncome },
                { label: "Other Income (₹)", value: otherIncome, set: setOtherIncome },
                ...(isEntity ? [] : [{ label: "Of which Dividend (₹)", value: dividend, set: setDividend,
                  hint: "Part of Other Income. The surcharge on it is limited." }]),
                { label: "TDS Deducted (₹)", value: tds,
                  set: (v: string) => { setTdsTouched(true); setTds(v); } },
                { label: "Advance Tax Paid (₹)", value: advanceTax, set: setAdvanceTax },
                { label: say("Tax paid abroad: credit, treaty country (§90) (₹)"), value: reliefTreaty, set: setReliefTreaty, hint: "Worked in Working papers, below" },
                { label: say("Tax paid abroad: credit, no treaty (§91) (₹)"), value: reliefNoTreaty, set: setReliefNoTreaty },
                // IT-05 — the heads the endpoint has always accepted and this
                // screen never sent. A house-property LOSS is entered with a
                // leading minus; §71(3A) caps the set-off at ₹2,00,000 under
                // the old regime and §115BAC(2) allows none at all under the
                // new one, and the server decides which.
                { label: "House Property Income (₹)", value: housePropertyIncome,
                  set: setHousePropertyIncome, hint: "Negative for a loss" },
                { label: "Short-Term Capital Gains (₹)", value: stcg, set: setStcg,
                  hint: say("On listed shares and equity funds only (§111A). Any other short-term gain is taxed with Other Income: enter it there.") },
                { label: say("LTCG — listed equity, §112A (₹)"), value: ltcgEquity, set: setLtcgEquity },
                { label: "LTCG — property, debt etc (₹)", value: ltcgOther, set: setLtcgOther }, ...gainsSplit.boxes,
                { label: "Exempt Income (₹)", value: exemptIncome, set: setExemptIncome },
              ] as GainBox[]).filter(f => !f.relief || offers(f.relief)).map(({ label, value, set, hint }) => (
                <div key={label}>
                  <label className="text-3xs text-ps-label mb-1 block">{label}</label>
                  <Input aria-label={label}
                    type="text"
                    inputMode="decimal"
                    value={value}
                    onChange={e => set(e.target.value)}
                    size="sm"
                    placeholder="0"
                  />
                  {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                </div>
              ))}
            </div>

            {lossMayMeetAGain && <div className="mt-3"><LossesAgainstGains value={againstGains} onChange={setAgainstGains} /></div>}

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
                <Select aria-label="Presumptive scheme" value={presumptiveScheme}
                  onChange={e => { setPresumptiveScheme(e.target.value as typeof presumptiveScheme);
                                   setPresResult(null); setPresError(null); }}
                  size="sm" className="min-w-0 max-w-full w-auto">
                  <option value="">None — books of account</option>
                  <option value="44ad">{say("§44AD — eligible business")}</option>
                  <option value="44ada">{say("§44ADA — specified profession")}</option>
                  <option value="44ae">{say("§44AE — goods carriages")}</option>
                </Select>
              </div>

              {presumptiveScheme && (
                <>
                  <p className="text-3xs text-ps-hint">
                    {say("A presumptive figure REPLACES the business income above and every accepted disallowance — §44AD(2), §44ADA(2) and §44AE(3) each deem the deductions already allowed.")}
                  </p>
                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    {(presumptiveScheme === "44ad"
                      ? [
                          { label: "Turnover (₹)", value: presTurnover, set: setPresTurnover },
                          { label: "Of which received through a bank (₹)", value: presDigital,
                            set: setPresDigital,
                            hint: say("6% on this part, 8% on the rest — §44AD(1) proviso") },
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
                        <Input aria-label={label} type="text" inputMode="decimal" value={value}
                          onChange={e => set(e.target.value)}
                          size="sm"
                          placeholder="0" />
                        {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                      </div>
                    ))}
                    <div>
                      <label className="text-3xs text-ps-label mb-1 block">
                        Income declared, if higher (₹)
                      </label>
                      <Input aria-label="Income declared, if higher (₹)" type="text" inputMode="decimal" value={presDeclared}
                        onChange={e => setPresDeclared(e.target.value)}
                        size="sm"
                        placeholder="Blank uses the deemed figure" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        A lower figure is not taken under the scheme; the answer
                        says when it needs books and an audit.
                      </p>
                    </div>
                  </div>

                  {/* An individual says it below, beside the rest of who they are; an entity has no such place, and the scheme is a resident's. */}
                  {presumptiveScheme !== "44ae" && isEntity && <AskYesNo label="Resident in India in the year" value={isResident} onChange={setIsResident} />}
                  {presumptiveScheme === "44ae" && (
                    <GoodsCarriagesEditor financialYear={fy} vehicles={presVehicles} setVehicles={setPresVehicles}
                      mostOwned={presMostOwned} setMostOwned={setPresMostOwned} />
                  )}
                  {presumptiveScheme === "44ae" && isFirm && (
                    <PartnerPaymentsEditor financialYear={fy} rows={presPartners} setRows={setPresPartners}
                      bookProfit={presBookProfit} setBookProfit={setPresBookProfit} />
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
                          ? `${presResult.section} — ${paise(presResult.business_income_paise ?? presResult.declared_income_paise)} will be taken as the business income`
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
                <AskYesNo label="Resident in India in the year" value={isResident} onChange={setIsResident} />
                    <span className="block text-3xs text-ps-hint">
                      {say("Unused basic exemption may be set against a capital gain only for a RESIDENT individual or HUF — the provisos to §111A(1), §112(1)(a)(ii) and §112A(2). A No withdraws it.")}
                    </span>
                {offers("s80ccd_2") && (<>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      {say("§80CCD(2) — employer NPS contribution (₹)")}
                    </label>
                    <Input aria-label={say("§80CCD(2) — employer NPS contribution (₹)")} type="text" inputMode="decimal" value={employerNps}
                      onChange={e => setEmployerNps(e.target.value)}
                      size="sm"
                      placeholder="0" />
                    <p className="text-3xs text-ps-hint mt-0.5">
                      {say("Allowed under the new regime too — §115BAC(2) leaves this, §80CCH(2) and §80JJAA, and withdraws the rest of Chapter VI-A.")}
                    </p>
                  </div>
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      {say("Salary for the §80CCD(2) ceiling (₹)")}
                    </label>
                    <Input aria-label={say("Salary for the §80CCD(2) ceiling (₹)")} type="text" inputMode="decimal" value={nps80ccd2Salary}
                      onChange={e => setNps80ccd2Salary(e.target.value)}
                      size="sm"
                      placeholder="Needed for the employer NPS deduction" />
                    <p className="text-3xs text-ps-hint mt-0.5">
                      {say("Basic pay plus DA where the terms count it, not the gross. Left blank, no §80CCD(2) deduction is allowed.")}
                    </p>
                  </div>
                </div>
                <label className="flex items-center gap-1.5 text-2xs text-ps-body">
                  <input type="checkbox" checked={isGovtEmployee}
                    onChange={e => setIsGovtEmployee(e.target.checked)} />
                  Employed by the Central or a State Government
                  <span className="text-3xs text-ps-hint">{say("(a higher §80CCD(2) ceiling)")}</span>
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
                    { label: say("Section 80C (₹)"), value: s80cTotal, set: setS80cTotal,
                      hint: "PPF, ELSS, LIC, principal, tuition — ceiling ₹1,50,000",
                      relief: "s80c" },
                    { label: say("§80D — self and family (₹)"), value: s80dSelf, set: setS80dSelf,
                      relief: "s80d" },
                    { label: say("§80D — parents (₹)"), value: s80dParents, set: setS80dParents,
                      relief: "s80d" },
                    ...section80dFields(s80dClaims, setS80dClaims, s80dSeniors, say),
                    { label: say("§80TTA — savings interest (₹)"), value: savingsInterest80tta,
                      set: setSavingsInterest80tta, relief: "s80tta" },
                    { label: say("§24(b) — home loan interest (₹)"), value: homeLoanInterest24b,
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
                      <Input aria-label={label} type="text" inputMode="decimal" value={value}
                        onChange={e => set(e.target.value)}
                        size="sm"
                        placeholder="0" />
                      {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                    </div>
                  ))}
                </div>
                {offers("senior_citizen_slab") && <AgeQuestion value={age} onChange={setAge} />}
                <div className="flex flex-wrap gap-4">
                  {[
                    { label: say("§80D: self/family is a senior citizen"), v: s80dSelfSenior, set: setS80dSelfSenior,
                      relief: "s80d" },
                    { label: say("§80D: parents are senior citizens"), v: s80dParentsSenior, set: setS80dParentsSenior,
                      relief: "s80d" },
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
                      {" "}{say("— §80E, §80EE/§80EEA, §80DD, §80DDB, §80U, §80GG")}
                    </span>
                  </p>

                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    <div hidden={!offers("s80e")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        {say("§80E — education loan interest (₹)")}
                      </label>
                      <Input aria-label={say("§80E — education loan interest (₹)")} type="text" inputMode="decimal" value={s80eInterest}
                        onChange={e => setS80eInterest(e.target.value)}
                        size="sm"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Interest only, and no monetary ceiling — eight assessment
                        years.
                      </p>
                    </div>
                    <div hidden={!offers("s80e")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        {say("§80E — which of the eight years")}
                      </label>
                      <Input aria-label={say("§80E — which of the eight years")} type="number" min={1} value={s80eYear}
                        onChange={e => setS80eYear(e.target.value)}
                        size="sm"
                        placeholder="Blank if unknown" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Left blank the claim is allowed and the gap named —
                        nothing here counts the years.
                      </p>
                    </div>
                    <div hidden={!offers("s80ee")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        {say("§80EE/§80EEA — additional housing interest (₹)")}
                      </label>
                      <Input aria-label={say("§80EE/§80EEA — additional housing interest (₹)")} type="text" inputMode="decimal" value={housingExtraInterest}
                        onChange={e => setHousingExtraInterest(e.target.value)}
                        size="sm"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        {say("Over and above the §24(b) interest above.")}
                      </p>
                    </div>
                    <div hidden={!offers("s80ee")}>
                      <label htmlFor="computation-loan-sanctioned-on" className="text-3xs text-ps-label mb-1 block">
                        Loan sanctioned on
                      </label>
                      <DateInput id="computation-loan-sanctioned-on" value={housingSanctionedOn}
                        onChange={setHousingSanctionedOn}
                        onStateChange={sanctionDates.watch("sanctioned", "Loan sanctioned on")}
                        size="sm" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        This date alone decides which section applies. Both
                        windows are shut, and the two limits differ by ₹1,00,000
                        — without it nothing is allowed.
                      </p>
                    </div>
                    <div hidden={!offers("s80ddb")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        {say("§80DDB — treatment of a specified disease (₹)")}
                      </label>
                      <Input aria-label={say("§80DDB — treatment of a specified disease (₹)")} type="text" inputMode="decimal" value={diseaseSpend}
                        onChange={e => setDiseaseSpend(e.target.value)}
                        size="sm"
                        placeholder="0" />
                    </div>
                    <div hidden={!offers("s80ddb")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        {say("§80DDB — reimbursed by an insurer or employer (₹)")}
                      </label>
                      <Input aria-label={say("§80DDB — reimbursed by an insurer or employer (₹)")} type="text" inputMode="decimal" value={diseaseReimbursed}
                        onChange={e => setDiseaseReimbursed(e.target.value)}
                        size="sm"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        Taken off the deduction after the ceiling, not off the spend.
                      </p>
                    </div>
                    <div hidden={!offers("s80gg")}>
                      <label className="text-3xs text-ps-label mb-1 block">
                        {say("§80GG — rent paid, where no HRA is received (₹)")}
                      </label>
                      <Input aria-label={say("§80GG — rent paid, where no HRA is received (₹)")} type="text" inputMode="decimal" value={s80ggRent}
                        onChange={e => setS80ggRent(e.target.value)}
                        size="sm"
                        placeholder="0" />
                      <p className="text-3xs text-ps-hint mt-0.5">
                        {say("The least of ₹60,000, rent over 10% of income, and 25% of income. Withheld where the HRA box above carries a figure — §10(13A) is that assessee's relief.")}
                      </p>
                    </div>
                  </div>

                  {/* A CERTIFIED BAND, NOT A PERCENTAGE. The Act's test is 40%
                      and 80% on a Form 10-IA certificate; a typed 79 and a typed
                      80 differ by ₹50,000 of deduction, so the form must not
                      invite the number. */}
                  <div className="flex flex-wrap gap-4">
                    {[
                      { label: say("§80DD: a dependant has a certified disability"),
                        v: hasDisabledDependant, set: setHasDisabledDependant, relief: "s80dd" },
                      { label: say("§80DD: that disability is severe (80%+)"),
                        v: dependantDisabilitySevere, set: setDependantDisabilitySevere, relief: "s80dd" },
                      { label: say("§80U: the assessee has a certified disability"),
                        v: assesseeIsDisabled, set: setAssesseeIsDisabled, relief: "s80u" },
                      { label: say("§80U: that disability is severe (80%+)"),
                        v: assesseeDisabilitySevere, set: setAssesseeDisabilitySevere, relief: "s80u" },
                      { label: say("§80DDB: the patient is a senior citizen"),
                        v: patientIsSenior, set: setPatientIsSenior, relief: "s80ddb" },
                    ].filter(f => offers(f.relief)).map(({ label, v, set }) => (
                      <label key={label} className="flex items-center gap-1.5 text-2xs text-ps-body">
                        <input type="checkbox" checked={v} onChange={e => set(e.target.checked)} />
                        {label}
                      </label>
                    ))}
                  </div>
                  <p className="text-3xs text-ps-hint">
                    {say("§80DD and §80U are FLAT: the amount does not depend on what was spent, so there is nothing to type. The ceiling of §80DDB follows the PATIENT's age, not the assessee's.")}
                  </p>
                </div>

                {/* §80CCD(1B) — the assessee's OWN NPS, ₹50,000 over and above
                    the §80C ceiling. Separate from the employer's contribution
                    above: different sub-section, different limit, and only
                    this one is withdrawn by §115BAC(2). */}
                <div className={offers("s80ccd_1b") ? "grid grid-cols-2 gap-3" : "hidden"}>
                  <div>
                    <label className="text-3xs text-ps-label mb-1 block">
                      {say("§80CCD(1B) — own NPS (₹)")}
                    </label>
                    <Input aria-label={say("§80CCD(1B) — own NPS (₹)")} type="text" inputMode="decimal" value={nps80ccd1b}
                      onChange={e => setNps80ccd1b(e.target.value)}
                      size="sm"
                      placeholder="0" />
                    <p className="text-3xs text-ps-hint mt-0.5">
                      {say("Ceiling ₹50,000, in addition to §80C.")}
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
                    {say("House rent allowance — §10(13A)")}
                  </p>
                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    {[
                      { label: "Basic salary + DA (₹)", value: hraBasic, set: setHraBasic,
                        hint: "Rule 2A reads 'salary' as basic pay, with dearness allowance where the terms of employment count it" },
                      { label: "HRA received (₹)", value: hraReceived, set: setHraReceived },
                      { label: "Rent actually paid (₹)", value: hraRent, set: setHraRent },
                    ].map(({ label, value, set, hint }) => (
                      <div key={label}>
                        <label className="text-3xs text-ps-label mb-1 block">{label}</label>
                        <Input aria-label={label} type="text" inputMode="decimal" value={value}
                          onChange={e => set(e.target.value)}
                          size="sm"
                          placeholder="0" />
                        {hint && <p className="text-3xs text-ps-hint mt-0.5">{hint}</p>}
                      </div>
                    ))}
                  </div>
                  <AskYesNo label={`Is the house in ${halfSalaryCities(fy, "or")}?`} value={hraMetro} onChange={setHraMetro} hint="50% of salary there, 40% elsewhere." />
                </div>

                {/* §80G. Two facts about the DONEE, not one: the percentage and
                    whether the qualifying limit applies are independent, and
                    §80G(5D) bars a cash donation over ₹2,000 outright. */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-2xs font-semibold text-ps-body">
                      {say("Donations — §80G")}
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
                      {say("None recorded. §80G(4) caps the residual category at 10% of adjusted gross total income, so the ceiling depends on the rest of the computation and is applied last.")}
                    </p>
                  )}
                  {donations.map((d, i) => (
                    <div key={i} className="grid grid-cols-12 gap-2 items-start">
                      <Input aria-label={`Donee, donation ${i + 1}`} type="text" value={d.description} placeholder="Donee"
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, description: e.target.value } : r))}
                        size="sm" className="col-span-4 max-sm:col-span-12 w-auto" />
                      <Input aria-label={`Donation amount (₹), donation ${i + 1}`} type="text" inputMode="decimal" value={d.amount} placeholder="Amount (₹)"
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, amount: e.target.value } : r))}
                        size="sm" className="col-span-2 max-sm:col-span-6 w-auto" />
                      <Select aria-label={`Share of the donation that qualifies, donation ${i + 1}`} value={d.pct}
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, pct: Number(e.target.value) } : r))}
                        size="sm" className="col-span-2 max-sm:col-span-6 w-auto">
                        <option value={50}>50%</option>
                        <option value={100}>100%</option>
                      </Select>
                      <Select aria-label={`How the donation was paid, donation ${i + 1}`} value={d.paidInCash}
                        onChange={e => setDonations(rows => rows.map((r, j) =>
                          j === i ? { ...r, paidInCash: e.target.value as DonationRow["paidInCash"] } : r))}
                        size="sm" className="col-span-3 max-sm:col-span-11 w-auto">
                        <option value="">Mode not stated</option>
                        <option value="no">Cheque, draft or bank</option>
                        <option value="yes">Cash</option>
                      </Select>
                      <button type="button" aria-label="Remove donation"
                        onClick={() => setDonations(rows => rows.filter((_, j) => j !== i))}
                        className="col-span-1 text-2xs text-ps-hint hover:text-state-problem py-1.5">
                        ×
                      </button>
                      <label className="col-span-12 flex items-center gap-1.5 text-3xs text-ps-label -mt-1">
                        <input type="checkbox" checked={d.subjectToLimit}
                          onChange={e => setDonations(rows => rows.map((r, j) =>
                            j === i ? { ...r, subjectToLimit: e.target.checked } : r))} />
                        {say("Subject to the §80G(4) qualifying limit")}
                        <span className="text-ps-hint">
                          {say("— clear it only for a donee §80G(4) does not name, such as the PM National Relief Fund")}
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
                    <Input aria-label={`Turnover in ${computeResult?.assessee?.turnover_reference_fy ?? "the reference year"} (₹)`} type="text" inputMode="decimal" value={turnoverRefYear}
                      onChange={e => setTurnoverRefYear(e.target.value)}
                      size="sm"
                      placeholder="Leave blank for 30%" />
                    {/* The 25% concession looks at the turnover of a year TWO
                        BACK, not the year being taxed. Left blank, the higher
                        rate is used: a concession has to be established. */}
                    <p className="text-3xs text-ps-hint mt-0.5">
                      Two years back — not this year. Up to ₹400 crore gives 25%.
                    </p>
                  </div>
                )}
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">
                    {isCompany ? say("Book profit — §115JB (₹)") : say("Adjusted total income — §115JC (₹)")}
                  </label>
                  <Input aria-label={isCompany ? say("Book profit — §115JB (₹)") : say("Adjusted total income — §115JC (₹)")} type="text" inputMode="decimal" value={bookProfit}
                    onChange={e => setBookProfit(e.target.value)}
                    size="sm"
                    placeholder={isCompany ? "Companies Act profit as adjusted" : say("Total income with the §10AA, §35AD and Chapter VI-A Part C deductions")} />
                  <p className="text-3xs text-ps-hint mt-0.5">
                    {isCompany
                      ? say("Not taxable income — the gap between them is why §115JB exists.")
                      : say("Total income with the §10AA, §35AD and Chapter VI-A Part C deductions added back.")}
                  </p>
                </div>
                {isCompany && <MatCreditRows rows={matCredits} onChange={setMatCredits} />}
                {!isCompany && (
                  <label className="flex items-start gap-2 text-2xs text-ps-label col-span-2 max-sm:col-span-1">
                    <input type="checkbox" checked={claimedSpecifiedDeduction}
                      onChange={e => setClaimedSpecifiedDeduction(e.target.checked)}
                      className="mt-0.5" />
                    <span>
                      {say("A §10AA, §35AD or Chapter VI-A Part C deduction was claimed. §115JC applies only where one was — an assessee who claimed none is outside Chapter XII-BA entirely, not below a threshold.")}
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

            {computeResult && <ComputationResult result={computeResult} fy={fy} clientId={clientId} lossTypes={lossTypes} />}
          </div>
        )}
      </div>)}

      {/* THE WORKING PAPERS THAT FEED THE BOXES ABOVE (TDS-INCOME-TAX-10, -14,
          -15). Salary, house property and other income were each ONE typed
          figure that was really the result of a working done on paper first.
          Each panel here asks the server, keeps the CA's inputs, and offers its
          answer to the box the computation already reads — on the CA's click,
          and never over a figure they typed. Nothing here is computed in the
          browser. */}
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("worksheets")} aria-expanded={activeSection === "worksheets"}
          className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg text-left"
        >
          <p className="text-xs font-semibold text-ps-body">
            Working papers — AIS, house property{offers("salary_head") && !isEntity ? ", salary" : ""}, tax paid abroad, foreign assets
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
                typedOtherIncome={typedAmount(otherIncome)} typedDividend={typedAmount(dividend)}
                onApply={applyAisLine} />
            </div>
            <div className="space-y-2 border-t border-ps-border pt-4">
              <p className="text-2xs font-semibold text-ps-body">Income from house property</p>
              <HousePropertyWorksheet
                clientId={clientId} fy={fy} useNewRegime={regime === "new"}
                onUse={p => setHousePropertyIncome(rupeeInputFromPaise(p))}
                onUseOther={otherIncome.trim() === "" ? p => setOtherIncome(rupeeInputFromPaise(p)) : undefined} />
            </div>
            {offers("salary_head") && !isEntity && (
              <div className="space-y-2 border-t border-ps-border pt-4">
                <p className="text-2xs font-semibold text-ps-body">Salary — Schedule S</p>
                <SalaryWorksheet
                  clientId={clientId} fy={fy} useNewRegime={regime === "new"}
                  onUse={useSalaryWorksheet} />
                <p className="text-2xs font-semibold text-ps-body pt-2">Shares from a start-up employer</p>
                <StartupSharesPanel shares={startupShares} answer={computeResult?.startup_esop} fy={fy} />
              </div>
            )}
            {(trustOrSociety.nature === "charitable" || (isCompany && company.charity)) && (
              <div className="space-y-2 border-t border-ps-border pt-4">
                <p className="text-2xs font-semibold text-ps-body">Income of the {isCompany ? "company as a charity" : "charitable trust"}</p>
                <AskedWorksheet kind="trust_income" clientId={clientId} fy={fy} useNewRegime={regime === "new"}
                  onUse={isCompany ? company.useWorksheet : trustOrSociety.useTrustFigures}
                  intro="Enter the year's income, donations and what was applied. The answer says how much stays out of tax, what is taxed at ordinary rates and what at 30%." />
              </div>
            )}
            {trustOrSociety.isSociety && (
              <div className="space-y-2 border-t border-ps-border pt-4">
                <p className="text-2xs font-semibold text-ps-body">{say("Co-operative society — §80P")}</p>
                <AskedWorksheet kind="section_80p" clientId={clientId} fy={fy} useNewRegime={regime === "new"} onUse={trustOrSociety.useSocietyFigures}
                  intro="Enter the net income from each activity. Each is deducted whole, up to a limit or not at all, and the answer says which." />
              </div>
            )}
            <div className="space-y-2 border-t border-ps-border pt-4">
              <p className="text-2xs font-semibold text-ps-body">Tax paid abroad — Schedules FSI and TR</p>
              <ForeignTaxCreditWorksheet clientId={clientId} fy={fy} useNewRegime={regime === "new"} isCompany={isCompany}
                computed={computeResult && !computeResult.validation_errors?.length ? {
                  totalIncomePaise: computeResult.income?.taxable_income_paise ?? 0, taxPaise: computeResult.tax?.total_tax_paise ?? 0,
                  minimumTax: Boolean(computeResult.minimum_tax?.applied) } : null}
                onUse={(treaty, none) => { setReliefTreaty(rupeeInputFromPaise(treaty)); setReliefNoTreaty(rupeeInputFromPaise(none)); }} />
            </div>
            <div className="space-y-2 border-t border-ps-border pt-4">
              <p className="text-2xs font-semibold text-ps-body">Foreign assets — Schedule FA</p>
              <ForeignAssetsWorksheet clientId={clientId} fy={fy} useNewRegime={regime === "new"} />
            </div>
          </div>
        )}
      </div>

      <DisallowancesSection clientId={clientId} fy={fy} rows={disallowances} open={activeSection === "disallowances"} onToggle={() => toggle("disallowances")}
        mayAccept={can("income_tax", "approve")} inFlight={actionInFlight} onBusy={setSavingDisall} reload={load} />

      {/* Brought Forward Losses */}
      <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
        <button
          onClick={() => toggle("losses")} aria-expanded={activeSection === "losses"}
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
            <LossPeriods types={lossTypes} />

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setShowAddLoss(v => !v)}
                disabled={actionInFlight}
                className="text-2xs px-2.5 py-1 disabled:opacity-40 rounded border border-ps-border text-ps-body hover:bg-ps-bg inline-flex items-center gap-1"
              >
                <Plus size={11} /> {showAddLoss ? "Cancel" : "Record a loss"}
              </button>
            </div>

            {showAddLoss && (
              <RecordLossForm clientId={clientId} lossTypes={lossTypes} disabled={actionInFlight} apiFetch={apiFetch}
                onSaved={async () => { setShowAddLoss(false); await load(); void loadLossUses(); }} />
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
                      <p className="text-xs font-medium text-ps-ink">
                        {lossLabel(lossTypes, l.loss_type)} — {returnYearText(l.assessment_year)}
                      </p>
                      <p className="text-3xs text-ps-hint">{l.expiry_assessment_year ? `Expires ${returnYearText(l.expiry_assessment_year)}` : "Never expires"}</p>
                      <LossAssessment loss={l} canEdit={can("income_tax", "compute")} apiFetch={apiFetch} onSaved={load} />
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
            onClick={() => toggle("history")} aria-expanded={activeSection === "history"}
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
                      <Button variant="plain" size="none" onClick={() => markSnapshotReviewed(s.id)} disabled={reviewing !== null}
                        className="text-3xs px-2 py-1 border border-ps-border rounded-md text-ps-label hover:bg-white disabled:opacity-50"
                        title="A filing cannot leave draft while the computation it pins is unreviewed"
                      >
                        {reviewing === s.id ? "Marking…" : "Mark reviewed"}
                      </Button>
                    )}
                    {s.status === "reviewed" && <CheckCircle size={12} className="text-state-ready" />}
                    <ReportExportButtons clientId={clientId} noun="computation sheet" download={(f) => api.incomeTax.computationSheet(s.id, f)} />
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
            ? { kind: "take_back", lossName: `${lossLabel(lossTypes, handEdit.loss.loss_type)}, ${returnYearText(handEdit.loss.assessment_year)}`,
                entryLabel: `the use for FY ${handEdit.take.financial_year}`, byAReturn: handEdit.take.return_type !== "manual" }
            : handEdit.takeHand
              ? { kind: "take_back", lossName: `${lossLabel(lossTypes, handEdit.loss.loss_type)}, ${returnYearText(handEdit.loss.assessment_year)}`,
                  entryLabel: `the ${paise(handEdit.takeHand.amount_paise)} recorded by hand with no year`, byAReturn: false }
              : { kind: "record", lossName: `${lossLabel(lossTypes, handEdit.loss.loss_type)}, ${returnYearText(handEdit.loss.assessment_year)}` }}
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
