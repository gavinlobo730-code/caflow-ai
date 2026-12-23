"use client";

/**
 * THE REVERSALS AND RECLAIMS OF GSTR-3B TABLE 4, AND TABLE 11 ADVANCES (GST-13).
 *
 * Four finished endpoints that no screen reached:
 *
 *   GET  /gst-workspace/itc/register            what 4(B) and 4(D)(1) declare
 *   POST /gst-workspace/itc/register/reversal   classify a journal as a reversal
 *   POST /gst-workspace/itc/register/reclaim    …and its reclaim
 *   GET  /gst-workspace/gstr1/advances          GSTR-1 Table 11
 *
 * IT REGISTERS A JOURNAL, IT DOES NOT POST ONE. Giving credit back is a real
 * movement — a credit to GST Input — and a Rule 37, 37A, 42 or 43 reversal is
 * prepared and posted from its own working on the GSTR-3B screen, which
 * registers it in the same step (POST-B-101). This form is for an entry already
 * on the books. What was missing was never a way to POST the reversal; it
 * was a way to say WHAT IT WAS. A journal crediting GST Input could be a
 * Rule 37 reversal, a cancelled bill, or a plain correction, and the return
 * has to tell them apart.
 *
 * BOTH BOXES, SINCE MIGRATION 362. A reclaimable reversal is Table 4(B)(2) and a
 * permanent one Table 4(B)(1). What must NOT be registered is a reversal the
 * return already reads off a document (a cancelled bill, blocked credit on a
 * line): that would declare it twice, and the notes on the list say so.
 *
 * TABLE 11 IS NAMED AND NOT COMPUTED, and the panel says so in the server's
 * own words. A Table 11 row needs the place of supply and the tax RATE of a
 * supply that has not happened yet; a receipt records an amount, a customer
 * and a date. Inventing a rate would invent a liability on a filed return.
 */

import { useCallback, useState } from "react";
import { api } from "@/lib/api";
import type {
  GSTR1Advances, ITCHeads, ITCRegisterPeriod, ITCRegisterRow,
} from "@/lib/api";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { gstPeriodLabel, isGstPeriod } from "@/lib/gst/period";
import { Callout } from "@/components/ui/callout";
import { formatPaise } from "@/lib/money/format";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

function money(paise?: number | null) {
  const p = Number(paise ?? 0);
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(p);
}

const FIELD =
  "border border-ps-border rounded-lg px-2 py-1.5 text-sm outline-none focus:border-brand";

/** Kept in step with services/itc_register_service.ALL_REASONS — a reason this list offers that the server rejects is a form that fails
 *  on submit. `permanent` says which box it is declared in, and that it can never be reclaimed. */
const REASONS: { code: string; label: string; note: string; permanent?: true }[] = [
  { code: "rule_37", label: "Rule 37 — supplier unpaid 180 days",
    note: "Credit taken on a bill not paid within 180 days of the invoice date. Reclaimable on payment." },
  { code: "rule_37a", label: "Rule 37A — supplier did not pay the tax",
    note: "The supplier filed GSTR-1 but not GSTR-3B by 30 September. Reclaimable when they do." },
  { code: "section_16_2b", label: "§16(2)(b) — goods or services not received",
    note: "Credit taken before receipt. Reclaimable on receipt." },
  { code: "section_16_2c", label: "§16(2)(c) — tax not paid to Government",
    note: "Reclaimable once the supplier's tax reaches the Government." },
  { code: "other", label: "Other reclaimable reversal",
    note: "Anything else that will come back." },
  { code: "rule_42", label: "Rule 42 — inputs used partly for exempt supplies", permanent: true,
    note: "D1 + D2 of the period. Permanent: it is not reclaimed, and the year-end true-up settles it." },
  { code: "rule_43", label: "Rule 43 — capital goods used partly for exempt supplies", permanent: true,
    note: "Te of the period. Permanent: it is not reclaimed." },
  { code: "rule_38", label: "Rule 38 — bank or financial institution", permanent: true,
    note: "The half of the credit a bank or financial institution gives up. Permanent." },
  { code: "section_17_5_h", label: "§17(5)(h) — goods lost, destroyed, written off or given away", permanent: true,
    note: "Permanent. A stock write-off made on the Inventory screen registers this itself: do not register it again here." },
  { code: "section_17_5_other", label: "§17(5) — any other blocked credit", permanent: true,
    note: "Permanent. NOT for blocked credit recorded on a bill's own line: the return reads that off the bill, and this would count it twice." },
];

