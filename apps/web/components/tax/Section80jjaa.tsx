"use client";

/**
 * The deduction for additional employee cost: section 80JJAA of the Income-tax Act 1961, and section 146 of the Income-tax
 * Act 2025 from tax year 2026-27 (POST-A-610).
 *
 * NOTHING IS COMPUTED HERE. Every figure, reading and gap comes from GET /api/income-tax/section-80jjaa, which works the
 * year from payroll and from the answers this screen sends (domain/income_tax/section_80jjaa.py). What the screen does is
 * ask what payroll cannot know: the business's own facts, the employees for whom the Government pays the entire EPS
 * contribution, how the bank payments were made, whether payroll's two headcounts are right, and the earlier years' cost from
 * their own accountant's reports. Nothing it is told is stored; recording the claim is the CA's click.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
 */

import { useCallback, useEffect, useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout, GapList } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
import { PageHeader } from "@/components/ui/page-header";
import { request } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { Body } from "@/lib/api/contract";

const FY_OPTIONS = financialYearChoicesAround(null);

interface ApiEnvelope<T = unknown> { success: boolean; data?: T; error?: string | null }

interface Line {
  key: string; name: string; emoluments_paise: number; counted: boolean; reason: string;
  open_point: string | null; carried_from_previous_year: boolean; days_employed: number | null; months: number;
}
interface Share {
  employment_year: string; share_paise: number | null; share_low_paise: number | null; share_high_paise: number | null;
  source: string; rests_on_reading: boolean;
}
interface Working {
  financial_year: string; provision: string; report_form: string; payroll_kept_here: boolean; minimum_days: number;
  year: {
    cost_paise: number | null; low_paise: number | null; high_paise: number | null;
    employees_on_preceding_year_end: number | null; employees_on_year_end: number | null;
    lines: Line[]; readings: string[]; gaps: string[]; notes: string[];
  };
  source: { payroll_headcount: { preceding_year_end: number; year_end: number };
            runs: { runs: number; paid_through_a_bank_account: number };
            not_yet_paid: { employee: string; months: string[] }[]; without_joining_date: string[] };
  deduction: {
    allowed: boolean | null; deduction_paise: number | null; low_paise: number | null; high_paise: number | null;
    shares: Share[]; bars: string[]; gaps: string[]; readings: string[];
  };
  earlier_years: string[];
}

type Tri = "" | "true" | "false";
const BUSINESS: { key: string; label: string }[] = [
  { key: "audit_section_applies", label: "The tax audit section applies to the assessee for the year (section 44AB; section 63 of the 2025 Act)" },
  { key: "gross_total_income_includes_business_profits", label: "The gross total income includes profits and gains derived from business" },
  { key: "formed_by_splitting_or_reconstruction", label: "The business was formed by splitting up, or the reconstruction, of an existing business" },
  { key: "acquired_by_transfer_or_reorganisation", label: "The business was acquired by transfer from another person or in a business reorganisation" },
  { key: "report_furnished_by_specified_date", label: "The accountant's report is furnished before the specified date" },
];

function amount(low: number | null, high: number | null, exact: number | null): string {
  if (exact !== null) return formatPaise(exact);
  if (low !== null && high !== null) return `${formatPaise(low)} to ${formatPaise(high)}`;
  return "—";
}

function query(params: Record<string, string>): string {
  return Object.entries(params).filter(([, v]) => v !== "").map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
}

