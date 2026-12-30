"use client";

/**
 * CompliancePanel — the Invoice Hub's GST compliance section (Batch 7). Surfaces
 * the derived GST treatment + place-of-supply validation and drives the IRN and
 * E-Way Bill workflows on top of the EXISTING einvoice / eway-bill record
 * endpoints. Nothing here auto-submits to a government portal: the CA prepares a
 * record, generates the IRN/EWB on the IRP/NIC portal, then records the result —
 * every mutation is an explicit, confirmed action. Accounting/posting untouched.
 */
import { useEffect, useMemo, useState } from "react";
import { ShieldCheck, FileCheck2, Truck, AlertTriangle, QrCode, XCircle } from "lucide-react";
import {
  CancelModal, PrepareEwayModal, PrepareIrnModal, RecordEwayModal, RecordIrnModal,
} from "@/components/invoices/ComplianceForms";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { apiCall, getAuthToken, type InvoiceDetail } from "@/lib/invoices/shared";
import { ewayStart, movementBody, type EwayMovement } from "@/lib/einvoice/ewayMovement";
import { Button } from "@/components/ui/button";
import { usePermissions } from "@/lib/auth/AuthContext";
import {
  gstTreatment, treatmentLabel, validatePlaceOfSupply,
  irnEligibility, ewayEligibility, irnStatus, ewayStatus,
  type ComplianceInvoice, type EInvoiceRecord, type EWayRecord, type GstTreatment,
} from "@/lib/invoices/compliance";
import type { Body } from "@/lib/api/contract";

