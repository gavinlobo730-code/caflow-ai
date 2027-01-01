"use client";

/** The companies and branches of the group, with what is stated for each: adding one, changing one, stating a year, taking one off (POST-B-191, POST-A-982). */
import { useState } from "react";
import { GroupMemberForm } from "@/components/accounting/consolidation/GroupMemberForm";
import { GroupMemberYear } from "@/components/accounting/consolidation/GroupMemberYear";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { consolidationApi, type GroupMember, type GroupOf, type GroupYear } from "@/lib/api/consolidation";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/services/formatting";

const KINDS: Record<GroupMember["kind"], string> = { subsidiary: "Subsidiary", branch: "Branch", associate: "Associate", joint_venture: "Jointly controlled" };
type Open = { what: "add" } | { what: "change" | "year"; member: GroupMember };
const NUM = "py-2 pr-4 text-right tabular-nums whitespace-nowrap";
const some = (paise: number | null | undefined) => (paise ? formatPaise(paise) : "—");

export function GroupMembers({ clientId, financialYear, group, year, mayWrite, onChanged }: {
  clientId: string; financialYear: string; group: GroupOf; year: GroupYear; mayWrite: boolean; onChanged: () => Promise<void>;
}) {
  const [open, setOpen] = useState<Open | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const inTheYear = new Map(year.members.map((m) => [m.id, m]));

  async function remove(m: GroupMember) {
    if (!(await confirmDialog({ title: `Take ${m.name} off the group?`, message: "What was stated for each of its years goes with it. An adjustment that names it stays.", confirmLabel: "Take it off", danger: true }))) return;
    setProblem(null);
    try {
      const res = await consolidationApi.removeMember(clientId, m.id);
      if (!res.success) throw new Error(res.error ?? "It was not taken off.");
      setOpen(null);
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, `${m.name} was not taken off the group.`, "write"));
    }
  }
  const saved = async () => { setOpen(null); await onChanged(); };

  return (
    <section className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm" aria-label="The group">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">The group</h3>
          <p className="text-2xs text-ps-label mt-0.5">Each company the client controls, holds with others or has a significant influence over, and each branch with books of its own. A company whose books are kept here is read from them; for any other, state its year.</p>
        </div>
        {mayWrite && open?.what !== "add" && <Button size="sm" variant="secondary" onClick={() => setOpen({ what: "add" })}>Add a company or a branch</Button>}
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {open?.what === "add" && <GroupMemberForm clientId={clientId} group={group} member={null} onSaved={saved} onCancel={() => setOpen(null)} />}
      {group.members.length === 0 && open?.what !== "add" && <EmptyState title="No company is in the group yet" description={mayWrite ? "Add the first company the client holds a part of, or a branch with books of its own." : "Somebody who may write the client's books can add one."} />}
      {group.members.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-xs text-ps-body">
            <thead>
              <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
                <th scope="col" className="text-left font-medium py-2 px-2">Name</th><th scope="col" className="text-left font-medium py-2 pr-4">Held</th><th scope="col" className="text-left font-medium py-2 pr-4">In the group</th>
                <th scope="col" className="text-right font-medium py-2 pr-4">Goodwill</th><th scope="col" className="text-right font-medium py-2 pr-4">Minority interest</th><th scope="col" className="text-right font-medium py-2 pr-4">Equity method</th>{mayWrite && <th scope="col"><span className="sr-only">What can be done</span></th>}
              </tr>
            </thead>
            <tbody>
              {group.members.map((m) => {
                const now = inTheYear.get(m.id);
                return (
                  <tr key={m.id} className="border-t border-ps-border align-top">
                    <td className="py-2 px-2"><div className="text-ps-ink">{m.name}</div><div className="text-2xs text-ps-label">{KINDS[m.kind]}, {m.country}{m.currency === "INR" ? "" : `, books in ${m.currency}`}</div></td>
                    <td className="py-2 pr-4 whitespace-nowrap">{((now?.holding_bps ?? m.holding_bps) / 100).toFixed(2).replace(/\.00$/, "")}%{m.holding_changes.length > 0 && <div className="text-2xs text-ps-label">In steps</div>}</td>
                    <td className="py-2 pr-4">From {formatDate(m.control_from)}{m.control_to ? ` to ${formatDate(m.control_to)}` : ""}{m.left_out && <div className="text-2xs text-state-attention">Not added in</div>}{!now && <div className="text-2xs text-ps-label">Not in the group this year</div>}</td>
                    <td className={NUM}>{some(now?.goodwill_paise)}</td><td className={NUM}>{some(now?.minority_paise)}</td><td className={NUM}>{some(now?.stands_at_paise)}</td>
                    {mayWrite && (
                      <td className="py-2 text-right whitespace-nowrap space-x-3">
                        {now && !m.left_out && <button type="button" className="text-2xs text-link hover:underline" aria-label={`State ${m.name}'s year`} onClick={() => setOpen({ what: "year", member: m })}>This year</button>}
                        <button type="button" className="text-2xs text-link hover:underline" aria-label={`Change ${m.name}`} onClick={() => setOpen({ what: "change", member: m })}>Change</button>
                        <Button variant="plain" size="none" flight={flight} className="text-2xs text-state-problem hover:underline" aria-label={`Take ${m.name} off the group`} onClick={() => remove(m)}>Take off</Button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {open?.what === "change" && <GroupMemberForm key={open.member.id} clientId={clientId} group={group} member={open.member} onSaved={saved} onCancel={() => setOpen(null)} />}
      {open?.what === "year" && <GroupMemberYear key={`${open.member.id}-${financialYear}`} clientId={clientId} financialYear={financialYear} group={group} member={open.member} yearEnd={year.to} price={inTheYear.get(open.member.id)?.price ?? null} onSaved={saved} onCancel={() => setOpen(null)} />}
    </section>
  );
}
