"use client";

/**
 * The documents kept with a sales invoice (POST-B-202): the purchase order or work order it was billed under, as a link or as a file.
 *
 * A file goes into the practice's document store the moment it is chosen and is kept here BY ITS ID: the store's own link is signed and expires
 * within the hour, so it is asked for when somebody opens it. The list itself is saved with the invoice, and is frozen with its particulars when
 * the invoice is issued. A link typed and not yet added is reported to the editor (`onUnadded`), so a save never drops it without a word.
 */
import { useRef, useState } from "react";
import { ExternalLink, Paperclip } from "lucide-react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import type { KeptDocument } from "@/lib/documents/keptDocuments";
import { UploadProgress } from "@/components/ui/upload-progress";
import { Button } from "@/components/ui/button";

const box = "flex-1 max-sm:basis-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand";
/** `domain/attachments.MAX_ATTACHMENTS`, and the database's own limit. */
export const MOST_DOCUMENTS = 20;

export function KeptDocuments({ clientId, value, onChange, readOnly, onUnadded, draft }: {
  clientId: string;
  value: KeptDocument[];
  onChange: (next: KeptDocument[]) => void;
  readOnly: boolean;
  onUnadded: (typed: boolean) => void;
  /** Shown read-only for a draft (the drawer): nothing has been issued, so nothing is said to be frozen. */
  draft?: boolean;
}) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [uploading, setUploading] = useState(false);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const full = value.length >= MOST_DOCUMENTS;

  function typed(nextName: string, nextUrl: string) {
    setName(nextName);
    setUrl(nextUrl);
    onUnadded(nextName.trim() !== "" || nextUrl.trim() !== "");
  }

  async function keepFile(file: File) {
    setUploading(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("client_id", clientId);
      form.append("doc_type", "Other");
      // The client's documents, the store the save looks in (`named_row_ownership.attachments_are_the_clients`); /api/documents is another one.
      const id = (await api.clientDocuments.upload(form, setSent)).data?.document?.id;
      if (!id) throw new Error("The file was uploaded, but the server did not say where it is. Look for it in the client's documents.");
      onChange([...value, { name: file.name, document_id: id }]);
    } catch (e) {
      setError(failureSentence(e, "The file could not be kept."));
    } finally {
      setSent(null);
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";   // the same file again must be a change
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
      <p className="block text-xs font-medium text-ps-label mb-1">Documents kept with this invoice</p>
      {value.length > 0 && (
        <ul className="mb-2 space-y-1">
          {value.map((d, i) => (
            <li key={d.document_id ?? `${d.url}-${i}`} className="flex items-center gap-2 rounded-lg bg-ps-bg px-2.5 py-1.5 text-xs">
              <Paperclip size={12} className="shrink-0 text-ps-hint" aria-hidden />
              <button type="button" onClick={() => open(d)} disabled={opening} className="inline-flex min-w-0 flex-1 items-center gap-1 text-left text-link hover:underline">
                <span className="truncate">{d.name}</span>
                <ExternalLink size={10} className="shrink-0 text-ps-hint" aria-hidden />
              </button>
              {!readOnly && (
                <button type="button" aria-label={`Remove ${d.name}`} onClick={() => onChange(value.filter((_, j) => j !== i))}
                  className="shrink-0 text-ps-hint hover:text-state-problem">×</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && !full && (
        <div className="flex flex-wrap items-center gap-2">
          <input value={name} aria-label="Document name" placeholder="Purchase order 44" onChange={(e) => typed(e.target.value, url)} className={box} />
          <input value={url} aria-label="Document link" placeholder="https://…" onChange={(e) => typed(name, e.target.value)} className={box} />
          <Button variant="outline" size="sm" className="text-xs" disabled={!name.trim() || !url.trim()}
            onClick={() => { onChange([...value, { name: name.trim(), url: url.trim() }]); typed("", ""); }}>
            Add link
          </Button>
          <input ref={fileRef} type="file" className="hidden" aria-label="File to keep with this invoice"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void keepFile(f); }} />
          <Button variant="outline" size="sm" className="gap-1.5 text-xs" disabled={uploading} onClick={() => fileRef.current?.click()}>
            <Paperclip size={13} aria-hidden /> {uploading ? "Uploading…" : "Upload a file"}
          </Button>
        </div>
      )}
      {sent && <UploadProgress progress={sent} what="the file" />}
      {error && <p role="alert" className="mt-1 text-xs text-state-problem">{error}</p>}
      {!draft && <p className="mt-1 text-3xs text-ps-hint">
        {readOnly
          ? value.length > 0
            ? "Kept as they were when the invoice was issued."
            : "None were kept when this invoice was issued."
          : full
            ? `An invoice can keep ${MOST_DOCUMENTS} documents.`
            : "The purchase order or work order behind this invoice. Not printed on it and not sent to the customer. A file is also in the client's documents."}
      </p>}
    </div>
  );
}
