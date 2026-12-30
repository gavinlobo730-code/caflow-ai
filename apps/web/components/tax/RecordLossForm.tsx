"use client";

/**
 * RecordLossForm — record a loss, or depreciation, brought forward from an earlier year (IT-10; POST-A-074).
 *
 * THE VOCABULARY, THE SECTIONS AND EVERY PERIOD ARE THE SERVER'S (`GET /api/itr/loss-types`). A speculation loss is carried for half as many
 * years as the rest, and two kinds are carried with no limit of time at all, which is not the same as a period nobody knows: for those two no
 * last year is asked, and the server refuses one. A list written here is how one period silently becomes another.
 *
 * It holds no rule: the amount goes through the one rupee parser and every refusal is the server's.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import type { Body } from "@/lib/api/contract";

export interface LossTypeRule {
  loss_type: string;
  label: string;
  section: string;
  /** Assessment years the loss may be carried into. null where no section fixes a period, or where there is no limit (`never_expires`). */
  years: number | null;
  never_expires: boolean;
  note: string;
}

const EMPTY = { assessment_year: "", loss_type: "", amount: "", expiry: "" };

/** The server's name for a kind of loss, or its code in words until the list has come. */
export function lossLabel(types: LossTypeRule[], lossType: string): string {
  return types.find((t) => t.loss_type === lossType)?.label ?? `${lossType.replace(/_/g, " ")} loss`;
}

/** One line per kind: its section and how long it lives. */
export function LossPeriods({ types }: { types: LossTypeRule[] }) {
  const known = types.filter((t) => t.years !== null || t.never_expires);
  if (known.length === 0) return null;
  return (
    <p className="text-2xs text-ps-label">
      IT Act {known.map((t) => `${t.section} (${t.label.toLowerCase()}, ${t.never_expires ? "no limit" : `${t.years} yrs`})`).join(" · ")}
    </p>
  );
}

export function RecordLossForm({ clientId, lossTypes, disabled, apiFetch, onSaved }: {
  clientId: string;
  lossTypes: LossTypeRule[];
  disabled: boolean;
  apiFetch: (path: string, init?: RequestInit) => Promise<{ success?: boolean; error?: string | null } | null>;
  onSaved: () => Promise<unknown> | unknown;
}) {
  const [lossForm, setLossForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);
  const [lossError, setLossError] = useState<string | null>(null);
  const chosen = lossTypes.find(t => t.loss_type === lossForm.loss_type);

  const saveLoss = async () => {
    setLossError(null);
    const paise = paiseFromRupeeInput(lossForm.amount);
    if (paise === null || paise <= 0) { setLossError("Enter the amount."); return; }
    if (!lossForm.assessment_year) { setLossError("Which year was it computed in?"); return; }
    if (!lossForm.loss_type) { setLossError("Choose which kind it is."); return; }
    setSaving(true);
    try {
      // The last year is sent ONLY when the CA chose one. Left out, the server derives it from the head's own section, and refuses rather than
      // guessing where the head is not identified.
      const res = await apiFetch("/api/itr/bf-losses", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          assessment_year: lossForm.assessment_year,
          loss_type: lossForm.loss_type,
          original_amount_paise: paise,
          ...(lossForm.expiry ? { expiry_assessment_year: lossForm.expiry } : {}),
        } satisfies Body<"POST /api/itr/bf-losses">),
      });
      if (res?.success) await onSaved();
      else setLossError(res?.error ?? "It was not recorded.");
    } catch (e) {
      setLossError(e instanceof Error ? e.message : "It was not recorded.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-lg border border-ps-border bg-ps-bg p-3 space-y-2">
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        <label className="text-2xs text-ps-label">
          Year it was computed in
          <YearPicker id="bf-loss-ay" kind="ay" count={10} placeholder="Select…" size="sm" className="mt-1" value={lossForm.assessment_year}
            onChange={v => setLossForm(f => ({ ...f, assessment_year: v }))} />
        </label>
        <label className="text-2xs text-ps-label">
          Kind
          <Select id="bf-loss-type" size="sm" className="mt-1 pl-2 py-1" value={lossForm.loss_type}
            onChange={e => setLossForm(f => ({ ...f, loss_type: e.target.value, expiry: "" }))}>
            <option value="">Select…</option>
            {lossTypes.map(t => <option key={t.loss_type} value={t.loss_type}>{`${t.label} — ${t.section}`}</option>)}
          </Select>
        </label>
      </div>

      {/* The kind's own rule, in the server's words, before anything is saved. */}
      {chosen && <p className="text-2xs text-ps-label bg-white border border-ps-border rounded px-2 py-1">{chosen.note}</p>}

      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        <label className="text-2xs text-ps-label">
          Amount (₹)
          <Input id="bf-loss-amount" inputMode="decimal" placeholder="0"
            size="sm" className="mt-1 font-mono px-2 py-1"
            value={lossForm.amount} onChange={e => setLossForm(f => ({ ...f, amount: e.target.value }))} />
        </label>
        {chosen?.never_expires ? (
          <p className="text-2xs text-ps-label self-end pb-1.5">Never expires</p>
        ) : (
          <label className="text-2xs text-ps-label">
            Last year it may be set off in
            <YearPicker id="bf-loss-expiry" kind="ay" count={12} size="sm" className="mt-1" placeholder="Work it out from the section"
              value={lossForm.expiry} onChange={v => setLossForm(f => ({ ...f, expiry: v }))} />
          </label>
        )}
      </div>
      {!chosen?.never_expires && (
        <p className="text-3xs text-ps-hint">
          Left blank, the last year is worked out from the section. Set one only where you mean to override it.
        </p>
      )}

      {lossError && <Callout tone="problem">{lossError}</Callout>}
      <div className="flex justify-end">
        <Button variant="plain" size="none" type="button" onClick={saveLoss} disabled={disabled || saving}
          className="px-3 py-1.5 rounded bg-brand-dark text-white text-xs font-medium disabled:opacity-40">
          {saving ? "Recording…" : "Record"}
        </Button>
      </div>
    </div>
  );
}
