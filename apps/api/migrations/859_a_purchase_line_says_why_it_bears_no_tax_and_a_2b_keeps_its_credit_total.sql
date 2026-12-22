-- Migration 859: a purchase bill's line says why it bears no GST, a reconciled GSTR-2B keeps the credit it showed, and the annual
-- reconciliation holds the turnover in the State (POST-A-059, POST-A-063, POST-A-061).
--
-- WHAT WAS WRONG
--   1. FORM GSTR-3B Table 5 asks for the value of inward supplies "From a supplier under composition scheme, Exempt and Nil rated
--      supply" and "Non-GST supply", each inter-State and intra-State (the form as CBIC serves it, and GSTN's GSTR-3B manual, section
--      5; both stored). A bill's line at 0% said nothing about why, so both rows were nil on every return.
--   2. FORM GSTR-9 Table 8A is, from FY 2023-24, the credit "reflected in table 3(I) of FORM GSTR-2B" (Notification 12/2024-Central
--      Tax, stored). The product keeps the 2B's documents and not that total, and a year of documents is not a read a four-number
--      answer may make. Nor could it be made from them: a stored document does not say it was a reverse-charge one, which 3(I) leaves
--      out.
--   3. The annual return's late fee stops at a share of the "turnover in the State or Union territory" (CGST s.47(2) with Notification
--      7/2023-Central Tax, stored), and nothing held a State's turnover, so the fee was shown without its limit.
--
-- WHAT THIS DOES
--   1. `purchase_bill_lines.untaxed_kind`: composition, exempt, nil_rated or non_gst; NULL where nobody has said. Every line written
--      before this is NULL, which the return NAMES with its value and never declares.
--   2. `gstr2b_reconciliations.credit_*_paise` (Table 3 Part A section I), `credit_note_*_paise` (Part B) and
--      `credit_documents_left_out`, written when the file is reconciled. The two halves are kept apart because the notification says
--      "table 3(I)" and a later one "table 3", so whether credit notes are taken off is shown and not chosen. NULL on every
--      reconciliation before this: that month is named and its file can be uploaded again.
--      `replace_gstr2b_reconciliation__unguarded` is 794's body (its last definition) with those nine columns in the header's INSERT
--      and nothing else changed; 486's guarded wrapper calls it by name and is untouched.
--   3. `gstr9c_reconciliations.turnover_in_state_paise`: one row there is already one registration's year, which is the key the fee
--      needs. NULL means not recorded, and the fee is then shown without its limit and says so.
--
-- WHO: unchanged. All three tables are written by the API alone, and nothing is granted here.
-- Idempotent.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.purchase_bill_lines ADD COLUMN IF NOT EXISTS untaxed_kind TEXT;
ALTER TABLE public.purchase_bill_lines DROP CONSTRAINT IF EXISTS purchase_bill_lines_untaxed_kind_check;
ALTER TABLE public.purchase_bill_lines ADD CONSTRAINT purchase_bill_lines_untaxed_kind_check CHECK (
    untaxed_kind IS NULL
    OR (untaxed_kind IN ('composition', 'exempt', 'nil_rated', 'non_gst') AND gst_rate_bps = 0)
);
COMMENT ON COLUMN public.purchase_bill_lines.untaxed_kind IS
    'Why this line bears no GST, for GSTR-3B Table 5 (POST-A-059, migration 859): composition (the supplier is under the composition scheme), '
    'exempt, nil_rated or non_gst. NULL: nobody has said, which the return names and never declares. Only on a line at 0%.';

-- A standing bill says it once and each bill it raises carries it.
ALTER TABLE public.recurring_purchase_bill_template_lines ADD COLUMN IF NOT EXISTS untaxed_kind TEXT;
ALTER TABLE public.recurring_purchase_bill_template_lines DROP CONSTRAINT IF EXISTS recurring_purchase_bill_template_lines_untaxed_kind_check;
ALTER TABLE public.recurring_purchase_bill_template_lines ADD CONSTRAINT recurring_purchase_bill_template_lines_untaxed_kind_check CHECK (
    untaxed_kind IS NULL
    OR (untaxed_kind IN ('composition', 'exempt', 'nil_rated', 'non_gst') AND gst_rate_bps = 0)
);
COMMENT ON COLUMN public.recurring_purchase_bill_template_lines.untaxed_kind IS
    'purchase_bill_lines.untaxed_kind for the bills this template raises (POST-A-059, migration 859).';

ALTER TABLE public.gstr2b_reconciliations
    ADD COLUMN IF NOT EXISTS credit_igst_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_cgst_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_sgst_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_cess_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_note_igst_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_note_cgst_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_note_sgst_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_note_cess_paise BIGINT,
    ADD COLUMN IF NOT EXISTS credit_documents_left_out INTEGER;
