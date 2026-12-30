"use client";

import { useEffect, useMemo, useState } from "react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit, doing: Doing = "read") {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  // The walk-through itself only READS: it transmits and records nothing, so a request that failed says that no result came
  // back. Its one write is the record step at the end (POST-A-649), sent as a write, so a failure there is never retried and
  // says the filing may or may not have been recorded.
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

/** One probe for "what can this build demo", shared by every module screen so
 *  no page ever offers a File-demo button the server would refuse. */
export async function fetchFilingDemoCapabilities(): Promise<{ enabled: boolean; flows: string[] }> {
  try {
    const r = await apiFetch("/api/filing-demo/capabilities");
    if (!r.success) return { enabled: false, flows: [] };
    const d = r.data as { enabled?: boolean; flows?: string[] };
    return { enabled: Boolean(d.enabled), flows: d.flows ?? [] };
  } catch {
    // A capability that cannot be confirmed is treated as absent — showing a
    // control on a failed probe is how the dead demo button happened.
    return { enabled: false, flows: [] };
  }
}

/**
 * The one renderer for every filing-demo walk-through.
 *
 * The server (services/filing_demo/) builds each flow as a list of stages in
 * a small fixed vocabulary — summary, table, warning, declaration, signature,
 * otp, transmit, result — in the REAL portal's order for that filing. This
 * component renders whatever it is given, so a new statutory flow is a new
 * server-side definition and zero new UI.
 *
 * Three behaviours are built in rather than per-flow:
 *   - a declaration gates progress until ticked and a signatory is chosen,
 *     exactly as the portals keep their file buttons disabled;
 *   - a signature method with otp=true routes through the otp stage (EVC,
 *     Aadhaar OTP); one with otp=false (a digital signature) skips it;
 *   - the transmit stage plays its steps on a timer and advances itself.
 *
 * THE OTP STAGE HAS NO INPUT, DELIBERATELY. It used to take six digits and
 * accept any of them. The step is real and stays in the sequence — but a box
 * in this app that accepts a portal OTP is a credential-capture surface
 * whatever it is labelled (CLAUDE.md says so about real filing, and a demo
 * that trains the habit is how the habit arrives). It is also the more
 * faithful rendering: the code is typed on gst.gov.in or incometax.gov.in,
 * never in the software that prepared the return, so a field here taught the
 * step in the wrong PLACE. This is the one point where the walk-through is
 * deliberately less imitative than the portal.
 *
 * And FIVE things are unconditional, because they are the terms the demo
 * exists under, and the component has no code path that omits any of them:
 * the DEMO banner never scrolls away; the transmit stage says nothing is
 * being sent while it plays; the result panel says in its own heading that
 * this is what the portal WOULD have shown; the realistic reference always
 * carries its SPECIMEN badge and note; and the truth lines (nothing filed,
 * how to file for real, what changes when it is) always render.
 */

