"use client";

/**
 * RequestUpload: a client sends one file against one of their accountant's requests (POST-B-327).
 *
 * The owner decided on 29-11-2026 that a client may upload through the portal with limits: PDF, image and Excel files only, a size cap
 * per file, and every upload logged in the client's folder. The server holds every one of those rules
 * (`services/portal_upload_service`): it reads the file within its bound, recognises it by its bytes, stores it in the client's own
 * folder and refuses anything else in a sentence. This control decides nothing: the kinds offered by the file picker are the server's
 * list, served with the requests, and a refusal is shown in the server's own words. A second click while a file is on its way does
 * nothing, and the line under the button says how much has left the browser and then what the server answered.
 */
import { useId, useRef, useState } from "react";
import { Upload } from "lucide-react";
import { api, type PortalUploadAnswer, type PortalUploadPolicy } from "@/lib/api";
import { percentSent, type UploadProgress } from "@/lib/api/uploadWithProgress";

export function RequestUpload({
  requestId, title, clientId, policy, onSent,
}: {
  requestId: string;
  title: string;
  clientId?: string;
  /** The server's limits; with none (an older server), nothing is offered rather than a guess. */
  policy: PortalUploadPolicy | null;
  onSent: (answer: PortalUploadAnswer) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const [sending, setSending] = useState(false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [said, setSaid] = useState<{ tone: "ok" | "problem"; words: string } | null>(null);

  if (!policy) return null;

  async function send(file: File) {
    if (sending) return;
    setSending(true);
    setSaid(null);
    setProgress(null);
    try {
      const res = await api.portalSelf.uploadToRequest(requestId, file, clientId, setProgress);
      if (!res.success || !res.data) throw new Error(res.error ?? "The file was not sent. Please try again.");
      setSaid({ tone: "ok", words: `Sent ${res.data.document.file_name}. Your accountant has been told it has arrived.` });
      onSent(res.data);
    } catch (e) {
      setSaid({ tone: "problem", words: e instanceof Error && e.message ? e.message : "The file was not sent. Please try again." });
    } finally {
      setSending(false);
      setProgress(null);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <div className="flex flex-col items-start gap-1" data-request-upload={requestId}>
      <input
        ref={inputRef}
        id={inputId}
        type="file"
        className="sr-only"
        accept={policy.accepted.map((k) => `.${k}`).join(",")}
        aria-label={`Send a file for ${title}`}
        disabled={sending}
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void send(f); }}
      />
      <button
        type="button"
        onClick={() => { if (!sending) inputRef.current?.click(); }}
        disabled={sending}
        aria-controls={inputId}
        className="inline-flex items-center gap-1 rounded-md border border-ps-border px-2 py-1 text-2xs font-medium text-ps-ink hover:bg-ps-bg focus:outline-hidden focus-visible:ring-2 focus-visible:ring-brand disabled:cursor-not-allowed disabled:opacity-60"
      >
        <Upload size={12} aria-hidden />
        {sending ? (progress && percentSent(progress) !== null ? `Sending… ${percentSent(progress)}%` : "Sending…") : "Send a file"}
      </button>
      <span aria-live="polite" className={`text-3xs ${said?.tone === "problem" ? "text-state-problem" : "text-ps-label"}`}
        role={said?.tone === "problem" ? "alert" : undefined}>
        {said?.words ?? ""}
      </span>
    </div>
  );
}
