"use client";

/**
 * The central list of due-date extensions (POST-B-324, migration 803), on the platform pages.
 *
 * An entry goes in only from a notification that was READ: the form asks for the notification as cited, its date and what was
 * read, and the server refuses an entry the calendar cannot apply, in words. Recording or withdrawing one moves the due date of
 * every obligation it covers, in every firm, and needs an authenticator code entered within the last five minutes. The list
 * ships empty; nothing here proposes a date.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type DueDateExtension } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { withFreshCode } from "@/lib/auth/freshCodeStepUp";
import { DateInput } from "@/components/ui/date-input";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { useDateProblems } from "@/lib/dates/useDateProblems";

export function DueDateExtensionsPanel() {
  const [rows, setRows] = useState<DueDateExtension[] | null>(null);
  const [types, setTypes] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState("");
  const [coversFrom, setCoversFrom] = useState("");
  const [coversTo, setCoversTo] = useState("");
  const [states, setStates] = useState("");
  const [extendedTo, setExtendedTo] = useState("");
  const [notification, setNotification] = useState("");
  const [notifiedOn, setNotifiedOn] = useState("");
  const [readFrom, setReadFrom] = useState("");
  const dates = useDateProblems();

  const load = useCallback(async () => {
    try {
      const res = await api.platform.dueDateExtensions();
      if (!res?.success) throw new Error(res?.error ?? "The extensions did not load.");
      const d = objectOrNull<{ rows: DueDateExtension[]; obligation_types: string[] }>(res.data);
      setRows(arrayOrEmpty<DueDateExtension>(d?.rows));
      setTypes(arrayOrEmpty<string>(d?.obligation_types));
    } catch (e) {
      setRows(null);
      setError(e instanceof Error ? e.message : "The extensions did not load.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function record() {
    if (busy) return;
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!kind || !coversFrom || !coversTo || !extendedTo || !notifiedOn) {
      setError("Give the obligation, the first and last period it covers, the extended date and the date of the notification.");
      return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      const stateList = states.split(",").map((s) => s.trim()).filter(Boolean);
      const res = await withFreshCode(() => api.platform.recordDueDateExtension({
        obligation_type: kind, covers_from: coversFrom, covers_to: coversTo, state_codes: stateList.length ? stateList : null,
        extended_due_date: extendedTo, notification: notification.trim(), notification_date: notifiedOn, read_from: readFrom.trim(),
      }));
      if (!res?.success || !res.data) throw new Error(res?.error ?? "The extension was not recorded.");
      setNotice(`Recorded. ${res.data.obligations_moved} obligations across every firm now carry the extended date.`);
      setNotification(""); setReadFrom(""); setStates("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The extension was not recorded.");
    } finally {
      setBusy(false);
    }
  }

  async function withdraw(row: DueDateExtension, reason: string) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const res = await withFreshCode(() => api.platform.withdrawDueDateExtension(row.id, reason));
      if (!res?.success || !res.data) throw new Error(res?.error ?? "The extension was not withdrawn.");
      setNotice(`Withdrawn. ${res.data.obligations_moved} obligations went back to the rule's date, or the next extension's.`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The extension was not withdrawn.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Due-date extensions" className="rounded-xl border border-ps-border bg-white p-4 space-y-3">
      <div>
        <p className="text-sm font-semibold text-ps-ink">Due-date extensions</p>
        <p className="text-xs text-ps-label mt-0.5 max-w-[80ch]">
          One list for every firm. Record an extension only from a notification you have read: it moves the due date of every
          obligation it covers in every firm, and a firm cannot change it. A state limit is the two-digit GST state code (27, 29).
        </p>
      </div>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 text-xs">
        <label className="flex flex-col gap-1">Obligation
          <select aria-label="Obligation" value={kind} onChange={(e) => setKind(e.target.value)} className="border border-ps-border rounded px-2 py-1.5 bg-white">
            <option value="">Choose</option>
            {types.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">First period it covers (its start)
          <DateInput aria-label="First period it covers" value={coversFrom} onChange={setCoversFrom} onStateChange={dates.watch("coversFrom", "First period it covers")} />
        </label>
        <label className="flex flex-col gap-1">Last period it covers (its start)
          <DateInput aria-label="Last period it covers" value={coversTo} onChange={setCoversTo} onStateChange={dates.watch("coversTo", "Last period it covers")} />
        </label>
        <label className="flex flex-col gap-1">Extended due date
          <DateInput aria-label="Extended due date" value={extendedTo} onChange={setExtendedTo} onStateChange={dates.watch("extendedTo", "Extended due date")} />
        </label>
        <label className="flex flex-col gap-1">States (blank for everywhere)
          <input aria-label="States" value={states} onChange={(e) => setStates(e.target.value)} placeholder="27, 29" className="border border-ps-border rounded px-2 py-1.5" />
        </label>
        <label className="flex flex-col gap-1 lg:col-span-2">Notification, as cited
          <input aria-label="Notification, as cited" value={notification} onChange={(e) => setNotification(e.target.value)} className="border border-ps-border rounded px-2 py-1.5" />
        </label>
        <label className="flex flex-col gap-1">Date of the notification
          <DateInput aria-label="Date of the notification" value={notifiedOn} onChange={setNotifiedOn} onStateChange={dates.watch("notifiedOn", "Date of the notification")} />
        </label>
        <label className="flex flex-col gap-1 lg:col-span-4">What was read, where and when
          <input aria-label="What was read, where and when" value={readFrom} onChange={(e) => setReadFrom(e.target.value)} className="border border-ps-border rounded px-2 py-1.5" />
        </label>
      </div>
      <Button type="button" size="sm" disabled={busy} onClick={() => record()}>Record the extension</Button>
      {notice && <p role="status" className="text-xs text-state-ready">{notice}</p>}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {rows === null ? null : rows.length === 0 ? (
        <EmptyState title="No extension is recorded"
          description="Every obligation carries the date its rule gives. Record one above when a notification extends a due date." />
      ) : (
        <ul className="divide-y divide-ps-border text-xs">
          {rows.map((r) => (
            <li key={r.id} className="py-2 flex items-start justify-between gap-3 flex-wrap">
              <div className="min-w-0">
                <p className="text-ps-ink font-medium">
                  {r.obligation_type}, periods from {formatDate(r.covers_from)} to {formatDate(r.covers_to)}: due {formatDate(r.extended_due_date)}
                  {r.state_codes?.length ? ` (states ${r.state_codes.join(", ")})` : " (everywhere)"}
                </p>
                <p className="text-ps-label">{r.notification}, dated {formatDate(r.notification_date)}. Read: {r.read_from}</p>
                {r.withdrawn_at && <p className="text-state-problem">Withdrawn on {formatDate(r.withdrawn_at)}: {r.withdrawn_reason}</p>}
              </div>
              {!r.withdrawn_at && (
                <WithdrawButton disabled={busy} onWithdraw={(reason) => withdraw(r, reason)} />
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function WithdrawButton({ disabled, onWithdraw }: { disabled: boolean; onWithdraw: (reason: string) => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  if (!open) return <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => setOpen(true)}>Withdraw</Button>;
  return (
    <span className="flex items-center gap-1.5">
      <input aria-label="Why it is withdrawn" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why"
        className="border border-ps-border rounded px-2 py-1 text-xs" />
      <Button type="button" size="sm" disabled={disabled || reason.trim().length < 3} onClick={() => onWithdraw(reason.trim())}>Withdraw it</Button>
    </span>
  );
}
