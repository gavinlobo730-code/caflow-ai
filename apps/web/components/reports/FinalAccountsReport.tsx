"use client";

import { useEffect, useState } from "react";
import { api, type FinalAccounts, type FinalAccountsLine, type FinalAccountsOwner, type FinalAccountsTaken } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const OWNER_KIND: Record<FinalAccountsOwner["kind"], string> = {
  capital: "Capital", current: "Current", drawings: "Drawings", other: "Other",
};

/** One labelled figure, the label on the left and the server's amount on the right. A negative figure shows its sign. */
function Row({ label, paise, strong, indent }: { label: string; paise: number; strong?: boolean; indent?: boolean }) {
  return (
    <div className={`flex items-baseline justify-between gap-3 py-1.5 text-sm ${strong ? "border-t border-ps-border font-semibold text-ps-ink" : "text-ps-body"}`}>
      <span className={indent ? "pl-4" : ""}>{label}</span>
      <span className="shrink-0 font-mono tabular-nums">{formatPaise(paise)}</span>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm" aria-label={title}>
      <h3 className="text-sm font-semibold text-ps-ink">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function Lines({ rows }: { rows: FinalAccountsLine[] }) {
  return <>{rows.filter((r) => r.paise !== 0).map((r) => <Row key={r.line} label={r.label} paise={r.paise} indent />)}</>;
}

function Taken({ rows }: { rows: FinalAccountsTaken[] }) {
  return <>{rows.map((t) => <Row key={t.account_id} label={t.name || "(unnamed account)"} paise={t.paise} indent />)}</>;
}

/** Read the layout for a client and year: the server's answer with its lists checked, or the server's sentence why not. */
function useFinalAccounts(clientId: string, fy: string) {
  const [data, setData] = useState<FinalAccounts | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null); setError(null);
    api.accounting.finalAccounts(clientId, fy)
      .then((res) => {
        if (!live) return;
        const d = objectOrNull<FinalAccounts>(res.data);
        const trading = objectOrNull<FinalAccounts["trading"]>(d?.trading);
        const pl = objectOrNull<FinalAccounts["profit_and_loss"]>(d?.profit_and_loss);
        if (!res.success || !d || !trading || !pl) { setError(res.error || "The final accounts could not be read."); return; }
        const ap = objectOrNull<NonNullable<FinalAccounts["appropriation"]>>(d.appropriation);
        setData({
          ...d,
          trading: { ...trading, credit: arrayOrEmpty(trading.credit), debit: arrayOrEmpty(trading.debit) },
          profit_and_loss: { ...pl, credit: arrayOrEmpty(pl.credit), debit: arrayOrEmpty(pl.debit), tax: arrayOrEmpty(pl.tax) },
          appropriation: ap ? { ...ap, interest_on_capital: arrayOrEmpty(ap.interest_on_capital), remuneration: arrayOrEmpty(ap.remuneration) } : null,
          owner_accounts: arrayOrEmpty(d.owner_accounts),
          notes: arrayOrEmpty(d.notes),
          warnings: arrayOrEmpty(d.warnings),
        });
      })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : "The final accounts could not be read."); });
    return () => { live = false; };
  }, [clientId, fy]);
  return { data, error };
}

/** A partnership firm's, an LLP's or a proprietorship's final accounts in the practice layout (POST-B-173): the trading account,
 *  the profit and loss account, for a firm or an LLP the appropriation account, and the owners' or partners' accounts. Every
 *  figure, the accounts taken below the net profit and every sentence are the server's (`domain/reporting/non_corporate.py`);
 *  nothing here adds up or writes. */
