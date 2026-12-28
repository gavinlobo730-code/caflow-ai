"use client";

/**
 * Writing a fee proposal (POST-A-201): one fee, or up to six prices the client chooses one of, each with how often it is charged. What follows an acceptance is said
 * here, before it: the letter's template, and, for a Partner, how the fee is billed once that letter is signed. Every amount is read by the one rupee reader and every
 * rule (how many options, who may set the billing) is the server's.
 */
import { useEffect, useState } from "react";
import { Plus, X } from "lucide-react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { gstPercentTyped, readServices, type PracticeService } from "@/lib/billing/timeInvoice";
import { readSacOptions, type SacOption } from "@/lib/billing/practiceSac";
import { PracticeSacSelect } from "@/components/billing/PracticeSacSelect";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { useClientPicker } from "@/lib/workspace/useClientPicker";
import { HOW_OFTEN, readOffer, type OfferRow } from "@/lib/practice/proposalOffer";

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";
const EMPTY: OfferRow = { name: "", detail: "", fee: "", howOften: "" };

export function NewProposalDialog({ leads, onClose, onSaved }: { leads: { id: string; label: string }[]; onClose: () => void; onSaved: () => void }) {
  const { can } = usePermissions();
  const mayBill = can("billing", "write");
  const { clients } = useClientPicker();
  const { flight } = useSingleFlight();
  const [leadId, setLeadId] = useState(leads[0]?.id ?? "");
  const [clientId, setClientId] = useState("");
  const [title, setTitle] = useState("");
  const [scope, setScope] = useState("");
  const [rows, setRows] = useState<OfferRow[]>([EMPTY]);
  const [days, setDays] = useState("30");
  const [templates, setTemplates] = useState<{ id: string; name: string }[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [bill, setBill] = useState(false);
  const [services, setServices] = useState<PracticeService[]>([]);
  const [codes, setCodes] = useState<readonly SacOption[]>([]);
  const [serviceId, setServiceId] = useState("");
  const [sac, setSac] = useState("");
  const [gst, setGst] = useState("18");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.proposals.letterTemplates().then((r) => { if (live && r.success) setTemplates(r.data?.templates ?? []); })
      .catch((e) => { if (live) setError(failureSentence(e, "The letter templates could not be read.", "read")); });
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!bill) return;
    let live = true;
    Promise.all([api.billing.serviceOptions(), api.billing.sacOptions()]).then(([s, c]) => {
      if (!live) return;
      const list = s.success ? readServices(s.data) : null, read = c.success ? readSacOptions(c.data) : null;
      if (!list || !read) { setError("The practice's services could not be read, so the billing cannot be set out here."); return; }
      setServices(list); setCodes(read.options);
    }).catch((e) => { if (live) setError(failureSentence(e, "The practice's services could not be read.", "read")); });
    return () => { live = false; };
  }, [bill]);

  const several = rows.length > 1;
  const change = (at: number, with_: Partial<OfferRow>) => setRows((all) => all.map((r, i) => (i === at ? { ...r, ...with_ } : r)));

  const save = async () => {
    setError(null);
    if (!title.trim()) { setError("Give the proposal a title."); return; }
    const offer = readOffer(rows);
    if (!offer.ok) { setError(offer.sentence); return; }
    const rate = gstPercentTyped(gst);
    if (bill && (!serviceId || !sac || rate === null)) { setError("To bill it by itself, choose the service, its code (SAC) and the GST rate."); return; }
    try {
      const res = await api.proposals.create({
        lead_id: leadId || null, client_id: leadId ? null : clientId || null, title: title.trim(), description: scope.trim() || null, ...offer.body,
        valid_days: Number(days), letter_template_id: templateId || null,
        billing: bill ? { service_id: serviceId, sac_code: sac, gst_rate: rate ?? 0 } : null,
      });
      if (!res?.success) throw new Error(res?.error || "The proposal could not be saved.");
      onSaved();
    } catch (e) {
      setError(failureSentence(e, "The proposal could not be saved.", "write"));
    }
  };

  return (
    <Modal title="New proposal" onClose={onClose} maxWidthClass="max-w-2xl"
      footer={<div className="flex flex-wrap justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button flight={flight} onClick={() => save()}>Save as a draft</Button></div>}>
      <div className="grid gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="For which lead">
            <select className={BOX} value={leadId} onChange={(e) => setLeadId(e.target.value)}>
              <option value="">No lead: for a client</option>
              {leads.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
            </select>
          </Field>
          {!leadId && (
            <Field label="For which client">
              <ClientLookup clients={clients} value={clientId} onChange={setClientId} ariaLabel="For which client" />
            </Field>
          )}
        </div>
        <Field label="Title" required><input className={BOX} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
        <Field label="What the work covers"><textarea className={BOX} rows={3} value={scope} onChange={(e) => setScope(e.target.value)} /></Field>

        <fieldset className="grid gap-3">
          <legend className="mb-1 text-xs font-semibold text-ps-body">{several ? "The prices the client chooses from" : "The fee"}</legend>
          {rows.map((r, i) => (
            <div key={i} className={several ? "grid gap-2 rounded-lg border border-ps-border bg-ps-bg p-3" : "grid gap-2"}>
              {several && (
                <div className="flex items-end gap-2">
                  <Field label={`Option ${i + 1}`} className="flex-1" size="sm"><input className={BOX} value={r.name} maxLength={120} onChange={(e) => change(i, { name: e.target.value })} /></Field>
                  <button type="button" onClick={() => setRows((all) => all.filter((_, at) => at !== i))} aria-label={`Take out option ${i + 1}`}
                    className="mb-1 rounded p-1.5 text-ps-label hover:bg-white"><X size={14} /></button>
                </div>
              )}
              <div className="grid gap-2 sm:grid-cols-2">
                <Field label="Fee before GST, ₹" size="sm" required>
                  <input className={BOX} inputMode="decimal" value={r.fee} onChange={(e) => change(i, { fee: e.target.value })} />
                </Field>
                <Field label="Charged" size="sm" required>
                  <select className={BOX} value={r.howOften} onChange={(e) => change(i, { howOften: e.target.value })}>
                    <option value="">How often?</option>
                    {HOW_OFTEN.map((h) => <option key={h.value} value={h.value}>{h.label}</option>)}
                  </select>
                </Field>
              </div>
              {several && <Field label="What this one covers" size="sm"><textarea className={BOX} rows={2} value={r.detail} maxLength={2000} onChange={(e) => change(i, { detail: e.target.value })} /></Field>}
            </div>
          ))}
          {rows.length < 6 && (
            <button type="button" onClick={() => setRows((all) => [...all, EMPTY])} className="flex w-fit items-center gap-1 text-xs text-link hover:underline">
              <Plus size={12} /> {several ? "Another option" : "Offer more than one price"}
            </button>
          )}
        </fieldset>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Valid for">
            <select className={BOX} value={days} onChange={(e) => setDays(e.target.value)}>
              {["15", "30", "45", "60", "90"].map((d) => <option key={d} value={d}>{d} days</option>)}
            </select>
          </Field>
          <Field label="Engagement letter from" hint="Drafted when it is accepted, for you to read and send.">
            <select className={BOX} value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
              <option value="">A plain letter</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </Field>
        </div>

        {mayBill && (
          <div className="grid gap-3 rounded-lg border border-ps-border p-3">
            <label className="flex items-start gap-2 text-sm text-ps-body">
              <input type="checkbox" checked={bill} onChange={(e) => setBill(e.target.checked)} className="mt-0.5 h-4 w-4 rounded border-ps-border-strong" />
              <span>Start billing by itself once the letter is signed. It prepares draft invoices in My practice; you still issue each one.</span>
            </label>
            {bill && (
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Service" size="sm" required>
                  <select className={BOX} value={serviceId} onChange={(e) => setServiceId(e.target.value)}>
                    <option value="">Choose a service</option>
                    {services.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                </Field>
                <div>
                  <label htmlFor="proposal-sac" className="mb-1 block text-3xs font-medium text-ps-label">Service code (SAC)</label>
                  <PracticeSacSelect id="proposal-sac" options={codes} value={sac} onChange={setSac} className={BOX} />
                </div>
                <Field label="GST rate, %" size="sm" required><input className={BOX} inputMode="decimal" value={gst} onChange={(e) => setGst(e.target.value)} /></Field>
              </div>
            )}
          </div>
        )}
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
