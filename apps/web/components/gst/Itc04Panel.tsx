"use client";

/**
 * FORM GST ITC-04 — goods sent to a job worker and received back (GST-30).
 *
 * CGST Rule 45(3) has the principal report, in a statement of its own, the
 * goods sent for job work and the goods that came back. A manufacturer client
 * had the challans entered and the statement typed out again from them; and
 * because a challan held ONE date for the whole of its goods coming back, "one
 * challan sent, part returned" could not be recorded at all.
 *
 * THIS SCREEN DECIDES NOTHING. Which challans are on the form, which window
 * carries them, what is still with the job worker and the s.143 date for it are
 * `domain/gst/itc_04.py`'s answers, served by the sales-cycle router. The form's
 * numbering and column names are `[S]`-graded there and the sentence saying so
 * is rendered here, not omitted.
 *
 * WHICH PERIOD APPLIES IS THE SERVER'S ANSWER. Rule 45(3)'s period turns on the
 * principal's preceding-year turnover (half-yearly above Rs 5 crore, annually
 * otherwise); the server chooses it when that turnover is recorded and says why,
 * and marks the reading that applies. Every reading's windows are still listed
 * and the CA opens one: nothing is pre-selected and nothing is decided here.
 *
 * IT IS PREPARE-ONLY. ITC-04 is furnished on the GST portal by the principal;
 * nothing here reaches a portal, posts a journal or moves stock.
 *
 * A FAILED READ IS NOT AN EMPTY STATEMENT. An empty "still with the job worker"
 * list means every lot is back, so a silent failure is a false clean result — a
 * failure is said, in one line.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { usePermissions } from "@/lib/auth/AuthContext";
import { AlertTriangle, Clock, Factory } from "lucide-react";
import {
  api,
  type DeemedSupplyClock,
  type Itc04Balance,
  type Itc04DeemedSupply,
  type Itc04Gap,
  type Itc04Reading,
  type Itc04Statement,
  type Itc04Table4Row,
  type Itc04Table5,
  type Itc04Table5Row,
  type Itc04Window,
} from "@/lib/api";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { YearPicker } from "@/components/ui/year-picker";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { formatPaise } from "@/lib/money/format";
import { BLANK_LOT, LOT_KINDS, clockText, clockTone, lotBody, type LotForm } from "@/lib/gst/itc04";
import { StateLookup } from "@/components/lookups/StateLookup";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const TONE_CLASS = {
  problem: "text-state-problem",
  attention: "text-state-attention",
  neutral: "text-ps-body",
} as const;

type Msg = { type: "ok" | "err"; text: string } | null;
type BalanceLine = Itc04Balance["lines"][number];

function ClockLine({ clock }: { clock: DeemedSupplyClock | null }) {
  // A balance served with no clock is NOT one with no deadline.
  if (!clock) {
    return <span className="text-xs text-state-attention">The s.143 clock was not served for this challan.</span>;
  }
  return (
    <span className={`inline-flex items-center gap-1 text-xs ${TONE_CLASS[clockTone(clock)]}`}>
      {clock.overdue === true ? <AlertTriangle size={11} /> : <Clock size={11} />}
      {clockText({ ...clock, gaps: arrayOrEmpty<string>(clock.gaps) })}
    </span>
  );
}

export function Itc04Panel({ clientId, onChanged, refreshToken }: {
  clientId: string;
  /** Called after a lot is recorded, so a challan list on the same screen can
   *  reload — the last lot marks the challan received back. */
  onChanged?: () => void;
  /** A number the screen bumps when it has changed something this statement is derived from (a challan marked wholly received back, a new job-work challan):
   *  the panel reads the statement again when it changes. It is a PROP and not a React `key`, because a key would unmount the panel and lose the line it has just
   *  said, the year and window chosen and any open lot form (POST-A-385). The first value is not a change: the panel reads on mount. */
  refreshToken?: number;
}) {
  const [year, setYear] = useState(() => financialYearChoicesAround()[0] ?? "");
  const [windowKey, setWindowKey] = useState<string | null>(null);
  const [st, setSt] = useState<Itc04Statement | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [lotFor, setLotFor] = useState<string | null>(null);
  const [lot, setLot] = useState<LotForm>({ ...BLANK_LOT });
  const [saving, setSaving] = useState(false);
  // A retraction takes back a lot recorded by mistake (POST-A-418). Offered only to someone the route admits (the route's own pair, invoice/write); the reason is required and kept with the lot.
  const { can } = usePermissions();
  const mayRetract = can("invoice", "write");
  const [retractFor, setRetractFor] = useState<string | null>(null);
  const [retractReason, setRetractReason] = useState("");
  const [retractError, setRetractError] = useState<string | null>(null);
  // The date the goods came back is what a lot is recorded against: it reduces what is still with the job worker, and the last lot's date
  // marks the challan received back, which stops the s.143 clock that began on the day the goods were sent. The job worker's challan date is
  // optional: text that is not a date read as blank, so the first said the date was missing about a box that held one and the second
  // recorded the lot without it (frontend_ux-19).
  const lotDates = useDateProblems();
  // What a press of "Record this lot" was answered with (the server's refusal, or the request failing) and for WHICH line: the form's answer, said in the form beside the
  // button (the panel's message line is above the whole statement) and cleared by the next press. A sentence about what the BOXES hold (a date that is not a day or is
  // after today, a missing day, a quantity that is not one) is derived from them and said through the latch, never copied into the answer, where it stayed after it
  // was put right.
  const [lotError, setLotError] = useState<{ line: string; text: string } | null>(null);
  const lotBuilt = lotFor ? lotBody(clientId, lotFor, lot) : null;
  const lotProblem = lotDates.first ?? (lotBuilt && !lotBuilt.ok ? lotBuilt.error : null);
  const lotRefusal = useDateRefusal(lotProblem);
  // Only the open lot's own answer is shown in its form (a late answer to another line is not this form's).
  const lotAnswer = lotError && lotError.line === lotFor ? lotError.text : null;

  const load = useCallback(async () => {
    if (!clientId || !year) return;
    setLoading(true);
    setFailed(false);
    try {
      const r = await api.salesCycle.itc04(clientId, year, windowKey);
      // `objectWithLists`, not `r.data`: `{}` is truthy and `.map` on a missing
      // list would throw. The lists nested inside a table or a reading are
      // read through `arrayOrEmpty` below, because naming them here is not enough.
      const got = r.success
        ? objectWithLists<Itc04Statement>(r.data, "readings", "outstanding", "gaps")
        : null;
      setSt(got);
      setFailed(got === null);
    } catch {
      setSt(null);
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId, year, windowKey]);

  useEffect(() => { void load(); }, [load]);

  // The screen changed something this statement is derived from: read it again, quietly (`loading && !st` shows "Loading…" only before the first statement, so the
  // panel and what it has said stay on screen). Before POST-A-385 the screen's reload unmounted the panel and the remount did this by accident.
  const seenToken = useRef(refreshToken);
  useEffect(() => {
    if (seenToken.current === refreshToken) return;
    seenToken.current = refreshToken;
    void load();
  }, [refreshToken, load]);

  async function record(line: BalanceLine, challanId: string) {
    // A new press begins, so what the last one was answered with is no longer true.
    setLotError(null);
    const built = lotBody(clientId, line.challan_line_id, lot);
    if (lotDates.first || !built.ok) { lotRefusal.refuse(); return; }
    setSaving(true);
    setMsg(null);
    try {
      const res = await api.salesCycle.recordChallanReturn(challanId, built.body);
      if (!res.success) {
        setLotError({ line: line.challan_line_id, text: res.error || "That return was refused." });
        return;
      }
      setMsg({
        type: "ok",
        text: res.data?.challan_marked_received_back
          ? "Recorded. That was the last lot — the challan is now marked received back and its s.143 clock has stopped."
          : "Recorded. What is still outstanding is below.",
      });
      setLotFor(null);
      setLot({ ...BLANK_LOT });
      lotRefusal.clear();
      await load();
      onChanged?.();
    } catch (e) {
      // The API answers a refusal ("The goods cannot have come back on … before they were sent out on …") with an error status, which arrives as a thrown sentence.
      setLotError({ line: line.challan_line_id, text: e instanceof Error ? e.message : "Couldn't record that return. Nothing was saved." });
    } finally {
      setSaving(false);
    }
  }

  async function retract(challanId: string, lotId: string) {
    setRetractError(null);
    if (!retractReason.trim()) { setRetractError("Say why the lot is being retracted: the reason is kept with it."); return; }
    setSaving(true);
    setMsg(null);
    try {
      const res = await api.salesCycle.retractChallanReturn(challanId, lotId, clientId, retractReason.trim());
      if (!res.success) { setRetractError(res.error || "That lot was not retracted."); return; }
      setMsg({
        type: "ok",
        text: res.data?.challan_back_to_issued
          ? "Lot retracted. The challan is issued again, with goods still out, and its s.143 clock runs again."
          : "Lot retracted. It no longer counts on this statement or against the challan.",
      });
      setRetractFor(null);
      setRetractReason("");
      await load();
      onChanged?.();
    } catch (e) {
      setRetractError(e instanceof Error ? e.message : "Couldn't retract that lot. Nothing was changed.");
    } finally {
      setSaving(false);
    }
  }

  const readings = arrayOrEmpty<Itc04Reading>(st?.readings);
  const owed = arrayOrEmpty<Itc04Balance>(st?.outstanding);
  // Each nested object is checked where it is read: `{}` passes `objectWithLists`
  // and a missing `period` or `table_4` would otherwise throw on its first field.
  const period = objectOrNull<Itc04Statement["period"]>(st?.period);
  const sel = objectOrNull<NonNullable<Itc04Statement["selected_window"]>>(st?.selected_window);
  const t4 = objectOrNull<NonNullable<Itc04Statement["table_4"]>>(st?.table_4);
  // Table 5's three parts, each drawn the same way: back from the job worker, back from another one, and sold from a job worker's premises.
  const parts = [
    { part: "5a", table: objectOrNull<Itc04Table5>(st?.table_5a), none: "No goods came back in this window." },
    { part: "5b", table: objectOrNull<Itc04Table5>(st?.table_5b), none: "No goods came back from another job worker in this window." },
    { part: "5c", table: objectOrNull<Itc04Table5>(st?.table_5c), none: "No goods were sold from a job worker's premises in this window." },
  ];
  const deemed = arrayOrEmpty<Itc04DeemedSupply>(st?.deemed_supplies);
  const soldLot = lot.lot_kind === "supplied_from_the_premises";

  return (
    <section className="bg-ps-surface border border-ps-border rounded-xl overflow-hidden">
      <div className="px-5 py-3 bg-ps-bg border-b border-ps-border flex flex-wrap items-center gap-3">
        <Factory size={14} className="text-ps-label" />
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold text-ps-ink text-sm">
            FORM GST ITC-04 — goods sent for job work
          </h3>
          <p className="text-xs text-ps-label">
            Derived from the job-work challans entered. Rule 45(3) · prepared here,
            furnished on the GST portal by the principal.
          </p>
        </div>
        <YearPicker kind="fy" value={year} label="Financial year"
                    onChange={(y) => { setYear(y); setWindowKey(null); }} />
      </div>

      {msg && (
        <p className={`px-5 py-2 text-xs ${msg.type === "ok" ? "text-state-ready" : "text-state-problem"}`}
           role={msg.type === "err" ? "alert" : "status"}>
          {msg.text}
        </p>
      )}

      {loading && !st && <LoadingRegion label="Loading ITC-04" className="px-5 py-4"><SkeletonText lines={4} /></LoadingRegion>}

      {failed && (
        <p className="px-5 py-4 text-xs text-state-attention" role="alert">
          Couldn&apos;t read the ITC-04 working. An empty list below would have meant
          every lot is back — this is not that.
        </p>
      )}

      {st && (
        <>
          {/* Which period applies, or why none is chosen — said where the windows are. */}
          <div className="px-5 py-3 border-b border-ps-border space-y-1">
            <p className="text-xs text-ps-body">{period?.decided ? period.basis : period?.refusal}</p>
            {period?.preceding_year_aato_paise != null && (
              <p className="text-xs text-ps-label">
                Aggregate turnover on record for the preceding year:{" "}
                {formatPaise(period.preceding_year_aato_paise)}.
              </p>
            )}
          </div>

          <div className="px-5 py-3 border-b border-ps-border space-y-3">
            {readings.map((reading) => (
              <div key={reading.cadence}>
                <p className="text-xs font-medium text-ps-ink">
                  {reading.label}
                  {reading.chosen && <span className="ml-2 text-state-ready">· applies to this client</span>}
                </p>
                <div className="mt-1 flex flex-wrap gap-2">
                  {arrayOrEmpty<Itc04Window>(reading.windows).map((w) => (
                    <button
                      key={w.key}
                      type="button"
                      onClick={() => setWindowKey(w.key)}
                      aria-pressed={windowKey === w.key}
                      className={`rounded border px-3 py-1.5 text-left text-xs ${
                        windowKey === w.key
                          ? "border-brand bg-ps-hover" : "border-ps-border bg-white hover:bg-ps-hover"}`}
                    >
                      <span className="block font-medium text-ps-ink">{w.label}</span>
                      <span className="block text-ps-label">
                        due {formatDate(w.due_date)} · {w.table_4_rows ?? 0} sent · {w.table_5a_rows ?? 0} returned
                        {w.table_5b_rows ? ` · ${w.table_5b_rows} from another worker` : ""}{w.table_5c_rows ? ` · ${w.table_5c_rows} sold` : ""}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>

          {sel && t4 && (
            <div className="px-5 py-3 border-b border-ps-border space-y-4">
              <p className="text-xs text-ps-label">
                {sel.label} · {sel.start} to {sel.end}
                {" "}· due {formatDate(sel.due_date)}
              </p>

              <div>
                <h4 className="text-sm font-semibold text-ps-ink">{t4.title}</h4>
                {arrayOrEmpty<Itc04Table4Row>(t4.rows).length === 0
                  ? <p className="text-xs text-ps-hint mt-1">No job-work challan was issued in this window.</p>
                  : (
                    <div className="overflow-x-auto mt-1">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="text-ps-label border-b border-ps-border bg-ps-bg">
                            <th className="text-left font-medium py-1 pr-3">Job worker</th>
                            <th className="text-left font-medium py-1 pr-3">Challan</th>
                            <th className="text-left font-medium py-1 pr-3">Type</th>
                            <th className="text-left font-medium py-1 pr-3">Description</th>
                            <th className="text-left font-medium py-1 pr-3">HSN</th>
                            <th className="text-right font-medium py-1 pr-3">Quantity</th>
                            <th className="text-right font-medium py-1 pr-3">Taxable value</th>
                            <th className="text-right font-medium py-1">Rate (I / C / S)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {arrayOrEmpty<Itc04Table4Row>(t4.rows).map((r) => (
                            <tr key={r.challan_line_id} className="border-b border-ps-border last:border-0 align-top">
                              <td className="py-1 pr-3 text-ps-body">
                                {r.job_worker?.name || "—"}
                                <span className="block text-ps-hint">
                                  {r.job_worker?.gstin || (r.job_worker?.state_code ? `State ${r.job_worker.state_code}` : "not identified")}
                                </span>
                              </td>
                              <td className="py-1 pr-3 text-ps-body">{r.challan_no} · {formatDate(r.challan_date)}</td>
                              <td className="py-1 pr-3 text-ps-body">{r.type_of_goods ?? "—"}</td>
                              <td className="py-1 pr-3 text-ps-body">{r.description}</td>
                              <td className="py-1 pr-3 text-ps-body">{r.hsn_sac || "—"}</td>
                              <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">
                                {r.quantity} {r.uqc ?? ""}
                              </td>
                              <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">
                                {formatPaise(r.taxable_value_paise)}
                              </td>
                              <td className="py-1 text-right text-ps-body">
                                {r.igst_rate} / {r.cgst_rate} / {r.sgst_rate}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                {arrayOrEmpty<Itc04Gap>(t4.gaps).map((g, i) => (
                  <p key={i} className="text-xs text-state-attention mt-1">
                    {g.challan_no ? `${g.challan_no}: ` : ""}{g.reason}
                  </p>
                ))}
              </div>

              {parts.map(({ part, table: t5, none }) => t5 && (
              <div key={part}>
                <h4 className="text-sm font-semibold text-ps-ink">{t5.title}</h4>
                {arrayOrEmpty<Itc04Table5Row>(t5.rows).length === 0
                  ? <p className="text-xs text-ps-hint mt-1">{none}</p>
                  : (
                    <div className="overflow-x-auto mt-1">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="text-ps-label border-b border-ps-border bg-ps-bg">
                            <th className="text-left font-medium py-1 pr-3">Original challan</th>
                            {part !== "5a" && <th className="text-left font-medium py-1 pr-3">Job worker</th>}
                            <th className="text-left font-medium py-1 pr-3">{part === "5c" ? "Client's invoice" : <>Job worker&apos;s challan</>}</th>
                            <th className="text-left font-medium py-1 pr-3">Nature of work</th>
                            <th className="text-left font-medium py-1 pr-3">{part === "5c" ? "Sold" : "Came back"}</th>
                            <th className="text-left font-medium py-1 pr-3">Description</th>
                            <th className="text-right font-medium py-1 pr-3">Quantity</th>
                            <th className="text-right font-medium py-1 pr-3">Lost / wasted</th>
                            {mayRetract && <th className="py-1" />}
                          </tr>
                        </thead>
                        <tbody>
                          {arrayOrEmpty<Itc04Table5Row>(t5.rows).map((r, i) => (
                            <tr key={`${r.challan_line_id}-${r.returned_on}-${i}`}
                                className="border-b border-ps-border last:border-0 align-top">
                              <td className="py-1 pr-3 text-ps-body">{r.original_challan_no} · {formatDate(r.original_challan_date)}</td>
                              {part !== "5a" && (
                                <td className="py-1 pr-3 text-ps-body">
                                  {r.job_worker?.name || "—"}
                                  <span className="block text-ps-hint">
                                    {r.job_worker?.gstin || (r.job_worker?.state_code ? `State ${r.job_worker.state_code}` : "not identified")}
                                  </span>
                                </td>
                              )}
                              <td className="py-1 pr-3 text-ps-body">
                                {part === "5c"
                                  ? `${r.supply_invoice_no ?? "not recorded"}${r.supply_invoice_date ? ` · ${formatDate(r.supply_invoice_date)}` : ""}`
                                  : r.job_worker_challan_no
                                  ? `${r.job_worker_challan_no}${r.job_worker_challan_date ? ` · ${formatDate(r.job_worker_challan_date)}` : ""}`
                                  : "not recorded"}
                              </td>
                              <td className="py-1 pr-3 text-ps-body">{r.nature_of_job_work || "not recorded"}</td>
                              <td className="py-1 pr-3 text-ps-body">
                                {formatDate(r.returned_on)}
                                {r.derived_from_whole_challan_return && (
                                  <span className="block text-ps-hint">whole challan, not itemised</span>
                                )}
                              </td>
                              <td className="py-1 pr-3 text-ps-body">{r.description}</td>
                              <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">
                                {r.quantity} {r.uqc ?? ""}
                              </td>
                              <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">
                                {r.lost_or_wasted_quantity}
                              </td>
                              {mayRetract && (
                                <td className="py-1 text-right">
                                  {r.lot_id ? (
                                    <button type="button" disabled={saving} className="text-brand hover:underline disabled:opacity-50"
                                            onClick={() => { setRetractFor(retractFor === r.lot_id ? null : (r.lot_id ?? null)); setRetractReason(""); setRetractError(null); }}>
                                      Retract
                                    </button>
                                  ) : null}
                                </td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                {retractFor && (() => {
                  const row = arrayOrEmpty<Itc04Table5Row>(t5.rows).find((x) => x.lot_id === retractFor);
                  if (!row) return null;
                  return (
                    <div className="mt-2 rounded border border-ps-border p-3 text-xs space-y-2" role="group" aria-label="Retract this lot">
                      <p className="text-ps-body">
                        Retract the lot of {row.quantity} {row.uqc ?? ""} of {row.description} that {part === "5c" ? "was sold" : "came back"} on {formatDate(row.returned_on)} on challan {row.original_challan_no}.
                        The lot is kept, with your name, today&apos;s date and the reason, and stops counting here and against the challan. This statement is prepared here and furnished on the GST portal by the principal:
                        if this period&apos;s ITC-04 has already been furnished, the correction has to be made on the portal as well, which the product does not do and does not know about.
                      </p>
                      <label className="block space-y-1">
                        <span className="text-ps-label">Why is it being retracted?</span>
                        <input value={retractReason} maxLength={500} onChange={(e) => setRetractReason(e.target.value)}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                      {retractError && <p role="alert" className="text-state-problem">{retractError}</p>}
                      <div className="flex gap-3">
                        <Button type="button" size="sm" disabled={saving} onClick={() => retract(row.challan_id, retractFor)}>
                          {saving ? "Retracting…" : "Retract this lot"}
                        </Button>
                        <button type="button" className="text-ps-label hover:underline" onClick={() => setRetractFor(null)}>Keep it</button>
                      </div>
                    </div>
                  );
                })()}
                {arrayOrEmpty<Itc04Gap>(t5.gaps).map((g, i) => (
                  <p key={i} className="text-xs text-state-attention mt-1">
                    {g.challan_no ? `${g.challan_no}: ` : ""}{g.reason}
                  </p>
                ))}
              </div>
              ))}
            </div>
          )}

          {/* s.143(3)/(4) with Rule 45(4): goods that were not back, and not sold, in time. Every figure is the server's. */}
          {deemed.length > 0 && (
            <div className="px-5 py-3 border-b border-ps-border">
              <h4 className="text-sm font-semibold text-ps-ink">Not back in time: tax is due on these</h4>
              <p className="text-xs text-ps-label">
                On the challans sent or returned in this year, or still out. The law treats these goods as supplied to the job worker on the day they were sent.
              </p>
              <div className="ps-table-scroll">
                <table className="w-full text-xs mt-2">
                  <thead>
                    <tr className="text-ps-label border-b border-ps-border bg-ps-bg">
                      <th className="text-left font-medium py-1 pr-3">Challan</th>
                      <th className="text-left font-medium py-1 pr-3">Had to be back by</th>
                      <th className="text-left font-medium py-1 pr-3">Goods</th>
                      <th className="text-right font-medium py-1 pr-3">Taxable value</th>
                      <th className="text-right font-medium py-1 pr-3">CGST</th>
                      <th className="text-right font-medium py-1 pr-3">SGST</th>
                      <th className="text-right font-medium py-1 pr-3">IGST</th>
                      <th className="text-right font-medium py-1">Interest to date</th>
                    </tr>
                  </thead>
                  <tbody>
                    {deemed.map((d) => (
                      <tr key={d.challan_id} className="border-b border-ps-border last:border-0 align-top">
                        <td className="py-1 pr-3 text-ps-body">{d.challan_no} · {formatDate(d.supplied_on)}</td>
                        <td className="py-1 pr-3 text-ps-body">{formatDate(d.last_day_of_the_period)}</td>
                        <td className="py-1 pr-3 text-ps-body">
                          {arrayOrEmpty<Itc04DeemedSupply["lines"][number]>(d.lines).map((l) => (
                            <span key={l.challan_line_id} className="block">
                              {l.quantity} {l.uqc ?? ""} {l.description} · {l.rate_not_held ? "GST rate not held" : `${l.gst_rate}%`}
                            </span>
                          ))}
                        </td>
                        <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">{formatPaise(d.taxable_value_paise)}</td>
                        <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">{formatPaise(d.cgst_paise)}</td>
                        <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">{formatPaise(d.sgst_paise)}</td>
                        <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-body">{formatPaise(d.igst_paise)}</td>
                        <td className="py-1 text-right font-mono tabular-nums text-ps-body">{formatPaise(d.interest_paise)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {deemed.map((d) => (
                <p key={d.challan_id} className="text-xs text-ps-hint mt-1">
                  {d.challan_no}: {[...arrayOrEmpty<string>(d.gaps), d.interest_note].join(" ")}
                </p>
              ))}
            </div>
          )}


          {/* WHAT IS STILL WITH THE JOB WORKER, and the s.143 date for it. */}
          <div className="px-5 py-3 border-b border-ps-border">
            <h4 className="text-sm font-semibold text-ps-ink">Still with the job worker</h4>
            <p className="text-xs text-ps-label">
              As at {formatDate(st.as_of)}. A lot coming back, or sold from the job worker&apos;s premises, reduces what is left; it does not move the
              day the goods were sent out, which is the day s.143(3) deems them supplied.
            </p>
            {owed.length === 0 && !failed && (
              <p className="text-xs text-ps-hint mt-2">Nothing is outstanding on any job-work challan.</p>
            )}
            <div className="mt-2 space-y-3">
              {owed.map((b) => (
                <div key={b.challan_id} className="rounded border border-ps-border p-3">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                    <span className="font-mono text-sm text-ps-ink">{b.challan_no}</span>
                    <span className="text-xs text-ps-label">
                      sent {formatDate(b.challan_date)} to {b.job_worker?.name || "a job worker not named"}
                    </span>
                    <ClockLine clock={objectOrNull<DeemedSupplyClock>(b.clock)} />
                  </div>
                  <div className="ps-table-scroll">
                    <table className="w-full text-xs mt-2">
                      <thead>
                        <tr className="text-ps-label border-b border-ps-border bg-ps-bg">
                          <th className="text-left font-medium py-1 pr-3">Line</th>
                          <th className="text-right font-medium py-1 pr-3">Sent</th>
                          <th className="text-right font-medium py-1 pr-3">Back</th>
                          <th className="text-right font-medium py-1 pr-3">Sold</th>
                          <th className="text-right font-medium py-1 pr-3">Lost / wasted</th>
                          <th className="text-right font-medium py-1 pr-3">Outstanding</th>
                          <th className="text-right font-medium py-1 pr-3">Taxable value at stake</th>
                          <th className="py-1" />
                        </tr>
                      </thead>
                      <tbody>
                        {arrayOrEmpty<BalanceLine>(b.lines).map((l) => (
                          <tr key={l.challan_line_id} className="border-b border-ps-border last:border-0 align-top">
                            <td className="py-1 pr-3 text-ps-body">{l.description}</td>
                            <td className="py-1 pr-3 text-right font-mono tabular-nums">{l.sent} {l.uqc ?? ""}</td>
                            <td className="py-1 pr-3 text-right font-mono tabular-nums">{l.returned}</td>
                            <td className="py-1 pr-3 text-right font-mono tabular-nums">{l.supplied ?? "—"}</td>
                            <td className="py-1 pr-3 text-right font-mono tabular-nums">{l.lost_or_wasted}</td>
                            <td className="py-1 pr-3 text-right font-mono tabular-nums text-ps-ink">{l.outstanding}</td>
                            <td className="py-1 pr-3 text-right font-mono tabular-nums">
                              {formatPaise(l.taxable_value_at_stake_paise)}
                            </td>
                            <td className="py-1 text-right">
                              {/* Held while a request is out: `saving` is the panel's, and a form opened for another line meanwhile would show this line's late answer and be closed by its success. */}
                              <button
                                type="button"
                                disabled={saving}
                                className="text-brand hover:underline disabled:opacity-50"
                                onClick={() => {
                                  setLotFor(lotFor === l.challan_line_id ? null : l.challan_line_id);
                                  setLot({ ...BLANK_LOT });
                                  setLotError(null);
                                  lotRefusal.clear();
                                  setMsg(null);
                                }}
                              >
                                Record a lot
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {arrayOrEmpty<BalanceLine>(b.lines).filter((l) => l.challan_line_id === lotFor).map((l) => (
                    <div key={l.challan_line_id} className="mt-3 grid gap-2 sm:grid-cols-3 text-xs">
                      <label className="space-y-1 sm:col-span-3">
                        <span className="text-ps-label">What happened to the goods</span>
                        <select value={lot.lot_kind}
                                onChange={(e) => setLot({ ...lot, lot_kind: e.target.value as LotForm["lot_kind"] })}
                                className="block w-full rounded border border-ps-border px-2 py-1 sm:w-auto">
                          {LOT_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
                        </select>
                      </label>
                      {lot.lot_kind === "back_from_another_worker" && (
                        <>
                          <label className="space-y-1">
                            <span className="text-ps-label">Other job worker&apos;s name</span>
                            <input value={lot.other_worker_name} maxLength={200}
                                   onChange={(e) => setLot({ ...lot, other_worker_name: e.target.value })}
                                   className="block w-full rounded border border-ps-border px-2 py-1" />
                          </label>
                          <label className="space-y-1">
                            <span className="text-ps-label">Their GSTIN</span>
                            <input value={lot.other_worker_gstin} maxLength={15}
                                   onChange={(e) => setLot({ ...lot, other_worker_gstin: e.target.value.toUpperCase() })}
                                   className="block w-full rounded border border-ps-border px-2 py-1" />
                          </label>
                          <div className="space-y-1">
                            <span className="block text-ps-label">Their State, if they have no GSTIN</span>
                            <StateLookup value={lot.other_worker_state_code} ariaLabel="State of the other job worker" placeholder="— Select —" clearable size="sm"
                                         onChange={(code) => setLot({ ...lot, other_worker_state_code: code })} />
                          </div>
                        </>
                      )}
                      {soldLot && (
                        <>
                          <label className="space-y-1">
                            <span className="text-ps-label">Client&apos;s invoice no.</span>
                            <input value={lot.supply_invoice_no} maxLength={40}
                                   onChange={(e) => setLot({ ...lot, supply_invoice_no: e.target.value })}
                                   className="block w-full rounded border border-ps-border px-2 py-1" />
                          </label>
                          <label className="space-y-1">
                            <span className="text-ps-label">Client&apos;s invoice date</span>
                            <DateInput id="itc04-invoice-date" financialYear={year} notAfter={todayIstISO()} value={lot.supply_invoice_date}
                                   onChange={(v) => setLot({ ...lot, supply_invoice_date: v })}
                                   onStateChange={lotDates.watch("invoice", "Client's invoice date", { afterMax: true })}
                                   className="block w-full rounded border border-ps-border px-2 py-1" />
                          </label>
                        </>
                      )}
                      <label className="space-y-1">
                        <span className="text-ps-label">{soldLot ? "Sold on" : "Came back on"}</span>
                        <DateInput id="itc04-came-back-on" financialYear={year} notAfter={todayIstISO()} value={lot.returned_on}
                               onChange={(v) => setLot({ ...lot, returned_on: v })}
                               onStateChange={lotDates.watch("returned", soldLot ? "Sold on" : "Came back on", { afterMax: true })}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                      <label className="space-y-1">
                        <span className="text-ps-label">{soldLot ? "Quantity sold" : "Quantity returned"}</span>
                        <input inputMode="decimal" value={lot.returned}
                               onChange={(e) => setLot({ ...lot, returned: e.target.value })}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                      <label className="space-y-1">
                        <span className="text-ps-label">Lost or wasted</span>
                        <input inputMode="decimal" value={lot.wasted}
                               onChange={(e) => setLot({ ...lot, wasted: e.target.value })}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                      {!soldLot && (
                        <>
                      <label className="space-y-1">
                        <span className="text-ps-label">Job worker&apos;s challan no.</span>
                        <input value={lot.job_worker_challan_no}
                               onChange={(e) => setLot({ ...lot, job_worker_challan_no: e.target.value })}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                      <label className="space-y-1">
                        <span className="text-ps-label">Job worker&apos;s challan date</span>
                        {/* A challan travels with the goods it sends back, so its day is not after the day they came back (the server asks the same, POST-A-393). The bound is only a hint
                            on the box, so `afterMax` makes a later day a problem the form is held for; the box judges the day it holds again when the came-back day changes (it is not remounted: a
                            remount would drop text that cannot be read together with the problem reported for it). */}
                        <DateInput id="itc04-challan-date" financialYear={lot.returned_on ? undefined : year} anchor={lot.returned_on || null} notAfter={lot.returned_on || null} value={lot.job_worker_challan_date}
                               onChange={(v) => setLot({ ...lot, job_worker_challan_date: v })}
                               onStateChange={lotDates.watch("challan-date", "Job worker's challan date", { afterMax: true })}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                        </>
                      )}
                      <label className="space-y-1">
                        <span className="text-ps-label">Nature of the job work</span>
                        <input value={lot.nature_of_job_work}
                               onChange={(e) => setLot({ ...lot, nature_of_job_work: e.target.value })}
                               className="block w-full rounded border border-ps-border px-2 py-1" />
                      </label>
                      {/* The newest answer is shown: the server's answer to a press clears with the next press, so one that is here came after the boxes' sentence. */}
                      {(lotAnswer || lotRefusal.shown) && (
                        <p role="alert" className="sm:col-span-3 text-state-problem">{lotAnswer || lotRefusal.shown}</p>
                      )}
                      <div className="sm:col-span-3 flex items-center gap-3">
                        <Button variant="plain" size="none" spinner={false}
                                type="button" disabled={saving}
                                onClick={() => record(l, b.challan_id)}
                                className="rounded bg-gold px-3 py-1.5 text-brand-dark disabled:opacity-50">
                          {saving ? "Recording…" : "Record this lot"}
                        </Button>
                        <p className="text-ps-hint">
                          More than was sent is refused, not trimmed. Lost or wasted
                          quantity is kept and is not taken off what is outstanding.
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </div>

          <div className="px-5 py-3 bg-ps-bg space-y-1">
            {arrayOrEmpty<string>(st.gaps).map((g, i) => (
              <p key={i} className="text-xs text-ps-hint">{g}</p>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
