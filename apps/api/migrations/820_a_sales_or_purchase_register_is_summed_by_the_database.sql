-- Migration 820: a client's sales register and purchase register are summed by the database (POST-A-681, the owner's choice of
-- 11-12-2026, IST, to add the two registers to Reports).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS MISSING
-- ═════════════════════════════════════════════════════════════════
-- Nothing in the product gave a CA a client's sales or purchases for a year month by month and party by party, the register a
-- practice reads first. The answer is at most twelve months and one row per customer or supplier, while the input is every
-- invoice or bill of the year, so CLAUDE.md's reporting rule puts the sum where the rows are.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
--  * `document_register(firm, client, kind, from, to)`: over the client's invoices (`kind` 'sales') or bills ('purchases') dated
--    in [from, to], both days counted, that are on the books (an invoice issued, part paid or paid; a bill received, part paid or
--    paid: the statuses the GST return build reads, services/gst_return_service._SALES_POSTED and _BILL_POSTED), and that were
--    issued here rather than carried over as an opening balance (`is_opening`), it returns the count and the sums of taxable value,
--    CGST, SGST, IGST, cess and total, in rupees' paise as the documents record them, per month (oldest first), per customer or
--    supplier (largest total first, then by id) and for the whole range. A draft is off the books and a cancelled document is
--    reversed in the ledger, so neither is counted; credit and debit notes are not invoices or bills and are not in either register.
--  * `domain/reporting/document_register.register` is its mock-mode twin and
--    `tests/test_document_register_parity_pg.py` holds the two identical.
--
-- SECURITY INVOKER, and EXECUTE is revoked from PUBLIC, anon and authenticated and given to service_role alone: the API calls it with
-- its privileged client after asking whether the caller may see the client, and names the firm and the client itself. No table,
-- column or policy changes; nothing is backfilled.

BEGIN;

CREATE OR REPLACE FUNCTION public.document_register(
    p_firm   uuid,
    p_client uuid,
    p_kind   text,
    p_from   date,
    p_to     date
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $fn$
    WITH docs AS (
        SELECT invoice_date AS doc_date, customer_id AS party_id,
               COALESCE(taxable_amount_paise, 0) AS taxable_paise, COALESCE(cgst_paise, 0) AS cgst_paise,
               COALESCE(sgst_paise, 0) AS sgst_paise, COALESCE(igst_paise, 0) AS igst_paise,
               COALESCE(cess_paise, 0) AS cess_paise, COALESCE(total_paise, 0) AS total_paise
          FROM public.client_sales_invoices
         WHERE p_kind = 'sales'
           AND firm_id = p_firm AND client_id = p_client
           AND status IN ('issued', 'partially_paid', 'paid')
           AND NOT COALESCE(is_opening, false)
           AND invoice_date >= p_from AND invoice_date <= p_to
        UNION ALL
        SELECT bill_date, vendor_id,
               COALESCE(taxable_amount_paise, 0), COALESCE(cgst_paise, 0),
               COALESCE(sgst_paise, 0), COALESCE(igst_paise, 0),
               COALESCE(cess_paise, 0), COALESCE(total_paise, 0)
          FROM public.purchase_bills
         WHERE p_kind = 'purchases'
           AND firm_id = p_firm AND client_id = p_client
           AND status IN ('received', 'partially_paid', 'paid')
           AND NOT COALESCE(is_opening, false)
           AND bill_date >= p_from AND bill_date <= p_to
    ), by_month AS (
        SELECT to_char(doc_date, 'YYYY-MM') AS month, count(*) AS documents,
               sum(taxable_paise) AS taxable_paise, sum(cgst_paise) AS cgst_paise, sum(sgst_paise) AS sgst_paise,
               sum(igst_paise) AS igst_paise, sum(cess_paise) AS cess_paise, sum(total_paise) AS total_paise
          FROM docs GROUP BY 1
    ), by_party AS (
        SELECT party_id, count(*) AS documents,
               sum(taxable_paise) AS taxable_paise, sum(cgst_paise) AS cgst_paise, sum(sgst_paise) AS sgst_paise,
               sum(igst_paise) AS igst_paise, sum(cess_paise) AS cess_paise, sum(total_paise) AS total_paise
          FROM docs GROUP BY 1
    )
    SELECT jsonb_build_object(
        'by_month', COALESCE((SELECT jsonb_agg(jsonb_build_object(
                        'month', month, 'documents', documents, 'taxable_paise', taxable_paise, 'cgst_paise', cgst_paise,
                        'sgst_paise', sgst_paise, 'igst_paise', igst_paise, 'cess_paise', cess_paise, 'total_paise', total_paise)
                        ORDER BY month) FROM by_month), '[]'::jsonb),
        'by_party', COALESCE((SELECT jsonb_agg(jsonb_build_object(
                        'party_id', party_id, 'documents', documents, 'taxable_paise', taxable_paise, 'cgst_paise', cgst_paise,
                        'sgst_paise', sgst_paise, 'igst_paise', igst_paise, 'cess_paise', cess_paise, 'total_paise', total_paise)
                        ORDER BY total_paise DESC, party_id NULLS LAST) FROM by_party), '[]'::jsonb),
        'totals', jsonb_build_object(
                        'documents', (SELECT count(*) FROM docs),
                        'taxable_paise', COALESCE((SELECT sum(taxable_paise) FROM docs), 0),
                        'cgst_paise', COALESCE((SELECT sum(cgst_paise) FROM docs), 0),
                        'sgst_paise', COALESCE((SELECT sum(sgst_paise) FROM docs), 0),
                        'igst_paise', COALESCE((SELECT sum(igst_paise) FROM docs), 0),
                        'cess_paise', COALESCE((SELECT sum(cess_paise) FROM docs), 0),
                        'total_paise', COALESCE((SELECT sum(total_paise) FROM docs), 0))
    );
$fn$;

COMMENT ON FUNCTION public.document_register(uuid, uuid, text, date, date) IS
  'A client''s invoices (sales) or bills (purchases) on the books in [from, to], neither carried over: count and sums per month, '
  'per party and in all. Mock twin: domain/reporting/document_register.register (POST-A-681, migration 820).';

REVOKE ALL ON FUNCTION public.document_register(uuid, uuid, text, date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.document_register(uuid, uuid, text, date, date) TO service_role;

COMMIT;
