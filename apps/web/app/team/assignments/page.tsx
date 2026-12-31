"use client";

import { Button } from "@/components/ui/button";
import { useState, useEffect, useCallback } from "react";
import { Link2, Search, Check, Loader2, ShieldAlert } from "lucide-react";
import { api, type ApiResp, type EndedAssignment } from "@/lib/api";
import type { ClientSummary } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { stillHaveIt } from "@/lib/team/staffTeams";
import { EndedAssignments, LastDayDialog, ThroughTeams, type ThroughTeam } from "@/components/team/ClientTerm";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { SectionPlaceholder, pageFrameClass } from "@/components/ui/page-frame";

interface Member { id: string; full_name?: string; email?: string; role?: string }
// The row shape is `ClientSummary` from lib/api — the endpoint's own type.
// The local interface this replaced declared `entity_type?: string`, and
// `clients.entity_type` is NULLABLE, so it was wrong in a way only the
// removed cast was hiding.
type Client = ClientSummary;

// Module 9.0 M3 — Client Assignment Administration.
// Partner assigns clients to staff; this controls what each user can discover,
// view, search, be notified about, and use as AI context (enforced server-side).
export default function AssignmentsPage() {
  // assignment:write is a Partner's by default and assignment:read a Manager's; either can be ticked for one member (migration 403).
  // Named after the permission rather than the role so a matrix change moves the
  // UI with it — this page is the administration surface for exactly that grant.
  const { can } = usePermissions();
  const canAssign = can("assignment", "write");

  const [members, setMembers] = useState<Member[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [selectedUser, setSelectedUser] = useState<string | null>(null);
  const [assigned, setAssigned] = useState<Set<string>>(new Set());
  // The assigned clients a Partner has made read-only for this member (POST-B-345): they read these and change nothing in them.
  const [readOnly, setReadOnly] = useState<Set<string>>(new Set());
  // The last day of each assigned client that has one, the ones that have ended, and the client whose last day is being written (POST-B-043).
  const [lastDays, setLastDays] = useState<Record<string, string>>({});
  const [ended, setEnded] = useState<EndedAssignment[]>([]);
  const [termOf, setTermOf] = useState<string | null>(null);
  // The clients they have through a team, and what is said when a client was taken from them and somebody still has it because they gave it on.
  const [throughTeams, setThroughTeams] = useState<ThroughTeam[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [t, c] = await Promise.all([
          // GET /api/team answers { team: [...], total } (routers/team.py) —
          // never `members`. Reading the wrong key left the staff list
          // permanently empty however many staff the firm had.
          api.team.list() as Promise<ApiResp<{ team: Member[] }>>,
          api.clients.list(),
        ]);
        if (!t.success) throw new Error(t.error ?? "Failed to load staff");
        const mem = arrayOrEmpty<Member>(objectOrNull<{ team: unknown }>(t.data)?.team);
        setMembers(mem.filter((m) => m.role !== "Partner")); // Partners are firm-wide; no assignment needed
        setClients(c.data?.clients ?? []);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const loadAssignments = useCallback(async (userId: string) => {
    setSelectedUser(userId);
    setAssigned(new Set());
    setReadOnly(new Set());
    setLastDays({});
    setEnded([]);
    setThroughTeams([]);
    setNotice(null);
    try {
      const r = await api.assignments.listForUser(userId);
      setAssigned(new Set(r.data?.client_ids ?? []));
      setReadOnly(new Set(r.data?.read_only_client_ids ?? []));
      setLastDays(r.data?.last_days ?? {});
      setEnded(arrayOrEmpty<EndedAssignment>(r.data?.ended));
      setThroughTeams(arrayOrEmpty<ThroughTeam>(r.data?.through_teams));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load assignments");
    }
  }, []);

  /** The client is the member's until that day, or for good: what was given again is what it was, view only included. */
  function given(clientId: string, lastDay: string | null) {
    const was = ended.find((e) => e.client_id === clientId);
    setEnded((prev) => prev.filter((e) => e.client_id !== clientId));
    setAssigned((prev) => new Set(prev).add(clientId));
    if (was?.access === "read_only") setReadOnly((prev) => new Set(prev).add(clientId));
    setLastDays((prev) => {
      const next = { ...prev };
      if (lastDay) next[clientId] = lastDay; else delete next[clientId];
      return next;
    });
  }

  const nameOf = (id: string) => clients.find((c) => c.id === id)?.client_name ?? "A client that is no longer on the list";
  const selected = members.find((m) => m.id === selectedUser);
  const memberName = selected?.full_name || selected?.email || "This member";

  async function loadThroughTeams(userId: string) {
    try {
      setThroughTeams(arrayOrEmpty<ThroughTeam>((await api.assignments.listForUser(userId)).data?.through_teams));
    } catch {
      // The sentence above the list has said they still have it; this only names it in the list, which the next choice of the person reads again.
    }
  }

  async function toggle(clientId: string) {
    if (!selectedUser || !canAssign) return;
    setBusy(clientId); setError(null); setNotice(null);
    const isAssigned = assigned.has(clientId);
    try {
      if (!isAssigned) {
        await api.assignments.create(selectedUser, clientId);
        given(clientId, null);
        return;
      }
      const gone = await api.assignments.remove(selectedUser, clientId);
      setNotice(stillHaveIt(gone.data, nameOf(clientId), memberName));
      // What their team has is theirs again now that no assignment of their own decides: read it, so the list says so.
      if (gone.data?.still_through_a_team) void loadThroughTeams(selectedUser);
      // Removing the assignment removes its access setting and its last day with it; a new assignment is full and has no end.
      for (const set of [setAssigned, setReadOnly]) set((prev) => { const next = new Set(prev); next.delete(clientId); return next; });
      setLastDays((prev) => { const next = { ...prev }; delete next[clientId]; return next; });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Update failed");
    } finally {
      setBusy(null);
    }
  }

  async function toggleReadOnly(clientId: string) {
    if (!selectedUser || !canAssign) return;
    setBusy(clientId); setError(null); setNotice(null);
    const next = readOnly.has(clientId) ? "full" : "read_only";
    try {
      const res = await api.assignments.setAccess(selectedUser, clientId, next);
      if (!res.success) throw new Error(res.error ?? "The access was not changed.");
      if (next === "read_only") setNotice(stillHaveIt(res.data, nameOf(clientId), memberName));
      setReadOnly((prev) => {
        const out = new Set(prev);
        if (next === "read_only") out.add(clientId); else out.delete(clientId);
        return out;
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "The access was not changed.");
    } finally {
      setBusy(null);
    }
  }

  const endedTerm = ended.find((e) => e.client_id === termOf);

  const shownClients = clients.filter((c) =>
    !filter || (c.client_name ?? "").toLowerCase().includes(filter.toLowerCase()));

  return (
    <div className={pageFrameClass("data")}>
      <PageHeader
        icon={<Link2 size={18} className="text-brand" />}
        title="Client Assignments"
        subtitle="Assign clients to staff. A member who is not a Partner sees and searches only the clients assigned to them, is told about only those clients, and can be newly named on a client's work only once assigned to it; work that already names them stays theirs until it is reassigned. Shared across the whole practice whatever the assignment: the people and companies register under Relationships, the DSC tracker and the leads that are not yet clients. Partners see every client and are not listed here. An assigned client can be made read-only for a member: they then read it and change nothing in it, and work on their other clients as before."
        className="mb-4"
      />

      {!canAssign && (
        <div className="flex items-center gap-2 text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 mb-4">
          <ShieldAlert size={14} /> View only. Changing assignments needs the permission to change who is assigned to which client.
        </div>
      )}
      {error && <div className="text-xs text-state-problem mb-3">{error}</div>}
      {notice && <Callout tone="attention" className="mb-3">{notice}</Callout>}

      {loading ? (
        <SectionPlaceholder label="Loading assignments" shape="table" cols={3} />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-[260px_1fr] gap-4">
          {/* Staff list */}
          <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
            <div className="px-3 py-2 border-b border-ps-border text-2xs font-semibold uppercase tracking-wide text-ps-hint">
              Staff
            </div>
            {members.length === 0 && <p className="px-3 py-4 text-xs text-ps-hint">No staff members.</p>}
            {members.map((m) => (
              <button
                key={m.id}
                onClick={() => loadAssignments(m.id)}
                className={`w-full text-left px-3 py-2.5 border-b border-ps-border transition-colors ${
                  selectedUser === m.id ? "bg-brand text-white" : "hover:bg-ps-bg"
                }`}
              >
                <p className="text-sm font-medium">{m.full_name || m.email || "—"}</p>
                <p className={`text-2xs ${selectedUser === m.id ? "text-white/90" : "text-ps-hint"}`}>{m.role}</p>
              </button>
            ))}
          </div>

          {/* Client assignment grid */}
          <div className="bg-white border border-ps-border rounded-xl shadow-sm">
            {!selectedUser ? (
              <p className="px-4 py-10 text-center text-xs text-ps-hint">Select a staff member to manage their clients.</p>
            ) : (
              <>
                <div className="flex items-center gap-2 px-3 py-2 border-b border-ps-border focus-within:ring-2 focus-within:ring-inset focus-within:ring-brand">
                  <Search size={14} className="text-ps-hint" />
                  <input aria-label="Filter clients"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                    placeholder="Filter clients…"
                    className="flex-1 text-sm outline-hidden"
                  />
                  <span className="text-2xs text-ps-hint">{assigned.size} assigned</span>
                </div>
                <ThroughTeams rows={throughTeams.filter((t) => !assigned.has(t.client_id))} nameOf={nameOf} />
                <EndedAssignments rows={ended} nameOf={nameOf} canAssign={canAssign} onGive={(row) => setTermOf(row.client_id)} />
                <div className="max-h-[60vh] overflow-y-auto">
                  {shownClients.map((c) => {
                    const on = assigned.has(c.id);
                    const ro = on && readOnly.has(c.id);
                    return (
                      <div key={c.id} className="flex flex-wrap items-center border-b border-ps-border">
                        <Button variant="plain" size="none" spinner={false}
                          disabled={!canAssign || busy === c.id}
                          onClick={() => toggle(c.id)}
                          className="flex min-w-[12rem] flex-1 items-center justify-between px-4 py-2.5 hover:bg-ps-bg disabled:opacity-60"
                        >
                          <div className="text-left">
                            <p className="text-sm text-brand">{c.client_name}</p>
                            <p className="text-2xs text-ps-hint">{c.entity_type}{c.gstin ? ` · ${c.gstin}` : ""}</p>
                          </div>
                          <span className={`flex items-center justify-center w-5 h-5 rounded border ${
                            on ? "bg-brand border-brand text-white" : "border-ps-border-strong"
                          }`}>
                            {busy === c.id ? <Loader2 size={12} className="animate-spin" /> : on ? <Check size={12} /> : null}
                          </span>
                        </Button>
                        {on && (
                          <Button variant="plain" size="none" spinner={false}
                            disabled={!canAssign || busy === c.id}
                            onClick={() => setTermOf(c.id)}
                            aria-label={`${c.client_name}: ${lastDays[c.id] ? `until ${formatDate(lastDays[c.id])}` : "no last day"}, change`}
                            className="mb-2 ml-3 shrink-0 rounded-lg border border-ps-border px-2.5 py-1 text-2xs text-ps-label hover:bg-ps-bg disabled:opacity-60 sm:mb-0"
                          >
                            {lastDays[c.id] ? `Until ${formatDate(lastDays[c.id])}` : "No last day"}
                          </Button>
                        )}
                        {on && (
                          // Read-only: the member reads this client and changes nothing in it (POST-B-345); the server refuses every change.
                          <Button variant="plain" size="none" spinner={false}
                            disabled={!canAssign || busy === c.id}
                            onClick={() => toggleReadOnly(c.id)}
                            aria-pressed={ro}
                            aria-label={`${c.client_name}: ${ro ? "read only, make full access" : "full access, make read only"}`}
                            className={`mx-3 mb-2 shrink-0 rounded-lg sm:mb-0 border px-2.5 py-1 text-2xs disabled:opacity-60 ${
                              ro ? "border-state-attention-border bg-state-attention-surface text-state-attention" : "border-ps-border text-ps-label hover:bg-ps-bg"
                            }`}
                          >
                            {ro ? "Read only" : "Full access"}
                          </Button>
                        )}
                      </div>
                    );
                  })}
                  {shownClients.length === 0 && <p className="px-4 py-6 text-xs text-ps-hint">No clients.</p>}
                </div>
              </>
            )}
          </div>
        </div>
      )}
      {selected && termOf && (
        <LastDayDialog memberId={selected.id} memberName={memberName} clientId={termOf} clientName={nameOf(termOf)}
          lastDay={endedTerm?.ends_on ?? lastDays[termOf] ?? null} ended={!!endedTerm} onClose={() => setTermOf(null)}
          onSaved={(lastDay, answer) => { given(termOf, lastDay); setNotice(lastDay ? stillHaveIt(answer, nameOf(termOf), memberName) : null); setTermOf(null); }} />
      )}
    </div>
  );
}
