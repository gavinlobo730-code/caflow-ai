"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, Trash2, Loader2 } from "lucide-react";
import { formatPaise } from "@/lib/services/formatting";
import {
  getWorksheet, saveWorksheet,
  type HousePropertyResult, type WorksheetResponse,
} from "@/lib/data/income-tax";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { bpsFromPercentInput, paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { Callout } from "@/components/ui/callout";

import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { actWords } from "@/lib/incomeTax/actWords";
// The redeploy-window FALLBACK for the vocabularies `domain/income_tax/
// house_property` owns (USES, PURPOSES) — the Schedule III caption shape. Each
// is pinned from the Python side against the module, because a list asserted
// against its own copy passes whenever both drift together.
const USE_OPTIONS = [
  { key: "let_out", label: "Let out" },
  { key: "self_occupied", label: "Self-occupied" },
  { key: "deemed_let_out", label: "Deemed let-out (a third house)" },
  { key: "let_with_furniture", label: "Let with furniture, as one letting" },
  { key: "own_business", label: "Used for the owner's own business" },
  { key: "stock_in_trade", label: "A builder's unsold house" },
  { key: "no_longer_owned", label: "No longer owned" },
];
const PURPOSE_OPTIONS = [
  { key: "", label: "Not stated" },
  { key: "acquire_construct", label: "To acquire or construct" },
  { key: "repair_renew_reconstruct", label: "To repair, renew or reconstruct" },
];

interface Row {
  key: string; name: string; use: string; sharePct: string;
  municipalValue: string; fairRent: string; standardRent: string;
  rent: string; unrealised: string; rule4: "" | "yes" | "no"; vacant: boolean;
  municipalTax: string; interest: string; preConstruction: string;
  completionFy: string; loanTakenOn: string; completedOn: string; loanPurpose: string;
  lenderCertificate: "" | "yes" | "no";
  livedIn: boolean; certificateOn: string; arrears: string; recovered: string;
  repairs: string; depreciation: string; otherExpenses: string;
}
type Money = "municipalValue" | "fairRent" | "standardRent" | "rent" | "unrealised" | "municipalTax" | "repairs" | "depreciation" | "otherExpenses";

/** The boxes each use asks for. One that is not asked for is not sent, so a figure typed before the use was changed cannot decide anything. */
const VALUE_BOXES: [string, Money][] = [
  ["Municipal value (₹)", "municipalValue"], ["Fair rent (₹)", "fairRent"], ["Standard rent (₹) — if fixed", "standardRent"]];
const TAX_BOX: [string, Money] = ["Municipal tax paid (₹)", "municipalTax"];
const BOXES: Record<string, [string, Money][]> = {
  let_out: [...VALUE_BOXES, ["Rent receivable (₹)", "rent"], ["Unrealised rent (₹)", "unrealised"], TAX_BOX],
  deemed_let_out: [...VALUE_BOXES, TAX_BOX],
  stock_in_trade: [...VALUE_BOXES, TAX_BOX],
  let_with_furniture: [["Rent receivable (₹)", "rent"], TAX_BOX, ["Repairs and insurance (₹)", "repairs"], ["Depreciation (₹)", "depreciation"],
    ["Other expenses of the letting (₹)", "otherExpenses"]],
};
const boxesFor = (use: string) => BOXES[use] ?? [];
/** The interest boxes: none for a house that brings no income here, and no instalments for one let with furniture. */
const takesInterest = (use: string) => use !== "own_business" && use !== "no_longer_owned";
const takesInstalments = (use: string) => takesInterest(use) && use !== "let_with_furniture";

/** The uses whose working is an annual value, so the line of figures is drawn for them alone. */
const VALUED = ["let_out", "deemed_let_out", "self_occupied", "stock_in_trade"];

let _seq = 0;
function newRow(over: Partial<Row> = {}): Row {
  _seq += 1;
  return {
    key: `p${Date.now().toString(36)}${_seq}`, name: "", use: "let_out", sharePct: "100",
    municipalValue: "", fairRent: "", standardRent: "", rent: "", unrealised: "",
    rule4: "", vacant: false, municipalTax: "", interest: "", preConstruction: "",
    completionFy: "", loanTakenOn: "", completedOn: "", loanPurpose: "", lenderCertificate: "",
    livedIn: false, certificateOn: "", arrears: "", recovered: "", repairs: "", depreciation: "", otherExpenses: "", ...over,
  };
}

/** A saved payload back into the rows the CA edits. Defensive on every field:
 *  a row written before a field existed has no key for it. */
function rowsFrom(payload: unknown): Row[] {
  const p = objectOrNull<{ properties?: unknown }>(payload);
  return arrayOrEmpty<Record<string, unknown>>(p?.properties).map(o => {
    const boxText = (k: string) => (typeof o[k] === "number" ? rupeeInputFromPaise(o[k] as number) : "");
    const str = (k: string) => (typeof o[k] === "string" ? (o[k] as string) : "");
    const bps = typeof o.share_bps === "number" ? o.share_bps : 10000;
    // A spread of `{ key: undefined }` would OVERWRITE the generated key, so the
    // saved one is passed only where there is one.
    const saved = str("key");
    return newRow({
      ...(saved ? { key: saved } : {}), name: str("name"), use: str("use") || "let_out",
      sharePct: rupeeInputFromPaise(bps).replace(/\.00$/, ""),
      municipalValue: boxText("municipal_value_paise"), fairRent: boxText("fair_rent_paise"),
      standardRent: boxText("standard_rent_paise"), rent: boxText("rent_receivable_paise"),
      unrealised: boxText("unrealised_rent_paise"),
      rule4: o.unrealised_rent_rule_4_met === true ? "yes" : o.unrealised_rent_rule_4_met === false ? "no" : "",
      vacant: o.vacant_part_of_year === true,
      municipalTax: boxText("municipal_tax_paid_paise"), interest: boxText("interest_paise"),
      preConstruction: boxText("pre_construction_interest_paise"),
      completionFy: str("completion_fy"), loanTakenOn: str("loan_taken_on"),
      completedOn: str("completed_on"), loanPurpose: str("loan_purpose"),
      lenderCertificate: o.lender_certificate === true ? "yes" : o.lender_certificate === false ? "no" : "",
      livedIn: o.lived_in_part_of_year === true, certificateOn: str("completion_certificate_on"),
      arrears: boxText("arrears_of_rent_paise"), recovered: boxText("unrealised_rent_recovered_paise"), repairs: boxText("letting_repairs_insurance_paise"),
      depreciation: boxText("letting_depreciation_paise"), otherExpenses: boxText("letting_other_expenses_paise"),
    } as Partial<Row>);
  });
}

/** The rows into the payload the server validates. Returns the first thing the
 *  CA typed that is not an amount rather than sending a guess. */
function payloadFrom(rows: Row[]): { payload?: Record<string, unknown>; error?: string } {
  const out: Record<string, unknown>[] = [];
  for (const r of rows) {
    const label = r.name || "A property";
    const amount = (text: string, what: string): number | string => {
      const v = paiseFromRupeeInput(text);
      return v === null ? `${label}: ${what} is not an amount.` : v;
    };
    const shown = new Set(boxesFor(r.use).map(([, field]) => field));
    const asked = (field: Money): string => (shown.has(field) ? r[field] : "");
    const fields: [string, string, string][] = [
      ["municipal_value_paise", asked("municipalValue"), "municipal value"],
      ["fair_rent_paise", asked("fairRent"), "fair rent"],
      ["rent_receivable_paise", asked("rent"), "rent receivable"],
      ["unrealised_rent_paise", asked("unrealised"), "unrealised rent"],
      ["municipal_tax_paid_paise", asked("municipalTax"), "municipal tax paid"],
      ["interest_paise", takesInterest(r.use) ? r.interest : "", "interest"],
      ["pre_construction_interest_paise", takesInstalments(r.use) ? r.preConstruction : "", "pre-construction interest"],
      ["arrears_of_rent_paise", r.arrears, "arrears of rent"],
      ["unrealised_rent_recovered_paise", r.recovered, "unrealised rent recovered"],
      ["letting_repairs_insurance_paise", asked("repairs"), "repairs and insurance"],
      ["letting_depreciation_paise", asked("depreciation"), "depreciation"],
      ["letting_other_expenses_paise", asked("otherExpenses"), "other expenses of the letting"],
    ];
    const one: Record<string, unknown> = {
      key: r.key, name: r.name.trim(), use: r.use,
      vacant_part_of_year: r.use === "let_out" && r.vacant,
      lived_in_part_of_year: r.use === "let_out" && r.livedIn,
      completion_certificate_on: r.use === "stock_in_trade" ? r.certificateOn || null : null,
      unrealised_rent_rule_4_met: r.rule4 === "" ? null : r.rule4 === "yes",
      completion_fy: r.completionFy.trim() || null,
      loan_taken_on: r.loanTakenOn || null,
      completed_on: r.completedOn || null,
      loan_purpose: r.loanPurpose || null,
      lender_certificate: r.lenderCertificate === "" ? null : r.lenderCertificate === "yes",
    };
    for (const [field, text, what] of fields) {
      const v = amount(text, what);
      if (typeof v === "string") return { error: v };
      one[field] = v;
    }
    if (asked("standardRent").trim() !== "") {
      const v = amount(asked("standardRent"), "standard rent");
      if (typeof v === "string") return { error: v };
      one.standard_rent_paise = v;
    }
    const share = bpsFromPercentInput(r.sharePct);
    if (share === null || share < 1 || share > 10000) {
      return { error: `${label}: the ownership share must be between 0.01% and 100%.` };
    }
    one.share_bps = share;
    out.push(one);
  }
  return { payload: { properties: out } };
}

/**
 * The house-property worksheet (TDS-INCOME-TAX-14).
 *
 * THIS SCREEN DECIDES NOTHING. It collects each property's figures, sends them,
 * and renders the server's working — the annual value, the municipal tax, the
 * 30%, the interest allowed and what was capped, and the head's income. The
 * rules (§23, §24, the self-occupied cap, the five pre-construction instalments,
 * a co-owner's share) are `domain/income_tax/house_property`'s, and so is the
 * refusal where a third house is marked self-occupied.
 *
 * PREPARE-ONLY. "Use this figure" puts the head's income in the computation's
 * own House Property box and nothing else; it is the CA's click, and the
 * computation still applies §71(3A) or §115BAC(2) to a loss.
 */
export function HousePropertyWorksheet({
  clientId, fy, useNewRegime, onUse, onUseOther,
}: {
  clientId: string;
  fy: string;
  useNewRegime: boolean;
  /** Called with the head's income in paise — negative for a loss. */
  onUse: (headIncomePaise: number) => void;
  /** Called with what a house let with furniture brings as income from other sources. Absent while the computation's Other Income box already holds a figure. */
  onUseOther?: (otherSourcesPaise: number) => void;
}) {
  const say = actWords(fy);
  const [rows, setRows] = useState<Row[]>([]);
  const [result, setResult] = useState<HousePropertyResult | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // Both dates are optional and read as "not given" when blank, and they decide whether the self-occupied cap is ₹2 lakh or ₹30,000:
  // text that is not a date is refused in the date's own sentence instead of working the property out on the lower cap (frontend_ux-19).
  const dates = useDateProblems();
  // Bumped each time the worksheet is read afresh (a client, a year or the regime changed), so the date boxes are drawn again: a row keeps
  // its key across a reload, and a box still holding text that is not a date would otherwise keep it, and its problem, over a blank date.
  const [loadSeq, setLoadSeq] = useState(0);

  const take = useCallback((r: WorksheetResponse<HousePropertyResult>) => {
    setLoadSeq(n => n + 1);
    setRows(rowsFrom(r.payload));
    setResult(objectOrNull<HousePropertyResult>(r.result));
    setSaved(Boolean(r.saved));
  }, []);

  // The worksheet is recomputed for the regime asked: nothing derived is stored,
  // so flipping the regime on the computation screen changes the answer here.
  useEffect(() => {
    if (!clientId || clientId === "_placeholder" || !fy) return;
    let cancelled = false;
    setErr(null);
    getWorksheet<HousePropertyResult>("house_property", clientId, fy, useNewRegime)
      .then(r => { if (!cancelled) take(r); })
      .catch(e => { if (!cancelled) setErr(e instanceof Error ? e.message : "Could not read the worksheet."); });
    return () => { cancelled = true; };
  }, [clientId, fy, useNewRegime, take]);

  async function workOut() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const built = payloadFrom(rows);
    if (built.error || !built.payload) { setErr(built.error ?? "Check the figures."); return; }
    setBusy(true); setErr(null);
    try {
      const r = await saveWorksheet<HousePropertyResult>(
        "house_property", clientId, fy, useNewRegime, built.payload);
      setResult(objectOrNull<HousePropertyResult>(r.result));
      setSaved(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save the worksheet.");
    } finally {
      setBusy(false);
    }
  }

  const set = (key: string, patch: Partial<Row>) =>
    setRows(rs => rs.map(r => (r.key === key ? { ...r, ...patch } : r)));
  const input = "w-full text-xs px-2 py-1.5 border border-ps-border rounded-lg";
  const lines = arrayOrEmpty<HousePropertyResult["properties"][number]>(result?.properties);

  return (
    <div className="space-y-3">
      <p className="text-2xs text-ps-label">
        {say("§22 to §27: annual value, municipal tax, the standard deduction under §24(a) and the interest under §24(b). Enter each property's figures for the year; the working is the server's.")}
      </p>

      {rows.map(r => {
        const own = r.use === "self_occupied";
        return (
          <div key={r.key} className="border border-ps-border rounded-lg p-3 space-y-2">
            <div className="flex flex-wrap items-end gap-2">
              <div className="flex-1 min-w-[10rem]">
                <label className="text-3xs text-ps-label block mb-1">Property</label>
                <input aria-label="Property" className={input} value={r.name} placeholder="e.g. Shop, Andheri"
                  onChange={e => set(r.key, { name: e.target.value })} />
              </div>
              <div>
                <label className="text-3xs text-ps-label block mb-1">Use</label>
                <select aria-label="Use" className={input} value={r.use} onChange={e => set(r.key, { use: e.target.value })}>
                  {USE_OPTIONS.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
                </select>
              </div>
              <div className="w-24">
                <label className="text-3xs text-ps-label block mb-1">Your share %</label>
                <input aria-label="Your share %" className={input} inputMode="decimal" value={r.sharePct}
                  onChange={e => set(r.key, { sharePct: e.target.value })} />
              </div>
              <button type="button" aria-label="Remove this property"
                onClick={() => setRows(rs => rs.filter(x => x.key !== r.key))}
                className="p-1.5 text-ps-hint hover:text-state-problem">
                <Trash2 size={14} />
              </button>
            </div>

            {boxesFor(r.use).length > 0 && (
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2 max-sm:grid-cols-1">
                {boxesFor(r.use).map(([label, field]) => (
                  <div key={field}>
                    <label className="text-3xs text-ps-label block mb-1">{label}</label>
                    <input aria-label={label} className={input} inputMode="decimal" value={r[field]}
                      onChange={e => set(r.key, { [field]: e.target.value } as Partial<Row>)} />
                  </div>
                ))}
                {r.use === "stock_in_trade" && (
                  <div>
                    <label className="text-3xs text-ps-label block mb-1">Completion certificate obtained on</label>
                    <DateInput key={`${loadSeq}:cert:${r.key}`} className={input} value={r.certificateOn} aria-label="Completion certificate obtained on"
                      onChange={v => set(r.key, { certificateOn: v })}
                      onStateChange={dates.watch(`cert-${r.key}`, "Completion certificate obtained on")} />
                  </div>
                )}
              </div>
            )}
            {r.use === "let_out" && (
              <div className="flex flex-wrap gap-4 items-center">
                <label className="flex items-center gap-1.5 text-2xs text-ps-body">
                  <input type="checkbox" checked={r.vacant}
                    onChange={e => set(r.key, { vacant: e.target.checked })} />
                  Vacant for part of the year
                </label>
                <label className="flex items-center gap-1.5 text-2xs text-ps-body">
                  <input type="checkbox" checked={r.livedIn}
                    onChange={e => set(r.key, { livedIn: e.target.checked })} />
                  The owner lived in it for part of the year
                </label>
                {r.unrealised.trim() !== "" && r.unrealised.trim() !== "0" && (
                  <label className="flex items-center gap-1.5 text-2xs text-ps-body">
                    Rule 4&apos;s conditions for the unrealised rent are met:
                    <select className="text-2xs border border-ps-border rounded px-1 py-0.5" value={r.rule4}
                      onChange={e => set(r.key, { rule4: e.target.value as Row["rule4"] })}>
                      <option value="">Not stated</option>
                      <option value="yes">Yes</option>
                      <option value="no">No</option>
                    </select>
                  </label>
                )}
              </div>
            )}

            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 max-sm:grid-cols-1">
              {takesInterest(r.use) && <div>
                <label className="text-3xs text-ps-label block mb-1">Interest — your own share (₹)</label>
                <input aria-label="Interest — your own share (₹)" className={input} inputMode="decimal" value={r.interest}
                  onChange={e => set(r.key, { interest: e.target.value })} />
              </div>}
              {takesInstalments(r.use) && <><div>
                <label className="text-3xs text-ps-label block mb-1">Interest before completion — total (₹)</label>
                <input aria-label="Interest before completion — total (₹)" className={input} inputMode="decimal" value={r.preConstruction}
                  onChange={e => set(r.key, { preConstruction: e.target.value })} />
              </div>
              <div>
                <label className="text-3xs text-ps-label block mb-1">Year of completion (e.g. 2023-24)</label>
                <input aria-label="Year of completion (e.g. 2023-24)" className={input} value={r.completionFy} placeholder="2023-24"
                  onChange={e => set(r.key, { completionFy: e.target.value })} />
              </div></>}
              {own && (
                <>
                  <div>
                    <label className="text-3xs text-ps-label block mb-1">The loan was taken</label>
                    <select aria-label="The loan was taken" className={input} value={r.loanPurpose}
                      onChange={e => set(r.key, { loanPurpose: e.target.value })}>
                      {PURPOSE_OPTIONS.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="text-3xs text-ps-label block mb-1">Loan taken on</label>
                    <DateInput key={`${loadSeq}:loan:${r.key}`} className={input} value={r.loanTakenOn} aria-label="Loan taken on"
                      onChange={v => set(r.key, { loanTakenOn: v })}
                      onStateChange={dates.watch(`loan-${r.key}`, "Loan taken on")} />
                  </div>
                  <div>
                    <label className="text-3xs text-ps-label block mb-1">House completed on</label>
                    <DateInput key={`${loadSeq}:done:${r.key}`} className={input} value={r.completedOn} aria-label="House completed on"
                      onChange={v => set(r.key, { completedOn: v })}
                      onStateChange={dates.watch(`done-${r.key}`, "House completed on")} />
                  </div>
                  <div>
                    <label className="text-3xs text-ps-label block mb-1">Lender&apos;s interest certificate held</label>
                    <select aria-label="Lender's interest certificate held" className={input} value={r.lenderCertificate}
                      onChange={e => set(r.key, { lenderCertificate: e.target.value as Row["lenderCertificate"] })}>
                      <option value="">Not stated</option>
                      <option value="yes">Yes</option>
                      <option value="no">No</option>
                    </select>
                  </div>
                </>
              )}
              {([["Arrears of rent received — your own (₹)", "arrears"], ["Unrealised rent recovered — your own (₹)", "recovered"]] as [string, "arrears" | "recovered"][]).map(([label, field]) => (
                <div key={field}>
                  <label className="text-3xs text-ps-label block mb-1">{label}</label>
                  <input aria-label={label} className={input} inputMode="decimal" value={r[field]}
                    onChange={e => set(r.key, { [field]: e.target.value } as Partial<Row>)} />
                </div>
              ))}
            </div>
          </div>
        );
      })}

      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => setRows(rs => [...rs, newRow()])}
          className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg inline-flex items-center gap-1">
          <Plus size={12} /> Add a property
        </button>
        <Button variant="plain" size="none" type="button" onClick={workOut} disabled={busy}
          className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg disabled:opacity-40 inline-flex items-center gap-1">
          {busy && <Loader2 size={12} className="animate-spin" />}
          Save and work out
        </Button>
        {saved && <span className="text-3xs text-ps-hint self-center">Saved for FY {fy}</span>}
      </div>

      {err && <p className="text-xs text-state-problem">{err}</p>}

      {result && lines.length > 0 && (
        <div className="space-y-2">
          {lines.map(l => (
            <div key={l.key} className="bg-ps-bg rounded-lg p-3 text-xs space-y-1">
              <div className="flex justify-between gap-2">
                <strong>{l.name}</strong>
                <span className={l.income_paise < 0 ? "text-state-attention" : ""}>
                  {l.use === "let_with_furniture" && !l.income_paise ? `${formatPaise(l.other_sources_income_paise ?? 0)} as other income` : formatPaise(l.income_paise)}
                </span>
              </div>
              {VALUED.includes(l.use) && <p className="text-3xs text-ps-label">
                Annual value {formatPaise(l.gross_annual_value_paise)} · municipal tax {formatPaise(l.municipal_tax_paise)}
                {" "}· net {formatPaise(l.net_annual_value_paise)}{say(" · §24(a) ")}{formatPaise(l.standard_deduction_paise)}
                {" "}· interest allowed {formatPaise(l.interest_allowed_paise)}
                {l.interest_disallowed_paise > 0 && ` (${formatPaise(l.interest_disallowed_paise)} above the cap)`}
              </p>}
              {arrayOrEmpty<string>(l.workings).map((w, i) => <p key={i} className="text-3xs text-ps-hint">{w}</p>)}
            </div>
          ))}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ps-border pt-2">
            <p className="text-xs font-semibold">
              Income from house property: {formatPaise(result.head_income_paise)}
              {result.is_loss && " (a loss)"}
            </p>
            <button type="button" onClick={() => onUse(result.head_income_paise)}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">
              Use this figure in the computation
            </button>
          </div>
          {(result.other_sources_income_paise ?? 0) !== 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-semibold">Income from other sources, from a house let with furniture: {formatPaise(result.other_sources_income_paise ?? 0)}</p>
              {onUseOther ? (
                <button type="button" onClick={() => onUseOther(result.other_sources_income_paise ?? 0)}
                  className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">
                  Put it in Other Income
                </button>
              ) : <p className="text-3xs text-ps-label">Other Income in the computation already holds a figure. Add this one to it.</p>}
            </div>
          )}
        </div>
      )}

      {arrayOrEmpty<string>(result?.gaps).length > 0 && (
        <Callout tone="withheld" title="What could not be established">
          {arrayOrEmpty<string>(result?.gaps).map((g, i) => <p key={i}>{g}</p>)}
        </Callout>
      )}
      {arrayOrEmpty<string>(result?.caveats).length > 0 && (
        <Callout tone="note">
          {arrayOrEmpty<string>(result?.caveats).map((c, i) => <p key={i}>{c}</p>)}
        </Callout>
      )}
    </div>
  );
}

export default HousePropertyWorksheet;
