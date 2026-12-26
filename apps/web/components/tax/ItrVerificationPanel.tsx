"use client";

/**
 * POST-A-908: whether a return recorded as filed has been verified, and how many days are left.
 *
 * EVERY SENTENCE IS THE SERVER'S (`domain/income_tax/return_verification`): how long the days run, which day the return then counts from, and
 * why none are counted for a return under the 2025 Act. This draws them, and records what the client did on the portal. It asks for no OTP and
 * no portal password, and nothing it does reaches the portal. The countdown is also a line on Deadlines, which closes when it is recorded here.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type ItrVerification, type ItrVerificationPayload } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { todayIstISO } from "@/lib/dates/format";

const TONE: Record<ItrVerification["state"], string> = {
  signed: "border-state-ready-border bg-state-ready-surface text-state-ready",
  verified: "border-state-ready-border bg-state-ready-surface text-state-ready",
  verified_late: "border-state-attention-border bg-state-attention-surface text-state-attention",
  waiting: "border-state-attention-border bg-state-attention-surface text-state-attention",
  lapsed: "border-state-attention-border bg-state-attention-surface text-state-attention",
  no_limit_held: "border-state-attention-border bg-state-attention-surface text-state-attention",
};

export function ItrVerificationPanel({ filingId, filedOn, mayRecord, mayAsk }: {
  filingId: string; filedOn: string | null;
  /** Someone who may approve income-tax returns, the pair the server asks for both writes. */
  mayRecord: boolean;
  /** The permission read has answered, so its absence can be said. */
  mayAsk: boolean;
}) {
  const [data, setData] = useState<ItrVerificationPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [how, setHow] = useState("");
  const [on, setOn] = useState("");
  const [takingBack, setTakingBack] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const dates = useDateProblems();

  const load = useCallback(async () => {
    try {
      const res = await api.itrVerification.get(filingId);
      if (!res?.success) throw new Error(res?.error ?? "Whether this return was verified could not be read.");
      setData(objectOrNull<ItrVerificationPayload>(res.data));
      setError(null);
    } catch (e) {
      setError(failureSentence(e, "Whether this return was verified could not be read.", "read"));
    }
  }, [filingId]);
  useEffect(() => {
    setData(null); setNote(null); setHow(""); setOn(""); setTakingBack(false); setReason("");
    load();
  }, [load]);

  async function send(write: () => ReturnType<typeof api.itrVerification.record>, failed: string) {
    if (busy) return;
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await write();
      if (!res?.success) throw new Error(res?.error ?? failed);
      setNote(res.data?.compliance_obligation?.message ?? null);
      setHow(""); setOn(""); setTakingBack(false); setReason("");
      await load();
    } catch (e) {
      setError(failureSentence(e, failed, "write"));
    } finally {
      setBusy(false);
    }
  }

  const said = data?.verification;
  if (!said) return error ? <p role="alert" className="text-2xs text-state-problem">{error}</p> : null;
  const ways = arrayOrEmpty<{ how: string; label: string; day_label: string }>(data?.ways);
  const way = ways.find((w) => w.how === how);
  const day = how === "digital_signature" ? filedOn ?? "" : on;

  return (
    <div className={`rounded-lg border p-3 space-y-2 ${TONE[said.state] ?? TONE.waiting}`}>
      <p className="text-xs font-medium">{said.label}</p>
      <p className="text-3xs">{said.sentence}</p>

      {!said.verified_on && mayRecord && (
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="itr-verified-how" className="text-3xs text-ps-label mb-1 block">How it was verified</label>
            <select id="itr-verified-how" value={how} onChange={(e) => setHow(e.target.value)}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-white text-ps-ink">
              <option value="">Choose</option>
              {ways.map((w) => <option key={w.how} value={w.how}>{w.label}</option>)}
            </select>
          </div>
          {way && how !== "digital_signature" && (
            <div>
              <label htmlFor="itr-verified-on" className="text-3xs text-ps-label mb-1 block">{way.day_label}</label>
              <DateInput id="itr-verified-on" value={on} onChange={setOn} notAfter={todayIstISO()}
                onStateChange={dates.watch("verified", way.day_label, { afterMax: true })}
                className="text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-white text-ps-ink" />
            </div>
          )}
          <Button variant="plain" size="none" disabled={busy || !how || !day}
            onClick={() => {
              if (dates.first) { dates.refuseWith(setError); return; }
              send(() => api.itrVerification.record(filingId, { how, verified_on: day }), "The verification could not be recorded.");
            }}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
            Record verification
          </Button>
        </div>
      )}

      {said.verified_on && mayRecord && !takingBack && (
        <button type="button" onClick={() => setTakingBack(true)} className="text-3xs underline">Recorded by mistake? Take it back</button>
      )}
      {said.verified_on && mayRecord && takingBack && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[12rem]">
            <label htmlFor="itr-verification-reason" className="text-3xs text-ps-label mb-1 block">Why it is being taken back</label>
            <input id="itr-verification-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
              className="w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-white text-ps-ink" />
          </div>
          <button type="button" onClick={() => { setTakingBack(false); setReason(""); }}
            className="text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-white text-ps-ink">Cancel</button>
          <Button variant="plain" size="none" disabled={busy || !reason.trim()}
            onClick={() => send(() => api.itrVerification.takeBack(filingId, { reason: reason.trim() }), "The verification could not be taken back.")}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
            Take it back
          </Button>
        </div>
      )}
      {mayAsk && !mayRecord && (
        <p className="text-3xs">Recording this needs permission to approve income-tax returns, so the button is not shown to you.</p>
      )}
      {note && <p className="text-3xs">{note}</p>}
      {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
    </div>
  );
}
