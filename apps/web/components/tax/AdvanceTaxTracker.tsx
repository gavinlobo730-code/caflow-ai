"use client";

/**
 * Advance Tax Tracker — IT Act Sections 207 to 211 and 234C
 * Advance tax is payable where it comes to ₹10,000 or more (§208), in 4 instalments (§211(1)(a)).
 * Due dates: 15 Jun (15%), 15 Sep (45%), 15 Dec (75%), 15 Mar (100%)
 *
 * R3.13a: all schedule/interest computation now happens on the backend
 * (domain/income_tax/advance_tax_interest_engine.py) — this page only
 * collects input and displays results. It previously computed Section 234C
 * interest itself with the wrong formula (actual payment-delay months, no
 * 12%/36% trigger tolerance — the Section 234B shape, not 234C's fixed
 * 3/3/3/1-month periods) and wrote straight to advance_tax_payments from
 * the browser.
 *
 * All monetary calculations use integer paise arithmetic (never floating point).
 */

import { paiseFromRupeeInput, sumRupeeInputs } from "@/lib/money/rupeeInput";
import { useState, useEffect, useCallback } from "react";
import { Save, AlertTriangle, CheckCircle, Clock, Plus, Trash2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatPaise } from "@/lib/services/formatting";
import { getClients } from "@/lib/data/clients";
import {
  computeAdvanceTaxInterest, computeSection234ABInterest,
  listAdvanceTaxPayments, saveAdvanceTaxPayments,
  type AdvanceTaxComputeResult, type AdvanceTaxInstallmentInput, type AdvanceTaxObligationAnswer,
  type UnforeseenIncomeInput,
  type Section234ABResult, type SectionInterestResult,
  getSelfAssessmentPosition, createSelfAssessmentChallan, deleteSelfAssessmentChallan,
  type SelfAssessmentPosition,
} from "@/lib/data/income-tax";
import type { Client } from "@/lib/types";

import { financialYearChoicesAround } from "@/lib/dates/periods";
import { Callout, StatutoryNotes } from "@/components/ui/callout";
import { YearPicker } from "@/components/ui/year-picker";
import { UnforeseenIncomePanel, type UnforeseenRow } from "@/components/tax/UnforeseenIncomePanel";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { actWords } from "@/lib/incomeTax/actWords";

// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FY_OPTIONS = financialYearChoicesAround(null);
const INSTALLMENT_LABELS: Record<number, string> = {
  1: "1st Installment (15 Jun)",
  2: "2nd Installment (15 Sep)",
  3: "3rd Installment (15 Dec)",
  4: "4th Installment (15 Mar)",
};

function rowStatus(dueDate: string, requiredPaise: number, paidPaise: number): "paid" | "overdue" | "upcoming" {
  if (paidPaise >= requiredPaise) return "paid";
  if (todayIstISO() > dueDate) return "overdue";
  return "upcoming";
}

// ─── Main Page ────────────────────────────────────────────────────────────────

type AdvanceTaxPart = "instalments" | "interest" | "self-assessment";
const PARTS: { id: AdvanceTaxPart; label: string }[] = [
  { id: "instalments", label: "Instalments" },
  { id: "interest", label: "Interest" },
  { id: "self-assessment", label: "Self-assessment tax" },
];

/** The advance tax tracker for one client. The firm page passes no client and keeps its picker; a client's Tax passes the client, and the picker and
 *  the page's own heading are not drawn (the owner's rule of 11-12-2026, IST: a tool opens where the client is). */
