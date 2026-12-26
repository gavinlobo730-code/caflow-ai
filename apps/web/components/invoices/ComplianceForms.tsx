"use client";

/**
 * The forms that prepare, record and cancel an IRN or an e-way bill record. The invoice's compliance panel opens all of them and a
 * delivery challan opens the e-way ones (POST-A-439), so they live here once. Each hands back what was typed; the screen that opened it
 * sends it. Nothing here reaches a portal: # CA REVIEW REQUIRED — recorded, not submitted.
 */
import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { Modal as ModalShell } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { apiGet, getAuthToken, fmt } from "@/lib/invoices/shared";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { CHALLAN_SUB_TYPES, OTHERS, type EwayMovement } from "@/lib/einvoice/ewayMovement";
import { treatmentLabel, type GstTreatment } from "@/lib/invoices/compliance";

const TREATMENTS: GstTreatment[] = [
  "regular", "export_with_payment", "export_without_payment",
  "sez_with_payment", "sez_without_payment", "deemed_export",
];
const WITHOUT_PAYMENT = new Set<GstTreatment>(["export_without_payment", "sez_without_payment"]);

const inputCls = "w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand";

function Actions({ onClose, onSubmit, busy, label, disabled }: { onClose: () => void; onSubmit: () => unknown; busy: boolean; label: string; disabled?: boolean }) {
  return (
    <div className="flex justify-end gap-2 pt-1">
      <button onClick={onClose} disabled={busy} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
      <Button variant="plain" size="none" spinner={false} onClick={onSubmit} disabled={busy || disabled} className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-1.5">
        {busy && <Loader2 size={12} className="animate-spin" />} {label}
      </Button>
    </div>
  );
}
// A label that WRAPS its control names it. It is called `Field` because that is the name the form-control ratchet (scripts/formControlNames.ts)
// recognises for a same-file helper whose body puts {children} inside a <label>.
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block space-y-1"><span className="block text-xs font-medium text-ps-label">{label}</span>{children}</label>;
}

export function PrepareIrnModal({ busy, derived, onClose, onSubmit }: { busy: boolean; derived: GstTreatment | null; onClose: () => void; onSubmit: (t: GstTreatment, lut: string) => void }) {
  const [t, setT] = useState<GstTreatment>(derived ?? "regular");
  const [lut, setLut] = useState("");
  return (
    <ModalShell title="Prepare IRN" note="This only creates the record. You generate the IRN on the IRP portal — nothing is auto-submitted." onClose={onClose}>
      <Field label="GST treatment">
        {derived ? (
          <>
            <p className="px-3 py-1.5 text-xs border border-ps-border rounded-lg bg-ps-bg text-ps-body">{treatmentLabel(derived)}</p>
            <p className="text-3xs text-ps-hint">
              Read from this invoice&apos;s own supply type and invoice type — the fields the
              GSTR-1 is built from. To change it, correct the invoice.
            </p>
          </>
        ) : (
          <select value={t} onChange={(e) => setT(e.target.value as GstTreatment)} className={inputCls}>
            {TREATMENTS.map((x) => <option key={x} value={x}>{treatmentLabel(x)}</option>)}
          </select>
        )}
      </Field>
      {WITHOUT_PAYMENT.has(t) && (
        <Field label="LUT / Bond number"><input value={lut} onChange={(e) => setLut(e.target.value)} placeholder="LUT/2026/001" className={inputCls} /></Field>
      )}
      <Actions onClose={onClose} onSubmit={() => onSubmit(t, lut)} busy={busy} label="Prepare record" />
    </ModalShell>
  );
}

