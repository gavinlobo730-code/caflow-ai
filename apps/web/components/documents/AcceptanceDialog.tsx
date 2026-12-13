"use client";

/**
 * Ask a client to accept a stored PDF from a link, and see what became of each request (POST-A-202). The link is shown once:
 * the server keeps only its hash. An accepted request has a signed copy (the document plus an audit page) to open. It is
 * click-to-accept consent, not an Aadhaar eSign or a digital signature certificate, and the dialog says so before the link is made.
 */
import { useCallback, useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { api, type DocumentAcceptanceRequest } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";

const STATUS_WORDS: Record<DocumentAcceptanceRequest["status"], string> = {
  sent: "Waiting for the client",
  accepted: "Accepted",
  declined: "Declined",
  withdrawn: "Withdrawn",
};

export function AcceptanceDialog({ document, mayWrite, onClose }: {
  document: { id: string; file_name: string };
  mayWrite: boolean;
  onClose: () => void;
}) {
  const [rows, setRows] = useState<DocumentAcceptanceRequest[] | null>(null);
  const [name, setName] = useState("");
  const [days, setDays] = useState("14");
  const [shown, setShown] = useState<{ link: string | null; note: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.documentAcceptance.list(document.id);
      if (!res?.success) throw new Error(res?.error || "The requests could not be read.");
      setRows(arrayOrEmpty<DocumentAcceptanceRequest>(res.data?.requests));
    } catch (e) {
      setRows([]);
      setError(e instanceof Error ? e.message : "The requests could not be read.");
    }
  }, [document.id]);

  useEffect(() => { load(); }, [load]);

  const ask = async () => {
    setError(null);
    if (!name.trim()) { setError("Name the person who is to accept it."); return; }
    try {
      const res = await api.documentAcceptance.ask(document.id, { recipient_name: name.trim(), days: Number(days) });
      if (!res?.success || !res.data) throw new Error(res?.error || "The link could not be made.");
      setShown({ link: res.data.link, note: res.data.note });
      setName("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The link could not be made.");
    }
  };

  const withdraw = async (id: string) => {
    setError(null);
    try {
      const res = await api.documentAcceptance.withdraw(id);
      if (!res?.success) throw new Error(res?.error || "The request could not be withdrawn.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The request could not be withdrawn.");
    }
  };

  const openCopy = async (id: string) => {
    setError(null);
    try {
      const res = await api.documentAcceptance.signedCopy(id);
      const url = res?.data?.url;
      if (!res?.success || !url) throw new Error(res?.error || "The signed copy could not be opened.");
      window.open(url, "_blank", "noopener");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The signed copy could not be opened.");
    }
  };

  return (
    <Modal title={`Client acceptance: ${document.file_name}`} onClose={onClose} maxWidthClass="max-w-lg">
      <div className="grid gap-4">
        {mayWrite && (
          <div className="grid gap-3 rounded-lg border border-ps-border p-3">
            <p className="text-xs text-ps-label">
              The client opens a link, reads this PDF and accepts it by typing their name. A signed copy (the PDF with a page recording
              who accepted it, when and from where) is kept here. This is click-to-accept consent, not an Aadhaar eSign or a digital
              signature certificate.
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Who is to accept it" required>
                <input className={BOX} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
              </Field>
              <Field label="The link works for">
                <select className={BOX} value={days} onChange={(e) => setDays(e.target.value)}>
                  {["7", "14", "30", "60", "90"].map((d) => <option key={d} value={d}>{d} days</option>)}
                </select>
              </Field>
            </div>
            <div><Button size="sm" onClick={() => ask()}>Make the link</Button></div>
          </div>
        )}
        {shown && (
          <div className="rounded-lg border border-ps-border bg-ps-bg p-3" role="status">
            {shown.link && (
              <div className="flex flex-wrap items-center gap-2">
                <code className="min-w-0 flex-1 break-all rounded bg-white px-2 py-1 text-xs text-ps-ink">{shown.link}</code>
                <Button size="sm" variant="outline" className="gap-1"
                  onClick={() => navigator.clipboard.writeText(shown.link ?? "").catch((e) => setError(e instanceof Error ? e.message : "The link could not be copied; select it and copy it by hand."))}>
                  <Copy size={12} /> Copy
                </Button>
              </div>
            )}
            <p className="mt-1 text-xs text-ps-label">{shown.note}</p>
          </div>
        )}
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
        <div>
          <p className="text-xs font-semibold text-ps-label">Requests</p>
          {rows === null ? (
            <div className="mt-1"><LoadingRegion label="Reading the requests"><SkeletonText lines={2} /></LoadingRegion></div>
          ) : rows.length === 0 ? (
            <p className="mt-1 text-xs text-ps-hint">Requests made for this document are listed here.</p>
          ) : (
            <ul className="mt-1 divide-y divide-ps-border">
              {rows.map((r) => (
                <li key={r.id} className="flex flex-col gap-1 py-2 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0 text-xs">
                    <p className="font-medium text-ps-ink">{r.recipient_name} · {r.expired ? "Link past its last day" : STATUS_WORDS[r.status]}</p>
                    <p className="text-ps-hint">
                      {r.status === "accepted" && r.accepted_at ? `Accepted by ${r.accepted_by_name} on ${formatDateTime(r.accepted_at)}`
                        : r.status === "declined" ? `Declined${r.declined_reason ? `: ${r.declined_reason}` : ""}`
                        : `Link works until ${formatDate(r.expires_on)}${r.viewed_at ? " · opened" : ""}`}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    {r.status === "accepted" && <Button size="sm" variant="outline" onClick={() => openCopy(r.id)}>Signed copy</Button>}
                    {mayWrite && r.status === "sent" && <Button size="sm" variant="outline" onClick={() => withdraw(r.id)}>Withdraw</Button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Modal>
  );
}
