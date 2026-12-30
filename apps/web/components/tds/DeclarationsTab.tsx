"use client";
// The register of no-deduction declarations a client receives as a payer (POST-A-724), a tab of the client's TDS screen.
import { useState, useEffect, useCallback } from "react";
import { paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { failureSentence } from "@/lib/api/failureSentence";
import { Callout } from "@/components/ui/callout";
import { TableSkeleton } from "@/components/ui/skeleton";
import { YearPicker } from "@/components/ui/year-picker";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/use-toast";
import { EmptyState } from "@/components/ui/states";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";


/** One no-deduction declaration as the server serves it (POST-A-724): the row and what the register derives from it. */
interface DeclarationRow {
  id: string;
  vendor_id: string | null;
  declarant_name: string;
  declarant_pan: string;
  form: "15G" | "15H" | "121" | "TRANSPORTER";
  financial_year: string;
  received_on: string;
  manner: "paper" | "electronic";
  identification_number: string | null;
  income_nature: string | null;
  declared_amount_paise: number | null;
  /** Every income declared for in the year, this declaration's own included (row 12 of Form No. 121; POST-A-936). */
  aggregate_income_paise: number | null;
  estimated_total_income_paise: number | null;
  aged_sixty_or_more: boolean | null;
  exemption_regime: "old" | "new" | null;
  copy_delivered_on: string | null;
  tds_return_id: string | null;
  note: string | null;
  withdrawn_at: string | null;
  quarter: string;
  /** Null for a transporter's declaration, which has no copy to deliver. */
  copy_due_on: string | null;
  copy_overdue: boolean;
  limit_applies: boolean | null;
  limit_sentence: string;
  year_note?: string;
}

interface DeclarationsAnswer {
  financial_year: string;
  forms: DeclarationRow["form"][];
  declarations: DeclarationRow[];
  number_format_note: string;
  /** The next number of the client's own series (POST-A-903); null where none can be offered, and the note says why. */
  next_number?: string | null;
  reporting_note: string;
}

/** What each kind of declaration is called. A transporter's has no form number (s.194C(6); POST-A-940). */
function formName(form: string): string {
  if (form === "TRANSPORTER") return "Transporter's declaration";
  return form === "121" ? "Form No. 121" : `Form ${form}`;
}

const BLANK_DECLARATION = {
  declarant_name: "", declarant_pan: "", form: "" as DeclarationRow["form"] | "", received_on: "", manner: "paper" as "paper" | "electronic",
  identification_number: "", income_nature: "", declared_rupees: "", total_rupees: "", estimated_rupees: "",
  aged: "" as "" | "yes" | "no", regime: "" as "" | "old" | "new", copy_delivered_on: "",
};

/** The register of no-deduction declarations the client received as a payer (POST-A-724; POST-A-726 point (1)).
 *
 *  Nothing is decided here: which form a year takes, the PAN, the number's uniqueness, the quarter whose statement reports it,
 *  the copy's due date and the exemption-limit reading are the server's (domain/tds/no_deduction_declaration.py). The regime is
 *  asked with "Not recorded" as its own answer, because no source says which regime's limit the test uses. */
/** The TDS screen's own request helper, handed down so the refusal is read the one way the screen reads it. */
type TdsFetch = (path: string, opts?: RequestInit) => Promise<{ success?: boolean; data?: unknown; error?: string | null }>;

export default function DeclarationsTab({ clientId, apiFetch }: { clientId: string; apiFetch: TdsFetch }) {
  const [fy, setFy] = useState(currentFinancialYearLabel());
  const [answer, setAnswer] = useState<DeclarationsAnswer | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ ...BLANK_DECLARATION });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [withdrawing, setWithdrawing] = useState<string | null>(null);
  // The declaration being corrected, or null when the form records a new one (PUT /declarations/{id} against POST /declarations).
  const [editing, setEditing] = useState<DeclarationRow | null>(null);
  const dates = useDateProblems();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch(`/api/tds-workspace/declarations?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(fy)}`);
      if (!r.success) throw new Error(r.error ?? "Couldn't load the declarations.");
      const data = r.data as DeclarationsAnswer | null;
      if (!data || !Array.isArray(data.declarations) || !Array.isArray(data.forms)) {
        throw new Error("The declarations came back in a form this screen cannot read.");
      }
      setAnswer(data);
      setForm((f) => (f.form && data.forms.includes(f.form) ? f : { ...f, form: data.forms[0] ?? "" }));
      setLoadError(null);
    } catch (e) {
      setAnswer(null);
      setLoadError(failureSentence(e, "Couldn't load the declarations.", "read"));
    } finally {
      setLoading(false);
    }
  }, [clientId, fy, apiFetch]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    setSaveError(null);
    if (dates.first) { dates.refuseWith(setSaveError); return; }
    const declared = form.declared_rupees.trim() ? paiseFromRupeeInput(form.declared_rupees) : null;
    const total = form.total_rupees.trim() ? paiseFromRupeeInput(form.total_rupees) : null;
    const estimated = form.estimated_rupees.trim() ? paiseFromRupeeInput(form.estimated_rupees) : null;
    const boxes: TypedBox[] = [
      ["Income this declaration is for", form.declared_rupees, "amount"],
      ["All income declared for in the year", form.total_rupees, "amount"],
      ["Estimated total income", form.estimated_rupees, "amount"],
    ];
    const unreadable = unreadableBoxesSentence(boxes);
    if (unreadable) { setSaveError(unreadable); return; }
    if (!form.declarant_name.trim()) { setSaveError("Say who made the declaration."); return; }
    if (!form.received_on) { setSaveError("Enter the day the declaration was received."); return; }
    if (!form.form) { setSaveError("Choose which form the declaration is."); return; }
    setSaving(true);
    let failure: string | null = null;
    try {
      const said = {
          // What this form does not show is carried from the row being corrected, so a correction does not clear it.
          vendor_id: editing?.vendor_id ?? null, tds_return_id: editing?.tds_return_id ?? null, note: editing?.note ?? null,
          client_id: clientId, declarant_name: form.declarant_name.trim(), declarant_pan: form.declarant_pan.trim(),
          form: form.form, financial_year: fy, received_on: form.received_on, manner: form.manner,
          identification_number: form.form === "TRANSPORTER" ? null : form.identification_number.trim() || null, income_nature: form.income_nature.trim() || null,
          declared_amount_paise: declared, aggregate_income_paise: total, estimated_total_income_paise: estimated,
          aged_sixty_or_more: form.aged === "" ? null : form.aged === "yes",
          exemption_regime: form.regime === "" ? null : form.regime,
          copy_delivered_on: form.copy_delivered_on || null,
      };
      const res = editing
        ? await apiFetch(`/api/tds-workspace/declarations/${encodeURIComponent(editing.id)}`,
          { method: "PUT", body: JSON.stringify(said satisfies Body<"PUT /api/tds-workspace/declarations/{declaration_id}">) })
        : await apiFetch("/api/tds-workspace/declarations", { method: "POST", body: JSON.stringify(said satisfies Body<"POST /api/tds-workspace/declarations">) });
      if (!res?.success) failure = res?.error ?? (editing ? "Couldn't correct the declaration." : "Couldn't record the declaration.");
    } catch (e) {
      failure = failureSentence(e, editing ? "Couldn't correct the declaration." : "Couldn't record the declaration.", "write");
    } finally {
      setSaving(false);
    }
    if (failure) { setSaveError(failure); return; }
    closeForm();
    load();
  }

  function closeForm() {
    setShowNew(false);
    setEditing(null);
    setSaveError(null);
    setForm({ ...BLANK_DECLARATION, form: answer?.forms[0] ?? "" });
  }

  function startCorrecting(d: DeclarationRow) {
    setEditing(d);
    setSaveError(null);
    setForm({
      declarant_name: d.declarant_name, declarant_pan: d.declarant_pan, form: d.form, received_on: d.received_on, manner: d.manner,
      identification_number: d.identification_number ?? "", income_nature: d.income_nature ?? "",
      declared_rupees: d.declared_amount_paise === null ? "" : rupeeInputFromPaise(d.declared_amount_paise),
      total_rupees: d.aggregate_income_paise === null ? "" : rupeeInputFromPaise(d.aggregate_income_paise),
      estimated_rupees: d.estimated_total_income_paise === null ? "" : rupeeInputFromPaise(d.estimated_total_income_paise),
      aged: d.aged_sixty_or_more === null ? "" : d.aged_sixty_or_more ? "yes" : "no",
      regime: d.exemption_regime ?? "", copy_delivered_on: d.copy_delivered_on ?? "",
    });
    setShowNew(true);
  }

  async function withdraw(id: string) {
    if (withdrawing) return;
    setWithdrawing(id);
    let failure: string | null = null;
    try {
      const res = await apiFetch(`/api/tds-workspace/declarations/${encodeURIComponent(id)}/withdraw`, {
        method: "POST", body: JSON.stringify({ client_id: clientId } satisfies Body<"POST /api/tds-workspace/declarations/{declaration_id}/withdraw">),
      });
      if (!res?.success) failure = res?.error ?? "Couldn't withdraw the declaration.";
    } catch (e) {
      failure = failureSentence(e, "Couldn't withdraw the declaration.", "write");
    } finally {
      setWithdrawing(null);
    }
    if (failure) { toast({ title: failure, variant: "destructive" }); return; }
    load();
  }

  const rows = answer?.declarations ?? [];

  const list = useList(rows, {
    declarant: (d) => `${d.declarant_name} ${d.declarant_pan ?? ""}`,
    form: (d) => (d.form === "TRANSPORTER" ? "Transporter" : d.form),
    received: (d) => d.received_on,
    number: (d) => d.identification_number,
    due: (d) => d.copy_due_on,
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap justify-between items-end gap-3">
        <div>
          <h3 className="font-medium">No-deduction declarations received</h3>
          <p className="text-xs text-ps-label mt-0.5 max-w-3xl">
            A payee&apos;s declaration that the tax on their estimated income is nil: Form 15G, or 15H for a resident individual of
            sixty or more (s.197A, rule 29C), and from tax year 2026-27 Form No. 121 (s.393(6), rule 211). And a transporter&apos;s, that they
            own ten or fewer goods carriages (s.194C(6); s.393(4), Table Sl. No. 8, from 2026-27).
          </p>
        </div>
        <div className="flex items-end gap-2">
          <YearPicker value={fy} onChange={setFy} label="Tax year" id="ndd-year" size="sm" />
          <Button size="sm" onClick={() => { setEditing(null); setShowNew(true); setSaveError(null); }}>+ Record declaration</Button>
        </div>
      </div>

      {answer && <p className="text-xs text-ps-label max-w-3xl">{answer.reporting_note}</p>}

      {showNew && answer && (
        <div className="border border-ps-border rounded-lg p-4 space-y-3 bg-white" role="group" aria-label={editing ? "Correct a declaration" : "Record a declaration"}>
          {saveError && <Callout tone="problem">{saveError}</Callout>}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="text-xs font-medium text-ps-body">Declarant
              <Input aria-label="Declarant" className="mt-1 px-2 py-1.5" value={form.declarant_name}
                     onChange={(e) => setForm({ ...form, declarant_name: e.target.value })} />
            </label>
            <label className="text-xs font-medium text-ps-body">Declarant&apos;s PAN
              <Input aria-label="Declarant's PAN" className="mt-1 uppercase px-2 py-1.5" maxLength={10}
                     value={form.declarant_pan} onChange={(e) => setForm({ ...form, declarant_pan: e.target.value })} />
            </label>
            <label className="text-xs font-medium text-ps-body">Form
              <Select aria-label="Form" className="mt-1 pl-2 py-1.5" value={form.form}
                      onChange={(e) => setForm({ ...form, form: e.target.value as DeclarationRow["form"] })}>
                {answer.forms.map((f) => <option key={f} value={f}>{formName(f)}</option>)}
              </Select>
            </label>
            <div className="text-xs font-medium text-ps-body">
              <label htmlFor="ndd-received">Received on</label>
              <DateInput id="ndd-received" className="mt-1 px-2 py-1.5" value={form.received_on}
                         onChange={(v) => setForm({ ...form, received_on: v })} onStateChange={dates.watch("received", "Received on")} />
            </div>
            <label className="text-xs font-medium text-ps-body">How it came
              <Select aria-label="How it came" className="mt-1 pl-2 py-1.5" value={form.manner}
                      onChange={(e) => setForm({ ...form, manner: e.target.value as "paper" | "electronic" })}>
                <option value="paper">On paper</option>
                <option value="electronic">Electronically</option>
              </Select>
            </label>
            {form.form !== "TRANSPORTER" && <>
            <label className="text-xs font-medium text-ps-body">Identification number
              <Input aria-label="Identification number" className="mt-1 px-2 py-1.5" maxLength={40}
                     value={form.identification_number} onChange={(e) => setForm({ ...form, identification_number: e.target.value })} />
              {!editing && answer.next_number && !form.identification_number && (
                <Button size="sm" variant="outline" className="mt-1 max-w-full h-auto whitespace-normal break-all text-left font-normal"
                        onClick={() => setForm({ ...form, identification_number: answer.next_number ?? "" })}>
                  Use the next number, {answer.next_number}
                </Button>
              )}
            </label>
            <label className="text-xs font-medium text-ps-body">Kind of income
              <Input aria-label="Kind of income" className="mt-1 px-2 py-1.5" placeholder="e.g. interest on deposits"
                     value={form.income_nature} onChange={(e) => setForm({ ...form, income_nature: e.target.value })} />
            </label>
            <label className="text-xs font-medium text-ps-body">Income this declaration is for{form.form === "121" ? ", row 10" : ""} (₹)
              <Input aria-label="Income this declaration is for" inputMode="decimal" className="mt-1 px-2 py-1.5"
                     value={form.declared_rupees} onChange={(e) => setForm({ ...form, declared_rupees: e.target.value })} />
            </label>
            <label className="text-xs font-medium text-ps-body">All income declared for in the year{form.form === "121" ? ", row 12" : ""} (₹)
              <Input aria-label="All income declared for in the year" inputMode="decimal" className="mt-1 px-2 py-1.5"
                     value={form.total_rupees} onChange={(e) => setForm({ ...form, total_rupees: e.target.value })} />
              <span className="mt-1 block text-2xs font-normal text-ps-label">This declaration and every other one given in the year, to any payer. The limit is tested on this.</span>
            </label>
            <label className="text-xs font-medium text-ps-body">Estimated total income (₹)
              <Input aria-label="Estimated total income" inputMode="decimal" className="mt-1 px-2 py-1.5"
                     value={form.estimated_rupees} onChange={(e) => setForm({ ...form, estimated_rupees: e.target.value })} />
            </label>
            <label className="text-xs font-medium text-ps-body">Sixty or older in the year?
              <Select aria-label="Sixty or older in the year" className="mt-1 pl-2 py-1.5" value={form.aged}
                      onChange={(e) => setForm({ ...form, aged: e.target.value as "" | "yes" | "no" })}>
                <option value="">Not recorded</option>
                <option value="yes">Yes</option>
                <option value="no">No</option>
              </Select>
            </label>
            <label className="text-xs font-medium text-ps-body">Regime the declarant follows
              <Select aria-label="Regime the declarant follows" className="mt-1 pl-2 py-1.5" value={form.regime}
                      onChange={(e) => setForm({ ...form, regime: e.target.value as "" | "old" | "new" })}>
                <option value="">Not recorded</option>
                <option value="old">Old regime</option>
                <option value="new">New regime</option>
              </Select>
            </label>
            <div className="text-xs font-medium text-ps-body">
              <label htmlFor="ndd-copy">Copy delivered to the Commissioner on</label>
              <DateInput id="ndd-copy" className="mt-1 px-2 py-1.5" value={form.copy_delivered_on}
                         onChange={(v) => setForm({ ...form, copy_delivered_on: v })} onStateChange={dates.watch("copy", "Copy delivered on")} />
            </div>
            </>}
          </div>
          {form.form === "TRANSPORTER" ? (
            <p className="text-2xs text-ps-label">
              The supplier says in it that they own ten or fewer goods carriages, and gives their PAN. It has no form number and no copy goes to the
              Department. Record one for each year.
            </p>
          ) : <>
          <p className="text-2xs text-ps-label">{answer.number_format_note}</p>
          <p className="text-2xs text-ps-label">
            Which regime&apos;s exemption limit the test uses is settled by no source, so it is asked here and nothing is assumed.
          </p>
          </>}
          <div className="flex gap-2 justify-end">
            <Button size="sm" variant="outline" onClick={closeForm} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={saveNew} disabled={saving}>{saving ? "Saving…" : editing ? "Save correction" : "Save declaration"}</Button>
          </div>
        </div>
      )}

      {loading ? <TableSkeleton /> : loadError ? (
        <Callout tone="problem">{loadError}</Callout>
      ) : rows.length === 0 ? (
        <EmptyState title={`No declarations recorded for tax year ${fy}`}
                    description="Record each Form 15G, 15H or 121 and each transporter's declaration the client receives, so the payments go on the quarter's statement with their reason." />
      ) : (
        <>
          <ListSearch list={list} label="Search the declarations" of={clientId} />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-ps-label bg-ps-bg">
                  <SortTh list={list} by="declarant" className="py-2 px-3">Declarant</SortTh>
                  <SortTh list={list} by="form" className="py-2 px-3">Form</SortTh>
                  <SortTh list={list} by="received" className="py-2 px-3">Received</SortTh>
                  <SortTh list={list} by="number" className="py-2 px-3">Number</SortTh>
                  <SortTh list={list} by="due" className="py-2 px-3">Copy due</SortTh>
                  <th className="py-2 px-3">Exemption limit</th>
                  <th className="py-2 px-3" />
                </tr>
              </thead>
              <tbody>
                {list.rows.map((d) => (
                  <tr key={d.id} className={`border-b align-top ${d.withdrawn_at ? "bg-ps-bg" : ""}`}>
                    <td className="py-2 px-3">
                      <div className="font-medium">{d.declarant_name}</div>
                      <div className="text-2xs text-ps-label">{d.declarant_pan}{d.withdrawn_at ? " · withdrawn" : ""}</div>
                    </td>
                    <td className="py-2 px-3">{d.form === "TRANSPORTER" ? "Transporter" : d.form}</td>
                    <td className="py-2 px-3">
                      <div>{formatDate(d.received_on)}</div>
                      <div className="text-2xs text-ps-label">{d.quarter} statement</div>
                      {d.year_note && <div className="text-2xs text-ps-label mt-1">{d.year_note}</div>}
                    </td>
                    <td className="py-2 px-3">{d.identification_number ?? <span className="text-ps-label">{d.form === "TRANSPORTER" ? "None" : "Not recorded"}</span>}</td>
                    <td className="py-2 px-3">
                      {d.copy_due_on === null
                        ? <span className="text-ps-label">None</span>
                        : d.copy_delivered_on
                        ? <span>Delivered {formatDate(d.copy_delivered_on)}</span>
                        : <span className={d.copy_overdue ? "text-state-problem" : ""}>{formatDate(d.copy_due_on)}{d.copy_overdue ? " (passed)" : ""}</span>}
                    </td>
                    <td className="py-2 px-3 text-xs max-w-md">{d.limit_sentence}</td>
                    <td className="py-2 px-3">
                      {!d.withdrawn_at && (
                        <div className="flex flex-wrap gap-1">
                          <Button size="sm" variant="outline" onClick={() => startCorrecting(d)} disabled={saving || withdrawing !== null}>Correct</Button>
                          <Button size="sm" variant="outline" onClick={() => withdraw(d.id)} disabled={withdrawing !== null}>
                            {withdrawing === d.id ? "Withdrawing…" : "Withdraw"}
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={7} />
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
