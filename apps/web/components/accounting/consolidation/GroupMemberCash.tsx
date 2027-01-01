"use client";

/**
 * WHAT A COMPANY'S CASH DID IN THE YEAR, AND WHAT WAS PAID OR GOT FOR IT (POST-A-982; AS 3). Asked only where its books are not kept here, and only where it was bought or sold
 * in the year. Both are needed for the cash flow statement alone: the group's other two statements do not wait for them.
 */
import { Field, Input } from "@/components/ui/field";
import type { YearForm } from "@/lib/accounting/groupForm";
import type { GroupLines } from "@/lib/api/consolidation";

const ROW = "grid grid-cols-3 gap-3 max-sm:grid-cols-1";
const PARTS = [["operating", "Operating"], ["investing", "Investing"], ["financing", "Financing"]] as const;
type Key = "workingCapital" | "incomeTax" | "openingCash" | "closingCash" | "price" | "priceInCash";

export function GroupMemberCash({ f, set, lines, currency, statesItsCash, price }: {
  f: YearForm; set: (part: Partial<YearForm>) => void; lines: GroupLines; currency: string; statesItsCash: boolean; price: "paid" | "got" | null;
}) {
  const inOwn = currency === "INR" ? "" : ` in ${currency}`;
  const box = (label: string, key: Key, hint?: string) => <Field label={label} hint={hint}><Input value={f[key]} className="text-right" onChange={(e) => set({ [key]: e.target.value })} /></Field>;
  return (
    <>
      {statesItsCash && (
        <div className="space-y-3">
          <h4 className="text-xs font-semibold text-ps-ink">Its cash flows{inOwn}</h4>
          <p className="text-2xs text-ps-label">For the part of the year it was in the group, for the group&apos;s cash flow statement. Money that went out has a minus sign.</p>
          <div className={ROW}>{box("Cash at the beginning", "openingCash")}{box("Cash at the end", "closingCash")}</div>
          <div className={ROW}>
            {PARTS.map(([section, title]) => (
              <div key={section} role="group" aria-label={`${title} cash flows`} className="space-y-1.5">
                <h5 className="text-2xs font-semibold text-ps-label">{title}</h5>
                {lines.cash.filter((l) => l.section === section).map((l) => (
                  <div key={l.line} className="flex items-center gap-2 text-xs text-ps-body">
                    <span className="flex-1 min-w-0">{l.line}</span>
                    <Input size="sm" className="w-28 text-right" value={f.cash[l.line] ?? ""} aria-label={`${l.line}${inOwn}`} onChange={(e) => set({ cash: { ...f.cash, [l.line]: e.target.value } })} />
                  </div>
                ))}
              </div>
            ))}
          </div>
          <div className={ROW}>
            {box("Of the operating cash, the change in working capital", "workingCapital", "In stock, debtors and creditors.")}
            {box("Of the operating cash, income tax paid", "incomeTax", "With a minus sign.")}
          </div>
        </div>
      )}
      {price && (
        <div className={ROW}>
          {box(price === "paid" ? "What was paid for it, in rupees" : "What was got for it, in rupees", "price", "The whole price (AS 3, paragraph 38).")}
          {box("The part of it in cash, in rupees", "priceInCash", "Nil if none was.")}
        </div>
      )}
    </>
  );
}
