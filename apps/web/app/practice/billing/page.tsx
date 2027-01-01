"use client";

import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { gstPercentTyped } from "@/lib/billing/timeInvoice";
import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { Receipt, RefreshCw, Plus, CheckCircle2, FileText } from "lucide-react";
import { api, type ApiResp, type BillingGenerateResult, type FeeLetter, type SignedLetter } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { SignedLetterCell } from "@/components/billing/SignedLetterCell";
import { practiceSalesHref } from "@/lib/invoices/workspaceNav";
import { formatPaise } from "@/lib/services/formatting";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { PartnerGuard } from "@/components/practice/PartnerGuard";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import type { ServiceCatalogueItem } from "@/lib/catalogue/service";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input, Select } from "@/components/ui/field";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PagePlaceholder, pageFrameClass } from "@/components/ui/page-frame";
import { PracticeSacSelect } from "@/components/billing/PracticeSacSelect";
import { readSacOptions, sacLabel, type SacOptions } from "@/lib/billing/practiceSac";
import { failureSentence } from "@/lib/api/failureSentence";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

interface Schedule {
  id: string; client_id: string; arrangement: string; cadence: string;
  amount_paise: number; gst_rate: number; next_run_date: string | null; is_active: boolean;
  /** The service code (SAC) a Partner chose for the fees; null on a schedule made before codes were carried (POST-A-606). */
  sac_code?: string | null;
  /** The signed engagement letter that agreed the fee, with the server's sentence when the two figures differ (POST-B-332). */
  letter?: FeeLetter | null;
}

/** The empty option of a letter picker: a fee may have been agreed another way. */
const NO_LETTER = "No signed letter";

