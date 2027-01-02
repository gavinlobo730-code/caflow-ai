"use client";

/**
 * Form 3CD — the statement of particulars annexed to a §44AB tax audit
 * report.
 *
 * NOTHING IS COMPUTED HERE. Every derived clause comes from
 * GET /api/income-tax/form-3cd, which reuses domain/income_tax/form_3cd.py
 * and the modules it calls into — §32 block depreciation, §43B(h)/MSMED §16,
 * brought-forward losses, TDS compliance, the GST-registration split. This
 * screen renders the register and lets a CA record the clauses this product
 * does not derive (see the module's own docstring for exactly which those
 * are and why).
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
 */

import { useState, useEffect, useCallback } from "react";
import { CheckCircle2, Circle, Save } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { Input, Select, Textarea } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { formatDate } from "@/lib/dates/format";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { api, type Form3cdClause, type Form3cdRegister } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { renderClauseValue as renderValue } from "@/lib/income-tax/form3cdRender";
import { PageHeader } from "@/components/ui/page-header";
import { Clause40Panel } from "@/components/tax/Clause40Panel";

const FY_OPTIONS = financialYearChoicesAround(null);

function ClauseRow({ clause, manualValue, onManualChange, showForm26 }: {
  clause: Form3cdClause;
  /** The year is reported on Form No. 26, so each clause names the item there its answer goes to. */
  showForm26: boolean;
  manualValue: string;
  onManualChange: (code: string, value: string) => void;
}) {
  const hasDerivedValue = clause.derived && clause.value !== null && clause.value !== undefined;
  // A clause the books answer only in part (clause 35) shows its figures AND keeps the CA's own answer box under them, so a saved
  // answer is neither hidden behind the figures nor dropped by the next save, which writes the checklist whole.
  const takesAnswerBeside = hasDerivedValue && clause.ca_completes === true;
  const answerBox = (
    <Textarea aria-label={`The CA's own answer for clause ${clause.code}`}
      size="sm" className="min-w-[16rem] px-2 py-2"
      rows={2}
      placeholder={takesAnswerBeside
        ? "Record what the books cannot answer: which items are principal, the percentage of yield…"
        : "Record the CA's own answer for this clause…"}
      value={manualValue}
      onChange={(e) => onManualChange(clause.code, e.target.value)}
    />
  );
  return (
    <tr className="border-b border-ps-border align-top">
      <td className="py-2 pr-3 text-sm font-mono text-ps-label whitespace-nowrap">{clause.code}</td>
      {showForm26 && (
        <td className="py-2 pr-3 text-sm text-ps-label">
          {arrayOrEmpty<string>(clause.form_26_items).join(", ") || "Not asked"}
        </td>
      )}
      <td className="py-2 pr-3 text-sm text-ps-ink max-w-[26rem]">{clause.heading}</td>
      <td className="py-2 pr-3 text-sm">
        {hasDerivedValue ? (
          <span className="inline-flex items-center gap-1 text-state-ready">
            <CheckCircle2 size={14} /> Derived
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-ps-hint">
            <Circle size={14} /> Manual
          </span>
        )}
      </td>
      <td className="py-2 pr-3 text-sm">
        {hasDerivedValue ? (
          <div className="space-y-2">
            <pre className="whitespace-pre-wrap break-words text-xs bg-ps-muted rounded p-2 max-w-md">
              {renderValue(clause.value)}
            </pre>
            {takesAnswerBeside && answerBox}
          </div>
        ) : answerBox}
      </td>
      <td className="py-2 text-xs text-ps-hint max-w-sm">{clause.note}</td>
    </tr>
  );
}

/** The day after which clause 22's interest waits for the RBI Bank Rate, or null where nothing turns on it (POST-A-998). */
function bankRateAskedSince(clauses: Form3cdClause[]): string | null {
  type Interest = { bank_rate_asked_since?: string | null };
  const value = clauses.find((c) => c.code === "22")?.value as (Interest & { interest_working?: Interest }) | null | undefined;
  return value?.interest_working?.bank_rate_asked_since ?? value?.bank_rate_asked_since ?? null;
}

/** The Form 3CD register for one client. The firm page passes no client and keeps its picker; a client's Tax passes the client, and the picker and
 *  the page's own heading are not drawn (the owner's rule of 11-12-2026, IST: a tool opens where the client is). */