/** The firm page passes nothing and picks a client; a client's Tax passes the client and the picker is not drawn. */
export default function Section80jjaa({ clientId: fixedClientId }: { clientId?: string }) {
  const [clients, setClients] = useState<Client[]>([]);
  const [pickedClientId, setClientId] = useState("");
  const clientId = fixedClientId ?? pickedClientId;
  const mayCompute = usePermissions().can("income_tax", "compute");
  const [fy, setFy] = useState(FY_OPTIONS[0]);
  const [business, setBusiness] = useState<Record<string, Tri>>({});
  const [apparel, setApparel] = useState(false);
  const [firstYear, setFirstYear] = useState(false);
  const [headcountConfirmed, setHeadcountConfirmed] = useState(false);
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [eps, setEps] = useState<Set<string>>(new Set());
  const [epsConfirmed, setEpsConfirmed] = useState(false);
  const [otherwise, setOtherwise] = useState<Set<string>>(new Set());
  const [paymentsConfirmed, setPaymentsConfirmed] = useState(false);
  const [stated, setStated] = useState<Record<string, string>>({});
  const [working, setWorking] = useState<Working | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [recorded, setRecorded] = useState<string | null>(null);

  useEffect(() => {
    if (fixedClientId) return;
    getClients().then((c) => {
      setClients(c);
      const presetId = new URLSearchParams(window.location.search).get("client_id");
      if (presetId && c.some((x) => x.id === presetId)) setClientId(presetId);
    }).catch(() => {
      setClients([]);
      setError("The client list could not be read just now.");
    });
  }, [fixedClientId]);

  // A new client or year starts with no answers: an answer about one year's employees is not an answer about another's.
  useEffect(() => {
    setEps(new Set()); setEpsConfirmed(false); setOtherwise(new Set()); setPaymentsConfirmed(false);
    setHeadcountConfirmed(false); setBefore(""); setAfter(""); setStated({}); setRecorded(null);
  }, [clientId, fy]);

  const badStated = Object.entries(stated).filter(([, v]) => v.trim() !== "" && paiseFromRupeeInput(v) === null).map(([y]) => y);

  const load = useCallback(async () => {
    if (!clientId) { setWorking(null); return; }
    if (badStated.length) return;
    setLoading(true); setError(null);
    const costs = Object.entries(stated).filter(([, v]) => v.trim() !== "")
      .map(([y, v]) => `${y}=${paiseFromRupeeInput(v)}`).join(",");
    const params: Record<string, string> = {
      client_id: clientId, financial_year: fy, apparel_footwear_leather: String(apparel),
      first_year_of_new_business: String(firstYear), headcount_confirmed: String(headcountConfirmed),
      employees_on_preceding_year_end: before.trim(), employees_on_year_end: after.trim(),
      eps_confirmed: String(epsConfirmed), government_pays_entire_eps: [...eps].join(","),
      payments_confirmed: String(paymentsConfirmed), paid_otherwise: [...otherwise].join(","), stated_costs: costs,
      ...Object.fromEntries(Object.entries(business).filter(([, v]) => v !== "")),
    };
    try {
      const j = await request<ApiEnvelope<Working>>(`/api/income-tax/section-80jjaa?${query(params)}`);
      const data = j.success ? objectOrNull<Working>(j.data) : null;
      if (!data) throw new Error(j.error ?? "The working could not be read.");
      setWorking({
        ...data,
        year: { ...data.year, lines: arrayOrEmpty<Line>(data.year?.lines), readings: arrayOrEmpty<string>(data.year?.readings),
                gaps: arrayOrEmpty<string>(data.year?.gaps), notes: arrayOrEmpty<string>(data.year?.notes) },
        deduction: { ...data.deduction, shares: arrayOrEmpty<Share>(data.deduction?.shares),
                     bars: arrayOrEmpty<string>(data.deduction?.bars), gaps: arrayOrEmpty<string>(data.deduction?.gaps),
                     readings: arrayOrEmpty<string>(data.deduction?.readings) },
        earlier_years: arrayOrEmpty<string>(data.earlier_years),
        source: { ...data.source, not_yet_paid: arrayOrEmpty(data.source?.not_yet_paid),
                  without_joining_date: arrayOrEmpty<string>(data.source?.without_joining_date) },
      });
    } catch (e) {
      setWorking(null);
      setError(e instanceof Error ? e.message : "The working could not be read.");
    } finally {
      setLoading(false);
    }
    // badStated is derived from `stated`, which is in the list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, fy, business, apparel, firstYear, headcountConfirmed, before, after, eps, epsConfirmed, otherwise,
      paymentsConfirmed, stated]);

  useEffect(() => { load(); }, [load]);

  function toggle(set: Set<string>, key: string, apply: (next: Set<string>) => void) {
    const next = new Set(set);
    if (next.has(key)) next.delete(key); else next.add(key);
    apply(next);
  }

  async function record() {
    const d = working?.deduction;
    if (!clientId || !working || !d || d.deduction_paise === null) return;
    setRecording(true); setError(null);
    try {
      const j = await request<ApiEnvelope>("/api/itr/deductions", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId, financial_year: working.financial_year,
          section: working.provision.startsWith("section 146") ? "146" : "80JJAA",
          claimed_amount_paise: d.deduction_paise,
          notes: `From the additional employee cost working: ${d.shares.map((s) => `${s.employment_year} ${amount(
            s.share_low_paise, s.share_high_paise, s.share_paise)}`).join("; ")}. ${working.report_form}.`,
        } satisfies Body<"POST /api/itr/deductions">),
      });
      if (!j.success) throw new Error(j.error ?? "The claim could not be recorded.");
      setRecorded(`Recorded as a claim of ${formatPaise(d.deduction_paise)} for ${working.financial_year}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The claim could not be recorded.");
    } finally {
      setRecording(false);
    }
  }

  const d = working?.deduction;
  const y = working?.year;

  return (
    <div className="space-y-4">
      {!fixedClientId && (
        <PageHeader back={{ href: "/income-tax", label: "Income Tax" }} title="Additional employee cost"
                    subtitle="Section 80JJAA; section 146 of the Income-tax Act 2025 from tax year 2026-27" />
      )}
      <div className="flex flex-wrap items-end gap-3">
        {!fixedClientId && (
          <div className="min-w-64">
            <label className="text-xs text-ps-label">Client</label>
            <ClientLookup clients={clients} value={clientId} onChange={setClientId}
                          ariaLabel="Client" placeholder="Select client…" />
          </div>
        )}
        <div>
          <label className="block text-xs text-ps-label">Year of employment and of the return</label>
          <YearPicker value={fy} onChange={setFy} className="mt-1 w-auto" />
        </div>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {!clientId ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 shadow-sm">
          <p className="text-sm text-ps-hint">Select a client to see its working.</p>
        </div>
      ) : (
        <>
          <Card>
            <CardContent className="pt-4 space-y-3">
              <p className="text-sm font-medium text-ps-ink">About the business</p>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                {BUSINESS.map((b) => (
                  <label key={b.key} className="text-2xs text-ps-label">
                    {b.label}
                    <Select aria-label={b.label} size="sm" className="mt-1 block text-ps-body" disabled={!mayCompute} value={business[b.key] ?? ""}
                            onChange={(e) => setBusiness({ ...business, [b.key]: e.target.value as Tri })}>
                      <option value="">Not answered</option>
                      <option value="true">Yes</option>
                      <option value="false">No</option>
                    </Select>
                  </label>
                ))}
                {business.formed_by_splitting_or_reconstruction === "true" && (
                  <label className="text-2xs text-ps-label">
                    It is a re-establishment, reconstruction or revival the Act saves (section 33B; section 146(4) of the 2025 Act)
                    <Select aria-label="It is a revival the Act saves" size="sm" className="mt-1 block text-ps-body" disabled={!mayCompute}
                            value={business.revival_saved_by_the_act ?? ""}
                            onChange={(e) => setBusiness({ ...business, revival_saved_by_the_act: e.target.value as Tri })}>
                      <option value="">Not answered</option>
                      <option value="true">Yes</option>
                      <option value="false">No</option>
                    </Select>
                  </label>
                )}
              </div>
              <div className="flex flex-wrap gap-x-6 gap-y-2 text-xs text-ps-body">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={apparel} disabled={!mayCompute} onChange={(e) => setApparel(e.target.checked)} />
                  The business manufactures apparel, footwear or leather products (150 days instead of 240)
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={firstYear} disabled={!mayCompute} onChange={(e) => setFirstYear(e.target.checked)} />
                  This is the first year of a new business
                </label>
              </div>
            </CardContent>
          </Card>

          {loading && !working ? <TableSkeleton cols={6} rows={3} /> : working && y && d && (
            <>
              <Card>
                <CardContent className="pt-4 space-y-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="text-sm font-medium text-ps-ink">The employees of {working.financial_year}, from payroll</p>
                    <p className="text-xs text-ps-label">
                      {working.source.runs.runs} released payroll runs in the year, {working.source.runs.paid_through_a_bank_account} paid
                      through a bank account
                    </p>
                  </div>
                  {working.payroll_kept_here && (
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                      <label className="flex items-start gap-2 sm:col-span-3 text-ps-body">
                        <input type="checkbox" checked={headcountConfirmed} disabled={!mayCompute}
                               onChange={(e) => setHeadcountConfirmed(e.target.checked)} />
                        Payroll counts {working.source.payroll_headcount.preceding_year_end} employees on the last day of the
                        preceding year and {working.source.payroll_headcount.year_end} on the last day of this year, and those
                        are the business&apos;s numbers. Payroll here may not hold everyone; type the numbers below if it does not.
                      </label>
                      <label className="text-2xs text-ps-label">
                        Employees on the preceding year&apos;s last day
                        <Input inputMode="numeric" size="sm" className="mt-1 block text-ps-body" value={before} disabled={!mayCompute}
                               onChange={(e) => setBefore(e.target.value.replace(/\D/g, ""))} />
                      </label>
                      <label className="text-2xs text-ps-label">
                        Employees on this year&apos;s last day
                        <Input inputMode="numeric" size="sm" className="mt-1 block text-ps-body" value={after} disabled={!mayCompute}
                               onChange={(e) => setAfter(e.target.value.replace(/\D/g, ""))} />
                      </label>
                    </div>
                  )}
                  {y.lines.length > 0 && (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                            <th className="py-2 pr-3 font-medium">Employee</th>
                            <th className="py-2 pr-3 font-medium text-right">Days</th>
                            <th className="py-2 pr-3 font-medium text-right">Emoluments</th>
                            <th className="py-2 pr-3 font-medium">Counted</th>
                            <th className="py-2 pr-3 font-medium">Government pays all EPS</th>
                            <th className="py-2 pr-3 font-medium">Paid otherwise</th>
                          </tr>
                        </thead>
                        <tbody>
                          {y.lines.map((ln) => (
                            <tr key={ln.key} className="border-b border-ps-border align-top">
                              <td className="py-2 pr-3 text-ps-ink">
                                {ln.name}
                                {ln.carried_from_previous_year && (
                                  <span className="block text-3xs text-ps-hint">Joined last year with fewer days; counted here</span>
                                )}
                              </td>
                              <td className="py-2 pr-3 text-right tabular-nums">{ln.days_employed ?? "—"}</td>
                              <td className="py-2 pr-3 text-right tabular-nums">{formatPaise(ln.emoluments_paise)}</td>
                              <td className="py-2 pr-3 text-ps-body">{ln.counted ? "Yes" : "No"}<span className="block text-3xs text-ps-label">{ln.reason}</span></td>
                              <td className="py-2 pr-3">
                                <input type="checkbox" aria-label={`The Government pays the entire EPS contribution for ${ln.name}`}
                                       checked={eps.has(ln.key)} disabled={!mayCompute} onChange={() => toggle(eps, ln.key, setEps)} />
                              </td>
                              <td className="py-2 pr-3">
                                <input type="checkbox" aria-label={`Some of ${ln.name}'s emoluments were paid otherwise than by the prescribed modes`}
                                       checked={otherwise.has(ln.key)} disabled={!mayCompute}
                                       onChange={() => toggle(otherwise, ln.key, setOtherwise)} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {working.payroll_kept_here && (
                    <div className="space-y-2 text-xs text-ps-body">
                      <label className="flex items-start gap-2">
                        <input type="checkbox" checked={epsConfirmed} disabled={!mayCompute} onChange={(e) => setEpsConfirmed(e.target.checked)} />
                        Every employee for whom the Government pays the entire EPS contribution is ticked (none, if none is ticked).
                      </label>
                      <label className="flex items-start gap-2">
                        <input type="checkbox" checked={paymentsConfirmed} disabled={!mayCompute}
                               onChange={(e) => setPaymentsConfirmed(e.target.checked)} />
                        Every emolument was paid by account payee cheque or draft, ECS through a bank account or a prescribed
                        electronic mode, except for the employees ticked as paid otherwise.
                      </label>
                    </div>
                  )}
                  {working.source.without_joining_date.length > 0 && (
                    <p className="text-xs text-state-attention">
                      Payroll holds no joining date for {working.source.without_joining_date.join(", ")}: they are not counted in
                      either headcount or considered as new employees until one is recorded on Payroll.
                    </p>
                  )}
                  {working.source.not_yet_paid.length > 0 && (
                    <p className="text-xs text-ps-label">
                      Not yet paid through payroll: {working.source.not_yet_paid.map((n) => `${n.employee} (${n.months.join(", ")})`).join("; ")}.
                    </p>
                  )}
                  <GapList gaps={y.gaps} tone="withheld" bulleted title="The year's cost cannot be worked yet." />
                  <GapList gaps={y.readings} tone="attention" bulleted title="The Act leaves this open; the CA decides." />
                  {y.notes.map((n) => <p key={n} className="text-xs text-ps-label">{n}</p>)}
                  <p className="text-sm text-ps-ink">
                    Additional employee cost of {working.financial_year}: <span className="font-semibold tabular-nums">
                      {amount(y.low_paise, y.high_paise, y.cost_paise)}</span>
                  </p>
                </CardContent>
              </Card>

              <Card>
                <CardContent className="pt-4 space-y-3">
                  <p className="text-sm font-medium text-ps-ink">The earlier two years</p>
                  <p className="text-xs text-ps-label">
                    Thirty per cent of each of these years&apos; cost is also deducted this year. Type each from that year&apos;s accountant&apos;s
                    report, or nil if nobody was taken on.
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {working.earlier_years.map((ey) => (
                      <label key={ey} className="text-2xs text-ps-label">
                        Additional employee cost of {ey} (rupees)
                        <Input inputMode="decimal" size="sm" className="mt-1 block text-ps-body" value={stated[ey] ?? ""} disabled={!mayCompute}
                               aria-invalid={badStated.includes(ey)}
                               onChange={(e) => setStated({ ...stated, [ey]: e.target.value })} />
                        {badStated.includes(ey) && <span className="text-3xs text-state-problem">Type an amount, as 1,25,000.</span>}
                      </label>
                    ))}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardContent className="pt-4 space-y-3">
                  <p className="text-sm font-medium text-ps-ink">The deduction for {working.financial_year} under {working.provision}</p>
                  <GapList gaps={d.bars} tone="problem" bulleted title="The section bars the deduction." />
                  <GapList gaps={d.gaps} tone="withheld" bulleted title="The deduction cannot be given yet." />
                  <GapList gaps={d.readings} tone="attention" bulleted title="The Act leaves this open; the CA decides." />
                  <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                        <th className="py-2 pr-3 font-medium">Year of employment</th>
                        <th className="py-2 pr-3 font-medium text-right">30% of its cost</th>
                        <th className="py-2 pr-3 font-medium">From</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.shares.map((s) => (
                        <tr key={s.employment_year} className="border-b border-ps-border">
                          <td className="py-2 pr-3 text-ps-ink">{s.employment_year}{s.rests_on_reading && " (rests on a reading)"}</td>
                          <td className="py-2 pr-3 text-right tabular-nums">{amount(s.share_low_paise, s.share_high_paise, s.share_paise)}</td>
                          <td className="py-2 pr-3 text-ps-label">{s.source}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <p className="text-base font-semibold text-ps-ink tabular-nums">
                      {d.allowed === false ? formatPaise(0) : amount(d.low_paise, d.high_paise, d.deduction_paise)}
                    </p>
                    {mayCompute && d.allowed && d.deduction_paise !== null && d.deduction_paise > 0 && (
                      <Button size="sm" disabled={recording} onClick={record}>Record as a deduction claim</Button>
                    )}
                  </div>
                  {recorded && <Callout tone="note">{recorded}</Callout>}
                  <p className="text-3xs text-ps-hint">The report the section asks for is {working.report_form}.</p>
                </CardContent>
              </Card>
            </>
          )}
        </>
      )}
    </div>
  );
}
