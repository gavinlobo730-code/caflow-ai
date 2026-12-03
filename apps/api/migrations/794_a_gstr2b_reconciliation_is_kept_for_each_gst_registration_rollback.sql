-- Rollback of migration 794: the GSTR-2B reconciliation is kept one per client and month again (366's body, 341's and 366's keys).
-- Refused while a month holds more than one registration's reconciliation: the old key cannot hold them, and which to keep is a
-- decision, not a rollback. The API that reads per registration must be rolled back first.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.gstr2b_reconciliations GROUP BY client_id, return_period HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'rollback of 794: a month holds more than one registration''s GSTR-2B reconciliation';
    END IF;
END $$;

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

    DELETE FROM public.gstr2a_records
     WHERE firm_id = p_firm_id AND client_id = p_client_id
       AND return_period = p_period;

    DELETE FROM public.gstr2b_reconciliations
     WHERE firm_id = p_firm_id AND client_id = p_client_id
       AND return_period = p_period;

    -- firm_id, client_id and return_period come from the PARAMETERS, never from
    -- the payload: this function is SECURITY DEFINER, so a document object
    -- naming another firm would otherwise write across the tenant boundary.
    INSERT INTO public.gstr2a_records (
        firm_id, client_id, return_period, section, document_type,
        supplier_gstin, supplier_name, supplier_trade_name,
        invoice_number, invoice_date,
        taxable_value_paise, igst_paise, cgst_paise, sgst_paise, cess_paise,
        invoice_value_paise,
        itc_available, itc_unavailable_reason_code, itc_unavailable_reason,
        supplier_filed_on, is_amendment, amends_document_number,
        source, purchase_bill_id, match_status, match_difference_paise,
        reconciled_at, updated_at)
    SELECT
        p_firm_id, p_client_id, p_period,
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
        parsed_ok, problems, reconciled_at, updated_at)
    VALUES (
        p_firm_id, p_client_id, p_period,
        p_header->>'gstin', p_header->>'file_return_period',
        p_header->>'generated_on',
        COALESCE(ARRAY(SELECT jsonb_array_elements_text(
            COALESCE(p_header->'sections_seen', '[]'::JSONB))), ARRAY[]::TEXT[]),
        COALESCE((p_header->>'document_count')::INTEGER, v_docs),
        COALESCE((p_header->>'book_bill_count')::INTEGER, 0),
        COALESCE((p_header->>'parsed_ok')::BOOLEAN, TRUE),
        COALESCE(ARRAY(SELECT jsonb_array_elements_text(
            COALESCE(p_header->'problems', '[]'::JSONB))), ARRAY[]::TEXT[]),
        now(), now());

    document_count := v_docs;
    RETURN NEXT;
END;
$$;


DROP INDEX IF EXISTS public.uq_gstr2b_reconciliations_period;
CREATE UNIQUE INDEX IF NOT EXISTS uq_gstr2b_reconciliations_period ON public.gstr2b_reconciliations (client_id, return_period);

DROP INDEX IF EXISTS public.uq_gstr2a_records_document;
CREATE UNIQUE INDEX IF NOT EXISTS uq_gstr2a_records_document
  ON public.gstr2a_records (client_id, return_period, section, document_type, supplier_gstin, invoice_number);

ALTER TABLE public.gstr2a_records DROP CONSTRAINT IF EXISTS gstr2a_records_registration_gstin_shape;
ALTER TABLE public.gstr2a_records DROP COLUMN IF EXISTS registration_gstin;

COMMIT;
