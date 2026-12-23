import { formatDate } from "@/lib/dates/format";

/**
 * What a receipt or a supplier payment that no longer stands says about itself: "Reversed", or that its cheque came back and on which day
 * (POST-B-234). A list draws it in its Status column, and beside the document's number on a phone, whose card keeps that column behind Details.
 */
export function ReversedMark({ row, phoneOnly = false }: {
  row: { is_reversed?: boolean | null; cheque_returned_on?: string | null; cheque_return_reason?: string | null };
  phoneOnly?: boolean;
}) {
  if (!row.is_reversed && !row.cheque_returned_on) return null;
  return (
    <span title={row.cheque_return_reason ?? undefined}
      className={`px-1.5 py-0.5 rounded-full font-sans text-3xs font-medium bg-state-problem-surface text-state-problem whitespace-nowrap${phoneOnly ? " ml-1.5 sm:hidden" : ""}`}>
      {row.cheque_returned_on ? `Cheque returned ${formatDate(row.cheque_returned_on)}` : "Reversed"}
    </span>
  );
}
