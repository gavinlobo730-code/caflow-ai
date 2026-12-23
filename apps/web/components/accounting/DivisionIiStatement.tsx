"use client";

/**
 * One statement of a company that follows Ind AS, in Schedule III Division II's own order (POST-B-342): the assets first, then equity and
 * liabilities; income, expenses and the steps down to total comprehensive income. The document is the server's and is drawn in the unit it
 * carries, so the year-end page and the signed PDF print the same figures.
 */

import { ColumnHeads, GrandTotal, ProfitSteps, SectionTable, type DrawAmount } from "@/components/accounting/statementSections";
import { drawn, type DivisionIiDocument } from "@/lib/accounting/divisionIi";

function SideHeading({ children }: { children: string }) {
  return (
    <div className="px-4 py-3 border-b border-ps-border bg-ps-muted">
      <p className="text-xs font-bold text-ps-ink uppercase tracking-wider">{children}</p>
    </div>
  );
}

export function DivisionIiBalanceSheet({ doc, draw, current, prior }: {
  doc: DivisionIiDocument; draw?: DrawAmount; current: string; prior: string | null;
}) {
  const s = drawn(doc);
  const showPrior = doc.comparatives.present;
  const side = (title: string, sections: typeof s.assets, label: string, total: number, before: number | null) => (
    <div>
      <SideHeading>{title}</SideHeading>
      <ColumnHeads current={current} prior={showPrior ? prior : null} />
      {sections.map((sec) => <SectionTable key={sec.heading} section={sec} showPrior={showPrior} draw={draw} />)}
      <GrandTotal label={label} paise={total} prior={before} showPrior={showPrior} draw={draw} />
    </div>
  );
  return (
    <div className="divide-y divide-ps-border">
      {side("Assets", s.assets, "Total assets", s.totalAssets, s.totalAssetsPrior)}
      {side("Equity and liabilities", s.equityAndLiabilities, "Total equity and liabilities", s.totalEquityLiab, s.totalEquityLiabPrior)}
    </div>
  );
}

export function DivisionIiProfitAndLoss({ doc, draw, current, prior }: {
  doc: DivisionIiDocument; draw?: DrawAmount; current: string; prior: string | null;
}) {
  const s = drawn(doc);
  const showPrior = doc.comparatives.present;
  return (
    <>
      <ColumnHeads current={current} prior={showPrior ? prior : null} />
      {[...s.income, ...s.expenses].map((sec) => <SectionTable key={sec.heading} section={sec} showPrior={showPrior} draw={draw} />)}
      <ProfitSteps rows={s.afterExpenses} showPrior={showPrior} draw={draw} />
    </>
  );
}

/** What the statement does not do, in the server's words, and the accounts still waiting for a line. */
export function DivisionIiNotes({ doc }: { doc: DivisionIiDocument }) {
  const waiting = doc.placement.open;
  return (
    <div className="space-y-1">
      {waiting.length > 0 && (
        <p className="text-xs text-state-attention">
          {waiting.length === 1 ? "1 account is" : `${waiting.length} accounts are`} not placed on a line of Division II yet:{" "}
          {waiting.map((a) => a.account_name).join(", ")}. Choose the line on this client&apos;s Schedule III report.
        </p>
      )}
      {doc.notes.map((n) => <p key={n} className="text-2xs text-ps-label">{n}</p>)}
    </div>
  );
}
