"use client";

/**
 * Rename a client's document, move it to a folder, change its type or its financial year (POST-A-203). The server makes the change
 * to every live version of the document, so its history stays one document, and the stored file is not touched; this dialog says
 * so, sends only what changed, and shows the server's own sentence when it refuses.
 */
import { useState } from "react";
import { api, type ClientDocumentDetails } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";

export interface DetailsDoc {
  id: string;
  description: string | null;
  file_name: string;
  folder?: string | null;
  doc_type?: string | null;
  financial_year?: string | null;
}

export function DocumentDetailsDialog({ doc, categories, folders, onClose, onSaved }: {
  doc: DetailsDoc;
  categories: string[];
  folders: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(doc.description ?? doc.file_name);
  const [folder, setFolder] = useState(doc.folder ?? "");
  const [docType, setDocType] = useState(doc.doc_type ?? "Other");
  const [year, setYear] = useState(doc.financial_year ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A stored type the vocabulary no longer offers stays selectable, so opening the dialog never silently changes it.
  const typeChoices = categories.includes(docType) ? categories : [...categories, docType];

  async function save() {
    const details: ClientDocumentDetails = {};
    if (name.trim() !== (doc.description ?? doc.file_name)) details.description = name.trim();
    if (folder.trim() !== (doc.folder ?? "")) details.folder = folder.trim() || null;
    if (docType !== (doc.doc_type ?? "Other")) details.doc_type = docType;
    if (year !== (doc.financial_year ?? "")) details.financial_year = year || null;
    if (Object.keys(details).length === 0) { onClose(); return; }
    setSaving(true);
    setError(null);
    try {
      const res = await api.clientDocuments.update(doc.id, details);
      if (!res?.success) throw new Error(res?.error || "The details were not saved.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The details were not saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Document details" maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button disabled={saving} onClick={onClose}
          className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-40">Cancel</button>
        <Button variant="plain" size="none" spinner={false} disabled={saving || !name.trim()} onClick={save}
          className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
          {saving ? "Saving…" : "Save"}
        </Button>
      </>}>
      <div className="space-y-3">
        <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></Field>
        <Field label="Folder" hint="Levels are separated by a slash, for example Audit 2025-26/Bank. Leave it empty for the top level.">
          <Input value={folder} onChange={(e) => setFolder(e.target.value)} list="document-folders" maxLength={200} />
        </Field>
        <datalist id="document-folders">{folders.map((f) => <option key={f} value={f} />)}</datalist>
        <Field label="Type">
          <Select value={docType} onChange={(e) => setDocType(e.target.value)}>
            {typeChoices.map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
        </Field>
        <YearPicker label="Financial year" value={year} onChange={setYear} placeholder="Not set" />
        <p className="text-xs text-ps-hint">
          The change is made to every version of this document. The stored file and its name on disk stay as they are.
        </p>
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
