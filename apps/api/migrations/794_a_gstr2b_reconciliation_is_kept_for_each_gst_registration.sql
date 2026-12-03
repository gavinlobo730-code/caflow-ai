-- Migration 794: a client's GSTR-2B reconciliation is kept for each of its GST registrations (POST-B-091).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- A GSTR-2B is generated for one GSTIN, and a client with several registrations receives one for each, every month. The
-- reconciliation was kept ONE per client and month: `uq_gstr2b_reconciliations_period` is (client_id, return_period), the
-- documents' key (`uq_gstr2a_records_document`) names no registration, and `replace_gstr2b_reconciliation` deleted the client's
-- whole month before writing. So the second registration's 2B REPLACED the first's, and each was matched against every bill.
-- Migration 793 made each bill name its registration; this makes the 2B side keep one reconciliation per registration.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
--   1. `gstr2a_records.registration_gstin`: the registration a 2B document was reported to. NULL on every row written before this,
--      which is the main registration's (the only one a 2B could be kept for).
--   2. Both keys take the registration: a reconciliation per (client, month, registration), a document per (client, month,
--      registration, section, type, supplier, number).
--   3. `replace_gstr2b_reconciliation__unguarded` (366's body, behind 486's guard, which is unchanged) replaces only the registration
--      the file is for: the header's GSTIN, or the main one where the file names none. An absent registration on a stored row reads
--      as the main one, so the main registration's re-upload replaces what was kept before this migration.
--
-- The guarded wrapper `replace_gstr2b_reconciliation` (486) is untouched; it calls this by name, and the signature is unchanged.
-- Body derived from migration 366, the last migration that defined it (486 renamed it and wrapped it, and restated nothing).
-- DEPLOY ORDER: the API that reads per registration follows; until then it reads the main registration's rows as before.
-- Idempotent. Reversible: 794_..._rollback.sql restores 366's body and the two keys (and refuses if a month already holds two).

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.gstr2a_records ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.gstr2a_records DROP CONSTRAINT IF EXISTS gstr2a_records_registration_gstin_shape;
ALTER TABLE public.gstr2a_records ADD CONSTRAINT gstr2a_records_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.gstr2a_records.registration_gstin IS
  'POST-B-091, migration 794: the client''s GST registration this 2B document was reported to. NULL (every row before 794) is the '
  'client''s main registration.';

DROP INDEX IF EXISTS public.uq_gstr2a_records_document;
CREATE UNIQUE INDEX IF NOT EXISTS uq_gstr2a_records_document
  ON public.gstr2a_records
     (client_id, return_period, COALESCE(registration_gstin, ''), section, document_type, supplier_gstin, invoice_number);
COMMENT ON INDEX public.uq_gstr2a_records_document IS
  'document_type is in the key because cdnr carries credit notes and debit notes in one section, and a supplier numbers the two '
  'series independently; the registration because each GSTIN receives its own 2B (migration 794).';

DROP INDEX IF EXISTS public.uq_gstr2b_reconciliations_period;
CREATE UNIQUE INDEX IF NOT EXISTS uq_gstr2b_reconciliations_period
  ON public.gstr2b_reconciliations (client_id, return_period, COALESCE(gstin, ''));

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
        parsed_ok, problems, reconciled_at, updated_at)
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
        now(), now());

    document_count := v_docs;
    RETURN NEXT;
END;
$$;


-- ── what must hold ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE n.nspname = 'public' AND p.proname = 'replace_gstr2b_reconciliation__unguarded'
                     AND p.prosecdef AND p.prosrc LIKE '%v_registration%') THEN
        RAISE EXCEPTION 'migration 794: replace_gstr2b_reconciliation__unguarded is not the registration-aware body';
    END IF;
    IF has_function_privilege('authenticated', 'public.replace_gstr2b_reconciliation__unguarded(uuid, uuid, text, jsonb, jsonb)', 'EXECUTE') THEN
        RAISE EXCEPTION 'migration 794: a signed-in session may run the unguarded replace';
    END IF;
END $$;

COMMIT;
