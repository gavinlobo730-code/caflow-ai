"use client";

/** The tables of FORM GSTR-5 as the server laid them out, to be keyed on the portal (POST-A-966). Each stands in its own box, which scrolls sideways on a phone. */
import { Fragment, type ReactNode } from "react";
import type { ConsumersPutRight, Gstr5Month, RateRow, Sold } from "@/lib/api/gstr5";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { gstPeriodLabel } from "@/lib/gst/period";
import { formatPaise } from "@/lib/money/format";

const FIGURES = [["taxable_paise", "Taxable value"], ["igst_paise", "Integrated"], ["cgst_paise", "Central"], ["sgst_paise", "State or UT"], ["cess_paise", "Cess"]] as const;
const CELL = "whitespace-nowrap px-2 py-1.5 text-right tabular-nums";

const rateOf = (rate: number | null) => (rate === null ? "Not known" : `${rate}%`);

function Table({ title, first, columns, children }: { title: string; first: string; columns: readonly string[]; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-ps-ink">{title}</p>
      <div className="overflow-x-auto rounded-lg border border-ps-border">
        <table className="w-full text-xs">
          <thead><tr className="bg-ps-bg text-left text-ps-label">
            <th scope="col" className="px-2 py-1.5 font-semibold">{first}</th>
            {columns.map((c) => <th key={c} scope="col" className="px-2 py-1.5 text-right font-semibold">{c}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-ps-border">{children}</tbody>
        </table>
      </div>
    </div>
  );
}

const TAXED = ["Rate", ...FIGURES.map(([, name]) => name)];

/** One line for each rate of a document, with what the document is beside the first. */
function Rates({ rows, name }: { rows: readonly RateRow[]; name: ReactNode }) {
  return (
    <>
      {rows.map((r, i) => (
        <tr key={String(r.rate)} className="align-top">
          <td className="px-2 py-1.5 text-ps-body">{i === 0 ? name : <span className="sr-only">The same, at another rate</span>}</td>
          <td className={CELL}>{rateOf(r.rate)}</td>
          {FIGURES.map(([k]) => <td key={k} className={CELL}>{formatPaise(r[k])}</td>)}
        </tr>
      ))}
    </>
  );
}

function DocumentTable({ title, documents }: { title: string; documents: readonly Sold[] }) {
  if (documents.length === 0) return null;
  return (
    <Table title={title} first="Document" columns={TAXED}>
      {documents.map((d) => (
        <Rates key={`${d.kind ?? ""}${d.number}`} rows={d.rows} name={
          <>
            {d.kind ? `${d.kind} ` : ""}<span className="font-medium text-ps-ink">{d.number}</span>, {formatDate(d.dated)}, value {formatPaise(d.value_paise)}
            <span className="block text-2xs text-ps-label">{[d.gstin, d.place_of_supply].filter(Boolean).join(", ")}</span>
            {d.original_number && <span className="block text-2xs text-ps-label">Of {[d.original_gstin, d.original_number, d.original_dated ? formatDate(d.original_dated) : ""].filter(Boolean).join(", ")}</span>}
          </>} />
      ))}
    </Table>
  );
}

function RateTable({ title, first, rows }: { title: string; first: string; rows: readonly (RateRow & { place_of_supply?: string })[] }) {
  if (rows.length === 0) return null;
  return (
    <Table title={title} first={first} columns={TAXED}>
      {rows.map((r) => <Rates key={`${r.place_of_supply ?? ""}${String(r.rate)}`} rows={[r]} name={r.place_of_supply ?? "All"} />)}
    </Table>
  );
}

function ConsumersTable({ title, places }: { title: string; places: readonly ConsumersPutRight[] }) {
  if (places.length === 0) return null;
  return (
    <Table title={title} first="Month and place of supply" columns={TAXED}>
      {places.map((p) => <Rates key={`${p.month}${p.place_of_supply}`} rows={p.rows} name={`${gstPeriodLabel(p.month)}, ${p.place_of_supply}`} />)}
    </Table>
  );
}

function ImportsTable({ month }: { month: Gstr5Month }) {
  if (month.table_3.length === 0) return null;
  return (
    <Table title="Table 3. Goods imported" first="Bill of entry" columns={["Rate", "Taxable value", "Integrated", "Cess", "Credit: integrated", "Credit: cess"]}>
      {month.table_3.map((b) => (
        <Fragment key={`${b.port_code}${b.number}`}>
          {b.rows.map((r, i) => (
            <tr key={String(r.rate)} className="align-top">
              <td className="px-2 py-1.5 text-ps-body">
                {i === 0 ? <><span className="font-medium text-ps-ink">{b.number}</span>, {formatDate(b.dated)}{b.port_code ? `, port ${b.port_code}` : ""}
                  <span className="block text-2xs text-ps-label">Assessed at {formatPaise(b.assessable_paise)}. With duty and tax {formatPaise(b.value_paise)}.</span></> : <span className="sr-only">The same, at another rate</span>}
              </td>
              <td className={CELL}>{rateOf(r.rate)}</td>
              {[r.taxable_paise, r.igst_paise, r.cess_paise, r.itc_igst_paise, r.itc_cess_paise].map((v, n) => <td key={n} className={CELL}>{formatPaise(v)}</td>)}
            </tr>
          ))}
        </Fragment>
      ))}
    </Table>
  );
}

export function Gstr5Tables({ month }: { month: Gstr5Month }) {
  return (
    <div className="space-y-4">
      <ImportsTable month={month} />
      <DocumentTable title="Table 5. Sales to registered persons" documents={month.table_5} />
      <DocumentTable title="Table 6. Large sales to consumers in another State" documents={month.table_6} />
      <RateTable title="Table 7A. Other sales to consumers in the State" first="Place of supply" rows={month.table_7a} />
      <RateTable title="Table 7B. Other sales to consumers in another State" first="Place of supply" rows={month.table_7b} />
      <DocumentTable title="Table 8A. Invoices of an earlier month, corrected" documents={month.table_8a} />
      <DocumentTable title="Table 8B. Credit and debit notes" documents={month.table_8b} />
      <DocumentTable title="Table 8C. Notes of an earlier month, corrected" documents={month.table_8c} />
      <ConsumersTable title="Table 9A. Sales to consumers in the State of an earlier month, corrected" places={month.table_9.filter((p) => !p.inter_state)} />
      <ConsumersTable title="Table 9B. Sales to consumers in another State of an earlier month, corrected" places={month.table_9.filter((p) => p.inter_state)} />
      <RateTable title="Table 10A. Tax on what was sold" first="On" rows={arrayOrEmpty<RateRow>(month.table_10?.a)} />
      <RateTable title="Table 10C. Tax payable on reverse charge" first="On" rows={arrayOrEmpty<RateRow>(month.table_10?.c)} />
    </div>
  );
}

/** Table 11: what each head comes to, and what pays it. Shown without being asked for, because it is what the client has to find. */
export function Gstr5Payment({ month }: { month: Gstr5Month }) {
  const rows = month.table_11.filter((r) => r.payable_paise !== 0);
  if (rows.length === 0) return null;
  return (
    <Table title="Table 11. Tax payable and paid" first="Tax" columns={["Payable", "From integrated tax credit", "From cess credit", "In cash"]}>
      {rows.map((r) => (
        <tr key={r.head}>
          <td className="px-2 py-1.5 text-ps-ink">{r.name}</td>
          {[r.payable_paise, r.igst_credit_paise, r.cess_credit_paise, r.cash_paise].map((v, n) => <td key={n} className={CELL}>{formatPaise(v)}</td>)}
        </tr>
      ))}
    </Table>
  );
}
