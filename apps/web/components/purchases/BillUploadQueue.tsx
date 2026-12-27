"use client";

/**
 * Upload a batch of supplier bills (POST-B-083): each file is read in the background and becomes a DRAFT bill for a person to
 * check and receive. Nothing here posts. The server holds every rule (how many files, which kinds, what a near duplicate is);
 * this screen sends the files, lists what became of each, and offers the things a person can do: pick the supplier for a bill
 * no vendor matched, say whether a bill that looks already entered is another one or the same, and read again a file that failed
 * or that the server stopped reading.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { RefreshCw, Upload } from "lucide-react";
import { api, type BillUploadItem, type BillUploadWaiting, type Vendor } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { uploadedBillWords, waitingWords } from "@/lib/purchases/billUploads";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { AiDisclosure } from "@/components/ai/AiDisclosure";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import { formatDateTime } from "@/lib/services/formatting";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

/** The kinds of file a supplier's bill arrives as; the server checks each file's own bytes. */
const BILL_FILE_TYPES = ".pdf,.png,.jpg,.jpeg,.webp,.heic,.heif,.tif,.tiff";

const STATUS_CLASS: Record<BillUploadItem["status"], string> = {
  waiting: "bg-ps-muted text-ps-label",
  reading: "bg-ps-muted text-ps-label",
  drafted: "bg-state-ready-surface text-state-ready",
  needs_vendor: "bg-state-attention-surface text-state-attention",
  failed: "bg-state-problem-surface text-state-problem",
  looks_entered: "bg-state-attention-surface text-state-attention",
  set_aside: "bg-ps-muted text-ps-label",
};

function confidenceWords(item: BillUploadItem): string | null {
  const c = item.reading?.confidence;
  return typeof c === "number" ? `Read with ${Math.round(c * 100)}% confidence` : null;
}

