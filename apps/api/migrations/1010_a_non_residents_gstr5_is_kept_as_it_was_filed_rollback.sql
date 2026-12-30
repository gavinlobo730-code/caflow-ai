-- Rollback of migration 1010. Refused while a return is on record: its row is the only copy of what a GSTR-5 said, so export gstr5_returns and take each return back first.
-- A month closed from the compliance calendar stays closed: its row in public.filings is not this migration's.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.gstr5_returns') IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM public.gstr5_returns) THEN
            RAISE EXCEPTION 'gstr5_returns holds returns recorded as filed. Take each one back before rolling migration 1010 back.';
        END IF;
    END IF;
END $$;

DROP FUNCTION IF EXISTS public.take_back_gstr5_return(uuid, uuid, text, text, date, date);
DROP FUNCTION IF EXISTS public.record_gstr5_return(uuid, uuid, text, text, date, date, date, text, jsonb, jsonb, bigint, bigint, bigint, uuid);
DROP TABLE IF EXISTS public.gstr5_returns;

DROP POLICY IF EXISTS bills_of_entry_read_tier ON public.bills_of_entry;
CREATE POLICY bills_of_entry_read_tier ON public.bills_of_entry AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('compliance_record', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('gst', 'compute', 'Executive')));

COMMIT;
