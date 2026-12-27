"use client";

/**
 * The documents kept with a sales invoice (POST-B-202) or a journal entry (POST-A-163): the paper behind it, as a link, as a file uploaded now,
 * or as one the client's documents already hold.
 *
 * A file is kept here BY ITS ID: the store's own link is signed and expires within the hour, so it is asked for when somebody opens it. The list
 * itself is saved with the record, and is frozen when the invoice is issued or the entry posted. A link typed and not yet added is reported to
 * the editor (`onUnadded`), so a save never drops it without a word.
 */
import { useId, useRef, useState } from "react";
import { ExternalLink, Paperclip } from "lucide-react";
import { api, type ClientDocumentRow } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { failureSentence } from "@/lib/api/failureSentence";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import type { KeptDocument } from "@/lib/documents/keptDocuments";
import { sameFileNotice } from "@/lib/documents/sameFile";
import { PAPER_KINDS, type PaperKind } from "@/lib/documents/recordPapers";
import { UploadProgress } from "@/components/ui/upload-progress";
import { Button } from "@/components/ui/button";
import { Combobox } from "@/components/ui/combobox";

const box = "flex-1 max-sm:basis-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand";
/** `domain/attachments.MAX_ATTACHMENTS`, and the database's own limit. */
export const MOST_DOCUMENTS = 20;

const WORDS = {
  invoice: {
    heading: "Documents kept with this invoice", file: "File to keep with this invoice", example: "Purchase order 44",
    frozen: "Kept as they were when the invoice was issued.", none: "None were kept when this invoice was issued.", full: "An invoice",
    hint: "The purchase order or work order behind this invoice. Not printed on it and not sent to the customer. A file is also in the client's documents.",
  },
  entry: {
    heading: "Supporting documents", file: "File to keep with this entry", example: "Receipt from ABC Ltd",
    frozen: "A posted entry's documents cannot be changed. Keep the paper with the reversal, or with the invoice or bill behind this entry.",
    none: "None were kept when this entry was posted, and a posted entry's documents cannot be changed.", full: "An entry",
    hint: "The receipt, bill or note behind this entry. A file is also in the client's documents. They are fixed once the entry is posted.",
  },
} as const;

/** The words for a record whose papers are saved one at a time (`RecordPapers`): nothing is frozen with a draft, so what is said is what may be done. */
function wordsFor(kind: PaperKind, canRemove: boolean, readOnly: boolean) {
  const { what, hint, example } = PAPER_KINDS[kind];
  return {
    heading: `Papers kept with this ${what}`, file: `File to keep with this ${what}`, example,
    frozen: readOnly ? "Changing these needs a permission you do not have." : "", none: "None are kept with it.", full: `One ${what}`,
    hint: `${hint} A file is also in the client's documents. ${canRemove
      ? "Each one is saved as you add it."
      : "This note has been issued: a paper can be added and none can be taken off."}`,
  };
}

