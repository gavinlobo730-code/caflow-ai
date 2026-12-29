"use client";

/**
 * The questions a client's accountant sent them (POST-A-207), on the client's own portal. A person answers in any order, saves what they have and comes back, and sends when
 * they are ready. Sending again later is a new version. Which questions follow from an answer is shown as they answer; the server decides it again when they send.
 */
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Upload } from "lucide-react";
import { myQuestionsApi, type MyQuestions, type MyQuestionsPage } from "@/lib/api/questions";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { percentSent, type UploadProgress } from "@/lib/api/uploadWithProgress";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { answersFrom, askedQuestions, bySection, typedFrom, type Question, type Typed } from "@/lib/questions/answers";
import { PortalEmpty } from "@/components/portal/PortalShell";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";
type Files = Record<string, { id: string; name: string }[]>;

export function MyQuestionsTab({ clientId }: { clientId?: string }) {
  const [page, setPage] = useState<MyQuestionsPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await myQuestionsApi.all(clientId);
      const read = objectWithLists<MyQuestionsPage>(res.data, "questionnaires");
      if (!read) throw new Error("The questions could not be read. Please try again.");
      setPage(read);
    } catch (e) {
      setError(failureSentence(e, "The questions could not be read. Please try again.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  if (error) return <div className="space-y-3 p-4"><Callout tone="problem">{error}</Callout><Button variant="outline" size="sm" onClick={() => load()}>Try again</Button></div>;
  if (!page) return <LoadingRegion label="Loading the questions" className="p-4"><SkeletonText lines={3} /></LoadingRegion>;
  const chosen = page.questionnaires.find((q) => q.id === open);
  if (chosen) {
    return <AnswerForm key={chosen.id} one={chosen} upload={page.upload} clientId={clientId}
      onBack={() => { setOpen(null); void load(); }} onSent={(words) => { setNote(words); setOpen(null); void load(); }} />;
  }
  return (
    <div className="space-y-3 p-4">
      {note && <p role="status" className="text-sm text-ps-body">{note}</p>}
      {page.questionnaires.length === 0 ? <PortalEmpty label="Your accountant has not sent you any questions." /> : (
        <ul className="space-y-3">
          {page.questionnaires.map((q) => (
            <li key={q.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ps-border p-3" data-my-questions={q.id}>
              <div className="min-w-0">
                <p className="text-sm font-medium text-ps-ink">{q.title}</p>
                <p className="text-xs text-ps-label">{whereItStands(q)}</p>
                {q.asked_again && <p className="mt-1 text-xs text-state-attention">Asked again: {q.asked_again}</p>}
              </div>
              {!q.closed && <Button size="sm" variant={q.sent_at && !q.unsent ? "outline" : "default"} onClick={() => { setNote(null); setOpen(q.id); }}>
                {q.unsent ? "Go on answering" : q.sent_at ? "Change my answers" : "Answer"}
              </Button>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function whereItStands(q: MyQuestions): string {
  const parts = [];
  if (q.closed) parts.push("Closed by your accountant");
  if (q.sent_at) parts.push(`You sent your answers on ${formatDate(q.sent_at)}`);
  if (q.unsent) parts.push(q.sent_at ? "you have changes not sent yet" : "Started, not sent yet");
  if (!q.closed && !q.sent_at && q.due_date) parts.push(`please answer by ${formatDate(q.due_date)}`);
  const said = parts.join("; ") || "Not started";
  return said.charAt(0).toUpperCase() + said.slice(1) + ".";
}

function AnswerForm({ one, upload, clientId, onBack, onSent }: {
  one: MyQuestions; upload: MyQuestionsPage["upload"]; clientId?: string; onBack: () => void; onSent: (words: string) => void;
}) {
  const [typed, setTyped] = useState<Typed>(() => typedFrom(one.questions, one.answers));
  const [files, setFiles] = useState<Files>(() => heldFiles(one));
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(one.draft_saved_at);
  const [busy, setBusy] = useState(false);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const asked = askedQuestions(one.questions, typed);
  const set = (key: string, value: string) => { setProblem(null); setTyped((t) => ({ ...t, [key]: value })); };

  async function write(kind: "save" | "send", form: { typed: Typed; files: Files } = { typed, files }) {
    setProblem(null);
    if (dates.first) { dates.refuseWith(setProblem); return; }
    const made = answersFrom(one.questions, form.typed, Object.fromEntries(Object.entries(form.files).map(([k, v]) => [k, v.map((f) => f.id)])));
    if ("problem" in made) { setProblem(made.problem); return; }
    setBusy(true);
    try {
      if (kind === "save") {
        const res = await myQuestionsApi.save(one.id, made.answers, clientId);
        if (!res.success) throw new Error(res.error ?? "Your answers were not saved.");
        setSaved(res.data?.saved_at ?? null);
      } else {
        const res = await myQuestionsApi.sendAnswers(one.id, made.answers, clientId);
        if (!res.success) throw new Error(res.error ?? "Your answers were not sent.");
        onSent(res.data?.unchanged ? "Nothing had changed since you last sent your answers." : "Your answers are sent. Your accountant has been told.");
      }
    } catch (e) {
      setProblem(failureSentence(e, kind === "save" ? "Your answers were not saved. Please try again." : "Your answers were not sent. Please try again.", "write"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5 p-4" data-answer-form={one.id}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-base font-semibold text-ps-ink">{one.title}</h3>
          {one.about && <p className="mt-1 text-sm text-ps-label">{one.about}</p>}
          {one.asked_again && <p className="mt-1 text-sm text-state-attention">Your accountant asked again: {one.asked_again}</p>}
        </div>
        <Button variant="outline" size="sm" onClick={onBack}>Back to the list</Button>
      </div>
      {bySection(asked).map((group, i) => (
        <fieldset key={`${group.section}-${i}`} className="space-y-4">
          {group.section && <legend className="mb-2 text-sm font-semibold text-ps-ink">{group.section}</legend>}
          {group.rows.map((q) => (
            <OneQuestion key={q.key} q={q} value={typed[q.key] ?? ""} onChange={(v) => set(q.key, v)} dates={dates} upload={upload} files={files[q.key] ?? []}
              onFile={async (file, onProgress) => {
                const res = await myQuestionsApi.file(one.id, q.key, file, clientId, onProgress);
                if (!res.success || !res.data) throw new Error(res.error ?? "The file was not sent. Please try again.");
                const sent = { id: res.data.id, name: res.data.file_name };
                setFiles((f) => ({ ...f, [q.key]: [...(f[q.key] ?? []), sent] }));
              }}
              onTakeOut={(id) => setFiles((f) => ({ ...f, [q.key]: (f[q.key] ?? []).filter((x) => x.id !== id) }))} />
          ))}
        </fieldset>
      ))}
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="flex flex-wrap items-center gap-3 border-t border-ps-border pt-4">
        <Button flight={flight} disabled={busy} onClick={() => write("send")}>Send my answers</Button>
        <Button variant="outline" flight={flight} disabled={busy} onClick={() => write("save")}>Save and finish later</Button>
        <span aria-live="polite" className="text-xs text-ps-label">{saved ? `Saved ${formatDateTime(saved)}. Nobody sees it until you send it.` : "Nobody sees your answers until you send them."}</span>
      </div>
    </div>
  );
}

function heldFiles(one: MyQuestions): Files {
  const name = Object.fromEntries((one.files ?? []).map((f) => [f.id, f.file_name]));
  const out: Files = {};
  for (const q of one.questions) {
    const ids = one.answers[q.key];
    if (q.kind === "files" && Array.isArray(ids)) out[q.key] = ids.filter((id) => name[id]).map((id) => ({ id, name: name[id] }));
  }
  return out;
}

function OneQuestion({ q, value, onChange, dates, upload, files, onFile, onTakeOut }: {
  q: Question; value: string; onChange: (v: string) => void; dates: ReturnType<typeof useDateProblems>; upload: MyQuestionsPage["upload"];
  files: { id: string; name: string }[]; onFile: (file: File, onProgress: (p: UploadProgress) => void) => Promise<void>; onTakeOut: (id: string) => void;
}) {
  const id = useId();
  const words = <>{q.words}{q.required && <span className="text-state-problem" aria-hidden> *</span>}</>;
  const help = q.help ? <p className="text-xs text-ps-hint">{q.help}</p> : null;
  if (q.kind === "yes_no" || q.kind === "choice") {
    const choices = q.kind === "yes_no" ? [["yes", "Yes"], ["no", "No"]] : (q.choices ?? []).map((c) => [c, c]);
    return (
      <div role="radiogroup" aria-labelledby={id} className="space-y-1.5" data-question={q.key}>
        <p id={id} className="text-sm text-ps-body">{words}</p>{help}
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {choices.map(([key, label]) => (
            <label key={key} className="flex items-center gap-2 text-sm text-ps-body">
              <input type="radio" name={id} checked={value === key} onChange={() => onChange(key)} /> {label}
            </label>
          ))}
        </div>
      </div>
    );
  }
  if (q.kind === "files") return <div className="space-y-1.5" data-question={q.key}><p className="text-sm text-ps-body">{words}</p>{help}<QuestionFiles q={q} upload={upload} files={files} onFile={onFile} onTakeOut={onTakeOut} /></div>;
  return (
    <div className="max-w-xl space-y-1.5" data-question={q.key}>
      <label htmlFor={id} className="block text-sm text-ps-body">{words}</label>{help}
      {q.kind === "words" ? <textarea id={id} className={BOX} rows={2} maxLength={2000} value={value} onChange={(e) => onChange(e.target.value)} />
        : q.kind === "date" ? <DateInput id={id} aria-label={q.words} value={value} onChange={(iso) => onChange(iso)} onStateChange={dates.watch(q.key, q.words)} className={BOX} />
          : <input id={id} className={BOX} inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} placeholder={q.kind === "amount" ? "Amount in rupees" : undefined} />}
    </div>
  );
}

function QuestionFiles({ q, upload, files, onFile, onTakeOut }: {
  q: Question; upload: MyQuestionsPage["upload"]; files: { id: string; name: string }[];
  onFile: (file: File, onProgress: (p: UploadProgress) => void) => Promise<void>; onTakeOut: (id: string) => void;
}) {
  const box = useRef<HTMLInputElement>(null);
  const [sending, setSending] = useState(false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  async function pick(file: File) {
    if (sending) return;
    setSending(true); setProblem(null); setProgress(null);
    try {
      await onFile(file, setProgress);
    } catch (e) {
      setProblem(failureSentence(e, "The file was not sent. Please try again.", "write"));
    } finally {
      setSending(false); setProgress(null);
      if (box.current) box.current.value = "";
    }
  }
  return (
    <div className="space-y-1.5">
      {files.length > 0 && (
        <ul className="space-y-1 text-xs text-ps-body">
          {files.map((f) => (
            <li key={f.id} className="flex items-center gap-2"><span className="break-all">{f.name}</span>
              <button type="button" className="text-brand-dark hover:underline" aria-label={`Leave out ${f.name}`} onClick={() => onTakeOut(f.id)}>Leave out</button></li>
          ))}
        </ul>
      )}
      <input ref={box} type="file" className="sr-only" aria-label={`Send a file for: ${q.words}`} accept={(upload?.accepted ?? []).map((k) => `.${k}`).join(",")} disabled={sending}
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void pick(f); }} />
      <Button variant="outline" size="sm" disabled={sending} onClick={() => box.current?.click()}>
        <Upload size={12} aria-hidden /> {sending ? (progress && percentSent(progress) !== null ? `Sending… ${percentSent(progress)}%` : "Sending…") : "Send a file"}
      </Button>
      <p className="text-2xs text-ps-hint">{upload?.sentence}</p>
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}
    </div>
  );
}
