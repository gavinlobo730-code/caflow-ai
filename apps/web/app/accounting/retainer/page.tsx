"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import Link from "next/link";
import {
  Plus, Pencil, FileText, AlertCircle, CheckCircle2,
  IndianRupee, Users, ExternalLink, Power,
} from "lucide-react";
import { formatPaise } from "@/lib/services/formatting";
import { getClients } from "@/lib/data/clients";
import { api, type BillingSchedule } from "@/lib/api";
import type { Client } from "@/lib/types";
import { paiseFromRupeeInput, rupeeInputFromPaise, bpsFromPercentInput } from "@/lib/money/rupeeInput";

import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { PageHeader } from "@/components/ui/page-header";
import { PartnerGuard } from "@/components/practice/PartnerGuard";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { PracticeSacSelect } from "@/components/billing/PracticeSacSelect";
import { readSacOptions, sacLabel, type SacOptions } from "@/lib/billing/practiceSac";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

// ─── What changed here, and why (ACC-06) ────────────────────────────────────
//
// This screen used to keep retainers, a work checklist and "invoices" in three
// localStorage keys, and that was the least of it. It MINTED a document:
//
//   * headed TAX INVOICE, under the firm's own name and GSTIN;
//   * numbered `CAF/<year>/NNNN` from a counter over the browser's own list,
//     so two devices produce the same number and CGST Rule 46(b)'s "consecutive
//     serial number ... unique for a financial year" cannot hold;
//   * taxed at a hardcoded CGST 9% + SGST 9%, so it was simply the wrong tax
//     for any client outside the firm's own state, where IGST 18% applies;
//   * with a Print button, and "Save Invoice" saving it to localStorage.
//
// A CA could hand that to a client. It existed in no ledger, no GSTR-1 and no
// receivable.
//
// NONE OF IT NEEDED BUILDING. `billing_schedules` (migration 073) has carried
// `arrangement IN ('retainer','one_time','package')` since 2024;
// `services/billing_service.py` generates a DRAFT invoice per schedule per
// period, idempotently, THROUGH THE SALES ENGINE — so GST, place of supply and
// the firm's real numbering series are the real ones — and
// `api.billing.listSchedules / createSchedule / generate` were already in the
// frontend client with no callers. This screen now calls them.
//
// The WORK CHECKLIST is not rebuilt here. Four booleans per client per month
// about whether GSTR-1, GSTR-3B and the TDS return were filed is
// `compliance_obligations`, which is built and is per client — so the screen
// links to the client's own Compliance tab instead of keeping a second,
// private answer to a question the platform already answers.

const CADENCES = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "annual", label: "Annual" },
] as const;

type ServiceOption = { id: string; name: string };

// ─── SetRetainerModal ─────────────────────────────────────────────────────────

