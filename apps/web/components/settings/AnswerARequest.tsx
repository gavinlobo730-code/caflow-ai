"use client";

/**
 * THE ANSWER TO "WHAT DO YOU HOLD ABOUT ME?" (POST-A-954; DPDP Act, section 11(1), from 13 May 2027). Three steps on one request: look for the
 * person's records, say which are theirs, then say who the details were shared with and take the letter away.
 *
 * The product offers and the firm decides. Two people share a name, so a record is the person only when somebody here ticks it; and a line of
 * who it was shared with starts ticked only where a record shows it. Nothing is sent and nothing is stored: the letter is the firm's to read and send.
 */
import { useState } from "react";
import { api, type DataPrincipalRequest, type PeopleFound, type PersonAnswer } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { Button } from "@/components/ui/button";
import { GapList } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";

/** What the request itself says of how to reach them: an address, or a number. */
function reached(contact: string | null | undefined): { email: string; phone: string } {
  const text = (contact ?? "").trim();
  if (text.includes("@")) return { email: text, phone: "" };
  return { email: "", phone: text.replace(/\D/g, "").length >= 6 ? text : "" };
}

export function AnswerARequest({ request }: { request: DataPrincipalRequest }) {
  const [name, setName] = useState(request.requester_name);
  const [email, setEmail] = useState(reached(request.requester_contact).email);
  const [phone, setPhone] = useState(reached(request.requester_contact).phone);
  const [pan, setPan] = useState("");
  const [found, setFound] = useState<PeopleFound | null>(null);
  const [theirs, setTheirs] = useState<Record<string, boolean>>({});
  const [answer, setAnswer] = useState<PersonAnswer | null>(null);
  const [ticked, setTicked] = useState<Record<string, boolean>>({});
  const [others, setOthers] = useState<{ who: string; what: string }[]>([]);
  const [busy, setBusy] = useState<"" | "look" | "prepare" | "letter">("");
  const [problem, setProblem] = useState("");
  const [taken, setTaken] = useState(false);

  const picked = (found?.people ?? []).filter((p) => theirs[`${p.kind}:${p.id}`]).map((p) => ({ kind: p.kind, id: p.id }));

  async function step(what: "look" | "prepare" | "letter", run: () => Promise<void>, otherwise: string) {
    if (busy) return;
    setBusy(what); setProblem(""); setTaken(false);
    try { await run(); } catch (e) { setProblem(failureSentence(e, otherwise)); } finally { setBusy(""); }
  }

  const look = () => step("look", async () => {
    setAnswer(null);
    const r = await api.dataProtection.findPeople(request.id, { name, email, phone, pan });
    const got = r.success ? objectWithLists<PeopleFound>(r.data, "people", "more_of", "not_looked_at") : null;
    if (!got) { setFound(null); setProblem(r.error ?? "The records could not be searched."); return; }
    setFound(got); setTheirs({});
  }, "The records could not be searched.");

  const prepare = () => step("prepare", async () => {
    const r = await api.dataProtection.prepareAnswer(request.id, picked);
    const got = r.success ? objectWithLists<PersonAnswer>(r.data, "records", "shared", "gaps", "not_looked_at") : null;
    if (!got) { setAnswer(null); setProblem(r.error ?? "The answer could not be prepared."); return; }
    setAnswer(got); setTicked(Object.fromEntries(got.shared.map((s) => [s.key, s.ticked])));
  }, "The answer could not be prepared.");

  const letter = () => step("letter", async () => {
    const added = others.map((o) => ({ who: o.who.trim(), what: o.what.trim() })).filter((o) => o.who || o.what);
    if (added.some((o) => !o.who || !o.what)) { setProblem("For each one you added, say who it is and what they were given."); return; }
    await api.dataProtection.answerLetter(request.id, { people: picked, ticked: Object.keys(ticked).filter((k) => ticked[k]), others: added });
    setTaken(true);
  }, "The letter could not be made.");

  return (
    <div className="mt-2 rounded-lg border border-ps-border bg-ps-bg/40 px-4 py-3 space-y-4">
      <div className="space-y-2">
        <p className="text-xs font-semibold text-ps-ink">1. Look for their records</p>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <label className="text-xs text-ps-label">Name<Input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} className="mt-1 block px-2 py-1.5" /></label>
          <label className="text-xs text-ps-label">E-mail<Input value={email} onChange={(e) => setEmail(e.target.value)} maxLength={200} className="mt-1 block px-2 py-1.5" /></label>
          <label className="text-xs text-ps-label">Telephone<Input value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={40} className="mt-1 block px-2 py-1.5" /></label>
          <label className="text-xs text-ps-label">PAN<Input value={pan} onChange={(e) => setPan(e.target.value)} maxLength={20} className="mt-1 block px-2 py-1.5" /></label>
        </div>
        <Button type="button" size="sm" onClick={look} loading={busy === "look"}>Look for records</Button>
      </div>

      {found && (
        <div className="space-y-2">
          <p className="text-xs font-semibold text-ps-ink">2. Tick the records that are this person</p>
          {found.people.length === 0 ? (
            <p className="text-xs text-ps-body">Nothing here agrees with what was typed. Try another spelling, or the e-mail address or telephone number.</p>
          ) : (
            <ul className="divide-y divide-ps-border border border-ps-border rounded-md bg-white">
              {found.people.map((p) => {
                const key = `${p.kind}:${p.id}`;
                return (
                  <li key={key}>
                    <label className="flex items-start gap-2 px-3 py-2 text-sm cursor-pointer">
                      <input type="checkbox" className="mt-1" checked={theirs[key] ?? false}
                             onChange={(e) => { setTheirs((t) => ({ ...t, [key]: e.target.checked })); setAnswer(null); }} />
                      <span>
                        <span className="text-ps-ink">{p.name}</span>
                        <span className="block text-xs text-ps-label">
                          {[p.kind_label, p.client_name, p.shows].filter(Boolean).join(" · ")}. Agrees on {p.matched_on.join(" and ")}.
                        </span>
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
          {found.more_of.length > 0 && <p className="text-xs text-state-attention">There are more than are shown of: {found.more_of.join(", ")}. Type more to narrow it.</p>}
          {found.narrowed && <p className="text-xs text-ps-label">{found.narrowed}</p>}
          {found.not_looked_at.length > 0 && <p className="text-xs text-state-attention">Not looked at, because your access does not include it: {found.not_looked_at.join(", ")}.</p>}
          <p className="text-xs text-ps-label">{found.not_searched}</p>
          <Button type="button" size="sm" onClick={prepare} loading={busy === "prepare"} disabled={picked.length === 0}>Prepare the answer</Button>
        </div>
      )}

      {answer && (
        <div className="space-y-3">
          <p className="text-xs font-semibold text-ps-ink">3. Read it, say who it was shared with, and take the letter</p>
          {answer.records.map((r) => (
            <div key={`${r.kind}:${r.id}`} className="bg-white border border-ps-border rounded-md px-3 py-2 text-xs text-ps-body space-y-1">
              <p className="font-medium text-ps-ink">{r.title}</p>
              <p>{r.held.map((h) => `${h.label}: ${h.value}`).join(" · ")}</p>
              {r.also.length > 0 && <p>Also held: {r.also.join(", ")}.</p>}
              <p className="text-ps-label">Used for: {r.doing}</p>
            </div>
          ))}
          <fieldset className="space-y-1">
            <legend className="text-xs text-ps-ink mb-1">Who it was shared with. Only what is ticked goes into the letter, so tick what you know of where it says it is not recorded here.</legend>
            {answer.shared.map((s) => (
              <label key={s.key} className="flex items-start gap-2 text-xs text-ps-body cursor-pointer">
                <input type="checkbox" className="mt-0.5" checked={ticked[s.key] ?? false} onChange={(e) => setTicked((t) => ({ ...t, [s.key]: e.target.checked }))} />
                <span>
                  <span className="text-ps-ink">{s.who}</span>: {s.what}.
                  <span className="block text-ps-label">{s.evidence ?? "Not recorded here."}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {others.map((o, n) => (
            <div key={n} className="grid grid-cols-1 md:grid-cols-2 gap-2">
              <Input aria-label={`Who else, number ${n + 1}`} placeholder="Who else" value={o.who} maxLength={200} className="mt-1 block px-2 py-1.5"
                     onChange={(e) => setOthers((all) => all.map((x, i) => (i === n ? { ...x, who: e.target.value } : x)))} />
              <Input aria-label={`What they were given, number ${n + 1}`} placeholder="What they were given" value={o.what} maxLength={500} className="mt-1 block px-2 py-1.5"
                     onChange={(e) => setOthers((all) => all.map((x, i) => (i === n ? { ...x, what: e.target.value } : x)))} />
            </div>
          ))}
          <button type="button" className="text-xs text-link hover:underline" onClick={() => setOthers((all) => [...all, { who: "", what: "" }])}>Add somebody else it was shared with</button>
          <GapList gaps={answer.gaps} tone="note" />
          <div>
            <Button type="button" size="sm" onClick={letter} loading={busy === "letter"}>Download the letter (PDF)</Button>
          </div>
        </div>
      )}
      {problem && <p className="text-xs text-state-problem" role="alert">{problem}</p>}
      {taken && <p className="text-xs text-ps-body" role="status">The letter is in your downloads. Read it, send it to the person yourself, then close the request with what you answered.</p>}
    </div>
  );
}
