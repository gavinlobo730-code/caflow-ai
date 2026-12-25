"use client";
import { useEffect, useState } from "react";

export type IdentityField = { name: string; label: string; used_for: string };

/** One registration, edited and saved on its own.
 *
 *  Deliberately not part of a single Save-all button: the endpoint writes only
 *  the field it is sent, and a form that posted every field would clear the
 *  ones this screen happened not to load. */
export function IdentityRow({ field, value, saving, justSaved, onSave }: {
  field: IdentityField; value: string; saving: boolean; justSaved: boolean;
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
      </div>
      <button onClick={() => onSave(draft)} disabled={saving || !dirty}
        className="px-3 py-1.5 text-xs rounded-lg border border-ps-border text-ps-body hover:bg-ps-bg disabled:opacity-40 shrink-0">
        {saving ? "Saving…" : justSaved && !dirty ? "Saved" : "Save"}
      </button>
    </div>
  );
}
