-- 970: a year's inward supplies added up by HSN code, unit and rate, for Table 18 of the annual GST return (POST-B-098).
--
-- FORM GSTR-9 Table 18 asks for the inward supplies of a year by code, and only for a code whose own value is ten per cent. or more of the whole. The answer is a
-- handful of rows out of every line of every bill of a year, so the database adds them up (CLAUDE.md, "Reporting performance").
--
-- WHAT IS COUNTED. The lines of the received bills of the days asked for, more on a supplier's own credit note to the client that raises a price
-- (`purchase_credit_notes`), less what went back on a `debit_notes`; and, for an import of goods, the items of the Bill of Entry in place of the foreign supplier's
-- bill it names, because the tax on them was paid on that document. A bill carried over from the old books is left out: its year was declared there.
-- `domain/gst/gstr9_inward.py` decides which of them the form lists.
--
-- THE SERVER ALONE CALLS IT, after its route has asserted the client: it reads `bill_of_entry_lines`, which no signed-in session may.

BEGIN;

CREATE OR REPLACE FUNCTION public.gstr9_inward_by_code(
  p_firm_id UUID, p_client_id UUID, p_from DATE, p_to DATE, p_gstin TEXT DEFAULT NULL, p_is_main BOOLEAN DEFAULT TRUE)
RETURNS TABLE (hsn TEXT, unit TEXT, gst_rate_bps INTEGER, quantity NUMERIC, taxable_paise BIGINT, igst_paise BIGINT, cgst_paise BIGINT, sgst_paise BIGINT, cess_paise BIGINT)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
  WITH imports AS (
    SELECT b.id, b.purchase_bill_id
      FROM bills_of_entry b
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.deleted_at IS NULL AND b.status = 'posted' AND p_is_main
       AND EXISTS (SELECT 1 FROM bill_of_entry_lines l WHERE l.bill_of_entry_id = b.id AND l.firm_id = p_firm_id)
  ),
  parts AS (
    -- A bill's own lines, in rupees: a foreign bill's are in its own currency and its header was converted once (`amount_in_rupees`).
    SELECT l.hsn_sac AS hsn, l.unit, l.gst_rate_bps, l.quantity,
           CASE WHEN f.is_foreign AND b.txn_taxable > 0 THEN floor((2 * l.taxable_amount_paise::numeric * b.taxable_amount_paise + b.txn_taxable) / (2 * b.txn_taxable))
                ELSE l.taxable_amount_paise END AS taxable,
           CASE WHEN f.is_foreign AND b.txn_taxable > 0 THEN floor((2 * coalesce(l.igst_paise, 0)::numeric * b.taxable_amount_paise + b.txn_taxable) / (2 * b.txn_taxable))
                ELSE coalesce(l.igst_paise, 0) END AS igst,
           coalesce(l.cgst_paise, 0) AS cgst, coalesce(l.sgst_paise, 0) AS sgst, coalesce(l.cess_paise, 0) AS cess
      FROM purchase_bills b
      JOIN purchase_bill_lines l ON l.bill_id = b.id
      CROSS JOIN LATERAL (SELECT upper(btrim(coalesce(b.txn_currency, 'INR'))) <> 'INR' AS is_foreign) f
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.status IN ('received', 'partially_paid', 'paid') AND NOT coalesce(b.is_opening, FALSE)
       AND b.bill_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(b.registration_gstin) = p_gstin OR (p_is_main AND b.registration_gstin IS NULL))
       AND NOT EXISTS (SELECT 1 FROM imports i WHERE i.purchase_bill_id = b.id)
    UNION ALL
    SELECT l.hsn_sac, l.unit, l.gst_rate_bps, l.quantity, l.taxable_amount_paise, coalesce(l.igst_paise, 0), coalesce(l.cgst_paise, 0), coalesce(l.sgst_paise, 0), coalesce(l.cess_paise, 0)
      FROM purchase_credit_notes n JOIN purchase_credit_note_lines l ON l.credit_note_id = n.id
     WHERE n.firm_id = p_firm_id AND n.client_id = p_client_id AND n.status = 'issued' AND n.credit_note_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(n.registration_gstin) = p_gstin OR (p_is_main AND n.registration_gstin IS NULL))
    UNION ALL
    -- Quantity is reported net of returns (the form's instruction 8).
    SELECT l.hsn_sac, l.unit, l.gst_rate_bps, -l.quantity, -l.taxable_amount_paise, -coalesce(l.igst_paise, 0), -coalesce(l.cgst_paise, 0), -coalesce(l.sgst_paise, 0),
           -coalesce(l.cess_paise, 0)
      FROM debit_notes n JOIN debit_note_lines l ON l.debit_note_id = n.id
     WHERE n.firm_id = p_firm_id AND n.client_id = p_client_id AND n.status = 'issued' AND n.debit_note_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(n.registration_gstin) = p_gstin OR (p_is_main AND n.registration_gstin IS NULL))
    UNION ALL
    -- The rate is not kept on a Bill of Entry's item, so it is left empty and never worked back from the tax.
    SELECT l.hsn_code, l.uqc, NULL, l.quantity, l.assessable_value_paise, l.igst_paise, 0, 0, l.cess_paise
      FROM imports i JOIN bills_of_entry b ON b.id = i.id JOIN bill_of_entry_lines l ON l.bill_of_entry_id = i.id
     WHERE l.firm_id = p_firm_id AND b.be_date BETWEEN p_from AND p_to
  ), named AS (
    SELECT nullif(btrim(p.hsn), '') AS code, nullif(upper(btrim(p.unit)), '') AS uqc, p.gst_rate_bps::integer AS rate, p.quantity, p.taxable, p.igst, p.cgst, p.sgst, p.cess
      FROM parts p
  )
  SELECT n.code, n.uqc, n.rate, sum(coalesce(n.quantity, 0)), sum(n.taxable)::bigint, sum(n.igst)::bigint, sum(n.cgst)::bigint, sum(n.sgst)::bigint, sum(n.cess)::bigint
    FROM named n
   GROUP BY n.code, n.uqc, n.rate
   ORDER BY n.code COLLATE "C" NULLS LAST, n.uqc COLLATE "C" NULLS LAST, n.rate NULLS LAST;
$$;

COMMENT ON FUNCTION public.gstr9_inward_by_code(UUID, UUID, DATE, DATE, TEXT, BOOLEAN) IS
  'POST-B-098, migration 970. A client''s inward supplies of a period by HSN code, unit and rate, net of returns, for GSTR-9 Table 18.';

REVOKE ALL ON FUNCTION public.gstr9_inward_by_code(UUID, UUID, DATE, DATE, TEXT, BOOLEAN) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.gstr9_inward_by_code(UUID, UUID, DATE, DATE, TEXT, BOOLEAN) TO service_role;

COMMIT;