export function CompliancePanel({
  invoice, clientId, einvoiceRecords, ewayRecords, onChanged, onToast,
}: {
  invoice: InvoiceDetail;
  clientId: string;
  einvoiceRecords: EInvoiceRecord[];
  ewayRecords: EWayRecord[];
  onChanged: () => void;
  onToast: (msg: string, type: "success" | "error") => void;
}) {
  const [modal, setModal] = useState<null | "prepIrn" | "recordIrn" | "prepEway" | "recordEway" | "cancelIrn" | "cancelEway">(null);
  // Recording and cancelling an IRN or an e-way bill ask `gst` `approve` (a Manager or a Partner), and preparing one asks
  // `gst` `compute`; each was drawn to every member and came back refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayRecord = canDo("gst", "approve");
  const mayPrepare = canDo("gst", "compute");
  const [busy, setBusy] = useState(false);
  // The e-invoice and e-way bill walk-throughs (POST-A-739): offered only on a prepared record, and only when the server says
  // the flow is on for this person; the kill switch reaches them through the same probe as every other walk-through.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<null | { flow: "einvoice" | "eway"; recordId: string }>(null);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => { if (!cancelled) setDemoFlows(c.enabled ? c.flows : []); });
    return () => { cancelled = true; };
  }, []);

  const irn = irnStatus(invoice.id, einvoiceRecords);
  const eway = ewayStatus(invoice.id, ewayRecords);

  const compInv: ComplianceInvoice = useMemo(() => ({
    status: invoice.status,
    is_interstate: invoice.is_interstate,
    supply_state_code: invoice.supply_state_code,
    recipient_gstin: invoice.customers?.gstin ?? null,
    // THE INVOICE'S OWN FIELDS, not a hardcoded null and not the e-invoice
    // record's separate vocabulary (SALES-19). `is_reverse_charge` was pinned
    // to null, so the treatment summary said "not reverse charge" on every
    // invoice including the ones that are; and the treatment came only from an
    // IRN record, so an invoice marked zero-rated or SEZ — the fields GSTR-1 is
    // actually built from — showed as "Regular" until somebody prepared one.
    //
    // `invoice.gst_treatment` is DERIVED server-side from supply_type +
    // invoice_type + the IGST charged (apps/api/domain/gst/treatment.py). The
    // e-invoice record's own value is kept as the fallback for the window where
    // this frontend has redeployed ahead of the backend.
    is_reverse_charge: invoice.is_reverse_charge ?? null,
    gst_treatment: invoice.gst_treatment ?? irn.record?.gst_treatment ?? null,
    taxable_amount_paise: invoice.taxable_amount_paise,
    line_hsn_codes: invoice.lines.map((l) => l.hsn_sac),
    // Rule 138's consignment value is measured PER LINE, including the tax and
    // cess charged on it and excluding exempt goods where the invoice carries
    // both (Explanation 2 to Rule 138(1)). `taxable_amount_paise` alone cannot
    // answer it, and comparing it against ₹50,000 advised a ₹56,640 consignment
    // as "usually not required" — see assessEway in lib/invoices/compliance.
    lines: invoice.lines.map((l) => ({
      hsn_sac: l.hsn_sac,
      taxable_amount_paise: l.taxable_amount_paise,
      cgst_paise: l.cgst_paise,
      sgst_paise: l.sgst_paise,
      igst_paise: l.igst_paise,
      gst_rate_bps: l.gst_rate_bps,
    })),
    // What the server decided (apps/api/domain/gst/eway.py, the authority).
    // The browser mirror is only reached where this is absent.
    eway_assessment: invoice.eway_assessment ?? null,
    // The same arrangement for CGST Rule 48(4) (SALES-18).
    // apps/api/domain/gst/irn_scope.py is the authority and answers the
    // TURNOVER limb, which the browser cannot: CGST §2(6) aggregate turnover
    // is recorded per financial year on client_gst_turnover (migration 401)
    // and no screen holds it. The panel used to decline that whole limb with a
    // fixed sentence on every invoice.
    irn_assessment: invoice.irn_assessment ?? null,
    // Rule 48(4)'s threshold has been notified downward six times and it is
    // the DATE OF THE DOCUMENT that decides which governs, so the browser
    // fallback needs it — a 2021 invoice keeps 2021's threshold for ever.
    invoice_date: invoice.invoice_date,
  }), [invoice, irn.record]);

  const treatment = gstTreatment(compInv);
  const posIssues = validatePlaceOfSupply(compInv);
  const irnElig = irnEligibility(compInv, irn.state === "generated");
  const ewayElig = ewayEligibility(compInv, eway.state === "generated");

  // Every compliance mutation is authenticated: run() fetches the bearer token
  // once and threads it into the apiCall (omitting it would 401 at the backend).
  async function run(fn: (token: string) => Promise<void>, okMsg: string) {
    setBusy(true);
    try {
      const token = await getAuthToken();
      await fn(token);
      onToast(okMsg, "success");
      setModal(null);
      onChanged();
    }
    catch (e) { onToast(e instanceof Error ? e.message : "Action failed", "error"); }
    finally { setBusy(false); }
  }

  async function prepareIrn(t: GstTreatment, lut: string) {
    await run(async (token) => {
      const r = await apiCall("/api/einvoice/records", "POST", {
        client_id: clientId, invoice_number: invoice.invoice_no, invoice_date: invoice.invoice_date,
        sales_invoice_id: invoice.id, gst_treatment: t, lut_number: lut.trim() || undefined,
      } satisfies Body<"POST /api/einvoice/records">, token);
      if (!r.success) throw new Error(r.error ?? "Could not prepare the IRN record");
    }, "IRN record prepared — generate it on the IRP portal, then record it");
  }
  async function recordIrn(f: { irn: string; ack_number: string; ack_date: string; qr_data: string }) {
    const id = irn.record?.id;
    if (!id) return;
    await run(async (token) => {
      const r = await apiCall(`/api/einvoice/records/${id}/irn-generated`, "POST", {
        irn: f.irn.trim(), ack_number: f.ack_number.trim(), ack_date: f.ack_date, qr_data: f.qr_data.trim() || undefined,
      } satisfies Body<"POST /api/einvoice/records/{record_id}/irn-generated">, token);
      if (!r.success) throw new Error(r.error ?? "Could not record the IRN");
    }, `IRN ${f.irn.trim()} recorded`);
  }
  async function cancelIrn(reason: string) {
    const id = irn.record?.id;
    if (!id) return;
    await run(async (token) => {
      const r = await apiCall(`/api/einvoice/records/${id}/cancel`, "POST", { cancellation_reason: reason } satisfies Body<"POST /api/einvoice/records/{record_id}/cancel">, token);
      if (!r.success) throw new Error(r.error ?? "Could not cancel the IRN");
    }, "IRN cancellation recorded");
  }

  async function prepareEway(f: EwayMovement) {
    await run(async (token) => {
      const r = await apiCall("/api/eway-bill/records", "POST", {
        client_id: clientId, invoice_number: invoice.invoice_no, sales_invoice_id: invoice.id,
        taxable_value_paise: invoice.taxable_amount_paise, ...movementBody(f, "Goods per invoice"),
      } satisfies Body<"POST /api/eway-bill/records">, token);
      if (!r.success) throw new Error(r.error ?? "Could not prepare the E-Way Bill record");
    }, "E-Way Bill record prepared — generate it on the NIC portal, then record it");
  }
  async function recordEway(f: { ewb_number: string; ewb_date: string; ewb_valid_upto: string }) {
    const id = eway.record?.id;
    if (!id) return;
    await run(async (token) => {
      const r = await apiCall(`/api/eway-bill/records/${id}/generated`, "POST", {
        ewb_number: f.ewb_number.trim(), ewb_date: f.ewb_date, ewb_valid_upto: f.ewb_valid_upto,
      } satisfies Body<"POST /api/eway-bill/records/{record_id}/generated">, token);
      if (!r.success) throw new Error(r.error ?? "Could not record the E-Way Bill");
    }, `E-Way Bill ${f.ewb_number.trim()} recorded`);
  }
  async function cancelEway(reason: string) {
    const id = eway.record?.id;
    if (!id) return;
    await run(async (token) => {
      const r = await apiCall(`/api/eway-bill/records/${id}/cancel`, "POST", { cancellation_reason: reason } satisfies Body<"POST /api/eway-bill/records/{record_id}/cancel">, token);
      if (!r.success) throw new Error(r.error ?? "Could not cancel the E-Way Bill");
    }, "E-Way Bill cancellation recorded");
  }

  const recipientGstin = invoice.customers?.gstin ?? null;

  return (
    <section className="space-y-3">
      <h4 className="text-xs font-semibold text-ps-body flex items-center gap-1.5"><ShieldCheck size={13} /> Compliance</h4>

      {/* GST treatment + place of supply */}
      <div className="rounded-lg border border-ps-border p-3 space-y-2">
        <Row label="GST treatment" value={treatment.label} />
        <Row label="Recipient GSTIN" value={recipientGstin || "Unregistered (B2C)"} mono={!!recipientGstin} />
        <Row label="Place of supply" value={invoice.supply_state_code || "—"} />
        {posIssues.map((i, k) => (
          <p key={k} className={`text-2xs flex items-start gap-1 ${i.severity === "error" ? "text-state-problem" : "text-state-attention"}`}>
            <AlertTriangle size={11} className="mt-0.5 flex-shrink-0" /> {i.message}
          </p>
        ))}
      </div>

      {/* IRN */}
      <ComplianceCard
        icon={<FileCheck2 size={13} />}
        title="e-Invoice (IRN)"
        state={irn.state}
      >
        {irn.state === "generated" ? (
          <div className="space-y-2">
            <Row label="IRN" value={irn.irn ?? "—"} mono />
            {irn.record?.ack_number && <Row label="Ack no." value={irn.record.ack_number} mono />}
            {irn.qrData && (
              <div className="rounded bg-ps-bg border border-ps-border p-2">
                <p className="text-3xs text-ps-hint flex items-center gap-1 mb-1"><QrCode size={11} /> Signed QR payload</p>
                <p className="text-3xs font-mono text-ps-label break-all max-h-16 overflow-y-auto">{irn.qrData}</p>
              </div>
            )}
            {mayRecord && (
              <button onClick={() => setModal("cancelIrn")} className="text-2xs text-state-problem hover:underline inline-flex items-center gap-1"><XCircle size={11} /> Cancel IRN</button>
            )}
          </div>
        ) : irn.state === "cancelled" ? (
          <p className="text-2xs text-ps-hint">IRN cancelled{irn.record?.cancellation_reason ? ` — ${irn.record.cancellation_reason}` : ""}.</p>
        ) : irn.state === "draft" ? (
          <div className="space-y-2">
            <p className="text-2xs text-ps-label">Record prepared ({irn.record?.gst_treatment ? treatmentLabel(irn.record.gst_treatment) : "regular"}). Generate the IRN on the IRP portal, then record it.</p>
            {/* A record stored BEFORE the write door started reconciling the two
                can still contradict its own invoice (SALES-19), and the two
                labels then sat on this screen side by side with nothing saying
                which was which. New records cannot: the endpoint refuses a
                disagreement. */}
            {irn.record?.gst_treatment && invoice.gst_treatment
              && irn.record.gst_treatment !== invoice.gst_treatment && (
              <p className="text-2xs text-state-attention flex items-start gap-1">
                <AlertTriangle size={11} className="mt-0.5 flex-shrink-0" />
                This record says {treatmentLabel(irn.record.gst_treatment)}; the invoice reads{" "}
                {treatmentLabel(invoice.gst_treatment)}. The invoice is what the GSTR-1 is
                built from — correct one of them before keying the IRP.
              </p>
            )}
            {mayRecord ? (
              <PrimaryBtn onClick={() => setModal("recordIrn")}>Record IRN</PrimaryBtn>
            ) : permissionsRead ? (
              <p className="text-2xs text-ps-label">Recording the IRN once it is generated needs permission to approve GST returns, so the button is not shown to you.</p>
            ) : null}
            {demoFlows.includes("einvoice") && irn.record?.id && (
              <DemoBtn onClick={() => setDemo({ flow: "einvoice", recordId: irn.record!.id })} />
            )}
          </div>
        ) : (
          <EligibilityBlock elig={irnElig} actionLabel="Prepare IRN" onAction={() => setModal("prepIrn")} canAct={mayPrepare} permissionsRead={permissionsRead} />
        )}
        <IrpFindings
          findings={invoice.irn_assessment?.irp_findings ?? []}
          state={irn.state}
        />
      </ComplianceCard>

      {/* E-Way Bill */}
      <ComplianceCard
        icon={<Truck size={13} />}
        title="E-Way Bill"
        state={eway.state}
      >
        {eway.state === "generated" ? (
          <div className="space-y-2">
            <Row label="EWB no." value={eway.ewbNumber ?? "—"} mono />
            {eway.validUpto && <Row label="Valid upto" value={eway.validUpto} />}
            {mayRecord && (
              <button onClick={() => setModal("cancelEway")} className="text-2xs text-state-problem hover:underline inline-flex items-center gap-1"><XCircle size={11} /> Cancel E-Way Bill</button>
            )}
          </div>
        ) : eway.state === "cancelled" ? (
          <p className="text-2xs text-ps-hint">E-Way Bill cancelled{eway.record?.cancellation_reason ? ` — ${eway.record.cancellation_reason}` : ""}.</p>
        ) : eway.state === "draft" ? (
          <div className="space-y-2">
            <p className="text-2xs text-ps-label">Record prepared. Generate the E-Way Bill on the NIC portal, then record it.</p>
            {mayRecord ? (
              <PrimaryBtn onClick={() => setModal("recordEway")}>Record E-Way Bill</PrimaryBtn>
            ) : permissionsRead ? (
              <p className="text-2xs text-ps-label">Recording the e-way bill once it is generated needs permission to approve GST returns, so the button is not shown to you.</p>
            ) : null}
            {demoFlows.includes("eway") && eway.record?.id && (
              <DemoBtn onClick={() => setDemo({ flow: "eway", recordId: eway.record!.id })} />
            )}
          </div>
        ) : (
          <EligibilityBlock elig={ewayElig} actionLabel="Prepare E-Way Bill" onAction={() => setModal("prepEway")} canAct={mayPrepare} permissionsRead={permissionsRead} />
        )}
      </ComplianceCard>

      {demo && (
        <FilingDemoWizard flow={demo.flow} clientId={clientId} refData={{ record_id: demo.recordId }} onClose={() => setDemo(null)} />
      )}
      {modal === "prepIrn" && (
        <PrepareIrnModal
          busy={busy}
          /* The INVOICE's own treatment, not the picker's old "regular"
             default (SALES-19). `invoice.gst_treatment` is derived server-side
             from supply_type + invoice_type + the IGST charged, which is what
             GSTR-1 is built from, and the create endpoint now REFUSES a record
             that contradicts it — so a free choice here would be an invitation
             to a 422. Null only in the window where this frontend has
             redeployed ahead of the backend; the picker is editable then. */
          derived={invoice.gst_treatment ?? null}
          onClose={() => setModal(null)}
          onSubmit={prepareIrn}
        />
      )}
      {modal === "recordIrn" && <RecordIrnModal busy={busy} onClose={() => setModal(null)} onSubmit={recordIrn} />}
      {modal === "cancelIrn" && <CancelModal title="Cancel IRN" busy={busy} onClose={() => setModal(null)} onSubmit={cancelIrn} note="Cancel the IRN on the IRP portal first, then record it here." />}
      {modal === "prepEway" && <PrepareEwayModal busy={busy} what="invoice" taxablePaise={invoice.taxable_amount_paise} start={ewayStart(invoice)} onClose={() => setModal(null)} onSubmit={prepareEway} />}
      {modal === "recordEway" && <RecordEwayModal busy={busy} recordId={eway.record?.id ?? ""} onClose={() => setModal(null)} onSubmit={recordEway} />}
      {modal === "cancelEway" && <CancelModal title="Cancel E-Way Bill" busy={busy} onClose={() => setModal(null)} onSubmit={cancelEway} note="Cancel the E-Way Bill on the NIC portal first, then record it here." />}
    </section>
  );
}