export default function AdvanceTaxTracker({ clientId: fixedClientId }: { clientId?: string }) {
  const [clients, setClients] = useState<Client[]>([]);
  const [pickedClientId, setClientId] = useState("");
  const clientId = fixedClientId ?? pickedClientId;
  // The tracker's three parts, one at a time (POST-A-681, the owner's choice of 11-12-2026, IST): they were stacked in one
  // long column. The client, the year and the summary above them are shared by all three.
  const [part, setPart] = useState<AdvanceTaxPart>("instalments");
  const [fy, setFy] = useState(FY_OPTIONS[0]);
  const say = actWords(fy);
  const [estimatedTaxRs, setEstimatedTaxRs] = useState("");
  // IT-21. Income put forward for §234C(1)'s proviso, held as typed. Never
  // persisted with the instalments: it is a working for the interest figure and
  // the server answers from what is sent.
  const [unforeseenRows, setUnforeseenRows] = useState<UnforeseenRow[]>([]);
  const [editPaidRs, setEditPaidRs] = useState<Record<number, string>>({});
  const [editPaidDate, setEditPaidDate] = useState<Record<number, string>>({});
  const [editChallan, setEditChallan] = useState<Record<number, string>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  // What saving did to the compliance calendar's advance-tax obligations, in the server's words (POST-A-267).
  const [calendarAnswers, setCalendarAnswers] = useState<AdvanceTaxObligationAnswer[] | null>(null);

  const [result, setResult] = useState<AdvanceTaxComputeResult | null>(null);
  const [computeError, setComputeError] = useState<string | null>(null);
  // IT-06. §211(1)(b) gives a §44AD/§44ADA assessee ONE instalment —
  // the whole amount by 15 March — so §234C had been charging such a client
  // for deferring three instalments that were never due. It is a fact about
  // the assessee, not a figure, so the CA says so and the backend decides
  // everything that follows from it.
  const [presumptive, setPresumptive] = useState(false);

  // §234A AND §234B, WHICH THE SERVER HAS COMPUTED ALL ALONG (IT-13).
  // `POST /api/income-tax/interest/234ab` existed with no caller, so this
  // screen showed §234C alone — while §234A charges 1% a month for filing
  // late and §234B 1% a month where the advance tax fell short of 90% of the
  // assessed tax, both on figures already on this page. What the screen
  // could not know are the four facts below. The first two also decide what
  // each §234C instalment is measured against (Explanation 1 to §234C), so
  // they are sent with that request too.
  const [tdsTcsRs, setTdsTcsRs] = useState("");
  // §90/§91 foreign tax credit and §89 relief REDUCE the base both sections
  // charge on, so leaving it at nil over-states the interest for any client
  // who has any — and interest is a sum the client pays over.
  const [reliefRs, setReliefRs] = useState("");
  // BLANK MEANS NOT YET FURNISHED, and that is not the same as nil interest:
  // the engine runs the §234A period to today and says it is still running.
  // A zero for an unfiled return would tell a CA the cheapest moment to file
  // is never.
  const [furnishedOn, setFurnishedOn] = useState("");
  // The four paid-on dates and the unforeseen incomes' dates are optional for the §234C working and the save, and text that is not a date used
  // to read as blank, so the interest was computed (or the register saved) without them and said nothing (frontend_ux-19). The "furnished
  // on" date is read by a different calculation (the §234A period runs to it, or to today) and has a hook of its own, so a typo in one date
  // does not stop the work that does not read it.
  const advDates = useDateProblems();
  // A Save over a date that is wrong says so once, and the sentence goes when the date is right (a copy of it in `error` stayed after the fix).
  const advRefusal = useDateRefusal(advDates.first);
  const lateDates = useDateProblems();
  // The two facts Explanation 2 to §139(1) turns on that no column holds.
  // §44AB applicability is the year's own turnover (domain/income_tax/
  // tax_audit.py needs figures this screen has not got) and §92E is a
  // transfer-pricing report; the server decides the date from them and says
  // whether it could decide at all.
  const [hasAudit, setHasAudit] = useState(false);
  const [hasTP, setHasTP] = useState(false);
  const [lateResult, setLateResult] = useState<Section234ABResult | null>(null);
  const [lateError, setLateError] = useState<string | null>(null);

  // §140A — the Challan 280 the return has to be accompanied by (IT-13).
  // Migration 407 gave it a table; before that a CA keyed Schedule IT off a
  // bank receipt and the ITR keying sheet printed §140A as a structural nil.
  const [saPosition, setSaPosition] = useState<SelfAssessmentPosition | null>(null);
  const [saError, setSaError] = useState<string | null>(null);
  // The challan's deposit date is what the return's credit is dated by: unreadable text is refused in the date's own sentence (frontend_ux-19).
  const saDates = useDateProblems();
  const saRefusal = useDateRefusal(saDates.first);
  const [saBusy, setSaBusy] = useState(false);
  const [saForm, setSaForm] = useState({
    bsr_code: "", deposit_date: "", challan_serial_no: "", bank_name: "",
    tax_rs: "", surcharge_rs: "", cess_rs: "", interest_rs: "", fee_rs: "",
    total_rs: "", major_head: "0021", minor_head: "300",
  });
  // sweep-income-tax-hub-06: "Total paid" tracks Tax+Surcharge+Cess+Interest+
  // Fee until the CA types into it directly — otherwise a CA who fills in only
  // "Tax" got a challan saved with "Total ₹0.00" beside a correct Tax figure,
  // because a blank box parses as nil. Once the CA has typed a total of their
  // own (the challan's counterfoil may not foot to the sum, e.g. a rounding),
  // that value is never overwritten.
  const [saTotalEdited, setSaTotalEdited] = useState(false);
  const SA_SUM_KEYS = ["tax_rs", "surcharge_rs", "cess_rs", "interest_rs", "fee_rs"] as const;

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

  const loadData = useCallback(async () => {
    if (!clientId) return;
    setLoading(true);
    setError(null);
    try {
      const rows = await listAdvanceTaxPayments(clientId, fy);
      const paidRs: Record<number, string> = {};
      const paidDate: Record<number, string> = {};
      const challan: Record<number, string> = {};
      for (const n of [1, 2, 3, 4]) {
        const row = rows.find(r => r.installment_number === n);
        paidRs[n] = row && row.paid_amount_paise > 0 ? (row.paid_amount_paise / 100).toFixed(2) : "";
        paidDate[n] = row?.paid_date ?? "";
        challan[n] = row?.challan_number ?? "";
      }
      setEditPaidRs(paidRs);
      setEditPaidDate(paidDate);
      setEditChallan(challan);
      const withEstimate = rows.find(r => r.estimated_tax_paise > 0);
      if (withEstimate) setEstimatedTaxRs((withEstimate.estimated_tax_paise / 100).toFixed(2));
      // The credit and the relief the register was saved with. Null is "not said" and leaves the box blank; a saved nil shows as 0.00.
      const withCredit = rows.find(r => r.tds_tcs_paise != null);
      if (withCredit) setTdsTcsRs((withCredit.tds_tcs_paise! / 100).toFixed(2));
      const withRelief = rows.find(r => r.relief_paise != null);
      if (withRelief) setReliefRs((withRelief.relief_paise! / 100).toFixed(2));
      // A presumptive register holds the 15 March instalment alone (the server deletes the other three), so one that does is
      // read back as presumptive; it used to reopen on the four-instalment schedule and show interest on three never due.
      if (rows.length > 0) setPresumptive(rows.every(r => r.installment_number === 4));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [clientId, fy]);

  useEffect(() => { loadData(); }, [loadData]);
  // An answer is about the client and year it was given for.
  useEffect(() => { setCalendarAnswers(null); }, [clientId, fy]);
  // So is everything typed here. The estimate, the credit, the relief and the instalments are kept with the register, and
  // `loadData` puts those back: the rest stayed in its boxes when the client or the year changed, so one client's estimate and credit for tax
  // deducted at source were worked into the next client's interest.
  useEffect(() => {
    setEstimatedTaxRs(""); setPresumptive(false); setTdsTcsRs(""); setReliefRs(""); setFurnishedOn("");
    setHasAudit(false); setHasTP(false); setUnforeseenRows([]);
  }, [clientId, fy]);

  // Every figure on this screen drives s.234B and s.234C interest, which is
  // charged per month on a shortfall — so an estimate read as ₹1 does not just
  // understate the tax, it manufactures interest.
  const estimatedTaxPaise = paiseFromRupeeInput(estimatedTaxRs || "0") ?? 0;
  const paidPaiseOf = (n: number | string) => paiseFromRupeeInput(editPaidRs[n as never] || "0");
  // Read once, for both workings: the credit and the relief come off the tax before an instalment (§234C) or the ninety per
  // cent (§234B) is measured. Text that is not an amount is null and stops both; it is never read as nil.
  const tdsTcsPaise = paiseFromRupeeInput(tdsTcsRs || "0");
  const reliefPaise = paiseFromRupeeInput(reliefRs || "0");
  const entityType = clients.find(c => c.id === clientId)?.entity_type ?? null;
  const badPaidInstalment = [1, 2, 3, 4].find((n) => paidPaiseOf(n) === null);

  // IT-21. A row with nothing in it is ignored; one with a date and no amount, or
  // an amount that is not one, STOPS the calculation and says so — the same
  // refusal to compute on a coerced zero, here because a tax read as nil would
  // switch the proviso's relief off without a word.
  const unforeseenParsed = unforeseenRows
    .filter(r => r.arose_on || r.tax_rs.trim())
    .map(r => ({ r, tax: paiseFromRupeeInput(r.tax_rs || "0") }));
  const badUnforeseen = unforeseenParsed.find(({ r, tax }) => !r.arose_on || tax === null);
  const unforeseenIncome: UnforeseenIncomeInput[] = badUnforeseen
    ? []
    : unforeseenParsed.map(({ r, tax }) => ({
        kind: r.kind, arose_on: r.arose_on, tax_paise: tax as number,
        description: r.description.trim() || null,
      }));
  const unforeseenKey = JSON.stringify(unforeseenIncome);
  const unforeseenProblem = badUnforeseen
    ? (!badUnforeseen.r.arose_on
        ? "Every income needs the date it arose."
        : "The tax on an income must be an amount in rupees, e.g. 109375 (commas only where an amount is usually grouped, as in 1,25,000).")
    : null;

  // Server-side compute, debounced 400ms (matches the capital-gains
  // calculator's pattern) so every keystroke doesn't fire a request.
  useEffect(() => {
    if (badPaidInstalment !== undefined) {
      // An instalment that is not an amount stops the calculation and says so.
      // Computing on a coerced zero would report a shortfall — and s.234C
      // charges 1% a month on one — for tax the client has actually paid.
      setResult(null);
      setComputeError(`Instalment ${badPaidInstalment}: enter the amount paid in `
                      + "rupees, e.g. 125000 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    // A date that is not a date reads as blank, which `unforeseenProblem` would call "needs the date it arose": the date's own sentence is the
    // better one and is given inside the debounce below, not here — `15/`, `15/0` and `15/03/2` are all unreadable on the way to a date, and
    // wiping the result at each keystroke would flash an error (frontend_ux-19).
    if (!advDates.first && unforeseenProblem) {
      setResult(null);
      setComputeError(unforeseenProblem);
      return;
    }
    if (estimatedTaxPaise <= 0 || tdsTcsPaise === null || reliefPaise === null) {
      // A credit or relief that is not an amount is said beside its own box (the §234A effect below); here it only stops the
      // working, because an instalment measured against a credit read as nil is measured against the wrong tax.
      setResult(null);
      setComputeError(null);
      return;
    }
    // A request already in flight when a date problem settles must not land over it.
    let cancelled = false;
    const timer = setTimeout(() => {
      if (advDates.first) {
        setResult(null);
        setComputeError(advDates.first);
        return;
      }
      const installments: AdvanceTaxInstallmentInput[] = [1, 2, 3, 4].map(n => ({
        installment_number: n as 1 | 2 | 3 | 4,
        paid_amount_paise: paidPaiseOf(n) as number,
        paid_date: editPaidDate[n] || null,
        challan_number: editChallan[n] || null,
      }));
      computeAdvanceTaxInterest({
        fy, estimated_tax_paise: estimatedTaxPaise, installments,
        is_presumptive_44ad_44ada: presumptive,
        unforeseen_income: unforeseenIncome,
        tds_tcs_paise: tdsTcsPaise, relief_paise: reliefPaise, entity_type: entityType,
      })
        .then(r => { if (!cancelled) { setResult(r); setComputeError(null); } })
        .catch(e => { if (!cancelled) { setResult(null); setComputeError(e instanceof Error ? e.message : "Failed to compute"); } });
    }, 400);
    return () => { cancelled = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fy, estimatedTaxPaise, editPaidRs, editPaidDate, editChallan, presumptive, unforeseenKey, unforeseenProblem, advDates.first,
      tdsTcsPaise, reliefPaise, entityType]);

  // §234A / §234B. Same debounce and the same refusal to compute on a coerced
  // zero: a TDS credit read as nil manufactures a §234B shortfall on tax the
  // client has already suffered deduction on.
  useEffect(() => {
    if (estimatedTaxPaise <= 0 || badPaidInstalment !== undefined
        || tdsTcsPaise === null || reliefPaise === null) {
      setLateResult(null);
      setLateError(tdsTcsPaise === null
        ? "TDS / TCS credit: enter the amount in rupees, e.g. 45000 (commas only where an amount is usually grouped, as in 1,25,000)."
        : reliefPaise === null
          ? "Relief: enter the amount in rupees, e.g. 12000 (commas only where an amount is usually grouped, as in 1,25,000)."
          : null);
      return;
    }
    // The "furnished on" problem is acted on inside the debounce, for the reason given at the first effect, and a request in flight when it
    // settles must not land over it.
    let cancelled = false;
    const timer = setTimeout(() => {
      if (lateDates.first) {
        setLateResult(null);
        setLateError(lateDates.first);
        return;
      }
      computeSection234ABInterest({
        fy,
        tax_on_total_income_paise: estimatedTaxPaise,
        tds_tcs_paise: tdsTcsPaise,
        relief_paise: reliefPaise,
        advance_tax_paid_paise: [1, 2, 3, 4].reduce((t, n) => t + (paidPaiseOf(n) ?? 0), 0),
        return_furnished_on: furnishedOn || null,
        entity_type: entityType,
        has_tax_audit_engagement: hasAudit,
        has_transfer_pricing_report: hasTP,
      })
        .then(r => { if (!cancelled) { setLateResult(r); setLateError(null); } })
        .catch(e => { if (!cancelled) { setLateResult(null); setLateError(e instanceof Error ? e.message : "Failed to compute"); } });
    }, 400);
    return () => { cancelled = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fy, estimatedTaxPaise, editPaidRs, tdsTcsRs, reliefRs, furnishedOn, entityType, hasAudit, hasTP, lateDates.first]);

  const totalPaid = [1, 2, 3, 4].reduce((s, n) => s + (paidPaiseOf(n) ?? 0), 0);
  const totalInterest = result?.total_interest_paise ?? 0;

  // ── §140A. The DUES ARE THE SERVER'S, ALL THREE OF THEM ──────────────────
  //
  // `section_140a_tax_due_paise` is computed by the API from the four figures
  // the section names, so nothing here subtracts TDS or advance tax; the
  // interest is the same §234A+§234B+§234C total this screen already renders
  // above; and the §234F fee is DELIBERATELY NOT SENT, because nothing in this
  // product computes one and a zero would appropriate a payment against a fee
  // that may be due. The server names each absence rather than defaulting it.
  const section140aTaxDuePaise = lateResult?.section_140a_tax_due_paise ?? null;
  const totalInterestDuePaise = lateResult
    ? totalInterest + lateResult.total_interest_paise : null;

  const loadSelfAssessment = useCallback(async () => {
    if (!clientId) { setSaPosition(null); return; }
    try {
      const dues = section140aTaxDuePaise === null ? undefined : {
        taxDuePaise: section140aTaxDuePaise,
        interestDuePaise: totalInterestDuePaise ?? undefined,
      };
      setSaPosition(await getSelfAssessmentPosition(clientId, fy, dues));
      setSaError(null);
    } catch (e) {
      setSaPosition(null);
      setSaError(e instanceof Error ? e.message : "Failed to load the challans");
    }
  }, [clientId, fy, section140aTaxDuePaise, totalInterestDuePaise]);

  useEffect(() => { loadSelfAssessment(); }, [loadSelfAssessment]);

  // One handler for all six amount boxes. The five that make up the total
  // keep "Total paid" in step, by re-summing on every keystroke, until the CA
  // edits "Total paid" itself — from then on the CA's own figure is the one
  // that is recorded, since a real challan need not foot to the sum exactly.
  function handleSaAmountChange(
    key: "tax_rs" | "surcharge_rs" | "cess_rs" | "interest_rs" | "fee_rs" | "total_rs",
    value: string,
  ) {
    if (key === "total_rs") {
      setSaTotalEdited(true);
      setSaForm(prev => ({ ...prev, total_rs: value }));
      return;
    }
    setSaForm(prev => {
      const next = { ...prev, [key]: value };
      if (saTotalEdited) return next;
      return { ...next, total_rs: sumRupeeInputs(SA_SUM_KEYS.map(k => next[k])) };
    });
  }

  async function handleAddChallan() {
    // A new attempt begins, so what the last one said is no longer true. (The date's own sentence is not in `saError`: it is in the latch,
    // which withdraws it when the date is right. Left in place, an answer to an earlier attempt was hidden under it and came back.)
    setSaError(null);
    if (!clientId) { setSaError("Select a client first."); return; }
    if (saDates.first) { saRefusal.refuse(); return; }
    // Every amount through the one parser. A blank box is nil, and anything
    // that is not an amount stops the save rather than being coerced — a
    // coerced zero on `total_paise` records a challan for nothing and claims
    // the credit on the return anyway.
    const amounts: Record<string, number | null> = {
      tax_paise: paiseFromRupeeInput(saForm.tax_rs || "0"),
      surcharge_paise: paiseFromRupeeInput(saForm.surcharge_rs || "0"),
      cess_paise: paiseFromRupeeInput(saForm.cess_rs || "0"),
      interest_paise: paiseFromRupeeInput(saForm.interest_rs || "0"),
      fee_paise: paiseFromRupeeInput(saForm.fee_rs || "0"),
      total_paise: paiseFromRupeeInput(saForm.total_rs || "0"),
    };
    const bad = Object.entries(amounts).find(([, v]) => v === null);
    if (bad) {
      setSaError(`${bad[0].replace("_paise", "").replace("_", " ")}: enter the amount in `
                 + "rupees, e.g. 50000 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    setSaBusy(true);
    try {
      await createSelfAssessmentChallan({
        client_id: clientId,
        financial_year: fy,
        bsr_code: saForm.bsr_code.trim(),
        deposit_date: saForm.deposit_date,
        challan_serial_no: saForm.challan_serial_no.trim(),
        tax_paise: amounts.tax_paise as number,
        surcharge_paise: amounts.surcharge_paise as number,
        cess_paise: amounts.cess_paise as number,
        interest_paise: amounts.interest_paise as number,
        fee_paise: amounts.fee_paise as number,
        total_paise: amounts.total_paise as number,
        major_head: saForm.major_head,
        minor_head: saForm.minor_head,
        bank_name: saForm.bank_name.trim() || null,
      });
      setSaForm({
        bsr_code: "", deposit_date: "", challan_serial_no: "", bank_name: "",
        tax_rs: "", surcharge_rs: "", cess_rs: "", interest_rs: "", fee_rs: "",
        total_rs: "", major_head: "0021", minor_head: "300",
      });
      setSaTotalEdited(false);
      await loadSelfAssessment();
    } catch (e) {
      setSaError(e instanceof Error ? e.message : "Failed to record the challan");
    } finally {
      setSaBusy(false);
    }
  }

  async function handleRemoveChallan(id: string, serial: string) {
    if (!(await confirmDialog({ message: `Remove challan ${serial}? A challan the client actually paid should be `
      + "corrected rather than removed — the return has to be accompanied by "
      + "proof of every payment.", danger: true, confirmLabel: "Remove" }))) return;
    setSaBusy(true);
    setSaError(null);
    try {
      await deleteSelfAssessmentChallan(id);
      await loadSelfAssessment();
    } catch (e) {
      setSaError(e instanceof Error ? e.message : "Failed to remove the challan");
    } finally {
      setSaBusy(false);
    }
  }

  async function handleSave() {
    // A new attempt begins, so what the last one said is no longer true (see handleAddChallan).
    setError(null);
    if (!clientId || estimatedTaxPaise <= 0) {
      setError("Enter estimated annual tax first");
      return;
    }
    if (advDates.first) { advRefusal.refuse(); return; }
    if (tdsTcsPaise === null || reliefPaise === null) {
      setError("The TDS / TCS credit and the relief under Interest must each be an amount in rupees, or left blank.");
      return;
    }
    setSaving(true);
    try {
      const installments: AdvanceTaxInstallmentInput[] = [1, 2, 3, 4].map(n => ({
        installment_number: n as 1 | 2 | 3 | 4,
        paid_amount_paise: paidPaiseOf(n) as number,
        paid_date: editPaidDate[n] || null,
        challan_number: editChallan[n] || null,
      }));
      const saved = await saveAdvanceTaxPayments({
        client_id: clientId, fy, estimated_tax_paise: estimatedTaxPaise, installments,
        is_presumptive_44ad_44ada: presumptive,
        // Kept with the register, and the calendar's instalments are judged against the same tax due as the table. A blank box is
        // left out: "not said" is stored apart from nil.
        ...(tdsTcsRs.trim() ? { tds_tcs_paise: tdsTcsPaise } : {}), ...(reliefRs.trim() ? { relief_paise: reliefPaise } : {}),
      });
      setCalendarAnswers(saved.compliance_obligations ?? null);
      setSaveMsg("Saved");
      setTimeout(() => setSaveMsg(null), 3000);
      await loadData();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {!fixedClientId && (
      <PageHeader
        back={{ href: "/income-tax", label: "Income Tax" }}
        title="Advance Tax Tracker"
        subtitle={
          <span title={result?.basis ?? undefined}>
            {presumptive
              ? say("IT Act Section 211(1)(b) — one instalment, the whole amount by 15 March")
              : say("IT Act Section 211(1)(a) — 4 installments per FY")}
          </span>
        }
      />
      )}

      {/* Controls */}
      <div className="flex flex-wrap gap-3 items-end">
        {!fixedClientId && (
        <div>
          <label className="text-xs text-ps-label">Client</label>
          <div className="mt-1 min-w-[200px]">
            <ClientLookup
              clients={clients}
              value={clientId}
              onChange={setClientId}
              ariaLabel="Client"
              placeholder="Select client…"
            />
          </div>
        </div>
        )}
        <div>
          <label className="block text-xs text-ps-label">Financial Year</label>
          <YearPicker value={fy} onChange={setFy} className="mt-1 w-auto" />
        </div>
        <div>
          <label className="text-xs text-ps-label" title="The tax on the year's income before TDS, TCS and reliefs, which are entered under Interest.">Estimated Annual Tax (₹)</label>
          <input aria-label="Estimated Annual Tax (₹)" type="number" min="0" step="0.01" value={estimatedTaxRs}
            onChange={e => setEstimatedTaxRs(e.target.value)}
            className="block mt-1 border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand w-48"
            placeholder="Enter tax amount" />
        </div>
        <label className="flex items-center gap-1.5 text-xs text-ps-label pb-2"
               title={say("IT Act §211(1)(b) — the whole advance tax by 15 March, and §234C(1)(b) charges only on that.")}>
          <input type="checkbox" checked={presumptive}
                 onChange={e => setPresumptive(e.target.checked)} />
          {say("Presumptive (§44AD or §44ADA)")}
        </label>
        <Button onClick={handleSave} disabled={saving || !clientId}>
          <Save size={14} className="mr-1" /> {saving ? "Saving…" : "Save"}
        </Button>
      </div>

      {/* The newest answer is the one shown: every attempt clears `error` before it refuses a date, so an answer that is here came after the date's sentence. */}
      {(error || advRefusal.shown) && <Callout tone="problem">{error || advRefusal.shown}</Callout>}
      {/* The live working says a wrong date in that date's own sentence, and so does Save's refusal: the same sentence is drawn once (POST-A-395). */}
      {computeError && computeError !== (error || advRefusal.shown) && <Callout tone="problem">{computeError}</Callout>}
      {saveMsg && <div className="bg-state-ready-surface text-state-ready rounded-lg px-5 py-2 text-sm">{saveMsg}</div>}
      {/* What saving did to the compliance calendar, in the server's words. The live region is always on the page, so that what
          is put in it is announced; the tone is attention only for an obligation the server left open or could not touch. */}
      <div role="status" className="space-y-2 empty:!mt-0">
        {calendarAnswers && calendarAnswers.length > 0 && (
          <>
            <Callout tone={calendarAnswers.some(a => a.needs_action) ? "attention" : "note"}
              title="Saved. What became of the advance-tax obligations on the compliance calendar:">
              <ul className="list-disc pl-5 space-y-1">
                {calendarAnswers.map((a, i) => (
                  <li key={`${a.instalment ?? "all"}-${i}`}>{a.message}</li>
                ))}
              </ul>
            </Callout>
            <button type="button" onClick={() => setCalendarAnswers(null)} className="text-xs text-ps-label underline">Dismiss</button>
          </>
        )}
      </div>

      {/* Summary */}
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
        {[
          { label: "Estimated Tax", value: formatPaise(estimatedTaxPaise) },
          { label: "Total Paid", value: formatPaise(totalPaid) },
          { label: say("Interest under §234C"), value: formatPaise(totalInterest), red: totalInterest > 0 },
          // §234A + §234B, beside §234C rather than instead of it: three
          // different charges on three different facts, and a CA reconciles
          // the total against the portal's own computation sheet.
          {
            label: say("Interest under §234A and §234B"),
            value: lateResult ? formatPaise(lateResult.total_interest_paise) : "—",
            red: (lateResult?.total_interest_paise ?? 0) > 0,
          },
          {
            label: "Total interest",
            value: lateResult ? formatPaise(totalInterest + lateResult.total_interest_paise) : "—",
            red: totalInterest + (lateResult?.total_interest_paise ?? 0) > 0,
          },
        ].map(s => (
          <Card key={s.label}>
            <CardContent className="pt-4 pb-3">
              <p className={`text-lg font-bold tabular-nums ${s.red ? "text-state-problem" : "text-ps-ink"}`}>{s.value}</p>
              <p className="text-xs text-ps-label mt-0.5">{s.label}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="overflow-x-auto">
        <div role="group" aria-label="Part of the tracker" className="flex w-fit gap-0.5 rounded-lg bg-ps-muted p-1">
          {PARTS.map((t) => (
            <button key={t.id} type="button" aria-pressed={part === t.id} onClick={() => setPart(t.id)}
              className={`whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                part === t.id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Installment table */}
      {part === "instalments" && (
      <Card>
        {loading ? (
          <TableSkeleton cols={9} bare />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                  <th className="px-5 py-3 text-left">Installment</th>
                  <th className="px-3 py-3 text-left">Due Date</th>
                  <th className="px-3 py-3 text-right">Required %</th>
                  <th className="px-3 py-3 text-right">Required Amount</th>
                  <th className="px-3 py-3 text-right">Paid Amount (₹)</th>
                  <th className="px-3 py-3 text-left">Paid Date</th>
                  <th className="px-3 py-3 text-left">Challan No.</th>
                  <th className="px-3 py-3 text-right">{say("Interest §234C")}</th>
                  <th className="px-5 py-3 text-left">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {(presumptive ? [4] : [1, 2, 3, 4]).map(n => {
                  const inst = result?.installments?.find(i => i.installment_number === n);
                  const dueDate = inst?.due_date ?? "";
                  // No local fallback. [15, 45, 75, 100] was §208's schedule
                  // written into the browser, and it is wrong for a §44AD/§44ADA
                  // assessee, whose one instalment is 100% by 15 March — the
                  // same second-copy defect as the rest of IT-06, just smaller.
                  // Until the server answers there is no percentage to state.
                  const requiredPercent = inst?.cumulative_required_percent ?? null;
                  const requiredPaise = inst?.required_cumulative_paise ?? 0;
                  const interest = inst?.interest_paise ?? 0;
                  const paidPaise = paidPaiseOf(n) ?? 0;
                  const status = dueDate ? rowStatus(dueDate, requiredPaise, paidPaise) : "upcoming";

                  const statusEl = status === "paid"
                    ? <span className="inline-flex items-center gap-1 text-xs text-state-ready bg-state-ready-surface px-2 py-0.5 rounded-full"><CheckCircle size={11} /> Paid</span>
                    : status === "overdue"
                    ? <span className="inline-flex items-center gap-1 text-xs text-state-problem bg-state-problem-surface px-2 py-0.5 rounded-full"><AlertTriangle size={11} /> Overdue</span>
                    : <span className="inline-flex items-center gap-1 text-xs text-ps-label bg-ps-muted px-2 py-0.5 rounded-full"><Clock size={11} /> Upcoming</span>;

                  return (
                    <tr key={n} className="hover:bg-ps-bg">
                      <td className="px-5 py-3 text-sm font-medium">{INSTALLMENT_LABELS[n]}</td>
                      <td className="px-3 py-3 text-xs text-ps-label">{formatDate(dueDate)}</td>
                      <td className="px-3 py-3 text-sm text-right tabular-nums">
                        {requiredPercent === null ? "—" : `${requiredPercent}%`}
                      </td>
                      <td className="px-3 py-3 text-sm text-right tabular-nums font-medium">
                        {formatPaise(requiredPaise)}
                        {(inst?.unforeseen_excluded_paise ?? 0) > 0 && (
                          <span className="block text-3xs font-normal text-ps-hint"
                                title={say("Income that arose after this date and met the §234C(1) proviso's condition is left out of what this instalment is measured against.")}>
                            excl. {formatPaise(inst?.unforeseen_excluded_paise ?? 0)} arising later
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <input type="number" min="0" step="0.01"
                          aria-label={`Instalment ${n} amount paid (₹)`}
                          value={editPaidRs[n] ?? ""}
                          onChange={e => setEditPaidRs(prev => ({ ...prev, [n]: e.target.value }))}
                          className="w-28 border border-ps-border rounded px-2 py-1 text-sm text-right outline-none focus:border-brand" />
                      </td>
                      <td className="px-3 py-3">
                        <DateInput
                          key={`${clientId}:${fy}:paid${n}`}
                          financialYear={fy}
                          aria-label={`Instalment ${n} paid on`}
                          notAfter={todayIstISO()}
                          value={editPaidDate[n] ?? ""}
                          onChange={v => setEditPaidDate(prev => ({ ...prev, [n]: v }))}
                          onStateChange={advDates.watch(`paid${n}`, `Instalment ${n} paid on`, { afterMax: true })}
                          className="border border-ps-border rounded px-2 py-1 text-xs outline-none focus:border-brand" />
                      </td>
                      <td className="px-3 py-3">
                        <input aria-label={`BSR code or challan number, instalment ${n}`} type="text"
                          value={editChallan[n] ?? ""}
                          onChange={e => setEditChallan(prev => ({ ...prev, [n]: e.target.value }))}
                          placeholder="BSR/challan"
                          className="w-32 border border-ps-border rounded px-2 py-1 text-xs outline-none focus:border-brand" />
                      </td>
                      <td className={`px-3 py-3 text-sm text-right tabular-nums ${interest > 0 ? "text-state-problem font-semibold" : "text-ps-hint"}`}>
                        {interest > 0 ? formatPaise(interest) : "—"}
                      </td>
                      <td className="px-5 py-3">{statusEl}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {/* What the instalments were measured against, in the server's own sentences (Explanation 1 to §234C; §208). */}
            {(result?.notes?.length ?? 0) > 0 && (
              <div className="px-5 py-3 border-t border-ps-border space-y-1">
                {result?.notes?.map((n, i) => <p key={i} className="text-2xs text-ps-label">{n}</p>)}
                <p className="text-2xs text-ps-hint">The TDS / TCS credit and the relief are entered under Interest.</p>
              </div>
            )}
          </div>
        )}
      </Card>
      )}

      {/* §234C(1)'s proviso for income nobody could have foreseen (IT-21). The
          screen collects and renders; the engine decides, condition included. */}
      {part === "interest" && (<>
      <Card>
        <CardContent className="pt-4 space-y-3">
          <h2 className="text-sm font-semibold text-ps-ink">
            {say("Income that arose after an instalment date — §234C(1) proviso")}
          </h2>
          <UnforeseenIncomePanel
            clientId={clientId}
            fy={fy}
            rows={unforeseenRows}
            onChange={setUnforeseenRows}
            lines={result?.unforeseen_income}
            caveats={result?.caveats}
            problem={advDates.first ? null : unforeseenProblem}
            watchDate={advDates.watch}
          />
        </CardContent>
      </Card>

      {/* §234A and §234B — the server has computed these all along (IT-13). */}
      <Card>
        <CardContent className="pt-4 space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h2 className="text-sm font-semibold text-ps-ink">
              {say("Late filing and short payment — §234A, §234B")}
            </h2>
            <span className="text-2xs text-ps-hint">
              Computed from the estimated tax and the instalments above.
            </span>
          </div>

          <div className="flex flex-wrap items-end gap-4">
            <div>
              <label className="text-xs text-ps-label">TDS / TCS credit (₹)</label>
              <input aria-label="TDS / TCS credit (₹)" type="text" inputMode="decimal" value={tdsTcsRs}
                onChange={e => setTdsTcsRs(e.target.value)}
                className="block mt-1 border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand w-40"
                placeholder="0.00" />
              <p className="text-3xs text-ps-hint mt-1 max-w-[14rem]">
                Saved with the register, and so is the relief.
              </p>
            </div>
            <div>
              <label className="text-xs text-ps-label">{say("Relief under §89, §90 or §91 (₹)")}</label>
              <input aria-label={say("Relief under §89, §90 or §91 (₹)")} type="text" inputMode="decimal" value={reliefRs}
                onChange={e => setReliefRs(e.target.value)}
                className="block mt-1 border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand w-40"
                placeholder="0.00" />
            </div>
            <div>
              <label htmlFor="at-furnished-on" className="text-xs text-ps-label">Return furnished on</label>
              <DateInput id="at-furnished-on" value={furnishedOn}
                onChange={setFurnishedOn}
                onStateChange={lateDates.watch("furnished", "Return furnished on")}
                className="block mt-1 border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand" />
              <p className="text-3xs text-ps-hint mt-1 max-w-[16rem]">
                {say("Leave blank if it has not been filed — the §234A period then runs to today and keeps running.")}
              </p>
            </div>
            <label className="flex items-center gap-1.5 text-xs text-ps-label pb-2"
                   title={say("IT Act §139(1), Explanation 2(a)(ii) — accounts required to be audited.")}>
              <input type="checkbox" checked={hasAudit} onChange={e => setHasAudit(e.target.checked)} />
              Tax audit applies
            </label>
            <label className="flex items-center gap-1.5 text-xs text-ps-label pb-2"
                   title={say("IT Act §139(1), Explanation 2(aa) — a report under §92E is required.")}>
              <input type="checkbox" checked={hasTP} onChange={e => setHasTP(e.target.checked)} />
              {say("§92E report required")}
            </label>
          </div>

          {lateError && <p className="text-xs text-state-problem">{lateError}</p>}

          {!lateResult ? (
            <p className="text-xs text-ps-hint">
              Enter the estimated annual tax above to see what filing late or paying
              short would cost.
            </p>
          ) : (
            <>
              <div className="grid md:grid-cols-2 gap-3">
                <InterestBlock r={lateResult.section_234a} />
                <InterestBlock r={lateResult.section_234b} />
              </div>
              <div className="rounded-lg bg-ps-bg border border-ps-border px-3 py-2 space-y-1">
                <p className="text-2xs text-ps-label">
                  {say("§139(1) due date ")}<span className="font-medium tabular-nums">{formatDate(lateResult.itr_due_date.due_date)}</span>
                  {" — "}{lateResult.itr_due_date.basis}
                </p>
                {/* `decided: false` means the statute does not settle the date on
                    facts this app holds, so the EARLIER of the two was taken and
                    the §234A figure above is a FLOOR. Saying nothing would let a
                    CA read a floor as the answer. */}
                {!lateResult.itr_due_date.decided && (
                  <p className="text-2xs text-state-attention flex items-start gap-1">
                    <AlertTriangle size={11} className="mt-0.5 flex-shrink-0" />
                    {say("The due date is not settled on what is recorded for this client, so the earlier of the two was used and the §234A interest above is a floor.")}
                    {(lateResult.itr_due_date.statutory_gaps ?? []).length > 0
                      && ` ${lateResult.itr_due_date.statutory_gaps.join(" ")}`}
                  </p>
                )}
                {!lateResult.return_furnished_on && (
                  <p className="text-2xs text-ps-label">
                    {say("Not yet furnished — §234A is charged to ")}{formatDate(lateResult.assessment_date)} and
                    grows by a further month, or part of one, until it is.
                  </p>
                )}
              </div>
            </>
          )}
        </CardContent>
      </Card>
      </>)}

      {/* §140A — the Challan 280 the return is accompanied by (IT-13). */}
      {part === "self-assessment" && (
      <Card>
        <CardContent className="pt-4 space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h2 className="text-sm font-semibold text-ps-ink">
              {say("Self-assessment tax — §140A, Challan 280")}
            </h2>
            <span className="text-2xs text-ps-hint">
              Payable before the return is furnished; the return is accompanied by proof.
            </span>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            <SaFigure label="Recorded challans"
                      value={saPosition ? String((saPosition.challans ?? []).length) : "—"} />
            <SaFigure label="Total paid"
                      value={saPosition ? formatPaise(saPosition.total_paid_paise) : "—"} />
            <SaFigure label={say("§140A tax due")}
                      value={section140aTaxDuePaise === null ? "—" : formatPaise(section140aTaxDuePaise)} />
            <SaFigure label="To pay with the return, to the nearest ₹10"
                      value={saPosition?.amount_payable_paise == null ? "—" : formatPaise(saPosition.amount_payable_paise)} />
            <SaFigure label="Tax still outstanding"
                      value={saPosition?.appropriation
                        ? formatPaise(saPosition.appropriation.tax_outstanding_paise) : "—"}
                      red={(saPosition?.appropriation?.tax_outstanding_paise ?? 0) > 0} />
          </div>

          {/* The appropriation. NOT pro rata — §140A(1)'s Explanation settles
              the fee first, then the interest, and only the balance reduces
              the tax, which is the figure §234A and §234B keep charging on. */}
          {saPosition?.appropriation && (
            <div className="rounded-lg bg-ps-bg border border-ps-border px-3 py-2">
              <p className="text-2xs text-ps-body mb-1">
                {say("§140A(1) appropriates a short payment in its own order — fee, then interest, then tax. It is not split proportionally.")}
              </p>
              <div className="grid grid-cols-3 gap-2 text-2xs text-ps-body max-sm:grid-cols-1">
                <span>Towards fee <span className="font-medium tabular-nums">
                  {formatPaise(saPosition.appropriation.towards_fee_paise)}</span></span>
                <span>Towards interest <span className="font-medium tabular-nums">
                  {formatPaise(saPosition.appropriation.towards_interest_paise)}</span></span>
                <span>Towards tax <span className="font-medium tabular-nums">
                  {formatPaise(saPosition.appropriation.towards_tax_paise)}</span></span>
              </div>
            </div>
          )}

          {/* Add a challan. BSR code, date and serial number are Schedule IT's
              own three identifying particulars; the split is what the bank's
              counterfoil carries. */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 max-sm:grid-cols-1">
            <label className="text-xs text-ps-label">BSR code
              <input type="text" inputMode="numeric" value={saForm.bsr_code}
                onChange={e => setSaForm({ ...saForm, bsr_code: e.target.value })}
                className="block mt-1 w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                placeholder="7 digits" />
            </label>
            <label className="text-xs text-ps-label">Deposited on
              <DateInput id="sa-deposit-date" value={saForm.deposit_date} notAfter={todayIstISO()}
                onChange={v => setSaForm({ ...saForm, deposit_date: v })}
                onStateChange={saDates.watch("deposit", "Deposited on", { afterMax: true })}
                className="block mt-1 w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand" />
            </label>
            <label className="text-xs text-ps-label">Challan serial no.
              <input type="text" value={saForm.challan_serial_no}
                onChange={e => setSaForm({ ...saForm, challan_serial_no: e.target.value })}
                className="block mt-1 w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                placeholder="e.g. 00123" />
            </label>
            <label className="text-xs text-ps-label">Bank
              <input type="text" value={saForm.bank_name}
                onChange={e => setSaForm({ ...saForm, bank_name: e.target.value })}
                className="block mt-1 w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                placeholder="Optional" />
            </label>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-6 gap-2 max-sm:grid-cols-1">
            {([
              ["tax_rs", "Tax (₹)"], ["surcharge_rs", "Surcharge (₹)"],
              ["cess_rs", "Cess (₹)"], ["interest_rs", "Interest (₹)"],
              ["fee_rs", say("Fee §234F (₹)")], ["total_rs", "Total paid (₹)"],
            ] as const).map(([key, label]) => (
              <label key={key} className="text-xs text-ps-label">{label}
                <input type="text" inputMode="decimal" value={saForm[key]}
                  onChange={e => handleSaAmountChange(key, e.target.value)}
                  className="block mt-1 w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                  placeholder="0.00" />
                {key === "total_rs" && !saTotalEdited && (
                  <span className="block mt-1 text-2xs text-ps-hint">
                    Sum of the figures above — edit if the challan shows a
                    different total.
                  </span>
                )}
              </label>
            ))}
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <label className="text-xs text-ps-label">Major head
              <select value={saForm.major_head}
                onChange={e => setSaForm({ ...saForm, major_head: e.target.value })}
                className="block mt-1 border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand">
                <option value="0021">0021 — other than companies</option>
                <option value="0020">0020 — companies</option>
              </select>
            </label>
            <label className="text-xs text-ps-label">Minor head
              <select value={saForm.minor_head}
                onChange={e => setSaForm({ ...saForm, minor_head: e.target.value })}
                className="block mt-1 border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand">
                <option value="300">300 — self-assessment tax</option>
                <option value="100">100 — advance tax</option>
                <option value="400">400 — tax on regular assessment</option>
              </select>
            </label>
            <Button onClick={handleAddChallan} disabled={saBusy || !clientId}>
              <Plus size={14} className="mr-1" /> {saBusy ? "Saving…" : "Record challan"}
            </Button>
          </div>

          {(saError || saRefusal.shown) && <p className="text-xs text-state-problem">{saError || saRefusal.shown}</p>}

          {saPosition && (saPosition.challans ?? []).length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-ps-label bg-ps-bg">
                    <th className="py-1.5 pr-3 font-medium">BSR</th>
                    <th className="py-1.5 pr-3 font-medium">Deposited</th>
                    <th className="py-1.5 pr-3 font-medium">Serial</th>
                    <th className="py-1.5 pr-3 font-medium">Head</th>
                    <th className="py-1.5 pr-3 font-medium text-right">Total</th>
                    <th className="py-1.5 font-medium" />
                  </tr>
                </thead>
                <tbody>
                  {saPosition.challans.map(c => (
                    <tr key={c.id} className="border-t border-ps-border">
                      <td className="py-1.5 pr-3 font-mono">{c.bsr_code}</td>
                      <td className="py-1.5 pr-3 tabular-nums">{formatDate(c.deposit_date)}</td>
                      <td className="py-1.5 pr-3 font-mono">{c.challan_serial_no}</td>
                      <td className="py-1.5 pr-3">{c.major_head}/{c.minor_head}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{formatPaise(c.total_paise)}</td>
                      <td className="py-1.5 text-right">
                        <Button variant="plain" size="none" type="button" disabled={saBusy}
                          onClick={() => handleRemoveChallan(c.id, c.challan_serial_no)}
                          className="text-ps-hint hover:text-state-problem"
                          aria-label={`Remove challan ${c.challan_serial_no}`}>
                          <Trash2 size={13} />
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* GAPS ARE ACTIONABLE AND CAVEATS ARE NOT, and they are rendered
              differently for that reason — a mis-headed challan or an unpaid
              §140A balance needs doing something about; the statement that
              the interest came from the panel above needs reading once. */}
          <StatutoryNotes gaps={saPosition?.gaps} caveats={saPosition?.caveats} />
        </CardContent>
      </Card>
      )}

      <p className="text-xs text-ps-hint text-center">
        {say("Interest computed under IT Act Section 234C: a fixed 3-month period on the shortfall for instalments 1–3, 1 month for instalment 4 — not based on how late the payment actually was. CA Review Required before filing.")}
      </p>
    </div>
  );
}

/** One figure on the §140A panel. A dash is not a zero: "—" means nothing has
 *  been computed or recorded yet, and rendering it as ₹0 would tell a CA the
 *  self-assessment tax is nil when nobody has worked it out. */
function SaFigure({ label, value, red }: { label: string; value: string; red?: boolean }) {
  return (
    <div className="rounded-lg bg-ps-bg border border-ps-border px-3 py-2">
      <p className={`text-sm font-semibold tabular-nums ${red ? "text-state-problem" : "text-ps-ink"}`}>{value}</p>
      <p className="text-2xs text-ps-label mt-0.5">{label}</p>
    </div>
  );
}

/** One section's answer, with its own reasons shown rather than summarised —
 *  each sentence names the rule applied and the figures it was applied to,
 *  which is what a CA checks against the portal's computation sheet. */
function InterestBlock({ r }: { r: SectionInterestResult }) {
  return (
    <div className="rounded-lg border border-ps-border p-3 space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-xs font-semibold text-ps-body">{r.section}</span>
        <span className={`text-base font-bold tabular-nums ${r.interest_paise > 0 ? "text-state-problem" : "text-ps-ink"}`}>
          {formatPaise(r.interest_paise)}
        </span>
      </div>
      {r.applies && (
        <p className="text-2xs text-ps-label tabular-nums">
          {formatPaise(r.rounded_base_paise ?? r.base_paise)} × 1% × {r.months} month{r.months === 1 ? "" : "s"}
          {r.from_date && r.to_date ? ` · ${formatDate(r.from_date)} to ${formatDate(r.to_date)}` : ""}
        </p>
      )}
      {r.reasons.map((x, i) => (
        <p key={i} className="text-3xs text-ps-hint">{x}</p>
      ))}
    </div>
  );
}
