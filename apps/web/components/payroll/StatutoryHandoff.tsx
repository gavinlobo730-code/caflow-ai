"use client";

/**
 * THE STATUTORY HANDOFF — the screen a CA works from with the portal open.
 *
 * Track F, phase F3. Between books that are right and an obligation that is
 * closed there are seven steps: compute, emit the artefact, pre-flight, HAND
 * OFF, file, capture the acknowledgement, reconcile. Exactly one of them
 * belongs to the government. Six are ours, and this was the one nothing did.
 *
 * What it cost: settling one client-month meant opening the register for the
 * figures, Setup for the establishment code, Outputs for the file, the EPFO
 * portal, the ESIC portal, the state's own site, and a spreadsheet to remember
 * which of the three were done — then typing numbers from one into another with
 * nowhere to put the challan number that came back.
 *
 * WHAT THIS SCREEN DOES NOT HAVE, AND WILL NOT GET
 *
 *   - no password or username field
 *   - no OTP or EVC field
 *   - no embedded portal frame
 *
 * Not for EPFO, not for ESIC, not for any state. A credential box in this
 * product is a credential-capture surface whatever it is labelled, and an OTP
 * is typed on the portal — never in the software that prepared the return. The
 * same three refusals govern the GST filing demo and the Account Aggregator
 * consent flow, and they are asserted structurally in
 * apps/api/tests/test_the_handoff_says_what_goes_in_which_box.py rather than
 * left as an intention here.
 *
 * ZERO LOGIC. Every sentence on this screen is composed in apps/api
 * (domain/payroll/handoff.py) and rendered verbatim. That is not tidiness:
 * professional tax takes its due date from its own state's rules, ESI's
 * period is not the wage month, and a blocked EPFO month still offers its file
 * because the file is correct. Rebuilding any of those sentences in the browser
 * would be deciding a statutory question in a place with no tests.
 */

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle, Check, Copy, Download, ExternalLink, Info, Link2, Lock, Play,
} from "lucide-react";

import { api, request, type ApiResp, type HandoffObligation,
         type Remittance, type StatutoryHandoff as Handoff,
         type EsicMappedIpCheck, type StaleRemittanceLink, type UnmatchedRemittance } from "@/lib/api";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { useToast } from "@/components/ui/use-toast";
import { Callout } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { formatMonthYear, formatDate, todayIstISO } from "@/lib/dates/format";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { PRODUCT_NAME } from "../../lib/brand.ts";
import { statusWords } from "@/lib/text/statusWords";

type PayrollRun = { id: string; month: string; status: string };

type Note = { kind: "ok" | "warn" | "err"; text: string } | null;

/** What a recorded payment is for. */
function schemeName(r: Pick<Remittance, "scheme" | "state">): string {
  if (r.scheme === "esic") return "ESI";
  if (r.scheme === "lwf") return `Labour Welfare Fund — ${r.state ?? ""}`;
  return r.scheme === "epf" ? "PF" : `Professional tax — ${r.state ?? ""}`;
}

/** Integer paise to ₹, grouped the Indian way. Display only — every amount on
 *  the wire is paise and stays paise. */
function fmtPaise(paise: number): string {
  const sign = paise < 0 ? "-" : "";
  const abs = Math.abs(paise);
  const rupees = Math.floor(abs / 100);
  const p = abs % 100;
  const grouped = new Intl.NumberFormat("en-IN").format(rupees);
  return `${sign}₹${grouped}.${String(p).padStart(2, "0")}`;
}

/** Whole rupees, for the two files that carry rupees. NOT multiplied into
 *  paise first: the point of the figure is to match what the portal shows. */
function fmtRupees(rupees: number): string {
  return `₹${new Intl.NumberFormat("en-IN").format(rupees)}`;
}

// ─── one copyable identifier ────────────────────────────────────────────────

function IdentityRow({ label, value, note }: {
  label: string; value: string | null; note: string | null;
}) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* a browser that refuses the clipboard still shows the value */ }
  };
  return (
    <div className="flex items-start justify-between gap-3 py-1.5">
      <div className="min-w-0">
        <p className="text-2xs text-ps-label">{label}</p>
        {value ? (
          <p className="text-sm font-mono text-ps-ink break-all">{value}</p>
        ) : (
          <p className="text-xs text-state-attention">Not recorded</p>
        )}
        {note && <p className="text-3xs text-ps-hint mt-0.5">{note}</p>}
      </div>
      {value && (
        <button onClick={copy} title="Copy"
          className="shrink-0 px-2 py-1 border border-ps-border rounded-lg text-2xs
                     text-ps-body hover:bg-ps-bg flex items-center gap-1">
          {copied ? <Check size={11} /> : <Copy size={11} />}
          {copied ? "Copied" : "Copy"}
        </button>
      )}
    </div>
  );
}

// ─── recording what the portal gave back ────────────────────────────────────
//
// ONE field for the reference, one for the date, one for the amount. Nothing
// else, because nothing else comes back from a portal that a CA has to keep.

//
// EPF HAS TWO OF THESE (POST-A-267): the return, with its Return File ID, and the payment, with its TRRN. They are two acts at the portal and two
// records here, and only the payment closes the month's deposit on the compliance calendar.

