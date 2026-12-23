import { documentNumberOf } from "@/lib/accounting/entryNumber";

/** An entry's number in a table cell: the voucher number, with the document's own number under it (POST-B-178). */
export function EntryNumber({ voucherNo, referenceNo }: { voucherNo: string | null | undefined; referenceNo: string | null | undefined }) {
  const document = documentNumberOf(voucherNo, referenceNo);
  if (!voucherNo) return <span className="font-mono text-ps-hint">{document || "—"}</span>;
  return (
    <span className="font-mono text-ps-body">
      <span className="whitespace-nowrap">{voucherNo}</span>
      {document && <span className="block text-3xs text-ps-hint">{document}</span>}
    </span>
  );
}
