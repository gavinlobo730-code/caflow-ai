"use client";

/**
 * A company or a branch of the group: who it is, how much is held and since when, what the investment stands at, and what it had on the day control began (POST-B-191; associates, joint
 * ventures and shares bought or sold in steps, POST-A-982).
 * Whether the answers agree with each other is the server's to say; the boxes only follow what was chosen (a branch has no holding, books in rupees have no rate).
 */
import { useEffect, useState } from "react";
import { useClientAccounts } from "@/components/accounting/books/useClientAccounts";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { ClientLookup, type ClientLike } from "@/components/lookups/ClientLookup";
import { GroupSteps } from "@/components/accounting/consolidation/GroupSteps";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { mayHaveSteps, memberBody, memberForm, type MemberForm, type MemberKind } from "@/lib/accounting/groupForm";
import { api } from "@/lib/api";
import { consolidationApi, type GroupMember, type GroupOf } from "@/lib/api/consolidation";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

/** Books kept here are in rupees. */
const BOOKS_HERE = "INR";
const ROW = "grid grid-cols-3 gap-3 max-sm:grid-cols-1";
/** What each kind is called, what its first and last days are the days of, and what the client's part in it rests on. */
const KINDS: Record<MemberKind, { name: string; since: string; began: string; restsOn: string; hint: string }> = {
  subsidiary: { name: "A subsidiary", since: "Control", began: "control began", restsOn: "What the control rests on", hint: "Needed where it is not more than half of the voting power, such as control of its board." },
  branch: { name: "A branch with books of its own", since: "Branch", began: "the branch began", restsOn: "", hint: "" },
  associate: { name: "An associate", since: "Associate", began: "it became an associate", restsOn: "What the influence rests on", hint: "Needed where less than 20% of the voting power is held, such as a seat on its board." },
  joint_venture: { name: "A jointly controlled company", since: "Joint control", began: "joint control began", restsOn: "What the joint control rests on", hint: "Such as the contract between the venturers." },
};

