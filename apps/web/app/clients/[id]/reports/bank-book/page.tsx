"use client";

import { ReportHeader } from "@/components/reports/ReportsFrame";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { BankRegister } from "@/components/banking/BankBook";
import { CashRegister } from "@/components/banking/CashBook";

/**
 * Cash & Bank Book — where the client's money is, both halves on one page.
 *
 * The CASH half is here rather than on its own /reports/cash-book route because
 * public/_redirects is at exactly 100 dynamic rules against Cloudflare Pages'
 * cap of 100, and every new /clients/[id]/* page costs 2 — see CashBook.tsx.
 * The URL stays /reports/bank-book: renaming it would itself cost rules, and a
 * stale path is cheaper than a broken workspace.
 *
 * Bank Book — the bank ledger: every statement line in date order with a
 * running balance, its cleared status (C / R), and the self-check against the
 * balance column the bank's own statement carried.
 *
 * It was a tab of the Bank module until 2026-09-03, and moved here because it
 * is a REPORT — something a CA opens to look a figure up ("what was the
 * balance on the 14th?") — not a step in the month's work. The work is Bank ›
 * Entries; this is what the work produced.
 *
 * ZERO BUSINESS LOGIC HERE. Every figure comes from api.banking.register,
 * which pages server-side: the running balance is computed in date order on
 * the server and this page sorts nothing and sums nothing. The register is
 * read-only by design — a posted journal is corrected by a reversal, never
 * edited, and the register follows.
 */
export default function BankBookReportPage() {
  const { clientId } = useClientNav();

  return (
    <div className="p-4 sm:p-6 max-w-6xl mx-auto space-y-5">
      <div className="min-w-0">
        <ReportHeader id="bank-book" />
        <p className="text-2xs text-ps-hint mt-1">To pass entries, go to Bank › Entries.</p>
      </div>
      <CashRegister clientId={clientId} />
      <div className="pt-1">
        <h3 className="text-xs font-semibold text-ps-ink mb-2">Bank Book</h3>
        <BankRegister clientId={clientId} />
      </div>
    </div>
  );
}
