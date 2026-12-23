-- Rollback of migration 873. `itc_time_bar_candidates` goes back to migration 616's definition; the checks a CA recorded, and which supplier
-- and year a prepared Rule 37A reversal answered, are lost. The register rows themselves stay.
BEGIN;
DROP FUNCTION IF EXISTS public.supplier_reliability(uuid, uuid[], date, date, integer);
DROP FUNCTION IF EXISTS public.folded_document_number(text);
CREATE OR REPLACE FUNCTION public.itc_time_bar_candidates(
    p_firm_id   uuid,
    p_client_id uuid,
    p_from      date,
    p_to        date,
    p_periods   text[]
) RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
WITH bills AS (
    SELECT b.id, b.vendor_id, b.bill_no, b.our_reference, b.bill_date, b.created_at,
           COALESCE(b.is_reverse_charge, false) AS is_reverse_charge,
           COALESCE(b.igst_paise, 0) - COALESCE(b.ineligible_itc_igst_paise, 0) AS igst_paise,
           COALESCE(b.cgst_paise, 0) - COALESCE(b.ineligible_itc_cgst_paise, 0) AS cgst_paise,
           COALESCE(b.sgst_paise, 0) - COALESCE(b.ineligible_itc_sgst_paise, 0) AS sgst_paise,
           COALESCE(b.cess_paise, 0) - COALESCE(b.ineligible_itc_cess_paise, 0) AS cess_paise,
           to_char(b.bill_date, 'MMYYYY') AS period
      FROM public.purchase_bills b
     WHERE b.firm_id = p_firm_id
       AND b.client_id = p_client_id
       AND b.status IN ('received', 'partially_paid', 'paid')
       AND b.deleted_at IS NULL
       AND NOT COALESCE(b.is_opening, false)
       AND b.bill_date BETWEEN p_from AND p_to
       AND to_char(b.bill_date, 'MMYYYY') = ANY (p_periods)
),
judged AS (
    SELECT bl.*,
           (bl.created_at IS NOT NULL AND h.reconciled_at IS NOT NULL AND bl.created_at <= h.reconciled_at) AS examined,
           t.rows_matched,
           COALESCE(t.blocked, false) AS blocked,
           t.reason_code,
           COALESCE(t.igst_paise, 0) AS filed_igst_paise,
           COALESCE(t.cgst_paise, 0) AS filed_cgst_paise,
           COALESCE(t.sgst_paise, 0) AS filed_sgst_paise,
           COALESCE(t.cess_paise, 0) AS filed_cess_paise
      FROM bills bl
      LEFT JOIN public.gstr2b_reconciliations h
             ON h.firm_id = p_firm_id AND h.client_id = p_client_id AND h.return_period = bl.period
      LEFT JOIN LATERAL (
            SELECT count(*) AS rows_matched,
                   bool_or(upper(trim(COALESCE(g.itc_available, ''))) = 'N') AS blocked,
                   (array_agg(g.itc_unavailable_reason_code ORDER BY g.id)
                      FILTER (WHERE COALESCE(g.itc_unavailable_reason_code, '') <> ''))[1] AS reason_code,
                   sum(COALESCE(g.igst_paise, 0)) AS igst_paise,
                   sum(COALESCE(g.cgst_paise, 0)) AS cgst_paise,
                   sum(COALESCE(g.sgst_paise, 0)) AS sgst_paise,
                   sum(COALESCE(g.cess_paise, 0)) AS cess_paise
              FROM public.gstr2a_records g
             WHERE g.firm_id = p_firm_id
               AND g.client_id = p_client_id
               AND g.purchase_bill_id = bl.id
               AND g.return_period = ANY (p_periods)
      ) t ON true
     WHERE NOT bl.is_reverse_charge
       AND (bl.igst_paise <> 0 OR bl.cgst_paise <> 0 OR bl.sgst_paise <> 0 OR bl.cess_paise <> 0)
)
SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'id', j.id, 'vendor_id', j.vendor_id, 'vendor_name', v.name, 'vendor_gstin', v.gstin,
           'bill_no', j.bill_no, 'our_reference', j.our_reference, 'bill_date', j.bill_date,
           'is_reverse_charge', j.is_reverse_charge, 'examined', j.examined,
           'igst_paise', j.igst_paise, 'cgst_paise', j.cgst_paise, 'sgst_paise', j.sgst_paise, 'cess_paise', j.cess_paise,
           'matched', j.rows_matched > 0, 'blocked', j.blocked, 'reason_code', COALESCE(j.reason_code, ''),
           'filed_igst_paise', j.filed_igst_paise, 'filed_cgst_paise', j.filed_cgst_paise,
           'filed_sgst_paise', j.filed_sgst_paise, 'filed_cess_paise', j.filed_cess_paise)
         ORDER BY j.bill_date, j.id), '[]'::jsonb)
  FROM judged j
  LEFT JOIN public.vendors v ON v.id = j.vendor_id AND v.firm_id = p_firm_id
 WHERE NOT j.examined
    OR j.rows_matched = 0
    OR j.blocked
    OR j.igst_paise > j.filed_igst_paise
    OR j.cgst_paise > j.filed_cgst_paise
    OR j.sgst_paise > j.filed_sgst_paise
    OR j.cess_paise > j.filed_cess_paise
$$;
ALTER TABLE public.itc_reversal_register DROP CONSTRAINT IF EXISTS itc_reversal_register_supplier_is_rule_37a;
ALTER TABLE public.itc_reversal_register DROP COLUMN IF EXISTS supplier_gstin;
ALTER TABLE public.itc_reversal_register DROP COLUMN IF EXISTS availed_in_fy;
DROP TABLE IF EXISTS public.supplier_return_checks;
COMMIT;