function RecordBack({ obligation, clientId, runId, payment = false, onDone, onError }: {
  obligation: HandoffObligation;
  /** The month's PF payment, where the obligation keeps it apart from the return. */
  payment?: boolean;
  clientId: string;
  runId: string;
  onDone: (text: string, attention?: boolean) => void;
  onError: (text: string) => void;
}) {
  const [reference, setReference] = useState("");
  // Starts EMPTY (PRE-A-015): this date is the day the money left or the return was filed AT THE PORTAL. For ESI it is the payment date the month's deposit
  // obligation is judged on time or late by (a payment dated after the due date closes nothing) and the date stamped on it. It is the CA's statement and
  // recording lags the portal, so a date offered from the clock was the wrong date for whoever pressed Record without reading it. A day after today is refused.
  const [on, setOn] = useState("");
  const [amount, setAmount] = useState("");
  const [paid, setPaid] = useState(true);
  const [busy, setBusy] = useState(false);
  // The date is what a payment record is dated by: text that is not a date reads as blank and the record would go in without it, or be
  // refused with a word about a date that is in the box (frontend_ux-19).
  const dates = useDateProblems();
  // Said here, beside Record it, and withdrawn the moment the date is right (POST-A-381): handed to the page's note, the sentence stayed
  // after the date was put right, because the note is cleared by the next answer and nothing else.
  // A blank box is said the same way: derived from the box, so it goes once a date is typed.
  const missing = on ? null : "Date: enter the date of the payment or filing.";
  const refusal = useDateRefusal(dates.first ?? missing);

  // The PF RETURN's form. Its payment is recorded as every other scheme's is.
  const isEpf = obligation.scheme === "epf" && !payment;
  const referenceName = isEpf ? "Return File ID" : payment ? "TRRN" : "Challan number";
  // WHICH RETURN EPFO IS ACTUALLY EXPECTING. The server decides this
  // (domain/payroll/ecr_sequence.decide_returns) from what has already been
  // filed and who joined since — a Regular, a Supplementary, or both. The old
  // form asked from scratch and defaulted to Regular whatever the month needed,
  // and a Supplementary recorded as a Regular leaves the real one outstanding.
  const options = obligation.record_options.length
    ? obligation.record_options : ["regular"];
  const [returnType, setReturnType] = useState(options[0]);

  async function submit() {
    // A cleared box is not an unreadable one and reports no problem, but "" goes to the server as no date at all and the server dates the record
    // today (the filing and the payment alike): a payment date this screen invented, said as "Recorded." Ask for it instead.
    if (dates.first ?? missing) { refusal.refuse(); return; }
    const paise = amount.trim() ? paiseFromRupeeInput(amount) : 0;
    if (paise === null) {
      onError("That amount is not an amount. Type it as ₹ and paise — "
              + "1,25,000 or 125000.50 both work.");
      return;
    }
    setBusy(true);
    // What the server said became of the compliance calendar's deposit obligation, shown as written (POST-A-267): the browser
    // reads no state word and decides nothing about whether a month was paid in full.
    let calendarNote = "";
    let attention = false;
    try {
      if (isEpf) {
        // EPF has its own record (migration 335) with EPFO's own sequencing —
        // a Regular that is submitted but not approved BLOCKS the next month —
        // so it is not folded into the ESI/PT table.
        const res = (await api.payroll.recordEcrFiled(runId, {
          return_type: returnType,
          status: paid ? "approved" : "submitted",
          submitted_on: on,
          approved_on: paid ? on : undefined,
          // The RETURN's reference is the Return File ID the portal gives when the file passes its checks. The TRRN is the
          // challan's, issued after the return is approved, and this form records the return and not the payment (POST-A-518).
          return_file_id: reference.trim() || undefined,
        })) as ApiResp<unknown>;
        if (!res?.success) throw new Error(res?.error ?? "That did not save.");
      } else {
        const res = await api.payroll.recordRemittance(clientId, {
          scheme: obligation.scheme,
          wage_month: obligation.wage_month,
          state: obligation.state,
          status: paid ? "paid" : "submitted",
          submitted_on: on,
          paid_on: paid ? on : null,
          challan_number: reference.trim() || null,
          challan_date: paid ? on : null,
          amount_paise: paise,
          run_id: runId,
        });
        if (!res?.success) throw new Error(res?.error ?? "That did not save.");
        const answers = res.data?.compliance_obligations ?? [];
        calendarNote = answers.map((a) => a.message).join(" ");
        // The server's own judgement of whether somebody has something to do about it; the tone is its, not the browser's.
        attention = answers.some((a) => a.needs_action === true);
      }
      onDone(`Recorded. Nothing was transmitted — this only tells ${PRODUCT_NAME} `
             + "what you did on the portal."
             + (calendarNote ? ` ${calendarNote}` : ""), attention);
    } catch (e) {
      onError(e instanceof Error ? e.message : "That did not save.");
    } finally { setBusy(false); }
  }

  return (
    <div className="mt-3 rounded-xl border border-ps-border bg-ps-bg p-3 space-y-2">
      <p className="text-2xs font-semibold text-ps-ink">
        {payment || obligation.payment_only ? "After you pay" : "After you file"}: record {payment ? obligation.payment_record_back : obligation.record_back}
      </p>
      {isEpf && options.length > 1 && (
        <p className="text-3xs text-ps-hint">
          This month needs {options.length} returns. Record each one as you
          file it — a Supplementary recorded as a Regular leaves the real
          Regular outstanding, and EPFO will block next month.
        </p>
      )}
      <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
        {isEpf && (
          <div className="col-span-3 max-sm:col-span-1">
            <label className="block text-3xs text-ps-label mb-0.5">
              Return type
            </label>
            <select aria-label="Return type" value={returnType} onChange={(e) => setReturnType(e.target.value)}
              className="w-full border border-ps-border rounded-lg px-2 py-1.5 text-xs
                         outline-none focus:border-brand">
              <option value="regular">
                Regular — every active member for the month
              </option>
              <option value="supplementary">
                Supplementary — members added after the Regular was approved
              </option>
              <option value="revised">
                Revised — figures already submitted, corrected
              </option>
            </select>
          </div>
        )}
        <div>
          <label className="block text-3xs text-ps-label mb-0.5">
            {referenceName}
          </label>
          <input aria-label={referenceName} value={reference} onChange={(e) => setReference(e.target.value)}
            placeholder={isEpf ? "as shown under In-Process Returns" : "from the challan"}
            className="w-full border border-ps-border rounded-lg px-2 py-1.5 text-xs
                       outline-none focus:border-brand" />
        </div>
        <div>
          {/* One of these sits on the screen for each scheme, so it is named by an aria-label and not a shared id. */}
          <label className="block text-3xs text-ps-label mb-0.5">Date</label>
          <DateInput aria-label="Date of the payment or filing" value={on} notAfter={todayIstISO()} onChange={setOn}
            onStateChange={dates.watch("on", "Date", { afterMax: true })}
            className="w-full border border-ps-border rounded-lg px-2 py-1.5 text-xs
                       outline-none focus:border-brand" />
        </div>
        {!isEpf && (
          <div>
            <label className="block text-3xs text-ps-label mb-0.5">
              Amount paid (₹)
            </label>
            <input aria-label="Amount paid (₹)" value={amount} onChange={(e) => setAmount(e.target.value)}
              inputMode="decimal" placeholder="what left the bank"
              className="w-full border border-ps-border rounded-lg px-2 py-1.5 text-xs
                         outline-none focus:border-brand" />
          </div>
        )}
      </div>
      {/* The challan's figure, not ours: interest and damages under ESI Act
          s.39(5) can be added at the portal, and a CA reconciling the two needs
          the number that actually left the bank. */}
      {!isEpf && (
        <p className="text-3xs text-ps-hint">
          Enter what the challan says, not what we computed — interest or
          damages added at the portal are part of what left the bank.
          {payment && " If the month was paid on more than one challan, enter their total and the day the last was paid."}
        </p>
      )}
      {!payment && !obligation.payment_only && <label className="flex items-center gap-2 text-2xs text-ps-label">
        <input type="checkbox" checked={paid} onChange={(e) => setPaid(e.target.checked)} />
        {isEpf ? "You have approved the return statement on the portal — which is what clears the month"
               : "The money has gone — this is paid, not just filed"}
      </label>}
      {isEpf && !paid && (
        <p className="text-3xs text-ps-hint">
          A Regular that is submitted but not yet approved still BLOCKS the next
          month at EPFO. Come back and mark it approved once the portal does.
        </p>
      )}
      {refusal.shown && <p role="alert" className="text-xs text-state-problem">{refusal.shown}</p>}
      <Button variant="plain" size="none" onClick={submit} disabled={busy}
        className="px-3 py-1.5 text-xs bg-brand text-white rounded-lg
                   hover:bg-brand-dark disabled:opacity-40">
        {busy ? "Saving…" : "Record it"}
      </Button>
    </div>
  );
}

