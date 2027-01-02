"use client";

import { Fragment, useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight, ClipboardList, RefreshCw } from "lucide-react";
import { api, type ApiResp } from "@/lib/api";
import { practiceSalesHref } from "@/lib/invoices/workspaceNav";
import { readPracticeBooks, type PracticeBooks } from "@/lib/invoices/practiceBooks";
import { formatPaise } from "@/lib/services/formatting";
import { PartnerGuard } from "@/components/practice/PartnerGuard";
import { PageHeader } from "@/components/ui/page-header";
import { formatDate } from "@/lib/dates/format";
import { PagePlaceholder, pageFrameClass } from "@/components/ui/page-frame";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

type Bucket = { paise: number; count: number };
/** One invoice in a bucket, as the server listed it (POST-A-099): the same reading the bucket's total is made of. */
type ListedInvoice = {
  id: string;
  invoice_no: string | null;
  customer_id: string | null;
  /** null when the name could not be read (`customer_names_read` false) or the customer is not found. */
  customer_name: string | null;
  invoice_date: string | null;
  /** The day the ageing runs from: the due date, or the invoice's date plus its credit days. */
  ageing_from: string | null;
  days_overdue: number;
  outstanding_paise: number;
};
interface Aging {
  buckets: Record<string, Bucket>;
  total_outstanding_paise: number;
  overdue_paise: number;
  overdue_count: number;
  invoices_by_bucket?: Record<string, { invoices: ListedInvoice[]; truncated: boolean }>;
  customer_names_read?: boolean;
}

const ORDER: { key: string; label: string }[] = [
  { key: "not_due", label: "Current / Not due" },
  { key: "0-30", label: "0–30 days" },
  { key: "31-60", label: "31–60 days" },
  { key: "61-90", label: "61–90 days" },
  { key: "90+", label: "90+ days" },
  { key: "no_due_date", label: "No due date recorded" },
];

