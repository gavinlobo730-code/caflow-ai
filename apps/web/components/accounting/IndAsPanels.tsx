"use client";

/**
 * The two things a CA tells the product about a company's standards (POST-B-342), on the client's Schedule III report:
 *
 *   * WHICH STANDARDS ITS STATEMENTS FOLLOW, and for Ind AS from which year. The product does not work out who must follow Ind AS; with
 *     nothing recorded the report says so and stays in Division I.
 *   * THE LINE EACH ACCOUNT IS ON, where Division II splits a line the books hold whole. An account its name does not settle waits here,
 *     and is on the statement under its own heading until a person places it.
 *
 * Every caption, every list and every refusal is the server's. Recording needs the accounting write permission, as its routes do.
 */

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { forgetAccountLists } from "@/lib/data/accountLists";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import type { AccountingFramework, PlacedAccount, Placement } from "@/lib/accounting/divisionIi";
import { amount } from "@/components/accounting/statementSections";

const FIELD = "px-3 py-1.5 text-sm border border-ps-border rounded-md bg-white focus:outline-none focus:ring-2 focus:ring-brand";

function saidOf(f: AccountingFramework): string {
  if (f.framework === "ind_as") return `Ind AS, from FY ${f.ind_as_from_fy}`;
  if (f.framework === "as") return "Accounting Standards (AS)";
  return "Not recorded";
}

/** Which standards the company follows, and the form to record it. Nothing is drawn for a client that is not a company. */
export function FrameworkPanel({ held, onSaved }: { held: AccountingFramework; onSaved: () => void }) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [open, setOpen] = useState(false);
  const [framework, setFramework] = useState<string>(held.framework ?? "");
  const [fromFy, setFromFy] = useState(held.ind_as_from_fy ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  if (!held.is_company) return null;

  const save = async () => {
    setProblem(null);
    try {
      const res = await api.accounting.recordFramework({
        client_id: held.client_id, framework: framework === "as" || framework === "ind_as" ? framework : null,
        ind_as_from_fy: framework === "ind_as" ? fromFy || null : null,
      });
      if (!res.success) throw new Error(res.error ?? "The standards were not recorded.");
      setOpen(false);
      onSaved();
    } catch (e) {
      setProblem(failureSentence(e, "The standards were not recorded."));
    }
  };

  const years = financialYearChoicesAround(null, 12);
  return (
    <div className="rounded-lg border border-ps-border bg-white px-4 py-3 space-y-3 print:hidden">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-ps-body">
          Accounting standards: <span className="font-semibold text-ps-ink whitespace-nowrap">{saidOf(held)}</span>
        </p>
        {mayWrite && !open && (
          <button onClick={() => setOpen(true)}
            className="rounded-lg border border-ps-border bg-white px-3 py-1.5 text-sm text-ps-body hover:bg-ps-hover transition-colors">
            {held.framework ? "Change" : "Record"}
          </button>
        )}
      </div>
      {held.note && <p className="text-xs text-ps-label">{held.note}</p>}
      {open && (
        <div className="flex flex-wrap items-end gap-3">
          <label className="block">
            <span className="block text-xs text-ps-label mb-1">Standards followed</span>
            <select value={framework} onChange={(e) => setFramework(e.target.value)} className={FIELD}>
              <option value="">Not recorded</option>
              <option value="as">Accounting Standards (AS)</option>
              <option value="ind_as">Ind AS</option>
            </select>
          </label>
          {framework === "ind_as" && (
            <label className="block">
              <span className="block text-xs text-ps-label mb-1">First year under Ind AS</span>
              <select value={fromFy} onChange={(e) => setFromFy(e.target.value)} className={FIELD}>
                <option value="">Choose the year</option>
                {fromFy && !years.includes(fromFy) && <option value={fromFy}>FY {fromFy}</option>}
                {years.map((y) => <option key={y} value={y}>FY {y}</option>)}
              </select>
            </label>
          )}
          <Button size="sm" onClick={save} disabled={framework === "ind_as" && !fromFy}>Save</Button>
          <Button size="sm" variant="outline" onClick={() => { setOpen(false); setProblem(null); }}>Cancel</Button>
        </div>
      )}
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}
    </div>
  );
}