// ─── the pre-flight ESIC does and we did not (Track F, phase F1) ────────────
//
// ESIC's own filing manual: "successful transaction only when all the
// Employees' (who are currently mapped in the system) details are entered
// perfectly". The monthly upload is ALL OR NOTHING — a file missing one insured
// person is not partially imported, the WHOLE file is rejected, after the CA
// has assembled it, uploaded it and waited.
//
// So the portal's own mapped list is the authority for who must be in the file,
// and this compares the two before the CA goes anywhere near the upload.
//
// PASTED TEXT, NOT A FILE, and that is a decision rather than a shortcut.
// ESIC forbids uploading any sheet but the portal's own template, which is
// Excel 97-2003; reading one needs xlrd + xlwt + xlutils — two of them without
// a release since 2017, one of them parsing an untrusted upload inside the
// service that holds every client's ledger. A list of insurance numbers is a
// list of numbers.

function MappedIpCheck({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false);
  const [pasted, setPasted] = useState("");
  const [result, setResult] = useState<EsicMappedIpCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function check() {
    setBusy(true); setErr(null);
    try {
      const res = await api.payroll.esicMappedIpCheck(runId, pasted);
      if (!res?.success) throw new Error(res?.error ?? "That did not check.");
      // The narrowing goes round the WHOLE expression: `reconciliation` is a
      // field of the payload, not of the check, so wrapping `res.data` alone
      // would read it off the narrowed value and lose it.
      setResult(objectWithLists<EsicMappedIpCheck>(
        res.data?.reconciliation, "missing_from_file", "not_mapped_at_esic"));
    } catch (e) {
      setResult(null);
      setErr(e instanceof Error ? e.message : "That did not check.");
    } finally { setBusy(false); }
  }

  return (
    <div className="border-t border-ps-border pt-3">
      {!open ? (
        <button onClick={() => setOpen(true)}
          className="text-2xs text-link hover:underline">
          Check against ESIC&rsquo;s mapped list first →
        </button>
      ) : (
        <div className="space-y-2">
          <p className="text-2xs text-ps-label">
            Paste the insured persons mapped at ESIC, from the portal&rsquo;s own
            screen. Names alongside the numbers are fine. Nothing is stored —
            this is compared and discarded.
          </p>
          <textarea aria-label="Insured persons mapped at ESIC" value={pasted} onChange={(e) => setPasted(e.target.value)}
            rows={4} placeholder={"3113456789 ASHA KUMARI\n3113456790 BIMAL ROY"}
            className="w-full border border-ps-border rounded-lg px-2.5 py-2 text-xs
                       font-mono outline-none focus:border-brand" />
          <div className="flex items-center gap-2">
            <button onClick={check} disabled={busy}
              className="px-3 py-1.5 text-xs border border-ps-border rounded-lg
                         hover:bg-ps-bg text-ps-body disabled:opacity-40">
              {busy ? "Checking…" : "Check"}
            </button>
            <button onClick={() => { setOpen(false); setResult(null); setPasted(""); }}
              className="text-2xs text-ps-hint hover:text-ps-body">
              Close
            </button>
          </div>

          {err && <Callout tone="problem">{err}</Callout>}

          {result && (
            <div className={`rounded-lg px-3 py-2 border text-2xs ${
              result.would_be_rejected
                ? "bg-state-problem-surface border-state-problem-border text-state-problem"
                : result.not_mapped_at_esic.length
                  ? "bg-state-attention-surface border-state-attention-border text-state-attention"
                  : "bg-state-ready-surface border-state-ready-border text-state-ready"}`}>
              {/* Composed on the server — it carries ESIC's own rule, which a
                  sentence written here would lose. */}
              <p>{result.what_it_means}</p>
              {!!result.missing_from_file.length && (
                <p className="mt-1.5 font-mono text-3xs break-all">
                  Mapped, not in the file: {result.missing_from_file.join(", ")}
                </p>
              )}
              {!!result.not_mapped_at_esic.length && (
                <p className="mt-1.5 font-mono text-3xs break-all">
                  In the file, not mapped: {result.not_mapped_at_esic.join(", ")}
                </p>
              )}
              <p className="mt-1.5 text-3xs">
                {result.mapped_count} mapped at ESIC · {result.file_count} in the file
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}


// ─── one obligation ─────────────────────────────────────────────────────────

function ObligationCard({ o, clientId, runId, onChanged }: {
  o: HandoffObligation; clientId: string; runId: string; onChanged: () => void;
}) {
  const [note, setNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);

  /** The ECR and the ESIC return come back as TEXT with `problems` and
   *  `filable`. The file is downloaded from the endpoint that BUILDS it, not
   *  from anything cached here — there is one builder per return and the
   *  handoff must be looking at the same one. */
  async function download() {
    setBusy(true); setNote(null);
    try {
      const isEcr = o.scheme === "epf";
      const res = (await (isEcr ? api.payroll.runEcr(runId)
                                : api.payroll.runEsic(runId))) as {
        data?: { filename?: string; lines?: string; csv?: string };
      };
      const content = isEcr ? res?.data?.lines : res?.data?.csv;
      if (!content) { setNote({ kind: "err", text: "The server returned an empty file." }); return; }
      // Neither gets a byte-order mark — extra bytes break the parse on upload.
      const blob = new Blob([content],
        { type: isEcr ? "text/plain" : "text/csv" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res?.data?.filename ?? (o.artefact.filename ?? "return.txt");
      a.click();
      URL.revokeObjectURL(url);
      setNote({ kind: "ok", text: "Downloaded. Upload it on the portal yourself — "
                                  + "nothing has been transmitted." });
    } catch (e) {
      setNote({ kind: "err", text: e instanceof Error ? e.message : "That did not work." });
    } finally { setBusy(false); }
  }

  const recorded = o.recorded as (Remittance & { trrn?: string; return_file_id?: string; return_type?: string; status?: string }) | null;

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      {/* ── who, where, by when ─────────────────────────────────────────── */}
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ps-ink">{o.title}</p>
          <p className="text-2xs text-ps-label">
            {o.authority} · {o.period_label}
          </p>
          {o.statute && (
            <p className="text-3xs text-ps-hint mt-0.5">{o.statute}</p>
          )}
        </div>
        <div className="text-right shrink-0">
          {o.due_date ? (
            <p className="text-2xs text-ps-body">
              Due <span className="font-semibold">{formatDate(o.due_date)}</span>
            </p>
          ) : (
            <p className="text-2xs text-ps-hint">No due date shown</p>
          )}
          <p className="text-3xs text-ps-hint flex items-center gap-1 justify-end mt-0.5">
            {o.portal_host ? <ExternalLink size={9} /> : null}
            {o.portal_host || o.portal}
          </p>
        </div>
      </div>

      {/* Why there is no date, where there is none. A wrong date in a CA's
          calendar is worse than a missing one, and silence is worse than
          either — it reads as "nothing is due". */}
      {o.due_note && (
        <p className="text-2xs text-ps-label bg-ps-muted rounded-lg px-3 py-2
                      flex items-start gap-2">
          <Info size={12} className="mt-0.5 shrink-0 text-ps-label" />
          {o.due_note}
        </p>
      )}

      {/* ── what would be refused at the portal today ───────────────────── */}
      {o.blocking.map((b, i) => (
        <p key={i} className="text-2xs text-state-problem bg-state-problem-surface border border-state-problem-border
                              rounded-lg px-3 py-2 flex items-start gap-2">
          <Lock size={12} className="mt-0.5 shrink-0" />{b}
        </p>
      ))}

      {/* ── what changes what you do, but does not stop you ─────────────── */}
      {o.warnings.map((w, i) => (
        <p key={i} className="text-2xs text-state-attention bg-state-attention-surface border border-state-attention-border
                              rounded-lg px-3 py-2 flex items-start gap-2">
          <AlertTriangle size={12} className="mt-0.5 shrink-0" />{w}
        </p>
      ))}

      {/* ── 1. the identifiers the portal asks for ──────────────────────── */}
      <div className="border-t border-ps-border pt-2">
        <p className="text-3xs uppercase tracking-wide text-ps-hint mb-1">
          What identifies this filing
        </p>
        {o.identity.map((f) => (
          <IdentityRow key={f.label} label={f.label} value={f.value} note={f.note} />
        ))}
      </div>

      {/* ── 2. the figures the portal will show back ────────────────────── */}
      <div className="border-t border-ps-border pt-2">
        <p className="text-3xs uppercase tracking-wide text-ps-hint mb-1">
          Check these against the portal before you submit
        </p>
        <div className="ps-table-scroll">
          <table className="w-full text-xs">
            <tbody>
              {o.confirm.map((f) => (
                <tr key={f.label} className="border-b border-ps-border last:border-0">
                  <td className="py-1.5 pr-2 text-ps-label align-top">
                    {f.label}
                    {f.note && (
                      <span className="block text-3xs text-ps-hint">{f.note}</span>
                    )}
                  </td>
                  <td className="py-1.5 text-right font-mono text-ps-ink align-top
                                 whitespace-nowrap">
                    {f.amount_paise !== null ? fmtPaise(f.amount_paise)
                     : f.rupees !== null ? fmtRupees(f.rupees)
                     : f.count !== null ? f.count
                     : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* ESIC only: the portal checks the file against its OWN mapped list and
          rejects the whole upload over one missing person. EPF and PT have no
          equivalent — EPFO takes the members from the file itself. */}
      {o.scheme === "esic" && o.artefact.available && <MappedIpCheck runId={runId} />}

      {/* ── 3. the file ─────────────────────────────────────────────────── */}
      <div className="border-t border-ps-border pt-3">
        {o.artefact.available ? (
          <button onClick={download} disabled={busy}
            className="px-3 py-1.5 text-xs border border-ps-border rounded-lg
                       hover:bg-ps-bg text-ps-body disabled:opacity-40
                       flex items-center gap-1.5">
            <Download size={12} />
            {busy ? "Building…" : `Download ${o.artefact.filename}`}
          </button>
        ) : (
          <p className="text-2xs text-ps-label bg-ps-bg rounded-lg px-3 py-2">
            {o.artefact.why_not}
          </p>
        )}
        {note && (
          <p className={`text-2xs mt-2 px-3 py-2 rounded-lg ${
            note.kind === "ok" ? "bg-state-ready-surface text-state-ready"
            : note.kind === "warn" ? "bg-state-attention-surface text-state-attention"
            : "bg-state-problem-surface text-state-problem"}`}>{note.text}</p>
        )}
      </div>

      {/* ── 4. what came back ───────────────────────────────────────────── */}
      {recorded ? (
        <div className="border-t border-ps-border pt-3">
          <p className="text-2xs text-state-ready bg-state-ready-surface border border-state-ready-border
                        rounded-lg px-3 py-2 flex items-start gap-2">
            <Check size={12} className="mt-0.5 shrink-0" />
            <span>
              Recorded as {o.payment_only ? "paid" : "filed"}
              {recorded.return_type ? ` — ${recorded.return_type} return` : ""}
              {recorded.return_file_id ? ` — Return File ID ${recorded.return_file_id}` : ""}
              {recorded.trrn ? ` — TRRN ${recorded.trrn}` : ""}
              {recorded.challan_number ? ` — challan ${recorded.challan_number}` : ""}
              {typeof recorded.amount_paise === "number" && recorded.amount_paise > 0
                ? ` — ${fmtPaise(recorded.amount_paise)}` : ""}
              {recorded.status ? ` (${recorded.status})` : ""}
              {/* The link to the payment entry is what separates "nobody has
                  paid this" from "paid and never matched to its bank line".
                  Both look uncleared on the ledger without it. */}
              {recorded.status === "paid" && !recorded.journal_entry_id
                && o.scheme !== "epf"
                ? " · not yet matched to a bank payment" : ""}
            </span>
          </p>
          {/* A register you can only add to is a register that is wrong the
              first time somebody records a challan against the wrong month.
              RETRACT is a SOFT delete on the server — the challan number, the
              date and the amount that left the bank are held nowhere else, so
              a row that simply vanished would leave no trace that a liability
              had ever been reported settled.

              EPF's RETURN is deliberately absent: its record is
              epfo_ecr_filings, which carries EPFO's own month-wise sequence,
              and retracting a month there unblocks the next one. That is a
              different act with a different consequence and it has its own
              path. Its PAYMENT, below, is retracted like the others. */}
          {o.scheme !== "epf" && recorded.id && (
            <Retract clientId={clientId} remittanceId={recorded.id}
              onDone={(text, attention) => { setNote({ kind: attention ? "warn" : "ok", text }); onChanged(); }}
              onError={(text) => setNote({ kind: "err", text })} />
          )}
        </div>
      ) : (
        <RecordBack obligation={o} clientId={clientId} runId={runId}
          onDone={(text, attention) => { setNote({ kind: attention ? "warn" : "ok", text }); onChanged(); }}
          onError={(text) => setNote({ kind: "err", text })} />
      )}

      {/* ── 5. the PF payment, an act apart from the return ─────────────── */}
      {o.payment_recorded ? (
        <div className="border-t border-ps-border pt-3">
          <p className="text-2xs text-state-ready bg-state-ready-surface border border-state-ready-border
                        rounded-lg px-3 py-2 flex items-start gap-2">
            <Check size={12} className="mt-0.5 shrink-0" />
            <span>
              Recorded as paid on {formatDate(o.payment_recorded.paid_on)}
              {o.payment_recorded.challan_number ? ` — TRRN ${o.payment_recorded.challan_number}` : ""}
              {o.payment_recorded.amount_paise > 0 ? ` — ${fmtPaise(o.payment_recorded.amount_paise)}` : ""}
              {o.payment_recorded.journal_entry_id ? "" : " · not yet matched to a bank payment"}
            </span>
          </p>
          <Retract clientId={clientId} remittanceId={o.payment_recorded.id} paymentOnly
            onDone={(text, attention) => { setNote({ kind: attention ? "warn" : "ok", text }); onChanged(); }}
            onError={(text) => setNote({ kind: "err", text })} />
        </div>
      ) : o.payment_record_back ? (
        <RecordBack obligation={o} clientId={clientId} runId={runId} payment
          onDone={(text, attention) => { setNote({ kind: attention ? "warn" : "ok", text }); onChanged(); }}
          onError={(text) => setNote({ kind: "err", text })} />
      ) : null}
    </div>
  );
}

// ─── retract one recorded in error ──────────────────────────────────────────
//
// Two clicks, not one, and the second one says what it destroys. Recording a
// remittance is how PracticeSync learns a statutory liability was settled; the
// wrong month or the wrong scheme leaves a real liability looking paid, which
// is the failure that matters, so undoing it has to be possible. But the
// challan number, the date and the amount are held nowhere else, so the
// confirmation names them rather than asking "are you sure?".

function Retract({ clientId, remittanceId, paymentOnly = false, onDone, onError }: {
  clientId: string; remittanceId: string;
  /** A PF payment: its return has a record of its own, which this leaves alone. */
  paymentOnly?: boolean;
  onDone: (text: string, attention?: boolean) => void; onError: (text: string) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  async function go() {
    setBusy(true);
    try {
      const res = await api.payroll.retractRemittance(clientId, remittanceId);
      if (!res.success) throw new Error(res.error ?? "That did not work.");
      const calendarNote = res.data?.calendar_note ?? "";
      onDone((paymentOnly ? "Retracted. The payment is no longer recorded, and the return's own record is unchanged — nothing "
                          : "Retracted. The return is no longer recorded as filed — nothing ")
             + "was transmitted, at the time or now."
             + (calendarNote ? ` ${calendarNote}` : ""), calendarNote !== "");
      setConfirming(false);
    } catch (e) {
      onError(e instanceof Error ? e.message : "That did not work.");
    } finally { setBusy(false); }
  }

  if (!confirming) {
    return (
      <button type="button" onClick={() => setConfirming(true)}
        className="mt-2 text-2xs text-ps-label hover:text-state-problem underline
                   underline-offset-2">
        Recorded in error? Retract
      </button>
    );
  }
  return (
    <div className="mt-2 rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2
                    space-y-2">
      <p className="text-2xs text-state-attention">
        This removes {PRODUCT_NAME}&apos;s record that {paymentOnly ? "the month's PF was paid" : "the return was filed and the challan paid"}. It does not undo anything at the portal, and it does not
        touch the ledger — if a bank entry paid this, that entry stays. It does not
        change the compliance calendar either: if this entry closed the month&apos;s
        obligation there, that obligation stays filed until someone who may approve Compliance reopens it from
        Deadlines or the client&apos;s Compliance tab.
      </p>
      <div className="flex items-center gap-2">
        <Button variant="plain" size="none" type="button" onClick={go} disabled={busy}
          className="text-2xs font-semibold text-white bg-state-problem hover:bg-state-problem/90
                     disabled:opacity-50 rounded-md px-3 py-1.5">
          {busy ? "Retracting…" : "Yes, retract it"}
        </Button>
        <button type="button" onClick={() => setConfirming(false)} disabled={busy}
          className="text-2xs text-ps-label hover:text-ps-ink px-2 py-1.5">
          Keep it
        </button>
      </div>
    </div>
  );
}

// ─── what was paid and never tied back (Track F, phase F4) ──────────────────
//
// THE QUESTION, and it is the reason migration 365 carries a journal_entry_id
// at all: on the ledger, a statutory liability NOBODY HAS PAID and one that was
// PAID AND NEVER TIED BACK look identical. Both sit uncleared on ESI Payable at
// year end, and a CA closing the books has to open the bank statement to tell
// them apart, one account at a time.
//
// LINKING IS NOT POSTING. The PATCH behind the button writes a reference and
// nothing else — bank_posting_service.post already wrote Dr <liability> /
// Cr Bank when the CA passed the bank statement line, and a posting from here
// as well would debit the statutory liability twice.
//
// CLIENT-WIDE, not month-wide, deliberately: an unmatched September remittance
// is still unmatched while the CA is working on October, and a list that
// followed the month picker would hide exactly the rows somebody has forgotten.

function UnmatchedRemittances({ clientId, onLinked }: {
  clientId: string; onLinked: () => void;
}) {
  const [rows, setRows] = useState<UnmatchedRemittance[]>([]);
  // Remittances TIED to an entry that no longer records the payment (POST-A-272): listed apart, in the server's words, with the one thing
  // that can be done about them, taking the link back. An older server sends none.
  const [stale, setStale] = useState<StaleRemittanceLink[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<Note>(null);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api.payroll.remittanceReconciliation(clientId);
      setRows(res?.success ? (res.data?.unmatched ?? []) : []);
      setStale(res?.success ? (res.data?.stale_links ?? []) : []);
    } catch { setRows([]); setStale([]); }
    finally { setLoaded(true); }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function link(remittanceId: string, journalEntryId: string) {
    setBusy(remittanceId); setNote(null);
    try {
      const res = await api.payroll.linkRemittancePayment(
        clientId, remittanceId, journalEntryId);
      if (!res?.success) throw new Error(res?.error ?? "That did not link.");
      setNote({ kind: "ok", text: "Matched. The liability now shows which "
                                  + "entry cleared it." });
      await load();
      onLinked();
    } catch (e) {
      setNote({ kind: "err", text: e instanceof Error ? e.message : "That did not link." });
    } finally { setBusy(null); }
  }

  async function unlink(remittanceId: string) {
    setBusy(remittanceId); setNote(null);
    try {
      const res = await api.payroll.unlinkRemittancePayment(clientId, remittanceId);
      if (!res?.success) throw new Error(res?.error ?? "The link was not taken back.");
      setNote({ kind: "ok", text: "The link was taken back. The remittance is listed again below with the entries that could be its payment." });
      await load();
      onLinked();
    } catch (e) {
      setNote({ kind: "err", text: e instanceof Error ? e.message : "The link was not taken back." });
    } finally { setBusy(null); }
  }

  // Nothing outstanding is the ordinary state, and an empty panel on every
  // screen teaches people to stop reading it.
  if (!loaded || (rows.length === 0 && stale.length === 0)) return null;

  return (
    <div className="bg-white rounded-xl border border-state-attention-border p-4 space-y-3">
      {/* Above both lists: a refusal of either action is shown whichever list is on screen. */}
      {note && (
        <p className={`text-2xs px-3 py-2 rounded-lg ${
          note.kind === "ok" ? "bg-state-ready-surface text-state-ready"
          : "bg-state-problem-surface text-state-problem"}`}>{note.text}</p>
      )}
      {stale.length > 0 && (
        <div className="space-y-2" aria-label="Remittances tied to an entry that no longer records the payment, or that could not be checked">
          <p className="text-sm font-semibold text-ps-ink">
            Tied to an entry that no longer records the payment, or that could not be checked ({stale.length})
          </p>
          {stale.map((r) => (
            <div key={r.id} className="border-t border-ps-border pt-2">
              <div className="flex items-baseline justify-between gap-3 flex-wrap">
                <p className="text-xs text-ps-ink">
                  <span className="font-semibold">
                    {schemeName(r)}
                  </span>
                  {" · "}{formatMonthYear(r.wage_month)}
                  {r.challan_number ? ` · challan ${r.challan_number}` : ""}
                </p>
                <p className="text-xs font-mono text-ps-ink">{fmtPaise(r.amount_paise)}</p>
              </div>
              {/* The server's own words: the label says what the entry is now and the note says what to do. */}
              <p className="text-2xs text-ps-ink mt-1 font-medium">{r.ledger_link.label}</p>
              {r.ledger_link.note && <p className="text-3xs text-ps-label mt-0.5">{r.ledger_link.note}</p>}
              {r.ledger_link.can_take_back && (
                <Button variant="plain" size="none" onClick={() => unlink(r.id)} disabled={busy !== null}
                  className="mt-1.5 px-2.5 py-1 text-2xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
                  {busy === r.id ? "Taking back…" : "Take the link back"}
                </Button>
              )}
            </div>
          ))}
        </div>
      )}

      {rows.length > 0 && (<>
      <div>
        <p className="text-sm font-semibold text-ps-ink">
          Paid, but not yet matched to a bank payment ({rows.length})
        </p>
        <p className="text-2xs text-ps-label mt-0.5">
          On the ledger these look exactly like a liability nobody has paid.
          Matching one records WHICH entry cleared it — it posts nothing, and
          the entry itself is unchanged.
        </p>
      </div>

      {rows.map((r) => (
        <div key={r.id} className="border-t border-ps-border pt-3">
          <div className="flex items-baseline justify-between gap-3 flex-wrap">
            <p className="text-xs text-ps-ink">
              <span className="font-semibold">
                {schemeName(r)}
              </span>
              {" · "}{formatMonthYear(r.wage_month)}
              {r.challan_number ? ` · challan ${r.challan_number}` : ""}
            </p>
            <p className="text-xs font-mono text-ps-ink">
              {fmtPaise(r.amount_paise)}
            </p>
          </div>
          <p className="text-3xs text-ps-hint">
            Paid {formatDate(r.paid_on)}
          </p>

          {r.candidates.length === 0 ? (
            <p className="text-2xs text-ps-label mt-2 bg-ps-bg rounded-lg px-3 py-2">
              No entry in the books clears this liability around that date. Either
              the bank line has not been passed yet, or the payment went through
              a different account — pass the statement line first, then come back.
            </p>
          ) : (
            <div className="mt-2 space-y-1.5">
              {r.candidates.map((c) => (
                <div key={c.journal_entry_id}
                  className="flex items-start justify-between gap-3 rounded-lg
                             border border-ps-border px-3 py-2">
                  <div className="min-w-0">
                    <p className="text-2xs text-ps-ink">
                      <span className={`inline-block px-1.5 py-0.5 rounded mr-1.5
                        text-3xs font-semibold uppercase tracking-wide ${
                        c.grade === "exact" ? "bg-state-ready-surface text-state-ready"
                                            : "bg-ps-muted text-ps-label"}`}>
                        {c.grade}
                      </span>
                      {formatDate(c.entry_date)}
                      {c.reference_no ? ` · ${c.reference_no}` : ""}
                    </p>
                    {/* The sentence is composed on the server. It carries the
                        statutory reasoning — that interest on a late challan
                        rides on the same payment — which a string built here
                        would lose. */}
                    <p className="text-3xs text-ps-label mt-0.5">{c.reason}</p>
                  </div>
                  <Button variant="plain" size="none" onClick={() => link(r.id, c.journal_entry_id)}
                    disabled={busy !== null}
                    className="shrink-0 px-2.5 py-1 text-2xs border border-ps-border
                               rounded-lg hover:bg-ps-bg text-ps-body
                               disabled:opacity-40 flex items-center gap-1">
                    <Link2 size={11} />
                    {busy === r.id ? "Matching…" : "This one"}
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
      </>)}
    </div>
  );
}


// ─── the screen ─────────────────────────────────────────────────────────────

export default function StatutoryHandoff({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [runId, setRunId] = useState("");
  const [handoff, setHandoff] = useState<Handoff | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const { toast } = useToast();

  useEffect(() => {
    (async () => {
      try {
        const res = await request<ApiResp<PayrollRun[]>>(
          `/api/payroll/runs?client_id=${clientId}`);
        const list = res?.data ?? [];
        setRuns(list);
        // A draft run has nothing to hand off — the returns report
        // contributions actually made — so open on the newest released month
        // rather than on a month the server will refuse.
        setRunId((list.find((r) => r.status === "finalized" || r.status === "paid")
                  ?? list[0])?.id ?? "");
      } catch { /* the empty state below says it */ }
      finally { setLoading(false); }
    })();
  }, [clientId]);

  const run = runs.find((r) => r.id === runId);
  // The one predicate the render-gating message below already used, reused
  // rather than restated: a draft or review run has nothing to hand off — the
  // returns report contributions actually made — and `run_handoff` refuses it
  // with a 409 (apex-payroll-yearend-08). Calling it anyway wasted a round
  // trip for a state this component can already see, and before the backend
  // fix above it also surfaced as a raw FastAPI {"detail": ...} body the
  // envelope check just below could not read into `res.error`.
  const isReleased = !!run && (run.status === "finalized" || run.status === "paid");

  const load = useCallback(async () => {
    if (!runId || !isReleased) { setHandoff(null); return; }
    setErr(null);
    try {
      const res = await api.payroll.runHandoff(runId);
      if (!res?.success) throw new Error(res?.error ?? "That did not load.");
      setHandoff(objectWithLists<Handoff>(res.data, "obligations"));
    } catch (e) {
      setHandoff(null);
      setErr(e instanceof Error ? e.message : "That did not load.");
    }
  }, [runId, isReleased]);

  useEffect(() => { load(); }, [load]);

  if (loading) {
    return <LoadingRegion label="Loading the statutory hand-off" className="p-5"><SkeletonText lines={4} /></LoadingRegion>;
  }
  if (!runs.length) {
    return (
      <EmptyState
        icon={<Play size={28} />}
        className="py-10"
        title="No payroll runs yet"
        description="What is due on each portal is worked out from a run, so compute one on the Register tab first."
        action={
          <EmptyStateActions>
            <EmptyStateAction requires={["payroll", "write"]} icon={<Play size={14} />} label="Go to Register"
              href={`/clients/${clientId}/payroll?tab=register`} />
          </EmptyStateActions>
        }
      />
    );
  }

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <label className="text-2xs text-ps-label">Month</label>
        <select aria-label="Month" value={runId} onChange={(e) => setRunId(e.target.value)}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm
                     outline-none focus:border-brand">
          {runs.map((r) => (
            <option key={r.id} value={r.id}>{formatMonthYear(r.month)} · {statusWords(r.status)}</option>
          ))}
        </select>
      </div>

      {/* The one sentence that has to survive every redesign of this screen. */}
      <p className="text-2xs text-ps-label bg-brand-surface border border-brand-light
                    rounded-xl px-3 py-2">
        You file these yourself, on the portals. {PRODUCT_NAME} computes the
        figures, builds the files and remembers what you filed — it transmits
        nothing, and it will never ask you for a portal password or an OTP.
        Those are typed on the portal, never here.
      </p>

      {err && (
        <p className="text-xs px-3 py-2 rounded-lg bg-state-attention-surface text-state-attention">
          {err}
        </p>
      )}

      {/* Client-wide, above the month. See UnmatchedRemittances — it renders
          nothing when there is nothing outstanding. */}
      <UnmatchedRemittances clientId={clientId} onLinked={load} />

      {handoff?.unattributed_pt_paise ? (
        <p className="text-2xs text-state-problem bg-state-problem-surface border border-state-problem-border
                      rounded-xl px-3 py-2">
          {fmtPaise(handoff.unattributed_pt_paise)} of professional tax was
          withheld from employees with no state recorded, so it belongs to no
          authority on this screen. Set their PT state under Inputs and
          recompute the month.
        </p>
      ) : null}

      {handoff?.obligations?.length ? (
        // A card is about ONE month. Its key is the run its own figures came from (the obligation keys are "epf", "esic" and "professional_tax:<state>" in every month),
        // so choosing another month starts every card clean: what was typed for November (the challan, the date, the amount, a Supplementary chosen for EPF) is not
        // offered for October. It records against that same run, and not against the month selected a moment ago while the new month's figures are still on their way.
        handoff.obligations.map((o) => (
          <ObligationCard key={`${handoff.run_id || runId}:${o.key}`} o={o} clientId={clientId} runId={handoff.run_id || runId}
            onChanged={() => { load(); toast({ title: "Recorded" }); }} />
        ))
      ) : !err ? (
        <p className="text-xs text-ps-hint">
          {run && !isReleased
            ? "This month is still a draft. The returns report contributions "
              + "actually made, so finalise it under Release first."
            : "Nothing statutory arises from this month."}
        </p>
      ) : null}
    </div>
  );
}