export function RecordIrnModal({ busy, onClose, onSubmit }: { busy: boolean; onClose: () => void; onSubmit: (f: { irn: string; ack_number: string; ack_date: string; qr_data: string }) => unknown }) {
  // India's day, which is the one the acknowledgement date is bounded by (see RecordEwayModal).
  const today = todayIstISO();
  const [irn, setIrn] = useState(""); const [ack, setAck] = useState(""); const [date, setDate] = useState(today); const [qr, setQr] = useState("");
  const ok = irn.trim().length > 0 && ack.trim().length > 0;
  // The acknowledgement date is printed on the invoice and dates the IRN in its timeline: text that is not a date read as blank and went to the
  // server as an empty date. It is refused in the date's own sentence, with Record left live so it is spoken and not a button gone dead
  // (frontend_ux-19). The 30-day reporting clock is NOT read from it: that runs from the invoice's own date.
  const dates = useDateProblems();
  // A cleared box reports "empty", not a problem, and the server takes the blank into a timestamp column: it is refused here in a sentence too.
  const problem = dates.first ?? (date ? null : "Acknowledgement date: enter the date from the IRP portal.");
  const refusal = useDateRefusal(problem);
  return (
    <ModalShell title="Record IRN" note="Enter the IRN details from the IRP portal (# CA REVIEW REQUIRED — recorded, not submitted)." onClose={onClose}>
      <Field label="IRN"><input value={irn} onChange={(e) => setIrn(e.target.value)} placeholder="64-char IRN" className={inputCls} /></Field>
      <Field label="Acknowledgement no."><input value={ack} onChange={(e) => setAck(e.target.value)} className={inputCls} /></Field>
      <Field label="Acknowledgement date"><DateInput aria-label="Acknowledgement date" notAfter={todayIstISO()} value={date} onChange={setDate} onStateChange={dates.watch("ack", "Acknowledgement date", { afterMax: true })} className={inputCls} /></Field>
      <Field label="Signed QR payload (optional)"><textarea value={qr} onChange={(e) => setQr(e.target.value)} rows={2} className={inputCls} /></Field>
      {refusal.shown && <p role="alert" className="text-xs text-state-problem">{refusal.shown}</p>}
      {/* The write's promise is handed back so the shared Button holds a second click while it runs. */}
      <Actions onClose={onClose} onSubmit={() => {
        if (!ok) return;
        if (problem) { refusal.refuse(); return; }
        refusal.clear();
        return onSubmit({ irn, ack_number: ack, ack_date: date, qr_data: qr });
      }} busy={busy} disabled={!ok} label="Record IRN" />
    </ModalShell>
  );
}

/** The e-way bill form: a new draft, or one being completed (`title` and `label` say which). `what` is the document the goods move on: an invoice, or a
 *  Rule 55 delivery challan (POST-A-439). Only the two States are required here. The rest decides how long the bill is valid and whether it can go in the
 *  portal's upload file, and what is still missing for that is the server's answer when the file is made (POST-B-116). */
