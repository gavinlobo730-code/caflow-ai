/** A saved purchase bill as the server answers it (GET /api/purchase-bills/{id}): the shape the editor, the drawer and the copies of a bill share. */

/** Server line shape (from GET /api/purchase-bills/{id}). */
export interface PurchaseBillLineDetail {
  id?: string;
  description: string;
  hsn_sac: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_bps: number;
  taxable_amount_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  igst_paise?: number;
  line_total_paise?: number;
  expense_account_id?: string | null;
  /** The cost centre this line belongs to (POST-A-965, migration 1005). */
  cost_centre_id?: string | null;
  service_catalogue_id?: string | null;
  /** CGST Act §17(5), migration 240. Absent on a row written before the column
   *  existed — read as eligible, which is the column's own default. */
  itc_eligible?: boolean | null;
  /** GST compensation cess, migration 374 — both limbs and the amount they
   *  produce. See lib/purchases/billEditor.ts's PurchaseBillLine. */
  cess_rate_bps?: number | null;
  cess_specific_paise_per_unit?: number | null;
  cess_paise?: number | null;
  blocked_credit_reason?: string | null;
  /** Why a 0% line bears no GST (POST-A-059, migration 859). */
  untaxed_kind?: string | null;
  /** The purchase-order line it bills (POST-B-210). */
  purchase_order_line_id?: string | null;
}

/** Full purchase-bill detail (Edit route). vendor_id is NOT editable via
 * PATCH (backend has no vendor_id field on PurchaseBillUpdateIn — changing
 * the vendor would invalidate the frozen TDS section/rate) so the Edit
 * route only ever shows this for context, never mutates it. */
export interface PurchaseBillDetail {
  id: string;
  vendor_id: string;
  bill_no: string | null;
  our_reference?: string | null;
  bill_date: string;
  supplier_invoice_date?: string | null;
  due_date: string | null;
  credit_days?: number | null;
  is_reverse_charge?: boolean;
  is_interstate?: boolean;
  /** The client's GST registration it is received under (POST-B-091); null is the main registration. */
  registration_gstin?: string | null;
  status: string;
  notes?: string | null;
  document_url?: string | null;
  // Rule 37BB, per REMITTANCE: a vendor paid four times in a year needs four Form 15CAs, so these are on the bill and not on the vendor.
  form_15ca_ack_no?: string | null;
  form_15ca_filed_on?: string | null;
  form_15cb_udin?: string | null;
  /** The months a rent bill is for (POST-A-723, migration 839): both null is the bill's own month. */
  rent_month_from?: string | null;
  rent_month_count?: number | null;
  /** The rate the TDS of a foreign bill was worked at, and its day (POST-A-859, migration 913): both null is the bill's own rate. */
  tds_exchange_rate?: string | number | null;
  tds_exchange_rate_date?: string | null;
  txn_currency?: string | null;
  txn_total?: number | null;
  txn_taxable?: number | null;
  txn_total_gst?: number | null;
  /** What is still owed in the bill's own currency. */
  txn_outstanding?: number | null;
  /** How many decimals that currency has; null where the currency list does not hold it. */
  minor_unit?: number | null;
  exchange_rate?: number | null;
  taxable_amount_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  igst_paise?: number;
  total_gst_paise?: number;
  total_paise?: number;
  round_off_paise?: number | null;
  tax_as_printed?: boolean | null;
  tds_paise?: number;
  tds_rate_bps?: number;
  tds_section?: string | null;
  net_payable_paise?: number;
  paid_paise?: number;
  // Sum of issued debit notes against this bill (routers/debit_notes.py) —
  // reduces the payable alongside paid_paise, so outstanding is
  // net_payable − paid − debited (mirrors purchase_payments._claim_bill_outstanding).
  debited_paise?: number;
  // Sum of issued purchase credit notes against this bill (routers/
  // purchase_credit_notes.py, CGST Act §34(3) — a vendor undercharge) —
  // INCREASES the payable: outstanding = (net_payable + credit_note_paise) − paid − debited.
  credit_note_paise?: number;
  journal_entry_id?: string | null;
  /** The server's sentence when the bill charges a compensation cess after the rate went Nil (POST-A-764). */
  cess_notice?: string | null;
  received_at?: string | null;
  created_at?: string | null;
  lines: PurchaseBillLineDetail[];
}