export function GroupMemberForm({ clientId, group, member, onSaved, onCancel }: { clientId: string; group: GroupOf; member: GroupMember | null; onSaved: () => Promise<void>; onCancel: () => void }) {
  const unitOf = (currency: string) => group.currencies.find((c) => c.code === currency)?.minor_unit ?? 2;
  const [f, setF] = useState<MemberForm>(() => memberForm(member, unitOf(member?.currency ?? BOOKS_HERE)));
  const [clients, setClients] = useState<ClientLike[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [read, setRead] = useState<string | null>(null);
  const { accounts } = useClientAccounts(clientId);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const set = (part: Partial<MemberForm>) => setF((was) => ({ ...was, ...part }));

  useEffect(() => {
    let live = true;
    api.clients.list()
      .then((res) => { if (live) setClients((res.data?.clients ?? []).filter((c) => c.id !== clientId).map((c) => ({ id: c.id, name: c.client_name, pan: c.pan, gstin: c.gstin }))); })
      .catch((e) => { if (live) setProblem(failureSentence(e, "Your clients could not be listed. The company can still be added with its year stated.", "read")); });
    return () => { live = false; };
  }, [clientId]);

  const foreign = f.currency !== BOOKS_HERE;
  const branch = f.kind === "branch";
  const kind = KINDS[f.kind];
  const inOwn = foreign ? ` in ${f.currency}` : "";

  async function readItsBooks() {
    setProblem(null); setRead(null);
    try {
      const res = await consolidationApi.interestAtControl(clientId, f.ownClientId, f.controlFrom);
      if (!res.success || !res.data) throw new Error(res.error ?? "Its books could not be read.");
      set({ capital: rupeeInputFromPaise(res.data.capital_paise), reserves: rupeeInputFromPaise(res.data.reserves_paise) });
      setRead(res.data.nothing_posted ? `Nothing is on its books up to ${formatDate(res.data.as_on)}, so both are nil.` : `Read from its books as on ${formatDate(res.data.as_on)}. Change either if its statements say otherwise.`);
    } catch (e) {
      setProblem(failureSentence(e, "Its books could not be read.", "read"));
    }
  }

  async function save() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    const { body, problem: unread } = memberBody(clientId, f, unitOf(f.currency));
    if (!body) { setProblem(unread); return; }
    setProblem(null);
    try {
      const res = member ? await consolidationApi.changeMember(member.id, body) : await consolidationApi.addMember(body);
      if (!res.success) throw new Error(res.error ?? "It was not saved.");
      await onSaved();
    } catch (e) {
      setProblem(failureSentence(e, "It was not saved.", "write"));
    }
  }

  return (
    <fieldset className="rounded-xl border border-ps-border p-4 space-y-4">
      <legend className="px-1 text-xs font-semibold text-ps-ink">{member ? `Change ${member.name}` : "Add a company or a branch"}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className={ROW}>
        <Field label="What it is"><Select value={f.kind} onChange={(e) => set({ kind: e.target.value as MemberKind })}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v.name}</option>)}</Select></Field>
        <div className="min-w-0 space-y-1 text-xs font-medium text-ps-label"><span className="block">Its books, if they are kept here</span>
          <ClientLookup clients={clients} value={f.ownClientId} ariaLabel="The client whose books these are" placeholder="Not one of your clients" clearable
            onChange={(id) => set({ ownClientId: id, ...(id ? { currency: BOOKS_HERE, operation: "" as const, rate: "" } : {}) })} onSelect={(c) => { if (c?.name && !f.name.trim()) set({ name: c.name }); }} />
        </div>
        <Field label="Name" required><Input value={f.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} /></Field>
      </div>
      <div className={ROW}>
        <Field label="Country"><Input value={f.country} maxLength={80} onChange={(e) => set({ country: e.target.value })} /></Field>
        <Field label="Currency of its books" hint={f.ownClientId ? "Books kept here are in rupees." : undefined}>
          <Select value={f.currency} disabled={Boolean(f.ownClientId)} onChange={(e) => set({ currency: e.target.value })}>{group.currencies.map((c) => <option key={c.code} value={c.code}>{c.code}, {c.name}</option>)}</Select>
        </Field>
        {foreign && (
          <Field label="How it works" hint="AS 11, paragraphs 17 to 20: whether it carries on the parent's own business abroad or a business of its own. It decides which rates are used.">
            <Select value={f.operation} onChange={(e) => set({ operation: e.target.value as MemberForm["operation"] })}>
              <option value="">Choose</option><option value="non_integral">A business of its own (non-integral)</option><option value="integral">An extension of the parent&apos;s business (integral)</option>
            </Select>
          </Field>
        )}
      </div>
      {!branch && (
        <div className={ROW}>
          <Field label="Held, per cent" required hint={mayHaveSteps(f) ? `On the day ${kind.began}.` : undefined}><Input value={f.holding} inputMode="decimal" className="text-right" onChange={(e) => set({ holding: e.target.value })} /></Field>
          <Field label="Voting power, per cent" hint="Only if it differs from what is held."><Input value={f.voting} inputMode="decimal" className="text-right" onChange={(e) => set({ voting: e.target.value })} /></Field>
          <Field label={kind.restsOn} hint={kind.hint}><Input value={f.controlNature} maxLength={500} onChange={(e) => set({ controlNature: e.target.value })} /></Field>
        </div>
      )}
      <div className={ROW}>
        <Field label={`${kind.since} from`} required><DateInput value={f.controlFrom} aria-label="From" onChange={(iso) => set({ controlFrom: iso })} onStateChange={dates.watch("controlFrom", "From")} /></Field>
        <Field label={`${kind.since} until`} hint="Leave it empty while it goes on."><DateInput value={f.controlTo} aria-label="Until" anchor={f.controlFrom || null} notBefore={f.controlFrom || null} onChange={(iso) => set({ controlTo: iso })} onStateChange={dates.watch("controlTo", "Until")} /></Field>
      </div>
      <div className={ROW}>
        <div className="min-w-0 space-y-1 text-xs font-medium text-ps-label"><span className="block">{branch ? "The branch's account in the client's books" : "The investment's account in the client's books"}</span>
          <AccountLookup accounts={accounts.filter((a) => a.account_type === "Asset" || branch).map((a) => ({ id: a.id, code: a.account_code, name: a.account_name, type: a.account_type }))} value={f.accountId}
            onChange={(id) => set({ accountId: id })} clearable ariaLabel="The account in the client's books" placeholder="Choose an account" />
        </div>
        <Field label="What it stands at, in rupees" hint="Leave it empty if the whole balance of that account is this one's."><Input value={f.investment} inputMode="decimal" className="text-right" onChange={(e) => set({ investment: e.target.value })} /></Field>
      </div>
      {!branch && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <h4 className="text-xs font-semibold text-ps-ink">What it had on the day {kind.began}</h4>
            {f.ownClientId && <Button size="sm" variant="secondary" flight={flight} disabled={!f.controlFrom} onClick={() => readItsBooks()}>Read it from its books</Button>}
          </div>
          {read && <p className="text-2xs text-ps-label" role="status">{read}</p>}
          <div className={ROW}>
            <Field label={`Share capital${inOwn}`}><Input value={f.capital} inputMode="decimal" className="text-right" onChange={(e) => set({ capital: e.target.value })} /></Field>
            <Field label={`Reserves${inOwn}`} hint="With a minus sign for an accumulated loss."><Input value={f.reserves} className="text-right" onChange={(e) => set({ reserves: e.target.value })} /></Field>
            {f.kind !== "joint_venture" && <Field label={`Of the capital, preference shares held by others${inOwn}`}><Input value={f.preference} inputMode="decimal" className="text-right" onChange={(e) => set({ preference: e.target.value })} /></Field>}
          </div>
        </div>
      )}
      {foreign && (
        <div className={ROW}><Field label={`Rate on the day ${kind.began}`} hint={`Rupees for one ${f.currency}.`}><Input value={f.rate} inputMode="decimal" className="text-right" onChange={(e) => set({ rate: e.target.value })} /></Field></div>
      )}
      {mayHaveSteps(f) && <GroupSteps steps={f.steps} began={f.controlFrom} booksHere={Boolean(f.ownClientId)} dates={dates} onChange={(steps) => set({ steps })} />}
      {!branch && (
        <>
          {f.kind === "subsidiary" && (
            <label className="flex items-start gap-2 text-xs text-ps-body"><input type="checkbox" className="mt-0.5" checked={f.minorityBearsLosses} onChange={(e) => set({ minorityBearsLosses: e.target.checked })} />
              The outside owners must make good their share of its losses, even beyond their interest (AS 21, paragraph 26)</label>
          )}
          <div className={ROW}>
            <Field label="Add it to the group's statements">
              <Select value={f.leftOut} onChange={(e) => set({ leftOut: e.target.value as MemberForm["leftOut"] })}>
                <option value="">Yes</option><option value="temporary">No, it is held only to be sold in the near future</option><option value="restricted">No, it is under severe long-term restrictions</option>
              </Select>
            </Field>
            {f.leftOut && <Field label="The reason to be disclosed" required className="col-span-2 max-sm:col-span-1"><Textarea rows={2} maxLength={1000} value={f.leftOutReason} onChange={(e) => set({ leftOutReason: e.target.value })} /></Field>}
          </div>
        </>
      )}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={!f.name.trim() || !f.controlFrom} onClick={() => save()}>Save</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}
