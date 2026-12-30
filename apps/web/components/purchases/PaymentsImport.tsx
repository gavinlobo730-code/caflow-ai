"use client";

/** Payments to suppliers from a spreadsheet, each recorded by the route the form uses (POST-B-213). `lib/imports/vendorPayments` reads the rows. */
import { useState } from "react";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportMeta, ImportResult, ImportRow } from "@/components/CsvImportModal";
import { PaymentAccountPicker } from "@/components/banking/PaymentAccountPicker";
import { importRowKeys, wasReplayed } from "@/lib/api/importRowKeys";
import { objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { buildPayments, PAYMENT_IMPORT_COLUMNS, rowsText, type PayableBill, type PaymentToSend } from "@/lib/imports/vendorPayments";
import { apiCall, getAuthToken } from "@/lib/invoices/shared";
import { formatPaise } from "@/lib/money/format";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import type { Body } from "@/lib/api/contract";

export function PaymentsImport({ clientId, vendors, onClose, onImported }: { clientId: string; vendors: { id: string; name: string }[]; onClose: () => void; onImported: () => void }) {
  const [paidFrom, setPaidFrom] = useState("");

  async function importThem(rows: ImportRow[], meta?: ImportMeta): Promise<ImportResult> {
    const supabase = getSupabaseClient();
    const { data: bills, error } = await selectAll<PayableBill>(() => supabase.from("purchase_bills").select("id, bill_no, our_reference, vendor_id, status")
      .eq("client_id", clientId).neq("status", "cancelled").is("deleted_at", null).order("bill_date", { ascending: false }).order("id"));
    // A payment is matched to its bill by number. With the bills unread, every numbered row would be refused as unknown, which is not what is wrong.
    if (error) return { imported: 0, errors: ["The client's bills could not be read, so nothing was imported. Try again."] };
    const { payments, errors } = buildPayments(rows, clientId, vendors, bills ?? [], paidFrom || null, meta?.rowNumbers);
    const token = await getAuthToken();
    const keys = await importRowKeys("purchase-payment", clientId, payments.map((p) => p.payment));
    const named = (p: PaymentToSend) => `${vendors.find((v) => v.id === p.vendor_id)?.name ?? "a supplier"} on ${formatDate(p.payment_date)}`;
    const already: string[] = [], notes: string[] = [];
    let imported = 0;
    for (const [i, { payment, rows: from }] of payments.entries()) {
      const res = await apiCall("/api/purchase-payments", "POST", payment satisfies Body<"POST /api/purchase-payments">, token, { saveKey: keys[i] });
      if (!res.success) { errors.push(`${rowsText(from)}, ${named(payment)}: ${res.error ?? "not recorded"}`); continue; }
      if (wasReplayed(res.data)) { already.push(`Payment to ${named(payment)}`); continue; }
      imported++;
      const tax = objectOrNull<{ tds_paise?: number | null }>(res.data)?.tds_paise ?? 0;
      if (tax > 0) notes.push(`${rowsText(from)}: ${formatPaise(tax)} of tax was deducted from the advance to ${named(payment)}, so ${formatPaise(payment.amount_paise - tax)} left the bank.`);
    }
    if (imported) onImported();
    return { imported, errors, notes, skipped: already.length, skippedDetail: already };
  }

  return (
    <CsvImportModal title="Import Payments to Suppliers" columns={PAYMENT_IMPORT_COLUMNS} templateFilename="supplier-payments-template.csv"
      onImport={importThem} onClose={onClose} skippedHeading="Already recorded by an earlier run of this file"
      uploadOptions={
        <div className="space-y-2">
          <PaymentAccountPicker clientId={clientId} value={paidFrom} onChange={setPaidFrom} label="Paid from, for every payment in the file that is not cash" />
          <p className="text-xs text-ps-label">Rows with the same supplier, day, mode and reference are recorded as one payment, set against each bill named. A row with no bill number is an
            advance, and where the supplier is marked for TDS the tax is deducted from it.</p>
        </div>
      } />
  );
}