const HEADS: { key: keyof ITCHeads; label: string }[] = [
  { key: "igst_paise", label: "IGST" },
  { key: "cgst_paise", label: "CGST" },
  { key: "sgst_paise", label: "SGST" },
  { key: "cess_paise", label: "Cess" },
];

function HeadTotals({ totals }: { totals?: Partial<ITCHeads> }) {
  return (
    <span className="font-mono text-2xs text-ps-label">
      {HEADS.map((h) => `${h.label} ${money(totals?.[h.key])}`).join(" · ")}
    </span>
  );
}

function RegisterTable({ rows, title, table, empty }: {
  rows: ITCRegisterRow[]; title: string; table: string; empty: string;
}) {
  return (
    <div className="rounded-xl border border-ps-border p-3">
      <p className="text-xs font-semibold text-ps-ink">
        {title} <span className="text-ps-hint font-normal">· Table {table}</span>
      </p>
      {rows.length === 0 ? (
        <p className="text-2xs text-ps-hint mt-2">{empty}</p>
      ) : (
        <div className="overflow-x-auto mt-2">
          <table className="w-full text-2xs">
            <thead>
              <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                <th className="py-1.5 pr-2">Reason</th>
                <th className="py-1.5 pr-2">Journal</th>
                {HEADS.map((h) => (
                  <th key={h.key} className="py-1.5 pr-2 text-right">{h.label}</th>
                ))}
                <th className="py-1.5">Note</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-b border-ps-border">
                  <td className="py-1.5 pr-2 text-ps-ink">
                    {REASONS.find((x) => x.code === r.reason_code)?.label
                      ?? r.reason_code ?? "—"}
                  </td>
                  <td className="py-1.5 pr-2 font-mono text-3xs text-ps-hint">
                    {r.journal_entry_id?.slice(0, 8) ?? "—"}
                  </td>
                  {HEADS.map((h) => (
                    <td key={h.key} className="py-1.5 pr-2 text-right font-mono">
                      {money(r[h.key])}
                    </td>
                  ))}
                  <td className="py-1.5 text-ps-label">{r.notes ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function ItcRegisterTab({ clientId }: { clientId: string }) {
  const [period, setPeriod] = useState("");
  const [register, setRegister] = useState<ITCRegisterPeriod | null>(null);
  const [advances, setAdvances] = useState<GSTR1Advances | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  // The form. `kind` decides which endpoint takes it, and the two need
  // different things: a reversal names a REASON, a reclaim names the reversal
  // it brings back.
  const [kind, setKind] = useState<"reversal" | "reclaim">("reversal");
  const [journalId, setJournalId] = useState("");
  const [reason, setReason] = useState("rule_37");
  const [reverses, setReverses] = useState("");
  const [purchaseBillId, setPurchaseBillId] = useState("");
  const [notes, setNotes] = useState("");
  const [amounts, setAmounts] = useState<Record<string, string>>({});

  const load = useCallback(async (p: string) => {
    setBusy("load"); setErr(null); setOk(null);
    try {
      const [reg, adv] = await Promise.all([
        api.gstWorkspace.itcRegister(clientId, p),
        api.gstWorkspace.gstr1Advances(clientId, p),
      ]);
      if (!reg?.success) throw new Error(reg?.error ?? "The register did not load.");
      setRegister(objectWithLists<ITCRegisterPeriod>(reg.data, "reversals", "reclaims", "permanent_reversals"));
      // The advances panel is supplementary: a failure there must not hide the
      // register, which is the figure a return depends on.
      setAdvances(adv?.success ? objectWithLists<GSTR1Advances>(adv.data, "unadjusted_advances") : null);
    } catch (e) {
      setRegister(null); setAdvances(null);
      setErr(e instanceof Error ? e.message : "That did not load.");
    } finally { setBusy(null); }
  }, [clientId]);

  const typed = HEADS.map((h) => ({
    key: h.key,
    paise: (amounts[h.key] ?? "").trim() === ""
      ? 0 : paiseFromRupeeInput(amounts[h.key] ?? ""),
  }));
  const anyBad = typed.some((t) => t.paise === null);
  const total = typed.reduce((n, t) => n + (t.paise ?? 0), 0);

  async function record() {
    setBusy("record"); setErr(null); setOk(null);
    try {
      const heads = Object.fromEntries(
        typed.map((t) => [t.key, t.paise ?? 0])) as unknown as Partial<ITCHeads>;
      const res = kind === "reversal"
        ? await api.gstWorkspace.itcRegisterReversal({
            client_id: clientId, journal_entry_id: journalId.trim(), period,
            reason_code: reason,
            purchase_bill_id: purchaseBillId.trim() || undefined,
            notes: notes.trim() || undefined, ...heads,
          })
        : await api.gstWorkspace.itcRegisterReclaim({
            client_id: clientId, journal_entry_id: journalId.trim(), period,
            reverses_id: reverses.trim(),
            notes: notes.trim() || undefined, ...heads,
          });
      if (!res?.success) throw new Error(res?.error ?? "That was not recorded.");
      setOk(kind === "reversal"
        ? `Recorded. It will be declared in GSTR-3B Table ${REASONS.find((r) => r.code === reason)?.permanent ? "4(B)(1)" : "4(B)(2)"}.`
        : "Recorded. It will be declared in GSTR-3B Table 4(D)(1).");
      setJournalId(""); setReverses(""); setPurchaseBillId(""); setNotes("");
      setAmounts({});
      await load(period);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "That was not recorded.");
    } finally { setBusy(null); }
  }

  const canRecord = isGstPeriod(period) && journalId.trim() !== "" && !anyBad
    && total > 0 && (kind === "reversal" || reverses.trim() !== "");

  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-ps-border bg-ps-bg p-3">
        <p className="text-xs text-ps-body">
          Credit given back for good (Table <b>4(B)(1)</b>), credit given back that can be
          reclaimed (Table <b>4(B)(2)</b>), and the reclaims (Table <b>4(D)(1)</b>).
        </p>
        <p className="text-3xs text-ps-hint mt-1 max-w-[90ch]">
          Nothing here posts to the ledger. It says what a posted entry <i>was</i>, so the
          return can declare it, and a row claiming more than its entry moved is refused.
          A Rule 37, 37A, 42 or 43 reversal can be prepared, posted and registered in one
          step from its working under GST, GSTR-3B. A cancelled bill and blocked credit on
          a bill&apos;s line are read off the documents, so neither is registered here.
        </p>
      </div>

      <div className="flex items-end gap-2 flex-wrap">
        <label className="text-2xs text-ps-label">
          Period
          <input value={period} placeholder="062026"
            onChange={(e) => setPeriod(e.target.value.replace(/[^0-9]/g, "").slice(0, 6))}
            inputMode="numeric" className={`${FIELD} block mt-1 w-32`} />
        </label>
        <button onClick={() => load(period)}
          disabled={busy !== null || !isGstPeriod(period)}
          className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body disabled:opacity-40">
          {busy === "load" ? "Loading…" : "Load the register"}
        </button>
        {isGstPeriod(period) && (
          <span className="text-2xs text-ps-hint pb-1.5">{gstPeriodLabel(period)}</span>
        )}
      </div>

      {err && <Callout tone="problem">{err}</Callout>}
      {ok && <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">{ok}</p>}

      {/* A read the Load button starts (POST-A-449): the button keeps its own label, and the place the register will be drawn
          says what is being read, and that the server may be waking up, while the read is out. */}
      {busy === "load" && (
        <LoadingRegion label="Loading the ITC register"><SkeletonText lines={3} /></LoadingRegion>
      )}

      {register && (
        <div className="space-y-3">
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div className="rounded-lg border border-ps-border p-2.5">
              <p className="text-3xs text-ps-hint">Given back for good · Table 4(B)(1)</p>
              <HeadTotals totals={register.permanent_reversal_totals} />
            </div>
            <div className="rounded-lg border border-ps-border p-2.5">
              <p className="text-3xs text-ps-hint">Reversed, reclaimable · Table 4(B)(2)</p>
              <HeadTotals totals={register.reversal_totals} />
            </div>
            <div className="rounded-lg border border-ps-border p-2.5">
              <p className="text-3xs text-ps-hint">Reclaimed · Table 4(D)(1)</p>
              <HeadTotals totals={register.reclaim_totals} />
            </div>
          </div>

          <RegisterTable rows={register.permanent_reversals ?? []} title="Permanent reversals" table="4(B)(1)"
            empty="No permanent reversal is registered for this period. Blocked credit on a bill and cancelled bills are read off the documents." />
          <RegisterTable rows={register.reversals} title="Reclaimable reversals" table="4(B)(2)"
            empty="Nothing reclaimable was reversed in this period." />
          <RegisterTable rows={register.reclaims} title="Reclaims" table="4(D)(1)"
            empty="Nothing was reclaimed in this period." />
        </div>
      )}

      {/* ── Recording one ────────────────────────────────────────────────── */}
      {isGstPeriod(period) && (
        <div className="rounded-xl border border-ps-border p-3 space-y-3">
          <div className="flex items-center gap-2">
            {(["reversal", "reclaim"] as const).map((k) => (
              <button key={k} onClick={() => { setKind(k); setErr(null); setOk(null); }}
                className={`px-2.5 py-1 text-xs rounded-lg border ${
                  kind === k ? "bg-brand-dark text-white border-brand-dark"
                             : "border-ps-border text-ps-label hover:bg-ps-bg"}`}>
                {k === "reversal" ? "Record a reversal" : "Record a reclaim"}
              </button>
            ))}
          </div>

          <p className="text-3xs text-ps-hint max-w-[90ch]">
            {kind === "reversal"
              ? "Point at a journal already posted for this reversal and say which rule it was under. The server checks it against the GST Input movement on that journal and refuses a row the ledger cannot support."
              : "Point at a journal already posted for the reclaim and name the reversal it brings back. Refused if it would reclaim more than that reversal still has outstanding — credit can only come back once."}
          </p>

          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="text-2xs text-ps-label">
              Journal entry id
              <input value={journalId} onChange={(e) => setJournalId(e.target.value)}
                placeholder="the posted journal this classifies"
                className={`${FIELD} w-full mt-1`} />
            </label>

            {kind === "reversal" ? (
              <label className="text-2xs text-ps-label">
                Reason
                <select value={reason} onChange={(e) => setReason(e.target.value)}
                  className={`${FIELD} w-full mt-1`}>
                  {REASONS.map((r) => (
                    <option key={r.code} value={r.code}>{r.label}</option>
                  ))}
                </select>
                <span className="block text-3xs text-ps-hint mt-0.5">
                  {REASONS.find((r) => r.code === reason)?.note}
                </span>
              </label>
            ) : (
              <label className="text-2xs text-ps-label">
                Reverses which register row?
                <select value={reverses} onChange={(e) => setReverses(e.target.value)}
                  className={`${FIELD} w-full mt-1`}>
                  <option value="">— pick the reversal —</option>
                  {(register?.reversals ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {REASONS.find((x) => x.code === r.reason_code)?.label ?? r.reason_code}
                      {" · "}{money((r.igst_paise ?? 0) + (r.cgst_paise ?? 0)
                                    + (r.sgst_paise ?? 0) + (r.cess_paise ?? 0))}
                    </option>
                  ))}
                </select>
                {!register?.reversals?.length && (
                  <span className="block text-3xs text-state-attention mt-0.5">
                    Load a period that has a reversal first — a reclaim has to name one.
                  </span>
                )}
              </label>
            )}

            {kind === "reversal" && (
              <label className="text-2xs text-ps-label">
                Purchase bill (optional)
                <input value={purchaseBillId} onChange={(e) => setPurchaseBillId(e.target.value)}
                  className={`${FIELD} w-full mt-1`} />
              </label>
            )}

            <label className="text-2xs text-ps-label">
              Note
              <input value={notes} onChange={(e) => setNotes(e.target.value)}
                className={`${FIELD} w-full mt-1`} />
            </label>
          </div>

          <div className="grid grid-cols-4 gap-3 max-sm:grid-cols-1">
            {HEADS.map((h) => {
              const bad = (amounts[h.key] ?? "").trim() !== ""
                && paiseFromRupeeInput(amounts[h.key] ?? "") === null;
              return (
                <label key={h.key} className="text-2xs text-ps-label">
                  {h.label}
                  <input value={amounts[h.key] ?? ""} type="text" inputMode="decimal"
                    onChange={(e) => setAmounts((a) => ({ ...a, [h.key]: e.target.value }))}
                    className={`${FIELD} w-full mt-1 text-right ${bad ? "border-state-problem" : ""}`} />
                  {bad && <span className="text-3xs text-state-problem">Not an amount.</span>}
                </label>
              );
            })}
          </div>

          <div className="flex items-center justify-between">
            <span className="text-2xs text-ps-label">
              Total <span className="font-mono text-ps-ink">{money(total)}</span>
              {total === 0 && !anyBad && (
                <span className="text-ps-hint"> · a nil row declares nothing</span>
              )}
            </span>
            <Button variant="plain" size="none" onClick={record} disabled={busy !== null || !canRecord}
              className="px-3 py-1.5 text-xs rounded-lg bg-brand-dark text-white disabled:opacity-40">
              {busy === "record" ? "Recording…" : "Record"}
            </Button>
          </div>
        </div>
      )}

      {/* ── Table 11 advances ────────────────────────────────────────────── */}
      {advances && (
        <div className="rounded-xl border border-ps-border p-3 space-y-2 border-t">
          <p className="text-xs font-semibold text-ps-ink">
            Advances against no invoice — GSTR-1 Table 11
            <span className="text-ps-hint font-normal"> · {advances.count}</span>
          </p>

          {/* WHICH KIND OF EMPTY THIS IS, AND THE SERVER SAYS SO IN THE
              PAYLOAD. An empty Table 11 means "no advances" for a client whose
              advances bear GST and "not switched on" for one whose do not, and
              the two need opposite actions. Amber only for the second: the
              banner used to be unconditional and told every CA the platform
              does not compute Table 11 while their filed GSTR-1 carried it. */}
          <div className={advances.table_11_computed
            ? "rounded-lg border border-ps-border bg-ps-bg p-2.5"
            : "rounded-lg border border-state-attention-border bg-state-attention-surface p-2.5"}>
            <p className={`text-2xs font-semibold ${
              advances.table_11_computed ? "text-ps-body" : "text-state-attention"}`}>
              {advances.table_11_computed
                ? "Table 11 is computed for this client"
                : "Table 11 is not computed for this client"}
            </p>
            <p className={`text-2xs mt-0.5 max-w-[90ch] ${
              advances.table_11_computed ? "text-ps-label" : "text-state-attention"}`}>
              {advances.why}
            </p>
            {advances.rule && (
              <p className={`text-3xs mt-1 ${
                advances.table_11_computed ? "text-ps-label" : "text-state-attention"}`}>
                {advances.rule}
              </p>
            )}
          </div>

          {advances.unadjusted_advances.length === 0 ? (
            <p className="text-2xs text-ps-hint">
              No unadjusted advances in {gstPeriodLabel(advances.period)}.
            </p>
          ) : (
            <div className="ps-table-scroll">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="py-1.5 pr-2">Receipt</th>
                    <th className="py-1.5 pr-2">Date</th>
                    <th className="py-1.5 pr-2">Customer</th>
                    <th className="py-1.5 pr-2 text-right">Received</th>
                    <th className="py-1.5 text-right">Unadjusted</th>
                  </tr>
                </thead>
                <tbody>
                  {advances.unadjusted_advances.map((a) => (
                    <tr key={a.receipt_id} className="border-b border-ps-border">
                      <td className="py-1.5 pr-2 font-mono text-ps-ink">{a.receipt_no ?? "—"}</td>
                      <td className="py-1.5 pr-2 text-ps-label">{formatDate(a.receipt_date)}</td>
                      <td className="py-1.5 pr-2 text-ps-label">
                        {a.customer_name ?? "—"}
                        {a.customer_gstin && (
                          <span className="block text-3xs text-ps-hint font-mono">
                            {a.customer_gstin}
                          </span>
                        )}
                      </td>
                      <td className="py-1.5 pr-2 text-right font-mono">{money(a.amount_paise)}</td>
                      <td className="py-1.5 text-right font-mono text-state-attention">
                        {money(a.unadjusted_paise)}
                      </td>
                    </tr>
                  ))}
                  <tr className="font-semibold text-ps-ink">
                    <td className="py-1.5 pr-2" colSpan={4}>Total unadjusted</td>
                    <td className="py-1.5 text-right font-mono">
                      {money(advances.total_unadjusted_paise)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
