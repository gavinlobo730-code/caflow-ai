"use client";

/**
 * What a client answered, and the work their answers make (POST-A-207), for staff. Drawn on the staff portal page and, read only but for the ticks, beside the client's income
 * tax and GST work. What was not answered says so: an unanswered question is never shown as a nil or a no. A piece of work is ticked against the answer it was done for, so
 * an answer changed afterwards opens it again.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import { questionsApi, type AnsweredVersion, type AnswerLine, type SentQuestions } from "@/lib/api/questions";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate, formatDateTime, formatMonthYear } from "@/lib/dates/format";
import { bySection, periodWords, stateWords } from "@/lib/questions/answers";
import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";
import { LABEL, LINK } from "@/components/payroll/leaveShared";

export function AnsweredQuestions({ one, canTick, onChanged, children }: { one: SentQuestions; canTick: boolean; onChanged: () => void; children?: React.ReactNode }) {
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [older, setOlder] = useState<AnsweredVersion | null>(null);
  const latest = one.versions?.[0];
  const shown: { lines: AnswerLine[]; version: number } | null = older ?? (latest ? { lines: one.lines ?? [], version: latest.version } : null);
  const left = (one.work ?? []).filter((w) => !w.done).length;

  async function run(what: () => Promise<void>, failed: string, kind: "read" | "write") {
    if (busy) return;
    setBusy(true); setProblem(null);
    try {
      await what();
    } catch (e) {
      setProblem(failureSentence(e, failed, kind));
    } finally {
      setBusy(false);
    }
  }
  const tick = (key: string, done: boolean) => run(async () => {
    const res = await questionsApi.tick(one.id, key, done);
    if (!res.success) throw new Error(res.error ?? "That was not saved.");
    onChanged();
  }, "That was not saved. Please try again.", "write");
  const show = (version: number) => run(async () => {
    if (version === latest?.version) { setOlder(null); return; }
    const res = await questionsApi.version(one.id, version);
    const read = objectWithLists<AnsweredVersion>(res.data, "lines");
    if (!read) throw new Error(res.error ?? "Those answers could not be read.");
    setOlder(read);
  }, "Those answers could not be read. Please try again.", "read");
  const openFile = (id: string) => run(async () => {
    const res = await api.clientDocuments.downloadUrl(id);
    if (!res.success || !res.data?.download_url) throw new Error(res.error ?? "The file could not be opened.");
    window.open(res.data.download_url, "_blank", "noopener,noreferrer");
  }, "The file could not be opened. Please try again.", "read");

  return (
    <article className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm" data-sent-questions={one.id}>
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-ps-ink">{one.title}{one.period ? ` · ${periodWords(one.period, one.purpose, (ym) => formatMonthYear(`${ym}-01`))}` : ""}</h3>
          <p className="text-xs text-ps-label">
            {stateWords(one.state)}. Sent {formatDate(one.created_at)}{one.due_date ? `, to be answered by ${formatDate(one.due_date)}` : ""}.
            {latest ? ` Answered ${formatDateTime(latest.sent_at)}${latest.sent_by ? ` by ${latest.sent_by}` : ""}.` : ""}
          </p>
          {one.asked_again && <p className="text-xs text-state-attention">You asked again: {one.asked_again}</p>}
        </div>
        {children}
      </header>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {(one.work ?? []).length > 0 && (
        <section aria-label="Work from these answers" className="rounded-lg border border-ps-border bg-ps-bg p-3">
          <h4 className="text-xs font-semibold text-ps-ink">Work from these answers {left ? `(${left} to do)` : "(all done)"}</h4>
          <ul className="mt-2 space-y-1.5">
            {one.work.map((w) => (
              <li key={w.key} className="text-xs text-ps-body">
                <label className="flex items-start gap-2">
                  <input type="checkbox" className="mt-0.5" checked={w.done} disabled={!canTick || busy} onChange={(e) => tick(w.key, e.target.checked)} />
                  <span>{w.words}
                    {w.done && <span className="text-ps-hint"> · {w.done_by ?? "a colleague"}, {formatDate(w.done_at)}</span>}
                    {w.changed_since && <span className="text-state-attention"> · the client changed this answer after it was done</span>}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      )}
      {shown ? (
        <section aria-label="Answers" className="space-y-3">
          {(one.versions ?? []).length > 1 && (
            <label className={LABEL}>Answers sent
              <Select size="sm" className="mt-1 max-w-xs" value={shown.version} disabled={busy} onChange={(e) => { void show(Number(e.target.value)); }}>
                {one.versions.map((v, i) => <option key={v.version} value={v.version}>{formatDateTime(v.sent_at)}{i === 0 ? " (the latest)" : ""}</option>)}
              </Select>
            </label>
          )}
          {bySection(shown.lines).map((g, i) => (
            <div key={`${g.section}-${i}`}>
              {g.section && <h4 className="mb-1 text-xs font-semibold text-ps-ink">{g.section}</h4>}
              <dl className="divide-y divide-ps-border border-y border-ps-border text-xs">
                {g.rows.map((line) => (
                  <div key={line.key} className="grid grid-cols-2 gap-3 py-1.5 max-sm:grid-cols-1 max-sm:gap-0.5">
                    <dt className="text-ps-label">{line.words}</dt>
                    <dd className={line.answered ? "whitespace-pre-line break-words text-ps-ink" : "italic text-ps-hint"}>
                      {line.answer}
                      {(line.files ?? []).map((id, n) => (
                        <button key={id} type="button" className={`${LINK} ml-2`} disabled={busy} onClick={() => openFile(id)}>Open{line.files.length > 1 ? ` file ${n + 1}` : ""}</button>
                      ))}
                      {line.was && <span className="block text-2xs text-state-attention">Was: {line.was}</span>}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </section>
      ) : <p className="text-xs text-ps-hint">{one.state === "started" ? "The client has begun and not sent it yet. What they have typed so far is not shown." : "No answers yet."}</p>}
    </article>
  );
}