function SetRetainerModal({
  client, existing, services, sac, sacProblem, onSaved, onClose,
}: {
  client: Client;
  existing: BillingSchedule | undefined;
  services: ServiceOption[];
  /** The service codes a Partner chooses from (POST-A-606); null when they could not be read, and then nothing can be saved. */
  sac: SacOptions | null;
  sacProblem: string | null;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [feeRupees, setFeeRupees] = useState(
    existing ? rupeeInputFromPaise(existing.amount_paise) : "");
  const [gstPercent, setGstPercent] = useState(
    existing ? String(existing.gst_rate) : "18");
  const [cadence, setCadence] = useState<string>(existing?.cadence ?? "monthly");
  const [serviceId, setServiceId] = useState<string>(existing?.service_id ?? "");
  // A retainer made before codes were carried opens with none chosen, and is saved only once one is (POST-A-606).
  const [sacCode, setSacCode] = useState<string>(existing?.sac_code ?? "");
  const [nextRun, setNextRun] = useState<string>(existing?.next_run_date ?? todayIstISO());
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // Text that is not a date reads as blank, which the server takes as "today" on a new retainer and "leave it as it was" on an edit: either
  // way a retainer billed unattended every month would run from a date nobody typed (frontend_ux-19).
  const dates = useDateProblems();

  async function handleSave() {
    if (dates.first) { dates.refuseWith(setError); return; }
    // Through the one parser. parseFloat("1,25,000") is 1, and a retainer is
    // billed unattended every month, so a fee read wrong is wrong twelve times.
    const feePaise = paiseFromRupeeInput(feeRupees);
    if (feePaise === null || feePaise <= 0) {
      setError("That isn't an amount — enter rupees, like 15000 or 15000.50.");
      return;
    }
    const gstBps = bpsFromPercentInput(gstPercent);
    if (gstBps === null || gstBps < 0) {
      setError("GST rate must be a percentage, like 18.");
      return;
    }
    if (!serviceId) {
      setError("Choose the product or service this retainer bills for.");
      return;
    }
    if (!sacCode) {
      setError("Choose the service code (SAC) for the kind of service this retainer bills.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const body = {
        arrangement: "retainer",
        cadence,
        amount_paise: feePaise,
        gst_rate: gstBps / 100,
        service_id: serviceId,
        sac_code: sacCode,
        next_run_date: nextRun || null,
        // NO `description`. `billing_schedules` has no such column (migration
        // 073); `BillingScheduleIn` accepts one and the service drops it, so a
        // box here would take a CA's words and discard them — and on the PATCH
        // path PostgREST would reject the whole row, failing the fee change
        // beside it. The generated line reads "Professional fees" until the
        // column exists.
      };
      const res = existing
        ? await api.billing.updateSchedule(existing.id, body)
        : await api.billing.createSchedule({ ...body, client_id: client.id });
      if (!res.success) throw new Error(res.error ?? "Failed to save");
      onSaved();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  return (
    // POST-A-130: the shared dialog (named, Escape, Tab kept inside, focus given back). It stays open while the retainer is being saved.
    <Modal title={`${existing ? "Edit" : "Set"} Retainer — ${client.client_name}`} maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}>
        <div>
          <label htmlFor="retainer-fee" className="text-xs font-medium text-ps-body block mb-1">Fee per period (₹)</label>
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-ps-hint text-sm">₹</span>
            <input
              id="retainer-fee"
              type="text"
              inputMode="decimal"
              className="w-full border border-ps-border rounded-lg pl-7 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
              placeholder="15000"
              value={feeRupees}
              onChange={e => { setFeeRupees(e.target.value); setError(null); }}
            />
          </div>
          <p className="text-3xs text-ps-hint mt-1">Stored as integer paise</p>
        </div>

        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <div>
            <label htmlFor="retainer-cadence" className="text-xs font-medium text-ps-body block mb-1">Billing cycle</label>
            <select
              id="retainer-cadence"
              className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
              value={cadence}
              onChange={e => setCadence(e.target.value)}
            >
              {CADENCES.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="retainer-gst" className="text-xs font-medium text-ps-body block mb-1">GST rate (%)</label>
            <input
              id="retainer-gst"
              type="text"
              inputMode="decimal"
              className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
              value={gstPercent}
              onChange={e => { setGstPercent(e.target.value); setError(null); }}
            />
          </div>
        </div>

        <div>
          <label htmlFor="retainer-service" className="text-xs font-medium text-ps-body block mb-1">Product / Service</label>
          <select
            id="retainer-service"
            className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
            value={serviceId}
            onChange={e => { setServiceId(e.target.value); setError(null); }}
          >
            <option value="">Select…</option>
            {services.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <p className="text-3xs text-ps-hint mt-1">
            The invoice line names this item of the practice&apos;s own service catalogue.
          </p>
        </div>

        <div>
          <label htmlFor="retainer-sac" className="text-xs font-medium text-ps-body block mb-1">Service code (SAC)</label>
          {sac ? (
            <PracticeSacSelect id="retainer-sac" options={sac.options} value={sacCode}
              onChange={(code) => { setSacCode(code); setError(null); }} />
          ) : (
            <p role="alert" className="text-2xs text-state-problem">
              {sacProblem ?? "The service codes could not be read."} The retainer cannot be saved without one.
            </p>
          )}
          <p className="text-3xs text-ps-hint mt-1">
            It goes on every invoice this retainer makes and into the practice&apos;s GSTR-1. Choose the one for the kind of
            service the fee is for; the product does not choose it.
          </p>
        </div>

        <div>
          <label htmlFor="retainer-next" className="text-xs font-medium text-ps-body block mb-1">Next invoice due</label>
          <DateInput
            id="retainer-next"
            className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
            value={nextRun}
            onChange={setNextRun}
            onStateChange={dates.watch("nextRun", "Next invoice due")}
          />
        </div>

        {error && <p className="text-2xs text-state-problem">{error}</p>}

        <div className="flex gap-2 pt-1">
          <button disabled={saving} onClick={onClose} className="flex-1 border border-ps-border text-ps-label text-sm py-2 rounded-lg hover:bg-ps-bg">
            Cancel
          </button>
          <Button variant="plain" size="none"
            disabled={saving || !sac}
            onClick={handleSave}
            className="flex-1 bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50"
          >
            {saving ? "Saving…" : "Save Retainer"}
          </Button>
        </div>
    </Modal>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

function Retainers() {
  const [clients, setClients] = useState<Client[]>([]);
  const [schedules, setSchedules] = useState<BillingSchedule[]>([]);
  const [services, setServices] = useState<ServiceOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [modalClient, setModalClient] = useState<Client | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [practiceProvisioned, setPracticeProvisioned] = useState<boolean | null>(null);
  // The services list that did not come is neither an empty catalogue nor a missing practice client (POST-A-515 (d)): the screen says it.
  const [serviceOptionsUnread, setServiceOptionsUnread] = useState(false);
  // The codes a Partner chooses a retainer's SAC from, and the sentence one with none shows: the server's (POST-A-606).
  const [sac, setSac] = useState<SacOptions | null>(null);
  const [sacProblem, setSacProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [cs, res] = await Promise.all([getClients(), api.billing.listSchedules()]);
      setClients(cs);
      if (!res.success) throw new Error(res.error ?? "Failed to load retainers");
      setSchedules(((res.data ?? []) as BillingSchedule[]).filter(s => s.arrangement === "retainer"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // The practice bills its own clients out of its INTERNAL client's books, so
  // the catalogue a retainer picks from is that client's. The server resolves
  // which client that is — the browser never learns the internal-client
  // concept — and `internal_client_id: null` means it is not provisioned,
  // which is exactly what `generate` would 409 on, so the screen says it now
  // rather than at the click.
  useEffect(() => {
    let cancelled = false;
    api.billing.serviceOptions()
      .then(res => {
        if (cancelled) return;
        if (!res.success) { setServiceOptionsUnread(true); return; }
        setServices((res.data.services ?? []).map(x => ({ id: x.id, name: x.name })));
        setPracticeProvisioned(res.data.internal_client_id !== null);
      })
      .catch(() => { if (!cancelled) setServiceOptionsUnread(true); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    api.billing.sacOptions()
      .then(res => {
        if (cancelled) return;
        const read = res.success ? readSacOptions(res.data) : null;
        setSac(read);
        setSacProblem(read ? null : (res.error ?? "The service codes could not be read."));
      })
      .catch(() => { if (!cancelled) setSacProblem("The service codes could not be read."); });
    return () => { cancelled = true; };
  }, []);

  const byClient = useMemo(() => {
    const m = new Map<string, BillingSchedule>();
    for (const s of schedules) if (!m.has(s.client_id)) m.set(s.client_id, s);
    return m;
  }, [schedules]);

  const active = schedules.filter(s => s.is_active);
  const totalPerPeriod = active.reduce((sum, s) => sum + s.amount_paise, 0);
  const dueNow = active.filter(s => s.next_run_date && s.next_run_date <= todayIstISO());

  async function generate(schedule: BillingSchedule) {
    setBusyId(schedule.id);
    setError(null);
    setNotice(null);
    try {
      const res = await api.billing.generate(schedule.id);
      if (!res.success) throw new Error(res.error ?? "Failed to generate");
      const out = res.data;
      setNotice(out.created
        ? `Draft invoice created for ${out.period}. Review and issue it from Billing — nothing is posted or sent until you do.`
        : `An invoice for ${out.period} already exists. Nothing was created.`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to generate");
    } finally {
      setBusyId(null);
    }
  }

  async function toggleActive(schedule: BillingSchedule) {
    setBusyId(schedule.id);
    setError(null);
    try {
      const res = await api.billing.updateSchedule(schedule.id, { is_active: !schedule.is_active });
      if (!res.success) throw new Error(res.error ?? "Failed to update");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update");
    } finally {
      setBusyId(null);
    }
  }

  const list = useList(clients, {
    client: (c) => c.client_name,
    gstin: (c) => c.gstin,
    fee: (c) => byClient.get(c.id)?.amount_paise,
    cycle: (c) => byClient.get(c.id)?.cadence,
    next: (c) => byClient.get(c.id)?.next_run_date,
  });
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      <PageHeader
        back={{ href: "/practice", label: "My practice" }}
        title="Monthly Retainer Tracker"
        subtitle="Fixed-fee arrangements, saved for the firm. Generating raises a real draft invoice in the practice&apos;s books."
        actions={
          <Link
            href="/billing"
            className="flex items-center gap-1 px-3 py-1.5 text-sm border border-ps-border rounded-md hover:bg-ps-bg"
          >
            Billing <ExternalLink size={13} />
          </Link>
        }
      />

      {error && <Callout tone="problem">{error}</Callout>}
      {notice && (
        <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-4 py-3 flex gap-2 text-sm text-state-ready">
          <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{notice}</span>
        </div>
      )}

      {serviceOptionsUnread && (
        <div role="status" className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 flex gap-2 text-sm text-state-attention">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            The practice&apos;s services could not be read, so the list to pick from is empty. That is not an empty
            catalogue; reload this page to read it again.
          </span>
        </div>
      )}
      {practiceProvisioned === false && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 flex gap-2 text-sm text-state-attention">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            The firm&apos;s own practice client is not provisioned, so an invoice
            has no books to be raised in. Retainers can be recorded; generating
            one will be refused until it exists.
          </span>
        </div>
      )}
      {practiceProvisioned === true && services.length === 0 && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 flex gap-2 text-sm text-state-attention">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            The practice&apos;s service catalogue is empty. A retainer bills a
            recorded product or service — add one before setting a fee, so the
            invoice line names a service the practice has recorded.
          </span>
        </div>
      )}

      {schedules.some(s => !s.sac_code) && (
        <div id="retainer-needs-a-code" role="status" className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 flex gap-2 text-sm text-state-attention">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            {sac?.needsACode ?? "A retainer with no service code (SAC) makes no draft invoice until a Partner chooses one."}
            {" "}Choose it in Edit retainer.
          </span>
        </div>
      )}

      {/* Summary */}
      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="flex items-center gap-2 mb-3">
            <div className="w-8 h-8 rounded-lg bg-brand-surface flex items-center justify-center">
              <Users className="w-4 h-4 text-brand" />
            </div>
            <span className="text-xs text-ps-label">Active retainers</span>
          </div>
          <p className="text-lg font-semibold text-ps-ink">{loading ? "—" : active.length}</p>
          <p className="text-xs text-ps-hint mt-0.5">of {clients.length} clients</p>
        </div>
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="flex items-center gap-2 mb-3">
            <div className="w-8 h-8 rounded-lg bg-brand-surface flex items-center justify-center">
              <IndianRupee className="w-4 h-4 text-brand" />
            </div>
            <span className="text-xs text-ps-label">Fees per period</span>
          </div>
          <p className="text-lg font-semibold text-ps-ink">{loading ? "—" : formatPaise(totalPerPeriod)}</p>
          <p className="text-xs text-ps-hint mt-0.5">Sum of active retainers, before GST</p>
        </div>
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="flex items-center gap-2 mb-3">
            <div className="w-8 h-8 rounded-lg bg-state-attention-surface flex items-center justify-center">
              <FileText className="w-4 h-4 text-state-attention" />
            </div>
            <span className="text-xs text-ps-label">Due to invoice</span>
          </div>
          <p className="text-lg font-semibold text-ps-ink">{loading ? "—" : dueNow.length}</p>
          <p className="text-xs text-ps-hint mt-0.5">Next run date reached</p>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-4 border-b border-ps-border">
          <h2 className="text-sm font-semibold text-ps-ink">Retainer clients</h2>
          <p className="text-xs text-ps-hint mt-0.5">
            Generating creates a DRAFT — review and issue it from Billing. Nothing is
            posted to the ledger or sent to the client until you do.
          </p>
        </div>

        {loading ? (
          <SectionPlaceholder label="Loading the retainer clients" shape="table" rows={4} />
        ) : clients.length === 0 ? (
          <EmptyState
            className="py-10"
            title="No clients found"
            description="Retainer billing is set up per client, so add a client first."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["client", "write"]} label="Go to Clients" href="/clients" />
              </EmptyStateActions>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <ListSearch list={list} label="Search the clients" />
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-ps-border bg-ps-bg">
                  <SortTh list={list} by="client" className="text-left text-xs font-medium text-ps-label px-5 py-3">Client</SortTh>
                  <SortTh list={list} by="fee" className="text-right text-xs font-medium text-ps-label px-3 py-3">Fee</SortTh>
                  <SortTh list={list} by="cycle" className="text-left text-xs font-medium text-ps-label px-3 py-3">Cycle</SortTh>
                  <SortTh list={list} by="next" className="text-left text-xs font-medium text-ps-label px-3 py-3">Next due</SortTh>
                  <th className="text-left text-xs font-medium text-ps-label px-3 py-3">Compliance</th>
                  <th className="text-left text-xs font-medium text-ps-label px-5 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map(client => {
                  const sched = byClient.get(client.id);
                  const busy = sched ? busyId === sched.id : false;
                  return (
                    <tr key={client.id} className="hover:bg-ps-bg/50">
                      <td className="px-5 py-3">
                        <p className="text-sm font-medium text-ps-ink">{client.client_name}</p>
                        {client.gstin && <p className="text-3xs font-mono text-ps-hint">{client.gstin}</p>}
                      </td>
                      <td className="px-3 py-3 text-right">
                        {sched
                          ? <span className={`text-sm font-semibold ${sched.is_active ? "text-ps-ink" : "text-ps-hint line-through"}`}>
                              {formatPaise(sched.amount_paise)}
                            </span>
                          : <span className="text-xs text-ps-hint">Not set</span>}
                      </td>
                      <td className="px-3 py-3 text-xs text-ps-label">
                        {sched ? (CADENCES.find(c => c.value === sched.cadence)?.label ?? sched.cadence) : "—"}
                        {sched && (sched.sac_code
                          ? <p className="text-3xs text-ps-hint mt-0.5" title={sacLabel(sac?.options ?? null, sched.sac_code) ?? undefined}>SAC {sched.sac_code}</p>
                          : <p className="text-3xs text-state-attention mt-0.5">Service code not chosen</p>)}
                      </td>
                      <td className="px-3 py-3 text-xs text-ps-label">
                        {formatDate(sched?.next_run_date)}
                      </td>
                      <td className="px-3 py-3">
                        {/* Whether this month's returns are filed is
                            compliance_obligations, per client — not four
                            booleans kept in one browser. */}
                        <Link
                          href={`/clients/${client.id}/compliance`}
                          className="text-xs text-link hover:text-link-hover inline-flex items-center gap-1"
                        >
                          View <ExternalLink size={11} />
                        </Link>
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-3">
                          <button
                            onClick={() => setModalClient(client)}
                            className="text-xs text-link hover:text-link-hover font-medium whitespace-nowrap flex items-center gap-1"
                          >
                            {sched ? <Pencil className="w-3 h-3" /> : <Plus className="w-3 h-3" />}
                            {sched ? "Edit" : "Set"} retainer
                          </button>
                          {sched && sched.is_active && (
                            <Button variant="plain" size="none"
                              disabled={busy || !sched.sac_code}
                              aria-describedby={sched.sac_code ? undefined : "retainer-needs-a-code"}
                              onClick={() => generate(sched)}
                              className="text-xs text-link hover:text-link-hover font-medium whitespace-nowrap flex items-center gap-1 disabled:opacity-40"
                            >
                              <FileText className="w-3 h-3" />
                              {busy ? "Working…" : "Generate draft invoice"}
                            </Button>
                          )}
                          {sched && (
                            <Button variant="plain" size="none"
                              disabled={busy}
                              onClick={() => toggleActive(sched)}
                              className="text-xs text-ps-hint hover:text-ps-label whitespace-nowrap flex items-center gap-1 disabled:opacity-40"
                            >
                              <Power className="w-3 h-3" />
                              {sched.is_active ? "Pause" : "Resume"}
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}

                <NoMatchRow list={list} span={6} />
              </tbody>
            </table>
          </div>
        )}
      </div>

      {modalClient && (
        <SetRetainerModal
          client={modalClient}
          existing={byClient.get(modalClient.id)}
          services={services}
          sac={sac}
          sacProblem={sacProblem}
          onSaved={load}
          onClose={() => setModalClient(null)}
        />
      )}
    </div>
  );
}

/** The retainers belong to My practice (POST-A-678), so the door is a Partner's, as it is for Billing Schedules beside them. */
export default function RetainerPage() {
  return <PartnerGuard><Retainers /></PartnerGuard>;
}
