"use client";

/**
 * One page about one month, for the client (POST-B-181, the owner's decision of 1-12-2026).
 *
 * The figures are read from the books each time it is opened and are not typed here. A person chooses what needs doing, checks the page and presses Send. Nothing is sent by
 * itself, and a page with a part that could not be read is not sent. What went is kept as it went, because the books move afterwards.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Download, Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Select, Textarea } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import { monthSummaryApi, type MonthFiling, type MonthPage } from "@/lib/api/monthSummary";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, formatDateTime, formatMonthYear } from "@/lib/dates/format";
import { monthEndsPassed } from "@/lib/dates/periods";
import { formatPaise } from "@/lib/money/format";

const MONTHS = 12;
const THREE = [0, 1, 2] as const;

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <h3 className="mb-2 text-sm font-semibold text-ps-ink">{title}</h3>
      {children}
    </section>
  );
}

function Rows({ rows }: { rows: { name: string; said: string; quiet?: string; strong?: boolean }[] }) {
  return (
    <ul className="divide-y divide-ps-border text-sm">
      {rows.map((r) => (
        <li key={r.name} className="flex items-start justify-between gap-3 py-1.5">
          <span className={r.strong ? "font-medium text-ps-ink" : "text-ps-body"}>{r.name}{r.quiet && <span className="block text-xs text-ps-hint">{r.quiet}</span>}</span>
          <span className={`shrink-0 text-right tabular-nums ${r.strong ? "font-medium text-ps-ink" : "text-ps-body"}`}>{r.said}</span>
        </li>
      ))}
    </ul>
  );
}

const filings = (rows: MonthFiling[]) => rows.map((r) => ({ name: r.what, quiet: `Due ${formatDate(r.due)}`, said: r.said, strong: !r.done }));

export default function MonthSummary({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("accounting", "write");
  const months = monthEndsPassed(MONTHS).map((end) => end.slice(0, 7));
  const [month, setMonth] = useState(months[0] ?? "");
  const [page, setPage] = useState<MonthPage | null>(null);
  const [points, setPoints] = useState<string[]>([]);
  const [words, setWords] = useState("");
  const [to, setTo] = useState<string[]>([]);
  const [onPortal, setOnPortal] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  const take = useCallback((payload: unknown): MonthPage | null => {
    const got = objectWithLists<MonthPage>(payload, "points", "gaps", "suggestions", "sends", "people");
    if (!got) return null;
    setPage(got);
    setPoints(got.points ?? []);
    setWords(got.note ?? "");
    return got;
  }, []);
  const load = useCallback(async (first: boolean) => {
    try {
      const res = await monthSummaryApi.read(clientId, month);
      const got = res.success ? take(res.data) : null;
      if (!got) throw new Error(res.error ?? "This month's page could not be read.");
      if (first) setTo((got.people ?? []).filter((p) => p.kind === "client_contact").map((p) => p.address));
    } catch (e) {
      setProblem(failureSentence(e, "This month's page could not be read.", "read"));
    }
  }, [clientId, month, take]);
  useEffect(() => { setPage(null); setProblem(null); setNote(null); setOnPortal(false); void load(true); }, [load]);

  if (!page && !problem) return <LoadingRegion label="Reading the month from the books"><SkeletonText lines={8} /></LoadingRegion>;

  const picked = points.map((p) => p.trim()).filter(Boolean);
  const changed = page !== null && (JSON.stringify(picked) !== JSON.stringify(page.points) || words.trim() !== (page.note ?? ""));
  const unused = (page?.suggestions ?? []).filter((s) => !picked.includes(s.text));

  async function save() {
    setProblem(null); setNote(null);
    try {
      const res = await monthSummaryApi.save(clientId, month, { points: picked, note: words.trim() || null });
      if (!res.success || !take(res.data)) throw new Error(res.error ?? "That was not saved.");
      setNote("Saved. This is what the page says now.");
    } catch (e) {
      setProblem(failureSentence(e, "That was not saved.", "write"));
    }
  }
  async function send() {
    setProblem(null); setNote(null);
    try {
      const res = await monthSummaryApi.send(clientId, month, { to, on_portal: onPortal });
      if (!res.success || !res.data) throw new Error(res.error ?? "It was not sent.");
      if (res.data.sent) setNote(`Sent to ${res.data.sent_to.join(", ")}.`);
      if (res.data.said) setProblem(res.data.said);
      await load(false);
    } catch (e) {
      setProblem(failureSentence(e, "It was not sent.", "write"));
    }
  }
  async function print(ask: () => Promise<unknown>) {
    setProblem(null);
    try { await ask(); } catch (e) { setProblem(failureSentence(e, "The page could not be made.", "read")); }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="w-48">
          <Field label="Month"><Select value={month} onChange={(e) => setMonth(e.target.value)}>
            {months.map((m) => <option key={m} value={m}>{formatMonthYear(`${m}-01`)}</option>)}
          </Select></Field>
        </div>
        {page && !page.gaps.length && <Button size="sm" variant="outline" icon={<Download size={12} />} flight={flight} onClick={() => print(() => monthSummaryApi.pdf(clientId, month))}>See the page as a PDF</Button>}
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {note && <p role="status" className="text-sm text-state-ready">{note}</p>}
      {page && (
        <>
          {(page.gaps ?? []).length > 0 && <Callout tone="withheld">{page.gaps.join(" ")} The page is neither printed nor sent with a part missing.</Callout>}
          <Part title="What needs doing">
            <p className="mb-3 text-xs text-ps-label">Up to three, in the client&apos;s words. {page.chosen_at ? `Saved ${formatDateTime(page.chosen_at)}.` : "Suggested from the books; change them as you like and save."}</p>
            <div className="space-y-2">
              {THREE.map((i) => (
                <Textarea key={i} rows={2} aria-label={`Thing to do ${i + 1}`} value={points[i] ?? ""} maxLength={220} disabled={!mayWrite}
                  onChange={(e) => setPoints((was) => THREE.map((n) => (n === i ? e.target.value : was[n] ?? "")))} />
              ))}
              <Field label="A few words of your own" hint="Printed at the top of the page and in the mail. It can be left blank.">
                <Textarea rows={2} value={words} maxLength={500} disabled={!mayWrite} onChange={(e) => setWords(e.target.value)} />
              </Field>
            </div>
            {mayWrite && unused.length > 0 && picked.length < THREE.length && (
              <ul className="mt-3 space-y-1" aria-label="What else the books say">
                {unused.map((s) => (
                  <li key={s.text} className="flex items-start justify-between gap-3 text-sm text-ps-body">{s.text}
                    <Button size="sm" variant="ghost" onClick={() => setPoints([...picked, s.text])}>Add</Button></li>
                ))}
              </ul>
            )}
            {mayWrite && <div className="mt-3"><Button size="sm" flight={flight} disabled={!changed} onClick={() => save()}>Save</Button></div>}
          </Part>
          <div className="grid gap-4 md:grid-cols-2">
            <Part title="GST">
              {(page.gst.rows ?? []).length ? <Rows rows={filings(page.gst.rows)} /> : <p className="text-sm text-ps-label">No GST return fell due in {page.month_words}.</p>}
              {page.gst.figures && (
                <><p className="mt-3 text-xs text-ps-hint">GSTR-3B filed for {page.gst.for_month}</p>
                  <Rows rows={[{ name: "Tax on sales", said: formatPaise(page.gst.figures.tax_paise) }, { name: "Credit on purchases", said: formatPaise(page.gst.figures.credit_paise) },
                    { name: "Paid in cash", said: formatPaise(page.gst.figures.cash_paise) }]} /></>
              )}
            </Part>
            <Part title="TDS">
              {(page.tds.rows ?? []).length ? <Rows rows={filings(page.tds.rows)} /> : <p className="text-sm text-ps-label">No TDS date fell in {page.month_words}.</p>}
              {page.tds.month && (
                <div className="mt-3"><Rows rows={[{ name: `Deposited in ${page.month_words}`, said: formatPaise(page.tds.paid_paise) },
                  { name: `Deducted in ${page.tds.month}, other than from salaries`, said: formatPaise(page.tds.deducted_paise) },
                  { name: "Of that, still to be deposited", said: formatPaise(page.tds.left_paise), strong: Boolean(page.tds.left_paise) }]} /></div>
              )}
            </Part>
            <Part title="Where the money went">
              {!page.expenses?.rows?.length ? <p className="text-sm text-ps-label">No expense is in the books for {page.month_words}.</p> : (
                <Rows rows={[...page.expenses.rows.map((r) => ({ name: r.name, quiet: `${formatPaise(r.before_paise)} the month before`, said: formatPaise(r.paise) })),
                  ...(page.expenses.others_paise ? [{ name: "Everything else", said: formatPaise(page.expenses.others_paise) }] : []),
                  { name: "All expenses", quiet: `${formatPaise(page.expenses.before_total_paise)} the month before`, said: formatPaise(page.expenses.total_paise), strong: true }]} />
              )}
            </Part>
            <Part title="What customers owe">
              {!page.receivables.total_paise ? <p className="text-sm text-ps-label">No customer owes anything on {formatDate(page.receivables.as_on)}.</p> : (<>
                <Rows rows={[...(page.receivables.rows ?? []).map((r) => ({ name: r.age, said: formatPaise(r.paise) })),
                  { name: `In all, on ${formatDate(page.receivables.as_on)}`, said: formatPaise(page.receivables.total_paise), strong: true }]} />
                {page.receivables.note && <p className="text-2xs text-ps-label">{page.receivables.note}</p>}
              </>)}
            </Part>
          </div>
          {mayWrite && (
            <Part title="Send it">
              {page.cannot_send ?? page.mail_off ? <p className="text-sm text-ps-label">{page.cannot_send ?? page.mail_off}</p> : !(page.people ?? []).length ? (
                <p className="text-sm text-ps-label">There is nobody to send it to. Add the client&apos;s e-mail on their record, or invite a contact to the portal.</p>
              ) : (
                <div className="space-y-3">
                  <fieldset className="space-y-1">
                    <legend className="text-xs text-ps-label">Who it goes to</legend>
                    {page.people.map((p) => (
                      <label key={p.address} className="flex items-center gap-2 text-sm text-ps-body">
                        <input type="checkbox" checked={to.includes(p.address)} onChange={(e) => setTo((was) => (e.target.checked ? [...was, p.address] : was.filter((a) => a !== p.address)))} />
                        {p.name ? `${p.name}, ${p.address}` : p.address}{p.kind === "client_contact" ? "" : " (in the practice)"}
                      </label>
                    ))}
                  </fieldset>
                  {page.has_portal && (
                    <label className="flex items-center gap-2 text-sm text-ps-body">
                      <input type="checkbox" checked={onPortal} onChange={(e) => setOnPortal(e.target.checked)} /> Also put it on the client&apos;s portal
                    </label>
                  )}
                  {changed && <p className="text-sm text-ps-label">Save what you changed first, so that what goes is what you see.</p>}
                  <Button size="sm" icon={<Send size={12} />} flight={flight} disabled={changed || to.length === 0} onClick={() => send()}>Send {page.month_words}</Button>
                </div>
              )}
            </Part>
          )}
          {(page.sends ?? []).length > 0 && (
            <Part title="What was sent">
              <ul className="space-y-1 text-sm text-ps-body" aria-label="What was sent">
                {page.sends.map((s) => (
                  <li key={s.id} className="flex flex-wrap items-center gap-2">
                    {formatDateTime(s.finished_at ?? s.created_at)}: {s.status === "sent" ? `sent to ${(s.sent_to ?? []).join(", ")}` : s.status === "sending" ? "being sent now" : "not sent"}
                    {(s.not_reached ?? []).length > 0 && s.status === "sent" ? `, not to ${s.not_reached.join(", ")}` : ""}{s.on_portal ? ", and on the portal" : ""}
                    <Button size="sm" variant="link" flight={flight} onClick={() => print(() => monthSummaryApi.sentPdf(clientId, s.id))}>See what went</Button>
                  </li>
                ))}
              </ul>
            </Part>
          )}
        </>
      )}
    </div>
  );
}
