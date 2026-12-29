"use client";

/**
 * Questions for a client (POST-A-207), on the staff client-portal page: choose a list and send it, see what came back, ask again or stop taking answers, and keep the firm's
 * own lists. The two lists the product comes with are copied to be changed, never changed themselves.
 */
import { useCallback, useEffect, useState } from "react";
import { questionsApi, type ClientNotice, type QuestionList, type QuestionListInput, type QuestionLists, type SentQuestions } from "@/lib/api/questions";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { getTeamMembers } from "@/lib/data/tasks";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { offeredPeople } from "@/lib/team/people";
import type { FirmUser } from "@/lib/types";
import { AnsweredQuestions } from "@/components/client-portal/AnsweredQuestions";
import { QuestionListEditor } from "@/components/client-portal/QuestionListEditor";
import { LABEL } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { EmptyState } from "@/components/ui/states";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select, Textarea } from "@/components/ui/field";

const BLANK: QuestionList = { key: null, id: null, name: "", purpose: "other", about: null, questions: [], own: true };
const idOf = (one: QuestionList) => one.id ?? one.key ?? "";

/** What to say once a list has gone: whether the client was mailed, and why not where they were not. */
function toldWords(notice: ClientNotice | undefined): string {
  if (notice?.emailed) return `Sent. ${notice.emailed} ${notice.emailed === 1 ? "person has" : "people have"} been told by email.`;
  return `It is on the client's portal. ${notice?.reason ?? "Nobody was told by email."}`;
}

