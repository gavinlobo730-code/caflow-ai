"use client";
import { useEffect, useState } from "react";

export type IdentityField = { name: string; label: string; used_for: string };
/** The client's own numbers as the server sends them, with its sentence about each one recorded before its shape was checked. */
export type IdentityAnswer = { identity: Record<string, string | null>; identity_problems?: Record<string, string> };

/** One registration, edited and saved on its own.
 *
 *  Deliberately not part of a single Save-all button: the endpoint writes only
 *  the field it is sent, and a form that posted every field would clear the
 *  ones this screen happened not to load. */
export function IdentityRow({ field, value, problem, saving, justSaved, onSave }: {
  field: IdentityField; value: string;
  /** The server's sentence about a number recorded before its shape was checked (POST-A-911); absent when there is none. */
  problem?: string; saving: boolean; justSaved: boolean;
  onSave: (v: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => { setDraft(value); }, [value]);
  const dirty = draft !== value;

  return (
    <div className="p-3 flex items-end gap-3">
      <div className="flex-1">
        <label className="block text-2xs font-medium text-ps-body">{field.label}</label>
        <p className="text-3xs text-ps-hint mb-1">{field.used_for}</p>
        <input aria-label={field.label}
          value={draft}
          onChange={e => setDraft(e.target.value)}
          placeholder="Not recorded"
          className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs text-ps-ink outline-none focus:border-brand"
        />
        {problem && <p className="text-2xs text-state-attention mt-1">{problem}</p>}
      </div>
      <button onClick={() => onSave(draft)} disabled={saving || !dirty}
        className="px-3 py-1.5 text-xs rounded-lg border border-ps-border text-ps-body hover:bg-ps-bg disabled:opacity-40 shrink-0">
        {saving ? "Saving…" : justSaved && !dirty ? "Saved" : "Save"}
      </button>
    </div>
  );
}
