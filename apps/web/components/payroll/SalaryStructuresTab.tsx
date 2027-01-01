"use client";

/**
 * The salary structures of a client's employees (POST-A-133), on the Inputs tab of Payroll.
 */
import { formatPaise } from "@/lib/money/format";
import { AMOUNT_MAY_LOOK_LIKE, bpsFromPercentInput, paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { useCallback, useEffect, useState } from "react";
import { FileText, Plus } from "lucide-react";
import ApplyStructureModal from "@/components/payroll/ApplyStructureModal";
import { CardGridSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { failureSentence } from "@/lib/api/failureSentence";
import type { Employee, SalaryStructure } from "@/components/payroll/payrollShared";
import { PayrollTextField, apiFetch, refusalText } from "@/components/payroll/payrollShared";
import type { Body } from "@/lib/api/contract";

// ─── Salary Structures Tab ────────────────────────────────────────────────────

/** Nothing is filled in: what a template pays is the employer's, and each box is said, 0 where there is none (POST-A-998). */
const NEW_STRUCTURE = { name: "", basic: "", hra: "", da: "", lta: "", medical: "" };

export function SalaryStructuresTab({ clientId }: { clientId: string }) {
  const [structures, setStructures] = useState<SalaryStructure[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState(NEW_STRUCTURE);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // M17: distinguish a failed fetch from a client with no salary structures.
  const [loadFailed, setLoadFailed] = useState(false);
  // PAY-11. salary_structures has existed since migration 054 and nothing ever
  // read it — the template was a card a CA could look at while still keying
  // every employee's basic, HRA and DA in one at a time.
  const [applying, setApplying] = useState<SalaryStructure | null>(null);
  const [roster, setRoster] = useState<Employee[]>([]);
  const [applied, setApplied] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await apiFetch<SalaryStructure[]>(`/api/payroll/salary-structures?client_id=${clientId}`);
      if (!res || (res as { success?: boolean }).success === false) { setLoadFailed(true); return; }
      setStructures(res.data || []);
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // The roster is loaded once beside the structures rather than per modal
  // open: it is one query either way and the modal is opened repeatedly while
  // a CA works down a list of grades.
  useEffect(() => {
    (async () => {
      try {
        const res = await apiFetch<Employee[]>(`/api/payroll/employees?client_id=${clientId}`);
        setRoster(res?.data ?? []);
      } catch { setRoster([]); }
    })();
  }, [clientId]);

  async function addStructure() {
    // A structure's percentages are applied to every employee it is put on, so
    // one that parsed wrong is wrong for a whole client's roster, every month.
    const boxes = [["Basic %", form.basic], ["HRA %", form.hra], ["Dearness allowance %", form.da], ["Leave travel %", form.lta], ["Medical allowance", form.medical]] as const;
    const blank = boxes.filter(([, text]) => text.trim() === "").map(([label]) => label);
    if (blank.length > 0) { setSaveError(`Enter ${blank.join(", ")}: 0 where the template pays none.`); return; }
    const [basicBps, hraBps, daBps, ltaBps] = [form.basic, form.hra, form.da, form.lta].map(bpsFromPercentInput);
    if (basicBps === null || hraBps === null || daBps === null || ltaBps === null) {
      setSaveError("The shares of pay must be plain percentages, e.g. 50 or 40.5 — without commas.");
      return;
    }
    const medical = paiseFromRupeeInput(form.medical);
    if (medical === null) { setSaveError(`Medical allowance: ${AMOUNT_MAY_LOOK_LIKE}`); return; }
    setSaving(true);
    setSaveError(null);
    try {
      const res = await apiFetch("/api/payroll/salary-structures", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, name: form.name, basic_percent: basicBps / 100, hra_percent: hraBps / 100,
                               da_percent: daBps / 100, lta_percent: ltaBps / 100, medical_paise: medical } satisfies Body<"POST /api/payroll/salary-structures">),
      }) as { success?: boolean; error?: string | null } | null;
      // task #229: previously discarded — a rejected structure looked identical
      // to a saved one, and the modal closed as if it had worked.
      if (!res || res.success === false) {
        setSaveError(refusalText(res) ?? "Could not save the salary structure — the request failed.");
        return;
      }
      await load();
      setShowAdd(false);
      setForm(NEW_STRUCTURE);
    } catch (e) {
      setSaveError(failureSentence(e, "Could not save the salary structure — the request failed.", "write"));
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <div className="p-4 sm:p-6"><CardGridSkeleton count={4} /></div>;

  if (loadFailed) return (
    <div className="p-4 sm:p-6">
      <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
        <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load salary structures — the request failed or timed out.</p>
        <button onClick={() => load()} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
      </div>
    </div>
  );

  return (
    <div className="p-5 space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm font-semibold text-ps-ink">Reusable Salary Templates</p>
        <button onClick={() => setShowAdd(!showAdd)} className="flex items-center gap-1.5 px-3 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover">
          <Plus size={13} /> Add Structure
        </button>
      </div>
      {showAdd && (
        <div className="bg-ps-bg rounded-xl border border-ps-border p-4 space-y-3">
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <PayrollTextField label="Structure Name *" value={form.name} onChange={v => setForm(f => ({...f, name: v}))} placeholder="e.g. Standard Grade A" />
            <PayrollTextField label="Basic, % of gross" value={form.basic} onChange={v => setForm(f => ({...f, basic: v}))} />
            <PayrollTextField label="HRA, % of gross" value={form.hra} onChange={v => setForm(f => ({...f, hra: v}))} />
            <PayrollTextField label="Dearness allowance, % of gross (0 if none)" value={form.da} onChange={v => setForm(f => ({...f, da: v}))} />
            <PayrollTextField label="Leave travel, % of gross (0 if none)" value={form.lta} onChange={v => setForm(f => ({...f, lta: v}))} />
            <PayrollTextField label="Medical allowance, ₹ a month (0 if none)" value={form.medical} onChange={v => setForm(f => ({...f, medical: v}))} />
          </div>
          <p className="text-2xs text-ps-label">What is left of the gross is paid as special allowance. Provident fund, ESI and professional tax are set on each employee.</p>
          {saveError && <Callout tone="problem">{saveError}</Callout>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={addStructure} disabled={saving} className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">{saving ? "Saving…" : "Save"}</Button>
            <button onClick={() => setShowAdd(false)} className="px-4 py-1.5 text-xs text-ps-label border border-ps-border rounded-lg">Cancel</button>
          </div>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        {structures.length === 0 && (
          <div className="col-span-2 bg-white rounded-xl border border-ps-border shadow-sm">
            <EmptyState
              icon={<FileText size={28} />}
              className="py-10"
              title="No salary structures yet"
              description="A structure is a reusable split of pay into basic, HRA and the other allowances. Create one, then apply it to employees instead of keying each of them in by hand."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["payroll", "write"]} icon={<Plus size={14} />} label="Add Structure"
                    onClick={() => setShowAdd(true)} />
                </EmptyStateActions>
              }
            />
          </div>
        )}
        {structures.map(s => (
          <div key={s.id} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <p className="font-semibold text-sm text-ps-ink">{s.name}</p>
            <div className="mt-2 space-y-1 text-2xs text-ps-label">
              <p>Basic {s.basic_percent}% · HRA {s.hra_percent}% · Dearness {s.da_percent}% · Leave travel {s.lta_percent}%</p>
              <p>Medical {formatPaise(s.medical_paise)} a month · the rest is special allowance</p>
            </div>
            <button onClick={() => { setApplying(s); setApplied(null); }}
              className="mt-3 px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
              Apply to employees
            </button>
          </div>
        ))}
      </div>

      {applied && (
        <p className="text-xs px-3 py-2 rounded-lg bg-state-ready-surface text-state-ready">{applied}</p>
      )}

      {applying && (
        <ApplyStructureModal
          structureId={applying.id}
          structureName={applying.name}
          clientId={clientId}
          employees={roster}
          onClose={() => setApplying(null)}
          onApplied={(text) => { setApplied(text); setApplying(null); }}
        />
      )}
    </div>
  );
}
