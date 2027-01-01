"use client";

import { useState, useRef } from "react";
import { api } from "@/lib/api";
import { forgetAccountLists } from "@/lib/data/accountLists";
import { Callout } from "@/components/ui/callout";
import { Field, Input, Select } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Drawer } from "@/components/ui/drawer";
import { type Account } from "@/components/accounting/books/shared";
import { mainAction } from "@/lib/keys/onScreen";

/** Adding and editing one of the client's ledger accounts. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Add / Edit Account ──────────────────────────────────────────────────────

const ACCOUNT_TYPES = ["Asset", "Liability", "Equity", "Revenue", "Expense"] as const;

export function AddAccountModal({ clientId, onClose, onSaved }: {
  clientId: string; onClose: () => void; onSaved: () => void;
}) {
  const [form, setForm] = useState({
    name: "", code: "", account_type: "" as typeof ACCOUNT_TYPES[number] | "",
    account_subtype: "", parent_group: "", sub_group: "",
  });
  // Client-scoped is the default: a CA adding an account from THIS client's
  // own Chart of Accounts means it for this client. A firm-level account
  // (client_id NULL, shared by every client of the firm) is the exception —
  // offered rather than assumed, because a stray firm-level account from a
  // client screen would appear on every OTHER client's chart too.
  const [firmWide, setFirmWide] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // See AddAssetDrawer's submittingRef: `disabled={saving}` alone lags a
  // genuinely back-to-back double dispatch by one render.
  const submittingRef = useRef(false);

  async function save() {
    if (submittingRef.current) return;
    if (!form.name.trim()) { setError("Account name is required."); return; }
    if (!form.code.trim()) {
      setError("An account code is required — it is what the chart is ordered and matched by.");
      return;
    }
    const { account_type } = form;
    if (!account_type) { setError("Choose the type: it decides which statement and which side the account falls on."); return; }
    submittingRef.current = true;
    setSaving(true); setError("");
    try {
      const body = {
        name: form.name.trim(),
        code: form.code.trim(),
        account_type,
        account_subtype: form.account_subtype.trim() || undefined,
        parent_group: form.parent_group.trim() || undefined,
        sub_group: form.sub_group.trim() || undefined,
      };
      const j = await api.accounting.createAccount(body, firmWide ? undefined : clientId) as
        { success: boolean; data?: unknown; error?: string | null };
      forgetAccountLists();
      if (!j.success) throw new Error(j.error ?? "Failed to create the account.");
      onSaved(); onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to create the account.");
    } finally {
      submittingRef.current = false;
      setSaving(false);
    }
  }

  return (
    // The shared side sheet (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) is
    // held while the save is out.
    <Drawer open title={<span className="font-sans">Add Account</span>} ariaLabel="Add Account" widthClass="sm:max-w-[440px]" onClose={() => { if (!saving) onClose(); }}>
      <div className="flex min-h-[calc(100%-3rem)] flex-col">
        <div className="flex-1 px-4 sm:px-6 py-5 space-y-4 text-xs">
          {error && <Callout tone="problem">{error}</Callout>}

          <Field label="Account Name" required>
            <Input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} placeholder="e.g. HDFC Bank — Current A/c" />
          </Field>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Code" required hint="Unique for this chart; orders the table.">
              <Input value={form.code} onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))} placeholder="1001" />
            </Field>
            <Field label="Type" required>
              <Select value={form.account_type} onChange={(e) => setForm((f) => ({ ...f, account_type: e.target.value as typeof ACCOUNT_TYPES[number] }))}>
                <option value="">Choose</option>
                {ACCOUNT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </Select>
            </Field>
          </div>
          <Field label="Subtype" hint="The account's own nature — 'Bank Account', 'Trade Receivables' — used to place it on the Balance Sheet / P&L.">
            <Input value={form.account_subtype} onChange={(e) => setForm((f) => ({ ...f, account_subtype: e.target.value }))} placeholder="e.g. Bank Account" />
          </Field>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Group" hint="e.g. Current Assets">
              <Input value={form.parent_group} onChange={(e) => setForm((f) => ({ ...f, parent_group: e.target.value }))} />
            </Field>
            <Field label="Sub-group" hint="e.g. Bank Accounts">
              <Input value={form.sub_group} onChange={(e) => setForm((f) => ({ ...f, sub_group: e.target.value }))} />
            </Field>
          </div>
          <label className="flex items-start gap-2 text-2xs text-ps-body pt-1">
            <input type="checkbox" className="mt-0.5" checked={firmWide} onChange={(e) => setFirmWide(e.target.checked)} />
            <span>
              Shared across every client of the firm (firm-level). Leave this
              unchecked for an account that belongs to this client only.
            </span>
          </label>
        </div>

        <div className="sticky bottom-0 bg-white px-4 sm:px-6 py-4 border-t border-ps-border flex gap-3 shrink-0">
          <button disabled={saving} onClick={onClose} className="flex-1 py-2 rounded-lg border border-ps-border text-xs text-ps-label hover:bg-ps-bg">Cancel</button>
          <Button variant="plain" size="none" {...mainAction()} onClick={save} disabled={saving} className="flex-1 py-2 rounded-lg bg-gold text-brand-dark text-xs font-medium hover:bg-gold-hover disabled:opacity-50">
            {saving ? "Saving…" : "Add Account"}
          </Button>
        </div>
      </div>
    </Drawer>
  );
}

export function EditAccountModal({ account, onClose, onSaved }: {
  account: Account; onClose: () => void; onSaved: () => void;
}) {
  const [form, setForm] = useState({
    name: account.account_name,
    code: account.account_code,
    account_subtype: account.account_subtype ?? "",
    is_active: account.is_active,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const submittingRef = useRef(false);

  async function save() {
    if (submittingRef.current) return;
    if (!form.name.trim()) { setError("Account name is required."); return; }
    if (!form.code.trim()) { setError("Account code is required."); return; }
    submittingRef.current = true;
    setSaving(true); setError("");
    try {
      const body: Record<string, unknown> = {};
      if (form.name.trim() !== account.account_name) body.name = form.name.trim();
      if (form.code.trim() !== account.account_code) body.code = form.code.trim();
      const subtype = form.account_subtype.trim();
      if (subtype !== (account.account_subtype ?? "")) body.account_subtype = subtype;
      if (form.is_active !== account.is_active) body.is_active = form.is_active;
      if (Object.keys(body).length === 0) { onClose(); return; }
      const j = await api.accounting.updateAccount(account.id, body) as
        { success: boolean; data?: unknown; error?: string | null };
      forgetAccountLists();
      if (!j.success) throw new Error(j.error ?? "Failed to update the account.");
      onSaved(); onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to update the account.");
    } finally {
      submittingRef.current = false;
      setSaving(false);
    }
  }

  return (
    // A shared dialog over the ledger's shared dialog (POST-A-130): the top of the stack, so Escape and a click beside it are its own and
    // never the ledger's. There is no backdrop of the ledger's above it in the component tree any more, so a click inside it closes
    // nothing. Its close is held while its save is out.
    <Modal title="Edit Account" maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button disabled={saving} onClick={onClose} className="flex-1 py-2 rounded-lg border border-ps-border text-xs text-ps-label hover:bg-ps-bg">Cancel</button>
        <Button variant="plain" size="none" {...mainAction()} onClick={save} disabled={saving} className="flex-1 py-2 rounded-lg bg-gold text-brand-dark text-xs font-medium hover:bg-gold-hover disabled:opacity-50">
          {saving ? "Saving…" : "Save Changes"}
        </Button>
      </>}>
        <div className="space-y-4 text-xs">
          {error && <Callout tone="problem">{error}</Callout>}

          <Field label="Account Name" required>
            <Input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          </Field>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Code" required>
              <Input value={form.code} onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))} />
            </Field>
            <Field label="Type" hint="Not editable — it decides which side of the trial balance the account falls on, so changing it after a posting would silently restate every report.">
              <Input value={account.account_type} disabled />
            </Field>
          </div>
          <Field label="Subtype" hint="The account's own nature — used to place it on the Balance Sheet / P&L.">
            <Input value={form.account_subtype} onChange={(e) => setForm((f) => ({ ...f, account_subtype: e.target.value }))} placeholder="e.g. Bank Account" />
          </Field>
          <label className="flex items-center gap-2 text-2xs text-ps-body">
            <input type="checkbox" checked={form.is_active} onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))} />
            Active
          </label>
        </div>
    </Modal>
  );
}
