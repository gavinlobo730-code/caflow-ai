"use client";

import { useState } from "react";
import { api, type ClientSummary } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { nameOfPerson, whoMayBeIn, whoMayLead, type StaffPerson, type StaffTeam, type TeamAccess, type TeamClient } from "@/lib/team/staffTeams";
import { AccessChoice } from "@/components/clients/AskForClient";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";

/** A team's name, who leads it and who is in it, saved whole. A Manager who leads a team is in it, so their tick is on and stays on. */
export function TeamDialog({ team, people, onClose, onSaved }: { team: StaffTeam | null; people: StaffPerson[]; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(team?.name ?? "");
  const [ledBy, setLedBy] = useState(team?.lead?.id ?? "");
  const [members, setMembers] = useState<Set<string>>(new Set((team?.members ?? []).map((m) => m.id)));
  const [error, setError] = useState<string | null>(null);
  const { flight, pending } = useSingleFlight();
  const canBeIn = whoMayBeIn(people);

  async function save() {
    if (!name.trim()) { setError("Give the team a name."); return; }
    setError(null);
    const body = { name: name.trim(), led_by: ledBy || null, member_ids: canBeIn.filter((p) => members.has(p.id)).map((p) => p.id) };
    try {
      const res = team ? await api.staffTeams.change(team.id, body) : await api.staffTeams.create(body);
      if (!res.success) throw new Error(res.error ?? "The team was not saved.");
      onSaved();
    } catch (e) {
      setError(failureSentence(e, "The team was not saved."));
    }
  }

  function tick(id: string) {
    setMembers((now) => { const next = new Set(now); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  }

  return (
    <Modal title={team ? `Change ${team.name}` : "New team"} maxWidthClass="max-w-md" onClose={() => { if (!pending) onClose(); }}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={pending}>Cancel</Button>
          <Button size="sm" flight={flight} onClick={save}>{team ? "Save" : "Make the team"}</Button>
        </div>
      }>
      <div className="space-y-3 text-sm">
        <Field label="Name"><Input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Led by">
          <Select value={ledBy} onChange={(e) => setLedBy(e.target.value)}>
            <option value="">Nobody</option>
            {whoMayLead(people).map((p) => <option key={p.id} value={p.id}>{nameOfPerson(p)}, {p.role}</option>)}
          </Select>
        </Field>
        <p className="text-xs text-ps-hint">Whoever leads a team can give it, or one person in it, clients from their own list, for no longer than they have them.</p>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ps-label">In the team</legend>
          {canBeIn.length === 0 && <p className="text-xs text-ps-hint">There is nobody to add yet. Invite people from the Team page first.</p>}
          <div className="max-h-56 space-y-1 overflow-y-auto">
            {canBeIn.map((p) => {
              const leads = p.id === ledBy;
              return (
                <label key={p.id} className="flex items-center gap-2 text-sm text-ps-body">
                  <input type="checkbox" checked={leads || members.has(p.id)} disabled={leads} onChange={() => tick(p.id)} />
                  {nameOfPerson(p)} <span className="text-xs text-ps-hint">{leads ? "leads it" : p.role}</span>
                </label>
              );
            })}
          </div>
        </fieldset>
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

/** Give a team, or one person in it, a client: to work on or to look at, until a day or for good. What was given is given again on other terms by the same form. */
export function GiveTeamClient({ team, clients, given, onClose, onGiven }: {
  team: StaffTeam; clients: ClientSummary[] | null; given: TeamClient | null; onClose: () => void; onGiven: () => void;
}) {
  const [clientId, setClientId] = useState(given?.client_id ?? "");
  const [to, setTo] = useState(given?.to?.id ?? "");
  const [access, setAccess] = useState<TeamAccess>(given?.access ?? "full");
  const [until, setUntil] = useState(given && !given.ended ? given.ends_on ?? "" : "");
  const [error, setError] = useState<string | null>(null);
  const { flight, pending } = useSingleFlight();
  const dates = useDateProblems();

  async function give() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!clientId) { setError("Choose the client to give."); return; }
    setError(null);
    try {
      const res = await api.staffTeams.giveClient(team.id, { client_id: clientId, access, ends_on: until || null, user_id: to || null });
      if (!res.success) throw new Error(res.error ?? "The client was not given.");
      onGiven();
    } catch (e) {
      setError(failureSentence(e, "The client was not given."));
    }
  }

  return (
    <Modal title={given ? `Change ${given.client_name}` : `Give ${team.name} a client`} maxWidthClass="max-w-md" onClose={() => { if (!pending) onClose(); }}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={pending}>Cancel</Button>
          <Button size="sm" flight={flight} onClick={give} disabled={!given && !clients}>{given && !given.ended ? "Save" : "Give the client"}</Button>
        </div>
      }>
      <div className="space-y-3 text-sm">
        {given ? <p className="text-xs text-ps-body">{given.to ? `For ${given.to.name}, in ${team.name}.` : `For everybody in ${team.name}.`}</p> : (
          <>
            <div>
              <span className="mb-1 block text-xs font-medium text-ps-label">Client</span>
              <ClientLookup clients={clients ?? []} value={clientId} onChange={setClientId} ariaLabel="Client" disabled={!clients} />
            </div>
            <Field label="Who gets it">
              <Select value={to} onChange={(e) => setTo(e.target.value)}>
                <option value="">Everybody in the team</option>
                {team.members.filter((m) => m.is_active).map((m) => <option key={m.id} value={m.id}>Only {m.name}</option>)}
              </Select>
            </Field>
          </>
        )}
        <AccessChoice name="team-access" value={access} onChange={setAccess} />
        <label className="block text-xs font-medium text-ps-label">Last day (leave empty for no end)
          <DateInput className="py-1.5 w-auto" id="team-client-until" aria-label="Last day" value={until} anchor={todayIstISO()} notBefore={todayIstISO()} onChange={(v) => setUntil(v)} onStateChange={dates.watch("until", "Last day")} />
        </label>
        <p className="text-xs text-ps-hint">A person who has this client by an assignment of their own keeps it as that says, to work on or only to look at.</p>
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
