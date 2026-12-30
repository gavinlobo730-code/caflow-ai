"use client";

/**
 * The client's own PF, ESI, TAN and professional-tax numbers (POST-A-133). Loaded when opened.
 */
import { useCallback, useEffect, useState } from "react";
import { useFirstRead } from "@/lib/loading/firstRead";
import { CardGridSkeleton } from "@/components/ui/skeleton";
import { ClientPolicyCards } from "@/components/payroll/ClientPolicyCards";
import { Callout } from "@/components/ui/callout";
import { objectOrNull } from "@/lib/api/shape";
import { IdentityRow } from "@/components/payroll/IdentityRow";
import type { IdentityAnswer, IdentityField } from "@/components/payroll/IdentityRow";
import { PtRegistrationsTable } from "@/components/payroll/PtRegistrationsTable";
import type { PTFilingFrequency, PTRegistration } from "@/components/payroll/PtRegistrationsTable";
import { Button } from "@/components/ui/button";
import { failureSentence } from "@/lib/api/failureSentence";
import { PayrollTextField, apiFetch, refusalText } from "@/components/payroll/payrollShared";
import type { Body } from "@/lib/api/contract";

// ─── Recording an EPFO filing ────────────────────────────────────────────────
//
// Three return types, and which one a month needs is a fact about what has
// already been accepted for it rather than a preference — the ECR download says
// which, in `required_returns`. This form defaults to Regular because that is
// what an untouched month needs, and offers the other two rather than deciding:
// the CA is reading the portal and knows what they just did.
//
// SUBMITTED IS NOT APPROVED. EPFO blocks a later month unless the earlier one is
// filed AND validated, and the challan cannot be generated until the return is
// approved, so only an approved return clears a month. The two are separate
// options here for that reason, not as a workflow nicety.

// ECRFilingForm MOVED to components/payroll/StatutoryHandoff.tsx, where the
// filing it records actually happens — and gained the thing it was missing:
// the return type now DEFAULTS to what EPFO is expecting, which the server
// already decides (domain/payroll/ecr_sequence.decide_returns). This one asked
// from scratch and defaulted to Regular whatever the month needed, and a
// Supplementary recorded as a Regular leaves the real Regular outstanding.

// ─── Setup Tab — the client's own statutory registrations ─────────────────────
//
// Migration 325. Three finished returns — the ECR, the ESIC contribution file
// and Form 24Q — are returns BY AN ESTABLISHMENT, and until this screen existed
// there was nowhere to record the number that identifies it. A CA retyped the
// 24Q deductor block by hand every quarter, for every client.
//
// The field LIST comes from the API, not from here. If the form held its own
// copy the two would drift, and a registration added to the table would be
// invisible until somebody remembered this file.