function ARDashboard() {
  const [aging, setAging] = useState<Aging | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Where the practice's own invoices are worked (PRE-A-018). Three answers kept
  // apart (see lib/invoices/practiceBooks): the practice client, "there is
  // none", and "could not find out". Starts as the third, so nothing claims the
  // practice is not set up before the server has said so.
  const [books, setBooks] = useState<PracticeBooks>({ state: "unknown" });
  // The bucket whose invoices are shown (POST-A-099). One at a time, so the totals stay readable beside it.
  const [openBucket, setOpenBucket] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    // A separate read, started alongside and tolerated on its own: the ageing
    // is the page, and a failed lookup of where its invoices live must never
    // blank it. It is awaited before the page is shown so that "could not look
    // up" is never displayed for a lookup still in flight.
    const lookup = api.practice.get().catch(() => /* readPracticeBooks(undefined) is the "could not look up" state, said below */ undefined);
    try {
      const r = await api.billing.arAging() as ApiResp<Aging>;
      setAging(r.data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load AR aging");
    } finally {
      setBooks(readPracticeBooks(await lookup));
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  if (loading) return <PagePlaceholder label="Loading AR aging" shape="dashboard" action={false} />;
  if (error) return <div role="alert" className={pageFrameClass("data", "text-sm text-state-problem")}>{error}</div>;

  const buckets = aging?.buckets ?? {};
  const practiceInvoicesHref = books.state === "known" ? practiceSalesHref(books.clientId) : null;
  const practiceReceiptsHref = books.state === "known" ? practiceSalesHref(books.clientId, { tab: "receipts" }) : null;
  return (
    <div className={pageFrameClass("data")}>
      <PageHeader
        icon={<ClipboardList size={18} className="text-brand" />}
        title="AR Aging"
        actions={
          <button onClick={load} className="flex items-center gap-1.5 text-xs text-ps-hint hover:text-brand">
            <RefreshCw size={13} /> Refresh
          </button>
        }
        className="mb-5"
      />
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-2xs uppercase tracking-wide text-ps-label border-b border-ps-border bg-ps-bg">
              <th className="px-4 py-2.5 font-medium">Bucket</th>
              <th className="px-4 py-2.5 font-medium text-right">Outstanding</th>
              <th className="px-4 py-2.5 font-medium text-right">Invoices</th>
            </tr>
          </thead>
          <tbody>
            {ORDER.map(({ key, label }) => {
              const count = buckets[key]?.count ?? 0;
              const isOpen = openBucket === key;
              const listed = aging?.invoices_by_bucket?.[key];
              return (
                <Fragment key={key}>
                  <tr className="border-b border-ps-border last:border-0">
                    <td className="px-4 py-2.5 text-brand">
                      {count > 0 && listed ? (
                        <button type="button" onClick={() => setOpenBucket(isOpen ? null : key)}
                          aria-expanded={isOpen} aria-controls={`ar-bucket-${key}`}
                          className="inline-flex items-center gap-1 hover:underline">
                          {isOpen ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
                          {label}
                        </button>
                      ) : label}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatPaise(buckets[key]?.paise ?? 0)}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-ps-hint">{count}</td>
                  </tr>
                  {isOpen && listed && (
                    <tr id={`ar-bucket-${key}`} className="border-b border-ps-border bg-ps-bg">
                      <td colSpan={3} className="px-4 py-3">
                        <BucketInvoices bucketKey={key} invoices={listed.invoices} truncated={listed.truncated} count={count}
                          namesRead={aging?.customer_names_read !== false} books={books} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="bg-ps-bg font-semibold">
              <td className="px-4 py-2.5 text-brand">Total outstanding</td>
              <td className="px-4 py-2.5 text-right tabular-nums">{formatPaise(aging?.total_outstanding_paise ?? 0)}</td>
              <td className="px-4 py-2.5"></td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="text-xs text-ps-hint mt-3">
        Overdue: <span className="font-medium text-state-problem">{formatPaise(aging?.overdue_paise ?? 0)}</span>
        {" "}across {aging?.overdue_count ?? 0} invoice(s). Aging is due-date based, computed server-side.
      </p>
      <div className="text-xs text-ps-hint mt-3">
        {practiceInvoicesHref && practiceReceiptsHref ? (
          <p>
            The invoices behind these figures are worked in the practice&apos;s own books:{" "}
            <Link href={practiceInvoicesHref} className="underline hover:text-brand">open the Sales invoices</Link>
            {" "}to issue or chase one, or{" "}
            <Link href={practiceReceiptsHref} className="underline hover:text-brand">record a receipt</Link>.
          </p>
        ) : books.state === "not_provisioned" ? (
          <p>
            The practice has not been set up yet, so its invoices have nowhere to be issued.{" "}
            <Link href="/practice" className="underline hover:text-brand">Set up the practice</Link>.
          </p>
        ) : (
          <p>Could not look up the practice&apos;s books, so the link to its invoices is not shown. Refresh to try again.</p>
        )}
      </div>
    </div>
  );
}

/** The invoices behind one bucket, most overdue first (soonest due first in the not-due bucket, where none is overdue), each opening its own drawer in the practice's books where a receipt is recorded. */
function BucketInvoices({ bucketKey, invoices, truncated, count, namesRead, books }: {
  bucketKey: string; invoices: ListedInvoice[]; truncated: boolean; count: number; namesRead: boolean; books: PracticeBooks;
}) {
  const list = useList(invoices, {
    invoice: (i) => i.invoice_no,
    customer: (i) => i.customer_name,
    from: (i) => i.ageing_from,
    days: (i) => i.days_overdue,
    owed: (i) => i.outstanding_paise,
  });
  return (
    <div className="space-y-2">
      <div className="ps-table-scroll">
        <ListSearch list={list} label="Search the invoices of this bucket" of={bucketKey} />
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-ps-label bg-ps-bg">
              <SortTh list={list} by="invoice" className="py-1 font-medium">Invoice</SortTh>
              <SortTh list={list} by="customer" className="py-1 font-medium">Customer</SortTh>
              <SortTh list={list} by="from" className="py-1 font-medium">Ageing from</SortTh>
              <SortTh list={list} by="days" className="py-1 font-medium text-right">Days overdue</SortTh>
              <SortTh list={list} by="owed" className="py-1 font-medium text-right">Still owed</SortTh>
            </tr>
          </thead>
          <tbody>
            {list.rows.map((inv) => {
              // Each invoice opens in the practice's own books, where a receipt against it is recorded. Without a known practice there is
              // nowhere to send it, so the number is shown and not linked.
              const invoiceHref = books.state === "known" ? practiceSalesHref(books.clientId, { invoiceId: inv.id }) : null;
              const number = inv.invoice_no || "Unnumbered invoice";
              return (
                <tr key={inv.id} className="border-t border-ps-border">
                  <td className="py-1">{invoiceHref ? <Link href={invoiceHref} className="underline hover:text-brand">{number}</Link> : number}</td>
                  <td className="py-1">{inv.customer_name ?? (namesRead ? "Customer not found" : "Name not read")}</td>
                  <td className="py-1">{inv.ageing_from ? formatDate(inv.ageing_from) : "No due date"}</td>
                  <td className="py-1 text-right tabular-nums">{inv.days_overdue}</td>
                  <td className="py-1 text-right tabular-nums">{formatPaise(inv.outstanding_paise)}</td>
                </tr>
              );
            })}

            <NoMatchRow list={list} span={5} />
          </tbody>
        </table>
      </div>
      {truncated && (
        <p className="text-ps-hint">
          Showing the {invoices.length} {bucketKey === "not_due" ? "soonest due" : bucketKey === "no_due_date" ? "first" : "most overdue"} of the {count} invoices in this bucket.
        </p>
      )}
      {!namesRead && <p className="text-ps-hint">The customers&apos; names could not be read this time. Refresh to try again.</p>}
    </div>
  );
}

export default function ARPage() {
  return <PartnerGuard><ARDashboard /></PartnerGuard>;
}
