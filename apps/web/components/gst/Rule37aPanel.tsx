"use client";

/**
 * CGST Rule 37A on the GSTR-3B screen: the credit that rests on each supplier having filed GSTR-3B, month by month, and what the CA found
 * when they looked on the portal (POST-B-100). Whether a supplier filed is in no file, so nothing here works it out: a month shows what
 * was recorded or "not checked", and only a month recorded as not filed can be given back. Every date, sentence and figure is the
 * server's; recording an answer writes it and reads the report again.
 */
import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { Rule37AReport, Rule37ASupplier } from "@/lib/data/gst";
import { formatDate } from "@/lib/dates/format";
import { gstPeriodLabel } from "@/lib/gst/period";
import { formatPaise } from "@/lib/money/format";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

const ANSWERS = [["", "Not checked"], ["filed", "Filed"], ["not_filed", "Not filed"]] as const;
const answerOf = (filed: boolean | null) => (filed === null ? "" : filed ? "filed" : "not_filed");
const saidOf = (answer: string) => (answer === "" ? null : answer === "filed");

export function Rule37aPanel({ clientId, report: rule37a, error, onRecorded, onPrepare }: {
  clientId: string; report: Rule37AReport | null; error: string | null;
  onRecorded: () => Promise<void> | void; onPrepare: (supplier: Rule37ASupplier) => void;
}) {
  const permissions = usePermissions();
  const mayRecord = permissions.can("gst", "compute");
  const mayPost = mayRecord && permissions.can("accounting", "write");
  const [open, setOpen] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState("");

  const record = async (supplier: Rule37ASupplier, periods: string[], filed: boolean | null) => {
    if (!supplier.vendor_gstin) return;
    setSaving(true); setProblem("");
    try {
      const res = await api.itcReversals.recordSupplierFiling({ client_id: clientId, supplier_gstin: supplier.vendor_gstin, periods, filed });
      if (!res.success) throw new Error(res.error ?? "That was not recorded.");
      await onRecorded();
    } catch (e) {
      setProblem(failureSentence(e, "That was not recorded."));
    } finally {
      setSaving(false);
    }
  };

  const interest = rule37a?.recipient_deadline_passed ?? false;
  const columns = 5 + (interest ? 1 : 0);
  const list = useList(rule37a?.suppliers ?? [], {
    supplier: (s) => `${s.vendor_name} ${s.vendor_gstin ?? ""}`,
  });
  return (
    <section className="bg-white border border-ps-border rounded-xl shadow-sm">
      <header className="px-5 py-3 border-b border-ps-border">
        <h3 className="text-sm font-semibold text-ps-ink">Rule 37A — credit resting on a supplier&apos;s GSTR-3B</h3>
        {rule37a && <p className="mt-0.5 text-xs text-ps-label">{rule37a.rule}</p>}
      </header>
      {error ? (
        <p className="px-5 py-4 text-sm text-ps-label"><strong className="text-ps-body">Rule 37A not checked.</strong> {error} The figures above are unaffected.</p>
      ) : rule37a ? (
        <div className="px-5 py-4 space-y-3 text-sm">
          <div className="grid gap-2 sm:grid-cols-2">
            <p className="text-ps-body">Supplier files GSTR-3B by <strong>{formatDate(rule37a.supplier_deadline)}</strong>{rule37a.supplier_deadline_passed && " — passed"}</p>
            <p className="text-ps-body">Client reverses by <strong>{formatDate(rule37a.recipient_deadline)}</strong>{rule37a.recipient_deadline_passed && " — passed"}</p>
          </div>
          {problem && <Callout tone="problem">{problem}</Callout>}
          {rule37a.suppliers.length > 0 && (
            <>
              <ListSearch list={list} label="Search the suppliers with credit at risk" of={clientId} className="px-0 pt-0" />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-sm">
                <thead className="text-left text-xs text-ps-label">
                  <tr className="bg-ps-bg">
                    <SortTh list={list} by="supplier" className="py-1.5 px-2 font-medium">Supplier</SortTh>
                    <th className="py-1.5 px-2 font-medium">Their GSTR-3B</th>
                    <th className="py-1.5 px-2 font-medium text-right">Credit at risk</th>
                    <th className="py-1.5 px-2 font-medium text-right">To reverse</th>
                    {interest && <th className="py-1.5 px-2 font-medium text-right">Interest if not reversed</th>}
                    <th className="py-1.5 px-2" />
                  </tr>
                </thead>
                <tbody>
                  {list.rows.map((s) => {
                    const key = s.vendor_gstin ?? s.vendor_id ?? s.vendor_name;
                    const shown = open === key;
                    const count = (filed: boolean | null) => s.months.filter((m) => m.gstr3b_filed === filed).length;
                    const said = [[count(false), "not filed"], [count(true), "filed"], [count(null), "not checked"]].filter(([n]) => n);
                    return (
                      <SupplierRows key={key} supplier={s} shown={shown} columns={columns} interest={interest} said={said.map(([n, t]) => `${n} ${t}`).join(", ")}
                        saving={saving} mayRecord={mayRecord && !!s.vendor_gstin} mayPost={mayPost}
                        onToggle={() => setOpen(shown ? null : key)} onRecord={(periods, filed) => record(s, periods, filed)} onPrepare={() => onPrepare(s)} />
                    );
                  })}

                  <NoMatchRow list={list} span={6} />
                </tbody>
                <tfoot>
                  <tr className="border-t border-ps-border font-medium">
                    <td className="py-1.5 px-2" colSpan={2}>{rule37a.totals.supplier_count} supplier(s), {rule37a.totals.bill_count} document(s)</td>
                    <td className="py-1.5 px-2 text-right tabular-nums">{formatPaise(rule37a.totals.at_risk_paise)}</td>
                    <td className="py-1.5 px-2 text-right tabular-nums">{formatPaise(rule37a.totals.to_reverse_paise)}</td>
                    {interest && <td className="py-1.5 px-2 text-right tabular-nums">{rule37a.totals.interest_if_unreversed_paise == null ? "—" : formatPaise(rule37a.totals.interest_if_unreversed_paise)}</td>}
                    <td />
                  </tr>
                </tfoot>
              </table>
            </div>
            </>
          )}
          {rule37a.gaps.map((g) => <p key={g} className="text-xs text-state-attention">{g}</p>)}
          {rule37a.caveats.map((c) => <p key={c} className="text-xs text-ps-label">{c}</p>)}
        </div>
      ) : null}
    </section>
  );
}