export function KeptDocuments({ clientId, value, onChange, readOnly, onUnadded, draft, record = "invoice", kept }: {
  /** Null for a record that is not about one client (a task of the firm's own): a link can be kept and there is no store to take a file from. */
  clientId: string | null;
  value: KeptDocument[];
  /** Answers its promise where the change is a save of its own, so a button holds a second click until it is done. */
  onChange: (next: KeptDocument[]) => unknown;
  readOnly: boolean;
  onUnadded: (typed: boolean) => void;
  /** Shown read-only for a draft (the drawer): nothing has been issued, so nothing is said to be frozen. */
  draft?: boolean;
  /** What the documents are kept with: it chooses the words. */
  record?: keyof typeof WORDS;
  /** A record whose papers are saved the moment they are added (`RecordPapers`). */
  kept?: { kind: PaperKind; canRemove: boolean; saving: boolean; heading: boolean };
}) {
  const say = kept ? wordsFor(kept.kind, kept.canRemove, readOnly) : WORDS[record];
  const mayTakeOff = !readOnly && (kept?.canRemove ?? true);
  const pickerId = useId();
  /** The client's stored documents, read when somebody asks to choose one: null until then. */
  const [stored, setStored] = useState<ClientDocumentRow[] | null>(null);
  const [reading, setReading] = useState(false);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [uploading, setUploading] = useState(false);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** Said once, after a file the client already has was stored again. */
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const full = value.length >= MOST_DOCUMENTS;

  function typed(nextName: string, nextUrl: string) {
    setName(nextName);
    setUrl(nextUrl);
    onUnadded(nextName.trim() !== "" || nextUrl.trim() !== "");
  }

  async function keepFile(file: File) {
    if (!clientId) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("client_id", clientId);
      form.append("doc_type", "Other");
      // The client's documents: the store the save looks in (`named_row_ownership.attachments_are_the_clients`).
      const kept = (await api.clientDocuments.upload(form, setSent)).data;
      const id = kept?.document?.id;
      if (!id) throw new Error("The file was uploaded, but the server did not say where it is. Look for it in the client's documents.");
      onChange([...value, { name: file.name, document_id: id }]);
      const same = sameFileNotice(kept?.same_file_as);
      setNotice(same ? `${same.title}. ${same.description}` : null);
    } catch (e) {
      setError(failureSentence(e, "The file could not be kept."));
    } finally {
      setSent(null);
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";   // the same file again must be a change
    }
  }

  async function readStored() {
    if (!clientId) return;
    setReading(true);
    setError(null);
    try {
      const res = await api.clientDocuments.list(clientId);
      setStored(arrayOrEmpty<ClientDocumentRow>(res.data?.documents));
    } catch (e) {
      setError(failureSentence(e, "The client's documents could not be read.", "read"));
    } finally {
      setReading(false);
    }
  }

  async function open(d: KeptDocument) {
    setOpening(true);
    setError(null);
    try {
      const link = d.document_id
        ? (await api.clientDocuments.downloadUrl(d.document_id)).data?.download_url
        : d.url;
      if (!link) throw new Error("That document has no stored file to open.");
      window.open(link, "_blank", "noopener,noreferrer");
    } catch (e) {
      setError(failureSentence(e, "The document could not be opened."));
    } finally {
      setOpening(false);
    }
  }

  return (
    <div>
      {kept?.heading !== false && <p className="block text-xs font-medium text-ps-label mb-1">{say.heading}</p>}
      {value.length > 0 && (
        <ul className="mb-2 space-y-1">
          {value.map((d, i) => (
            <li key={d.document_id ?? `${d.url}-${i}`} className="flex items-center gap-2 rounded-lg bg-ps-bg px-2.5 py-1.5 text-xs">
              <Paperclip size={12} className="shrink-0 text-ps-hint" aria-hidden />
              <button type="button" onClick={() => open(d)} disabled={opening} className="inline-flex min-w-0 flex-1 items-center gap-1 text-left text-link hover:underline">
                <span className="truncate">{d.name}</span>
                <ExternalLink size={10} className="shrink-0 text-ps-hint" aria-hidden />
              </button>
              {mayTakeOff && (
                <button type="button" aria-label={`Remove ${d.name}`} disabled={kept?.saving} onClick={() => onChange(value.filter((_, j) => j !== i))}
                  className="shrink-0 text-ps-hint hover:text-state-problem">×</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && !full && (
        <div className="flex flex-wrap items-center gap-2">
          <input value={name} aria-label="Document name" placeholder={say.example} onChange={(e) => typed(e.target.value, url)} className={box} />
          <input value={url} aria-label="Document link" placeholder="https://…" onChange={(e) => typed(name, e.target.value)} className={box} />
          <Button variant="outline" size="sm" className="text-xs" disabled={!name.trim() || !url.trim() || !!kept?.saving}
            onClick={() => { onChange([...value, { name: name.trim(), url: url.trim() }]); typed("", ""); }}>
            Add link
          </Button>
          <input ref={fileRef} type="file" className="hidden" aria-label={say.file}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void keepFile(f); }} />
          {clientId && (
            <Button variant="outline" size="sm" className="gap-1.5 text-xs" disabled={uploading || !!kept?.saving} onClick={() => fileRef.current?.click()}>
              <Paperclip size={13} aria-hidden /> {uploading ? "Uploading…" : "Upload a file"}
            </Button>
          )}
          {clientId && stored === null && (
            <Button variant="outline" size="sm" className="text-xs" disabled={reading} onClick={readStored}>
              {reading ? "Reading the documents…" : "Choose a stored document"}
            </Button>
          )}
        </div>
      )}
      {!readOnly && !full && stored !== null && (
        <div className="mt-2">
          <label htmlFor={pickerId} className="mb-1 block text-xs text-ps-label">A document this client already has</label>
          <Combobox<ClientDocumentRow>
            id={pickerId}
            value={null}
            options={stored.filter((d) => !value.some((k) => k.document_id === d.id))}
            onChange={(d) => { if (d && !Array.isArray(d)) onChange([...value, { name: d.file_name, document_id: d.id }]); }}
            getOptionId={(d) => d.id}
            getLabel={(d) => d.description || d.file_name}
            getSecondary={(d) => [d.description ? d.file_name : null, d.doc_type, formatDate(d.created_at)].filter(Boolean).join(" · ")}
            getSearchFields={(d) => [d.description, d.file_name, d.doc_type, d.folder, d.financial_year].filter((x): x is string => !!x)}
            placeholder={stored.length === 0 ? "This client has no stored documents yet" : "Search by name, type or folder"}
            emptyText="No stored document has that name"
            disabled={stored.length === 0}
          />
        </div>
      )}
      {sent && <UploadProgress progress={sent} what="the file" />}
      {notice && <p role="status" className="mt-1 text-xs text-ps-label">{notice}</p>}
      {error && <p role="alert" className="mt-1 text-xs text-state-problem">{error}</p>}
      {!draft && <p className="mt-1 text-3xs text-ps-hint">
        {readOnly
          ? value.length > 0
            ? say.frozen
            : say.none
          : full
            ? `${say.full} can keep ${MOST_DOCUMENTS} documents.`
            : say.hint}
      </p>}
    </div>
  );
}