export default function FinalAccountsReport({ clientId, financialYear, onFinancialYearChange }: {
  clientId: string;
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
}) {
  const { data, error } = useFinalAccounts(clientId, financialYear);
  const gross = data?.trading?.gross_profit_paise ?? 0;
  const net = data?.profit_and_loss?.net_profit_paise ?? 0;
  const partners = data?.kind === "proprietorship" ? "Proprietor's account" : "Partners' accounts";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ps-label">{data ? `${data.title}, FY ${data.financial_year}` : "Final accounts"}</p>
        <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} />
      </div>

      {error && <Callout tone="problem">{error}</Callout>}
      {!data && !error && (
        <LoadingRegion label="Laying out the final accounts">
          <SkeletonText lines={6} />
        </LoadingRegion>
      )}

      {data && (
        <>
          {data.warnings.map((w) => <Callout key={w} tone="attention">{w}</Callout>)}

          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Trading account">
              <Lines rows={data.trading.credit} />
              <p className="mt-2 text-3xs font-medium uppercase tracking-wide text-ps-hint">Less the cost of what was sold</p>
              <Lines rows={data.trading.debit} />
              <Row label={gross >= 0 ? "Gross profit" : "Gross loss"} paise={gross} strong />
            </Section>

            <Section title="Profit and loss account">
              <Row label={gross >= 0 ? "Gross profit brought down" : "Gross loss brought down"} paise={gross} />
              <Lines rows={data.profit_and_loss.credit} />
              <p className="mt-2 text-3xs font-medium uppercase tracking-wide text-ps-hint">Less expenses</p>
              <Lines rows={data.profit_and_loss.debit} />
              <Row label="Net profit before tax" paise={data.profit_and_loss.net_profit_before_tax_paise} strong />
              <Lines rows={data.profit_and_loss.tax} />
              <Row label={net >= 0 ? "Net profit" : "Net loss"} paise={net} strong />
            </Section>
          </div>

          {data.appropriation && (
            <Section title="Profit and loss appropriation account">
              <Row label="Net profit brought down" paise={data.appropriation.net_profit_paise} />
              {data.appropriation.interest_on_capital.length > 0 && (
                <>
                  <p className="mt-2 text-3xs font-medium uppercase tracking-wide text-ps-hint">Interest on partners&apos; capital</p>
                  <Taken rows={data.appropriation.interest_on_capital} />
                </>
              )}
              {data.appropriation.remuneration.length > 0 && (
                <>
                  <p className="mt-2 text-3xs font-medium uppercase tracking-wide text-ps-hint">Partners&apos; remuneration</p>
                  <Taken rows={data.appropriation.remuneration} />
                </>
              )}
              {data.appropriation.interest_on_capital.length + data.appropriation.remuneration.length === 0 && (
                <p className="py-1.5 text-xs text-ps-label">
                  Interest on capital and partners&apos; remuneration are taken from expense accounts whose names say so, and none
                  of this client&apos;s expense accounts does, so nothing is moved below the net profit.
                </p>
              )}
              <Row label="Balance of profit for the partners" paise={data.appropriation.balance_paise} strong />
            </Section>
          )}

          <Section title={partners}>
            {data.owner_accounts.length === 0 ? (
              <EmptyState
                title="No owner's or partner's account has a balance yet"
                description="Each partner's capital and current account, or the proprietor's capital account, is an equity account in this client's chart. Once the capital introduced is posted to it, it is listed here."
                action={
                  <EmptyStateActions>
                    <EmptyStateAction requires={["accounting", "write"]} label="Open the chart of accounts"
                      href={`/clients/${clientId}/accounting?tab=coa`} variant="secondary" />
                  </EmptyStateActions>
                }
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[36rem] text-sm">
                  <thead>
                    <tr className="bg-ps-bg text-left text-xs text-ps-label">
                      <th scope="col" className="px-2 py-1.5 font-medium">Account</th>
                      <th scope="col" className="px-2 py-1.5 font-medium">Kind</th>
                      <th scope="col" className="px-2 py-1.5 text-right font-medium">Opening</th>
                      <th scope="col" className="px-2 py-1.5 text-right font-medium">Credited in the year</th>
                      <th scope="col" className="px-2 py-1.5 text-right font-medium">Debited in the year</th>
                      <th scope="col" className="px-2 py-1.5 text-right font-medium">Closing</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.owner_accounts.map((o) => (
                      <tr key={o.account_id} className="border-t border-ps-border">
                        <td className="px-2 py-1.5 text-ps-ink">{o.name || "(unnamed account)"}</td>
                        <td className="px-2 py-1.5 text-ps-body">{OWNER_KIND[o.kind] ?? "Other"}</td>
                        <td className="px-2 py-1.5 text-right font-mono tabular-nums">{formatPaise(o.opening_paise)}</td>
                        <td className="px-2 py-1.5 text-right font-mono tabular-nums">{formatPaise(o.credits_paise)}</td>
                        <td className="px-2 py-1.5 text-right font-mono tabular-nums">{formatPaise(o.debits_paise)}</td>
                        <td className="px-2 py-1.5 text-right font-mono tabular-nums">{formatPaise(o.closing_paise)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>

          <ul className="list-disc space-y-1 pl-5 text-xs text-ps-label" aria-label="What this layout is and is not">
            {data.notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
        </>
      )}
    </div>
  );
}