export function StatutoryIdentityTab({ clientId }: { clientId: string }) {
  const [fields, setFields] = useState<IdentityField[]>([]);
  const [recorded, setRecorded] = useState<IdentityAnswer>({ identity: {} });
  const [pt, setPt] = useState<PTRegistration[]>([]);
  // The skeleton for this client's first read only (POST-A-400): the professional tax table saves and asks for this read again, and a read
  // that replaced the screen lost whatever was half-typed in it.
  const { loading, reader: firstRead } = useFirstRead(clientId);
  // A failed load must not render as "this client has no registrations" — that
  // is the same mistake the 26/26 attendance default made, in the UI.
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [ptForm, setPtForm] = useState({ state: "", ptrc_number: "", ptec_number: "" });
  const [ptFiling, setPtFiling] = useState<PTFilingFrequency | null>(null);

  const load = useCallback(async () => {
    const read = firstRead.begin();
    setLoadFailed(false);
    try {
      const res = await apiFetch<IdentityAnswer & { pt_registrations: PTRegistration[]; fields: IdentityField[];
                                                    pt_filing_frequency?: PTFilingFrequency }>(
        `/api/payroll/statutory-identity?client_id=${clientId}`);
      if (!firstRead.isLatest(read)) return;
      if (!res?.data) { firstRead.failed(read); setLoadFailed(true); return; }
      setFields(res.data.fields ?? []);
      setRecorded(res.data);
      setPt(res.data.pt_registrations ?? []);
      setPtFiling(objectOrNull<PTFilingFrequency>(res.data.pt_filing_frequency));
      firstRead.landed(read);
    } catch {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setLoadFailed(true);
    } finally {
      firstRead.settled(read);
    }
  }, [clientId, firstRead]);

  useEffect(() => { load(); }, [load]);

  /** One field at a time, and only the field that changed.
   *
   *  The endpoint is PATCH-shaped on purpose: sending the whole object back
   *  would clear anything this form has not loaded, and a form that clears a
   *  TAN because somebody edited the LIN is the silent-write failure the whole
   *  table exists to end. */
  async function saveField(name: string, raw: string) {
    setSaving(name); setSaveError(null); setSaved(null);
    try {
      const res = await apiFetch<IdentityAnswer>("/api/payroll/statutory-identity", {
        method: "PUT",
        body: JSON.stringify({ client_id: clientId, [name]: raw } satisfies Body<"PUT /api/payroll/statutory-identity">),
      });
      const body = res as unknown as { success?: boolean; error?: string; detail?: string };
      if (body?.success === false || !res?.data) {
        // The server's own sentence, which names WHY a TAN was refused. A
        // generic "couldn't save" would hide the only useful part.
        setSaveError(body?.error || body?.detail || "Couldn't save — the request failed.");
        return;
      }
      setRecorded(res.data);
      setSaved(name);
    } catch (e) {
      // a request that got no answer says that it is not known whether it was saved, not that it was not (POST-A-406)
      setSaveError(failureSentence(e, "Couldn't save — the request failed or timed out.", "write"));
    } finally {
      setSaving(null);
    }
  }

  async function savePt() {
    const state = ptForm.state.trim().toUpperCase();
    if (!/^[A-Z]{2}$/.test(state)) {
      setSaveError('State must be the two-letter code, e.g. "MH" or "KA".');
      return;
    }
    if (!ptForm.ptrc_number.trim() && !ptForm.ptec_number.trim()) {
      setSaveError("Enter a PTRC or a PTEC number.");
      return;
    }
    setSaving("pt"); setSaveError(null);
    try {
      const res = await apiFetch<PTRegistration>("/api/payroll/statutory-identity/pt", {
        method: "PUT",
        body: JSON.stringify({
          client_id: clientId, state,
          ptrc_number: ptForm.ptrc_number.trim(),
          ptec_number: ptForm.ptec_number.trim(),
        } satisfies Body<"PUT /api/payroll/statutory-identity/pt">),
      });
      const body = res as unknown as { success?: boolean; error?: string; detail?: string };
      if (body?.success === false) {
        setSaveError(body?.error || body?.detail || "Couldn't save the registration.");
        return;
      }
      setPtForm({ state: "", ptrc_number: "", ptec_number: "" });
      await load();
    } catch (e) {
      setSaveError(failureSentence(e, "Couldn't save — the request failed or timed out.", "write"));
    } finally {
      setSaving(null);
    }
  }

  async function removePt(state: string) {
    setSaving("pt"); setSaveError(null);
    try {
      // THE ANSWER IS READ (POST-A-391, the tenth write of this shape and the last in the app): it was awaited and dropped, so a refused removal reloaded the list and said nothing.
      const res = await apiFetch(`/api/payroll/statutory-identity/pt?client_id=${clientId}&state=${state}`,
                                 { method: "DELETE" });
      // `success` must be TRUE to count as accepted: apiFetch throws for an answer that is not JSON (a proxy's error page; a 204 with no body comes back as null) and an answer with no `success` is not an
      // acceptance, so only a success is read as one; the sentence is the page's own reading of the refusal (a string, or the 422's list of messages).
      if ((res as { success?: boolean } | null)?.success !== true) {
        setSaveError(refusalText(res) ?? "Couldn't remove the registration.");
        return;
      }
      await load();
    } catch (e) {
      setSaveError(failureSentence(e, "Couldn't remove the registration.", "write"));
    } finally {
      setSaving(null);
    }
  }

  if (loading) return <div className="p-5"><CardGridSkeleton count={4} /></div>;

  if (loadFailed) {
    return (
      <div className="p-5">
        <div className="bg-white rounded-xl border border-ps-border p-8 text-center shadow-sm">
          <p className="text-sm text-state-problem font-medium mb-2">
            Couldn&apos;t load this client&apos;s registrations — the request failed.
          </p>
          <p className="text-xs text-ps-label mb-3">
            This is not the same as having none recorded, so nothing is shown either way.
          </p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-5 space-y-4">
      <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
        <h2 className="text-sm font-semibold text-ps-ink">Statutory registrations</h2>
        <p className="text-2xs text-ps-label mt-0.5">
          The numbers this client&apos;s own returns are filed under. Form 24Q (Form 138 from FY 2026-27) carries the TAN;
          the EPFO and ESIC portals take the establishment from the login, so those two are
          shown beside the file rather than in it.
        </p>
      </div>

      {saveError && <Callout tone="problem">{saveError}</Callout>}

      <div className="bg-white rounded-xl border border-ps-border divide-y divide-ps-border shadow-sm">
        {fields.map(f => (
          <IdentityRow
            key={f.name}
            field={f}
            value={recorded.identity?.[f.name] ?? ""}
            problem={recorded.identity_problems?.[f.name]}
            saving={saving === f.name}
            justSaved={saved === f.name}
            onSave={v => saveField(f.name, v)}
          />
        ))}
      </div>

      <ClientPolicyCards clientId={clientId} />

      {/* ── Professional tax, one registration per state ─────────────────── */}
      <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Professional tax registrations</h2>
          <p className="text-2xs text-ps-label mt-0.5">
            One per state: professional tax is set by each state. The PTRC is the
            employer&apos;s authority to <em>deduct</em> from employees and deposit; the PTEC is the
            entity&apos;s own enrolment. A payroll run reports any state it deducts in with no PTRC here.
          </p>
        </div>

        <PtRegistrationsTable clientId={clientId} rows={pt} filing={ptFiling} busy={saving === "pt"} onRemove={removePt} onSaved={load} />

        <div className="grid grid-cols-4 gap-2 items-end max-sm:grid-cols-1">
          <PayrollTextField label="State code" value={ptForm.state} placeholder="MH"
            onChange={v => setPtForm({ ...ptForm, state: v.toUpperCase().slice(0, 2) })} />
          <PayrollTextField label="PTRC number" value={ptForm.ptrc_number} placeholder="27123456789P"
            onChange={v => setPtForm({ ...ptForm, ptrc_number: v })} />
          <PayrollTextField label="PTEC number" value={ptForm.ptec_number} placeholder="optional"
            onChange={v => setPtForm({ ...ptForm, ptec_number: v })} />
          <Button variant="plain" size="none" onClick={savePt} disabled={saving === "pt"}
            className="px-4 py-1.5 bg-gold text-brand-dark text-xs rounded-lg hover:bg-gold-hover disabled:opacity-50">
            {saving === "pt" ? "Saving…" : "Add"}
          </Button>
        </div>
      </div>
    </div>
  );
}
