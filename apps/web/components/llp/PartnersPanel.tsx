"use client";

/** An LLP's partners and its own number with the Registrar (POST-A-614): Form 11 is read from here, and so is the contribution on Form 8. */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Field, Input } from "@/components/ui/field";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { EmptyState } from "@/components/ui/states";
import { TableSkeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { usePermissions } from "@/lib/auth/AuthContext";
import { objectWithLists } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";
import { LLP, readLlp, saveLlp, type LlpPartner, type PartnersAnswer } from "@/lib/llp/llpAnnual";
import { PartnerDialog } from "./PartnerDialog";
import type { Body } from "@/lib/api/contract";

export function PartnersPanel({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("mca", "write");
  const [answer, setAnswer] = useState<PartnersAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<LlpPartner | "new" | null>(null);
  const [llpin, setLlpin] = useState("");
  const [saving, setSaving] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const got = objectWithLists<PartnersAnswer>(await readLlp(LLP.partners(clientId)), "partners");
      if (!got) throw new Error("The partners came back in a shape this screen cannot read.");
      setAnswer(got); setLlpin(got.llpin ?? "");
    } catch (e) { setError(e instanceof Error ? e.message : "The partners could not be read."); }
  }, [clientId]);
  useEffect(() => { load(); }, [load]);

  async function keepNumber() {
    setSaving(true); setRefused(null);
    try { await saveLlp(LLP.llpin(clientId), "PUT", { llpin: llpin.trim() || null } satisfies Body<"PUT /api/llp/{client_id}/llpin">); toast({ title: "LLPIN saved." }); await load(); }
    catch (e) { setRefused(e instanceof Error ? e.message : "That did not save."); }
    finally { setSaving(false); }
  }

  async function takeOut(p: LlpPartner) {
    if (!(await confirmDialog({ title: `Take out ${p.name}?`, message: "Do this only for a partner recorded by mistake. For one who left, choose Change and give the day they left: they stay on that year's Form 11.",
      confirmLabel: "Take out", danger: true }))) return;
    setRefused(null);
    try { await saveLlp(LLP.partner(clientId, p.id), "DELETE"); toast({ title: `${p.name} taken out.` }); await load(); }
    catch (e) { setRefused(e instanceof Error ? e.message : "That did not go through."); }
  }

  if (error) return <Callout tone="problem" title="The partners could not be read">{error} <Button variant="outline" size="sm" onClick={load}>Try again</Button></Callout>;
  if (!answer) return <TableSkeleton rows={4} cols={6} />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex items-end gap-2">
          <Field label="LLPIN" className="w-48"><Input value={llpin} disabled={!mayWrite} onChange={(e) => setLlpin(e.target.value)} /></Field>
          {mayWrite && llpin.trim().toUpperCase() !== (answer.llpin ?? "") && <Button size="sm" variant="outline" disabled={saving} onClick={keepNumber}>{saving ? "Saving…" : "Save"}</Button>}
        </div>
        {mayWrite && answer.partners.length > 0 && <Button size="sm" onClick={() => setEditing("new")}>Add a partner</Button>}
      </div>
      {refused && <Callout tone="problem">{refused}</Callout>}
      {answer.partners.length === 0 ? (
        <EmptyState title="No partners recorded" description="Form 11 is filled from the partners, and Form 8 takes the contribution received from them."
          action={<EmptyStateActions><EmptyStateAction label="Add a partner" requires={["mca", "write"]} onClick={() => setEditing("new")} /></EmptyStateActions>} />
      ) : (
        <div className="ps-table-scroll rounded-lg border border-ps-border bg-white">
          <table className="w-full text-sm">
            <thead><tr className="bg-ps-bg text-left text-xs text-ps-label">
              <th className="px-3 py-2">Partner</th><th className="px-3 py-2">Number</th><th className="px-3 py-2">From</th><th className="px-3 py-2">Left</th>
              <th className="px-3 py-2 text-right">Agreed</th><th className="px-3 py-2 text-right">Received</th><th className="px-3 py-2"><span className="sr-only">Actions</span></th>
            </tr></thead>
            <tbody>{answer.partners.map((p) => (
              <tr key={p.id} className="border-t border-ps-border">
                <td className="px-3 py-2"><span className="font-medium text-ps-ink">{p.name}</span>{p.designated && <span className="block text-xs text-ps-label">Designated partner</span>}</td>
                <td className="px-3 py-2">{p.identifier ? `${p.identifier_kind} ${p.identifier}` : "Not recorded"}</td>
                <td className="px-3 py-2">{formatDate(p.appointed_on)}</td>
                <td className="px-3 py-2">{formatDate(p.ceased_on)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatPaise(p.obligation_paise)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatPaise(p.received_paise)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right">{mayWrite && <>
                  <Button variant="ghost" size="sm" aria-label={`Change ${p.name}`} onClick={() => setEditing(p)}>Change</Button>
                  <Button variant="ghost" size="sm" aria-label={`Take out ${p.name}`} onClick={() => takeOut(p)}>Take out</Button>
                </>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {editing && <PartnerDialog clientId={clientId} partner={editing === "new" ? null : editing} onClose={() => setEditing(null)}
        onSaved={(name) => { setEditing(null); toast({ title: `${name} saved.` }); load(); }} />}
    </div>
  );
}
