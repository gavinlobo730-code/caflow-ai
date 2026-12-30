-- Rollback of 1003. Refused while a document stands: a return has declared the credit it carries.
BEGIN;

DO $$
BEGIN
    IF to_regclass('public.isd_documents') IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM public.isd_documents WHERE cancelled_at IS NULL) OR EXISTS (SELECT 1 FROM public.isd_transfers WHERE cancelled_at IS NULL) THEN
            RAISE EXCEPTION 'An Input Service Distributor document is on record: take each back before this is rolled back.';
        END IF;
    END IF;
END $$;

DROP FUNCTION IF EXISTS public.record_isd_return(uuid, uuid, text, text, date, text, uuid);
DROP FUNCTION IF EXISTS public.take_back_isd_documents(uuid, uuid, text, text, uuid, uuid);
DROP FUNCTION IF EXISTS public.issue_isd_documents(uuid, uuid, text, text, jsonb, jsonb, jsonb, uuid);
DROP FUNCTION IF EXISTS public.lock_an_isd(uuid, uuid, text);
DROP TABLE IF EXISTS public.isd_returns;
DROP TABLE IF EXISTS public.isd_document_lines;
DROP TABLE IF EXISTS public.isd_documents;
DROP TABLE IF EXISTS public.isd_service_users;
DROP TABLE IF EXISTS public.isd_transfers;
DROP TABLE IF EXISTS public.isd_recipient_years;
DROP FUNCTION IF EXISTS public.a_row_names_its_clients_own_registrations();

COMMIT;
