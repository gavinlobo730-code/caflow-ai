// The cash flow statement as a matrix, sections down and periods across, moved out of the client's Accounting page
// unchanged so that page could take its Budget, Loans & FD and Recurring Journals tabs without growing (POST-A-678).

import { Fragment } from "react";
import { formatPaise } from "@/lib/services/formatting";
import { cfUnion, cfAmount, type CFData, type CFSection, type CFColumn } from "@/lib/accounting/cashFlowMatrix";

// Sign-preserving money format (cash flow direction matters — inflow vs outflow).
const fmtSigned = formatPaise;

/** The reconciliation rows, in statement order — shared by both layouts so the
 *  single-column and matrix views cannot drift into different statements. */
export const CF_RECON_ROWS: { label: string; of: (r: NonNullable<CFData["operating_reconciliation"]>) => number }[] = [
  { label: "Net Profit for the Period", of: (r) => r.net_profit_paise },
  { label: "Add: Depreciation & Non-cash Items", of: (r) => r.depreciation_addback_paise },
  { label: "Gains, Losses and Interest shown under Investing or Financing", of: (r) => r.non_operating_adjust_paise },
  { label: "Changes in Working Capital", of: (r) => r.working_capital_change_paise },
  { label: "Fixed Assets, Loans and Interest not settled in Cash", of: (r) => r.other_items_paise ?? 0 },
];

/** The two figures the statement shows beside its three sections, and only where a period has one. Shared by both layouts. */
export const CF_EXTRA_ROWS = {
  tax: { label: "of which income tax paid, less refunds", of: (d: CFData) => d.income_tax_paid_paise ?? 0 },
  exchange: { label: "Effect of exchange rates on foreign-currency bank balances", of: (d: CFData) => d.exchange_effect_paise ?? 0 },
};

/** Money cell shared by every matrix row — the sign colouring is the whole point
 *  of a cash flow statement, so it must not be applied in some rows only. */
function CFCell({ paise, bold }: { paise: number; bold?: boolean }) {
  return (
    <td className={`px-4 py-2 text-right font-mono tabular-nums whitespace-nowrap ${bold ? "font-bold" : "font-medium"} ${
      paise > 0 ? "text-money-in" : paise < 0 ? "text-money-out" : "text-ps-hint"}`}>
      {paise === 0 ? "—" : fmtSigned(paise)}
    </td>
  );
}

/**
 * The statement as a matrix: sections down, periods across.
 *
 * The single-column layout stays exactly as it was — stacked cards with the
 * summary strip — because for one period that reads better than a table with
 * one number column. This is the layout the "Display columns by" control was
 * waiting for, and why that control was deliberately absent until now rather
 * than shipped as a dropdown that changed nothing.
 */