function SupplierRows({ supplier: s, shown, columns, interest, said, saving, mayRecord, mayPost, onToggle, onRecord, onPrepare }: {
  supplier: Rule37ASupplier; shown: boolean; columns: number; interest: boolean; said: string; saving: boolean; mayRecord: boolean; mayPost: boolean;
  onToggle: () => void; onRecord: (periods: string[], filed: boolean | null) => Promise<void>; onPrepare: () => void;
}) {
  return (
    <>
      <tr className="border-t border-ps-border align-top">
        <td className="py-1.5 px-2">
          <button type="button" aria-expanded={shown} onClick={onToggle} className="flex items-start gap-1 text-left text-ps-ink hover:text-link">
            {shown ? <ChevronDown size={14} className="mt-0.5 shrink-0" /> : <ChevronRight size={14} className="mt-0.5 shrink-0" />}
            <span>{s.vendor_name}<span className="block font-mono text-2xs text-ps-hint">{s.vendor_gstin ?? "No GSTIN recorded"}</span></span>
          </button>
        </td>
        <td className="py-1.5 px-2 text-xs text-ps-body">{said} <span className="block text-2xs text-ps-hint">{s.months.length} month(s), {s.bill_count} document(s)</span></td>
        <td className="py-1.5 px-2 text-right tabular-nums">{formatPaise(s.at_risk_paise)}</td>
        <td className="py-1.5 px-2 text-right tabular-nums">{formatPaise(s.to_reverse.total_paise)}
          {s.reversed_paise > 0 && <span className="block text-2xs text-ps-hint">{formatPaise(s.reversed_paise)} reversed already</span>}</td>
        {interest && <td className="py-1.5 px-2 text-right tabular-nums">{s.interest_if_unreversed_paise == null ? "—" : formatPaise(s.interest_if_unreversed_paise)}</td>}
        <td className="py-1.5 px-2 text-right">
          {mayPost && s.to_reverse.total_paise > 0 && <Button size="sm" variant="outline" onClick={onPrepare}>Prepare the reversal</Button>}
        </td>
      </tr>
      {shown && (
        <tr className="bg-ps-bg">
          <td colSpan={columns} className="px-3 py-3"><div>
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {s.months.map((m) => (
                <li key={m.return_period} className="rounded-lg border border-ps-border bg-white px-3 py-2 text-xs">
                  <div className="flex items-baseline justify-between gap-2"><span className="text-ps-ink">{gstPeriodLabel(m.return_period)}</span><span className="tabular-nums">{formatPaise(m.total_paise)}</span></div>
                  <Select aria-label={`GSTR-3B of ${s.vendor_name} for ${gstPeriodLabel(m.return_period)}`} value={answerOf(m.gstr3b_filed)} disabled={saving || !mayRecord}
                    onChange={(e) => { void onRecord([m.return_period], saidOf(e.target.value)); }}
                    size="sm" className="mt-1 text-ps-body pl-2 py-1">
                    {ANSWERS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </Select>
                  {m.checked_on && <p className="mt-1 text-2xs text-ps-hint">Checked on {formatDate(m.checked_on)}</p>}
                </li>
              ))}
            </ul>
            {mayRecord && s.months.length > 1 && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" disabled={saving} onClick={() => onRecord(s.months.map((m) => m.return_period), true)}>All filed</Button>
                <Button size="sm" variant="outline" disabled={saving} onClick={() => onRecord(s.months.map((m) => m.return_period), false)}>None filed</Button>
              </div>
            )}
          </div></td>
        </tr>
      )}
    </>
  );
}
