"use client";

/**
 * Tax the client pays with a statement of its own: property, rent, a large contract, a virtual digital asset (POST-A-592). Forms 26QB, 26QC, 26QD and 26QE for a payment to
 * 31 March 2026, Form 141 from then. The payer needs no TAN, files and pays on the income-tax portal, and the CA records here what the portal gave. Nothing is filed from here.
 */
import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { EmptyState } from "@/components/ui/states";
import { TableSkeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import type { OwnStatement, OwnStatements } from "@/lib/tds/ownStatements";
import { readOwnStatements, removeOwnStatement, reopenOwnStatement } from "@/lib/tds/ownStatementRequests";
import { OwnStatementDialog } from "./OwnStatementDialog";
import { OwnStatementFiledDialog } from "./OwnStatementFiledDialog";
import { OwnStatementSheet } from "./OwnStatementSheet";

export function OwnStatementsTab({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayRecord = can("tds", "compute"), mayReopen = can("tds", "approve");
  const [answer, setAnswer] = useState<OwnStatements | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<OwnStatement | "new" | null>(null);
  const [filing, setFiling] = useState<OwnStatement | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try { setAnswer(await readOwnStatements(clientId)); }
    catch (e) { setError(failureSentence(e, "These statements could not be read.")); }
  }, [clientId]);
  useEffect(() => { load(); }, [load]);

  async function takeOut(s: OwnStatement) {
    if (!(await confirmDialog({ title: "Take this payment out?", message: `The ${s.prepared.label.toLowerCase()} of ${formatDate(s.event_on)} and what was worked out for it are removed.`, confirmLabel: "Take out", danger: true }))) return;
    setRefused(null);
    try { await removeOwnStatement(clientId, s.id); toast({ title: "Taken out." }); await load(); }
    catch (e) { setRefused(failureSentence(e, "It was not taken out.")); }
  }

  async function reopen(s: OwnStatement) {
    if (!(await confirmDialog({ title: "Reopen this statement?", confirmLabel: "Reopen",
      message: `It becomes a draft again and acknowledgement ${s.acknowledgement_no} is taken off. Do this only if what was recorded is wrong. The calendar still shows the month as filed until it is reopened there.` }))) return;
    setRefused(null);
    try { await reopenOwnStatement(clientId, s.id); toast({ title: "Reopened." }); await load(); }
    catch (e) { setRefused(failureSentence(e, "It was not reopened.")); }
  }

  if (error) return <Callout tone="problem" title="These statements could not be read">{error} <Button variant="outline" size="sm" onClick={load}>Try again</Button></Callout>;
  if (!answer) return <TableSkeleton rows={4} cols={6} />;
  const shown = answer.statements.find((s) => s.id === open) ?? null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-3xl text-sm text-ps-body">
          Tax on these payments is not on the quarterly statement and needs no TAN. The client files and pays each one on the income-tax portal. Nothing is filed from here.
        </p>
        {mayRecord && answer.statements.length > 0 && <Button size="sm" onClick={() => setEditing("new")}>Record a payment</Button>}
      </div>
      {refused && <Callout tone="problem">{refused}</Callout>}
      {answer.statements.length === 0 ? (
        <EmptyState title="No such payment recorded" description="Property bought, rent over ₹50,000 a month, over ₹50 lakh in a year to one contractor or professional, and crypto bought."
          action={<EmptyStateActions><EmptyStateAction label="Record a payment" requires={["tds", "compute"]} onClick={() => setEditing("new")} /></EmptyStateActions>} />
      ) : (
        <div className="ps-table-scroll rounded-lg border border-ps-border bg-white">
          <table className="w-full text-sm">
            <thead><tr className="bg-ps-bg text-left text-xs text-ps-label">
              <th className="px-3 py-2">Payment</th><th className="px-3 py-2">On</th><th className="px-3 py-2">Form</th><th className="px-3 py-2 text-right">Tax</th><th className="px-3 py-2">Due</th>
              <th className="px-3 py-2">State</th><th className="px-3 py-2"><span className="sr-only">Actions</span></th>
            </tr></thead>
            <tbody>{answer.statements.map((s) => {
              const p = s.prepared, who = s.payees.map((x) => String(x.name ?? "")).join(", ");
              return (
                <tr key={s.id} className="border-t border-ps-border align-top">
                  <td className="px-3 py-2"><span className="font-medium text-ps-ink">{who}</span><span className="block text-xs text-ps-label">{p.label}</span></td>
                  <td className="whitespace-nowrap px-3 py-2">{formatDate(s.event_on)}</td>
                  <td className="whitespace-nowrap px-3 py-2">{p.refused ? "Not this way" : p.form}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{p.tax_paise === null ? "Not worked out" : formatPaise(p.tax_paise)}</td>
                  <td className="whitespace-nowrap px-3 py-2">{formatDate(p.due_date)}</td>
                  <td className="px-3 py-2">{s.status === "filed" ? <Badge variant="outline">Filed {formatDate(s.filed_on)}</Badge> : <Badge variant="outline">{p.asks.length ? `${p.asks.length} to answer` : "Draft"}</Badge>}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-right">
                    <Button variant="ghost" size="sm" aria-expanded={open === s.id} aria-label={`${open === s.id ? "Close" : "Open"} the statement for ${who}`} onClick={() => setOpen(open === s.id ? null : s.id)}>{open === s.id ? "Close" : "Open"}</Button>
                    {mayRecord && s.status === "draft" && <>
                      <Button variant="ghost" size="sm" aria-label={`Change the statement for ${who}`} onClick={() => setEditing(s)}>Change</Button>
                      <Button variant="ghost" size="sm" aria-label={`Take out the statement for ${who}`} onClick={() => takeOut(s)}>Take out</Button>
                    </>}
                    {mayReopen && s.status === "filed" && <Button variant="ghost" size="sm" aria-label={`Reopen the statement for ${who}`} onClick={() => reopen(s)}>Reopen</Button>}
                  </td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      )}
      {shown && <OwnStatementSheet statement={shown} mayRecord={mayRecord} onFiled={() => setFiling(shown)} />}
      {editing && <OwnStatementDialog clientId={clientId} row={editing === "new" ? null : editing} personOrHuf={answer.is_a_person_or_huf} onClose={() => setEditing(null)}
        onSaved={(kept) => { setEditing(null); setOpen(kept.id); toast({ title: "Saved and worked out." }); load(); }} />}
      {filing && <OwnStatementFiledDialog clientId={clientId} statement={filing} onClose={() => setFiling(null)}
        onSaved={(said) => { setFiling(null); toast({ title: "Recorded as filed.", description: said ?? undefined }); load(); }} />}
    </div>
  );
}
