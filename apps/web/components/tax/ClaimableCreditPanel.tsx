/**
 * The credit Form 26AS supports, beside the box the CA used to retype it into (IT-31, moved here by POST-A-133). Rule 37BA(1) gives credit on the basis of
 * the deductor's own statement to the department, so this is the claim and the books are the check on it.
 */
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { paise } from "@/components/tax/computationShared";
import type { ClaimableCredit } from "@/lib/tax/claimableCredit";
import { actWords } from "@/lib/incomeTax/actWords";

export function ClaimableCreditPanel({ claim, typed, touched, onUse }: {
  claim: ClaimableCredit;
  /** The TDS box as typed, and whether a person typed it. */
  typed: string;
  touched: boolean;
  onUse: (rupees: string) => void;
}) {
  const say = actWords(claim.financial_year);
  return (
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
            {touched && (
              <button
                onClick={() => onUse(String((claim.tds_claimable_paise ?? 0) / 100))}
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
          {touched
            && (paiseFromRupeeInput(typed || "0") ?? 0) !== (claim.tds_claimable_paise ?? 0) && (
            <p className="text-2xs text-state-attention mt-1">
              You have entered {paise(paiseFromRupeeInput(typed || "0") ?? 0)}{say(", which is not the 26AS figure. Under Rule 37BA(1) the department gives credit on the deductor's statement — a claim above it is the one that comes back as a §143(1) adjustment.")}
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
  );
}
