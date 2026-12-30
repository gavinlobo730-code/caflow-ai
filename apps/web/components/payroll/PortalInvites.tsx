"use client";

/**
 * INVITING SEVERAL EMPLOYEES TO THE PAYSLIP PORTAL (POST-B-153). Who can be invited, and why somebody cannot, are the server's answers; so is what became of each invitation. A mail is a call
 * to the mail service, so a long list goes in several requests and the screen says how far it is. The link is in the employee's own mail and nowhere here.
 */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { failureSentence } from "@/lib/api/failureSentence";
import { portalInvitesApi, type PortalInviteOutcome, type PortalPerson } from "@/lib/api/payHeadFormula";
import { arrayOrEmpty } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";

/** Fewer than the server takes at once, so one request is over well inside the time a screen waits. */
const AT_ONCE = 10;

function standing(p: PortalPerson): string {
  if (p.state === "has_access") return "Has access";
  if (p.state === "invited") return `Invited ${formatDate(p.invited_at)}, not signed in yet`;
  if (p.state === "lapsed") return `Invited ${formatDate(p.invited_at)}, the link has lapsed`;
  return "Not invited yet";
}

export function PortalInvites({ clientId, onClose }: { clientId: string; onClose: () => void }) {
  const [people, setPeople] = useState<PortalPerson[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [outcomes, setOutcomes] = useState<Record<string, PortalInviteOutcome>>({});
  const [progress, setProgress] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  const load = useCallback(async (first: boolean) => {
    try {
      const res = await portalInvitesApi.list(clientId);
      if (!res.success || !res.data) throw new Error(res.error ?? "The employees could not be read.");
      const read = arrayOrEmpty<PortalPerson>(res.data.people);
      setPeople(read);
      if (first) setPicked(read.filter((p) => p.can_invite && p.state !== "invited").map((p) => p.employee_id));
    } catch (e) {
      setProblem(failureSentence(e, "The employees could not be read.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(true); }, [load]);

  async function send() {
    const all = [...picked];
    setProblem(null); setOutcomes({});
    try {
      for (let done = 0; done < all.length; done += AT_ONCE) {
        setProgress(`Sending ${done + 1} to ${Math.min(done + AT_ONCE, all.length)} of ${all.length}…`);
        const res = await portalInvitesApi.send(clientId, all.slice(done, done + AT_ONCE));
        if (!res.success || !res.data) throw new Error(res.error ?? "The invitations could not be sent.");
        const said = arrayOrEmpty<PortalInviteOutcome>(res.data.people);
        setOutcomes((was) => ({ ...was, ...Object.fromEntries(said.map((o) => [o.employee_id, o])) }));
        setPicked((was) => was.filter((id) => !said.some((o) => o.employee_id === id)));
      }
    } catch (e) {
      setProblem(`${failureSentence(e, "The invitations could not be sent.", "write")} Whoever is still ticked was not reached.`);
    } finally {
      setProgress(null);
      await load(false);
    }
  }

  const told = Object.values(outcomes);
  const sent = told.filter((o) => o.sent).length;
  const open = (people ?? []).filter((p) => p.can_invite);
  const everybody = open.length > 0 && open.every((p) => picked.includes(p.employee_id));
  return (
    <Modal title="Invite employees to the payslip portal" onClose={onClose} maxWidthClass="max-w-xl"
      note="Each person gets an email with a link that works once and expires in 14 days. They then see their own payslips, leave, claims and tax declaration."
      footer={(
        <div className="flex items-center justify-end gap-3">
          {progress && <span role="status" className="text-xs text-ps-label">{progress}</span>}
          <Button size="sm" variant="secondary" onClick={onClose}>Close</Button>
          <Button size="sm" flight={flight} disabled={picked.length === 0} onClick={() => send()}>
            {picked.length === 1 ? "Send 1 invitation" : `Send ${picked.length} invitations`}
          </Button>
        </div>
      )}>
      <div className="space-y-3 text-xs text-ps-body">
        {problem && <Callout tone="problem">{problem}</Callout>}
        {told.length > 0 && !progress && (
          <p role="status" className="text-ps-ink">{sent === told.length ? `${sent === 1 ? "The invitation was" : `All ${sent} invitations were`} sent.` : `${sent} of ${told.length} sent. The rest say why below.`}</p>
        )}
        {people === null && !problem && <LoadingRegion label="Loading who has portal access"><SkeletonText lines={3} /></LoadingRegion>}
        {people !== null && people.length === 0 && <EmptyState className="py-6" title="No active employees" description="Add the people this client pays first." />}
        {people !== null && people.length > 0 && (
          <div role="group" aria-label="Who is invited" className="rounded-lg border border-ps-border divide-y divide-ps-border">
            {open.length > 0 && (
              <label className="flex items-center gap-2 px-2.5 py-2 font-medium text-ps-ink">
                <input type="checkbox" checked={everybody} disabled={progress !== null} onChange={() => setPicked(everybody ? [] : open.map((p) => p.employee_id))} />
                Everybody who can be invited ({open.length})
              </label>
            )}
            {people.map((p) => {
              const said = outcomes[p.employee_id];
              return (
                <label key={p.employee_id} className="flex items-start gap-2 px-2.5 py-2">
                  <input type="checkbox" className="mt-0.5" checked={picked.includes(p.employee_id)} disabled={!p.can_invite || progress !== null}
                    onChange={() => setPicked((was) => (was.includes(p.employee_id) ? was.filter((x) => x !== p.employee_id) : [...was, p.employee_id]))} />
                  <span className="min-w-0">
                    <span className="text-ps-ink">{p.name}</span>{p.department ? <span className="text-ps-label"> · {p.department}</span> : null}
                    <span className="block break-words text-2xs text-ps-label">{p.email ? `${p.email} · ` : ""}{standing(p)}</span>
                    {said?.sent ? <span className="block text-2xs text-state-ready">Invitation sent.</span> : null}
                    {(said && !said.sent ? said.problem : p.why_not) ? <span className="block text-2xs text-state-problem">{said && !said.sent ? said.problem : p.why_not}</span> : null}
                  </span>
                </label>
              );
            })}
          </div>
        )}
      </div>
    </Modal>
  );
}
