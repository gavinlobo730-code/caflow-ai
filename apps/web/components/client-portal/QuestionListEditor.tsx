"use client";

/** One list of questions of the firm's own, written or changed (POST-A-207). What a list may hold is the server's rule; it answers in words where it cannot be kept. */
import { useState } from "react";
import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import type { QuestionList, QuestionLists } from "@/lib/api/questions";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { mayDependOn, newQuestion, tidied, without, type Question, type QuestionKind } from "@/lib/questions/answers";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input, Select, Textarea } from "@/components/ui/field";
import { LABEL } from "@/components/payroll/leaveShared";

const ICON = "rounded p-1 text-ps-label hover:bg-ps-muted disabled:opacity-40";
const SAYS: Record<string, string> = { yes: "Yes", no: "No" };

export function QuestionListEditor({ from, kinds, purposes, most, busy, problem, onSave, onCancel }: {
  /** The list to change, or one to start from (a copy of the product's own has no id). */
  from: QuestionList; kinds: QuestionLists["kinds"]; purposes: QuestionLists["purposes"]; most: number; busy: boolean; problem: string | null;
  onSave: (body: { name: string; purpose: string; about: string | null; questions: Question[] }) => Promise<void>; onCancel: () => void;
}) {
  const [name, setName] = useState(from.name);
  const [purpose, setPurpose] = useState(from.purpose);
  const [about, setAbout] = useState(from.about ?? "");
  const [questions, setQuestions] = useState<Question[]>(from.questions);
  const { flight } = useSingleFlight();
  const change = (at: number, over: Partial<Question>) => setQuestions((qs) => qs.map((q, i) => (i === at ? { ...q, ...over } : q)));
  const move = (at: number, by: number) => setQuestions((qs) => {
    const next = [...qs];
    [next[at], next[at + by]] = [next[at + by], next[at]];
    return next;
  });

  return (
    <section aria-label={from.id ? `Change ${from.name}` : "A new list"} className="space-y-4 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Name of the list<Input size="sm" className="mt-1" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></label>
        <label className={LABEL}>What it is for<Select size="sm" className="mt-1" value={purpose} onChange={(e) => setPurpose(e.target.value)}>{purposes.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}</Select></label>
        <label className={LABEL}>A line for the client, above the questions<Input size="sm" className="mt-1" value={about} maxLength={500} onChange={(e) => setAbout(e.target.value)} /></label>
      </div>
      <ol className="space-y-3">
        {questions.map((q, i) => <QuestionRow key={q.key} q={q} at={i} count={questions.length} all={questions} kinds={kinds} change={(over) => change(i, over)} move={(by) => move(i, by)} remove={() => setQuestions((qs) => without(qs, q.key))} />)}
      </ol>
      <Button variant="outline" size="sm" disabled={questions.length >= most} onClick={() => setQuestions((qs) => [...qs, newQuestion(qs)])}>Add a question</Button>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="flex flex-wrap gap-3 border-t border-ps-border pt-3">
        <Button size="sm" flight={flight} disabled={busy} onClick={() => onSave({ name, purpose, about: about.trim() || null, questions: tidied(questions) })}>Save the list</Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
      </div>
    </section>
  );
}

function QuestionRow({ q, at, count, all, kinds, change, move, remove }: {
  q: Question; at: number; count: number; all: Question[]; kinds: QuestionLists["kinds"]; change: (over: Partial<Question>) => void; move: (by: number) => void; remove: () => void;
}) {
  const earlier = mayDependOn(all, at);
  const on = earlier.find((e) => e.key === q.only_if?.key);
  const says = `Question ${at + 1}`;
  return (
    <li className="space-y-2 rounded-lg border border-ps-border p-3" data-question-row={at + 1}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-ps-ink">{says}</span>
        <span className="flex gap-1">
          <button type="button" className={ICON} aria-label={`Move ${says} up`} disabled={at === 0} onClick={() => move(-1)}><ArrowUp size={14} /></button>
          <button type="button" className={ICON} aria-label={`Move ${says} down`} disabled={at === count - 1} onClick={() => move(1)}><ArrowDown size={14} /></button>
          <button type="button" className={ICON} aria-label={`Take out ${says}`} onClick={remove}><Trash2 size={14} /></button>
        </span>
      </div>
      <label className={LABEL}>The question, as the client reads it<Textarea size="sm" className="mt-1" rows={2} maxLength={300} value={q.words} onChange={(e) => change({ words: e.target.value })} /></label>
      <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Answered by<Select size="sm" className="mt-1" value={q.kind} onChange={(e) => change({ kind: e.target.value as QuestionKind, ...(e.target.value === "choice" ? { choices: q.choices ?? ["", ""] } : { choices: undefined }) })}>
          {kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}</Select></label>
        <label className={LABEL}>Heading it sits under (optional)<Input size="sm" className="mt-1" value={q.section ?? ""} maxLength={80} onChange={(e) => change({ section: e.target.value })} /></label>
        <label className={LABEL}>Work it makes for us, if answered (optional)<Input size="sm" className="mt-1" value={q.work ?? ""} maxLength={200} onChange={(e) => change({ work: e.target.value })} /></label>
      </div>
      {q.kind === "choice" && <label className={LABEL}>The choices, one on each line<Textarea size="sm" className="mt-1" rows={3} value={(q.choices ?? []).join("\n")} onChange={(e) => change({ choices: e.target.value.split("\n") })} /></label>}
      <div className="flex flex-wrap items-end gap-4">
        <label className="flex items-center gap-2 pb-2 text-xs text-ps-body"><input type="checkbox" checked={!!q.required} onChange={(e) => change({ required: e.target.checked })} /> Must be answered</label>
        {earlier.length > 0 && (
          <>
            <label className={`${LABEL} min-w-0 max-w-xs`}>Ask it only if
              <Select size="sm" className="mt-1" value={q.only_if?.key ?? ""} onChange={(e) => {
                const to = earlier.find((x) => x.key === e.target.value);
                change({ only_if: to ? { key: to.key, is: to.answers[0] ?? "" } : undefined });
              }}>
                <option value="">Always ask it</option>
                {earlier.map((e) => <option key={e.key} value={e.key}>{e.words || "(a question not written yet)"}</option>)}
              </Select>
            </label>
            {on && <label className={LABEL}>was answered<Select size="sm" className="mt-1" value={q.only_if?.is ?? ""} onChange={(e) => change({ only_if: { key: on.key, is: e.target.value } })}>
              {on.answers.map((a) => <option key={a} value={a}>{SAYS[a] ?? a}</option>)}</Select></label>}
          </>
        )}
      </div>
    </li>
  );
}