export function PrepareEwayModal({ busy, what, taxablePaise, start, title = "Prepare E-Way Bill", label = "Prepare record", error, onClose, onSubmit }: {
  busy: boolean; what: "invoice" | "challan"; taxablePaise: number; start: EwayMovement; title?: string; label?: string; error?: string | null; onClose: () => void;
  onSubmit: (f: EwayMovement) => unknown;
}) {
  const [f, setF] = useState<EwayMovement>(start);
  const set = (key: keyof EwayMovement) => (e: { target: { value: string } }) => setF((was) => ({ ...was, [key]: e.target.value }));
  const box = (key: keyof EwayMovement, name: string, extra: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Field label={name}><input value={f[key]} onChange={set(key)} className={inputCls} {...extra} /></Field>
  );
  const [elsewhere, setElsewhere] = useState(Boolean(start.dispatch_address || start.dispatch_place || start.dispatch_pincode
    || start.ship_to_address || start.ship_to_place || start.ship_to_pincode));
  const dates = useDateProblems();
  const refusal = useDateRefusal(dates.first);
  const ok = Boolean(f.dispatch_from.trim() && f.ship_to.trim());
  const byRoad = f.transport_mode === "road" || f.transport_mode === "ship";
  return (
    <ModalShell title={title} note={`${what === "invoice" ? "Taxable value" : "Value on the challan"} ${fmt(taxablePaise)}. This keeps a record here; the e-way bill is made on the NIC portal.`} onClose={onClose}>
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        {box("dispatch_from", "Dispatch from (state)", { placeholder: "27" })}
        {box("ship_to", "Ship to (state)", { placeholder: "29" })}
      </div>
      {box("goods_description", "Goods description", { placeholder: `Goods per ${what}` })}
      {box("hsn_code", "HSN (optional)")}
      <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
        <Field label="Distance (km)">
          <input value={f.distance_km} inputMode="numeric" placeholder="e.g. 480" className={inputCls}
            onChange={(e) => setF((was) => ({ ...was, distance_km: e.target.value.replace(/[^0-9]/g, "") }))} />
        </Field>
        <Field label="Vehicle type">
          <select value={f.vehicle_type} onChange={set("vehicle_type")} className={inputCls}>
            <option value="regular">Regular</option>
            <option value="over_dimensional">Over Dimensional Cargo</option>
          </select>
        </Field>
        <Field label="Transport mode">
          <select value={f.transport_mode} onChange={set("transport_mode")} className={inputCls}>
            <option value="road">Road</option>
            <option value="rail">Rail</option>
            <option value="air">Air</option>
            <option value="ship">Ship</option>
          </select>
        </Field>
      </div>
      <p className="text-3xs text-ps-hint">
        Distance decides how long the bill is valid — one day per 200 km, or per 20 km
        for Over Dimensional Cargo (CGST Rule 138(10)). Leave it blank and the expiry
        has to be read off the portal.
      </p>
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        {byRoad && box("vehicle_number", "Vehicle number", { placeholder: "MH12AB1234" })}
        <Field label="Transport date">
          <DateInput aria-label="Transport date" notAfter={todayIstISO()} value={f.transport_doc_date}
            onChange={(v) => setF((was) => ({ ...was, transport_doc_date: v }))}
            onStateChange={dates.watch("transport", "Transport date", { afterMax: true })} className={inputCls} />
        </Field>
        {box("transport_doc_no", "Transport document no.", { placeholder: "Lorry, railway or airway receipt" })}
        {box("transporter_name", "Transporter's name")}
        {box("transporter_id", "Transporter's ID", { placeholder: "GSTIN or TRANSIN" })}
      </div>
      {what === "challan" && (
        <Field label="Why the goods move, in the portal's list">
          <select value={f.sub_supply_type} onChange={set("sub_supply_type")} className={inputCls}>
            <option value="">As the challan&apos;s own reason</option>
            {CHALLAN_SUB_TYPES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </Field>
      )}
      {what === "challan" && f.sub_supply_type === OTHERS && box("sub_supply_desc", "The reason, in words", { maxLength: 100 })}
      <label className="flex items-center gap-2 text-xs text-ps-body">
        <input type="checkbox" checked={elsewhere} onChange={(e) => {
          setElsewhere(e.target.checked);
          if (!e.target.checked) setF((was) => ({ ...was, dispatch_address: "", dispatch_place: "", dispatch_pincode: "", ship_to_address: "", ship_to_place: "", ship_to_pincode: "" }));
        }} />
        The goods leave from, or go to, an address that is not on the {what}
      </label>
      {elsewhere && (["dispatch", "ship_to"] as const).map((side) => (
        <div key={side} className="space-y-2">
          <p className="text-3xs text-ps-hint">{side === "dispatch"
            ? "Where they leave from. Leave these blank if it is the client's own address."
            : `Where they go. Leave these blank if it is the address on the ${what}. For an export, give the port's.`}</p>
          <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
            {box(`${side}_address`, "Address", { "aria-label": side === "dispatch" ? "Dispatch address" : "Ship to address" })}
            {box(`${side}_place`, "Town or city", { "aria-label": side === "dispatch" ? "Dispatch town or city" : "Ship to town or city" })}
            {box(`${side}_pincode`, "Pincode", { "aria-label": side === "dispatch" ? "Dispatch pincode" : "Ship to pincode", inputMode: "numeric", maxLength: 6 })}
          </div>
        </div>
      ))}
      {(refusal.shown || error) && <p role="alert" className="text-xs text-state-problem">{refusal.shown || error}</p>}
      <Actions onClose={onClose} onSubmit={() => {
        if (!ok) return;
        if (dates.first) { refusal.refuse(); return; }
        refusal.clear();
        return onSubmit(f);
      }} busy={busy} disabled={!ok} label={label} />
    </ModalShell>
  );
}

export function RecordEwayModal({ busy, recordId, onClose, onSubmit }: { busy: boolean; recordId: string; onClose: () => void; onSubmit: (f: { ewb_number: string; ewb_date: string; ewb_valid_upto: string }) => unknown }) {
  // India's day, which is the one the bill's own date is bounded by: a browser a few hours ahead of India is already on the next day, and the box
  // would open on a date it refuses.
  const today = todayIstISO();
  const [num, setNum] = useState(""); const [date, setDate] = useState(today); const [valid, setValid] = useState(today);
  // WHAT RULE 138(10) SAYS THIS BILL IS VALID UNTIL, from the distance recorded
  // when the record was prepared. "Valid upto" used to default to TODAY, which
  // is wrong for every bill that has ever existed — a bill is valid for at
  // least one day past its date — so the CA re-keyed the portal's date into a
  // box whose default was a trap (SALES-28).
  //
  // The server computes it; this renders it. It is a PRE-FILL and a
  // cross-check, never a substitute: the portal is authoritative, and the
  // `source`/`caveat` strings say so at the point of display.
  const [computed, setComputed] = useState<{ valid_upto: string | null; days: number | null;
    slab_km: number | null; source: string | null; caveat: string | null; gap: string | null } | null>(null);
  const [validTouched, setValidTouched] = useState(false);
  // Both dates go to the server and the first one is what the validity above is worked out from: unreadable text is refused in the date's
  // own sentence instead of recording a bill with an empty date or a valid-upto the CA did not type (frontend_ux-19).
  const dates = useDateProblems();
  // Both dates are required by the server, which takes a blank into a timestamp column; a cleared box is refused here in a sentence too.
  const problem = dates.first
    ?? (!date ? "EWB date: enter the date from the NIC portal." : !valid ? "Valid upto: enter the date from the NIC portal." : null);
  const refusal = useDateRefusal(problem);
  useEffect(() => {
    if (!recordId || !date) return;
    let cancelled = false;
    (async () => {
      try {
        const token = await getAuthToken();
        const r = await apiGet(`/api/eway-bill/records/${recordId}/validity?ewb_date=${encodeURIComponent(date)}`, token);
        if (cancelled || !r.success) return;
        const d = r.data as NonNullable<typeof computed>;
        setComputed(d);
        if (d.valid_upto && !validTouched) setValid(d.valid_upto);
      } catch {
        // Best-effort: the CA can always type the portal's own date.
      }
    })();
    return () => { cancelled = true; };
  }, [recordId, date, validTouched]);
  const disagrees = Boolean(computed?.valid_upto && valid && computed.valid_upto !== valid);
  return (
    <ModalShell title="Record E-Way Bill" note="Enter the EWB details from the NIC portal." onClose={onClose}>
      <Field label="E-Way Bill number"><input value={num} onChange={(e) => setNum(e.target.value)} placeholder="EWB no. (12 digits; 14 from 1 Jan 2027)" className={inputCls} /></Field>
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        <Field label="EWB date"><DateInput aria-label="EWB date" notAfter={todayIstISO()} value={date} onChange={setDate} onStateChange={dates.watch("ewb", "EWB date", { afterMax: true })} className={inputCls} /></Field>
        <Field label="Valid upto">
          <DateInput aria-label="Valid upto" anchor={date || null} notBefore={date || null} value={valid}
            onChange={(v) => { setValidTouched(true); setValid(v); }}
            onStateChange={dates.watch("valid", "Valid upto")}
            className={inputCls} />
        </Field>
      </div>
      {computed?.gap && <p className="text-3xs text-state-attention">{computed.gap}</p>}
      {computed?.valid_upto && (
        <p className="text-3xs text-ps-hint">
          {computed.days} day{computed.days === 1 ? "" : "s"} at one per {computed.slab_km} km — {computed.source}.
          The portal&apos;s own date is what counts; correct this if it differs.
        </p>
      )}
      {computed?.caveat && <p className="text-3xs text-state-attention">{computed.caveat}</p>}
      {disagrees && (
        <p className="text-3xs text-state-attention">
          This differs from the {computed?.valid_upto} that Rule 138(10) gives for the recorded
          distance. Recording the portal&apos;s date is right — but check the distance too, since
          it is what every later expiry warning is worked out from.
        </p>
      )}
      {refusal.shown && <p role="alert" className="text-xs text-state-problem">{refusal.shown}</p>}
      <Actions onClose={onClose} onSubmit={() => {
        if (!num.trim()) return;
        if (problem) { refusal.refuse(); return; }
        refusal.clear();
        return onSubmit({ ewb_number: num, ewb_date: date, ewb_valid_upto: valid });
      }} busy={busy} disabled={!num.trim()} label="Record E-Way Bill" />
    </ModalShell>
  );
}

export function CancelModal({ title, note, busy, onClose, onSubmit }: { title: string; note: string; busy: boolean; onClose: () => void; onSubmit: (reason: string) => void }) {
  const [reason, setReason] = useState("");
  return (
    <ModalShell title={title} note={note} onClose={onClose}>
      <Field label="Cancellation reason"><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason" className={inputCls} /></Field>
      <Actions onClose={onClose} onSubmit={() => reason.trim() && onSubmit(reason)} busy={busy} disabled={!reason.trim()} label={title} />
    </ModalShell>
  );
}
