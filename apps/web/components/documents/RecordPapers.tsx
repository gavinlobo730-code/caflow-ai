"use client";

/**
 * The papers kept behind a record, read from the server and changed there one at a time (POST-A-736). `KeptDocuments` draws the list, the link boxes, the
 * upload and the picker, as it does on an invoice; what differs is that these are saved the moment they are added, because the record itself is not being
 * edited: a receipt is posted and an asset is on the register when its paper turns up.
 */
import { useEffect, useState } from "react";
import { Paperclip } from "lucide-react";
import { api } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { KeptDocument } from "@/lib/documents/keptDocuments";
import { PAPER_KINDS, paperChanged, type PaperKind, type RecordPapers as Papers } from "@/lib/documents/recordPapers";
import { KeptDocuments } from "@/components/documents/KeptDocuments";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Modal } from "@/components/ui/modal";

function readPapers(res: { success: boolean; data?: unknown; error?: string | null }): Papers {
  const d = objectOrNull<Papers>(res.data);
  if (!res.success || !d) throw new Error(res.error || "The papers could not be read.");
  return { documents: arrayOrEmpty<KeptDocument>(d.documents), unreadable: d.unreadable ?? null, client_id: d.client_id ?? null, can_remove: d.can_remove !== false };
}

export function RecordPapers({ kind, recordId, heading = true }: { kind: PaperKind; recordId: string; heading?: boolean }) {
  const { can } = usePermissions();
  const mayChange = can(PAPER_KINDS[kind].change[0], PAPER_KINDS[kind].change[1]);
  const [papers, setPapers] = useState<Papers | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.keptDocuments.of(kind, recordId)
      .then((res) => { if (live) setPapers(readPapers(res)); })
      .catch((e) => { if (live) setError(failureSentence(e, "The papers kept with this record could not be read.", "read")); });
    return () => { live = false; };
  }, [kind, recordId]);

  async function change(next: KeptDocument[]) {
    const did = papers && paperChanged(papers.documents, next);
    if (!did || saving) return;
    setSaving(true);
    setError(null);
    try {
      setPapers(readPapers("added" in did
        ? await api.keptDocuments.keep(kind, recordId, did.added)
        : await api.keptDocuments.takeOff(kind, recordId, did.removed)));
    } catch (e) {
      setError(failureSentence(e, "added" in did ? "The paper was not kept." : "The paper was not taken off."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-2">
      {papers === null && !error && <LoadingRegion label="Loading the papers"><SkeletonText lines={2} /></LoadingRegion>}
      {papers?.unreadable && <p role="alert" className="text-xs text-state-problem">What is stored here could not be read, so nothing is listed: {papers.unreadable}</p>}
      {papers && !papers.unreadable && (
        <KeptDocuments
          clientId={papers.client_id}
          value={papers.documents}
          onChange={change}
          readOnly={!mayChange}
          onUnadded={() => { /* nothing else is saved here, so a link half typed is lost to no save */ }}
          kept={{ kind, canRemove: papers.can_remove, saving, heading }}
        />
      )}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
    </div>
  );
}

/** The papers of one row of a list, in a dialog. `label` names the row, because the list behind it is out of sight. */
export function RecordPapersDialog({ kind, recordId, label, onClose }: { kind: PaperKind; recordId: string; label: string; onClose: () => void }) {
  return (
    <Modal title={`Papers kept with ${PAPER_KINDS[kind].what} ${label}`.trim()} onClose={onClose} maxWidthClass="max-w-xl">
      <RecordPapers kind={kind} recordId={recordId} heading={false} />
    </Modal>
  );
}

/** A row's own way in: "Papers", which opens the dialog. */
export function PapersButton({ kind, recordId, label, className = "text-2xs text-link hover:text-link-hover hover:underline" }: {
  kind: PaperKind; recordId: string; label: string; className?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={(e) => { e.stopPropagation(); setOpen(true); }} aria-label={`Papers kept with ${PAPER_KINDS[kind].what} ${label}`.trim()} className={`inline-flex items-center gap-1 whitespace-nowrap ${className}`}>
        <Paperclip size={11} aria-hidden /> Papers
      </button>
      {open && <RecordPapersDialog kind={kind} recordId={recordId} label={label} onClose={() => setOpen(false)} />}
    </>
  );
}