export function BillUploadQueue({ clientId }: { clientId: string }) {
  const [items, setItems] = useState<BillUploadItem[]>([]);
  const [waiting, setWaiting] = useState<BillUploadWaiting | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [recentIds, setRecentIds] = useState<string[]>([]);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [sent, setSent] = useState<BytesSent | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.billUploads.list(clientId);
      if (res && res.success === false) throw new Error(res.error || "The uploaded bills could not be read.");
      setItems(arrayOrEmpty<BillUploadItem>(res?.data?.items));
      setWaiting(objectOrNull<BillUploadWaiting>(res?.data?.waiting));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The uploaded bills could not be read.");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // While any file is still being read, ask again every five seconds; stop once none is.
  const busy = items.some((i) => i.status === "waiting" || i.status === "reading");
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => { load(); }, 5000);
    return () => clearInterval(t);
  }, [busy, load]);

  const needsVendor = items.some((i) => i.status === "needs_vendor");
  useEffect(() => {
    if (!needsVendor || vendors.length) return;
    api.vendors.list(clientId).then((res) => setVendors(arrayOrEmpty<Vendor>(res?.data)))
      .catch((e) => setError(e instanceof Error ? e.message : "The suppliers could not be read."));
    api.vendors.recent(clientId).then((res) => setRecentIds(arrayOrEmpty<string>(res?.data?.ids)))
      .catch((e) => setError(e instanceof Error ? e.message : "The recent suppliers could not be read."));
  }, [needsVendor, vendors.length, clientId]);

  const upload = async () => {
    setError(null);
    if (files.length === 0) { setError("Choose the bills to upload."); return; }
    const form = new FormData();
    form.append("client_id", clientId);
    for (const f of files) form.append("files", f);
    try {
      const res = await api.billUploads.upload(form, setSent) as { success?: boolean; error?: string | null };
      if (res && res.success === false) throw new Error(res.error || "The bills could not be uploaded.");
      setFiles([]);
      if (input.current) input.current.value = "";
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The bills could not be uploaded.");
    } finally {
      setSent(null);
    }
  };

  const pickVendor = async (item: BillUploadItem) => {
    setError(null);
    const vendorId = picked[item.id];
    if (!vendorId) { setError("Choose the supplier first."); return; }
    try {
      const res = await api.billUploads.pickVendor(item.id, vendorId);
      if (res && res.success === false) throw new Error(res.error || "The draft could not be made.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The draft could not be made.");
    }
  };

  const answer = async (item: BillUploadItem, send: (id: string) => ReturnType<typeof api.billUploads.sameBill>) => {
    setError(null);
    try {
      const res = await send(item.id);
      if (res && res.success === false) throw new Error(res.error || "The answer was not saved.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The answer was not saved.");
    }
  };

  const readAgain = async (item: BillUploadItem) => {
    setError(null);
    try {
      const res = await api.billUploads.readAgain(item.id);
      if (res && res.success === false) throw new Error(res.error || "The bill could not be read again.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The bill could not be read again.");
    }
  };

  return (
    <div className="space-y-4 max-w-ps-data mx-auto" data-bill-uploads="">
      <div className="rounded-xl border border-ps-border bg-white p-4 shadow-sm">
        <p className="text-sm font-semibold text-ps-ink">Upload a batch of bills</p>
        <p className="mt-1 text-xs text-ps-label">
          Up to 20 PDFs or photos of supplier bills at a time. Each is read in the background and becomes a draft bill for you to
          check and receive; nothing is posted until you receive it.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <input ref={input} type="file" multiple accept={BILL_FILE_TYPES} aria-label="Bills to upload"
            onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
            className="max-w-full text-sm text-ps-body file:mr-3 file:rounded-lg file:border file:border-ps-border file:bg-white file:px-3 file:py-1.5 file:text-sm" />
          <Button onClick={() => upload()} disabled={files.length === 0} className="gap-1.5">
            <Upload size={14} /> Upload and extract {files.length > 0 ? `(${files.length})` : ""}
          </Button>
        </div>
        <div className="empty:hidden mt-2"><UploadProgress progress={sent} what="the bills" /></div>
        <AiDisclosure surface="invoice_extraction" className="mt-2" />
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      <div className="rounded-xl border border-ps-border bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-ps-border px-4 py-2">
          <div>
            <p className="text-xs font-semibold text-ps-label">Uploaded bills{busy ? " — reading…" : ""}</p>
            {waitingWords(waiting).length > 0 && <p className="mt-0.5 text-xs text-ps-body" data-bills-waiting="">Waiting for you: {waitingWords(waiting).join(", ")}.</p>}
          </div>
          <Button variant="ghost" size="sm" onClick={() => load()} className="gap-1"><RefreshCw size={12} /> Refresh</Button>
        </div>
        {loading ? (
          <LoadingRegion label="Reading the uploaded bills" className="px-4 py-6"><SkeletonText lines={3} /></LoadingRegion>
        ) : items.length === 0 ? (
          <p className="px-4 py-6 text-sm text-ps-hint">Bills you upload here are listed with what became of each.</p>
        ) : (
          <ul className="divide-y divide-ps-border">
            {items.map((item) => (
              <li key={item.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                  <p className="break-words text-sm font-medium text-ps-ink">{item.file_name}</p>
                  <p className="text-3xs text-ps-hint">Uploaded {formatDateTime(item.created_at)}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <span className={`rounded-full px-2 py-0.5 text-3xs font-semibold ${STATUS_CLASS[item.status]}`}>{uploadedBillWords(item)}</span>
                    {confidenceWords(item) && <span className="text-3xs text-ps-label">{confidenceWords(item)}</span>}
                  </div>
                  {item.error && <p className="mt-1 text-xs text-state-problem">{item.error}</p>}
                  {(item.warnings ?? []).map((w, i) => <p key={i} className="mt-1 text-xs text-state-attention">{w}</p>)}
                </div>
                <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                  {item.status === "drafted" && item.bill_id && (
                    <Link href={`?tab=bills&doc=${encodeURIComponent(item.bill_id)}`}
                      className="rounded-lg border border-ps-border bg-white px-3 py-1.5 text-xs text-link hover:bg-ps-bg">
                      {item.bill_status && item.bill_status !== "draft" ? "Open the bill" : "Open the draft"}
                    </Link>
                  )}
                  {item.status === "needs_vendor" && (
                    <>
                      <VendorLookup vendors={vendors} value={picked[item.id] ?? ""} size="sm" ariaLabel={`Supplier for ${item.file_name}`}
                        recent={recentIds.map((id) => vendors.find((v) => v.id === id)).filter((v): v is Vendor => Boolean(v))}
                        onChange={(id) => setPicked((p) => ({ ...p, [item.id]: id }))} className="min-w-[12rem]" />
                      <Button size="sm" variant="outline" onClick={() => pickVendor(item)}>Make the draft</Button>
                    </>
                  )}
                  {(item.status === "looks_entered" || item.status === "set_aside") && (
                    <Button size="sm" variant="outline" aria-label={`${item.file_name} is a different bill`} onClick={() => answer(item, api.billUploads.differentBill)}>
                      It is a different bill
                    </Button>
                  )}
                  {item.status === "looks_entered" && (
                    <Button size="sm" variant="outline" aria-label={`${item.file_name} is the same bill`} onClick={() => answer(item, api.billUploads.sameBill)}>
                      It is the same bill
                    </Button>
                  )}
                  {item.may_read_again && (
                    <Button size="sm" variant="outline" onClick={() => readAgain(item)}>Read again</Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
