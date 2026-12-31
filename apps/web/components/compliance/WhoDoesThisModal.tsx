"use client";

/**
 * Who prepares, reviews and approves an obligation, or several at once (POST-A-162). The columns were shown on Deadlines and named in the nightly reminders and
 * nothing on a screen could fill them, so every row read "Not assigned". The server refuses a person who is not of the firm or cannot open the client, in words.
 * For several rows a role nobody touched is left as each row has it.
 */
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { getTeamMembers } from "@/lib/data/tasks";
import type { ComplianceEntry } from "@/lib/data/compliance";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import { offeredPeople } from "@/lib/team/people";
import type { FirmUser } from "@/lib/types";

const ROLES = [["preparer_id", "Preparer"], ["reviewer_id", "Reviewer"], ["approver_id", "Approver"]] as const;
type Role = (typeof ROLES)[number][0];

/** Null when it was saved, and the reason when it was not: one refusal never stops the rest. */
async function assignOne(id: string, chosen: Partial<Record<Role, string | null>>): Promise<string | null> {
  try {
    const res = await api.complianceOps.assign(id, chosen);
    return res.success ? null : res.error || "One was not saved.";
  } catch (e) { return e instanceof Error ? e.message : "One was not saved."; }
}

export function WhoDoesThisModal({ records, label, onSaved, onClose }: { records: ComplianceEntry[]; label: string; onSaved: () => void; onClose: () => void }) {
  const one = records.length === 1 ? records[0] : null;
  const [people, setPeople] = useState<FirmUser[] | null>(null);
  const [unread, setUnread] = useState(false);
  const [chosen, setChosen] = useState<Partial<Record<Role, string | null>>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const busy = useRef(false);

  useEffect(() => {
    let live = true;
    getTeamMembers().then((p) => { if (live) setPeople(p); }).catch(() => { if (live) { setPeople([]); setUnread(true); } });
    return () => { live = false; };
  }, []);

  async function save() {
    if (busy.current) return;
    if (Object.keys(chosen).length === 0) { setError("Choose who does it first."); return; }
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      const answers = await mapWithConcurrency(records, 4, (r) => assignOne(r.id, chosen));
      const refused = answers.filter((x): x is string => x !== null);
      if (refused.length === 0) { onSaved(); return; }
      setError(`${records.length > 1 ? `${refused.length} of ${records.length} were not saved. ` : ""}${[...new Set(refused)].join(" ")}`);
    } finally { busy.current = false; setSaving(false); }
  }

  return (
    <Modal title="Who does this" note={label} maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}>
      <div className="space-y-3 text-xs">
        {error && <Callout tone="problem">{error}</Callout>}
        {unread && <Callout tone="attention">The team could not be read, so nobody can be chosen. Close this and open it again.</Callout>}
        {ROLES.map(([role, name]) => {
          const held = chosen[role] !== undefined ? chosen[role] : one?.[role] ?? null;
          return (
            <div key={role}>
              <span className="mb-1 block text-ps-label">{name}</span>
              <EntityLookup<FirmUser>
                items={offeredPeople(people ?? [], held)}
                value={held ?? ""}
                onChange={(id) => setChosen((c) => ({ ...c, [role]: id || null }))}
                getId={(m) => m.id}
                getLabel={(m) => m.full_name ?? m.email ?? "—"}
                getSecondary={(m) => (m.full_name ? m.email : undefined)}
                getSearchFields={(m) => [m.full_name ?? "", m.email ?? ""]}
                clearable
                placeholder={one || chosen[role] === null ? "Not assigned" : "Leave as it is"}
                searchPlaceholder="Search team member…"
                ariaLabel={name}
              />
            </div>
          );
        })}
        <p className="text-3xs text-ps-hint">Reminders before the due date go to the people named here. Each must be able to open the client.</p>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" size="sm" onClick={onClose} disabled={saving}>Cancel</Button>
        <Button size="sm" onClick={save} disabled={saving || !people}>{saving ? "Saving…" : "Save"}</Button>
      </div>
    </Modal>
  );
}
