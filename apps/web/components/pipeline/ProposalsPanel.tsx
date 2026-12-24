"use client";

/**
 * Fee proposals on the Pipeline (POST-A-201): the firm writes a proposal for a lead, makes the link the client accepts it through,
 * and sees what became of it. The link is shown once, in the answer that made it: the server keeps only its hash, so it cannot be
 * shown again, and making a new one stops the earlier link working. The amount is read by the one rupee reader; the validity is a
 * number of days the server turns into the Indian day.
 */
import { useCallback, useEffect, useState } from "react";
import { Copy, Link2, Plus } from "lucide-react";
import { api, type Proposal } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { Field } from "@/components/ui/field";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatDate } from "@/lib/dates/format";
import { usePermissions } from "@/lib/auth/AuthContext";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { statusWords } from "@/lib/text/statusWords";

const STATUS_CLASS: Record<Proposal["status"], string> = {
  Draft: "bg-ps-muted text-ps-label",
  Sent: "bg-ps-muted text-ps-body",
  Accepted: "bg-state-ready-surface text-state-ready",
  Rejected: "bg-state-problem-surface text-state-problem",
  Expired: "bg-state-attention-surface text-state-attention",
};

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";

export function ProposalsPanel({ leads }: { leads: { id: string; label: string }[] }) {
  const { can } = usePermissions();
  const mayWrite = can("client", "write");
  const [rows, setRows] = useState<Proposal[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [shownLink, setShownLink] = useState<{ id: string; link: string | null; note: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.proposals.list();
      if (res && res.success === false) throw new Error(res.error || "The proposals could not be read.");
      setRows(arrayOrEmpty<Proposal>(res?.data));
      setError(null);
    } catch (e) {
      setRows([]);
      setError(e instanceof Error ? e.message : "The proposals could not be read.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const makeLink = async (p: Proposal) => {
    setError(null);
    try {
      const res = await api.proposals.makeLink(p.id);
      if (!res?.success || !res.data) throw new Error(res?.error || "The link could not be made.");
      setShownLink({ id: p.id, link: res.data.link, note: res.data.note });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The link could not be made.");
    }
  };

  const leadName = (id: string | null) => leads.find((l) => l.id === id)?.label ?? null;

  return (
    <section className="rounded-xl border border-ps-border bg-white shadow-sm" data-proposals="">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ps-border px-4 py-3">
        <div>
          <p className="text-sm font-semibold text-ps-ink">Proposals</p>
          <p className="text-xs text-ps-label">A fee proposal goes to the client as a link they accept or decline once.</p>
        </div>
        {mayWrite && (
          <Button size="sm" onClick={() => setCreating(true)} className="gap-1.5"><Plus size={14} /> New proposal</Button>
        )}
      </div>
      {error && <div className="px-4 pt-3"><Callout tone="problem">{error}</Callout></div>}
      {shownLink && (
        <div className="m-4 rounded-lg border border-ps-border bg-ps-bg p-3" role="status">
          {shownLink.link ? (
            <>
              <p className="text-xs font-semibold text-ps-body">The link for the client</p>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <code className="min-w-0 flex-1 break-all rounded bg-white px-2 py-1 text-xs text-ps-ink">{shownLink.link}</code>
                <Button size="sm" variant="outline" className="gap-1"
                  onClick={() => navigator.clipboard.writeText(shownLink.link ?? "").catch((e) => setError(e instanceof Error ? e.message : "The link could not be copied; select it and copy it by hand."))}>
                  <Copy size={12} /> Copy
                </Button>
              </div>
            </>
          ) : null}
          <p className="mt-1 text-xs text-ps-label">{shownLink.note}</p>
          <button onClick={() => setShownLink(null)} className="mt-1 text-xs text-link hover:underline">I have copied it</button>
        </div>
      )}
      {rows === null ? (
        <LoadingRegion label="Reading the proposals" className="px-4 py-6"><SkeletonText lines={3} /></LoadingRegion>
      ) : rows.length === 0 ? (
        <p className="px-4 py-6 text-sm text-ps-hint">Proposals the firm writes are listed here with what became of each.</p>
      ) : (
        <ul className="divide-y divide-ps-border">
          {rows.map((p) => (
            <li key={p.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-sm font-medium text-ps-ink">{p.title}</p>
                <p className="text-xs text-ps-label">
                  {[p.proposal_no, leadName(p.lead_id), formatPaise(p.fee_paise ?? p.total_value_paise ?? 0),
                    p.valid_until ? `valid until ${formatDate(p.valid_until)}` : null].filter(Boolean).join(" · ")}
                </p>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-3xs font-semibold ${STATUS_CLASS[p.status] ?? STATUS_CLASS.Draft}`}>{statusWords(p.status)}</span>
                  {p.status === "Sent" && <span className="text-3xs text-ps-hint">{p.viewed_at ? "Opened by the client" : "Not opened yet"}</span>}
                  {p.status === "Accepted" && p.accepted_by_name && <span className="text-3xs text-ps-hint">Accepted by {p.accepted_by_name}</span>}
                </div>
              </div>
              {mayWrite && (p.status === "Draft" || p.status === "Sent") && (
                <Button size="sm" variant="outline" className="gap-1" onClick={() => makeLink(p)}>
                  <Link2 size={12} /> {p.status === "Draft" ? "Make the link" : "Make a new link"}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {creating && <NewProposalDialog leads={leads} onClose={() => setCreating(false)} onSaved={() => { setCreating(false); load(); }} />}
    </section>
  );
}

function NewProposalDialog({ leads, onClose, onSaved }: { leads: { id: string; label: string }[]; onClose: () => void; onSaved: () => void }) {
  const [leadId, setLeadId] = useState(leads[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [scope, setScope] = useState("");
  const [fee, setFee] = useState("");
  const [days, setDays] = useState("30");
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setError(null);
    if (!title.trim()) { setError("Give the proposal a title."); return; }
    const feePaise = paiseFromRupeeInput(fee);
    if (feePaise === null || feePaise <= 0) { setError("Type the fee as an amount in rupees."); return; }
    try {
      const res = await api.proposals.create({ lead_id: leadId || null, title: title.trim(), description: scope.trim() || null,
        total_value_paise: feePaise, valid_days: Number(days) });
      if (!res?.success) throw new Error(res?.error || "The proposal could not be saved.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The proposal could not be saved.");
    }
  };

  return (
    <Modal title="New proposal" onClose={onClose} maxWidthClass="max-w-lg"
      footer={<div className="flex flex-wrap justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={() => save()}>Save as a draft</Button></div>}>
      <div className="grid gap-4">
        <Field label="For which lead">
          <select className={BOX} value={leadId} onChange={(e) => setLeadId(e.target.value)}>
            <option value="">No lead</option>
            {leads.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
          </select>
        </Field>
        <Field label="Title" required>
          <input className={BOX} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} />
        </Field>
        <Field label="What the work covers">
          <textarea className={BOX} rows={4} value={scope} onChange={(e) => setScope(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Fee, ₹" required>
            <input className={BOX} inputMode="decimal" value={fee} onChange={(e) => setFee(e.target.value)} />
          </Field>
          <Field label="Valid for">
            <select className={BOX} value={days} onChange={(e) => setDays(e.target.value)}>
              {["15", "30", "45", "60", "90"].map((d) => <option key={d} value={d}>{d} days</option>)}
            </select>
          </Field>
        </div>
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