function AccountRow({ account, menu, mayWrite, onMoved }: {
  account: PlacedAccount; menu: Placement["menu"]; mayWrite: boolean; onMoved: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const offered = menu.filter((g) => g.statement === account.statement);
  const now = account.basis === "chosen" ? "Take back this choice"
    : account.line_caption ? `${account.line_caption}${account.basis === "words" ? " (by its name)" : ""}` : "Choose the line";

  const move = async (code: string) => {
    setSaving(true);
    setProblem(null);
    try {
      const res = (await api.accounting.updateAccount(account.account_id, { ind_as_line: code })) as { success: boolean; error?: string | null };
      forgetAccountLists();
      if (!res.success) throw new Error(res.error ?? "The account was not moved.");
      onMoved();
    } catch (e) {
      setProblem(failureSentence(e, "The account was not moved."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <li className="px-4 py-2.5 border-t border-ps-border">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="basis-full lg:basis-0 lg:flex-1 min-w-0">
          <p className="text-sm text-ps-ink break-words">{account.account_name}
            <span className="ml-2 text-xs text-ps-label">{account.account_code}</span></p>
          <p className="text-2xs text-ps-label">
            {account.division_i_caption ? `${account.division_i_caption} in Division I` : ""}
            {account.is_shared ? `${account.division_i_caption ? ". " : ""}Shared by every client, so the line chosen applies to all of them` : ""}
          </p>
        </div>
        <span className="text-sm tabular-nums text-ps-body">{amount(account.paise || account.prior_paise || 0)}{!account.paise && account.prior_paise ? " last year" : ""}</span>
        {mayWrite ? (
          <select aria-label={`Line for ${account.account_name}`} value={account.basis === "chosen" ? account.line ?? "" : ""} disabled={saving}
            onChange={(e) => void move(e.target.value)} className={`${FIELD} w-full sm:w-72`}>
            <option value="">{now}</option>
            {offered.map((g) => (
              <optgroup key={g.section} label={g.section}>
                {g.lines.map((l) => <option key={l.code} value={l.code}>{l.caption}</option>)}
              </optgroup>
            ))}
          </select>
        ) : <span className="text-sm text-ps-body">{account.line_caption ?? "Not placed yet"}</span>}
      </div>
      {problem && <p role="alert" className="mt-1 text-xs text-state-problem">{problem}</p>}
    </li>
  );
}

/** The accounts Division II needs a person to place, then where every other account is, each of which may be moved. */
export function PlacementPanel({ placement, onMoved }: { placement: Placement; onMoved: () => void }) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [shown, setShown] = useState(false);
  const [search, setSearch] = useState("");
  const wanted = search.trim().toLowerCase();
  const found = placement.placed.filter((a) => !wanted || `${a.account_code} ${a.account_name} ${a.line_caption ?? ""}`.toLowerCase().includes(wanted));
  const rows = (accounts: PlacedAccount[]) => (
    <ul>
      {accounts.map((a) => <AccountRow key={a.account_id} account={a} menu={placement.menu} mayWrite={mayWrite} onMoved={onMoved} />)}
    </ul>
  );
  return (
    <div className="space-y-3 print:hidden">
      {placement.open.length > 0 && (
        <div className="rounded-lg border border-state-attention-border bg-white overflow-hidden">
          <Callout tone="attention" className="border-0 rounded-none"
            title={placement.open.length === 1 ? "1 account is not placed yet" : `${placement.open.length} accounts are not placed yet`}>
            Division II splits the line the books hold these on, and their names do not say which part they are. Each is on the statement below
            under &ldquo;Not placed yet&rdquo; until its line is chosen here.
          </Callout>
          {rows(placement.open)}
        </div>
      )}
      {placement.placed.length > 0 && (
        <div className="rounded-lg border border-ps-border bg-white overflow-hidden">
          <button onClick={() => setShown((s) => !s)} aria-expanded={shown}
            className="w-full px-4 py-3 text-left text-sm text-ps-body hover:bg-ps-hover transition-colors">
            {shown ? "Hide" : "Show"} where each other account is placed ({placement.placed.length})
          </button>
          {shown && (
            <div className="px-4 pb-3 space-y-2">
              <p className="text-xs text-ps-label">
                {placement.reading} An exceptional item, a discontinued operation and an item of other comprehensive income are on the line you
                give their account here.
              </p>
              <input type="search" aria-label="Find an account" placeholder="Find an account or a line" value={search}
                onChange={(e) => setSearch(e.target.value)} className={`${FIELD} w-full sm:w-80`} />
            </div>
          )}
          {shown && rows(found)}
          {shown && !found.length && <p className="px-4 pb-3 text-sm text-ps-label">No account matches.</p>}
        </div>
      )}
    </div>
  );
}
