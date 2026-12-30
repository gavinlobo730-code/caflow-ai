"use client";

/**
 * Customer groups that share one price list (POST-B-205): dealers, retailers, one chain's branches.
 *
 * Which list a rate comes from is the server's (`domain/sales/price_list.list_that_applies`): a customer's own list decides wherever it has one,
 * and its group's answers only for a customer with none. This keeps the groups; the panel around it owns the lists and the customers.
 */
import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { api, type CustomerGroup, type PriceList } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select } from "@/components/ui/field";

type Answer = { success: boolean; error?: string | null };

export function CustomerGroups({ clientId, groups, lists, members, busy: panelBusy, reload }: {
  clientId: string;
  groups: CustomerGroup[];
  lists: PriceList[];
  /** How many customers are in each group, by its id. */
  members: ReadonlyMap<string, number>;
  /** The panel is saving something of its own. */
  busy: boolean;
  reload: () => Promise<void>;
}) {
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);

  const busy = panelBusy || saving;
  async function save(failure: string, write: () => Promise<Answer>, then?: () => void) {
    setSaving(true);
    setProblem(null);
    try {
      const r = await write();
      if (!r.success) throw new Error(r.error || failure);
      then?.();
      await reload();
    } catch (e) {
      setProblem(failureSentence(e, failure));
    } finally {
      setSaving(false);
    }
  }
  const create = () => save("The group was not created.", () => api.priceLists.createGroup(clientId, name), () => setName(""));
  const change = (g: CustomerGroup, body: { name?: string; price_list_id?: string | null }) =>
    save("The group was not changed.", () => api.priceLists.updateGroup(g.id, clientId, body), () => setRenaming(null));
  async function remove(g: CustomerGroup) {
    const n = members.get(g.id) ?? 0;
    const agreed = await confirmDialog({
      title: `Delete the group ${g.name}?`,
      message: n === 0 ? "No customer is in it." : `${n} customer${n === 1 ? " is" : "s are"} in it. They stay, in no group, and those with no price list of their own go back to the catalogue rate.`,
      confirmLabel: "Delete group",
      danger: true,
    });
    if (!agreed) return;
    await save("The group was not deleted.", () => api.priceLists.deleteGroup(g.id, clientId));
  }

  return (
    <div>
      <h3 className="text-xs font-semibold text-ps-ink">Customer groups</h3>
      <p className="mt-0.5 max-w-3xl text-xs text-ps-label">
        Customers in a group use the group&apos;s price list. A customer with a list of its own keeps using that one.
      </p>
      {problem && <Callout tone="problem" className="mt-2">{problem}</Callout>}
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="text-2xs text-ps-label">
          New group
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Dealers" size="sm" className="mt-0.5 block w-56 px-2 py-1" />
        </label>
        <Button size="sm" variant="outline" className="gap-1.5 text-xs" onClick={create} disabled={busy || !name.trim()}><Plus size={12} aria-hidden /> Create group</Button>
      </div>
      {groups.length > 0 && (
        <ul className="mt-2 divide-y divide-ps-border rounded border border-ps-border">
          {groups.map((g) => (
            <li key={g.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-xs">
              {renaming?.id === g.id ? (
                <>
                  <Input value={renaming.name} aria-label={`New name for ${g.name}`} onChange={(e) => setRenaming({ id: g.id, name: e.target.value })} size="sm" className="w-44 px-2 py-1" />
                  <Button size="sm" variant="outline" className="text-xs" onClick={() => change(g, { name: renaming.name })} disabled={busy || !renaming.name.trim()}>Save name</Button>
                  <Button size="sm" variant="ghost" className="text-xs" onClick={() => setRenaming(null)}>Cancel</Button>
                </>
              ) : (
                <>
                  <span className="min-w-40 font-medium text-ps-ink">{g.name}</span>
                  <Button size="sm" variant="ghost" className="text-xs" onClick={() => setRenaming({ id: g.id, name: g.name })} disabled={busy} aria-label={`Rename ${g.name}`}>Rename</Button>
                </>
              )}
              <span className="text-ps-hint">{members.get(g.id) ?? 0} customer{members.get(g.id) === 1 ? "" : "s"}</span>
              <label className="ml-auto flex items-center gap-1.5 text-2xs text-ps-label max-sm:ml-0">
                Price list
                <Select value={g.price_list_id ?? ""} disabled={busy} aria-label={`Price list for the group ${g.name}`} size="sm" className="pl-2 py-1 w-auto"
                  onChange={(e) => void change(g, { price_list_id: e.target.value || null })}>
                  <option value="">None</option>
                  {lists.filter((l) => l.is_active || l.id === g.price_list_id).map((l) => (
                    <option key={l.id} value={l.id} disabled={!l.is_active}>{l.name}{l.is_active ? "" : " (archived)"}</option>
                  ))}
                </Select>
              </label>
              <Button size="sm" variant="ghost" className="text-xs" onClick={() => remove(g)} disabled={busy} aria-label={`Delete the group ${g.name}`}><Trash2 size={12} aria-hidden /></Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
