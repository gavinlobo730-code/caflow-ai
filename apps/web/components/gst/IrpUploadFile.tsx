"use client";

/**
 * THE FILE THE E-INVOICE PORTAL TAKES FOR MANY DOCUMENTS AT ONCE (POST-B-115). The CA ticks documents on the list of those that need an IRN and
 * asks for the file; the server writes it in the portal's own shape and names every ticked document it left out, with what to correct.
 *
 * NOTHING HERE DECIDES WHAT CAN GO IN. Which documents are ready, what is wrong with the others and the words for it are the server's, and so is the
 * file: it is saved as it came.
 *
 * PREPARE-ONLY: the CA uploads the file on the portal, which gives the IRNs. Nothing is sent from here and no IRN is recorded by making a file; the
 * portal's answer is brought back with "IRNs from a file" on this screen. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
import { useState } from "react";
import { api, type IrpUploadDocument, type IrpUploadFiles } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { count, PortalFiles } from "@/components/gst/PortalFiles";
import { formatDate } from "@/lib/dates/format";

const KIND = { invoice: "Invoice", credit_note: "Credit note", debit_note: "Debit note", self_invoice: "Self-invoice" } as const;

export function IrpUploadFile({ clientId, ticked }: { clientId: string; ticked: IrpUploadDocument[] }) {
  const { can, resolved } = usePermissions();
  const [answer, setAnswer] = useState<{ asked: string; made: IrpUploadFiles | null; error: string | null } | null>(null);
  const [busy, setBusy] = useState(false);

  // An answer is about the documents it was asked for, and is shown only beside them: ticking another hides it at once, and one that arrives after the ticks
  // have moved is never shown beside the new ones.
  const asked = ticked.map((t) => `${t.kind}:${t.id}`).sort().join(",");
  const { made = null, error = null } = answer?.asked === asked ? answer : {};

  if (!can("gst", "compute")) {
    return resolved
      ? <p className="border-t border-ps-border px-5 py-3 text-xs text-ps-label">Making the portal&apos;s upload file needs permission to compute GST returns, so it is not offered to you.</p>
      : null;
  }

  async function make() {
    setBusy(true);
    setAnswer(null);
    try {
      const res = await api.einvoice.uploadFile(clientId, ticked);
      const got = res.success ? objectWithLists<IrpUploadFiles>(res.data, "documents", "files") : null;
      if (!got) throw new Error(res.error ?? "The file could not be made.");
      setAnswer({ asked, made: got, error: null });
    } catch (e) {
      setAnswer({ asked, made: null, error: e instanceof Error ? e.message : "The file could not be made." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 border-t border-ps-border px-5 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="plain" size="none" disabled={busy || ticked.length === 0} onClick={make}
          className="rounded-lg bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-40">
          {busy ? "Making the file…" : "Make the upload file"}
        </Button>
        <p className="min-w-0 flex-1 text-xs text-ps-label">
          {ticked.length === 0
            ? "Tick the documents to put in the e-invoice portal's upload file."
            : `${count(ticked.length, "document", "documents")} ticked. You upload the file on the e-invoice portal yourself, and the portal gives the IRNs.`}
        </p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {made && (
        <PortalFiles made={made} one="document" many="documents" name={(d) => (
          <>
            <span className="font-medium">{KIND[d.kind] ?? "Document"} {d.number || "with no number"}</span>
            {d.date ? ` · ${formatDate(d.date)}` : ""}{d.party ? ` · ${d.party}` : ""}
          </>
        )} />
      )}
    </div>
  );
}
