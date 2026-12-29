"use client";

/**
 * ONE SUPPLIER, TREATED DIFFERENTLY BY TWO OF THE CLIENTS YOU MAY SEE (POST-B-183): tax withheld at one and not at another, the same code booked to two accounts, credit taken here and left there. Which
 * treatments differ and every figure are the server's; each answer has bills behind it that open. It changes nothing, and says that different is not wrong.
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { YearPicker } from "@/components/ui/year-picker";
import { suppliersComparedApi, type ComparedSupplier, type SuppliersCompared } from "@/lib/api/suppliersCompared";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { formatDate } from "@/lib/dates/format";
import { formatWhole } from "@/lib/money/format";

export default function SuppliersComparedPage() {
  const [year, setYear] = useState(currentFinancialYearLabel());
  const [answer, setAnswer] = useState<SuppliersCompared | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    setProblem(null);
    try {
      const res = await suppliersComparedApi.read(year);
      if (!res.success || !res.data) throw new Error(res.error ?? "The suppliers could not be compared.");
      setAnswer(objectWithLists<SuppliersCompared>(res.data, "suppliers"));
    } catch (e) {
      setAnswer(null);
      setProblem(failureSentence(e, "The suppliers could not be compared.", "read"));
    }
  }, [year]);
  useEffect(() => { setAnswer(null); void load(); }, [load]);

  const suppliers = answer?.suppliers ?? [];
  return (
    <div className="mx-auto max-w-ps-data space-y-4 p-4 sm:p-6">
      <PageHeader title="Suppliers compared" subtitle="The same supplier, by its GSTIN, on the bills of two or more of your clients, where they treated it differently."
        actions={<YearPicker kind="fy" value={year} label="Financial year" onChange={setYear} />} />
      {problem && <ErrorState message={problem} onRetry={() => void load()} />}
      {!answer && !problem && <LoadingRegion label="Comparing the suppliers"><SkeletonText lines={6} /></LoadingRegion>}
      {answer && suppliers.length === 0 && (
        <EmptyState title={answer.too_few_clients ? "There is nothing to compare yet" : `No supplier was treated differently in ${answer.financial_year}`}
          description={answer.too_few_clients
            ? "This compares two or more of the clients you may see, and you have fewer than two."
            : "Every supplier that billed two or more of the clients you may see was withheld on, booked and credited the same way, or no supplier billed two of them."} />
      )}
      {suppliers.length > 0 && <Callout tone="note">{answer?.note}</Callout>}
      {suppliers.map((s) => <Supplier key={s.gstin} supplier={s} />)}
    </div>
  );
}

function Supplier({ supplier }: { supplier: ComparedSupplier }) {
  return (
    <section aria-label={`${supplier.supplier}, ${supplier.gstin}`} className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">{supplier.supplier} <span className="font-mono text-xs font-normal text-ps-label">{supplier.gstin}</span></h2>
          {(supplier.also_called ?? []).length > 0 && <p className="text-2xs text-ps-hint">Also called {supplier.also_called.join(", ")}</p>}
        </div>
        <p className="text-xs text-ps-label">{supplier.clients} clients, {formatWhole(supplier.taxable_paise)} before GST</p>
      </div>
      {(supplier.differences ?? []).map((d) => (
        <div key={`${d.kind}-${d.about ?? ""}`} className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-xs">
            <caption className="pb-1 text-left text-2xs font-semibold text-ps-body">{d.title}{d.about ? ` · ${d.about}` : ""}</caption>
            <thead>
              <tr className="bg-ps-bg text-3xs uppercase tracking-wide text-ps-label">
                <th className="px-3 py-1.5 text-left font-medium">Client</th><th className="px-3 py-1.5 text-left font-medium">What was done</th>
                <th className="px-3 py-1.5 text-right font-medium">Before GST</th><th className="px-3 py-1.5 text-left font-medium">Bills</th>
              </tr>
            </thead>
            <tbody>
              {(d.clients ?? []).map((c) => (
                <tr key={c.client_id} className="border-t border-ps-border align-top">
                  <td className="px-3 py-1.5 text-ps-ink">{c.client_name}</td>
                  <td className="px-3 py-1.5 text-ps-body">{c.said}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums text-ps-body">{formatWhole(c.taxable_paise)}</td>
                  <td className="px-3 py-1.5">
                    {(c.examples ?? []).map((b) => (
                      <Link key={b.id} href={`/clients/${c.client_id}/purchases/bills/${b.id}/edit`} className="mr-3 inline-block text-link hover:underline">{b.no || "No number"}, {formatDate(b.date)}</Link>
                    ))}
                    {c.bills > (c.examples ?? []).length && <span className="text-ps-hint">of {c.bills}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </section>
  );
}