export default function Form3cdRegister({ clientId: fixedClientId }: { clientId?: string }) {
  const [clients, setClients] = useState<Client[]>([]);
  const [pickedClientId, setClientId] = useState("");
  const clientId = fixedClientId ?? pickedClientId;
  const [fy, setFy] = useState(FY_OPTIONS[0]);
  const [nature, setNature] = useState<"business" | "profession" | "">("");
  const [bankRateBps, setBankRateBps] = useState("");
  const [bankRateSinceBps, setBankRateSinceBps] = useState("");
  const [register, setRegister] = useState<Form3cdRegister | null>(null);
  const [manualDrafts, setManualDrafts] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getClients().then(c => {
      setClients(c);
      // sweep-income-tax-hub-04: preselect from ?client_id= when arriving
      // from a client's own workspace. This page already starts on "Select
      // a client…" otherwise, and that stays unchanged.
      const presetId = new URLSearchParams(window.location.search).get("client_id");
      if (presetId && c.some(x => x.id === presetId)) setClientId(presetId);
    }).catch(() => setClients([]));
  }, []);

  // The optional answers the register is built with; the working paper is asked for with the same ones, so the file is the screen.
  const registerOptions = useCallback(() => {
    const rate = bankRateBps.trim() ? Number(bankRateBps) : undefined;
    const since = bankRateSinceBps.trim() ? Number(bankRateSinceBps) : undefined;
    return {
      nature: nature || undefined,
      bankRateBps: Number.isFinite(rate) ? rate : undefined,
      bankRateSinceBps: Number.isFinite(since) ? since : undefined,
    };
  }, [nature, bankRateBps, bankRateSinceBps]);

  const load = useCallback(async () => {
    if (!clientId) { setRegister(null); return; }
    setLoading(true); setError(null);
    try {
      const j = await api.incomeTax.form3cd(clientId, fy, registerOptions());
      if (!j.success || !j.data) throw new Error(j.error ?? "Could not build the Form 3CD register.");
      setRegister(j.data);
      // Prefill the draft boxes from whatever the CA has already recorded, so
      // reopening this register does not present a blank box over a saved
      // answer. Only string values round-trip into a textarea this way.
      const prefill: Record<string, string> = {};
      for (const c of j.data.clauses) {
        if (!c.derived && typeof c.value === "string") prefill[c.code] = c.value;
        else if (c.ca_completes && typeof c.ca_answer === "string") prefill[c.code] = c.ca_answer;
      }
      setManualDrafts(prefill);
    } catch (e) {
      setRegister(null);
      setError(e instanceof Error ? e.message : "Could not build the Form 3CD register.");
    } finally {
      setLoading(false);
    }
  }, [clientId, fy, registerOptions]);

  useEffect(() => { load(); }, [load]);

  async function saveManual() {
    if (!clientId || Object.keys(manualDrafts).length === 0) return;
    setSaving(true); setError(null);
    try {
      // No status is sent: saving a clause must never change where the checklist stands. A new checklist starts as a
      // draft on the server, and a finalised one is reopened only by someone who may approve, on purpose.
      const j = await api.incomeTax.saveForm3cdManualClauses(clientId, fy, {
        clauses: manualDrafts,
      });
      if (!j.success) throw new Error(j.error ?? "Could not save.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save.");
    } finally {
      setSaving(false);
    }
  }

  const clauses = arrayOrEmpty<Form3cdClause>(register?.clauses);
  const askedSince = bankRateAskedSince(clauses);
  const form26 = register?.form_26 ?? null;

  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {!fixedClientId && (
      <PageHeader
        back={{ href: "/income-tax/tax-audit", label: "Tax Audit" }}
        title="Form 3CD"
        subtitle="The 44-clause statement of particulars annexed to the §44AB audit report. Derived clauses are computed from the books, and where the books answer one only in part the CA&apos;s own answer is kept beside the figures; every other clause is the CA&apos;s own to record."
      />
      )}

      <div className="flex flex-wrap gap-3 items-end">
        {!fixedClientId && (
        <div>
          <label className="text-xs text-ps-label">Client</label>
          <div className="mt-1 min-w-[220px]">
            <ClientLookup clients={clients} value={clientId} onChange={setClientId}
                          ariaLabel="Client" placeholder="Select client…" />
          </div>
        </div>
        )}
        <div>
          <label className="text-xs text-ps-label">Financial year</label>
          <div className="mt-1">
            <YearPicker value={fy} onChange={setFy} className="w-auto" />
          </div>
        </div>
        <div>
          <label className="text-xs text-ps-label">Activity (for clause 8)</label>
          <Select aria-label="Activity (for clause 8)"
            className="mt-1 pl-2 py-1.5 w-auto"
            value={nature}
            onChange={(e) => setNature(e.target.value as "business" | "profession" | "")}
          >
            <option value="">Not stated</option>
            <option value="business">Business</option>
            <option value="profession">Profession</option>
          </Select>
        </div>
        <div>
          <label className="text-xs text-ps-label">RBI Bank Rate, bps (for clause 22)</label>
          <Input aria-label="RBI Bank Rate, bps (for clause 22)"
            className="mt-1 w-40 px-2 py-1.5"
            placeholder="e.g. 675"
            value={bankRateBps}
            onChange={(e) => setBankRateBps(e.target.value)}
          />
        </div>
        {askedSince && (
          <div>
            <label htmlFor="bank-rate-since-bps" className="text-xs text-ps-label">RBI Bank Rate since {formatDate(askedSince)}, bps (for clause 22)</label>
            <Input id="bank-rate-since-bps"
              className="mt-1 w-40 px-2 py-1.5"
              value={bankRateSinceBps}
              onChange={(e) => setBankRateSinceBps(e.target.value)}
            />
          </div>
        )}
        {Object.keys(manualDrafts).length > 0 && (
          <Button size="sm" onClick={saveManual} disabled={saving}>
            <Save size={14} className="mr-1" /> {saving ? "Saving…" : "Save recorded clauses"}
          </Button>
        )}
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {clientId && <Clause40Panel clientId={clientId} onChanged={() => void load()} />}

      <Card>
        <CardContent className="p-4">
          {loading ? (
            <TableSkeleton rows={8} cols={5} bare />
          ) : !clientId ? (
            <p className="text-sm text-ps-hint py-6 text-center">Select a client to build the register.</p>
          ) : (
            <>
              {register && (
                <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
                  <p className="text-sm text-ps-label">
                    {register.derived_count} of {clauses.length} clauses derived from the books;
                    {" "}{register.manual_count} are the CA&apos;s own to record.
                  </p>
                  <div className="flex flex-col items-end gap-1">
                    <ReportExportButtons
                      clientId={clientId}
                      formats={["pdf", "xlsx"]}
                      noun="working paper"
                      download={(format) => api.incomeTax.form3cdWorkingPaper(clientId, fy, format, registerOptions())}
                    />
                    <span className="text-3xs text-ps-hint max-w-xs text-right">
                      A working paper for your review, not the portal&apos;s Form 3CD; nothing is filed. It shows what is saved on the register.
                    </span>
                  </div>
                </div>
              )}
              {form26 && (
                <Callout tone="note" className="mb-3">
                  <p>{form26.sentence}</p>
                  <details className="mt-2">
                    <summary className="cursor-pointer">What {form26.form} asks that no clause here does</summary>
                    <ul className="mt-1 list-disc pl-5 space-y-0.5">
                      {arrayOrEmpty<{ item: string; asks: string }>(form26.asked_only_here).map((a) => (
                        <li key={a.item}>Item {a.item}: {a.asks}</li>
                      ))}
                    </ul>
                  </details>
                </Callout>
              )}
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead>
                    <tr className="text-left text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                      <th className="py-2 pr-3">Clause</th>
                      {form26 && <th className="py-2 pr-3">{form26.form} item</th>}
                      <th className="py-2 pr-3">Particulars</th>
                      <th className="py-2 pr-3">Source</th>
                      <th className="py-2 pr-3">Value / CA&apos;s answer</th>
                      <th className="py-2">Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {clauses.map((c) => (
                      <ClauseRow
                        key={c.code}
                        clause={c}
                        showForm26={form26 !== null}
                        manualValue={manualDrafts[c.code] ?? ""}
                        onManualChange={(code, value) =>
                          setManualDrafts((prev) => ({ ...prev, [code]: value }))}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
