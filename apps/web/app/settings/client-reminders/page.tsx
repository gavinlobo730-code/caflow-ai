"use client";

/**
 * Client reminders (POST-B-322, the owner's decision of 9-12-2026, IST): a firm's own rule for reminding its clients, by email,
 * of documents it has asked for and not received, and of filings that fall due soon. OFF until a Partner switches it on: until then nothing goes to a client by
 * itself. Every date on this page is the server's (when a request was asked for, when it was last reminded, when the next
 * reminder is due), and the log is the server's record of what the rule sent.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type ClientRemindersOverview } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { PageHeader } from "@/components/ui/page-header";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { ChangePart, ReadOnlyNotice } from "@/components/settings/ChangePart";
import { formatDate } from "@/lib/dates/format";
import { ComingDeadlines, DeadlineChoiceFields, daysFromText, type DeadlineChoice } from "@/components/settings/DeadlineReminders";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

export default function ClientRemindersPage() {
  const [data, setData] = useState<ClientRemindersOverview | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [on, setOn] = useState(false);
  const [every, setEvery] = useState("7");
  const [atMost, setAtMost] = useState("3");
  const [message, setMessage] = useState("");
  const [deadlines, setDeadlines] = useState<DeadlineChoice>({ kinds: [], days: "7, 1", message: "" });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    setLoadError(null);
    try {
      const res = await api.clientReminders.overview();
      // The rule is what every part of this screen reads: an answer without one is not an answer to draw.
      if (!res?.success || !objectOrNull(res.data?.rule)) throw new Error(res?.error || "The reminder settings could not be read.");
      const body = res.data;
      setData({ ...body, open_requests: arrayOrEmpty(body.open_requests), log: arrayOrEmpty(body.log), deadlines: arrayOrEmpty(body.deadlines),
                deadlines_offered: arrayOrEmpty(body.deadlines_offered) });
      setDeadlines({ kinds: arrayOrEmpty(body.rule.deadline_kinds), days: arrayOrEmpty<number>(body.rule.deadline_days_before).join(", ") || "7, 1",
                     message: body.rule.deadline_message ?? "" });
      setOn(!!body.rule.automatic_on);
      setEvery(String(body.rule.chase_every_days));
      setAtMost(String(body.rule.chase_at_most));
      setMessage(body.rule.message ?? "");
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "The reminder settings could not be read.");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function save() {
    // The two counts are whole numbers the server bounds; a box that is not one is refused here before anything is sent.
    const everyDays = /^\d+$/.test(every.trim()) ? Number(every.trim()) : NaN;
    const most = /^\d+$/.test(atMost.trim()) ? Number(atMost.trim()) : NaN;
    if (!Number.isInteger(everyDays) || !Number.isInteger(most)) {
      setSaveError("Type whole numbers of days and of reminders.");
      return;
    }
    const daysBefore = daysFromText(deadlines.days);
    if (!daysBefore) {
      setSaveError("Type the days before a deadline as whole numbers with commas between them, such as 7, 1.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    setSaved(false);
    try {
      const res = await api.clientReminders.saveRule({
        automatic_on: on, chase_every_days: everyDays, chase_at_most: most, message: message.trim() || null,
        deadline_kinds: deadlines.kinds, deadline_days_before: daysBefore, deadline_message: deadlines.message.trim() || null,
      });
      if (!res?.success) throw new Error(res?.error || "The rule was not saved.");
      setSaved(true);
      await load();
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : "The rule was not saved.");
    } finally {
      setSaving(false);
    }
  }

  const list = useList(data?.open_requests ?? [], {
    request: (r) => `${r.client_name ?? "Client"} ${r.title}`,
    asked: (r) => r.asked_on,
    sent: (r) => r.reminders_sent,
    next: (r) => r.next_due_on,
  });
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
      <PageHeader
        back={{ href: "/settings", label: "Settings" }}
        title="Client reminders"
        subtitle="Remind clients by email of documents you are waiting for and of filings that fall due soon. Nothing is sent until you switch it on."
      />
      <ReadOnlyNotice resource="firm" action="admin" page="Client reminders" />

      {loadError && (
        <Callout tone="problem">
          {loadError}{" "}
          <button onClick={() => void load()} className="underline">Try again</button>
        </Callout>
      )}

      {!data && !loadError && (
        <LoadingRegion label="Reading the reminder settings"><SkeletonText lines={4} /></LoadingRegion>
      )}

      {data && (
        <>
          {!data.mail_enabled && (
            <Callout tone="attention">
              Email is switched off for this deployment, so no reminder can be sent even with the rule on. The rule can still be saved.
            </Callout>
          )}

          <section className="rounded-xl border border-ps-border bg-white p-4 shadow-sm sm:p-5 space-y-4">
            <ChangePart resource="firm" action="admin" className="space-y-4">
              <label className="flex items-start gap-3">
                <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-ps-border-strong text-brand focus:ring-brand" />
                <span>
                  <span className="block text-sm font-medium text-ps-ink">Send reminders automatically</span>
                  <span className="block text-xs text-ps-label">
                    Off stops every automatic reminder at once. Reminding a client by hand works either way.
                  </span>
                </span>
              </label>
              <p className="border-t border-ps-border pt-4 text-sm font-medium text-ps-ink">Documents you asked for</p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field label="Remind every (days)" hint="The first reminder goes this many days after the request was made.">
                  <Input inputMode="numeric" value={every} onChange={(e) => setEvery(e.target.value)} maxLength={2} />
                </Field>
                <Field label="Reminders per request, at most">
                  <Input inputMode="numeric" value={atMost} onChange={(e) => setAtMost(e.target.value)} maxLength={2} />
                </Field>
              </div>
              <Field label="Your words (optional)"
                hint="They open the email. The request, the day it was made, its due date and the portal link are always added after them.">
                <Textarea rows={4} value={message} onChange={(e) => setMessage(e.target.value)} maxLength={1000} />
              </Field>
              <div className="border-t border-ps-border pt-4">
                <DeadlineChoiceFields offered={data.deadlines_offered} value={deadlines} onChange={setDeadlines} />
              </div>
              {saveError && <p role="alert" className="text-sm text-state-problem">{saveError}</p>}
              {saved && !saveError && <p className="text-sm text-state-ready">Saved.</p>}
              <div>
                <Button variant="plain" size="none" spinner={false} disabled={saving} onClick={save}
                  className="rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
                  {saving ? "Saving…" : "Save"}
                </Button>
              </div>
            </ChangePart>
            <p className="text-xs text-ps-hint">
              Reminders go to the client&apos;s active portal contacts, in your practice&apos;s name. A request that has been answered, and a
              filing that is done or whose day has passed, is never reminded. Deadlines due for a reminder on one day go in one email.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-sm font-semibold text-ps-body">Open requests</h2>
            {data.open_requests.length === 0 ? (
              <p className="text-xs text-ps-hint">Documents you ask clients for on their portal are listed here while they are open.</p>
            ) : (
              <>
              <ListSearch list={list} label="Search the open requests" of="the practice" className="px-0 pt-0" />
              {/* A phone gets one card per request; the table starts at a tablet's width. */}
              <ul className="space-y-2 sm:hidden">
                {list.rows.map((r) => (
                  <li key={r.id} className="rounded-xl border border-ps-border bg-white p-3 text-xs shadow-sm">
                    <p className="text-sm font-medium text-ps-ink break-words">{r.title}</p>
                    <p className="text-ps-label">{r.client_name ?? "Client"}</p>
                    <p className="mt-1 text-ps-label">
                      Asked {formatDate(r.asked_on)} · reminded {r.reminders_sent}{r.last_reminded_on ? `, last ${formatDate(r.last_reminded_on)}` : ""}
                    </p>
                    <p className="text-ps-label">
                      Next: {!r.next_due_on ? "none, the most reminders were sent" : !data.rule.automatic_on ? "not while the rule is off" : formatDate(r.next_due_on)}
                    </p>
                  </li>
                ))}
              </ul>
              <div className="hidden overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm sm:block">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-ps-border bg-ps-bg text-xs text-ps-label">
                      <SortTh list={list} by="request" className="px-4 py-2 text-left font-semibold">Client and request</SortTh>
                      <SortTh list={list} by="asked" className="px-3 py-2 text-left font-semibold">Asked on</SortTh>
                      <SortTh list={list} by="sent" className="px-3 py-2 text-left font-semibold">Reminded</SortTh>
                      <SortTh list={list} by="next" className="px-4 py-2 text-left font-semibold">Next reminder</SortTh>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {list.rows.map((r) => (
                      <tr key={r.id}>
                        <td className="px-4 py-2">
                          <div className="font-medium text-ps-ink break-words">{r.title}</div>
                          <div className="text-xs text-ps-label">{r.client_name ?? "Client"}</div>
                        </td>
                        <td className="px-3 py-2 text-xs text-ps-label whitespace-nowrap">{formatDate(r.asked_on)}</td>
                        <td className="px-3 py-2 text-xs text-ps-label whitespace-nowrap">
                          {r.reminders_sent}{r.last_reminded_on ? `, last ${formatDate(r.last_reminded_on)}` : ""}
                        </td>
                        <td className="px-4 py-2 text-xs text-ps-label whitespace-nowrap">
                          {!r.next_due_on ? "None: the most reminders were sent"
                            : !data.rule.automatic_on ? "Not while the rule is off"
                              : formatDate(r.next_due_on)}
                        </td>
                      </tr>
                    ))}

                    <NoMatchRow list={list} span={4} />
                  </tbody>
                </table>
              </div>
              </>
            )}
          </section>

          <ComingDeadlines deadlines={data.deadlines} ruleOn={data.rule.automatic_on} />

          <section className="space-y-2">
            <h2 className="text-sm font-semibold text-ps-body">Reminders sent</h2>
            {data.log.length === 0 ? (
              <p className="text-xs text-ps-hint">Every reminder the rule sends is listed here, with who it went to.</p>
            ) : (
              <>
              <ul className="space-y-2 sm:hidden">
                {data.log.map((r) => (
                  <li key={r.id} className="rounded-xl border border-ps-border bg-white p-3 text-xs shadow-sm">
                    <p className="text-sm text-ps-ink break-words">{r.request_title ?? "A reminder"}</p>
                    <p className="text-ps-label">{r.client_name ?? "Client"} · {r.sent_for_date ? formatDate(r.sent_for_date) : "—"}</p>
                    <p className="text-ps-label [overflow-wrap:anywhere]">To {r.to}</p>
                    <p>{r.status === "sent" ? <span className="text-state-ready">Handed to the mail service</span>
                      : <span className="text-state-problem">Not delivered{r.detail ? `: ${r.detail}` : ""}</span>}</p>
                  </li>
                ))}
              </ul>
              <div className="hidden overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm sm:block">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-ps-border bg-ps-bg text-xs text-ps-label">
                      <th className="px-4 py-2 text-left font-semibold">Day</th>
                      <th className="px-3 py-2 text-left font-semibold">Client and what it was about</th>
                      <th className="px-3 py-2 text-left font-semibold">To</th>
                      <th className="px-4 py-2 text-left font-semibold">Result</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {data.log.map((r) => (
                      <tr key={r.id}>
                        <td className="px-4 py-2 text-xs text-ps-label whitespace-nowrap">{r.sent_for_date ? formatDate(r.sent_for_date) : "—"}</td>
                        <td className="px-3 py-2">
                          <div className="text-ps-ink break-words">{r.request_title ?? "A reminder"}</div>
                          <div className="text-xs text-ps-label">{r.client_name ?? "Client"}</div>
                        </td>
                        <td className="px-3 py-2 text-xs text-ps-label [overflow-wrap:anywhere]">{r.to}</td>
                        <td className="px-4 py-2 text-xs">
                          {r.status === "sent" ? <span className="text-state-ready">Handed to the mail service</span>
                            : <span className="text-state-problem">Not delivered{r.detail ? `: ${r.detail}` : ""}</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
