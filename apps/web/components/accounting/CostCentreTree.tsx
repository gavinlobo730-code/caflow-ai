"use client";

/**
 * THE YEAR BY COST CENTRE, FROM THE TOP DOWN (POST-B-182): each centre's own lines, its share of the costs a rule divides, its budget, and the total with the centres under it. Every figure is
 * the server's. A row opens into the accounts behind it, where a budget is set. The lines with no centre are the last row and are never merged into another.
 */
import { Fragment, useState } from "react";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input } from "@/components/ui/field";
import { costCentresApi, type CentreLedgerAccount, type CentreRow, type CentreTree } from "@/lib/api/costCentres";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatPaise } from "@/lib/money/format";
import { AMOUNT_MAY_LOOK_LIKE, paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const NUM = "py-2 pr-4 text-sm text-ps-body tabular-nums text-right";
const HEAD = "text-right font-medium py-2 pr-4";

export function CostCentreTree({ tree, clientId, financialYear, accounts, mayWrite, onChanged }: {
  tree: CentreTree; clientId: string; financialYear: string; accounts: CentreLedgerAccount[]; mayWrite: boolean; onChanged: () => Promise<void>;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const budgeted = tree.rows.some((r) => r.budget);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px]">
        <thead>
          <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
            <th className="text-left font-medium py-2 px-4">Cost centre</th>
            <th className={HEAD}>Income</th>
            <th className={HEAD}>Expenditure</th>
            <th className={HEAD}>Of it, shared costs</th>
            <th className={HEAD}>Result</th>
            {budgeted && <th className={HEAD}>Spending budget</th>}
          </tr>
        </thead>
        <tbody>
          {tree.rows.map((r) => (
            <Fragment key={r.cost_centre_id}>
              <tr className="border-t border-ps-border">
                <td className="py-2 px-4 text-sm text-ps-ink">
                  <button type="button" aria-expanded={open === r.cost_centre_id} onClick={() => setOpen(open === r.cost_centre_id ? null : r.cost_centre_id)}
                    className="text-left text-link hover:underline" style={{ paddingLeft: `${r.depth * 16}px` }}>{r.name}</button>
                </td>
                <Figures sums={r} />
                {budgeted && <td className={NUM}>{r.budget ? `${formatPaise(r.budget.expense_actual_paise)} of ${formatPaise(r.budget.expense_budget_paise)}` : "—"}</td>}
              </tr>
              {r.with_sub_centres && (
                <tr className="bg-ps-bg/60">
                  <td className="py-1.5 px-4 text-2xs text-ps-label"><span style={{ paddingLeft: `${r.depth * 16 + 8}px` }}>{r.name}, with the centres under it</span></td>
                  <Figures sums={r.with_sub_centres} />
                  {budgeted && <td />}
                </tr>
              )}
              {open === r.cost_centre_id && (
                <tr className="border-t border-ps-border">
                  <td colSpan={budgeted ? 6 : 5} className="p-0">
                    <CentreAccounts row={r} clientId={clientId} financialYear={financialYear} accounts={accounts} mayWrite={mayWrite} onChanged={onChanged} />
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
          {tree.no_centre && (
            <tr className="border-t border-ps-border">
              <td className="py-2 px-4 text-sm text-ps-ink">{tree.no_centre.name}</td>
              <Figures sums={tree.no_centre} />
              {budgeted && <td />}
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function Figures({ sums }: { sums: { income_paise: number; expense_paise: number; shared_paise: number; result_paise: number } }) {
  return (
    <>
      <td className={NUM}>{formatPaise(sums.income_paise)}</td>
      <td className={NUM}>{formatPaise(sums.expense_paise)}</td>
      <td className={NUM}>{sums.shared_paise ? formatPaise(sums.shared_paise) : "—"}</td>
      <td className={`${NUM} font-medium text-ps-ink`}>{formatPaise(sums.result_paise)}</td>
    </>
  );
}

function CentreAccounts({ row, clientId, financialYear, accounts, mayWrite, onChanged }: {
  row: CentreRow; clientId: string; financialYear: string; accounts: CentreLedgerAccount[]; mayWrite: boolean; onChanged: () => Promise<void>;
}) {
  const [account, setAccount] = useState("");
  const [amount, setAmount] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  async function save(accountId: string, paise: number | null) {
    setProblem(null);
    try {
      const res = await costCentresApi.setBudget(row.cost_centre_id, { client_id: clientId, account_id: accountId, financial_year: financialYear, budget_paise: paise });
      if (!res.success) throw new Error(res.error ?? "The budget was not saved.");
      setAccount(""); setAmount("");
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, "The budget was not saved.", "write"));
    }
  }

  async function add() {
    const paise = amount.trim() === "" ? null : paiseFromRupeeInput(amount);
    if (paise === null) { setProblem(`The budget is not readable. ${AMOUNT_MAY_LOOK_LIKE}`); return; }
    await save(account, paise);
  }

  return (
    <div className="bg-ps-bg/60 px-4 py-3 space-y-3">
      {row.accounts.length === 0 && <p className="text-xs text-ps-label">Nothing carries {row.name} in {financialYear}, and it has no budget.</p>}
      {row.accounts.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] text-xs">
            <thead>
              <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
                <th className="text-left font-medium py-1.5 px-2">Account</th><th className={HEAD}>Its own</th><th className={HEAD}>Shared</th><th className={HEAD}>Together</th><th className={HEAD}>Budget</th>
                <th className={HEAD}>Over or under</th><th className="py-1.5" aria-label="Change the budget" />
              </tr>
            </thead>
            <tbody>
              {row.accounts.map((a) => (
                <tr key={a.account_id} className="border-t border-ps-border">
                  <td className="py-1.5 px-2 text-ps-ink">{a.account_name}{a.kind === "income" ? <span className="text-ps-label"> · income</span> : null}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{formatPaise(a.own_paise)}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{a.shared_paise ? formatPaise(a.shared_paise) : "—"}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{formatPaise(a.actual_paise)}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{a.budget_paise === null ? "No budget" : formatPaise(a.budget_paise)}</td>
                  <td className="py-1.5 pr-4 text-right tabular-nums">{a.difference_paise === null ? "—" : formatPaise(a.difference_paise)}</td>
                  <td className="py-1.5 whitespace-nowrap">
                    {mayWrite && (
                      <span className="flex gap-3">
                        <button type="button" className="text-2xs text-link hover:underline" aria-label={`Change the budget of ${a.account_name}`}
                          onClick={() => { setAccount(a.account_id); setAmount(a.budget_paise === null ? "" : rupeeInputFromPaise(a.budget_paise)); }}>{a.budget_paise === null ? "Set" : "Change"}</button>
                        {a.budget_paise !== null && <Button variant="plain" size="none" flight={flight} aria-label={`Remove the budget of ${a.account_name}`} onClick={() => save(a.account_id, null)}
                          className="text-2xs text-state-problem hover:underline">Remove</Button>}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {problem && <Callout tone="problem">{problem}</Callout>}
      {mayWrite && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px] flex-1 text-2xs text-ps-label">
            Budget of {row.name} for
            <AccountLookup accounts={accounts} value={account} onChange={setAccount} size="sm" ariaLabel={`Account to budget for ${row.name}`} placeholder="Choose an account" />
          </div>
          <Field label={`For the year ${financialYear} (₹)`}><Input size="sm" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
          <Button size="sm" flight={flight} disabled={!account || !amount.trim()} onClick={() => add()}>Save the budget</Button>
        </div>
      )}
    </div>
  );
}
