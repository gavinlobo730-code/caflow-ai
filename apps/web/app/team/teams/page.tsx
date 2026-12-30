"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, UsersRound } from "lucide-react";
import { api, type ApiResp, type ClientSummary } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { readTeams, type StaffPerson, type StaffTeam, type TeamsAnswer } from "@/lib/team/staffTeams";
import { TeamCard } from "@/components/team/TeamCard";
import { TeamDialog } from "@/components/team/TeamDialogs";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { PageHeader } from "@/components/ui/page-header";
import { SectionPlaceholder, pageFrameClass } from "@/components/ui/page-frame";
import { EmptyState } from "@/components/ui/states";

/**
 * TEAMS (POST-B-043, the owner's decision of 1-12-2026). A team has clients, and whoever is in it has them for as long as they are and it does. Whoever may change client assignments makes a
 * team, says who leads it and who is in it; the Manager who leads one gives it, or one person in it, clients of their own list. The server decides each of these; this shows its answer.
 */
export default function TeamsPage() {
  const [answer, setAnswer] = useState<TeamsAnswer | null>(null);
  const teams = answer?.teams ?? [];
  const [people, setPeople] = useState<StaffPerson[]>([]);
  const [clients, setClients] = useState<ClientSummary[] | null>(null);
  const [editing, setEditing] = useState<StaffTeam | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const read = useCallback(async () => {
    try {
      const res = await api.staffTeams.list();
      const got = res.success ? readTeams(res.data) : null;
      if (!got) throw new Error(res.error ?? "The teams could not be read.");
      setAnswer(got);
      setError(null);
      return got;
    } catch (e) {
      setError(failureSentence(e, "The teams could not be read.", "read"));
      return null;
    }
  }, []);

  useEffect(() => {
    void (async () => {
      const got = await read();
      if (!got) return;
      // The lists the two forms choose from, and only for somebody who has a form: the firm's people to make a team, and the clients this person may give.
      try {
        if (got.mayMakeTeams) {
          const team = await (api.team.list() as Promise<ApiResp<{ team: StaffPerson[] }>>);
          setPeople(arrayOrEmpty<StaffPerson>(objectOrNull<{ team: unknown }>(team.data)?.team));
        }
        if (got.mayMakeTeams || got.teams.some((t) => t.may.give)) setClients((await api.clients.list()).data?.clients ?? []);
      } catch (e) {
        setError(failureSentence(e, "The lists the forms choose from could not be read.", "read"));
      }
    })();
  }, [read]);

  const saved = async () => { setEditing(null); await read(); };

  return (
    <div className={pageFrameClass("data")}>
      <PageHeader icon={<UsersRound size={18} className="text-brand" />} title="Teams" className="mb-4"
        subtitle="A team has clients, and whoever is in the team has them too. Whoever leads a team can give it, or one person in it, clients from their own list."
        actions={answer?.mayMakeTeams ? <Button size="sm" onClick={() => setEditing("new")}><Plus size={14} /> New team</Button> : undefined} />
      {error && <p role="alert" className="mb-3 text-xs text-state-problem">{error}</p>}
      {!answer && !error && <SectionPlaceholder label="Loading the teams" shape="table" cols={4} />}
      {answer && teams.length === 0 && (
        <EmptyState icon={<UsersRound size={32} />} title={answer.mayMakeTeams ? "No team yet" : "You are not in a team"}
          description={answer.mayMakeTeams
            ? "Put people who share clients in a team, and give the team the clients once instead of to each person."
            : "Somebody who may change client assignments makes the teams. The clients assigned to you are on the Clients page."}
          action={<EmptyStateActions><EmptyStateAction label="New team" requires={["assignment", "write"]} onClick={() => setEditing("new")} /></EmptyStateActions>} />
      )}
      <div className="space-y-4">
        {teams.map((t) => <TeamCard key={t.id} team={t} clients={clients} onChange={() => setEditing(t)} onChanged={async () => { await read(); }} />)}
      </div>
      {editing && <TeamDialog team={editing === "new" ? null : editing} people={people} onClose={() => setEditing(null)} onSaved={saved} />}
    </div>
  );
}
