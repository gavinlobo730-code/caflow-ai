"use client";

/**
 * What an LLP files with the Registrar in a year (POST-A-614): its partners, Form 11 and Form 8 prepared from them and the books, and the record of what was filed. The
 * Companies Act workspace beside it is a company's alone. `filings` and `history` are that page's own two panels, which hold the LLP's filings like a company's.
 */
import { useState, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { YearPicker } from "@/components/ui/year-picker";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { PartnersPanel } from "./PartnersPanel";
import { Form11Panel } from "./Form11Panel";
import { Form8Panel } from "./Form8Panel";

const TABS = [["partners", "Partners"], ["form-11", "Form 11"], ["form-8", "Form 8"], ["filings", "Annual Filings"], ["history", "Filing History"]] as const;
type Tab = (typeof TABS)[number][0];

export function LlpWorkspace({ clientId, filings, history }: { clientId: string; filings: ReactNode; history: ReactNode }) {
  const [tab, setTab] = useState<Tab>("partners");
  // The year that has just ended is the one being filed: both forms are for a year that is over.
  const [year, setYear] = useState(() => { const years = financialYearChoicesAround(); return years[1] ?? years[0]; });
  return (
    <div className="space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-semibold">LLP filings</h2>
        <Badge variant="outline" className="border-state-attention-border bg-state-attention-surface text-xs text-state-attention">CA Review Required before filing</Badge>
      </div>
      <div className="flex gap-1 overflow-x-auto border-b ps-tabs">
        {TABS.map(([id, label]) => (
          <button key={id} onClick={() => setTab(id)} aria-current={tab === id ? "page" : undefined}
            className={`whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium transition-colors ${tab === id ? "border-brand text-brand" : "border-transparent text-ps-label hover:text-ps-body"}`}>
            {label}
          </button>
        ))}
      </div>
      {(tab === "form-11" || tab === "form-8") && <YearPicker label="Year" value={year} onChange={setYear} className="w-40" />}
      {tab === "partners" && <PartnersPanel clientId={clientId} />}
      {tab === "form-11" && <Form11Panel key={year} clientId={clientId} year={year} />}
      {tab === "form-8" && <Form8Panel key={year} clientId={clientId} year={year} />}
      {tab === "filings" && filings}
      {tab === "history" && history}
    </div>
  );
}
