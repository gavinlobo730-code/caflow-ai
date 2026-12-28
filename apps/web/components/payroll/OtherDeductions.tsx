import { formatPaise } from "@/lib/money/format";
import { otherDeductionsOf, otherDeductionWords, type OtherDeductionsSlip } from "@/lib/payroll/otherDeductions";

/** The cell for what came off the pay beside PF, ESI, professional tax and TDS, so a row's columns add up to its net. One slip, or a run's together. */
export function OtherDeductions({ of, className }: { of: OtherDeductionsSlip | OtherDeductionsSlip[]; className: string }) {
  const words = otherDeductionWords(of);
  return (
    <td className={className}>
      {formatPaise(otherDeductionsOf(of))}
      {words && <span className="block font-sans text-3xs text-ps-label">{words}</span>}
    </td>
  );
}
