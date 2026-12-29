"use client";

import { Button } from "@/components/ui/button";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { useEffect, useRef, useState } from "react";
import { Upload, Download, Trash2, FolderOpen } from "lucide-react";
import { AcceptanceDialog } from "@/components/documents/AcceptanceDialog";
import { Modal } from "@/components/ui/modal";
import { Card } from "@/components/ui/card";
import { TableSkeleton } from "@/components/ui/skeleton";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { api } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import type { ClientDocumentList } from "@/lib/api";
import { writeTimelineEvent } from "@/lib/services/timeline";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { formatDate } from "@/lib/dates/format";
import { sameFileNotice } from "@/lib/documents/sameFile";
import { useToast } from "@/components/ui/use-toast";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { usePermissions } from "@/lib/auth/AuthContext";
import { DeletedDocuments } from "@/components/documents/DeletedDocuments";
import { DocumentDetailsDialog } from "@/components/documents/DocumentDetailsDialog";
import { DocumentTypesDialog } from "@/components/documents/DocumentTypesDialog";
import { Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
import type { ClientDocumentType } from "@/lib/api";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

interface ClientDocument {
  id: string;
  file_name: string;
  // client_documents as it actually is: migration 023 declares
  // label/storage_path/file_size_bytes, but 014 created the table first and
  // 023 uses CREATE TABLE IF NOT EXISTS, so 023 was a silent no-op. The live
  // columns are description/file_path/file_size.
  description: string | null;
  file_path: string;
  file_size: number | null;
  mime_type: string | null;
  created_at: string;
  version: number | null;
  parent_document_id: string | null;
  // POST-A-203: the folder within the client (null is the top level), the type it is filed under and its financial year.
  folder?: string | null;
  doc_type?: string | null;
  financial_year?: string | null;
}

/** The folder filter's two choices that are not a folder: every document, and the client's top level. */
const ALL = "__all__";
const TOP = "__top__";

/** The document's display name, and the key version history groups on.
 *
 * `description` holds the user-supplied label — this page's upload form makes
 * it required, so anything uploaded here has one. Rows created elsewhere may
 * not, and a null would crash the .toLowerCase() comparisons below and take the
 * page with it, so the file name is the fallback. */
function docLabel(doc: ClientDocument): string {
  return doc.description ?? doc.file_name;
}

function formatFileSize(bytes: number | null): string {
  if (!bytes) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function DocumentsPage() {
  // Deleting a document asks `document` `delete`, a Partner's alone; Delete was drawn to every member, who was refused (POST-A-455).
  const mayDeleteDocument = usePermissions().can("document", "delete");
  // Asking a client to accept a stored PDF from a link (POST-A-202) is a document write.
  const mayAskAcceptance = usePermissions().can("document", "write");
  const [acceptanceFor, setAcceptanceFor] = useState<ClientDocument | null>(null);
  // Renaming, moving, filing under a type and adding the firm's own types are document writes (POST-A-203).
  const mayWriteDocument = usePermissions().can("document", "write");
  // A timeline event records WHEN SOMETHING HAPPENED, so its financial year is
  // the one we are actually in. It used to be whatever year the client header
  // was set to, which meant browsing back to FY 2024-25 and then marking a
  // filing done today stamped the event into 2024-25 and hid it from this
  // year's feed. The year filter below chooses documents by the year stored on
  // each (POST-A-203) and has nothing to do with the header's year, so neither
  // moves the year a timeline event is stamped with.
  const { clientId } = useClientNav();
  const { toast } = useToast();
  const [documents, setDocuments] = useState<ClientDocument[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "client genuinely has no documents" —
  // a masked failure here reads as an empty document store, which it may not be.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadLabel, setUploadLabel] = useState("");
  const [uploading, setUploading] = useState(false);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [deletingDocId, setDeletingDocId] = useState<string | null>(null);
  // Bumped after a delete, so the Deleted documents list below reads again (POST-B-017).
  const [deletedVersion, setDeletedVersion] = useState(0);
  const [actionError, setActionError] = useState<string | null>(null);
  // The server's bound on a file, as it served it with the list; the form states it only once it is known.
  const [maxUploadMb, setMaxUploadMb] = useState<number | null>(null);
  const [versionPromptDoc, setVersionPromptDoc] = useState<ClientDocument | null>(null);
  const [showVersionHistory, setShowVersionHistory] = useState<string | null>(null);
  const [versionHistory, setVersionHistory] = useState<ClientDocument[]>([]);
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = rowBusy || uploading;
  const fileInputRef = useRef<HTMLInputElement>(null);
  // POST-A-203: the types and folders the server served with the list, the three filters, and the two dialogs.
  const [categories, setCategories] = useState<string[]>([]);
  const [builtIn, setBuiltIn] = useState<string[]>([]);
  const [firmTypes, setFirmTypes] = useState<ClientDocumentType[]>([]);
  const [folders, setFolders] = useState<string[]>([]);
  const [folderFilter, setFolderFilter] = useState<string>(ALL);
  const [typeFilter, setTypeFilter] = useState<string>("");
  const [yearFilter, setYearFilter] = useState<string>("");
  const [uploadFolder, setUploadFolder] = useState("");
  const [uploadType, setUploadType] = useState("Other");
  const [uploadYear, setUploadYear] = useState("");
  const [detailsFor, setDetailsFor] = useState<ClientDocument | null>(null);
  const [showTypes, setShowTypes] = useState(false);
  // Choosing rows to draw by what the server stored on each; every total on this tab stays the whole list's.
  const shown = documents.filter((d) =>
    (folderFilter === ALL || (folderFilter === TOP ? !d.folder : d.folder === folderFilter))
    && (!typeFilter || d.doc_type === typeFilter)
    && (!yearFilter || d.financial_year === yearFilter));
  const yearsInUse = Array.from(new Set(documents.map((d) => d.financial_year).filter((y): y is string => !!y))).sort().reverse();

  async function loadDocuments() {
    setRowBusy(true);
    try {
    if (!clientId) return;
    setLoading(true);
    try {
      // Asked of the server (POST-A-010): it reads every document of the client, newest first, in pages of its own
      // (a response is cut at about a thousand rows without a word), after the Documents permission and the client
      // assignment. A refusal or an unreadable body is an error here, never an empty list of documents.
      const res = await api.clientDocuments.list(clientId);
      if (!res?.success) throw new Error(res?.error ?? "Couldn't load documents.");
      const body = objectWithLists<ClientDocumentList>(res.data, "documents");
      if (!body) throw new Error("The list of documents came back in a shape this screen cannot read.");
      const data = body.documents as ClientDocument[];
      setMaxUploadMb(typeof body.max_upload_bytes === "number" ? Math.floor(body.max_upload_bytes / (1024 * 1024)) : null);
      setCategories(Array.isArray(body.categories) ? body.categories : []);
      setBuiltIn(Array.isArray(body.built_in_categories) ? body.built_in_categories : []);
      setFirmTypes(Array.isArray(body.firm_types) ? body.firm_types : []);
      setFolders(Array.isArray(body.folders) ? body.folders : []);
      setDocuments(data);
      setLoadError(null);
    } catch (e) {
      setDocuments([]);
      setLoadError(e instanceof Error ? e.message : "Couldn't load documents.");
    } finally {
      setLoading(false);
    }
  } finally { setRowBusy(false); }
  }

  useEffect(() => {
    if (clientId && clientId !== "_placeholder") loadDocuments();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId]);

  async function handleUploadDocument(asNewVersion = false, parentDoc: ClientDocument | null = null) {
    if (!uploadFile || !uploadLabel.trim() || !clientId) return;

    if (!asNewVersion && !parentDoc) {
      const existing = documents.find(
        (d) => docLabel(d).toLowerCase() === uploadLabel.trim().toLowerCase() && !d.parent_document_id
      );
      if (existing) { setVersionPromptDoc(existing); return; }
    }

    setUploading(true);
    setUploadError(null);
    try {
      // The server bounds the file, checks its bytes against its type, names it, stores it under the firm and client and
      // writes the record (or removes the file again); a new version names its parent and the server numbers it.
      const form = new FormData();
      form.append("file", uploadFile);
      form.append("client_id", clientId);
      form.append("description", uploadLabel.trim());
      if (parentDoc) {
        // A new version keeps its parent's folder and type unless the form changed them (the server applies the same rule).
        form.append("parent_document_id", parentDoc.id);
      } else {
        form.append("doc_type", uploadType);
        if (uploadFolder.trim()) form.append("folder", uploadFolder.trim());
        if (uploadYear) form.append("financial_year", uploadYear);
      }
      const same = sameFileNotice((await api.clientDocuments.upload(form, setSent)).data?.same_file_as);
      if (same) toast(same);

      setShowUploadModal(false);
      setUploadFile(null);
      setUploadLabel("");
      setUploadYear("");
      await loadDocuments();

      // Emit timeline event
      try {
        await writeTimelineEvent({
          client_id: clientId,
          financial_year: getCurrentFinancialYear(),
          category: "document",
          event_type: asNewVersion ? "document_version_uploaded" : "document_uploaded",
          severity: "info",
          title: asNewVersion
            ? `New version uploaded: ${uploadLabel.trim()}`
            : `Document uploaded: ${uploadLabel.trim()}`,
          description: `${uploadFile.name} (${formatFileSize(uploadFile.size)})`,
        });
      } catch { /* timeline is non-blocking */ }
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      setSent(null);
    }
  }

  async function handleDownloadDocument(doc: ClientDocument) {
    setRowBusy(true);
    try {
      // A link minted now by the server, after it has checked the document is in the caller's firm and clients.
      const res = await api.clientDocuments.downloadUrl(doc.id);
      if (res?.data?.download_url) window.open(res.data.download_url, "_blank");
      else setActionError(res?.error ?? "The link to this document could not be made.");
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "The link to this document could not be made.");
    } finally { setRowBusy(false); }
  }

  async function handleDeleteDocument(doc: ClientDocument) {
    if (!(await confirmDialog({ message: `Delete "${docLabel(doc)}"? It moves to Deleted documents on the client's Documents tab, where a Partner can restore it.`, danger: true, confirmLabel: "Delete" }))) return;
    setDeletingDocId(doc.id);
    setActionError(null);
    try {
      // Asked of the server (POST-A-010): it marks the record deleted and keeps the file, so a Partner can restore it
      // (POST-B-017), and refuses, with the reason, when something still points at the record. The line leaves the page, and
      // the timeline records the deletion, only after the server has said it is deleted; every refusal arrives as the
      // server's own sentence.
      await api.clientDocuments.remove(doc.id);
      setDocuments((prev) => prev.filter((d) => d.id !== doc.id));
      setDeletedVersion((n) => n + 1);

      // Emit timeline event
      try {
        await writeTimelineEvent({
          client_id: clientId,
          financial_year: getCurrentFinancialYear(),
          category: "document",
          event_type: "document_deleted",
          severity: "warning",
          title: `Document deleted: ${docLabel(doc)}`,
        });
      } catch { /* timeline is non-blocking */ }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "This document was not deleted.");
    } finally {
      setDeletingDocId(null);
    }
  }

  async function handleViewVersionHistory(label: string) {
    const history = documents.filter((d) => docLabel(d).toLowerCase() === label.toLowerCase());
    setVersionHistory(history);
    setShowVersionHistory(label);
  }

  const list = useList(shown, {
    label: (d) => docLabel(d),
    file: (d) => d.file_name,
    size: (d) => d.file_size,
    uploaded: (d) => d.created_at,
    kept: (d) => `${d.folder ?? ""} ${d.doc_type ?? ""}`,
  });
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
      {/* On a phone the count and the two buttons stack; from a tablet's width they share one row. */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <h2 className="text-sm font-semibold text-ps-body">
          Documents ({loading ? "…" : documents.length})
          {!loading && shown.length !== documents.length && (
            <span className="ml-2 text-xs font-normal text-ps-label">{shown.length} shown</span>
          )}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {mayWriteDocument && (
            <button onClick={() => setShowTypes(true)}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
              Manage types
            </button>
          )}
          {mayWriteDocument && (
            <button
              onClick={() => {
                setShowUploadModal(true); setUploadError(null);
                setUploadFolder(folderFilter !== ALL && folderFilter !== TOP ? folderFilter : "");
              }}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
            >
              <Upload size={13} /> Upload Document
            </button>
          )}
        </div>
      </div>

      {!loading && !loadError && documents.length > 0 && (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <Select aria-label="Folder" size="sm" value={folderFilter} onChange={(e) => setFolderFilter(e.target.value)}>
            <option value={ALL}>All folders</option>
            <option value={TOP}>Top level only</option>
            {folders.map((f) => <option key={f} value={f}>{f}</option>)}
          </Select>
          <Select aria-label="Type" size="sm" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
            <option value="">All types</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
          <Select aria-label="Financial year" size="sm" value={yearFilter} onChange={(e) => setYearFilter(e.target.value)}>
            <option value="">All years</option>
            {yearsInUse.map((y) => <option key={y} value={y}>FY {y}</option>)}
          </Select>
        </div>
      )}

      {actionError && <Callout tone="problem">{actionError}</Callout>}

      {loading ? (
        <TableSkeleton cols={5} rows={5} />
      ) : loadError ? (
        <div className="bg-white rounded-xl border border-state-problem-border px-5 py-12 text-center space-y-2">
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button disabled={actionInFlight} onClick={loadDocuments} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : documents.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<FolderOpen size={32} />}
            title="No documents uploaded yet"
            description="Keep this client's returns, notices, Form 16 and other files here, with a label so they can be found again."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["document", "write"]} icon={<Upload size={14} />} label="Upload Document"
                  onClick={() => { setShowUploadModal(true); setUploadError(null); }} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <Card>
          <ListSearch list={list} label="Search the documents" />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                  <SortTh list={list} by="label" className="px-5 py-3 text-left font-semibold">Label</SortTh>
                  <SortTh list={list} by="file" className="px-3 py-3 text-left font-semibold">File Name</SortTh>
                  <SortTh list={list} by="size" className="px-3 py-3 text-left font-semibold">Size</SortTh>
                  <SortTh list={list} by="uploaded" className="px-3 py-3 text-left font-semibold">Uploaded</SortTh>
                  <th className="px-5 py-3 text-left font-semibold">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {shown.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-5 py-8 text-center text-xs text-ps-hint">
                      <div>No document matches these choices. Choose All folders, All types and All years to see every document.</div>
                    </td>
                  </tr>
                )}
                {list.rows.map((doc) => {
                  const versionCount = documents.filter(
                    (d) => docLabel(d).toLowerCase() === docLabel(doc).toLowerCase()
                  ).length;
                  return (
                    <tr key={doc.id} className="hover:bg-ps-bg">
                      <td className="px-5 py-3 text-sm font-medium text-ps-ink">
                        <div className="flex items-center gap-2">
                          {docLabel(doc)}
                          {(doc.version ?? 1) > 1 && (
                            <span className="text-xs bg-brand-surface text-brand px-1.5 py-0.5 rounded font-mono">
                              v{doc.version}
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 text-xs font-normal text-ps-label break-words">
                          {[doc.folder ? `In ${doc.folder}` : null, doc.doc_type, doc.financial_year ? `FY ${doc.financial_year}` : null]
                            .filter(Boolean).join(" · ")}
                        </p>
                      </td>
                      <td className="px-3 py-3 text-xs text-ps-label font-mono max-w-[200px] truncate">
                        {doc.file_name}
                      </td>
                      <td className="px-3 py-3 text-xs text-ps-label">{formatFileSize(doc.file_size)}</td>
                      <td className="px-3 py-3 text-xs text-ps-label whitespace-nowrap">
                        {formatDate(doc.created_at)}
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-2 flex-wrap">
                          <button disabled={actionInFlight}
                            onClick={() => handleDownloadDocument(doc)}
                            className="flex items-center gap-1 text-xs text-link hover:underline"
                          >
                            <Download size={12} /> Download
                          </button>
                          {(doc.mime_type === "application/pdf" || doc.file_name.toLowerCase().endsWith(".pdf")) && (
                            <button onClick={() => setAcceptanceFor(doc)} className="flex items-center gap-1 text-xs text-link hover:underline">
                              Client acceptance
                            </button>
                          )}
                          {mayWriteDocument && (
                            <button disabled={actionInFlight} onClick={() => setDetailsFor(doc)}
                              className="flex items-center gap-1 text-xs text-link hover:underline">
                              Details
                            </button>
                          )}
                          {versionCount > 1 && (
                            <button
                              onClick={() => handleViewVersionHistory(docLabel(doc))}
                              className="flex items-center gap-1 text-xs text-link hover:underline"
                            >
                              History
                            </button>
                          )}
                          {mayDeleteDocument && (
                            <Button variant="plain" size="none" spinner={false}
                              onClick={() => handleDeleteDocument(doc)}
                              disabled={deletingDocId === doc.id}
                              className="flex items-center gap-1 text-xs text-state-problem hover:underline disabled:opacity-40"
                            >
                              <Trash2 size={12} /> {deletingDocId === doc.id ? "Deleting…" : "Delete"}
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}

                <NoMatchRow list={list} span={5} />
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {mayDeleteDocument && clientId && (
        <DeletedDocuments clientId={clientId} refreshKey={deletedVersion} onRestored={() => { void loadDocuments(); }} />
      )}

      {/* Upload Modal */}
      {showUploadModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
        // Cancel are held while its own request is out.
        <Modal title="Upload Document" maxWidthClass="max-w-md" onClose={() => { if (!uploading) { setShowUploadModal(false); setUploadFile(null); setUploadLabel(""); } }}
          footer={<>
            <button disabled={uploading}
              onClick={() => { setShowUploadModal(false); setUploadFile(null); setUploadLabel(""); }}
              className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-40"
            >
              Cancel
            </button>
            <Button variant="plain" size="none" spinner={false}
              onClick={() => handleUploadDocument()}
              disabled={actionInFlight || !uploadFile || !uploadLabel.trim()}
              className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40"
            >
              {uploading ? "Uploading…" : "Upload"}
            </Button>
          </>}>
        <div className="space-y-3">
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Label *</label>
            <input aria-label="Label"
              type="text"
              value={uploadLabel}
              onChange={(e) => setUploadLabel(e.target.value)}
              placeholder="e.g. GSTR-9 FY 2024-25, ITR AY 2024-25"
              className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">File *{maxUploadMb ? ` (max ${maxUploadMb} MB)` : ""}</label>
            <input aria-label="File to upload"
              ref={fileInputRef}
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.xlsx,.xls,.csv,.doc,.docx,.txt,.zip"
              onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
              className="w-full text-sm text-ps-label file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:bg-brand-surface file:text-brand hover:file:bg-brand-light"
            />
            {uploadFile && (
              <p className="text-xs text-ps-hint mt-1">{uploadFile.name} — {formatFileSize(uploadFile.size)}</p>
            )}
          </div>
          <div>
            <label htmlFor="upload-folder" className="block text-xs font-medium text-ps-body mb-1">Folder</label>
            <input id="upload-folder" type="text" list="upload-folders" value={uploadFolder} maxLength={200}
              onChange={(e) => setUploadFolder(e.target.value)} placeholder="Top level, or e.g. Audit 2025-26/Bank"
              className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            <datalist id="upload-folders">{folders.map((f) => <option key={f} value={f} />)}</datalist>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="upload-type" className="block text-xs font-medium text-ps-body mb-1">Type</label>
              <Select id="upload-type" value={uploadType} onChange={(e) => setUploadType(e.target.value)}>
                {(categories.length ? categories : ["Other"]).map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </div>
            <YearPicker label="Financial year" value={uploadYear} onChange={setUploadYear} placeholder="Not set" />
          </div>
          <p className="text-xs text-ps-hint">A new version of an existing document keeps that document&apos;s folder and type.</p>
          {uploadError && <Callout tone="problem">{uploadError}</Callout>}
        </div>
        <UploadProgress progress={sent} what="the document" />
        </Modal>
      )}

      {/* Version Prompt Modal */}
      {versionPromptDoc && (
        <Modal title="Document already exists" onClose={() => setVersionPromptDoc(null)}>
          <p className="text-xs text-ps-label">
            A document with the label <strong>{docLabel(versionPromptDoc)}</strong> already exists (v{versionPromptDoc.version ?? 1}).
            Upload as a new version?
          </p>
          <div className="flex gap-3 justify-end">
            <button onClick={() => setVersionPromptDoc(null)} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">
              Cancel
            </button>
            <Button variant="plain" size="none" spinner={false}
              onClick={() => { setVersionPromptDoc(null); return handleUploadDocument(false, null); }}
              className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg"
            >
              Upload as New
            </Button>
            <Button variant="plain" size="none" spinner={false}
              onClick={() => { const doc = versionPromptDoc; setVersionPromptDoc(null); return handleUploadDocument(true, doc); }}
              className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover"
            >
              New Version
            </Button>
          </div>
        </Modal>
      )}

      {detailsFor && (
        <DocumentDetailsDialog doc={detailsFor} categories={categories} folders={folders}
          onClose={() => setDetailsFor(null)}
          onSaved={() => { setDetailsFor(null); void loadDocuments(); }} />
      )}
      {showTypes && (
        <DocumentTypesDialog builtIn={builtIn} firmTypes={firmTypes}
          onClose={() => setShowTypes(false)} onChanged={() => { void loadDocuments(); }} />
      )}

      {/* Version History Modal */}
      {showVersionHistory && (
        <Modal title={`Version History — ${showVersionHistory}`} maxWidthClass="max-w-lg" onClose={() => setShowVersionHistory(null)}>
          <div className="space-y-2">
            {versionHistory.map((v) => (
              <div key={v.id} className="flex items-center justify-between py-2 border-b border-ps-border last:border-0">
                <div>
                  <span className="text-xs bg-brand-surface text-brand px-1.5 py-0.5 rounded font-mono mr-2">v{v.version ?? 1}</span>
                  <span className="text-xs text-ps-label">{v.file_name}</span>
                </div>
                <span className="text-xs text-ps-hint">
                  {formatDate(v.created_at)}
                </span>
              </div>
            ))}
          </div>
        </Modal>
      )}
      {acceptanceFor && (
        <AcceptanceDialog document={acceptanceFor} mayWrite={mayAskAcceptance} onClose={() => setAcceptanceFor(null)} />
      )}
    </div>
  );
}
