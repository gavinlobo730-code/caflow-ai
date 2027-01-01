"use client";

import { useState, useEffect, FormEvent } from "react";
import { Modal } from "@/components/ui/modal";
import type { Client } from "@/lib/types";
import type { CreateClientInput } from "@/lib/data/clients";

import { INDIAN_STATES } from "@/lib/constants/indianStates";
import { Callout } from "@/components/ui/callout";
import { Input, Select, Textarea } from "@/components/ui/field";
import { gstinProblemOf } from "@/lib/gst/gstin";
import { panProblem } from "@/lib/identifiers/pan";
// The values `clients.entity_type` may hold: one list, shared with the sign-up's firm profile (lib/clients/entityTypes.ts).
import { ENTITY_TYPES } from "@/lib/clients/entityTypes";
import { MainGstRegistrationFields } from "@/components/MainGstRegistrationFields";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { mainAction } from "@/lib/keys/onScreen";

// THE CANONICAL LIST, not a fifth copy. This held 31 of the 36 live codes —
// Dadra & Nagar Haveli and Daman & Diu (26), Lakshadweep (31), Puducherry (34),
// Andaman & Nicobar (35) and Ladakh (38) were absent — on the CLIENT master,
// where state_code is the field every downstream document reads to decide
// CGST+SGST against IGST. A client in Ladakh could not be onboarded with a
// state code at all. The names here were identical to the canonical ones, so
// this is purely additive and orphans no stored value.
const STATES = INDIAN_STATES;

interface Props {
  open: boolean;
  onClose: () => void;
  onSaved: (client: Client) => void;
  editClient?: Client | null;
}

/** The form before anybody has said what kind of client it is. */
type ClientForm = Omit<CreateClientInput, "entity_type" | "gst_filing_frequency"> & {
  entity_type: CreateClientInput["entity_type"] | ""; gst_filing_frequency: CreateClientInput["gst_filing_frequency"] | "";
};

const EMPTY: ClientForm = {
  client_name: "", entity_type: "", pan: "",
  gstin: "", mobile: "", email: "", city: "", state: "",
  state_code: "", pincode: "", address_line1: "",
  gst_filing_frequency: "", gst_advance_tax_applicable: false, gst_registration_date: "", gst_registration_end_date: "",
  gst_registration_type: "", composition_category: "", notes: "",
};

