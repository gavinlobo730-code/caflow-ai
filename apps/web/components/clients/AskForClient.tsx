"use client";

import { useEffect, useState } from "react";
import { UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { useAuth } from "@/lib/auth/AuthContext";
import { ACCESS_WORDS, CLIENT_NAME_MAX, CLIENT_NOTE_MAX, readMyClientRequests, type ClientAccess, type MyClientRequest } from "@/lib/access/clientRequest";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";

/** "Work on it" or "Only look at it", as the person asks for a client and as a Partner gives one. */
export function AccessChoice({ name, value, onChange }: { name: string; value: ClientAccess; onChange: (v: ClientAccess) => void }) {
  return (
    <fieldset>
      <legend className="mb-1 text-xs font-medium text-ps-label">What for</legend>
      <div className="flex flex-wrap gap-x-5 gap-y-1">
        {(["full", "read_only"] as const).map((kind) => (
          <label key={kind} className="flex items-center gap-2 text-sm text-ps-body">
            <input type="radio" name={name} checked={value === kind} onChange={() => onChange(kind)} /> {ACCESS_WORDS[kind]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/**
 * "Ask for a client", for a member who sees only the clients assigned to them (POST-B-043). They write its name in their own words, and a Partner
 * decides in Approvals: which client it is, until when, and whether they may change things in it. The screen says what was asked and what became of it,
 * and never whether the firm has a client of that name. A Partner has every client, so the button is not offered to one.
 */
export default function AskForClient({ prominent = false }: { prominent?: boolean }) {
  const { userRole } = useAuth();
  const [open, setOpen] = useState(false);
  if (!userRole || userRole === "Partner") return null;
  return (
    <>
      <Button variant={prominent ? "default" : "outline"} onClick={() => setOpen(true)}><UserPlus size={15} /> Ask for a client</Button>
      {open && <AskDialog onClose={() => setOpen(false)} />}
    </>
  );
}

function AskDialog({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const [access, setAccess] = useState<ClientAccess>("full");
  const [until, setUntil] = useState("");
  const [note, setNote] = useState("");
  const [mine, setMine] = useState<MyClientRequest[] | null | "reading">("reading");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const { flight, pending } = useSingleFlight();
  const dates = useDateProblems();

  async function read() {
    try {
      const res = await api.approvals.myClientRequests();
      setMine(res.success ? readMyClientRequests(res.data) : null);
    } catch {
      setMine(null); // said in the list: could not be read is not "nothing asked"
    }
  }
  useEffect(() => { void read(); }, []);

  async function ask() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!name.trim()) { setError("Write the client's name."); return; }
    setError(null); setSent(null);
    try {
      const res = await api.approvals.requestClient({ client_name: name.trim(), access, until: until || null, note: note.trim() || undefined });
      if (!res.success) throw new Error(res.error ?? "The request could not be sent.");
      setSent(`Your firm's Partners have been asked for "${name.trim()}". You will get a notification when one of them decides.`);
      setName(""); setNote(""); setUntil(""); setAccess("full");
      await read();
    } catch (e) {
      setError(failureSentence(e, "The request could not be sent."));
    }
  }

  return (
    <Modal title="Ask for a client" maxWidthClass="max-w-md" onClose={() => { if (!pending) onClose(); }}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={pending}>Close</Button>
          <Button size="sm" flight={flight} onClick={ask}>Send the request</Button>
        </div>
      }>
      <div className="space-y-3 text-sm">
        <p className="text-xs text-ps-hint">You see the clients assigned to you. Write the name of the one you need, and a Partner decides.</p>
        <Field label="Client's name">
          <Input value={name} maxLength={CLIENT_NAME_MAX} onChange={(e) => setName(e.target.value)} />
        </Field>
        <AccessChoice name="ask-access" value={access} onChange={setAccess} />
        <label className="block text-xs font-medium text-ps-label">Until (leave empty if you do not know)
          <DateInput className="py-1.5 w-auto" id="ask-client-until" aria-label="Until" value={until} anchor={todayIstISO()} notBefore={todayIstISO()} onChange={(v) => setUntil(v)} onStateChange={dates.watch("until", "Until")} />
        </label>
        <Field label="Why you need it (optional; your Partner reads this)">
          <Textarea rows={2} value={note} maxLength={CLIENT_NOTE_MAX} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {sent && <p role="status" className="text-xs text-state-ready">{sent}</p>}
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
        {mine === null && <p className="text-xs text-state-problem">Your earlier requests could not be read just now.</p>}
        {Array.isArray(mine) && mine.length > 0 && (
          <section aria-label="Your requests" className="border-t border-ps-border pt-3">
            <h3 className="text-xs font-semibold text-ps-label">Your requests</h3>
            <ul className="mt-1 space-y-1.5">
              {mine.slice(0, 5).map((r) => (
                <li key={r.id} className="text-xs text-ps-body"><span className="font-medium text-ps-ink">{r.clientName}</span>. {r.outcome}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Modal>
  );
}