import { FILING_POSTURE, type FilingPosture } from "@/lib/filing/posture";
import { fetchBounded, jsonPlain, type Doing, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { PRODUCT_NAME } from "../lib/brand.ts";
import type { Body } from "@/lib/api/contract";

interface Figure { label: string; paise?: number; text?: string }
interface Cell { text?: string; paise?: number }
interface SignatureMethod { key: string; label: string; note: string; otp: boolean }
interface Stage {
  kind: "summary" | "table" | "warning" | "declaration" | "signature" | "otp" | "transmit" | "result";
  title?: string; note?: string; figures?: Figure[]; cta?: string;
  columns?: string[]; rows?: Cell[][]; footer?: Cell[] | null;
  text?: string; signatory_label?: string; signatory_options?: string[];
  methods?: SignatureMethod[]; prompt?: string;
  steps?: { key: string; label: string }[];
  authority?: string; reference_label?: string; specimen?: string;
  specimen_note?: string; filed_line?: string; truth?: string[];
}

export interface FilingDemoScript {
  simulated: boolean; filed: boolean; flow: string;
  title: string; subtitle: string; acknowledgement: string;
  real_channel: { how: string; software_permitted: boolean; note: string };
  /** The registration that gates real filing for this flow, and what the CA
   *  will do differently once it exists. Required server-side — see
   *  services/filing_demo/common.envelope. */
  when_this_is_real: string;
  stages: Stage[]; disclaimer: string;
  /** The product's filing position, worded once in
   *  `apps/api/domain/filing_posture.py` and served with every script.
   *  Optional so a frontend ahead of its backend still renders — it falls
   *  back to `lib/filing/posture`, which that module's own guard pins. */
  posture?: FilingPosture;
  /** Whether this walk-through may end by recording the return as filed in PracticeSync, as a simulation (POST-A-649). The
   *  server decides it (the flow records, and this person may approve its returns); a screen never infers it. */
  recordable?: boolean;
}

function rupees(paise: number) {
  const sign = paise < 0 ? "-" : "";
  return `${sign}₹${(Math.abs(paise) / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function cell(c: Cell) {
  return c.paise !== undefined ? rupees(c.paise) : (c.text ?? "");
}

const DemoBadge = () => (
  <span className="ml-2 align-middle text-3xs font-bold px-1.5 py-0.5 rounded bg-state-attention text-white">DEMO</span>
);

export default function FilingDemoWizard({
  flow, clientId, refData, onClose,
}: {
  flow: string;
  clientId: string;
  /** Flow-specific addressing, e.g. { return_id } or { quarter, fy }. */
  refData: Record<string, unknown>;
  onClose: () => void;
}) {
  const [script, setScript] = useState<FilingDemoScript | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [idx, setIdx] = useState(0);

  const [declared, setDeclared] = useState(false);
  const [signatory, setSignatory] = useState("");
  const [method, setMethod] = useState<SignatureMethod | null>(null);
  // No OTP state. There is no OTP field — see the header. Removing the state
  // as well as the input is the point: a component that still holds a
  // six-digit value is one edit away from rendering a box for it again.
  const [done, setDone] = useState(-1);
  // The record step (POST-A-649): the answer the server gave, or why it did not record.
  const [recorded, setRecorded] = useState<{ reference: string; sentence: string } | null>(null);
  const [recordError, setRecordError] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);

  async function recordTheFiling() {
    if (recording || recorded) return;
    setRecording(true);
    setRecordError(null);
    try {
      const r = await apiFetch(`/api/filing-demo/${flow}/record`, {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, ref: refData } satisfies Body<"POST /api/filing-demo/{flow}/record">),
      }, "write");
      if (!r.success) { setRecordError(r.error ?? "The filing was not recorded."); return; }
      const d = r.data as { reference?: string; recorded?: string };
      setRecorded({ reference: d.reference ?? "", sentence: d.recorded ?? "" });
    } catch (e) {
      setRecordError(e instanceof Error ? e.message : "The filing was not recorded.");
    } finally {
      setRecording(false);
    }
  }

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await apiFetch(`/api/filing-demo/${flow}/preview`, {
          method: "POST",
          body: JSON.stringify({ client_id: clientId, ref: refData } satisfies Body<"POST /api/filing-demo/{flow}/preview">),
        });
        if (cancelled) return;
        if (!r.success) { setError(r.error ?? "Could not start the demo."); return; }
        setScript(r.data as FilingDemoScript);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not start the demo.");
      }
    })();
    return () => { cancelled = true; };
    // refData is stable for the life of one wizard mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flow, clientId]);

  const stages = useMemo(() => script?.stages ?? [], [script]);
  const stage = stages[idx];

  /** The served wording wins; `lib/filing/posture` is the fallback for the
   *  redeploy window AND for the moment before the fetch returns — the banner
   *  renders immediately and unconditionally, so there is no frame in which
   *  this modal could be mistaken for a real filing. */
  const posture = script?.posture ?? FILING_POSTURE;

  /** Next stage index, skipping the otp stage when the chosen method needs none. */
  function nextFrom(i: number, chosen: SignatureMethod | null): number {
    let n = i + 1;
    if (stages[n]?.kind === "otp" && chosen && !chosen.otp) n += 1;
    return n;
  }
  const advance = () => setIdx((i) => nextFrom(i, method));
  const back = () => setIdx((i) => {
    let p = i - 1;
    if (stages[p]?.kind === "otp" && method && !method.otp) p -= 1;
    return Math.max(0, p);
  });

  // The transmit stage plays itself. Paced for legibility, not to imitate a
  // real round trip — nothing is being transmitted.
  useEffect(() => {
    if (stage?.kind !== "transmit") return;
    const steps = stage.steps ?? [];
    let cancelled = false;
    const timers = steps.map((_, i) =>
      setTimeout(() => { if (!cancelled) setDone(i); }, 650 * (i + 1)));
    timers.push(setTimeout(() => {
      if (!cancelled) setIdx((i) => i + 1);
    }, 650 * (steps.length + 1)));
    return () => { cancelled = true; timers.forEach(clearTimeout); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage?.kind, idx]);

  return (
    // The shared dialog (POST-A-130): named, modal, Tab kept inside, Escape closes it, focus given back. The walk-through transmits and
    // writes nothing; its one write is the record step at the end (POST-A-649), and while that is out Escape, the backdrop, the X and
    // Close are all held, so the person cannot leave without learning whether the filing was recorded. Its name is neutral on purpose:
    // what this is, is said by the banner under it, in the server's words.
    <Modal title="Filing walk-through" maxWidthClass="max-w-2xl" onClose={recording ? () => {} : onClose}
      footer={<>
        <span className="mr-auto text-2xs text-ps-hint">
          {stage?.kind === "result" ? "Nothing was transmitted." : "Step through as the portal would."}
        </span>
        <button onClick={recording ? () => {} : onClose} disabled={recording}
          className="px-3 py-1.5 text-sm border rounded hover:bg-ps-bg disabled:opacity-60">Close</button>
      </>}>
        {/* Never scrolls away: whoever glances at this screen — including the
            person who did not watch it start — has to see what it is.
            `-top-4 -mx-4`: the shared dialog's scrolling panel has 16px of padding and a sticky box is held inside its CONTENT edge, so
            minus the padding puts the banner on the panel's own edge, at rest and while the body scrolls beneath it (the dialog's own
            footer does the same at the bottom). */}
        <div className="sticky -top-4 -mx-4 px-5 py-3 bg-state-attention-hover border-b-2 border-state-attention z-10">
          <p className="text-sm font-bold text-ps-ink">{posture.headline}</p>
          <p className="text-xs text-ps-ink mt-0.5">{posture.body}</p>
          {/* The one forward-looking sentence, and the reason it is in the
              banner rather than only at the end: a CA deciding whether to
              trial this product asks "can it file?" before they finish the
              walk-through, and an answer they have to reach the last stage to
              read is an answer most of them never see. It states what is
              planned and what gates it, and deliberately claims no
              registration this product does not hold. */}
          <p className="text-2xs text-ps-body mt-1">{posture.roadmap}</p>
        </div>

        <div className="space-y-4">
          {error && <p className="text-sm text-state-problem">{error}</p>}
          {!script && !error && <TableSkeleton rows={5} />}

          {script && (
            <>
              <div className="flex items-baseline justify-between border-b pb-2">
                <p className="text-sm font-semibold text-ps-ink">{script.title}</p>
                <p className="text-xs font-mono text-ps-label">{script.subtitle}</p>
              </div>

              {stage?.kind === "summary" && (
                <>
                  <p className="text-sm font-semibold text-ps-body">{stage.title}</p>
                  {stage.note && <p className="text-xs text-ps-label">{stage.note}</p>}
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
                    {(stage.figures ?? []).map((f) => (
                      <div key={f.label}>
                        <p className="text-xs text-ps-label">{f.label}</p>
                        <p className="font-medium">
                          {f.paise !== undefined ? rupees(f.paise) : (f.text ?? "")}
                        </p>
                      </div>
                    ))}
                  </div>
                  <button onClick={advance}
                    className="px-4 py-2 bg-gold text-brand-dark rounded text-sm hover:bg-gold-hover">
                    {stage.cta ?? "Proceed"}
                  </button>
                </>
              )}

              {stage?.kind === "table" && (
                <>
                  <p className="text-sm font-semibold text-ps-body">{stage.title}</p>
                  {stage.note && <p className="text-xs text-ps-label">{stage.note}</p>}
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="bg-ps-bg text-ps-label">
                        <tr>{(stage.columns ?? []).map((c, i) => (
                          <th key={c} className={`px-3 py-2 font-medium ${i === 0 ? "text-left" : "text-right"}`}>{c}</th>
                        ))}</tr>
                      </thead>
                      <tbody>
                        {(stage.rows ?? []).map((row, ri) => (
                          <tr key={ri} className="border-t">
                            {row.map((c, ci) => (
                              <td key={ci} className={`px-3 py-1.5 ${ci === 0 ? "" : "text-right font-mono"}`}>{cell(c)}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                      {stage.footer && (
                        <tfoot className="bg-ps-bg font-semibold">
                          <tr className="border-t-2">
                            {stage.footer.map((c, ci) => (
                              <td key={ci} className={`px-3 py-2 ${ci === 0 ? "" : "text-right font-mono"}`}>{cell(c)}</td>
                            ))}
                          </tr>
                        </tfoot>
                      )}
                    </table>
                  </div>
                  <div className="flex gap-2">
                    <button onClick={advance}
                      className="px-4 py-2 bg-gold text-brand-dark rounded text-sm hover:bg-gold-hover">
                      {stage.cta ?? "Proceed"}
                    </button>
                    <button onClick={back} className="px-3 py-2 border rounded text-sm">Back</button>
                  </div>
                </>
              )}

              {stage?.kind === "warning" && (
                <>
                  <div className="border-2 border-state-attention bg-state-attention-surface rounded p-3">
                    <p className="text-sm font-semibold text-ps-ink">{stage.text}</p>
                  </div>
                  <div className="flex gap-2">
                    <button onClick={advance}
                      className="px-4 py-2 bg-gold text-brand-dark rounded text-sm hover:bg-gold-hover">
                      {stage.cta ?? "Proceed"}
                    </button>
                    <button onClick={back} className="px-3 py-2 border rounded text-sm">Back</button>
                  </div>
                </>
              )}

              {stage?.kind === "declaration" && (
                <>
                  <label className="flex gap-2 items-start text-xs text-ps-body">
                    <input type="checkbox" checked={declared} className="mt-0.5"
                      onChange={(e) => setDeclared(e.target.checked)} />
                    <span>{stage.text}</span>
                  </label>
                  <div>
                    <label className="text-xs text-ps-label block mb-1">{stage.signatory_label}</label>
                    <Select aria-label={stage.signatory_label} value={signatory} onChange={(e) => setSignatory(e.target.value)}
                      className="pl-2 py-1.5">
                      <option value="">Select…</option>
                      {(stage.signatory_options ?? []).map((o) => (
                        <option key={o} value={o}>{o}</option>
                      ))}
                    </Select>
                    {stage.note && <p className="text-2xs text-state-attention mt-1">{stage.note}</p>}
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => {
                        // Reset for any LATER declaration stage: MCA's dual
                        // signature (director's DSC, then the practising
                        // professional's) is two declaration+signature pairs,
                        // and the second must not arrive pre-ticked — each
                        // person affirms their own statement.
                        setDeclared(false); setSignatory("");
                        advance();
                      }}
                      disabled={!declared || !signatory}
                      className="px-4 py-2 bg-gold text-brand-dark rounded text-sm hover:bg-gold-hover disabled:opacity-40">
                      Continue
                    </button>
                    <button onClick={back} className="px-3 py-2 border rounded text-sm">Back</button>
                  </div>
                  {(!declared || !signatory) && (
                    <p className="text-2xs text-ps-hint">
                      The portal keeps this disabled until the declaration is ticked and a
                      signatory chosen. So does the demo.
                    </p>
                  )}
                </>
              )}

              {stage?.kind === "signature" && (
                <>
                  <div className="flex flex-wrap gap-2">
                    {(stage.methods ?? []).map((m) => (
                      <button key={m.key} title={m.note}
                        onClick={() => { setMethod(m); setIdx((i) => nextFrom(i, m)); }}
                        className="px-4 py-2 bg-gold text-brand-dark rounded text-sm hover:bg-gold-hover">
                        {m.label}
                      </button>
                    ))}
                    <button onClick={back} className="px-3 py-2 border rounded text-sm">Back</button>
                  </div>
                  <ul className="text-2xs text-ps-label space-y-0.5">
                    {(stage.methods ?? []).map((m) => (
                      <li key={m.key}><strong>{m.label}:</strong> {m.note}</li>
                    ))}
                  </ul>
                </>
              )}

              {stage?.kind === "otp" && (
                <>
                  <p className="text-sm text-ps-body">{stage.prompt}</p>
                  {/* No input, and the empty boxes say why. The step is shown
                      because it is real; the field is refused because a box
                      in this app that takes a portal OTP is a credential
                      surface whatever it is labelled — and because the code
                      is typed on the portal, not here, so an input would put
                      the step in the wrong place. */}
                  <div className="rounded border-2 border-dashed border-ps-border-strong bg-ps-bg p-3">
                    <div className="flex gap-1.5" aria-hidden="true">
                      {[0, 1, 2, 3, 4, 5].map((i) => (
                        <span key={i}
                          className="w-8 h-9 rounded border border-ps-border-strong bg-white" />
                      ))}
                    </div>
                    <p className="text-2xs text-ps-label mt-2">
                      This is the portal&apos;s screen, not one {PRODUCT_NAME} has.
                      Entered on the authority&apos;s own site.
                    </p>
                  </div>
                  {stage.note && <p className="text-2xs text-state-attention">{stage.note}</p>}
                  <div className="flex gap-2">
                    <button onClick={advance}
                      className="px-4 py-2 bg-gold text-brand-dark rounded text-sm hover:bg-gold-hover">
                      Continue
                    </button>
                    <button onClick={back} className="px-3 py-2 border rounded text-sm">Back</button>
                  </div>
                </>
              )}

              {stage?.kind === "transmit" && (
                <>
                  <ul className="space-y-2">
                    {(stage.steps ?? []).map((st, i) => (
                      <li key={st.key} className="flex items-center gap-2 text-sm">
                        <span className={`w-4 text-center ${i <= done ? "text-state-ready" : "text-ps-hint"}`}>
                          {i <= done ? "✓" : "○"}
                        </span>
                        <span className={i <= done ? "text-ps-body" : "text-ps-hint"}>{st.label}</span>
                      </li>
                    ))}
                  </ul>
                  {/* Unconditional. This is the one stage whose appearance
                      most resembles a real upload — ticks appearing one by
                      one — and the one most likely to be screenshotted
                      mid-play. The banner above says it too; this says it
                      inside the frame the ticks are in. */}
                  <p className="text-xs font-semibold text-state-attention border-t pt-2">
                    Nothing is being sent. These steps are played on a timer to
                    show the portal&apos;s sequence; there is no connection to any
                    government system behind them.
                  </p>
                </>
              )}

              {stage?.kind === "result" && (
                <div className="space-y-3">
                  <div className="rounded border-2 border-state-ready-border bg-state-ready-surface p-4 space-y-2">
                    {/* The portal's own words, and then immediately whose
                        words they are. "✓ Filing successful" is the single
                        most dangerous string in this product: it is what
                        makes the walk-through recognisable and it is the
                        sentence someone could screenshot. It keeps the badge
                        it always had, and now cannot appear without the line
                        below it — which is rendered here, not supplied by a
                        flow, so no flow can leave it out. */}
                    <p className="text-sm font-bold text-state-ready">✓ Filing successful<DemoBadge /></p>
                    <p className="text-xs font-semibold text-state-attention">
                      That is what the portal would say. This is {PRODUCT_NAME},
                      nothing was sent, and no return has been filed.
                    </p>
                    <div>
                      <p className="text-2xs text-state-ready">{stage.reference_label}</p>
                      <p className="text-lg font-mono font-semibold tracking-wider text-ps-ink">
                        {stage.specimen}
                        <span className="ml-2 align-middle text-3xs font-bold px-1.5 py-0.5 rounded bg-state-attention text-white">SPECIMEN</span>
                      </p>
                      <p className="text-2xs text-state-attention">{stage.specimen_note}</p>
                    </div>
                    <p className="text-xs text-state-ready">{stage.filed_line}</p>
                  </div>
                  <div className="rounded border border-state-attention-border bg-state-attention-surface p-3 space-y-1">
                    {(stage.truth ?? []).map((t) => (
                      <p key={t} className="text-xs text-ps-ink">{t}</p>
                    ))}
                    <p className="text-xs font-mono text-ps-ink break-all">{script.acknowledgement}</p>
                    <p className="text-xs text-ps-ink">{script.disclaimer}</p>
                  </div>
                  <div className="rounded border border-ps-border bg-ps-bg p-3">
                    <p className="text-2xs font-semibold text-ps-body">How this is really filed today</p>
                    <p className="text-2xs text-ps-label">{script.real_channel.how}</p>
                    {/* The wizard has NO roadmap wording of its own. It used to
                        say "that is the API integration on the roadmap" here
                        (and, for every flow where software may not transmit,
                        "the roadmap integration depends on the authority" —
                        which promises an integration for TDS, PF, ESI and MCA,
                        where no registration unlocks one), a second voice
                        beside the served posture that no guard read. Where a
                        flow's software MAY transmit, what is planned is the
                        served sentence (domain/filing_posture.py, with the
                        lib/filing/posture fallback); where it may not, the
                        flow's own "what changes when this is real" below says
                        what gates it, or that nothing does. */}
                    <p className="text-2xs text-ps-label mt-1">
                      {script.real_channel.software_permitted
                        ? "Software is permitted to transmit this filing in India."
                        : "No public API lets software transmit this today."}
                      {script.real_channel.software_permitted && <>{" "}{posture.roadmap}</>}
                      {" "}{script.real_channel.note}
                    </p>
                  </div>
                  {/* What changes when this is real. The server requires it of
                      every flow (services/filing_demo/common.envelope will not
                      build without one), so this block has no empty state to
                      design for — and it is the half a CA being shown the
                      product is entitled to: which registration is missing,
                      who has to obtain it, and what they will do differently
                      the day it arrives. */}
                  <div className="rounded border border-ps-border bg-white p-3">
                    <p className="text-2xs font-semibold text-ps-body">What changes when this is real</p>
                    <p className="text-2xs text-ps-label">{script.when_this_is_real}</p>
                  </div>
                  {/* THE RECORD STEP (POST-A-649, the owner's decision of the night of 6 to 7 December 2026). Offered only where
                      the server says this walk-through may record. It marks the return filed IN PRACTICESYNC through the same
                      door a filing recorded after the portal uses, under the SIM-NOT-FILED reference, and transmits nothing. */}
                  {script.recordable && (
                    <div className="rounded border border-state-attention-border bg-white p-3 space-y-2">
                      <p className="text-2xs font-semibold text-ps-body">Record this return as filed in {PRODUCT_NAME}</p>
                      <p className="text-2xs text-ps-label">
                        This marks the return filed here, as a simulation: its month is locked and its deadline closed,
                        under the reference {script.acknowledgement}. Nothing is sent to the portal.
                      </p>
                      {recorded ? (
                        <p className="text-xs font-semibold text-state-ready" role="status">
                          {recorded.sentence} Reference: <span className="font-mono">{recorded.reference}</span>
                        </p>
                      ) : (
                        <Button
                          variant="plain"
                          size="none"
                          onClick={() => recordTheFiling()}
                          disabled={recording}
                          className="text-xs font-semibold px-3 py-1.5 rounded bg-gold hover:bg-gold-hover text-brand-dark disabled:opacity-60"
                        >
                          {recording ? "Recording…" : "Record as filed (simulation)"}
                        </Button>
                      )}
                      {recordError && <p className="text-xs text-state-problem" role="alert">{recordError}</p>}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
    </Modal>
  );
}
