"use client";

/**
 * The GST rates the firm has recorded for one HSN or SAC code, each from a day and, where it ended, to a day (POST-B-200).
 *
 * The firm's own record: nothing here is supplied by the product, and no calculation reads it. A sales invoice shows it under the lines when it
 * differs from the rate typed (`components/invoices/RecordedRateHint`), and the CA chooses.
 */
import { useCallback, useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { api, type RecordedHsnRate } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select } from "@/components/ui/field";
import { EmptyState } from "@/components/ui/states";

export function RecordedRates({ code, mayChange, onClose }: {
  code: { id: string; hsn_code: string };
  mayChange: boolean;
  onClose: () => void;
}) {
  const [rates, setRates] = useState<RecordedHsnRate[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [rate, setRate] = useState("");
  const [kind, setKind] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [notes, setNotes] = useState("");
  const dates = useDateProblems();

  const load = useCallback(async () => {
    try {
      const r = await api.firmHsnRateHistory.list(code.id);
      if (!r.success) throw new Error(r.error || "The recorded rates could not be read.");
      setRates(arrayOrEmpty<RecordedHsnRate>(r.data));
    } catch (e) {
      setProblem(failureSentence(e, "The recorded rates could not be read.", "read"));
    }
  }, [code.id]);
  useEffect(() => { void load(); }, [load]);

  async function add() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    const bps = bpsFromPercentInput(rate.trim());
    if (bps === null || rate.trim() === "" || bps > 10_000) { setProblem("Type the GST rate as a percentage from 0 to 100."); return; }
    if (!kind) { setProblem("Say whether the supply is taxable, exempt, nil rated or non-GST."); return; }
    if (!from) { setProblem("Give the day the rate began."); return; }
    setSaving(true);
    setProblem(null);
    try {
      const r = await api.firmHsnRateHistory.add({
        firm_hsn_library_id: code.id, supply_type: kind, gst_rate_pct: bps / 100, effective_from: from, effective_to: to || null, notes: notes.trim() || null });
      if (!r.success) throw new Error(r.error || "The rate was not recorded.");
      setRate(""); setKind(""); setFrom(""); setTo(""); setNotes("");
      await load();
    } catch (e) {
      setProblem(failureSentence(e, "The rate was not recorded."));
    } finally {
      setSaving(false);
    }
  }

  async function remove(row: RecordedHsnRate) {
    if (!(await confirmDialog({ title: `Remove ${Number(row.gst_rate_pct)}% from ${formatDate(row.effective_from)}?`,
      message: "Invoices already made keep the rate they were made with.", confirmLabel: "Remove", danger: true }))) return;
    setSaving(true);
    setProblem(null);
    try {
      const r = await api.firmHsnRateHistory.remove(row.id);
      if (!r.success) throw new Error(r.error || "The rate was not removed.");
      await load();
    } catch (e) {
      setProblem(failureSentence(e, "The rate was not removed."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={`GST rates for ${code.hsn_code}`} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}>
      <p className="text-xs text-ps-label">
        The rates your firm has recorded for this code, with their dates. A new sales invoice says so when its rate differs from the one recorded for
        its date. It changes no invoice by itself.
      </p>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {rates === null ? (
        !problem && <LoadingRegion label="Reading the recorded rates"><SkeletonText lines={2} /></LoadingRegion>
      ) : rates.length === 0 ? (
        <EmptyState className="py-4" title="Nothing recorded yet" description={mayChange ? "Add a rate and the day it began." : "A member who can change the library records them here."} />
      ) : (
        <ul className="divide-y divide-ps-border rounded border border-ps-border text-xs">
          {rates.map((r) => (
            <li key={r.id} className="flex items-start gap-3 px-3 py-2">
              <span className="w-12 shrink-0 text-right font-medium tabular-nums text-ps-ink">{Number(r.gst_rate_pct)}%</span>
              <span className="min-w-0 flex-1 text-ps-body">
                from {formatDate(r.effective_from)}{r.effective_to ? ` to ${formatDate(r.effective_to)}` : ""}
                {r.notes && <span className="block break-words text-ps-hint">{r.notes}</span>}
              </span>
              {mayChange && (
                <Button variant="plain" size="none" onClick={() => remove(r)} disabled={saving} aria-label={`Remove ${Number(r.gst_rate_pct)}% from ${formatDate(r.effective_from)}`}
                  className="p-1 text-ps-label hover:text-state-problem"><Trash2 size={13} /></Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {mayChange && (
        <div className="grid grid-cols-3 gap-2 rounded border border-ps-border p-3 max-sm:grid-cols-1">
          <label className="text-2xs text-ps-label">GST rate (%)
            <Input inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} size="sm" className="mt-0.5 block" />
          </label>
          <label className="text-2xs text-ps-label">The supply is
            <Select value={kind} onChange={(e) => setKind(e.target.value)} size="sm" className="mt-0.5 block">
              <option value="">Choose</option>
              <option value="taxable">Taxable</option><option value="exempt">Exempt</option><option value="nil">Nil rated</option><option value="non_gst">Non-GST</option>
            </Select>
          </label>
          <label className="text-2xs text-ps-label">From
            <DateInput id="recorded-rate-from" value={from} onChange={setFrom} onStateChange={dates.watch("from", "From")} size="sm" className="mt-0.5 block" />
          </label>
          <label className="text-2xs text-ps-label">Until (empty if it still applies)
            <DateInput id="recorded-rate-until" value={to} anchor={from || null} notBefore={from || null} onChange={setTo} onStateChange={dates.watch("to", "Until")} size="sm" className="mt-0.5 block" />
          </label>
          <label className="col-span-3 text-2xs text-ps-label max-sm:col-span-1">Where it comes from
            <Input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Notification 9/2025-Central Tax (Rate)" size="sm" className="mt-0.5 block" />
          </label>
          <div className="col-span-3 max-sm:col-span-1"><Button size="sm" className="text-xs" onClick={add} disabled={saving}>Record rate</Button></div>
        </div>
      )}
    </Modal>
  );
}