// ── Presentational bits ───────────────────────────────────────────────────────
function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <span className="text-2xs text-ps-hint flex-shrink-0">{label}</span>
      <span className={`text-2xs min-w-0 text-ps-body text-right ${mono ? "font-mono break-all" : "break-words"}`}>{value}</span>
    </div>
  );
}

const STATE_BADGE: Record<string, string> = {
  none: "bg-ps-muted text-ps-label",
  draft: "bg-state-attention-surface text-state-attention",
  generated: "bg-state-ready-surface text-state-ready",
  cancelled: "bg-state-done-surface text-state-done",
};

function ComplianceCard({ icon, title, state, children }: { icon: React.ReactNode; title: string; state: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-ps-border p-3 space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-2xs font-semibold text-ps-body flex items-center gap-1.5">{icon} {title}</span>
        <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${STATE_BADGE[state] ?? STATE_BADGE.none}`}>
          {state === "none" ? "Not started" : state}
        </span>
      </div>
      {children}
    </div>
  );
}

/** The blockers and warnings are information and are shown to everyone who can open the card; only the button is for someone who
 *  may prepare the record (`gst` `compute`), and a member who may not is told so in a sentence (POST-A-455). */
function EligibilityBlock({ elig, actionLabel, onAction, canAct, permissionsRead }: {
  elig: { eligible: boolean; blockers: string[]; warnings: string[] }; actionLabel: string; onAction: () => unknown;
  canAct: boolean; permissionsRead: boolean;
}) {
  return (
    <div className="space-y-2">
      {elig.blockers.map((b, i) => (
        <p key={`b${i}`} className="text-2xs text-state-problem flex items-start gap-1"><XCircle size={11} className="mt-0.5 flex-shrink-0" /> {b}</p>
      ))}
      {elig.warnings.map((w, i) => (
        <p key={`w${i}`} className="text-2xs text-state-attention flex items-start gap-1"><AlertTriangle size={11} className="mt-0.5 flex-shrink-0" /> {w}</p>
      ))}
      {canAct && (
        <PrimaryBtn disabled={!elig.eligible} onClick={onAction}>{actionLabel}</PrimaryBtn>
      )}
      {!canAct && permissionsRead && (
        <p className="text-2xs text-ps-label">Preparing this record needs permission to compute GST returns, so the button is not shown to you.</p>
      )}
    </div>
  );
}

/** A Button and not a raw <button>: it is handed its caller's click, and `onClick` is typed `() => unknown` so a
 *  caller's promise reaches the repeat-click guard (frontend_ux-09). */
/** The walk-through's own button: the same words and look as on the GST returns, and never the primary action. */
function DemoBtn({ onClick }: { onClick: () => unknown }) {
  return (
    <Button
      variant="plain"
      size="none"
      onClick={onClick}
      className="ml-2 inline-flex items-center px-2.5 py-1 border border-state-attention-border text-state-attention hover:bg-state-attention-hover text-2xs font-medium rounded-md transition-colors"
    >
      Walk through the portal (demo)
    </Button>
  );
}

function PrimaryBtn({ children, onClick, disabled }: { children: React.ReactNode; onClick: () => unknown; disabled?: boolean }) {
  return (
    <Button variant="plain" size="none" spinner={false} onClick={onClick} disabled={disabled}
      className="text-xs px-3 py-1.5 rounded-lg bg-gold text-brand-dark hover:bg-gold-hover disabled:opacity-40 disabled:cursor-not-allowed inline-flex items-center gap-1">
      {children}
    </Button>
  );
}

/** WHAT THE PORTAL WOULD REFUSE, WHICH IS NOT WHAT THE ACT DISALLOWS (GST-32).
 *
 *  CGST Rule 46(b) permits an invoice number like `0001`; the IRP's published
 *  `Document_Num` expression takes a first character of a letter or 1-9 only,
 *  so the portal rejects it — and `sales_numbering_service` suggests exactly
 *  that number to a firm with an empty prefix. The invoice is lawful either
 *  way, so this WARNS and never blocks the Prepare button.
 *
 *  `domain/gst/irp_validations.py` decides all of it and this renders what it
 *  sent: there is no browser mirror, because whether a portal accepts a value
 *  is a fact about the portal rather than about the invoice.
 *
 *  NOT SHOWN ONCE THE IRN EXISTS. A generated or cancelled record means the
 *  portal has already answered, so repeating a prediction of what it would
 *  have said is noise on the one document that settles it. */
function IrpFindings({ findings, state }: {
  findings: { field: string; value: string; reason: string; source: string }[];
  state: string;
}) {
  if (!findings.length || state === "generated" || state === "cancelled") return null;
  return (
    <div className="mt-2 rounded bg-state-attention-surface border border-state-attention-border p-2 space-y-1.5">
      <p className="text-3xs font-semibold text-ps-ink flex items-center gap-1">
        <AlertTriangle size={11} /> The e-invoice portal will refuse this as it stands
      </p>
      {findings.map((f, i) => (
        <p key={i} className="text-2xs text-state-attention">
          <span className="font-mono text-3xs mr-1">{f.field}</span>
          {f.value && <span className="font-mono text-3xs mr-1">&ldquo;{f.value}&rdquo;</span>}
          {f.reason}
        </p>
      ))}
    </div>
  );
}