function Billing() {
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  // The invoice a "Generate draft" press produced or found, when the message
  // above is about one: the message links to it in the practice's own sales
  // workspace, where it is checked, numbered, issued and paid (PRE-A-018).
  // `created` tells a draft this press made from one that was already there
  // (which may have been issued since, so it is not called a draft).
  const [msgInvoice, setMsgInvoice] = useState<{ id: string; created: boolean } | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ client_id: "", arrangement: "retainer", cadence: "monthly", amount_rupees: "", gst_rate: "", sac_code: "", letter_id: "" });
  // Every signed letter, for the schedule to name the one that agreed its fee. A read that fails leaves the choice out and says so.
  const [letters, setLetters] = useState<SignedLetter[] | null>(null);
  const lettersOf = (clientId: string) => (letters ?? []).filter((l) => l.client_id === clientId);
  // The codes a Partner chooses from, and the sentence a schedule with none shows: both the server's (POST-A-606). Null until read;
  // `sacProblem` says when they could not be, so the choice is never shown as an empty list.
  const [sac, setSac] = useState<SacOptions | null>(null);
  const [sacProblem, setSacProblem] = useState<string | null>(null);
  // The code being chosen for a schedule that has none, by schedule.
  const [codeFor, setCodeFor] = useState<Record<string, string>>({});
  const [product, setProduct] = useState<ServiceCatalogueItem | null>(null);
  // The practice's own internal client (Guardrail G1/G2: never shown as a
  // regular client) — its Product/Service catalogue is what a retainer fee
  // gets linked to, same as any other document. GET /api/practice already
  // resolves this server-side and is Partner-gated, matching this page.
  const [internalClientId, setInternalClientId] = useState<string | null>(null);
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const r = await api.billing.listSchedules() as ApiResp<Schedule[]>;
      setSchedules(r.data ?? []);
      setClients(await getClients());
      const p = await api.practice.get() as ApiResp<{ internal_client_id: string | null }>;
      setInternalClientId(p.data?.internal_client_id ?? null);
      try {
        const o = await api.billing.sacOptions();
        const read = o.success ? readSacOptions(o.data) : null;
        setSac(read);
        setSacProblem(read ? null : (o.error ?? "The service codes could not be read."));
      } catch (e) { setSac(null); setSacProblem(failureSentence(e, "The service codes could not be read.", "read")); }
      try { setLetters(arrayOrEmpty<SignedLetter>((await api.billing.signedLetters()).data?.engagements)); }
      catch { setLetters(null); /* the letter picker says it could not be read; a schedule can still be made without one */ }
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to load billing"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  // A client just converted from a lead arrives with `?client=<id>&fee_paise=<n>&letter=<id>` (POST-B-193: the conversion OFFERS a schedule, the
  // Partner chooses the cadence and the service and saves it). Read off `window.location`, as the other pages of this static export
  // do, so the page needs no Suspense boundary. A fee that is not a whole number of paise is not prefilled.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const clientId = q.get("client");
    if (!clientId) return;
    const fee = Number(q.get("fee_paise"));
    setForm((f) => ({ ...f, client_id: clientId, letter_id: q.get("letter") ?? "",
      amount_rupees: Number.isInteger(fee) && fee > 0 ? rupeeInputFromPaise(fee) : f.amount_rupees }));
    setShowForm(true);
  }, []);

  const clientName = (id: string) => clients.find((c) => c.id === id)?.client_name ?? id.slice(0, 8);

  // One place the banner is set, so a message about a schedule can never keep
  // the previous run's invoice link.
  function say(text: string | null, invoice: { id: string; created: boolean } | null = null) {
    setMsg(text);
    setMsgInvoice(invoice);
  }

  async function createSchedule(e: React.FormEvent) {
    e.preventDefault();
    say(null);
    if (!product) { say("Select a Product/Service for this fee"); return; }
    if (!form.sac_code) { say("Choose the service code (SAC) for the kind of service this fee is for."); return; }
    const gstRate = gstPercentTyped(form.gst_rate);
    if (gstRate === null) { say("Enter the GST rate for this fee, for example 18."); return; }
    // A billing schedule bills this amount every cadence until somebody stops
    // it, so an amount read wrong is wrong repeatedly.
    const amountPaise = paiseFromRupeeInput(form.amount_rupees || "0");
    if (amountPaise === null) { setError("Enter the amount in rupees, e.g. 125000 or 125000.50 (commas only where an amount is usually grouped, as in 1,25,000)."); return; }
    try {
      await api.billing.createSchedule({
        client_id: form.client_id, arrangement: form.arrangement, cadence: form.cadence,
        amount_paise: amountPaise,
        gst_rate: gstRate,
        service_id: product.id,
        sac_code: form.sac_code,
        ...(form.letter_id ? { engagement_letter_id: form.letter_id } : {}),
      });
      setShowForm(false); setForm({ ...form, client_id: "", amount_rupees: "", sac_code: "", letter_id: "" }); setProduct(null); await load();
    } catch (e) { say(e instanceof Error ? e.message : "Create failed"); }
  }

  // A schedule made before codes were carried is given one here (POST-A-606); the server refuses a code it does not offer.
  async function saveCode(scheduleId: string) {
    const code = codeFor[scheduleId];
    if (!code) return;
    setRowBusy(true);
    say(null);
    try {
      const r = await api.billing.updateSchedule(scheduleId, { sac_code: code });
      if (!r.success) throw new Error(r.error ?? "The service code could not be saved.");
      say(`Service code saved: ${sacLabel(sac?.options ?? null, code) ?? code}.`);
      setCodeFor((m) => { const next = { ...m }; delete next[scheduleId]; return next; });
      await load();
    } catch (e) { say(failureSentence(e, "The service code could not be saved.")); }
    finally { setRowBusy(false); }
  }

  // Which signed letter a schedule's fee came from. Naming one changes no fee; the list then says when the two figures differ.
  async function saveLetter(scheduleId: string, letterId: string) {
    setRowBusy(true);
    say(null);
    try {
      const r = await api.billing.updateSchedule(scheduleId, { engagement_letter_id: letterId || null });
      if (!r.success) throw new Error(r.error ?? "The signed letter could not be saved.");
      await load();
      say(letterId ? "The schedule names its signed letter. No fee was changed." : "The schedule names no letter now. No fee was changed.");
    } catch (e) { say(failureSentence(e, "The signed letter could not be saved.")); }
    finally { setRowBusy(false); }
  }

  async function generate(scheduleId: string) {
    setRowBusy(true);
    try {
    say(null);
    try {
      const r = await api.billing.generate(scheduleId);
      const result: BillingGenerateResult | undefined = r.data;
      const invoiceId = result?.invoice?.id ?? null;
      // A billing run numbers its draft with a placeholder (the CA is not
      // present in an unattended run), and Issue accepts it as a number — so
      // the one thing the CA must do before issuing is said where they are
      // sent to do it.
      say(
        result?.created
          ? `Draft invoice generated (${result.invoice?.invoice_no ?? invoiceId}). Replace its placeholder number in Edit before you issue it.`
          : "Already generated for this period",
        invoiceId ? { id: invoiceId, created: result?.created === true } : null,
      );
      await load();
    } catch (e) { say(e instanceof Error ? e.message : "Generate failed"); }
  } finally { setRowBusy(false); }
  }

  /** One draft for each schedule that is due. The server decides which are due and leaves a period already prepared alone. */
  async function prepareDue() {
    if (!await confirmDialog({ title: "Prepare every fee that is due?", message: `${due.length} ${due.length === 1 ? "schedule is" : "schedules are"} due. Each gets a draft invoice in the practice's own books. Nothing is numbered, issued or sent.`, confirmLabel: "Prepare drafts" })) return;
    setRowBusy(true);
    say(null);
    try {
      const res = await api.billing.prepareDue();
      if (!res.success) { say(res.error || "The drafts were not prepared."); return; }
      const waiting = arrayOrEmpty<{ client_id: string | null }>(res.data?.needs_code);
      const refused = arrayOrEmpty<{ client_id: string | null; reason: string }>(res.data?.refused);
      say([
        `${res.data.generated_count} ${res.data.generated_count === 1 ? "draft" : "drafts"} prepared. Replace each placeholder number in Edit before you issue it.`,
        res.data.skipped_count > 0 ? `${res.data.skipped_count} had already been prepared for the period.` : "",
        waiting.length > 0 ? `Still due, because no service code is chosen: ${waiting.map((w) => clientName(w.client_id ?? "")).join(", ")}.` : "",
        ...refused.map((r) => `Still due, ${clientName(r.client_id ?? "")}: ${r.reason}`),
      ].filter(Boolean).join(" "));
      await load();
    } catch (e) { say(e instanceof Error && e.message ? e.message : "The drafts were not prepared."); } finally { setRowBusy(false); }
  }

  const today = todayIstISO();
  const due = schedules.filter((s) => s.is_active && s.next_run_date !== null && s.next_run_date <= today);
  const list = useList(schedules, {
    client: (s) => clientName(s.client_id),
    cadence: (s) => s.cadence,
    fee: (s) => s.amount_paise,
    code: (s) => s.sac_code,
    next: (s) => s.next_run_date,
  });
  if (loading) return <PagePlaceholder label="Loading billing schedules" shape="table" />;
  if (error) return <div role="alert" className={pageFrameClass("data", "text-sm text-state-problem")}>{error}</div>;

  // Where the practice's own fee invoices are checked, numbered, issued and paid.
  // Null until the server has named the practice client: a null renders no link.
  const practiceInvoicesHref = practiceSalesHref(internalClientId);
  const draftHref = practiceSalesHref(internalClientId, { invoiceId: msgInvoice?.id });

  return (
    <div className={pageFrameClass("data")}>
      <PageHeader
        icon={<Receipt size={18} className="text-brand" />}
        title="Billing Schedules"
        actions={
          <div className="flex items-center gap-3">
            {due.length > 0 && (
              <Button size="sm" variant="secondary" disabled={rowBusy} onClick={() => prepareDue()}>Prepare the {due.length} due</Button>
            )}
            <button onClick={() => setShowForm((v) => !v)} className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-gold text-brand-dark">
              <Plus size={13} /> New schedule
            </button>
            {practiceInvoicesHref && (
              <Link href={practiceInvoicesHref} className="flex items-center gap-1.5 text-xs text-ps-hint hover:text-brand">
                <FileText size={13} /> Practice invoices
              </Link>
            )}
            <button onClick={load} className="flex items-center gap-1.5 text-xs text-ps-hint hover:text-brand">
              <RefreshCw size={13} /> Refresh
            </button>
          </div>
        }
        className="mb-5"
      />

      {msg && (
        <div className="mb-3 text-xs px-3 py-2 rounded-lg bg-brand-surface text-brand">
          {msg}
          {draftHref && msgInvoice && (
            <>
              {" "}
              <Link href={draftHref} className="font-medium underline">
                {msgInvoice.created ? "Open the draft" : "Open the invoice"}
              </Link>
            </>
          )}
        </div>
      )}

      {showForm && (
        <form onSubmit={createSchedule} className="mb-4 bg-white border border-ps-border rounded-xl p-4 grid grid-cols-2 max-sm:grid-cols-1 gap-3 text-sm">
          <ClientLookup
            clients={clients}
            value={form.client_id}
            onChange={(id) => setForm({ ...form, client_id: id, letter_id: "" })}
            ariaLabel="Client"
            placeholder="Select client…"
          />
          <Select aria-label="Billing arrangement" value={form.arrangement} onChange={(e) => setForm({ ...form, arrangement: e.target.value })} className="pl-2 py-1.5 w-auto">
            <option value="retainer">Retainer</option><option value="one_time">One-time</option><option value="package">Package</option>
          </Select>
          <Select aria-label="Billing cadence" value={form.cadence} onChange={(e) => setForm({ ...form, cadence: e.target.value })} className="pl-2 py-1.5 w-auto">
            <option value="monthly">Monthly</option><option value="quarterly">Quarterly</option><option value="annual">Annual</option><option value="one_time">One-time</option>
          </Select>
          {internalClientId ? (
            <ServiceCataloguePicker
              clientId={internalClientId}
              value={product}
              onPick={setProduct}
              ariaLabel="Product/Service"
              placeholder="Product/Service…"
            />
          ) : (
            <p className="text-2xs text-state-attention bg-state-attention-surface rounded-lg px-3 py-2 col-span-1 flex items-center">
              Provision the practice (internal client) before billing — see Practice settings.
            </p>
          )}
          <Input aria-label="Fee (₹)" required type="number" step="0.01" placeholder="Fee (₹)" value={form.amount_rupees} onChange={(e) => setForm({ ...form, amount_rupees: e.target.value })} className="px-2 py-1.5 w-auto" />
          <Input aria-label="GST rate (%)" type="number" step="0.01" placeholder="GST %" value={form.gst_rate} onChange={(e) => setForm({ ...form, gst_rate: e.target.value })} className="px-2 py-1.5 w-auto" />
          {sac ? (
            <PracticeSacSelect ariaLabel="Service code (SAC)" options={sac.options} value={form.sac_code}
              onChange={(code) => setForm({ ...form, sac_code: code })} className="w-auto pl-2 py-1.5" />
          ) : (
            <p role="alert" className="text-2xs text-state-problem bg-state-problem-surface rounded-lg px-3 py-2 flex items-center">
              {sacProblem ?? "The service codes could not be read."} A schedule cannot be saved without one.
            </p>
          )}
          <Select aria-label="Signed engagement letter" value={form.letter_id} disabled={!form.client_id || letters === null}
            onChange={(e) => setForm({ ...form, letter_id: e.target.value })} className="pl-2 py-1.5 w-auto">
            <option value="">{letters === null ? "The signed letters could not be read" : NO_LETTER}</option>
            {lettersOf(form.client_id).map((l) => <option key={l.id} value={l.id}>{letterLabel(l)}</option>)}
          </Select>
          <button type="submit" className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark">Create</button>
          <p className="text-2xs text-ps-hint sm:col-span-2">
            The service code goes on every invoice this schedule makes and into the practice&apos;s GSTR-1. Choose the one for the kind of
            service the fee is for; the product does not choose it.
          </p>
        </form>
      )}

      {schedules.some((s) => !s.sac_code) && (
        <p id="needs-a-code" role="status" className="mb-3 text-xs px-3 py-2 rounded-lg bg-state-attention-surface text-state-attention">
          {sac?.needsACode ?? "A billing schedule with no service code (SAC) makes no draft invoice until a Partner chooses one."}
          {" "}Choose it in the Service code column.
        </p>
      )}

      <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
        <ListSearch list={list} label="Search the billing schedules" of="the practice" />
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-2xs uppercase tracking-wide text-ps-label border-b border-ps-border bg-ps-bg">
              <SortTh list={list} by="client" className="px-4 py-2.5 font-medium">Client</SortTh>
              <SortTh list={list} by="cadence" className="px-4 py-2.5 font-medium">Cadence</SortTh>
              <SortTh list={list} by="fee" className="px-4 py-2.5 font-medium text-right">Fee</SortTh>
              <th className="px-4 py-2.5 font-medium">Signed letter</th>
              <SortTh list={list} by="code" className="px-4 py-2.5 font-medium">Service code</SortTh>
              <SortTh list={list} by="next" className="px-4 py-2.5 font-medium">Next run</SortTh>
              <th className="px-4 py-2.5 font-medium text-right">Action</th>
            </tr>
          </thead>
          <tbody>
            {schedules.length === 0 && (
              <tr><td colSpan={7}>
                <EmptyState
                  className="py-10"
                  title="No billing schedules yet"
                  description="A schedule bills a client a fixed fee on a cadence. Each run produces a draft invoice for you to check; nothing is issued on its own."
                  action={
                    <EmptyStateActions>
                      <EmptyStateAction requires={["billing", "write"]} icon={<Plus size={14} />} label="New schedule"
                        onClick={() => setShowForm(true)} />
                    </EmptyStateActions>
                  }
                />
              </td></tr>
            )}
            {list.rows.map((s) => (
              <tr key={s.id} className="border-b border-ps-border last:border-0">
                <td className="px-4 py-2.5 text-brand">{clientName(s.client_id)}</td>
                <td className="px-4 py-2.5 text-ps-label capitalize">{s.cadence}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{formatPaise(s.amount_paise)}</td>
                <td className="px-4 py-2.5 text-xs text-ps-label">
                  {lettersOf(s.client_id).length === 0 ? <SignedLetterCell letter={s.letter} /> : (
                    <Select aria-label={`Signed letter for ${clientName(s.client_id)}`} value={s.letter?.id ?? ""} disabled={rowBusy}
                      onChange={(e) => saveLetter(s.id, e.target.value)} size="sm" className="block max-w-[16rem] pl-2 py-1 w-auto">
                      <option value="">{NO_LETTER}</option>
                      {lettersOf(s.client_id).map((l) => <option key={l.id} value={l.id}>{letterLabel(l)}</option>)}
                    </Select>
                  )}
                  {lettersOf(s.client_id).length > 0 && s.letter?.difference && (
                    <span className="mt-1 block max-w-xs whitespace-normal text-state-attention">{s.letter.difference}</span>
                  )}
                </td>
                <td className="px-4 py-2.5 text-ps-label">
                  {s.sac_code ? (
                    <span className="text-xs">{sacLabel(sac?.options ?? null, s.sac_code)}</span>
                  ) : sac ? (
                    <span className="flex flex-wrap items-center gap-2">
                      <PracticeSacSelect ariaLabel={`Service code for ${clientName(s.client_id)}`} options={sac.options}
                        value={codeFor[s.id] ?? ""} onChange={(code) => setCodeFor((m) => ({ ...m, [s.id]: code }))} disabled={rowBusy}
                        size="sm" className="w-auto max-w-[16rem] pl-2 py-1" />
                      <Button variant="plain" size="none" disabled={rowBusy || !codeFor[s.id]} onClick={() => saveCode(s.id)}
                        className="text-xs text-link hover:underline disabled:text-ps-hint disabled:no-underline">Save code</Button>
                    </span>
                  ) : (
                    <span className="text-xs text-state-attention">Not chosen</span>
                  )}
                </td>
                <td className="px-4 py-2.5 text-ps-label">{formatDate(s.next_run_date)}</td>
                <td className="px-4 py-2.5 text-right">
                  <Button variant="plain" size="none" disabled={rowBusy || !s.sac_code} onClick={() => generate(s.id)}
                    aria-describedby={s.sac_code ? undefined : "needs-a-code"}
                    className="text-xs text-link hover:underline disabled:text-ps-hint disabled:no-underline">Generate draft</Button>
                </td>
              </tr>
            ))}

            <NoMatchRow list={list} span={7} />
          </tbody>
        </table>
      </div>
      <p className="text-xs text-ps-hint mt-3 flex items-center gap-1.5">
        <CheckCircle2 size={13} className="text-ps-hint" />
        <span>
          Generation creates a DRAFT only. Confirm &amp; issue each draft from{" "}
          {practiceInvoicesHref
            ? <Link href={practiceInvoicesHref} className="underline hover:text-brand">the practice&apos;s Sales invoices</Link>
            : "the invoice"}
          {" "}(CA-confirm gate) before despatch.
        </span>
      </p>
    </div>
  );
}

function letterLabel(l: SignedLetter): string {
  return `${l.engagement_number}, ${l.title}${l.fee_amount_paise > 0 ? ` (${formatPaise(l.fee_amount_paise)})` : ""}`;
}

export default function BillingPage() {
  return <PartnerGuard><Billing /></PartnerGuard>;
}
