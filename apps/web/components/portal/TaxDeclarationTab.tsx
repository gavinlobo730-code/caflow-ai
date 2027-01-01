"use client";

/**
 * The employee's own §192 declaration — Form 12BB (Rule 26C).
 *
 * WHAT THIS FORM IS
 *   Rule 26C requires "the assessee" to furnish particulars of the claims they
 *   make against salary, in Form 12BB, to "the person responsible for paying".
 *   The employee makes the claim; the employer checks the proofs and withholds
 *   accordingly. So this is the employee's statement, filed by the employee.
 *
 * WHAT IT DOES NOT DO
 *   It computes no tax and applies no statutory rule. Which reliefs a regime
 *   allows, the Chapter VI-A caps, the §10(13A) formula, the Rule 26C PAN
 *   thresholds — all of that lives in apps/api
 *   (domain/payroll/declarations.py) and is reported back to the CA on the
 *   verification screen. Duplicating any of it here would drift, and the drift
 *   would be invisible because both numbers look reasonable.
 *
 *   The one thing this form asserts is the SHAPE of Form 12BB: rent asks for a
 *   landlord, a home loan asks for a lender. Those are boxes on the prescribed
 *   form, not computations.
 *
 * READS AND WRITES
 *   Both go to the server (`/api/portal/employee/tax-declaration`, POST-A-010), which resolves the employee from the
 *   session: nothing in a request names a person, a client or a firm. The server refuses what payroll cannot give effect
 *   to (a landlord's PAN above the Rule 26C threshold, a lender's PAN, a section it does not compute) in the employee's
 *   own words, shown here as the server wrote them; an employee may declare an amount but never verify it, and cannot
 *   touch a declaration once the CA has been through the proofs.
 *
 * All monetary values are integer paise in the database.
 */

import { AskYesNo } from "@/components/ui/ask-yes-no";
import { cityNotSaid } from "@/components/tax/WhoIsAssessed";
import { halfSalaryCities } from "@/lib/incomeTax/actWords";
import { Button } from "@/components/ui/button";
import { useState, useEffect, useCallback } from "react";
import { Loader2, Lock, Save } from "lucide-react";
import { api } from "@/lib/api";
import type { EmployeeDeclarationHead, EmployeeTaxDeclaration } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { istToday } from "@/lib/dateMath";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";


/** The declaration as the form holds it: the server's row without its id (the server owns the employee, client and firm). */
type Declaration = Omit<EmployeeDeclarationHead, "id">;

/** The Chapter VI-A heads payroll can give effect to. Anything else is claimed
 *  in the return instead — the backend refuses a section it does not compute,
 *  rather than granting a deduction under one nobody checked. */
const SECTIONS: ReadonlyArray<{ code: string; label: string; hint: string }> = [
  { code: "80C", label: "§80C", hint: "PPF, ELSS, LIC, home-loan principal, tuition fees, 5-year FD" },
  { code: "80CCD(1B)", label: "§80CCD(1B)", hint: "Additional NPS, over and above §80C" },
  { code: "80CCD(2)", label: "§80CCD(2)", hint: "Your employer's NPS contribution. Your employer records it in payroll, so a figure here changes nothing" },
  { code: "80D-self", label: "§80D — self and family", hint: "Health insurance premium" },
  { code: "80D-parents", label: "§80D — parents", hint: "Health insurance premium for parents" },
  { code: "80TTA", label: "§80TTA", hint: "Interest on a savings account (report the interest below too)" },
];

function currentFy(): string {
  const now = istToday();
  const start = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
}

function paiseToRupees(paise: number): string {
  return paise ? rupeeInputFromPaise(paise) : "";
}

/** Rupees typed into a box → integer paise, or null when the text is not an
 *  amount.
 *
 *  This was a hand-rolled digit/fraction split that stripped every character
 *  but digits and dots and then took whatever was left: "12abc" was ₹12,
 *  "1.2.3" was ₹1.02, and the display side floored the paise away, so a box
 *  showing ₹1,200 could hold ₹1,200.50. It now delegates to the one parser,
 *  which refuses instead of guessing, and the four declaration amounts are
 *  held as TEXT until save — the same shape the Chapter VI-A items already
 *  used — so a decimal survives being typed. */
