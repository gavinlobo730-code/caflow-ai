"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { fyRangeFor } from "@/lib/dates/periods";
import { getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { StockPosition } from "@/lib/inventory/stockPosition";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

/** The stock register for Reports: each item's quantity and value as at a date, summed by the server from the stock ledger's
 *  own movements (GET /api/inventory/stock-summary), so it ties to the Inventories line of the balance sheet for that day.
 *  It is read as at today in India (which the server decides) or as at the close of a financial year (31 March, the
 *  balance sheet's date); a stock movement on any other day is in Inventory's own dated register. Every figure and total is the server's; nothing here adds up
 *  or writes, and an item's movements are opened in Inventory, where stock is worked. */
export default function StockPositionReport({ clientId }: { clientId: string }) {
  // "" is today; a financial year is read as at its closing day.
  const [year, setYear] = useState("");
  const asAt = year ? fyRangeFor(year).end : "";
  // A year that has not closed is read to its closing day all the same, so the screen says the figures are only what is
  // recorded so far rather than a position on a day that has not come.
  const notClosed = asAt !== "" && asAt > todayIstISO();
  const [position, setPosition] = useState<StockPosition | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setPosition(null);
    setError(null);
    const params: Record<string, string> = { client_id: clientId };
    if (asAt) params.as_of = asAt;
    (api.inventory.stockSummary(params) as Promise<{ success: boolean; data: unknown; error?: string | null }>)
      .then((res) => {
        if (!live) return;
        const data = objectOrNull<StockPosition>(res.data);
        if (!res.success || !data) { setError(res.error || "The stock position could not be read."); return; }
        setPosition({ ...data, items: arrayOrEmpty<StockPosition["items"][number]>(data.items) });
      })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : "The stock position could not be read."); });
    return () => { live = false; };
  }, [clientId, asAt]);

  const list = useList(position?.items ?? [], {
    item: (i) => i.name,
    code: (i) => i.hsn_sac,
    quantity: (i) => Number(i.qty_units),
    cost: (i) => i.avg_cost_paise,
    value: (i) => i.value_paise,
    moved: (i) => i.last_movement_date,
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ps-label">
        {year ? (
          <>
            <span>As at the close of</span>
            <FinancialYearPicker value={year} onChange={setYear} ariaLabel="Stock as at the close of the financial year" />
            <button onClick={() => setYear("")} className="text-link hover:underline">Show today</button>
          </>
        ) : (
          <>
            <span>As at today.</span>
            <button onClick={() => setYear(getCurrentFinancialYear())} className="text-link hover:underline">
              Show the close of a financial year
            </button>
          </>
        )}
      </div>

      {notClosed && (
        <p className="text-xs text-ps-label">
          FY {year} has not closed: these are the movements recorded so far, dated on or before {formatDate(asAt)}.
        </p>
      )}

      {error ? (
        <Callout tone="problem">{error}</Callout>
      ) : !position ? (
        <LoadingRegion label="Reading the stock position"><SkeletonText lines={4} /></LoadingRegion>
      ) : position.items.length === 0 ? (
        <p className="rounded-xl border border-ps-border bg-white px-5 py-10 text-center text-sm text-ps-label">
          No stock was held on {formatDate(position.as_of)}.
        </p>
      ) : (
        <>
          <ListSearch list={list} label="Search the items in stock" of={clientId} className="px-0 pt-0" />
          <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-ps-bg text-left text-xs font-medium text-ps-label">
                  <SortTh list={list} by="item" className="px-4 py-2.5">Item</SortTh>
                  <SortTh list={list} by="code" className="px-4 py-2.5 max-sm:hidden">HSN/SAC</SortTh>
                  <SortTh list={list} by="quantity" className="px-4 py-2.5 text-right">Quantity</SortTh>
                  <SortTh list={list} by="cost" className="px-4 py-2.5 text-right max-sm:hidden">Average cost</SortTh>
                  <SortTh list={list} by="value" className="px-4 py-2.5 text-right">Value</SortTh>
                  <SortTh list={list} by="moved" className="px-4 py-2.5 max-sm:hidden">Last moved</SortTh>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map((i) => (
                  <tr key={i.service_catalogue_id}>
                    <td className="px-4 py-2.5 text-ps-ink">{i.name}</td>
                    <td className="px-4 py-2.5 text-xs text-ps-label max-sm:hidden">{i.hsn_sac ?? "—"}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{i.qty_units}{i.unit ? ` ${i.unit}` : ""}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums max-sm:hidden">{formatPaise(i.avg_cost_paise)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums font-medium text-ps-ink">{formatPaise(i.value_paise)}</td>
                    <td className="px-4 py-2.5 text-xs text-ps-label max-sm:hidden">{formatDate(i.last_movement_date)}</td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={6} />
              </tbody>
              <tfoot>
                <tr className="border-t border-ps-border-strong bg-ps-bg">
                  {/* One cell under each column, so the columns a phone hides take their footer cell with them. */}
                  <td className="px-4 py-2.5 text-xs font-semibold text-ps-ink">
                    {position.total_items} item{position.total_items === 1 ? "" : "s"} held on {formatDate(position.as_of)}
                  </td>
                  <td className="max-sm:hidden" />
                  <td />
                  <td className="max-sm:hidden" />
                  <td className="px-4 py-2.5 text-right tabular-nums font-semibold text-ps-ink">{formatPaise(position.total_value_paise)}</td>
                  <td className="max-sm:hidden" />
                </tr>
              </tfoot>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