export function CFMatrix({ columns }: { columns: CFColumn[] }) {
  const sections: { title: string; pick: (d: CFData) => CFSection }[] = [
    { title: "A. Cash from Operating Activities", pick: (d) => d.operating },
    { title: "B. Cash from Investing Activities", pick: (d) => d.investing },
    { title: "C. Cash from Financing Activities", pick: (d) => d.financing },
  ];
  const reconRows = CF_RECON_ROWS.filter(({ of }) =>
    columns.some((c) => c.data?.operating_reconciliation && of(c.data.operating_reconciliation) !== 0));

  const taxRow = columns.some((c) => c.data && CF_EXTRA_ROWS.tax.of(c.data) !== 0);
  const exchangeRow = columns.some((c) => c.data && CF_EXTRA_ROWS.exchange.of(c.data) !== 0);

  return (
    // The table scrolls inside its own box: twelve monthly columns is wider than
    // the page, and a body that scrolls sideways moves the whole app with it.
    <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
      <table className="w-full text-xs min-w-max">
        <thead>
          <tr className="bg-ps-bg border-b border-ps-border">
            <th className="px-5 py-2.5 text-left font-semibold text-ps-body sticky left-0 bg-ps-bg z-10">Particulars</th>
            {columns.map((c) => (
              <th key={c.label} className="px-4 py-2.5 text-right font-semibold text-ps-body whitespace-nowrap">
                {c.label}
                {c.error && <span className="block text-3xs font-normal text-state-problem">failed to load</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-ps-border">
          {sections.map(({ title, pick }) => {
            const accounts = cfUnion(columns, pick);
            return (
              <Fragment key={title}>
                {/* The row and its sticky first cell must carry the SAME
                    background. A tinted row behind an opaque sticky cell reads
                    as shading that stops halfway across the table. */}
                <tr className="bg-ps-muted">
                  <td className="px-5 py-2 font-semibold text-ps-body sticky left-0 bg-ps-muted z-10">{title}</td>
                  {columns.map((c) => <td key={c.label} className="bg-ps-muted" />)}
                </tr>
                {accounts.length === 0 ? (
                  <tr>
                    <td className="px-5 py-2 pl-8 text-ps-hint sticky left-0 bg-white z-10">No transactions in this category</td>
                    {columns.map((c) => <td key={c.label} />)}
                  </tr>
                ) : accounts.map((a) => (
                  <tr key={a.id} className="group hover:bg-ps-bg">
                    <td className="px-5 py-2 pl-8 text-ps-body sticky left-0 bg-white group-hover:bg-ps-bg z-10">{a.name}</td>
                    {columns.map((c) => <CFCell key={c.label} paise={cfAmount(c.data, pick, a.id)} />)}
                  </tr>
                ))}
                <tr className="border-t border-ps-border bg-ps-bg">
                  <td className="px-5 py-2 font-semibold text-ps-body sticky left-0 bg-ps-bg z-10">Net Cash</td>
                  {columns.map((c) => <CFCell key={c.label} paise={c.data ? pick(c.data).total_paise : 0} bold />)}
                </tr>
                {taxRow && title.startsWith("A.") && (
                  <tr>
                    <td className="px-5 py-2 pl-8 text-ps-label sticky left-0 bg-white z-10">{CF_EXTRA_ROWS.tax.label}</td>
                    {columns.map((c) => <CFCell key={c.label} paise={c.data ? CF_EXTRA_ROWS.tax.of(c.data) : 0} />)}
                  </tr>
                )}
              </Fragment>
            );
          })}

          {exchangeRow && (
            <tr className="border-t-2 border-ps-border">
              <td className="px-5 py-2 text-ps-body sticky left-0 bg-white z-10">{CF_EXTRA_ROWS.exchange.label}</td>
              {columns.map((c) => <CFCell key={c.label} paise={c.data ? CF_EXTRA_ROWS.exchange.of(c.data) : 0} />)}
            </tr>
          )}
          <tr className="border-t-2 border-ps-border">
            <td className="px-5 py-2 text-ps-body sticky left-0 bg-white z-10">Opening Cash</td>
            {columns.map((c) => <CFCell key={c.label} paise={c.data?.opening_cash_paise ?? 0} />)}
          </tr>
          <tr>
            <td className="px-5 py-2 text-ps-body sticky left-0 bg-white z-10">Net Change</td>
            {columns.map((c) => <CFCell key={c.label} paise={c.data?.net_change_paise ?? 0} />)}
          </tr>
          <tr className="bg-ps-bg font-semibold">
            <td className="px-5 py-2 text-ps-body sticky left-0 bg-ps-bg z-10">Closing Cash</td>
            {columns.map((c) => <CFCell key={c.label} paise={c.data?.closing_cash_paise ?? 0} bold />)}
          </tr>

          {reconRows.length > 0 && (
            <>
              <tr className="border-t-2 border-ps-border bg-ps-muted">
                <td className="px-5 py-2 font-semibold text-ps-body sticky left-0 bg-ps-muted z-10">Operating Reconciliation — Indirect Method</td>
                {columns.map((c) => <td key={c.label} className="bg-ps-muted" />)}
              </tr>
              {reconRows.map(({ label, of }) => (
                <tr key={label} className="group hover:bg-ps-bg">
                  <td className="px-5 py-2 pl-8 text-ps-body sticky left-0 bg-white group-hover:bg-ps-bg z-10">{label}</td>
                  {columns.map((c) => (
                    <CFCell key={c.label} paise={c.data?.operating_reconciliation ? of(c.data.operating_reconciliation) : 0} />
                  ))}
                </tr>
              ))}
              <tr className="border-t border-ps-border bg-ps-bg">
                <td className="px-5 py-2 font-semibold text-ps-body sticky left-0 bg-ps-bg z-10">Net Cash from Operations</td>
                {columns.map((c) => (
                  <CFCell key={c.label} paise={c.data?.operating_reconciliation?.net_cash_operating_paise ?? 0} bold />
                ))}
              </tr>
            </>
          )}
        </tbody>
      </table>
    </div>
  );
}

