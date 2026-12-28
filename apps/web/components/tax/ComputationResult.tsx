/**
 * What the Tax Computation screen shows once a computation has run (POST-A-133): the figures, whose rates they are at, and the engine's own working. Every
 * figure and every sentence here is the server's.
 */
import Link from "next/link";
import { ChapterViaLines, RoundedNote } from "@/components/tax/ChapterViaLines";
import { LossSetOffWorking } from "@/components/tax/LossSetOffWorking";
import { MinimumTaxAnswer } from "@/components/tax/MinimumTaxAnswer";
import type { LossTypeRule } from "@/components/tax/RecordLossForm";
import { PAYABLE_LABEL, REFUND_LABEL, paise, type ComputeResult } from "@/components/tax/computationShared";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty } from "@/lib/api/shape";
import { PRODUCT_NAME } from "@/lib/brand";
import { actWords } from "@/lib/incomeTax/actWords";

export function ComputationResult({ result, fy, clientId, lossTypes }: {
  result: ComputeResult;
  /** The year chosen on the screen, which the rates may not be those of. */
  fy: string;
  clientId: string | null;
  lossTypes: LossTypeRule[];
}) {
  const say = actWords(fy);
  const abroad = (result.payable?.relief_90_90a_paise ?? 0) + (result.payable?.relief_91_paise ?? 0);
  return (
    <>
      {result.fy && result.fy !== fy && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 mb-3">
          <p className="text-2xs text-state-attention">
            Computed at <strong>FY {result.fy}</strong> rates, not
            FY {fy} — this build has no rate table for the year you
            selected. Treat the figures as indicative only.
          </p>
        </div>
      )}
      {result.rates_verified === false && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 mb-3">
          <p className="text-2xs text-state-attention">
            FY {result.fy} rates are <strong>provisional</strong> —
            carried forward pending the Finance Act.
          </p>
        </div>
      )}
      <div className="bg-ps-bg rounded-xl p-4 space-y-2">
        <p className="text-xs font-semibold text-ps-body">Result</p>
        <div className="grid grid-cols-2 gap-3 text-xs">
          <div>
            <p className="text-ps-hint">Taxable Income</p>
            <p className="font-medium">{paise(result.income?.taxable_income_paise ?? 0)}<RoundedNote text={result.income?.rounding_note} /></p>
          </div>
          <div>
            <p className="text-ps-hint">Tax Liability</p>
            <p className="font-medium">{paise(result.tax?.total_tax_paise ?? 0)}</p>
            {(result.tax?.surcharge_paise ?? 0) > 0 && (
              <p className="text-3xs text-ps-hint">Includes {paise(result.tax.surcharge_paise ?? 0)} of surcharge.</p>
            )}
          </div>
          {/* §87A reaches "an individual, being a resident". Showing a
              "Rebate 87A" line reading ₹0 to a company implies a relief
              it was never eligible for; the rate it WAS charged at is
              the useful figure in its place. */}
          {result.assessee && result.assessee.rebate_87a_applies === false
            && result.assessee.rate_percent === 0 ? (
            // A HUF, or an AOP or BOI on the slabs: no flat rate to show
            // and no rebate to show either — §87A never reached them.
            // The server says so (`rebate_87a_applies`); a "Rebate 87A
            // ₹0" line here would imply a relief that was claimed and
            // refused.
            <div>
              <p className="text-ps-hint">{say("Rebate §87A")}</p>
              <p className="font-medium">Not available</p>
            </div>
          ) : result.assessee && result.assessee.kind !== "individual" ? (
            <div>
              <p className="text-ps-hint">Rate charged</p>
              <p className="font-medium">
                {result.assessee.rate_percent}%
                {result.assessee.turnover_reference_fy
                  ? ` · turnover test on FY ${result.assessee.turnover_reference_fy}`
                  : ""}
              </p>
            </div>
          ) : (
            <div>
              <p className="text-ps-hint">{say("Rebate §87A")}</p>
              <p className="font-medium">{paise(result.tax?.rebate_87a_paise ?? 0)}</p>
            </div>
          )}
          <div>
            <p className="text-ps-hint">{result.payable?.is_refund ? REFUND_LABEL : PAYABLE_LABEL}</p>
            <p className={`font-medium ${result.payable?.is_refund ? "text-state-ready" : "text-state-problem"}`}>
              {paise(Math.abs(result.payable?.net_payable_paise ?? 0))}<RoundedNote text={result.payable?.rounding_note} />
            </p>
          </div>
        </div>
        {/* The figure above is tax less TDS and advance tax, nothing
            more. Where the rest is worked is stated, and linked with
            the client: the Advance Tax screen opens in this client's Tax
            (tax?tool=advance-tax), drawn for this client (as the tax hub's
            own tool links do). The fee is said to be absent because
            nothing in the product computes a §234F fee. */}
        <p className="text-3xs text-ps-hint">
          {(result.payable?.startup_esop_tax_deferred_paise ?? 0) > 0 && `${paise(result.payable.startup_esop_tax_deferred_paise ?? 0)} of tax on a start-up's shares is put off and not in it. `}
          {(result.payable?.startup_esop_tax_due_now_paise ?? 0) > 0 && `${paise(result.payable.startup_esop_tax_due_now_paise ?? 0)} put off in an earlier year is in it. `}
          {abroad > 0 && `${paise(abroad)} of credit for tax paid abroad is taken off the tax. `}
          {say("This is the tax less TDS, advance tax paid and any credit for tax paid abroad. It carries no §234A, §234B and §234C interest and no §234F fee: the interest and the §140A self-assessment challan are worked on the")}{" "}
          <Link
            href={`/clients/${clientId}/tax?tool=advance-tax`}
            className="text-brand underline"
          >
            Advance Tax screen
          </Link>
          {say("; a §234F fee is not computed by ")}{PRODUCT_NAME}.
        </p>
        {(result.trust?.tax_at_30_paise ?? 0) > 0 && (
          <p className="text-3xs text-ps-label">
            {paise(result.trust?.tax_at_30_paise ?? 0)} of the tax is the 30% on the trust&apos;s specified income and anonymous donations.
          </p>
        )}
        {(result.deductions?.s80p_paise ?? 0) > 0 && (
          <p className="text-3xs text-ps-label">{paise(result.deductions?.s80p_paise ?? 0)} {say("was deducted under §80P.")}</p>
        )}
        <MinimumTaxAnswer minimum={result.minimum_tax} />
        {result.assessee?.workings?.length ? (
          <div className="mt-2 space-y-0.5">
            {result.assessee.workings.map((w: string, i: number) => (
              <p key={i} className="text-3xs text-ps-label">{w}</p>
            ))}
          </div>
        ) : null}
        {/* What §167B's basis leaves out, named: an AOP or BOI answer
            that does not say so reads as complete. */}
        {arrayOrEmpty<string>(result.assessee?.caveats).length > 0 && (
          <Callout tone="note">
            {arrayOrEmpty<string>(result.assessee?.caveats).map((c, i) => (
              <p key={i}>{c}</p>
            ))}
          </Callout>
        )}
        {/* IT-08's own working, which used to stop inside the engine.
            Only the rows that carry a figure are listed: three zero
            rows on a return with no capital gains is noise, and the
            absorption line below states the total whether or not a
            row shows it. */}
        {result.capital_gains?.lines?.some(
          l => l.gross_paise > 0) ? (
          <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5">
            <p className="text-3xs font-semibold text-ps-body">
              Capital gains — {paise(result.capital_gains.tax_paise)} tax
            </p>
            {result.capital_gains.lines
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
            {result.capital_gains.basic_exemption_absorption.map((w, i) => (
              <p key={i} className="text-3xs text-ps-label pl-3">{w}</p>
            ))}
            {result.capital_gains.basic_exemption_absorbed_paise > 0 && (
              <p className="text-3xs text-ps-hint pl-3">
                {say("The order is the engine's choice — the provisos to §111A(1), §112(1)(a)(ii) and §112A(2) fix none, so the exemption is set against the highest-rate gain first.")}
              </p>
            )}
          </div>
        ) : null}
        {/* Received, not taxable — said rather than left to be inferred
            from a figure that does not appear anywhere in the result. */}
        {(result.exempt_income?.reported_paise ?? 0) > 0 && (
          <p className="mt-2 text-3xs text-ps-label">
            Exempt income {paise(result.exempt_income!.reported_paise)} —{" "}
            {result.exempt_income!.note}
          </p>
        )}
        <ChapterViaLines deductions={result.deductions} />
        {result.tax?.surcharge_basis && <p className="mt-2 text-3xs text-ps-hint">{result.tax.surcharge_basis}</p>}
        <LossSetOffWorking currentYear={result.current_year} broughtForward={result.brought_forward} lossTypes={lossTypes} />
        {(result.warnings?.length > 0) && (
          <div className="mt-2 space-y-1">
            {result.warnings.map((w: string, i: number) => (
              <p key={i} className="text-3xs text-state-attention">⚠ {w}</p>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