export function ClientFormModal({ open, onClose, onSaved, editClient }: Props) {
  const [form, setForm] = useState<ClientForm>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();

  useEffect(() => {
    if (editClient) {
      setForm({
        client_name: editClient.client_name,
        entity_type: editClient.entity_type,
        pan: editClient.pan ?? "",
        gstin: editClient.gstin ?? "",
        mobile: editClient.mobile ?? "",
        email: editClient.email ?? "",
        city: editClient.city ?? "",
        state: editClient.state ?? "Maharashtra",
        state_code: editClient.state_code ?? "",
        pincode: editClient.pincode ?? "",
        address_line1: editClient.address_line1 ?? "",
        gst_filing_frequency: editClient.gst_filing_frequency ?? "",
        gst_advance_tax_applicable: Boolean(
          (editClient as { gst_advance_tax_applicable?: boolean | null }).gst_advance_tax_applicable),
        gst_registration_date: editClient.gst_registration_date ?? "",
        gst_registration_end_date: editClient.gst_registration_end_date ?? "",
        gst_registration_type: editClient.gst_registration_type ?? undefined,
        composition_category: editClient.composition_category ?? "",
        notes: editClient.notes ?? "",
      });
    } else {
      setForm(EMPTY);
    }
    setError(null);
  }, [editClient, open]);

  function set(field: keyof CreateClientInput, value: string | boolean) {
    setForm(f => ({ ...f, [field]: value }));
  }

  function handleStateChange(name: string) {
    const s = STATES.find(s => s.name === name);
    setForm(f => ({ ...f, state: name, state_code: s?.code ?? "" }));
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);

    // IT Act §139A, through the one browser rule. PAN is REQUIRED on a client,
    // so the blank case is refused here rather than inside `panProblem`, which
    // treats blank as "not held" for the several forms where it is optional.
    if (!form.pan.trim()) {
      setError("PAN is required. IT Act §139A — e.g. AABCU9603R.");
      return;
    }
    const panIssue = panProblem(form.pan);
    if (panIssue) {
      setError(panIssue);
      return;
    }
    // CGST Act §25, THROUGH THE ONE BROWSER AUTHORITY. This was a private
    // shape regex, which accepts every transposition inside the PAN — and a
    // CLIENT's own GSTIN is the registration every one of that client's
    // returns is filed under. `models.client.validate_gstin` on the server is
    // deliberately shape-only too (512 invented fixture GSTINs across 95 files
    // flow through that Pydantic field), so this door was the only place the
    // check digit could be asked, and it did not ask. `gstinProblem` names the
    // character to look at rather than saying "invalid". A number to deduct or
    // to collect tax under is shaped differently, so the kind is asked with it.
    const gstinIssue = gstinProblemOf(form.gst_registration_type, form.gstin);
    if (gstinIssue) {
      setError(gstinIssue);
      return;
    }
    if (dates.first) { dates.refuseWith(setError); return; }
    // A blank box is not recorded; on an edit, a box emptied over a recorded date takes it away (null), which the column
    // takes and a "" would not.
    const { entity_type } = form;
    if (!entity_type) { setError("Choose the entity type: the client's returns and dates follow from it."); return; }
    // What a registration is, and how often it files, decide every GST date. They are asked wherever there is a GSTIN, and sent as not recorded where there is none.
    const { gst_filing_frequency } = form;
    if (form.gstin?.trim()) {
      // A client saved before these were asked may be edited without answering them: the calendar names what is not recorded.
      const before = editClient?.gstin ? editClient : null;
      if (!form.gst_registration_type && !(before && !before.gst_registration_type)) { setError("Choose the GST registration type."); return; }
      if (form.gst_registration_type === "regular" && !gst_filing_frequency && !(before && !before.gst_filing_frequency)) { setError("Say whether this client files GST returns monthly or quarterly."); return; }
    }
    const payload: CreateClientInput = {
      ...form, entity_type, gst_filing_frequency: gst_filing_frequency || null, gst_registration_type: form.gst_registration_type || null,
      gst_registration_date: form.gst_registration_date
        || (editClient?.gst_registration_date ? null : undefined),
      gst_registration_end_date: form.gst_registration_end_date
        || (editClient?.gst_registration_end_date ? null : undefined),
      // A section 10 rate means something on a composition registration only, so any other type takes a recorded one away.
      composition_category: (form.gst_registration_type === "composition" && form.composition_category)
        || (editClient?.composition_category ? null : undefined),
    };

    setSaving(true);
    try {
      const { createClient, updateClient } = await import("@/lib/data/clients");
      let saved: Client;
      if (editClient) {
        saved = await updateClient(editClient.id, payload);
      } else {
        saved = await createClient(payload);
      }
      onSaved(saved);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save client");
    } finally {
      setSaving(false);
    }
  }

  if (!open) return null;

  return (
    // POST-A-130: the shared dialog (named, Escape, Tab kept inside, focus given back). It stays open while the client is being saved.
    <Modal title={editClient ? "Edit Client" : "Add New Client"} maxWidthClass="max-w-2xl" onClose={() => { if (!saving) onClose(); }}
      note={editClient ? "Update client details" : "Register a new client with your firm"}>
        <form onSubmit={handleSubmit} className="space-y-5">
          {/* Row 1 */}
          <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
            <div className="col-span-2 max-sm:col-span-1">
              <label className="block text-xs font-medium text-ps-body mb-1">Client / Business Name *</label>
              <Input aria-label="Client / Business Name"
                required value={form.client_name}
                onChange={e => set("client_name", e.target.value)}
                placeholder="e.g. Sharma Enterprises"
                className="border-ps-border-strong"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Entity Type *</label>
              <Select aria-label="Entity Type"
                required value={form.entity_type}
                onChange={e => set("entity_type", e.target.value)}
                className="border-ps-border-strong"
              >
                {!form.entity_type && <option value="">Choose</option>}
                {ENTITY_TYPES.map(t => <option key={t}>{t}</option>)}
              </Select>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">GST Filing Frequency</label>
              <Select aria-label="GST Filing Frequency"
                value={form.gst_filing_frequency ?? ""}
                onChange={e => set("gst_filing_frequency", e.target.value)}
                className="border-ps-border-strong"
              >
                <option value="">Not recorded</option>
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
              </Select>
            </div>
          </div>

          {/* GSTR-1 Tables 11A and 11B. Off by default, which is the right
              default: Notification 66/2017-Central Tax removed the charge on
              advances for GOODS, so most registered persons have no Table 11 at
              all. A supplier of SERVICES turns it on (CGST s.13(2)).

              The column has existed since migration 286 and the return builder
              has read it since; nothing ever wrote it, so Table 11 was empty
              for every client on the platform and no screen said whether that
              meant "no advances" or "not switched on". */}
          <label className="flex items-start gap-2 text-sm text-ps-body cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(form.gst_advance_tax_applicable)}
              onChange={e => set("gst_advance_tax_applicable", e.target.checked)}
              className="mt-0.5 rounded"
            />
            <span>
              Advances received bear GST
              <span className="block text-xs text-ps-label">
                CGST s.13(2) — tax on an advance is due when it is received for a
                SUPPLY OF SERVICES. Notification 66/2017-Central Tax removed the
                charge for goods, where the liability arises at the invoice. Turn
                this on and the receipt form asks for the rate and place of
                supply an advance is declared at in GSTR-1 Table 11A.
              </span>
            </span>
          </label>

          {/* Tax IDs */}
          <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">PAN *</label>
              <Input aria-label="PAN"
                required value={form.pan}
                onChange={e => set("pan", e.target.value.toUpperCase())}
                placeholder="ABCPE1234F"
                maxLength={10}
                className="border-ps-border-strong font-mono"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">GSTIN</label>
              <Input aria-label="GSTIN"
                value={form.gstin}
                onChange={e => set("gstin", e.target.value.toUpperCase())}
                placeholder="27ABCPE1234F1ZB"
                maxLength={15}
                className="border-ps-border-strong font-mono"
              />
            </div>
          </div>

          {form.gstin?.trim() ? (
            <MainGstRegistrationFields form={form} set={set} watch={dates.watch} editing={Boolean(editClient)} />
          ) : null}

          {/* Contact */}
          <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Mobile</label>
              <Input aria-label="Mobile"
                value={form.mobile}
                onChange={e => set("mobile", e.target.value)}
                placeholder="+91 98765 43210"
                className="border-ps-border-strong"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Email</label>
              <Input aria-label="Email"
                type="email" value={form.email}
                onChange={e => set("email", e.target.value)}
                placeholder="client@business.in"
                className="border-ps-border-strong"
              />
            </div>
          </div>

          {/* Address */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Address</label>
            <Input aria-label="Address"
              value={form.address_line1}
              onChange={e => set("address_line1", e.target.value)}
              placeholder="Street address"
              className="border-ps-border-strong"
            />
          </div>
          <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">City</label>
              <Input aria-label="City"
                value={form.city}
                onChange={e => set("city", e.target.value)}
                placeholder="Mumbai"
                className="border-ps-border-strong"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">State</label>
              <Select aria-label="State"
                value={form.state}
                onChange={e => handleStateChange(e.target.value)}
                className="border-ps-border-strong"
              >
                {!form.state && <option value="">Choose</option>}
                {STATES.map(s => <option key={s.code} value={s.name}>{s.name}</option>)}
              </Select>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Pincode</label>
              <Input aria-label="Pincode"
                value={form.pincode}
                onChange={e => set("pincode", e.target.value)}
                placeholder="400001"
                maxLength={6}
                className="border-ps-border-strong"
              />
            </div>
          </div>

          {/* Notes */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Notes</label>
            <Textarea aria-label="Notes"
              value={form.notes}
              onChange={e => set("notes", e.target.value)}
              rows={2}
              placeholder="Any additional notes about this client..."
              className="border-ps-border-strong resize-none"
            />
          </div>

          {error && <Callout tone="problem">{error}</Callout>}

          {/* Actions */}
          <div className="flex gap-3 pt-2">
            <button disabled={saving}
              type="button" onClick={onClose}
              className="flex-1 rounded-lg border border-ps-border-strong px-4 py-2.5 text-sm font-medium text-ps-body hover:bg-ps-bg"
            >
              Cancel
            </button>
            <button
              type="submit" disabled={saving} {...mainAction()}
              className="flex-1 rounded-lg bg-gold px-4 py-2.5 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {saving ? "Saving…" : editClient ? "Save Changes" : "Add Client"}
            </button>
          </div>
        </form>
    </Modal>
  );
}