COMMENT ON COLUMN public.gstr2b_reconciliations.credit_igst_paise IS
    'With credit_cgst/sgst/cess_paise (POST-A-063, migration 859): FORM GSTR-2B Table 3 Part A section I as the file gives it, the credit '
    'available on invoices and debit notes from registered persons other than reverse charge. NULL: reconciled before it was kept, never nil.';
COMMENT ON COLUMN public.gstr2b_reconciliations.credit_note_igst_paise IS
    'With credit_note_cgst/sgst/cess_paise (POST-A-063, migration 859): Table 3 Part B, the credit notes of the same supplies, as a positive '
    'amount to be taken off. NULL with credit_igst_paise.';
COMMENT ON COLUMN public.gstr2b_reconciliations.credit_documents_left_out IS
    'How many documents of Table 3 the two totals leave out: amended ones, which the file gives whole and not as a difference, and those in a '
    'section the product does not read (POST-A-063, migration 859). NULL with the totals.';

ALTER TABLE public.gstr9c_reconciliations ADD COLUMN IF NOT EXISTS turnover_in_state_paise BIGINT;
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_turnover_in_state_check;
ALTER TABLE public.gstr9c_reconciliations ADD CONSTRAINT gstr9c_reconciliations_turnover_in_state_check
    CHECK (turnover_in_state_paise IS NULL OR turnover_in_state_paise >= 0);
COMMENT ON COLUMN public.gstr9c_reconciliations.turnover_in_state_paise IS
    'This registration''s turnover in its State or Union territory for the year (CGST s.2(112)), as the CA states it; it caps the annual '
    'return''s late fee, s.47(2) (POST-A-061, migration 859). NULL: not recorded.';

CREATE OR REPLACE FUNCTION public.replace_gstr2b_reconciliation__unguarded(
    p_firm_id   UUID,
    p_client_id UUID,
    p_period    TEXT,
    p_documents JSONB,   -- [] is legitimate: a 2B in which nobody filed anything
    p_header    JSONB    -- exactly one object
)
RETURNS TABLE (document_count INTEGER)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
    v_docs INTEGER := 0;
    v_main TEXT;
    v_registration TEXT;
