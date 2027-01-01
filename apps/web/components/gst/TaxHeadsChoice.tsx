"use client";

import { Select } from "@/components/ui/field";
import type { TaxHeads } from "@/lib/gst/useTaxHeads";

const OF_TAX = { title: "Which GST", yes: "IGST", no: "CGST and SGST" };
const OF_A_MOVEMENT = { title: "Inter-State movement", yes: "Yes, to another State", no: "No, inside one State" };

/** Which GST the document bears: what the invoice it corrects or the two States say, the person's own word over it, and what to record where neither is known. */
export function TaxHeadsChoice({ heads, disabled = false, movement = false }: {
  heads: TaxHeads; disabled?: boolean;
  /** A delivery challan asks it of the goods, which may carry no tax at all. */
  movement?: boolean;
}) {
  const { answer, picked } = heads;
  const words = movement ? OF_A_MOVEMENT : OF_TAX;
  const headsInWords = (inter: boolean) => (inter ? words.yes : words.no);
  const byDocument = answer?.by === "document";
  const first = !answer ? "Worked out from the two States"
    : heads.asSaved ? `As saved: ${headsInWords(heads.isInterstate)}`
    : answer.inter_state === null ? "Not known yet"
    : `${byDocument ? "As the document it corrects" : "By the two States"}: ${headsInWords(answer.inter_state)}`;
  return (
    <div>
      <label htmlFor="tax-heads" className="block text-xs font-medium text-ps-label mb-1">{words.title}</label>
      <Select id="tax-heads" size="sm" disabled={disabled || byDocument} value={picked === null ? "" : picked ? "igst" : "cgst-sgst"}
        onChange={(e) => heads.pick(e.target.value === "" ? null : e.target.value === "igst")}>
        <option value="">{first}</option>
        <option value="igst">{words.yes}</option>
        <option value="cgst-sgst">{words.no}</option>
      </Select>
      {heads.unread ? <p role="alert" className="mt-1 text-2xs text-state-problem">{heads.unread}</p>
        : answer && !disabled && <p className={`mt-1 text-2xs ${heads.unknown ? "text-state-attention" : "text-ps-label"}`}>
            {picked === null ? answer.said : `You chose: ${headsInWords(picked)}.`}
          </p>}
    </div>
  );
}
