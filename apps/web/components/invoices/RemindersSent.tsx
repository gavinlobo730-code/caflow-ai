"use client";

import { useEffect, useState } from "react";
import { api, type InvoiceReminder } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";

const SHOWN = 5;

/** The payment reminders already emailed for an invoice, newest first, so nobody sends a third without seeing the first two (POST-A-162). */
export function RemindersSent({ invoiceId }: { invoiceId: string }) {
  const [sent, setSent] = useState<InvoiceReminder[] | "unread" | null>(null);
  useEffect(() => {
    let live = true;
    api.salesInvoices.reminders(invoiceId)
      .then((r) => { if (live) setSent(r.success ? arrayOrEmpty<InvoiceReminder>(r.data) : "unread"); })
      .catch(() => { if (live) setSent("unread"); });
    return () => { live = false; };
  }, [invoiceId]);
  if (sent === "unread") return <p className="text-state-attention">The earlier reminders could not be read.</p>;
  if (!sent || sent.length === 0) return null;
  return (
    <ul className="border-t border-ps-border pt-1 text-ps-label">
      {sent.slice(0, SHOWN).map((r) => <li key={r.id}>{formatDate(r.created_at)} to {r.sent_to}{r.status === "failed" ? ", not sent" : ""}</li>)}
      {sent.length > SHOWN && <li>and {sent.length - SHOWN} earlier</li>}
    </ul>
  );
}
