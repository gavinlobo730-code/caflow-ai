"use client";

/**
 * THE E-WAY BILL PORTAL'S TWO BULK FILES (POST-B-116): one for the drafts ticked on the register, which gives them their numbers, and one that puts the
 * numbered bills ticked on another vehicle. The server writes both in the portal's own shape and names every bill it left out, with what to complete.
 *
 * PREPARE-ONLY: the CA loads the file on the portal. Nothing is sent from here, and a number is recorded on its invoice or challan as it always was.
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
import { useState } from "react";
import { api, type EwayPortalFiles, type EwayVehicleChange } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";
import { count, PortalFiles } from "@/components/gst/PortalFiles";

const primary = "rounded-lg bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-40";
const plain = "rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg disabled:opacity-40";
const inputCls = "w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block space-y-1"><span className="block text-xs font-medium text-ps-label">{label}</span>{children}</label>;
}

export function EwayPortalFile({ clientId, drafts, numbered }: { clientId: string; drafts: string[]; numbered: string[] }) {
  const { can, resolved } = usePermissions();
  const [answer, setAnswer] = useState<{ asked: string; made: EwayPortalFiles | null; error: string | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [moving, setMoving] = useState(false);

  // An answer is about the bills it was asked for, and is shown only beside them: ticking another hides it at once, and one that arrives after the ticks
  // have moved is never shown beside the new ones.
  const asked = [...drafts, ...numbered].sort().join(",");
  const { made = null, error = null } = answer?.asked === asked ? answer : {};

  if (!can("gst", "compute")) {
    return resolved
      ? <p className="text-xs text-ps-label">Making the portal&apos;s files needs permission to compute GST returns, so they are not offered to you.</p>
      : null;
  }

  const forgetTheRefusal = () => setAnswer((a) => a && { ...a, error: null });

  async function ask(send: () => ReturnType<typeof api.ewayBill.uploadFile>) {
    setBusy(true);
    setAnswer(null);
    try {
      const res = await send();
      const got = res.success ? objectWithLists<EwayPortalFiles>(res.data, "documents", "files") : null;
      if (!got) throw new Error(res.error ?? "The file could not be made.");
      setAnswer({ asked, made: got, error: null });
      setMoving(false);
    } catch (e) {
      setAnswer({ asked, made: null, error: e instanceof Error ? e.message : "The file could not be made." });
    } finally {
      setBusy(false);
    }
  }

  const ticked = drafts.length + numbered.length;
  return (
    <div className="space-y-3 rounded-xl border border-ps-border bg-white px-4 py-3 shadow-sm">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="plain" size="none" disabled={busy || drafts.length === 0} onClick={() => ask(() => api.ewayBill.uploadFile(clientId, drafts))} className={primary}>
          Make the upload file
        </Button>
        <Button variant="plain" size="none" disabled={busy || numbered.length === 0} onClick={() => { forgetTheRefusal(); setMoving(true); }} className={plain}>
          Change the vehicle
        </Button>
        <p className="min-w-0 flex-1 basis-64 text-xs text-ps-label">
          {ticked === 0
            ? "Tick prepared bills to put them in the e-way bill portal's upload file, or bills with a number to move them to another vehicle."
            : `${count(drafts.length, "prepared bill", "prepared bills")} and ${count(numbered.length, "bill with a number", "bills with a number")} ticked. You load the file on the e-way bill portal yourself.`}
        </p>
      </div>
      {error && !moving && <Callout tone="problem">{error}</Callout>}
      {made && (
        <PortalFiles made={made} one="bill" many="bills" name={(d) => (
          <><span className="font-medium">{d.ewb_number || d.number || "A bill with no number"}</span>{d.party ? ` · ${d.party}` : ""}</>
        )} />
      )}
      {moving && (
        <VehicleModal busy={busy} bills={numbered.length} error={error} onClose={() => { setMoving(false); forgetTheRefusal(); }}
          onSubmit={(change) => ask(() => api.ewayBill.vehicleFile(clientId, numbered, change))} />
      )}
    </div>
  );
}

const text = (v: string) => v.trim() || undefined;

/** The vehicle the goods go on in. The portal's own reasons for a change, in its order of use: a bill made without a vehicle takes its first one here. */
function VehicleModal({ busy, bills, error, onClose, onSubmit }: {
  busy: boolean; bills: number; error: string | null; onClose: () => void; onSubmit: (c: EwayVehicleChange) => unknown;
}) {
  const [f, setF] = useState({ reason: "4", from_place: "", from_state: "", transport_mode: "road", vehicle_number: "", vehicle_type: "regular",
    transport_doc_no: "", transport_doc_date: "", remark: "" });
  const set = (key: keyof typeof f) => (e: { target: { value: string } }) => setF((was) => ({ ...was, [key]: e.target.value }));
  const dates = useDateProblems();
  const refusal = useDateRefusal(dates.first);
  const onWheels = f.transport_mode === "road" || f.transport_mode === "ship";
  const ok = Boolean(f.from_place.trim());
  return (
    <Modal title="Change the vehicle" note={`For ${count(bills, "bill", "bills")}. This makes the portal's file; the vehicle changes only when you load it there.`} onClose={() => { if (!busy) onClose(); }}>
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        <Field label="Why">
          <select value={f.reason} onChange={set("reason")} className={inputCls}>
            <option value="4">First vehicle</option>
            <option value="1">Breakdown</option>
            <option value="2">Transhipment</option>
            <option value="3">Others</option>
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
        <Field label="Place the goods go on from"><input value={f.from_place} onChange={set("from_place")} maxLength={50} className={inputCls} /></Field>
        <Field label="State (optional)"><input value={f.from_state} onChange={set("from_state")} placeholder="27" className={inputCls} /></Field>
        {onWheels && <Field label="Vehicle number"><input value={f.vehicle_number} onChange={set("vehicle_number")} placeholder="MH12AB1234" className={inputCls} /></Field>}
        {onWheels && (
          <Field label="Vehicle type">
            <select value={f.vehicle_type} onChange={set("vehicle_type")} className={inputCls}>
              <option value="regular">Regular</option>
              <option value="over_dimensional">Over Dimensional Cargo</option>
            </select>
          </Field>
        )}
        <Field label="Transport document no."><input value={f.transport_doc_no} onChange={set("transport_doc_no")} maxLength={15} className={inputCls} /></Field>
        <Field label="Transport document date">
          <DateInput aria-label="Transport document date" notAfter={todayIstISO()} value={f.transport_doc_date} onChange={(v) => setF((was) => ({ ...was, transport_doc_date: v }))}
            onStateChange={dates.watch("document", "Transport document date", { afterMax: true })} className={inputCls} />
        </Field>
      </div>
      {f.reason === "3" && <Field label="The reason, in a few words"><input value={f.remark} onChange={set("remark")} maxLength={25} className={inputCls} /></Field>}
      {refusal.shown && <p role="alert" className="text-xs text-state-problem">{refusal.shown}</p>}
      {error && <Callout tone="problem">{error}</Callout>}
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="plain" size="none" onClick={onClose} disabled={busy} className={plain}>Cancel</Button>
        <Button variant="plain" size="none" disabled={busy || !ok} className={primary} onClick={() => {
          if (dates.first) { refusal.refuse(); return; }
          refusal.clear();
          return onSubmit({ reason: Number(f.reason), from_place: f.from_place.trim(), from_state: text(f.from_state), transport_mode: f.transport_mode,
            vehicle_number: onWheels ? text(f.vehicle_number) : undefined, vehicle_type: onWheels ? f.vehicle_type : undefined,
            transport_doc_no: text(f.transport_doc_no), transport_doc_date: f.transport_doc_date || undefined, remark: f.reason === "3" ? text(f.remark) : undefined });
        }}>Make the vehicle file</Button>
      </div>
    </Modal>
  );
}
