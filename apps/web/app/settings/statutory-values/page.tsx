"use client";

/**
 * The firm's own reading of the state professional-tax notifications.
 *
 * WHY THIS SCREEN EXISTS
 *   Professional tax is set by each state, by its own notification on its own
 *   cycle. The software has the rates of some states built in and, for any other
 *   state it lists as levying the tax, reports a gap on the payroll run rather
 *   than deducting zero in silence: a nil nobody can see is the fault.
 *
 *   Correct, and not a product: the only remedy on offer was that somebody
 *   edits Python. Writing the other states' slabs from memory would put
 *   confidently wrong deductions into people's pay, and maintaining them
 *   against notification cycles is a compliance research desk with no revenue
 *   behind it. So the CA records what they READ — once per firm, reused across
 *   every client of that firm.
 *
 * WHAT THE PAGE SAYS, AND WHAT IT NO LONGER SAYS (POST-A-539, 21-11-2026)
 *   The owner, shown this page on the live Test Firm, could not tell what it was
 *   for, and two of its sentences stated things nobody had confirmed: that
 *   twenty-two states levy the tax (the list is this product's own, graded [S],
 *   and probably one or two too long) and that Article 276 makes the employer
 *   liable (a legal reading that was never checked against the text; the duty to
 *   deduct is each state's own Act). The page now says what it is for in its
 *   first sentence, says only what the product does, says the list of states is
 *   the product's own and unconfirmed, and counts nothing but what it holds.
 *   The two questions are on the owner's list (S9) for a practising CA.
 *
 * THE WHOLE SET IN ONE SAVE
 *   The bands must start at zero and meet end to start, and the endpoint
 *   refuses a set that does not. A per-band save would let a half-recorded
 *   state exist between two clicks, and during that window a wage in the hole
 *   would come out as a nil deduction — the exact fault this mechanism exists
 *   to avoid importing.
 *
 * Zero business logic here (CLAUDE.md): the backend owns the cover check, the
 * effective-date selection and whether a recorded set may be used at all. This
 * page shows the state of play and posts what the CA typed.
 */
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useState, useEffect, useCallback } from "react";
import { Plus, Trash2, Scale, AlertTriangle } from "lucide-react";
import { ReadOnlyNotice, useMayChange } from "@/components/settings/ChangePart";
import { LabourWelfareFundAmounts } from "@/components/settings/LabourWelfareFundAmounts";
import { api, type PTSlabRow } from "@/lib/api/index";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { TableSkeleton } from "@/components/ui/skeleton";
import { MONTH_ABBREVIATIONS as MONTHS, formatDate, todayIstISO } from "@/lib/dates/format";
import { PageHeader } from "@/components/ui/page-header";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { PRODUCT_NAME } from "@/lib/brand";

