"use client";

/**
 * Whether an imported file's rates include GST (POST-A-587 (3)), asked before the file is read. Before GST is the default, so
 * every existing file reads exactly as before; with "Including GST" the server works each rate back to the rate before GST by
 * the rule the editors use, and lists any line no rate reaches exactly.
 */
/** What the server refuses to work back, by document (`domain/sales/inclusive_price.work_back_imported_lines`). */
const REFUSED: Record<"invoice" | "bill" | "sales-note" | "purchase-note", string> = {
  invoice: "A foreign-currency invoice is refused. ",
  bill: "A bill in a foreign currency or under reverse charge is refused. ",
  "sales-note": "",
  "purchase-note": "A note under reverse charge is refused. ",
};

export function RatesIncludeGstChoice({ id, value, onChange, kind }: {
  id: string;
  value: boolean;
  onChange: (v: boolean) => void;
  kind: "invoice" | "bill" | "sales-note" | "purchase-note";
}) {
  return (
    <div className="rounded-xl border border-ps-border bg-white px-4 py-3 shadow-sm" data-rates-include-gst="">
      <label htmlFor={id} className="flex flex-wrap items-center gap-2 text-sm text-ps-ink">
        <span className="font-medium">The rates in this file are</span>
        <select id={id} value={value ? "including" : "excluding"} onChange={(e) => onChange(e.target.value === "including")}
          className="rounded border border-ps-border bg-white px-2 py-1 text-sm focus:outline-none focus:ring-1 focus:ring-brand">
          <option value="excluding">Before GST</option>
          <option value="including">Including GST</option>
        </select>
      </label>
      <p className="mt-1 text-xs text-ps-label">
        {value
          ? `Each rate is read as the price of one unit including GST and worked back to the rate before GST on the server. ${REFUSED[kind]}A line no rate reaches exactly is listed after the import.`
          : "Each rate is read as the price of one unit before GST, as it always was."}
      </p>
    </div>
  );
}