export function QuestionsTab({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("portal", "write");
  const [lists, setLists] = useState<QuestionLists | null>(null);
  const [rows, setRows] = useState<SentQuestions[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [doing, setDoing] = useState<"send" | "lists" | null>(null);

  const load = useCallback(async () => {
    setProblem(null);
    try {
      const [l, r] = await Promise.all([questionsApi.lists(), questionsApi.ofClient(clientId)]);
      const gotLists = objectWithLists<QuestionLists>(l.data, "lists", "kinds", "purposes");
      const got = objectWithLists<{ questionnaires: SentQuestions[] }>(r.data, "questionnaires");
      if (!gotLists || !got) throw new Error(l.error ?? r.error ?? "The questions could not be read.");
      setLists(gotLists); setRows(got.questionnaires);
    } catch (e) {
      setProblem(failureSentence(e, "The questions could not be read. Please try again.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  if (!lists || !rows) {
    return problem
      ? <div className="space-y-3"><Callout tone="problem">{problem}</Callout><Button variant="outline" size="sm" onClick={() => load()}>Try again</Button></div>
      : <LoadingRegion label="Loading the questions"><SkeletonText lines={4} /></LoadingRegion>;
  }
  const done = (words: string) => { setNote(words); setDoing(null); void load(); };
  return (
    <div className="space-y-4">
      {problem && <Callout tone="problem">{problem}</Callout>}
      {note && <p role="status" className="text-sm text-ps-body">{note}</p>}
      {mayWrite && !doing && (
        <div className="flex flex-wrap gap-3">
          <Button size="sm" onClick={() => { setNote(null); setDoing("send"); }}>Send questions</Button>
          <Button size="sm" variant="outline" onClick={() => { setNote(null); setDoing("lists"); }}>Our own lists</Button>
        </div>
      )}
      {doing === "send" && <SendForm lists={lists} clientId={clientId} onCancel={() => setDoing(null)} onSent={(n) => done(toldWords(n))} />}
      {doing === "lists" && <OwnLists lists={lists} onChanged={load} onDone={() => setDoing(null)} />}
      {rows.length === 0 && !doing && <EmptyState title="No questions sent to this client yet" description="Send a list and the client answers it on their portal, part by part if they like. Their answers and the work they make appear here." />}
      {rows.map((r) => (
        <AnsweredQuestions key={r.id} one={r} canTick={can("task", "write")} onChanged={() => { void load(); }}>
          {mayWrite && <SentActions one={r} onDone={done} />}
        </AnsweredQuestions>
      ))}
    </div>
  );
}

function SendForm({ lists, clientId, onCancel, onSent }: { lists: QuestionLists; clientId: string; onCancel: () => void; onSent: (notice: ClientNotice | undefined) => void }) {
  const [chosen, setChosen] = useState(idOf(lists.lists[0] ?? BLANK));
  const one = lists.lists.find((l) => idOf(l) === chosen);
  const [title, setTitle] = useState<string | null>(null);
  const [year, setYear] = useState(() => financialYearChoicesAround()[1] ?? "");
  const [month, setMonth] = useState(() => todayIstISO().slice(0, 7));
  const [due, setDue] = useState("");
  const [who, setWho] = useState("");
  const [people, setPeople] = useState<FirmUser[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  useEffect(() => {
    // Without the list a person can still send: the task the answers make is then nobody's until somebody takes it.
    getTeamMembers().then((p) => setPeople(offeredPeople(p))).catch(() => setPeople([]));
  }, []);

  async function send() {
    setProblem(null);
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!one) { setProblem("Choose a list to send."); return; }
    setBusy(true);
    try {
      const res = await questionsApi.send({
        client_id: clientId, ...(one.id ? { list_id: one.id } : { list_key: one.key ?? "" }), title: (title ?? one.name).trim() || one.name,
        period: one.purpose === "itr" ? year : one.purpose === "gst" ? month : null, due_date: due || null, assigned_to: who || null,
      });
      if (!res.success) throw new Error(res.error ?? "The questions were not sent.");
      onSent(res.data?.client_notice);
    } catch (e) {
      setProblem(failureSentence(e, "The questions were not sent. Please try again.", "write"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section aria-label="Send questions" className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>List<Select size="sm" className="mt-1" value={chosen} onChange={(e) => { setChosen(e.target.value); setTitle(null); }}>
          {lists.lists.map((l) => <option key={idOf(l)} value={idOf(l)}>{l.name}</option>)}</Select></label>
        <label className={LABEL}>What the client sees it called<Input size="sm" className="mt-1" value={title ?? one?.name ?? ""} maxLength={160} onChange={(e) => setTitle(e.target.value)} /></label>
        {one?.purpose === "itr" && <label className={LABEL}>For the year<Select size="sm" className="mt-1" value={year} onChange={(e) => setYear(e.target.value)}>{financialYearChoicesAround().map((y) => <option key={y} value={y}>{y}</option>)}</Select></label>}
        {one?.purpose === "gst" && <label className={LABEL}>For the month<Input type="month" size="sm" className="mt-1" value={month} onChange={(e) => setMonth(e.target.value)} /></label>}
        <div className={LABEL}><label htmlFor="questions-due">Answer by (optional)</label>
          <DateInput id="questions-due" value={due} onChange={(iso) => setDue(iso)} onStateChange={dates.watch("due", "Answer by")} size="sm" className="mt-1" /></div>
        <label className={LABEL}>Who works on the answers (optional)<Select size="sm" className="mt-1" value={who} onChange={(e) => setWho(e.target.value)}>
          <option value="">Nobody yet</option>{people.map((p) => <option key={p.id} value={p.id}>{p.full_name || p.email}</option>)}</Select></label>
      </div>
      {one && (
        <details className="text-xs text-ps-body">
          <summary className="cursor-pointer text-ps-label">See the {(one.questions ?? []).length} questions</summary>
          <ol className="mt-2 list-decimal space-y-1 pl-5">{(one.questions ?? []).map((q) => <li key={q.key}>{q.words}{q.only_if && <span className="text-ps-hint"> (only where an earlier answer calls for it)</span>}</li>)}</ol>
        </details>
      )}
      <p className="text-2xs text-ps-hint">The client answers on their portal, and the people you invited there are told by email. Nothing they answer goes into the books by itself.</p>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="flex gap-3">
        <Button size="sm" flight={flight} disabled={busy} onClick={() => send()}>{busy ? "Sending…" : "Send to the client"}</Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
      </div>
    </section>
  );
}

function SentActions({ one, onDone }: { one: SentQuestions; onDone: (words: string) => void }) {
  const [asking, setAsking] = useState(false);
  const [words, setWords] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  async function act(what: () => Promise<string>, failed: string) {
    setBusy(true); setProblem(null);
    try {
      onDone(await what());
    } catch (e) {
      setProblem(failureSentence(e, failed, "write"));
    } finally {
      setBusy(false);
    }
  }
  const again = () => act(async () => {
    const res = await questionsApi.askAgain(one.id, words.trim() || null);
    if (!res.success) throw new Error(res.error ?? "The client was not asked again.");
    return toldWords(res.data?.client_notice);
  }, "The client was not asked again. Please try again.");
  async function stop() {
    if (!(await confirmDialog({ title: "Take no more answers?", message: "The client can no longer change what they sent. Asking again opens it.", confirmLabel: "Take no more answers" }))) return;
    await act(async () => {
      const res = await questionsApi.close(one.id);
      if (!res.success) throw new Error(res.error ?? "That was not saved.");
      return "No more answers are taken.";
    }, "That was not saved. Please try again.");
  }
  if (asking) {
    return (
      <div className="w-full space-y-2">
        <label className={LABEL}>What you still need (optional, the client reads this)<Textarea size="sm" className="mt-1" rows={2} maxLength={500} value={words} onChange={(e) => setWords(e.target.value)} /></label>
        {problem && <Callout tone="problem">{problem}</Callout>}
        <div className="flex gap-3">
          <Button size="sm" flight={flight} disabled={busy} onClick={() => again()}>Ask the client again</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setAsking(false)}>Cancel</Button>
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <div className="flex gap-3">
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsking(true)}>{one.versions?.length ? "Ask again" : "Remind"}</Button>
        {!one.closed_at && <Button size="sm" variant="ghost" flight={flight} disabled={busy} onClick={() => stop()}>Take no more answers</Button>}
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
    </div>
  );
}

function OwnLists({ lists, onChanged, onDone }: { lists: QuestionLists; onChanged: () => Promise<void>; onDone: () => void }) {
  const [editing, setEditing] = useState<QuestionList | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function write(what: () => Promise<{ success: boolean; error?: string | null }>, failed: string) {
    setBusy(true); setProblem(null);
    try {
      const res = await what();
      if (!res.success) throw new Error(res.error ?? failed);
      setEditing(null);
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, failed, "write"));
    } finally {
      setBusy(false);
    }
  }
  if (editing) {
    return <QuestionListEditor key={idOf(editing)} from={editing} kinds={lists.kinds} purposes={lists.purposes} most={lists.max_questions} busy={busy} problem={problem} onCancel={() => { setProblem(null); setEditing(null); }}
      onSave={(body: QuestionListInput) => write(() => questionsApi.writeList(body, editing.id ?? undefined), "The list was not saved. Please try again.")} />;
  }
  const own = lists.lists.filter((l) => l.own), ready = lists.lists.filter((l) => !l.own);
  return (
    <section aria-label="Our own lists" className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      {problem && <Callout tone="problem">{problem}</Callout>}
      {own.length === 0 ? <EmptyState className="py-4" title="No list of your own yet" description="Write one, or start from a copy of one that is ready." /> : (
        <ul className="divide-y divide-ps-border text-sm">
          {own.map((l) => (
            <li key={idOf(l)} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0 break-words text-ps-ink">{l.name} <span className="text-xs text-ps-label">· {(l.questions ?? []).length} questions</span></span>
              <span className="flex gap-2">
                <Button size="sm" variant="outline" disabled={busy} onClick={() => setEditing(l)}>Change</Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => write(() => questionsApi.archiveList(l.id ?? ""), "The list was not put away. Please try again.")}>Put away</Button>
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-3 border-t border-ps-border pt-3">
        <Button size="sm" onClick={() => setEditing(BLANK)}>Write a list</Button>
        {ready.map((l) => <Button key={idOf(l)} size="sm" variant="outline" onClick={() => setEditing({ ...l, key: null, id: null, name: `${l.name} (ours)` })}>Copy &ldquo;{l.name}&rdquo;</Button>)}
        <Button size="sm" variant="ghost" onClick={onDone}>Done</Button>
      </div>
    </section>
  );
}
