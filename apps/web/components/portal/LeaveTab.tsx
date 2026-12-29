"use client";

/**
 * AN EMPLOYEE'S OWN LEAVE (POST-B-154): what they have left, asking for leave, and, for somebody colleagues report to, deciding theirs. Who is asking is never sent: the
 * server resolves it from the sign-in. A client with no kinds of leave set up shows what its CA typed for the year, or that nothing is recorded.
 */
import { useCallback, useEffect, useState } from "react";
import { leaveApi, type MyLeave } from "@/lib/api/leave";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { Decide, LeaveDaysForm, LeftInWords, LINK, requestInWords, requestState } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const card = "bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm";

/** `typed` is the older page: the year's figures as the CA typed them, shown while the client has no kinds of leave of its own. */
export function LeaveTab({ typed }: { typed: React.ReactNode }) {
  const [data, setData] = useState<MyLeave | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await leaveApi.mine();
      const read = objectWithLists<MyLeave>(res.data, "kinds", "balances", "requests", "holidays", "waiting");
      if (read) setData(read); else setError("Couldn't read your leave.");
    } catch (e) {
      setError(failureSentence(e, "Couldn't read your leave.", "read"));
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, said: string, done?: () => void) {
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await send();
      if (!res.success) { setError(res.error || "That did not save."); return; }
      done?.();
      setNote(said);
      await load();
    } catch (e) {
      setError(failureSentence(e, "That did not save.", "write"));
    } finally {
      setBusy(false);
    }
  }

  if (!data) {
    return error
      ? <div className="space-y-3"><Callout tone="problem">{error}</Callout><button type="button" className={LINK} onClick={() => { void load(); }}>Try again</button></div>
      : <LoadingRegion label="Loading your leave"><SkeletonText lines={3} /></LoadingRegion>;
  }
  if (data.kinds.length === 0 && data.requests.length === 0 && data.waiting.length === 0) return <>{typed}</>;
  return (
    <div className="space-y-4">
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-xs text-ps-body">{note}</p>}
      {data.waiting.length > 0 && (
        <section aria-label="For you to decide" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">For you to decide ({data.waiting.length})</h2>
          {data.waiting.map((r) => <Decide key={r.id} row={r} busy={busy} whose onDecide={(body) => write(() => leaveApi.decideForColleague(r.id, body), body.approve ? "Approved." : "Refused.")} />)}
        </section>
      )}
      <section aria-label="Your leave" className={card}>
        <h2 className="text-sm font-semibold text-ps-ink">Your leave in {data.year}</h2>
        <dl className="space-y-1.5 text-xs">
          {data.balances.map((b) => (
            <div key={b.kind_id}>
              <div className="flex justify-between gap-3"><dt className="text-ps-body">{b.name}</dt><dd><LeftInWords line={b} /></dd></div>
              {b.why && <p className="text-2xs text-ps-label">{b.why}</p>}
            </div>
          ))}
        </dl>
        {asking
          ? <LeaveDaysForm kinds={data.kinds} busy={busy} action="Ask for leave" onCancel={() => setAsking(false)}
              onSend={(asked) => write(() => leaveApi.ask(asked), "Sent. You will see here when it is decided.", () => setAsking(false))} />
          : data.kinds.length > 0 && <Button size="sm" onClick={() => setAsking(true)}>Ask for leave</Button>}
      </section>
      {data.requests.length > 0 && (
        <section aria-label="What you asked for" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">What you asked for</h2>
          <ul className="space-y-2 text-xs text-ps-body">
            {data.requests.map((r) => (
              <li key={r.id}>
                <span className="font-medium text-ps-ink">{requestInWords(r, false)}</span> <span className="text-ps-label">· {requestState(r)}</span>
                {r.status === "asked" && (
                  <Button variant="plain" size="none" flight={flight} disabled={busy} className={`${LINK} ml-3`} onClick={() => write(() => leaveApi.withdraw(r.id), "Taken back.")}>Take it back</Button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {data.holidays.length > 0 && (
        <section aria-label="Holidays to come" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">Holidays to come</h2>
          <ul className="space-y-1 text-xs text-ps-body">{data.holidays.map((h) => <li key={h.on_date}>{formatDate(h.on_date)} · {h.name}</li>)}</ul>
        </section>
      )}
    </div>
  );
}