BEGIN
    IF p_firm_id IS NULL OR p_client_id IS NULL
       OR p_period IS NULL OR btrim(p_period) = '' THEN
        RAISE EXCEPTION 'firm, client and period are all required.'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_header IS NULL OR jsonb_typeof(p_header) <> 'object' THEN
        RAISE EXCEPTION 'A reconciliation must carry exactly one header row.'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_documents IS NULL OR jsonb_typeof(p_documents) <> 'array' THEN
        RAISE EXCEPTION 'Documents must be a JSON array (possibly empty).'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    -- WHICH REGISTRATION'S 2B THIS IS (migration 794, POST-B-091): the GSTIN the file names, which the upload has already routed to
    -- the client holding it. A file naming none is the client's main registration's, and so is every row written before 794 (it
    -- recorded none): the main GSTIN stands in for an absent one on both sides, so a re-upload of the main registration's 2B
    -- replaces the period's earlier rows, and another registration's 2B replaces only its own.
    SELECT NULLIF(btrim(c.gstin), '') INTO v_main FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id;
    v_registration := COALESCE(NULLIF(btrim(p_header->>'gstin'), ''), v_main);

    DELETE FROM public.gstr2a_records
     WHERE firm_id = p_firm_id AND client_id = p_client_id
       AND return_period = p_period
       AND COALESCE(registration_gstin, v_main) IS NOT DISTINCT FROM v_registration;

    DELETE FROM public.gstr2b_reconciliations
     WHERE firm_id = p_firm_id AND client_id = p_client_id
       AND return_period = p_period
       AND COALESCE(NULLIF(btrim(gstin), ''), v_main) IS NOT DISTINCT FROM v_registration;

    -- firm_id, client_id and return_period come from the PARAMETERS, never from
    -- the payload: this function is SECURITY DEFINER, so a document object
    -- naming another firm would otherwise write across the tenant boundary.
    INSERT INTO public.gstr2a_records (
        firm_id, client_id, return_period, registration_gstin, section, document_type,
        supplier_gstin, supplier_name, supplier_trade_name,
        invoice_number, invoice_date,
        taxable_value_paise, igst_paise, cgst_paise, sgst_paise, cess_paise,
        invoice_value_paise,
        itc_available, itc_unavailable_reason_code, itc_unavailable_reason,
        supplier_filed_on, is_amendment, amends_document_number,
        source, purchase_bill_id, match_status, match_difference_paise,
        reconciled_at, updated_at)
    SELECT
        p_firm_id, p_client_id, p_period, v_registration,
        -- section and document_type are NOT NULL with defaults of their own.
        COALESCE(d->>'section', 'b2b'), COALESCE(d->>'document_type', 'invoice'),
        d->>'supplier_gstin', d->>'supplier_name', d->>'supplier_trade_name',
        d->>'invoice_number', NULLIF(d->>'invoice_date', '')::DATE,
        COALESCE((d->>'taxable_value_paise')::BIGINT, 0),
        COALESCE((d->>'igst_paise')::BIGINT, 0),
        COALESCE((d->>'cgst_paise')::BIGINT, 0),
        COALESCE((d->>'sgst_paise')::BIGINT, 0),
        COALESCE((d->>'cess_paise')::BIGINT, 0),
        COALESCE((d->>'invoice_value_paise')::BIGINT, 0),
        -- itc_available is TEXT, not BOOLEAN. It carries the portal's own
        -- `itcavl` flag — 'Y', 'N', or '' where 2B did not say — and
        -- domain/gst/gstr2b.py types it `str` for the same reason: "no answer"
        -- is a third state, and a boolean cannot hold it. Casting it to
        -- BOOLEAN here would have turned every '' into an error and every
        -- 'N' into a failed cast.
        COALESCE(d->>'itc_available', ''),
        -- These three are NOT NULL DEFAULT '' (migration 340). A key absent
        -- from the payload yields SQL NULL from ->>, which the column refuses,
        -- so each coalesces to the column's own default rather than relying on
        -- the caller always sending it.
        COALESCE(d->>'itc_unavailable_reason_code', ''),
        COALESCE(d->>'itc_unavailable_reason', ''),
        NULLIF(d->>'supplier_filed_on', '')::DATE,
        COALESCE((d->>'is_amendment')::BOOLEAN, FALSE),
        COALESCE(d->>'amends_document_number', ''),
        COALESCE(d->>'source', 'upload'),
        NULLIF(d->>'purchase_bill_id', '')::UUID,
        COALESCE(d->>'match_status', 'unmatched'),
        COALESCE((d->>'match_difference_paise')::BIGINT, 0),
        COALESCE(NULLIF(d->>'reconciled_at', '')::TIMESTAMPTZ, now()),
        COALESCE(NULLIF(d->>'updated_at', '')::TIMESTAMPTZ, now())
      FROM jsonb_array_elements(p_documents) d;

    GET DIAGNOSTICS v_docs = ROW_COUNT;

    INSERT INTO public.gstr2b_reconciliations (
        firm_id, client_id, return_period, gstin, file_return_period,
        generated_on, sections_seen, document_count, book_bill_count,
        parsed_ok, problems, reconciled_at, updated_at,
        credit_igst_paise, credit_cgst_paise, credit_sgst_paise, credit_cess_paise,
        credit_note_igst_paise, credit_note_cgst_paise, credit_note_sgst_paise, credit_note_cess_paise, credit_documents_left_out)
    VALUES (
        p_firm_id, p_client_id, p_period,
        v_registration, p_header->>'file_return_period',
        p_header->>'generated_on',
        COALESCE(ARRAY(SELECT jsonb_array_elements_text(
            COALESCE(p_header->'sections_seen', '[]'::JSONB))), ARRAY[]::TEXT[]),
        COALESCE((p_header->>'document_count')::INTEGER, v_docs),
        COALESCE((p_header->>'book_bill_count')::INTEGER, 0),
        COALESCE((p_header->>'parsed_ok')::BOOLEAN, TRUE),
        COALESCE(ARRAY(SELECT jsonb_array_elements_text(
            COALESCE(p_header->'problems', '[]'::JSONB))), ARRAY[]::TEXT[]),
        now(), now(),
        -- Migration 859: NULL where the caller sent none (an API older than this), which reads as "not kept" and never as nil.
        (p_header->>'credit_igst_paise')::BIGINT, (p_header->>'credit_cgst_paise')::BIGINT,
        (p_header->>'credit_sgst_paise')::BIGINT, (p_header->>'credit_cess_paise')::BIGINT,
        (p_header->>'credit_note_igst_paise')::BIGINT, (p_header->>'credit_note_cgst_paise')::BIGINT,
        (p_header->>'credit_note_sgst_paise')::BIGINT, (p_header->>'credit_note_cess_paise')::BIGINT,
        (p_header->>'credit_documents_left_out')::INTEGER);

    document_count := v_docs;
    RETURN NEXT;
END;
$$;


-- ── what must hold ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE n.nspname = 'public' AND p.proname = 'replace_gstr2b_reconciliation__unguarded'
                     AND p.prosecdef AND p.prosrc LIKE '%v_registration%' AND p.prosrc LIKE '%credit_documents_left_out%') THEN
        RAISE EXCEPTION 'migration 859: replace_gstr2b_reconciliation__unguarded does not keep the credit total';
    END IF;
    IF has_function_privilege('authenticated', 'public.replace_gstr2b_reconciliation__unguarded(uuid, uuid, text, jsonb, jsonb)', 'EXECUTE') THEN
        RAISE EXCEPTION 'migration 859: a signed-in session may run the unguarded replace';
    END IF;
END $$;

COMMIT;
