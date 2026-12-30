-- Migration 997: how each client of a firm has treated the bills of one supplier (POST-B-183).
--
-- WHAT WAS MISSING
--
-- The same supplier bills several of a firm's clients. Tax is withheld on its bills at one and not at another, the same goods go to repairs here and to office expenses there, and nothing
-- laid the two side by side, although one ledger holds them both.
--
-- WHAT THIS DOES
--
-- `supplier_treatment_by_client`: for the suppliers whose GSTIN is on the supplier list of two or more of the clients asked for, each client's bills of a period added up by how they were
-- treated, with up to three bills as evidence. It decides nothing: which treatments differ is `domain/practice/supplier_treatment`.
--
-- NEVER ANOTHER CLIENT'S NAME. The caller passes the clients the person may see, or NULL for every client of the firm (a Partner). The practice's own record is not a client and is left out.
--
-- WHO MAY RUN IT: the server alone.

BEGIN;

CREATE OR REPLACE FUNCTION public.supplier_treatment_by_client(p_firm uuid, p_clients uuid[], p_from date, p_to date)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $fn$
  WITH c AS (
    SELECT id, client_name FROM public.clients
     WHERE firm_id = p_firm AND deleted_at IS NULL AND NOT COALESCE(is_internal, false) AND (p_clients IS NULL OR id = ANY (p_clients))
  ), b AS (
    SELECT pb.id, pb.client_id, upper(btrim(v.gstin)) AS gstin, v.name AS supplier, v.tds_applicable, v.tds_section AS set_section, pb.bill_no, pb.bill_date, pb.taxable_amount_paise,
           pb.tds_paise, pb.tds_section, pb.tds_rate_bps, COALESCE(pb.is_reverse_charge, false) AS reverse_charge
      FROM public.purchase_bills pb
      JOIN c ON c.id = pb.client_id
      JOIN public.vendors v ON v.id = pb.vendor_id AND v.client_id = pb.client_id
     WHERE pb.firm_id = p_firm AND pb.deleted_at IS NULL AND NOT COALESCE(pb.is_opening, false) AND pb.status IN ('received', 'partially_paid', 'paid')
       AND pb.bill_date >= p_from AND pb.bill_date <= p_to AND char_length(btrim(COALESCE(v.gstin, ''))) = 15
  ), shared AS (
    SELECT gstin FROM b GROUP BY gstin HAVING count(DISTINCT client_id) >= 2
  ), s AS (
    SELECT b.* FROM b JOIN shared USING (gstin)
  ), by_bill AS (
    SELECT gstin, client_id, tds_section, tds_rate_bps, (COALESCE(tds_paise, 0) > 0) AS withheld, reverse_charge, count(*) AS bills, SUM(COALESCE(taxable_amount_paise, 0))::bigint AS taxable_paise,
           SUM(COALESCE(tds_paise, 0))::bigint AS tds_paise, (array_agg(jsonb_build_object('id', id, 'no', bill_no, 'date', bill_date) ORDER BY bill_date DESC, id))[1:3] AS examples
      FROM s GROUP BY 1, 2, 3, 4, 5, 6
  ), by_line AS (
    SELECT s.gstin, s.client_id, NULLIF(btrim(l.hsn_sac), '') AS hsn, COALESCE(a.account_name, CASE WHEN l.service_catalogue_id IS NOT NULL THEN i.name END) AS booked_to,
           (a.id IS NULL AND l.service_catalogue_id IS NOT NULL) AS to_stock, COALESCE(l.itc_eligible, true) AS credit, count(DISTINCT s.id) AS bills,
           SUM(COALESCE(l.taxable_amount_paise, 0))::bigint AS taxable_paise, SUM(COALESCE(l.cgst_paise, 0) + COALESCE(l.sgst_paise, 0) + COALESCE(l.igst_paise, 0))::bigint AS gst_paise,
           (array_agg(jsonb_build_object('id', s.id, 'no', s.bill_no, 'date', s.bill_date) ORDER BY s.bill_date DESC, s.id))[1:3] AS examples
      FROM s
      JOIN public.purchase_bill_lines l ON l.bill_id = s.id
      LEFT JOIN public.chart_of_accounts a ON a.id = l.expense_account_id
      LEFT JOIN public.service_catalogue i ON i.id = l.service_catalogue_id
     GROUP BY 1, 2, 3, 4, 5, 6
  )
  SELECT jsonb_build_object(
    'clients',   COALESCE((SELECT jsonb_object_agg(id, client_name) FROM c WHERE id IN (SELECT client_id FROM s)), '{}'::jsonb),
    'suppliers', COALESCE((SELECT jsonb_agg(DISTINCT jsonb_build_object('gstin', gstin, 'client_id', client_id, 'name', supplier, 'tds_applicable', COALESCE(tds_applicable, false), 'tds_section', set_section)) FROM s), '[]'::jsonb),
    'bills',     COALESCE((SELECT jsonb_agg(to_jsonb(by_bill)) FROM by_bill), '[]'::jsonb),
    'lines',     COALESCE((SELECT jsonb_agg(to_jsonb(by_line)) FROM by_line), '[]'::jsonb));
$fn$;

COMMENT ON FUNCTION public.supplier_treatment_by_client(uuid, uuid[], date, date) IS
  'POST-B-183, migration 997. How each of these clients treated the bills of the suppliers they share, by GSTIN, with bills as evidence. The server alone runs it, with the clients the person may see.';

REVOKE ALL ON FUNCTION public.supplier_treatment_by_client(uuid, uuid[], date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.supplier_treatment_by_client(uuid, uuid[], date, date) TO service_role;

COMMIT;
