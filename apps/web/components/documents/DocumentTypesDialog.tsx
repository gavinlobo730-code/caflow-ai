"use client";

/**
 * The document types the firm adds beyond the six built in (POST-A-203). Adding one makes it a choice on every client's documents
 * and a tab in the vault; a type documents are filed under is not removed (the server says how many use it).
 */
import { useState } from "react";
import { api, type ClientDocumentType } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";

export function DocumentTypesDialog({ builtIn, firmTypes, onClose, onChanged }: {
  builtIn: string[];
  firmTypes: ClientDocumentType[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function add() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.clientDocuments.addType(name.trim());
      if (!res?.success) throw new Error(res?.error || "The type was not added.");
      setName("");
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The type was not added.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(t: ClientDocumentType) {
    setBusy(true);
    setError(null);
    try {
      const res = await api.clientDocuments.removeType(t.id);
      if (!res?.success) throw new Error(res?.error || "The type was not removed.");
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The type was not removed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Document types" maxWidthClass="max-w-md" onClose={() => { if (!busy) onClose(); }}>
      <div className="space-y-4">
        <div>
          <p className="text-xs font-semibold text-ps-label">Built in</p>
          <p className="mt-1 text-sm text-ps-body">{builtIn.join(", ")}</p>
        </div>
        <div>
          <p className="text-xs font-semibold text-ps-label">This firm&apos;s own</p>
          {firmTypes.length === 0 ? (
            <p className="mt-1 text-xs text-ps-hint">Types the firm adds here are offered on every client&apos;s documents.</p>
          ) : (
            <ul className="mt-1 divide-y divide-ps-border">
              {firmTypes.map((t) => (
                <li key={t.id} className="flex items-center justify-between gap-3 py-2">
                  <span className="min-w-0 break-words text-sm text-ps-ink">{t.name}</span>
                  <Button variant="plain" size="none" spinner={false} disabled={busy} onClick={() => remove(t)}
                    className="shrink-0 text-xs text-state-problem hover:underline disabled:opacity-40">Remove</Button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input aria-label="New document type" placeholder="e.g. Sale deed" value={name} maxLength={60}
            onChange={(e) => setName(e.target.value)} className="sm:flex-1" />
          <Button variant="plain" size="none" spinner={false} disabled={busy || !name.trim()} onClick={add}
            className="rounded-lg bg-gold px-4 py-2 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-40">Add type</Button>
        </div>
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
