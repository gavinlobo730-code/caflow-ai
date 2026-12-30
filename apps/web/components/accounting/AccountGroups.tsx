"use client";

/**
 * THE CLIENT'S OWN GROUPS OF ACCOUNTS (POST-B-189): made here, one under another to any depth, and the accounts put in them. Where a group may go and what it may hold are the server's rules, said in
 * its words. The trial balance, the profit and loss and the balance sheet can then be read by group. No account and no entry changes.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { ErrorState } from "@/components/ui/states";
import { Field, Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { chartGroupsApi, type AccountKind, type ChartGroup, type ChartGroups } from "@/lib/api/chartGroups";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";

const KINDS: AccountKind[] = ["Asset", "Liability", "Equity", "Revenue", "Expense"];
const NONE = "none";

export function AccountGroups({ clientId }: { clientId: string }) {
  const [held, setHeld] = useState<ChartGroups | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [form, setForm] = useState<{ id: string | null; name: string; kind: AccountKind; parent: string } | null>(null);
  const { can } = usePermissions();
  const mayWrite = can("accounting", "write");
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setUnread(null);
    try {
      const res = await chartGroupsApi.list(clientId);
      if (!res.success || !res.data) throw new Error(res.error ?? "The groups could not be read.");
      setHeld(objectWithLists<ChartGroups>(res.data, "groups", "accounts"));
    } catch (e) {
      setUnread(failureSentence(e, "The groups could not be read.", "read"));
    }
  }, [clientId]);
  useEffect(() => { setHeld(null); void load(); }, [load]);

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, done?: string) {
    setProblem(null); setSaid(null);
    try {
      const res = await send();
      if (!res.success) throw new Error(res.error ?? "That was not saved.");
      setForm(null);
      setSaid(done ?? null);
      await load();
    } catch (e) {
      setProblem(failureSentence(e, "That was not saved.", "write"));
    }
  }

  if (unread) return <ErrorState message={unread} onRetry={() => void load()} />;
  if (!held) return <LoadingRegion label="Reading the groups"><SkeletonText lines={6} /></LoadingRegion>;
  const groups = held.groups ?? [];
  const kindWord = (kind: AccountKind) => held.kinds?.[kind] ?? kind;

  async function remove(g: ChartGroup) {
    const up = groups.find((o) => o.id === g.parent_id)?.name;
    if (!(await confirmDialog({ title: `Remove the group ${g.name}?`, message: `What is in it goes ${up ? `to ${up}` : "to no group"}. No account and no entry is touched.`, confirmLabel: "Remove" }))) return;
    await write(() => chartGroupsApi.remove(clientId, g.id));
  }

  return (
    <div className="mx-auto max-w-ps-data space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-ps-label">Put the accounts in groups of your own, one group under another as deep as you need. The trial balance, profit and loss and balance sheet can then be read by group.</p>
        {mayWrite && (
          <div className="flex flex-wrap gap-2">
            {held.from_headings > 0 && (
              <Button size="sm" variant="outline" flight={flight} onClick={() => write(() => chartGroupsApi.fromHeadings(clientId), "The accounts with a heading on the chart are in groups of that name. Move or rename any of them.")}>
                Start from the chart&apos;s own headings ({held.from_headings})
              </Button>
            )}
            <Button size="sm" onClick={() => { setProblem(null); setForm({ id: null, name: "", kind: "Asset", parent: "" }); }}>New group</Button>
          </div>
        )}
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {said && <p role="status" className="text-xs text-state-ready">{said}</p>}
      {form && (
        <fieldset className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
          <legend className="px-1 text-2xs font-semibold text-ps-ink">{form.id ? "Rename or move the group" : "New group"}</legend>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <Field label="Name"><Input size="sm" value={form.name} maxLength={120} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label="It holds">
              <Select size="sm" value={form.kind} disabled={form.id !== null} onChange={(e) => setForm({ ...form, kind: e.target.value as AccountKind, parent: "" })}>
                {KINDS.map((k) => <option key={k} value={k}>{kindWord(k)}</option>)}
              </Select>
            </Field>
            <Field label="Under">
              <Select size="sm" value={form.parent} onChange={(e) => setForm({ ...form, parent: e.target.value })}>
                <option value="">Nothing: it is at the top</option>
                {groups.filter((g) => g.kind === form.kind && g.id !== form.id).map((g) => <option key={g.id} value={g.id}>{`${"\u00a0\u00a0".repeat(g.depth)}${g.name}`}</option>)}
              </Select>
            </Field>
          </div>
          <div className="flex items-center gap-3">
            <Button size="sm" flight={flight} disabled={!form.name.trim()} onClick={() => write(() => form.id
              ? chartGroupsApi.change(form.id, { client_id: clientId, name: form.name, parent_id: form.parent || null })
              : chartGroupsApi.add({ client_id: clientId, name: form.name, kind: form.kind, parent_id: form.parent || null }))}>Save</Button>
            <button type="button" onClick={() => setForm(null)} className="text-2xs text-ps-body hover:underline">Cancel</button>
          </div>
        </fieldset>
      )}
      {groups.length === 0 && !form && <p className="rounded-xl border border-ps-border bg-white p-4 text-xs text-ps-label shadow-sm">There are no groups yet.</p>}
      {groups.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
          <table className="w-full min-w-[520px] text-xs">
            <thead>
              <tr className="bg-ps-bg text-3xs uppercase tracking-wide text-ps-label">
                <th className="px-4 py-2 text-left font-medium">Group</th><th className="px-4 py-2 text-left font-medium">Holds</th><th className="px-4 py-2 text-right font-medium">Accounts in it</th>
                <th className="px-4 py-2" aria-label="Change the group" />
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g.id} className="border-t border-ps-border">
                  <td className="px-4 py-2 text-ps-ink" style={{ paddingLeft: `${16 + g.depth * 18}px` }}>{g.name}</td>
                  <td className="px-4 py-2 text-ps-label">{kindWord(g.kind)}</td>
                  <td className="px-4 py-2 text-right tabular-nums text-ps-body">{g.accounts}</td>
                  <td className="whitespace-nowrap px-4 py-2 text-right">
                    {mayWrite && (
                      <span className="inline-flex gap-3">
                        <button type="button" className="text-2xs text-link hover:underline" aria-label={`Add a group under ${g.name}`} onClick={() => setForm({ id: null, name: "", kind: g.kind, parent: g.id })}>Add under it</button>
                        <button type="button" className="text-2xs text-link hover:underline" aria-label={`Rename or move ${g.name}`} onClick={() => setForm({ id: g.id, name: g.name, kind: g.kind, parent: g.parent_id ?? "" })}>Rename or move</button>
                        <Button variant="plain" size="none" flight={flight} aria-label={`Remove ${g.name}`} onClick={() => remove(g)} className="text-2xs text-state-problem hover:underline">Remove</Button>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <AccountsToPlace held={held} groups={groups} kindWord={kindWord} mayWrite={mayWrite}
        onPut={(ids, group) => write(() => chartGroupsApi.put({ client_id: clientId, account_ids: ids, group_id: group }))} />
    </div>
  );
}

function AccountsToPlace({ held, groups, kindWord, mayWrite, onPut }: {
  held: ChartGroups; groups: ChartGroup[]; kindWord: (kind: AccountKind) => string; mayWrite: boolean; onPut: (ids: string[], group: string | null) => Promise<void>;
}) {
  const [kind, setKind] = useState<AccountKind>("Asset");
  const [where, setWhere] = useState("");
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [into, setInto] = useState("");
  const { flight } = useSingleFlight();
  const nameOf = useMemo(() => new Map(groups.map((g) => [g.id, g.name])), [groups]);
  const shown = (held.accounts ?? []).filter((a) => a.kind === kind && (where === "" || (where === NONE ? !a.group_id : a.group_id === where))
    && `${a.account_code ?? ""} ${a.account_name}`.toLowerCase().includes(query.trim().toLowerCase()));
  // Only what is on the screen is moved: a tick on an account the filter has since hidden is not acted on.
  const going = shown.filter((a) => picked.has(a.id)).map((a) => a.id);
  const all = shown.length > 0 && going.length === shown.length;
  const ofKind = groups.filter((g) => g.kind === kind);

  return (
    <section aria-label="Accounts in the groups" className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Accounts that are">
          <Select size="sm" value={kind} onChange={(e) => { setKind(e.target.value as AccountKind); setWhere(""); setInto(""); setPicked(new Set()); }}>{KINDS.map((k) => <option key={k} value={k}>{kindWord(k)}</option>)}</Select>
        </Field>
        <Field label="Now in">
          <Select size="sm" value={where} onChange={(e) => setWhere(e.target.value)}>
            <option value="">Any group or none</option><option value={NONE}>No group</option>
            {ofKind.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </Select>
        </Field>
        <Field label="Search"><Input size="sm" type="search" value={query} placeholder="Code or name" onChange={(e) => setQuery(e.target.value)} /></Field>
        {mayWrite && (
          <>
            <Field label="Put the ticked accounts in">
              <Select size="sm" value={into} onChange={(e) => setInto(e.target.value)}>
                <option value="">Choose a group</option><option value={NONE}>No group</option>
                {ofKind.map((g) => <option key={g.id} value={g.id}>{`${"\u00a0\u00a0".repeat(g.depth)}${g.name}`}</option>)}
              </Select>
            </Field>
            <Button size="sm" flight={flight} disabled={going.length === 0 || !into} onClick={() => onPut(going, into === NONE ? null : into).then(() => setPicked(new Set()))}>
              Move {going.length || ""} {going.length === 1 ? "account" : "accounts"}
            </Button>
          </>
        )}
      </div>
      {shown.length === 0 && <p className="text-xs text-ps-label">No account matches.</p>}
      {shown.length > 0 && (
        <div className="max-h-96 overflow-auto">
          <table className="w-full min-w-[480px] text-xs">
            <thead>
              <tr className="bg-ps-bg text-3xs uppercase tracking-wide text-ps-label">
                {mayWrite && <th className="w-8 px-2 py-2"><input type="checkbox" aria-label="Tick every account shown" checked={all} onChange={() => setPicked(all ? new Set() : new Set(shown.map((a) => a.id)))} /></th>}
                <th className="px-2 py-2 text-left font-medium">Code</th><th className="px-2 py-2 text-left font-medium">Account</th><th className="px-2 py-2 text-left font-medium">Group</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((a) => (
                <tr key={a.id} className="border-t border-ps-border">
                  {mayWrite && (
                    <td className="px-2 py-1.5"><input type="checkbox" aria-label={`Tick ${a.account_name}`} checked={picked.has(a.id)}
                      onChange={() => setPicked((was) => { const next = new Set(was); if (next.has(a.id)) next.delete(a.id); else next.add(a.id); return next; })} /></td>
                  )}
                  <td className="px-2 py-1.5 font-mono text-ps-label">{a.account_code}</td>
                  <td className="px-2 py-1.5 text-ps-ink">{a.account_name}{a.is_active ? "" : <span className="text-ps-hint"> · switched off</span>}</td>
                  <td className="px-2 py-1.5 text-ps-body">{(a.group_id && nameOf.get(a.group_id)) || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
