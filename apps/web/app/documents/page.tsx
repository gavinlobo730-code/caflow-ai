"use client";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { useState, useEffect, useRef, useMemo, useCallback, ChangeEvent } from "react";
import {
  FileText,
  Upload,
  Download,
  Trash2,
  Loader2,
} from "lucide-react";
import { api } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import type { ClientDocumentList, ClientDocumentRow } from "@/lib/api";
import { foldersByClient, foldersInUse } from "@/lib/documents/folders";
import { getClients } from "@/lib/data/clients";
import { sameFileNotice } from "@/lib/documents/sameFile";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/services/formatting";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { useToast } from "@/components/ui/use-toast";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import type { Client } from "@/lib/types";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { YearPicker } from "@/components/ui/year-picker";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";

// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FINANCIAL_YEARS = financialYearChoicesAround(null);
type FinancialYear = (typeof FINANCIAL_YEARS)[number];

/** What a delete does here, in the words the client's own Documents tab uses. */
const WHERE_IT_GOES = "It moves to Deleted documents on the client's Documents tab, where a Partner can restore it.";
const THEY_GO = "They move to Deleted documents on each client's Documents tab, where a Partner can restore them.";

// ─── Helpers ─────────────────────────────────────────────────────────────────

function formatBytes(bytes: number | null): string {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** What the person called it, or the file's own name where nobody gave it one. */
function docName(d: ClientDocumentRow): string {
  return d.description || d.file_name;
}

// ─── Upload Modal ─────────────────────────────────────────────────────────────

interface UploadModalProps {
  clients: Client[];
  /** The types a document may be filed under, as the server serves them: the six built in, then the firm's own. */
  categories: string[];
  /** The folders each client's documents are already in, by client. */
  folders: Record<string, string[]>;
  onClose: () => void;
  onUploaded: () => void;
}

function UploadModal({ clients, categories, folders, onClose, onUploaded }: UploadModalProps) {
  const [clientId, setClientId] = useState("");
  const [docType, setDocType] = useState("Other");
  // FROM THE CLOCK, NOT A LITERAL — FINANCIAL_YEARS[0] is the current FY
  // (financialYearChoicesAround sorts newest first); a hardcoded year goes
  // stale every 1 April with nothing saying so.
  const [financialYear, setFinancialYear] = useState<FinancialYear>(FINANCIAL_YEARS[0]);
  const [folder, setFolder] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { toast } = useToast();
  const fileRef = useRef<HTMLInputElement>(null);

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    setFile(e.target.files?.[0] ?? null);
  }

  async function handleUpload() {
    if (!file) { setError("Please select a file."); return; }
    if (!clientId) { setError("Please select a client."); return; }

    setUploading(true);
    setError(null);

    try {
      // The server stores the file under the firm and client, names it itself, bounds its size, checks its type
      // against its bytes, and writes the record; if the record cannot be written it removes the file again
      // (routers/client_documents.py). The browser neither holds the bucket nor writes the table.
      const form = new FormData();
      form.append("file", file);
      form.append("client_id", clientId);
      form.append("doc_type", docType);
      form.append("financial_year", financialYear);
      if (folder.trim()) form.append("folder", folder.trim());
      const same = sameFileNotice((await api.clientDocuments.upload(form, setSent)).data?.same_file_as);
      if (same) toast(same);

      onUploaded();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      setSent(null);
    }
  }

  return (
    // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
    // Cancel are held while its own request is out.
    <Modal title="Upload Document" maxWidthClass="max-w-md" onClose={() => { if (!uploading) onClose(); }}
      footer={<>
        <button
          onClick={onClose}
          disabled={uploading}
          className="rounded-lg border border-ps-border-strong px-4 py-2 text-sm font-medium text-ps-body hover:bg-ps-bg disabled:opacity-50"
        >
          Cancel
        </button>
        <Button variant="plain" size="none" spinner={false}
          onClick={handleUpload}
          disabled={uploading || !file}
          className="flex items-center gap-2 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50"
        >
          {uploading ? (
            <>
              <Loader2 size={14} className="animate-spin" />
              Uploading…
            </>
          ) : (
            <>
              <Upload size={14} />
              Upload
            </>
          )}
        </Button>
      </>}>
    <div className="space-y-4">
      {error && <Callout tone="problem">{error}</Callout>}

      {/* Client */}
      <div>
        <label className="mb-1 block text-sm font-medium text-ps-body">
          Client <span className="text-state-problem">*</span>
        </label>
        <div className="w-full">
          <ClientLookup
            clients={clients}
            value={clientId}
            onChange={setClientId}
            ariaLabel="Client"
            placeholder="Select client…"
            disabled={uploading}
          />
        </div>
      </div>

      {/* Document type */}
      <div>
        <label className="mb-1 block text-sm font-medium text-ps-body">
          Document Type <span className="text-state-problem">*</span>
        </label>
        <select aria-label="Document type"
          value={docType}
          onChange={(e) => setDocType(e.target.value)}
          className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm outline-none focus:border-brand"
          disabled={uploading}
        >
          {(categories.length ? categories : ["Other"]).map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>

      {/* Financial year */}
      <div>
        <label className="mb-1 block text-sm font-medium text-ps-body">
          Financial Year
        </label>
        <YearPicker value={financialYear} onChange={v => setFinancialYear(v as FinancialYear)}
        disabled={uploading} />
      </div>

      {/* Folder: a label on the record within the client, as on the client's own Documents tab (POST-A-203) */}
      <div>
        <label htmlFor="upload-folder" className="mb-1 block text-sm font-medium text-ps-body">Folder</label>
        <input id="upload-folder" type="text" value={folder} maxLength={200} onChange={(e) => setFolder(e.target.value)} disabled={uploading}
          list="upload-folders" placeholder="Top level, or e.g. Audit 2025-26/Bank"
          className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-sm outline-none focus:border-brand" />
        <datalist id="upload-folders">{(folders[clientId] ?? []).map((f) => <option key={f} value={f} />)}</datalist>
      </div>

      {/* File picker */}
      <div>
        <label className="mb-1 block text-sm font-medium text-ps-body">
          File <span className="text-state-problem">*</span>
        </label>
        <div
          onClick={() => !uploading && fileRef.current?.click()}
          className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-6 transition-colors ${
            file
              ? "border-brand bg-brand-surface"
              : "border-ps-border hover:border-brand-light hover:bg-ps-bg"
          } ${uploading ? "pointer-events-none opacity-60" : ""}`}
        >
          <input aria-label="File to upload"
            ref={fileRef}
            type="file"
            className="hidden"
            onChange={handleFileChange}
            accept=".pdf,.png,.jpg,.jpeg,.xlsx,.xls,.csv,.doc,.docx"
          />
          {file ? (
            <>
              <FileText className="h-6 w-6 text-brand" />
              <p className="text-sm font-medium text-brand">{file.name}</p>
              <p className="text-xs text-ps-label">{formatBytes(file.size)}</p>
            </>
          ) : (
            <>
              <Upload className="h-6 w-6 text-ps-hint" />
              <p className="text-sm font-medium text-ps-label">
                Click to browse or drop a file
              </p>
              <p className="text-xs text-ps-hint">PDF, Excel, Word, Images</p>
            </>
          )}
        </div>
      </div>
    </div>

    <div className="empty:hidden"><UploadProgress progress={sent} what="the document" /></div>
    </Modal>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<ClientDocumentRow[]>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);

  const [showUploadModal, setShowUploadModal] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  // The document whose link is being fetched: one at a time, so a second click does not open a second tab.
  const [downloading, setDownloading] = useState<string | null>(null);

  const { toast } = useToast();
  // Adding asks `document` `write` and deleting `delete` (a Partner's unless the grid says otherwise): nobody else is offered either.
  const { can } = usePermissions();
  const mayAdd = can("document", "write");
  const mayDelete = can("document", "delete");

  async function loadData() {
    setLoading(true);
    setPageError(null);
    try {
      const [clientList, listed] = await Promise.all([
        getClients(),
        api.clientDocuments.all(),
      ]);
      setClients(clientList);

      // Every document the caller may see, newest first: the server reads them in pages of its own (a response is cut
      // at about a thousand rows without a word) and narrows them to the clients the caller is assigned to. A refusal
      // or an unreadable body is an error on this screen, never an empty list of documents.
      if (!listed?.success) throw new Error(listed?.error ?? "Failed to load documents");
      const body = objectWithLists<ClientDocumentList>(listed.data, "documents");
      if (!body) throw new Error("The list of documents came back in a shape this screen cannot read.");
      setDocuments(body.documents);
      setCategories(Array.isArray(body.categories) ? body.categories : []);
    } catch (err) {
      setPageError(err instanceof Error ? err.message : "Failed to load documents");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, []);

  async function handleDelete(doc: ClientDocumentRow) {
    if (!(await confirmDialog({ message: `Delete "${docName(doc)}"? ${WHERE_IT_GOES}`, danger: true, confirmLabel: "Delete" }))) return;
    setDeleting(doc.id);
    try {
      await api.clientDocuments.remove(doc.id);
      setDocuments((prev) => prev.filter((d) => d.id !== doc.id));
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Delete failed", variant: "destructive" });
    } finally {
      setDeleting(null);
    }
  }

  // Bulk delete over the DataTable's selected rows (reuses the same
  // DELETE /api/client-documents/{id} call as the single-row action;
  // confirm dialog is handled by DataTable via the bulk action's `confirm`).
  const handleBulkDelete = useCallback(async (rows: ClientDocumentRow[]) => {
    const results = await Promise.all(
      rows.map((doc) =>
        api.clientDocuments.remove(doc.id)
          .then(() => true)
          .catch(() => false)
      )
    );
    await loadData();

    const failedCount = results.filter((ok) => !ok).length;
    if (failedCount > 0) {
      toast({
        variant: "destructive",
        title: "Some documents couldn't be deleted",
        description: `${rows.length - failedCount} of ${rows.length} deleted. ${failedCount} failed — please try again.`,
      });
      return false;
    }

    toast({
      title: "Documents deleted",
      description: `${rows.length} document${rows.length === 1 ? "" : "s"} deleted.`,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [toast]);

  async function handleDownload(doc: ClientDocumentRow) {
    setDownloading(doc.id);
    try {
      // A link minted now by the server, after it has checked the document is in the caller's firm and clients.
      const res = await api.clientDocuments.downloadUrl(doc.id);
      const url = res?.data?.download_url;
      if (!res?.success || !url) throw new Error(res?.error ?? "This document has no file to open.");
      window.open(url, "_blank");
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Download failed", variant: "destructive" });
    } finally {
      setDownloading(null);
    }
  }

  // Client lookup map — name resolution for the client column + search.
  const clientMap = useMemo(
    () => Object.fromEntries(clients.map((c) => [c.id, c.client_name])),
    [clients],
  );

  const clientName = (doc: ClientDocumentRow) =>
    doc.client_id ? clientMap[doc.client_id] ?? "Unknown" : "";

  const columns: Column<ClientDocumentRow>[] = useMemo(() => [
    {
      key: "file_name", header: "Document", accessor: (d) => (d.description ? `${d.description} ${d.file_name}` : d.file_name),
      searchable: true, sortable: true, sticky: true, hideable: false,
      render: (d) => (
        <div className="flex items-center gap-2">
          <FileText size={15} className="shrink-0 text-ps-hint" />
          <span className="min-w-0 max-w-[260px]">
            <span className="block truncate font-medium text-ps-ink" title={docName(d)}>{docName(d)}</span>
            {d.description && d.description !== d.file_name && (
              <span className="block truncate text-xs text-ps-label" title={d.file_name}>{d.file_name}</span>
            )}
          </span>
        </div>
      ),
    },
    {
      key: "client", header: "Client", accessor: (d) => clientName(d),
      searchable: true, sortable: true,
      render: (d) => <span className="text-ps-label">{d.client_id ? (clientMap[d.client_id] ?? "Unknown") : "—"}</span>,
    },
    {
      key: "doc_type", header: "Type", accessor: (d) => d.doc_type,
      sortable: true,
      // A document's type is a category, not a state: one quiet chip for every type. The eight colours this used to carry made a
      // capital-gains statement red and a rental agreement amber, as if each were a fault.
      render: (d) => (
        <span className="inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium bg-ps-muted text-ps-body">
          {d.doc_type}
        </span>
      ),
    },
    {
      key: "folder", header: "Folder", accessor: (d) => d.folder ?? "",
      searchable: true, sortable: true,
      render: (d) => <span className="text-ps-label">{d.folder || "—"}</span>,
    },
    {
      key: "financial_year", header: "Financial Year", accessor: (d) => d.financial_year ?? "",
      sortable: true,
      render: (d) => <span className="text-ps-label">{d.financial_year ?? "—"}</span>,
    },
    {
      key: "created_at", header: "Uploaded", accessor: (d) => d.created_at,
      sortable: true,
      render: (d) => <span className="text-ps-label">{formatDate(d.created_at)}</span>,
    },
    {
      key: "file_size", header: "Size", accessor: (d) => d.file_size ?? 0,
      sortable: true, align: "right", defaultHidden: true,
      render: (d) => <span className="text-ps-label">{formatBytes(d.file_size)}</span>,
    },
  ], [clientMap]); // eslint-disable-line react-hooks/exhaustive-deps

  const filters: FilterDef<ClientDocumentRow>[] = useMemo(() => [
    {
      key: "client", label: "Client", type: "select", accessor: (d) => d.client_id ?? "",
      options: clients.map((c) => ({ value: c.id, label: c.client_name })),
    },
    {
      key: "doc_type", label: "Type", type: "select", accessor: (d) => d.doc_type,
      options: categories.map((c) => ({ value: c, label: c })),
    },
    {
      key: "folder", label: "Folder", type: "select", accessor: (d) => d.folder ?? "",
      options: foldersInUse(documents).map((f) => ({ value: f, label: f })),
    },
    {
      key: "financial_year", label: "Financial Year", type: "select", accessor: (d) => d.financial_year ?? "",
      options: FINANCIAL_YEARS.map((fy) => ({ value: fy, label: fy })),
    },
    {
      key: "created_at", label: "Uploaded", type: "dateRange", accessor: (d) => d.created_at,
    },
  ], [clients, categories, documents]);

  // ── DataTable bulk actions ───────────────────────────────────────────────────
  const bulkActions: BulkAction<ClientDocumentRow>[] = useMemo(() => [
    ...(mayDelete ? [{
      id: "delete", label: "Delete", icon: <Trash2 size={13} />, variant: "danger" as const,
      confirm: `Delete the selected documents? ${THEY_GO}`,
      run: handleBulkDelete,
    }] : []),
    exportSelectedAction<ClientDocumentRow>("documents-selected.csv", columns),
  ], [handleBulkDelete, columns, mayDelete]);

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto">
      {/* ── Header ── */}
      <PageHeader
        title="Documents"
        subtitle="Every document of your clients, newest first. The same documents are on each client's Documents tab."
        actions={mayAdd ? (
          <div className="flex items-center gap-2">
            <button
              onClick={() => setShowUploadModal(true)}
              className="flex items-center gap-2 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover"
            >
              <Upload size={16} />
              Upload Document
            </button>
          </div>
        ) : undefined}
        className="mb-6"
      />

      {/* ── Documents table — shared DataTable (search, sort, filters, pagination, export, prefs) ── */}
      <DataTable
        data={documents}
        columns={columns}
        filters={filters}
        getRowId={(d) => d.id}
        loading={loading}
        error={pageError}
        onRetry={loadData}
        onRefresh={loadData}
        searchPlaceholder="Search by name, file, folder or client…"
        initialSort={{ key: "created_at", dir: "desc" }}
        bulkActions={bulkActions}
        exportFilename="documents"
        persistKey="documents.list"
        emptyTitle={documents.length === 0 ? "No documents yet." : "No documents match the current filters."}
        emptyDescription={documents.length === 0 ? "Upload your first document to get started." : undefined}
        emptyAction={
          documents.length === 0 ? (
            <EmptyStateActions>
              <EmptyStateAction requires={["document", "write"]} icon={<Upload size={14} />} label="Upload Document"
                onClick={() => setShowUploadModal(true)} />
            </EmptyStateActions>
          ) : undefined
        }
        rowActions={(doc) => (
          <div className="flex items-center justify-end gap-1">
            <button
              onClick={() => handleDownload(doc)}
              disabled={downloading !== null}
              title="Download"
              className="rounded p-1.5 text-ps-hint hover:bg-ps-muted hover:text-link disabled:opacity-50"
            >
              <Download size={15} />
            </button>
            {mayDelete && <Button variant="plain" size="none" spinner={false}
              onClick={() => handleDelete(doc)}
              disabled={deleting === doc.id}
              title="Delete"
              className="rounded p-1.5 text-ps-hint hover:bg-state-problem-hover hover:text-state-problem disabled:opacity-40"
            >
              {deleting === doc.id ? (
                <Loader2 size={15} className="animate-spin" />
              ) : (
                <Trash2 size={15} />
              )}
            </Button>}
          </div>
        )}
      />

      {/* ── Upload modal ── */}
      {showUploadModal && (
        <UploadModal
          clients={clients}
          categories={categories}
          folders={foldersByClient(documents)}
          onClose={() => setShowUploadModal(false)}
          onUploaded={loadData}
        />
      )}
    </div>
  );
}
