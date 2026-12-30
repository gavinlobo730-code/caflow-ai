"use client";

/**
 * The minimum tax a company or firm owes, the credit it creates, and the credit it brings forward (POST-A-637). Every
 * figure and every sentence here is the server's; this draws them and the boxes a CA types the brought-forward credit
 * into, and works nothing out.
 */
import { formatWhole } from "@/lib/money/format";
import { returnYearEnding } from "@/lib/income-tax/assessmentYear";
import { paiseFromRupeeInput, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { PRODUCT_NAME } from "../../lib/brand.ts";
import { Input } from "@/components/ui/field";
import type { Body } from "@/lib/api/contract";

/** §115JB / §115JC as the server answers it, with the §115JAA credit brought forward and set off by s. 206(3). */
export interface MinimumTaxAnswerData {
  section: string;
  applies: boolean;
  minimum_tax_paise: number;
  applied: boolean;
  credit_paise: number;
  credit_expires_after_ay: number | null;
  reasons: string[];
  brought_forward_credit?: {
    set_off_paise: number; carried_forward_paise: number; lapsed_paise: number; limb: string; reasons: string[];
  };
}

/** One year's §115JAA credit as typed: its amount and the last tax year the CA's working gives it. */
export interface MatCreditRow { amount: string; lastYear: string }

/** A typed credit that cannot be read is refused and named before anything is sent, never sent as nothing. */
export function matCreditProblem(rows: MatCreditRow[]): string | null {
  return unreadableBoxesSentence(rows.map((c, i): TypedBox => [`§115JAA credit, row ${i + 1}`, c.amount]));
}

/** What the computation is sent: each typed credit, read by the one reader, with its last tax year as typed. */
/** Asked for after `matCreditProblem` has said nothing: an amount that cannot be read was refused there, so each one here is a number. */
export function matCreditPayload(rows: MatCreditRow[]): NonNullable<Body<"POST /api/income-tax/compute">["mat_credit_brought_forward"]> {
  return rows.filter((c) => c.amount.trim() !== "")
    .map((c) => ({ amount_paise: paiseFromRupeeInput(c.amount) as number, last_tax_year: c.lastYear.trim() }));
}

export function MatCreditRows({ rows, onChange }: { rows: MatCreditRow[]; onChange: (rows: MatCreditRow[]) => void }) {
  const set = (i: number, patch: Partial<MatCreditRow>) => onChange(rows.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  return (
    <div className="col-span-2 max-sm:col-span-1" data-mat-credit="">
      <p className="text-3xs text-ps-label mb-1">
        Credit brought forward under §115JAA, as on 31 March 2026 (set off from tax year 2026-27 under s. 206(3) of the
        Income-tax Act 2025)
      </p>
      {rows.map((c, i) => (
        <div key={i} className="mb-1 grid grid-cols-[1fr_1fr_auto] gap-2 max-sm:grid-cols-1">
          <Input aria-label={`§115JAA credit, row ${i + 1} (₹)`} type="text" inputMode="decimal" value={c.amount}
            onChange={(e) => set(i, { amount: e.target.value })} size="sm" placeholder="Amount (₹)" />
          <Input aria-label={`Last tax year it may be set off in, row ${i + 1}`} type="text" value={c.lastYear}
            onChange={(e) => set(i, { lastYear: e.target.value })} size="sm" placeholder="Last tax year, e.g. 2035-36" />
          <button type="button" onClick={() => onChange(rows.filter((_, j) => j !== i))}
            className="text-2xs text-ps-label hover:text-ps-ink">Remove</button>
        </div>
      ))}
      <button type="button" onClick={() => onChange([...rows, { amount: "", lastYear: "" }])}
        className="text-2xs text-link">+ Add a year&apos;s credit</button>
      <p className="text-3xs text-ps-hint mt-0.5">
        The last tax year comes from your §115JAA working: {PRODUCT_NAME} does not turn an assessment year into a tax year.
        Credits are used in the order listed.
      </p>
    </div>
  );
}

export function MinimumTaxAnswer({ minimum }: { minimum: MinimumTaxAnswerData | undefined }) {
  if (!minimum) return null;
  const bf = minimum.brought_forward_credit;
  return (
    <>
      {/* §115JB / §115JC. The CREDIT is the reason this is on the screen at all: §115JAA and §115JD carry the excess
          forward, and a floor charged without the credit recorded turns a timing difference into a permanent cost. */}
      {minimum.applied && (
        <div className="mt-2 rounded-lg border border-state-attention-border bg-state-attention-surface p-2.5 space-y-1">
          <p className="text-2xs font-medium text-state-attention">
            §{minimum.section} minimum tax applies — {formatWhole(minimum.minimum_tax_paise)} is payable instead of the
            ordinary computation.
          </p>
          <p className="text-2xs text-state-attention">
            Credit carried forward: <strong>{formatWhole(minimum.credit_paise)}</strong>
            {minimum.credit_expires_after_ay ? ` — available until ${returnYearEnding(minimum.credit_expires_after_ay)}` : ""}.
          </p>
          {minimum.reasons?.map((r, i) => <p key={i} className="text-3xs text-state-attention">{r}</p>)}
        </div>
      )}
      {bf?.reasons?.length ? (
        <div className="mt-2 rounded-lg border border-ps-border bg-white p-2.5 space-y-1 shadow-sm" data-mat-credit-set-off="">
          <p className="text-2xs font-medium text-ps-ink">
            §115JAA credit set off: {formatWhole(bf.set_off_paise)}
            {bf.limb ? ` (${bf.limb} of the Income-tax Act 2025)` : ""}; carried forward {formatWhole(bf.carried_forward_paise)}
            {bf.lapsed_paise > 0 ? `; lapsed ${formatWhole(bf.lapsed_paise)}` : ""}.
          </p>
          {bf.reasons.map((r, i) => <p key={i} className="text-3xs text-ps-label">{r}</p>)}
        </div>
      ) : null}
    </>
  );
}
