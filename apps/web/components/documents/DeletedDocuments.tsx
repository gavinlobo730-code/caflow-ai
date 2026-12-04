"use client";

/**
 * A client's deleted documents, and Restore (POST-B-017).
 *
 * A delete keeps the document, with who deleted it and when (migration 796), so a slip can be undone. Shown only to a person who
 * may delete a document (a Partner's permission), because restoring undoes a delete; the server asks the same permission. A list
 * that could not be read says so and is never drawn as "none deleted". Nothing here removes a file: the server keeps every
 * deleted document until the keeping period is settled.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { RotateCcw } from "lucide-react";
import { api, type DeletedClientDocumentRow } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";

export function DeletedDocuments({ clientId, refreshKey, onRestored }: {
  clientId: string;
  /** Changes when a document was just deleted on the page, so the list reads again. */
  refreshKey: number;
  onRestored: () => void;
}) {
  const [rows, setRows] = useState<DeletedClientDocumentRow[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const busy = useRef(false);

  const load = useCallback(async () => {
    setFailed(null);
    try {
      const res = await api.clientDocuments.deleted(clientId);
      if (!res.success) throw new Error(res.error ?? "The deleted documents could not be read.");
      setRows(arrayOrEmpty<DeletedClientDocumentRow>(res.data?.documents));
    } catch (e) {
      setFailed(e instanceof Error && e.message ? e.message : "The deleted documents could not be read.");
    } finally {
      setLoaded(true);
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load, refreshKey]);

  async function restore(doc: DeletedClientDocumentRow) {
    if (busy.current) return;
    busy.current = true;
    setRestoringId(doc.id);
    setActionError(null);
    try {
      const res = await api.clientDocuments.restore(doc.id);
      if (!res.success) throw new Error(res.error ?? "This document was not restored.");
      setRows((prev) => prev.filter((d) => d.id !== doc.id));
      onRestored();
    } catch (e) {
      setActionError(e instanceof Error && e.message ? e.message : "This document was not restored.");
    } finally {
      busy.current = false;
      setRestoringId(null);
    }
  }

  if (!loaded) return null;
  return (
    <section className="space-y-2" aria-labelledby="deleted-documents-heading">
      <h3 id="deleted-documents-heading" className="text-xs font-semibold text-ps-body">
        Deleted documents {failed ? "" : `(${rows.length})`}
      </h3>
      {failed ? (
        <Callout tone="problem">The deleted documents could not be read ({failed}), so this is not a list of none.</Callout>
      ) : rows.length === 0 ? (
        <p className="text-2xs text-ps-hint">
          Nothing has been deleted for this client. A document you delete is kept here, and can be restored.
        </p>
      ) : (
        <>
          {actionError && <Callout tone="problem">{actionError}</Callout>}
          <ul className="divide-y divide-ps-border rounded-lg border border-ps-border bg-white">
            {rows.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium text-ps-ink">{d.description ?? d.file_name}</p>
                  <p className="text-3xs text-ps-hint">
                    Deleted {formatDate(d.deleted_at)} by {d.deleted_by_name ?? "a member no longer recorded"}
                  </p>
                </div>
                <Button variant="plain" size="none" spinner={false} onClick={() => restore(d)} disabled={restoringId !== null}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-ps-border px-2.5 py-1 text-2xs text-ps-label hover:bg-ps-bg disabled:opacity-50">
                  <RotateCcw size={12} /> {restoringId === d.id ? "Restoring…" : "Restore"}
                </Button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