function rupees(paise: number) {
  return "₹" + (paise / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

/** One editable band in the form. Kept as STRINGS until save: every amount goes
 *  through paiseFromRupeeInput, which refuses "1,25,000" rather than reading it
 *  as 1 the way parseFloat does. */
type BandDraft = { from: string; to: string; amount: string };

const EMPTY_BAND: BandDraft = { from: "", to: "", amount: "" };

/** What a notification must name, said when one of its three boxes is empty. */
const REQUIRED_SENTENCE =
  "The notification reference, its date and the effective-from date are all "
  + "required — a recorded figure that names no source is exactly what this "
  + "screen exists to replace.";

export default function StatutoryValuesPage() {
  // Who may record or remove a set of slabs: the pair the server asks for those writes (POST-A-545).
  const mayChange = useMayChange("payroll", "write");
  const [rows, setRows] = useState<PTSlabRow[]>([]);
  const [levying, setLevying] = useState<Record<string, string>>({});
  const [states, setStates] = useState<Record<string, string>>({});
  const [modelled, setModelled] = useState<string[]>([]);
  const [recorded, setRecorded] = useState<string[]>([]);
  const [conflicts, setConflicts] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  // Why the last Record was refused. The form is a full-screen overlay and the page's message line (`msg`) is drawn BEHIND it, so every sentence Record had (a state code
  // that is not two letters, the required fields, a band amount with a comma, the server's refusal of a set with a hole in it) went where the person could not see it and
  // pressing Record over a gap looked like a button that did nothing (PRE-A-015). They are said inside the form now, which stays open with what was typed.
  const [formError, setFormError] = useState<string | null>(null);

  const [state, setState] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [reference, setReference] = useState("");
  const [notifiedOn, setNotifiedOn] = useState("");
  // The effective-from date decides which payslips a recorded slab applies to, and the notification date is the source it names: text that
  // is not a date read as blank and the screen said they were "required" about boxes that held one (frontend_ux-19).
  const dates = useDateProblems();
  // The form is a full-screen overlay, so the page's message line is behind it: the date's sentence is shown inside it once a save has been tried. The sentence for a notification
  // that names no source or no date is DERIVED from the three boxes, so it goes the moment they are filled (it was a copy in the form's error that stayed after the fix).
  const missing = !reference.trim() || !notifiedOn || !effectiveFrom ? REQUIRED_SENTENCE : null;
  const refusal = useDateRefusal(dates.first ?? missing);
  const [basis, setBasis] = useState("");
  const [months, setMonths] = useState<number[]>([]);
  const [bands, setBands] = useState<BandDraft[]>([{ ...EMPTY_BAND, from: "0" }]);
  const [note, setNote] = useState("");
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = rowBusy || saving;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.statutoryValues.list();
      if (res.success && res.data) {
        setRows(res.data.pt_slabs ?? []);
        setLevying(res.data.pt_levying_states ?? {});
        setStates(res.data.states ?? {});
        setModelled(res.data.pt_modelled_states ?? []);
        setRecorded(res.data.pt_recorded_states ?? []);
        setConflicts(res.data.pt_conflicts ?? []);
      } else {
        setMsg({ type: "err", text: res.error ?? "Could not load the recorded slabs." });
      }
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "The request failed." });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  function reset() {
    setState(""); setEffectiveFrom(""); setReference(""); setNotifiedOn("");
    setBasis(""); setMonths([]); setNote("");
    setBands([{ ...EMPTY_BAND, from: "0" }]);
    setFormError(null);
  }

  async function save() {
    setFormError(null);
    const code = state.trim().toUpperCase();
    if (!/^[A-Z]{2}$/.test(code)) {
      setFormError('Choose the State these slabs are for.');
      return;
    }
    if (dates.first ?? missing) {
      refusal.refuse();
      return;
    }

    if (!basis) { setFormError("Read against: choose whether the slab is read against one month's gross or six months'."); return; }

    // Amounts through the exact parser. It REFUSES rather than coerces: a
    // rejected field is a question for the CA; a coerced one is a wrong
    // deduction nobody sees.
    const parsed: Array<{ from_paise: number; to_paise: number | null; amount_paise: number }> = [];
    for (let i = 0; i < bands.length; i++) {
      const band = bands[i];
      const from = paiseFromRupeeInput(band.from);
      const amount = paiseFromRupeeInput(band.amount);
      const to = band.to.trim() === "" ? null : paiseFromRupeeInput(band.to);
      if (from === null || amount === null || (band.to.trim() !== "" && to === null)) {
        setFormError(`Band ${i + 1}: the amounts must be plain figures in rupees (commas only where an amount is usually grouped, as in 1,25,000).`);
        return;
      }
      // The server's own sentences for a band's bounds (models/payroll.PTSlabSetIn, POST-A-392), said here before anything is sent:
      // the server used to refuse these in its framework's words, naming no band.
      if (from < 0) { setFormError(`Band ${i + 1}: the wage it starts from cannot be below zero.`); return; }
      if (to !== null && to <= from) {
        setFormError(`Band ${i + 1}: the wage it runs up to must be more than the wage it starts from, or left blank for the top band.`);
        return;
      }
      if (amount < 0) { setFormError(`Band ${i + 1}: the tax cannot be negative.`); return; }
      parsed.push({ from_paise: from, to_paise: to, amount_paise: amount });
    }

    setSaving(true);
    setMsg(null);
    try {
      const res = await api.statutoryValues.savePtSlabs({
        state: code,
        effective_from: effectiveFrom,
        notification_reference: reference.trim(),
        notification_date: notifiedOn,
        note: note.trim() || null,
        bands: parsed.map(b => ({ ...b, basis,
                                  months: months.length ? months : null })),
      });
      const body = res as unknown as { success?: boolean; error?: string; detail?: string };
      if (body?.success === false) {
        // The server's sentence says WHICH rule the set broke. A generic
        // "couldn't save" would throw away the only useful part.
        setFormError(body.error || body.detail || "The set was refused.");
        return;
      }
      setMsg({ type: "ok", text: `Recorded ${parsed.length} band(s) for ${code}.` });
      setShowForm(false);
      reset();
      await load();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "The request failed.");
    } finally {
      setSaving(false);
    }
  }

  async function remove(row: PTSlabRow) {
    setRowBusy(true);
    try {
    const ok = await confirmDialog({
      title: `Remove ${row.state} slabs effective ${row.effective_from}?`,
      message: "The whole version goes, not just this band. If nothing earlier "
             + "remains, the state goes back to being reported as a gap on every "
             + "run — which is the correct outcome: an employer deducting on slabs "
             + "nobody stands behind is exactly what the gap says. Runs already "
             + "posted keep what they withheld.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.statutoryValues.removePtSlabs(row.state, row.effective_from);
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "The request failed." });
    }
  } finally { setRowBusy(false); }
  }

  // Grouped for display: one card per (state, effective_from), which is what a
  // notification actually is.
  const versions = new Map<string, PTSlabRow[]>();
  for (const row of rows) {
    const key = `${row.state}|${row.effective_from}`;
    versions.set(key, [...(versions.get(key) ?? []), row]);
  }

  const levyingCodes = Object.keys(levying).sort();
  const stillMissing = levyingCodes.filter(
    c => !modelled.includes(c) && !recorded.includes(c));

  // The page opens on `payroll` `read` (the one table, lib/access/screenAccess.ts) and its two writes ask `payroll`
  // `write`: recording one of these deducts from every client of the firm with staff in that state.
  return (
    <>
      <div className="p-4 sm:p-6 max-w-ps-data mx-auto">
        <PageHeader
          back={{ href: "/settings", label: "Settings" }}
          icon={<Scale size={18} className="text-brand" />}
          title="Statutory values"
          subtitle={
            <>
              Professional tax is set by each state. {PRODUCT_NAME} has the slabs of{" "}
              {modelled.length} state{modelled.length === 1 ? "" : "s"} built in. For any other state,
              payroll deducts no professional tax and names the gap on the run, until you record
              that state&apos;s slabs here from its own notification. What you record is used for
              every client of your firm with staff in that state.
            </>
          }
          actions={mayChange ? (
            <button
              onClick={() => { if (showForm) return; reset(); refusal.clear(); setShowForm(true); }}
              className="inline-flex items-center gap-1.5 px-4 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover"
            >
              <Plus size={15} />Record a notification
            </button>
          ) : undefined}
          className="mb-5"
        />

        <ReadOnlyNotice resource="payroll" action="write" page="Statutory values" className="mb-4" />

        {msg && (
          <div className={`mb-4 px-3 py-2 rounded-lg text-sm ${
            msg.type === "ok" ? "bg-state-ready-surface text-state-ready border border-state-ready-border"
                              : "bg-state-problem-surface text-state-problem border border-state-problem-border"}`}>
            {msg.text}
          </div>
        )}

        {/* A set recorded against a state the CODE models is never applied, and
            saying so here is the only option that cannot mislead. */}
        {conflicts.length > 0 && (
          <div className="mb-4 px-3 py-2 rounded-lg bg-state-attention-surface border border-state-attention-border">
            <p className="flex items-center gap-1.5 text-sm font-medium text-state-attention">
              <AlertTriangle size={14} />Recorded, but not used
            </p>
            <ul className="mt-1 space-y-1">
              {conflicts.map((c, i) => (
                <li key={i} className="text-xs text-state-attention">{c}</li>
              ))}
            </ul>
          </div>
        )}

        {loading ? <TableSkeleton rows={4} /> : (
          <>
            {versions.size === 0 ? (
              <div className="bg-white border border-ps-border rounded-xl p-8 text-center shadow-sm">
                <p className="text-sm text-ps-label">
                  Nothing recorded yet. This ships empty and is never seeded — each state
                  sets its own slabs by its own notification, and a figure written from
                  memory is a wrong deduction in somebody&apos;s pay.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {Array.from(versions.entries()).sort().map(([key, bandRows]) => {
                  const first = bandRows[0];
                  return (
                    <div key={key} className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
                      <div className="px-4 py-3 flex items-start justify-between border-b border-ps-border">
                        <div>
                          <p className="text-sm font-semibold text-ps-ink">
                            {states[first.state] ?? first.state} — effective {formatDate(first.effective_from)}
                            {first.basis === "half_yearly" && (
                              <span className="ml-2 text-3xs font-medium text-brand bg-brand-surface px-1.5 py-0.5 rounded">
                                half-yearly
                              </span>
                            )}
                          </p>
                          {/* The authority, printed beside the figures. It is the
                              reason these numbers may drive a deduction at all. */}
                          <p className="text-xs text-ps-label mt-0.5">
                            {first.notification_reference} · notified {formatDate(first.notification_date)}
                            {first.months && first.months.length > 0 &&
                              ` · deducted in ${first.months.map((m: number) => MONTHS[m - 1]).join(", ")}`}
                          </p>
                          {first.note && <p className="text-xs text-ps-hint mt-0.5">{first.note}</p>}
                        </div>
                        {mayChange && (
                          <Button variant="plain" size="none" spinner={false} disabled={actionInFlight} onClick={() => remove(first)}
                            className="text-ps-hint hover:text-state-problem shrink-0"
                            aria-label="Remove this version">
                            <Trash2 size={15} />
                          </Button>
                        )}
                      </div>
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
                            <th className="text-left px-4 py-2">From</th>
                            <th className="text-left px-4 py-2">To</th>
                            <th className="text-right px-4 py-2">Tax</th>
                          </tr>
                        </thead>
                        <tbody>
                          {[...bandRows].sort((a, b) => a.from_paise - b.from_paise).map(b => (
                            <tr key={b.id} className="border-t border-ps-border">
                              <td className="px-4 py-2 text-ps-body">{rupees(b.from_paise)}</td>
                              <td className="px-4 py-2 text-ps-body">
                                {b.to_paise === null
                                  ? <span className="text-ps-hint">and above</span>
                                  : rupees(b.to_paise)}
                              </td>
                              <td className="px-4 py-2 text-right font-medium text-ps-ink">
                                {rupees(b.amount_paise)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Which states still deduct nothing. Named rather than counted, so
                a CA can see whether any of them is one of their clients'. */}
            {stillMissing.length > 0 && (
              <div className="mt-5 bg-white border border-ps-border rounded-xl p-4 shadow-sm">
                <p className="text-sm font-medium text-ps-ink">
                  {stillMissing.length} state{stillMissing.length === 1 ? "" : "s"} still
                  deduct nothing
                </p>
                <p className="text-xs text-ps-label mt-0.5">
                  {PRODUCT_NAME} lists these as levying professional tax and has no slabs for
                  them, so an employee in one of them has none withheld and the payroll run
                  names the gap. Record a state&apos;s slabs above if your firm has staff there.
                  The list is {PRODUCT_NAME}&apos;s own and has not been confirmed against each
                  state&apos;s current law, so check your state before relying on it.
                </p>
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {stillMissing.map(code => (
                    <span key={code} className="text-2xs px-2 py-0.5 rounded bg-ps-muted text-ps-label">
                      {levying[code]} ({code})
                    </span>
                  ))}
                </div>
              </div>
            )}
          </>
        )}

        <LabourWelfareFundAmounts mayChange={mayChange} />

        {showForm && (
          // The shared dialog (POST-A-130). Its close is held while the notification is being recorded.
          <Modal title="Record a notification" maxWidthClass="max-w-2xl" onClose={() => { if (!saving) setShowForm(false); }}
            footer={<>
              <button onClick={() => setShowForm(false)} disabled={saving}
                className="px-4 py-1.5 text-sm text-ps-label hover:bg-ps-bg rounded-lg disabled:opacity-50">Cancel</button>
              <Button variant="plain" size="none" spinner={false} onClick={save} disabled={actionInFlight}
                className="px-4 py-1.5 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover disabled:opacity-50">
                {saving ? "Saving…" : "Record"}
              </Button>
            </>}>

              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label htmlFor="sv-state" className="block text-2xs text-ps-label mb-1">State</label>
                    {/* Every State, and not only those listed as charging the tax: the list is this product's own and a notification outranks it. */}
                    <Select id="sv-state" value={state} onChange={e => setState(e.target.value)} size="sm">
                      <option value="">Choose the State</option>
                      {Object.entries(states).sort((a, b) => a[1].localeCompare(b[1])).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
                    </Select>
                  </div>
                  <div>
                    <label htmlFor="sv-effective-from" className="block text-2xs text-ps-label mb-1">Effective from</label>
                    <DateInput id="sv-effective-from" value={effectiveFrom} onChange={setEffectiveFrom}
                      onStateChange={dates.watch("effective", "Effective from")}
                      size="sm" />
                  </div>
                  <Field label="Notification reference" value={reference} onChange={setReference} placeholder="PFT-2026/CR-12/Taxation-3" />
                  <div>
                    <label htmlFor="sv-notified-on" className="block text-2xs text-ps-label mb-1">Notification date</label>
                    {/* A notification the CA has read has been issued: its date cannot be after today. The day it TAKES EFFECT (above) can be ahead. */}
                    <DateInput id="sv-notified-on" value={notifiedOn} onChange={setNotifiedOn} notAfter={todayIstISO()}
                      onStateChange={dates.watch("notified", "Notification date", { afterMax: true })}
                      size="sm" />
                  </div>
                </div>

                <div>
                  <label className="block text-2xs text-ps-label mb-1">Read against</label>
                  <Select aria-label="Read against" value={basis} onChange={e => setBasis(e.target.value)}
                    size="sm">
                    <option value="">Choose</option>
                    <option value="monthly">The month&apos;s gross</option>
                    <option value="half_yearly">Six months&apos; gross (half-yearly levy)</option>
                  </Select>
                </div>

                <div>
                  <label className="block text-2xs text-ps-label mb-1">
                    Deducted in — leave all unticked for every month
                  </label>
                  <div className="flex flex-wrap gap-1">
                    {MONTHS.map((m, i) => (
                      <button key={m} type="button"
                        onClick={() => setMonths(prev => prev.includes(i + 1)
                          ? prev.filter(x => x !== i + 1) : [...prev, i + 1].sort((a, b) => a - b))}
                        className={`text-2xs px-2 py-1 rounded border ${
                          months.includes(i + 1)
                            ? "bg-brand text-white border-brand"
                            : "border-ps-border text-ps-label hover:bg-ps-bg"}`}>
                        {m}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-2xs text-ps-label">
                      Bands — must start at ₹0, meet end to start, and leave the last &quot;To&quot; blank
                    </label>
                    <button type="button" onClick={() => setBands(b => [...b, { ...EMPTY_BAND }])}
                      className="text-2xs text-link hover:underline">+ band</button>
                  </div>
                  {/* A phone puts each band on two lines (from and to, then the tax and its remove button): three amount boxes in a
                      row do not fit a dialog 328 pixels wide, and the dialog scrolled sideways (POST-B-280). On any touch screen
                      the boxes may also shrink below their natural width, which the larger touch type makes wider than a
                      tablet's dialog. */}
                  <div className="space-y-1.5 max-sm:space-y-3">
                    {bands.map((band, i) => (
                      <div key={i} className="grid grid-cols-[1fr_1fr_1fr_auto] gap-1.5 items-center max-sm:grid-cols-2">
                        <Input aria-label={`Band ${i + 1}: from (₹)`} value={band.from} placeholder="From ₹"
                          onChange={e => setBands(b => b.map((x, j) => j === i ? { ...x, from: e.target.value } : x))}
                          size="sm" className="max-sm:min-w-0 [@media(pointer:coarse)]:min-w-0 w-auto" />
                        <Input aria-label={`Band ${i + 1}: to (₹), blank for and above`} value={band.to} placeholder="To ₹ (blank = and above)"
                          onChange={e => setBands(b => b.map((x, j) => j === i ? { ...x, to: e.target.value } : x))}
                          size="sm" className="max-sm:min-w-0 [@media(pointer:coarse)]:min-w-0 w-auto" />
                        <Input aria-label={`Band ${i + 1}: tax (₹)`} value={band.amount} placeholder="Tax ₹"
                          onChange={e => setBands(b => b.map((x, j) => j === i ? { ...x, amount: e.target.value } : x))}
                          size="sm" className="max-sm:min-w-0 [@media(pointer:coarse)]:min-w-0 w-auto" />
                        <button type="button" disabled={bands.length === 1} aria-label={`Remove band ${i + 1}`}
                          onClick={() => setBands(b => b.filter((_, j) => j !== i))}
                          className="text-ps-hint hover:text-state-problem disabled:opacity-30 max-sm:justify-self-start max-sm:p-2">
                          <Trash2 size={14} />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>

                <Field label="Note (optional)" value={note} onChange={setNote} placeholder="Anything the next reviewer should know" />
                {(refusal.shown ?? formError) && (
                  <p role="alert" className="text-xs text-state-problem">{refusal.shown ?? formError}</p>
                )}
              </div>

          </Modal>
        )}
      </div>
    </>
  );
}

function Field({ label, value, onChange, placeholder }: {
  label: string; value: string; onChange: (v: string) => void;
  placeholder?: string;
}) {
  return (
    <div>
      <label className="block text-2xs text-ps-label mb-1">{label}</label>
      <Input aria-label={label} type="text" value={value} placeholder={placeholder}
        onChange={e => onChange(e.target.value)}
        size="sm" />
    </div>
  );
}
