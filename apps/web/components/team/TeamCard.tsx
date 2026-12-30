"use client";

import { useState } from "react";
import { api, type ClientSummary } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";
import { useList } from "@/lib/table/useList";
import { memberWords, type StaffTeam, type TeamClient } from "@/lib/team/staffTeams";
import { GiveTeamClient } from "@/components/team/TeamDialogs";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";

const until = (c: TeamClient): string => (c.ends_on === null ? "No last day" : c.ended ? `Ended ${formatDate(c.ends_on)}` : formatDate(c.ends_on));

/** One team: who leads it, who is in it and which clients it has, with what this person may do about each (the server says, `may` and `yours_to_change`). */
export function TeamCard({ team, clients, onChange, onChanged }: { team: StaffTeam; clients: ClientSummary[] | null; onChange: () => void; onChanged: () => Promise<void> }) {
  const [giving, setGiving] = useState<TeamClient | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const list = useList(team.clients, {
    client: (c) => c.client_name, who: (c) => c.to?.name ?? "Everybody in the team", access: (c) => (c.access === "read_only" ? "Only look at it" : "Work on it"),
    until: (c) => c.ends_on ?? "9999-12-31", by: (c) => c.given_by,
  });

  async function act(what: string, sure: { title: string; message: string; confirmLabel: string }, call: () => Promise<{ success: boolean; error?: string | null }>) {
    if (!(await confirmDialog(sure))) return;
    setError(null);
    try {
      const res = await call();
      if (!res.success) throw new Error(res.error ?? what);
      await onChanged();
    } catch (e) {
      setError(failureSentence(e, what));
    }
  }

  const end = () => act("The team was not ended.", {
    title: `End the team ${team.name}?`, confirmLabel: "End the team",
    message: "Everybody in it loses the clients they have only through this team. Clients a person was given themselves stay with them. This cannot be undone.",
  }, () => api.staffTeams.remove(team.id));

  const takeBack = (c: TeamClient) => act("The client was not taken back.", {
    title: `Take ${c.client_name} back?`, confirmLabel: "Take it back",
    message: c.to ? `${c.to.name} loses it at once, unless they also have it another way.` : `Everybody in ${team.name} loses it at once, unless they also have it another way.`,
  }, () => api.staffTeams.takeClientBack(team.id, c.client_id, c.to?.id ?? null));

  return (
    <section aria-label={team.name} className="rounded-xl border border-ps-border bg-white shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-ps-border px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ps-ink">{team.name}</h2>
          <p className="text-xs text-ps-label">{team.lead ? `Led by ${team.lead.name}` : "Nobody leads it"}</p>
          <p className="text-xs text-ps-hint">{memberWords(team.members)}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {team.may.give && <Button size="sm" onClick={() => setGiving("new")}>Give a client</Button>}
          {team.may.change && <Button variant="outline" size="sm" onClick={onChange} aria-label={`Change ${team.name}`}>Change</Button>}
          {team.may.change && <Button variant="outline" size="sm" onClick={end} aria-label={`End the team ${team.name}`}>End the team</Button>}
        </div>
      </div>
      {error && <p role="alert" className="px-4 pt-3 text-xs text-state-problem">{error}</p>}
      <ListSearch list={list} label="Search the clients of this team" of={team.id} />
      {team.clients.length === 0 ? (
        <p className="px-4 py-5 text-xs text-ps-hint">{team.more_clients > 0 ? "None of its clients is on your own list." : "It has no client yet."}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-ps-bg text-left text-2xs uppercase tracking-wide text-ps-label">
              <tr>
                <SortTh list={list} by="client" className="px-4 py-2 font-semibold">Client</SortTh>
                <SortTh list={list} by="who" className="px-4 py-2 font-semibold">Who has it</SortTh>
                <SortTh list={list} by="access" className="px-4 py-2 font-semibold">What for</SortTh>
                <SortTh list={list} by="until" className="px-4 py-2 font-semibold">Until</SortTh>
                <SortTh list={list} by="by" className="px-4 py-2 font-semibold">Given by</SortTh>
                <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {list.rows.map((c) => (
                <tr key={`${c.client_id}-${c.to?.id ?? "team"}`} className={`border-t border-ps-border ${c.ended ? "text-ps-hint" : "text-ps-body"}`}>
                  <td className="px-4 py-2 font-medium text-ps-ink">{c.client_name}</td>
                  <td className="px-4 py-2">{c.to ? `Only ${c.to.name}` : "Everybody in the team"}</td>
                  <td className="px-4 py-2">{c.access === "read_only" ? "Only look at it" : "Work on it"}</td>
                  <td className="whitespace-nowrap px-4 py-2">{until(c)}</td>
                  <td className="px-4 py-2">{c.given_by ?? "—"}</td>
                  <td className="whitespace-nowrap px-4 py-2 text-right">
                    {c.yours_to_change && (
                      <span className="inline-flex gap-2">
                        <Button variant="outline" size="sm" onClick={() => setGiving(c)} aria-label={`${c.ended ? "Give" : "Change"} ${c.client_name}${c.ended ? " again" : ""}`}>{c.ended ? "Give again" : "Change"}</Button>
                        <Button variant="outline" size="sm" onClick={() => takeBack(c)} aria-label={`${c.ended ? "Remove" : "Take back"} ${c.client_name}`}>{c.ended ? "Remove" : "Take back"}</Button>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
              <NoMatchRow list={list} span={6} />
            </tbody>
          </table>
        </div>
      )}
      {team.clients.length > 0 && team.more_clients > 0 && (
        <p className="border-t border-ps-border px-4 py-2 text-xs text-ps-hint">
          {team.more_clients === 1 ? "The team also has 1 client that is not on your own list." : `The team also has ${team.more_clients} clients that are not on your own list.`}
        </p>
      )}
      {giving && (
        <GiveTeamClient team={team} clients={clients} given={giving === "new" ? null : giving} onClose={() => setGiving(null)} onGiven={async () => { setGiving(null); await onChanged(); }} />
      )}
    </section>
  );
}