function rupeesToPaise(text: string): number | null {
  return paiseFromRupeeInput((text ?? "").replace(/[\s₹]/g, ""));
}

/** The four §192 declaration amounts that live on the declaration row itself.
 *  Held as typed text alongside `items`, and parsed once at save. */
const MONEY_FIELDS = [
  "rent_paid_declared_paise",
  "lta_declared_paise",
  "home_loan_interest_declared_paise",
  "other_income_declared_paise",
  "house_property_loss_declared_paise",
  "other_tds_declared_paise",
  "other_tcs_declared_paise",
] as const;
type MoneyField = (typeof MONEY_FIELDS)[number];

export function TaxDeclarationTab({ onToast }: {
  onToast: (message: string) => void;
}) {
  const fy = currentFy();
  // The statement's name for this year, as the server names it (Form 12BB to 2025-26, Form 124 from 2026-27). Until it
  // has said, the screen says "the statement" rather than a form number of its own.
  const [formName, setFormName] = useState<string | null>(null);
  const form = formName ?? "the statement";
  // The form other income and tax already taken are reported in. A server that does not name it does not keep the two tax amounts either.
  const [otherForm, setOtherForm] = useState<string | null>(null);
  const [decl, setDecl] = useState<Declaration | null>(null);
  const [items, setItems] = useState<Record<string, string>>({});
  const [money, setMoney] = useState<Record<string, string>>({});
  const [moneyError, setMoneyError] = useState<string | null>(null);
  // The server's own sentence when it refused the declaration (a missing landlord PAN, a locked declaration).
  const [saveError, setSaveError] = useState<string | null>(null);
  // Whether the rented house is in one of the cities where half of the salary counts. Null until the employee says.
  const [rentCity, setRentCity] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      // A failed read is a failed load: showing the boxes empty would invite a save that replaces lines the person never saw.
      const res = await api.portalSelf.employeeTaxDeclaration(fy);
      const body = res?.success ? objectWithLists<EmployeeTaxDeclaration>(res.data, "items") : null;
      if (!body) throw new Error(res?.error ?? "The declaration came back in a shape this screen cannot read.");
      setFormName(typeof body.form_name === "string" && body.form_name ? body.form_name : null);
      setOtherForm(typeof body.other_form_name === "string" && body.other_form_name ? body.other_form_name : null);

      if (body.declaration) {
        const existing: Declaration = body.declaration;
        setDecl(existing);
        // A statement filed with no rent said nothing of where a house is.
        setRentCity((existing.rent_paid_declared_paise ?? 0) > 0 ? existing.rent_is_metro : null);
        const seedMoney: Record<string, string> = {};
        for (const f of MONEY_FIELDS) seedMoney[f] = paiseToRupees(existing[f] ?? 0);
        setMoney(seedMoney);
        const seed: Record<string, string> = {};
        for (const r of body.items) seed[r.section] = paiseToRupees(r.amount_declared_paise);
        setItems(seed);
      } else {
        setMoney({});
        setRentCity(null);
        setDecl({
          fy,
          // §115BAC(1A) is the default regime, so an employee who has not
          // chosen sees the position they are already being withheld on.
          regime: "new",
          status: "draft",
          rent_paid_declared_paise: 0,
          landlord_name: "", landlord_address: "", landlord_pan: "",
          rent_is_metro: false,
          lta_declared_paise: 0,
          home_loan_interest_declared_paise: 0,
          lender_name: "", lender_pan: "",
          other_income_declared_paise: 0,
          house_property_loss_declared_paise: 0,
          other_tds_declared_paise: 0,
          other_tcs_declared_paise: 0,
          proofs_verified: false,
        });
        setItems({});
      }
    } catch (e) {
      console.error("load declaration:", e);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [fy]);

  useEffect(() => { void load(); }, [load]);

  const set = <K extends keyof Declaration>(key: K, value: Declaration[K]) =>
    setDecl((d) => (d ? { ...d, [key]: value } : d));

  const save = async () => {
    if (!decl) return;
    // Every amount is parsed BEFORE anything is written. A declaration that
    // reaches the database with one box read as zero is the employer
    // withholding tax on income the employee did say they would invest.
    const parsedMoney: Partial<Record<MoneyField, number>> = {};
    for (const f of MONEY_FIELDS) {
      const p = rupeesToPaise(money[f] ?? "");
      if (p === null || p < 0) {
        setMoneyError("One of the amounts isn't a rupee figure — enter it like 125000 or 125000.50.");
        return;
      }
      parsedMoney[f] = p;
    }
    const parsedItems: { section: string; paise: number }[] = [];
    for (const sec of SECTIONS) {
      const p = rupeesToPaise(items[sec.code] ?? "");
      if (p === null || p < 0) {
        setMoneyError(`${sec.label} isn't a rupee figure — enter it like 150000 or 150000.50.`);
        return;
      }
      parsedItems.push({ section: sec.code, paise: p });
    }
    if ((parsedMoney.rent_paid_declared_paise ?? 0) > 0 && rentCity === null) { setMoneyError(cityNotSaid(fy)); return; }
    setMoneyError(null);
    setSaveError(null);
    setSaving(true);
    try {
      // The whole year's statement, sent once: the server validates it, replaces the earlier lines wholesale (a declaration
      // states the whole year's intent, and merging would leave a withdrawn investment in place) and puts back what it
      // replaced if a step fails. Nothing here names the employee, and nothing here can carry a verified amount.
      await api.portalSelf.fileEmployeeTaxDeclaration({
        fy,
        regime: decl.regime,
        rent_paid_declared_paise: parsedMoney.rent_paid_declared_paise ?? 0,
        landlord_name: decl.landlord_name,
        landlord_address: decl.landlord_address,
        landlord_pan: decl.landlord_pan,
        rent_is_metro: rentCity === true,
        lta_declared_paise: parsedMoney.lta_declared_paise ?? 0,
        home_loan_interest_declared_paise: parsedMoney.home_loan_interest_declared_paise ?? 0,
        lender_name: decl.lender_name,
        lender_pan: decl.lender_pan,
        other_income_declared_paise: parsedMoney.other_income_declared_paise ?? 0,
        house_property_loss_declared_paise: parsedMoney.house_property_loss_declared_paise ?? 0,
        other_tds_declared_paise: parsedMoney.other_tds_declared_paise ?? 0,
        other_tcs_declared_paise: parsedMoney.other_tcs_declared_paise ?? 0,
        items: parsedItems.filter((l) => l.paise > 0).map((l) => ({ section: l.section, amount_declared_paise: l.paise })),
      });
      onToast("Declaration submitted. Your firm will verify the proofs.");
      await load();
    } catch (e) {
      console.error("save declaration:", e);
      setSaveError(e instanceof Error && e.message ? e.message : "Could not save your declaration. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <LoadingRegion label="Loading your declaration" noticeClassName="justify-center text-center"><SkeletonText lines={3} /></LoadingRegion>
    );
  }
  if (loadFailed || !decl) {
    return (
      <div className="bg-white rounded-xl border border-ps-border px-5 py-8 text-center text-sm text-state-problem shadow-sm">
        Could not load your declaration.
        <button onClick={() => void load()} className="underline ml-1">Try again</button>.
      </div>
    );
  }

  const locked = decl.proofs_verified;

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-4 border-b border-ps-border">
          <h2 className="text-sm font-semibold text-ps-ink">
            Tax declaration — {fy}
          </h2>
          <p className="text-xs text-ps-hint mt-0.5">
            {formName ?? "Your statement of claims"}. What you tell your employer here decides how much tax is
            deducted from your salary each month.
          </p>
        </div>

        {locked && (
          <div className="mx-5 mt-4 flex gap-2.5 text-xs bg-state-ready-surface border border-state-ready-border rounded-lg p-3">
            <Lock className="w-3.5 h-3.5 text-state-ready shrink-0 mt-0.5" />
            <p className="text-state-ready">
              Your proofs have been verified, so this is now read-only. Ask your
              payroll contact if something needs to change.
            </p>
          </div>
        )}

        <div className="px-5 py-4 space-y-5">
          {/* Regime */}
          <fieldset disabled={locked}>
            <legend className="text-xs font-medium text-ps-body mb-2">
              Which tax regime should your employer use?
            </legend>
            <div className="space-y-2">
              {([
                { v: "new" as const, t: "New regime (default)",
                  d: "Lower slab rates. No HRA, no leave-travel exemption, and no §80C, §80D or §24(b) relief." },
                { v: "old" as const, t: "Old regime",
                  d: "Higher slab rates, but your investments, rent and home-loan interest reduce your tax." },
              ]).map((o) => (
                <label key={o.v}
                  className={`flex gap-2.5 items-start border rounded-lg p-3 cursor-pointer ${
                    decl.regime === o.v ? "border-brand bg-brand-surface" : "border-ps-border"}`}>
                  <input type="radio" name="regime" className="mt-1"
                    checked={decl.regime === o.v}
                    onChange={() => set("regime", o.v)} />
                  <span>
                    <span className="text-sm text-ps-ink">{o.t}</span>
                    <span className="block text-xs text-ps-label mt-0.5">{o.d}</span>
                  </span>
                </label>
              ))}
            </div>
            {decl.regime === "old" && (
              <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg p-3 mt-2">
                Telling your employer you want the old regime changes how tax is
                deducted from your salary. It is not the same as choosing the old
                regime in your tax return — if you have business or professional
                income you must also file Form 10-IEA by the due date, or your
                return is assessed on the new regime whatever this says.
              </p>
            )}
          </fieldset>

          {/* House rent — §10(13A) */}
          <Section title="House rent" note={`${form[0].toUpperCase()}${form.slice(1)} asks for your landlord's details alongside the rent.`}>
            <Money label="Rent paid in the year" disabled={locked}
              value={money.rent_paid_declared_paise ?? ""}
              onChange={(v) => setMoney((m) => ({ ...m, rent_paid_declared_paise: v }))} />
            <Text label="Landlord's name" disabled={locked} maxLength={200}
              value={decl.landlord_name}
              onChange={(v) => set("landlord_name", v)} />
            <Text label="Landlord's address" disabled={locked} maxLength={500}
              value={decl.landlord_address}
              onChange={(v) => set("landlord_address", v)} />
            <Text label="Landlord's PAN" disabled={locked} maxLength={10}
              hint={`${form[0].toUpperCase()}${form.slice(1)} requires this once the year's rent passes ₹1,00,000.`}
              value={decl.landlord_pan}
              onChange={(v) => set("landlord_pan", v.toUpperCase())} />
            <AskYesNo label={`Is the rented house in ${halfSalaryCities(fy, "or")}?`} value={rentCity} onChange={setRentCity} disabled={locked}
              hint="More of the allowance can be free of tax there." />
          </Section>

          {/* LTA — §10(5) */}
          <Section title="Leave travel">
            <Money label="Leave travel claimed" disabled={locked}
              value={money.lta_declared_paise ?? ""}
              onChange={(v) => setMoney((m) => ({ ...m, lta_declared_paise: v }))} />
          </Section>

          {/* §24(b) */}
          <Section title="Home loan interest"
                   note={`${form[0].toUpperCase()}${form.slice(1)} asks for the lender's details alongside the interest.`}>
            <Money label="Interest paid in the year" disabled={locked}
              value={money.home_loan_interest_declared_paise ?? ""}
              onChange={(v) => setMoney((m) => ({ ...m, home_loan_interest_declared_paise: v }))} />
            <Text label="Lender's name" disabled={locked} maxLength={200}
              value={decl.lender_name} onChange={(v) => set("lender_name", v)} />
            <Text label="Lender's PAN" disabled={locked} maxLength={10}
              value={decl.lender_pan} onChange={(v) => set("lender_pan", v.toUpperCase())} />
          </Section>

          {/* Chapter VI-A */}
          <Section title="Investments and deductions">
            {SECTIONS.map((s) => (
              <Money key={s.code} label={s.label} hint={s.hint} disabled={locked}
                value={items[s.code] ?? ""}
                onChange={(v) => setItems((prev) => ({ ...prev, [s.code]: v }))} />
            ))}
          </Section>

          {/* §192(2B) */}
          <Section title="Other income"
                   note="Telling your employer about other income means tax on it is deducted from your salary, instead of you paying it later.">
            <Money label="Other income (interest, and so on)" disabled={locked}
              value={money.other_income_declared_paise ?? ""}
              onChange={(v) => setMoney((m) => ({ ...m, other_income_declared_paise: v }))} />
            <Money label="Loss from house property" disabled={locked}
              hint="Enter this as a positive number."
              value={money.house_property_loss_declared_paise ?? ""}
              onChange={(v) => setMoney((m) => ({ ...m, house_property_loss_declared_paise: v }))} />
          </Section>

          {/* §192(2B) from 1 October 2024; s.392(4) of the 2025 Act */}
          {otherForm && (
            <Section title="Tax already taken from you elsewhere"
                     note={`Your employer takes this off the tax on your salary (${otherForm}). Leave out tax deducted by another employer: give that to your payroll contact.`}>
              <Money label="Tax deducted by others (TDS)" disabled={locked}
                hint="For example, by your bank on interest. Enter that interest under Other income too."
                value={money.other_tds_declared_paise ?? ""}
                onChange={(v) => setMoney((m) => ({ ...m, other_tds_declared_paise: v }))} />
              <Money label="Tax collected from you (TCS)" disabled={locked}
                hint="For example, on buying a car or sending money abroad."
                value={money.other_tcs_declared_paise ?? ""}
                onChange={(v) => setMoney((m) => ({ ...m, other_tcs_declared_paise: v }))} />
            </Section>
          )}

          {moneyError && <Callout tone="problem">{moneyError}</Callout>}
          {saveError && <Callout tone="problem">{saveError}</Callout>}

          {!locked && (
            <div className="flex justify-end pt-1">
              <Button variant="plain" size="none" spinner={false} onClick={() => save()} disabled={saving}
                className="inline-flex items-center gap-2 bg-brand-dark text-white text-sm px-4 py-2 rounded-lg disabled:opacity-60">
                {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                Submit declaration
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Small field primitives ─────────────────────────────────────────────────

function Section({ title, note, children }: {
  title: string; note?: string; children: React.ReactNode;
}) {
  return (
    <div className="border-t border-ps-border pt-4 space-y-3">
      <div>
        <h3 className="text-sm font-medium text-ps-ink">{title}</h3>
        {note && <p className="text-xs text-ps-hint mt-0.5">{note}</p>}
      </div>
      {children}
    </div>
  );
}

function Money({ label, hint, value, onChange, disabled }: {
  label: string; hint?: string; value: string;
  onChange: (v: string) => void; disabled?: boolean;
}) {
  return (
    <label className="block">
      <span className="text-sm text-ps-body">{label}</span>
      {hint && <span className="block text-xs text-ps-hint">{hint}</span>}
      <div className="mt-1 flex items-center border border-ps-border rounded-lg overflow-hidden
                      focus-within:border-brand">
        <span className="px-2.5 text-sm text-ps-hint bg-ps-bg py-2">₹</span>
        <input inputMode="decimal" value={value} disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          className="flex-1 px-3 py-2 text-sm text-right tabular-nums outline-hidden disabled:bg-ps-bg" />
      </div>
    </label>
  );
}

function Text({ label, hint, value, onChange, disabled, maxLength }: {
  label: string; hint?: string; value: string;
  onChange: (v: string) => void; disabled?: boolean;
  /** The longest the server accepts for the box, so the box stops there instead of the filing being refused. */
  maxLength?: number;
}) {
  return (
    <label className="block">
      <span className="text-sm text-ps-body">{label}</span>
      {hint && <span className="block text-xs text-ps-hint">{hint}</span>}
      <Input value={value} disabled={disabled} maxLength={maxLength}
        onChange={(e) => onChange(e.target.value)}
        className="mt-1" />
    </label>
  );
}
