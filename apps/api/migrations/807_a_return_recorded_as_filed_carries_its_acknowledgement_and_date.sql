-- Migration 807: an income-tax return recorded as filed carries its acknowledgement number and its filing date (POST-B-340).
--
-- WHAT WAS WRONG
--   Until 19-10-2026 `POST /api/itr/filings/{id}/transition` accepted `filed`, and the filing screen offered "Move to Filed"
--   beside the acknowledgement form, so a return could be marked filed with no acknowledgement and no date, and could never be
--   given them afterwards (a filed return is refused a second acknowledgement). The door now refuses it, and the one path that
--   writes `filed` (`itr_workflow.record_acknowledgement`) writes the number and the date in the same update. But the rule was the
--   API's and the screen's alone: a Manager or Partner can still write `status = 'filed'` straight to `itr_filings` from the
--   browser (migration 488's policies limit who may update a row, not what status it may be given).
--
-- WHAT THIS DOES
--   A CHECK: a row whose status is 'filed' has an acknowledgement number and a filing date. Every other status is untouched, so a
--   draft, a return in review and one ready for filing may still have neither. The number is held to "present", not to a format:
--   the API's own request model asks for at least one character, and a stricter rule here would turn a request the API accepts
--   into a database error.
--
-- PRODUCTION, read on 6-12-2026 (IST) through the owner's read-only permission of 5-12-2026: `itr_filings` holds one row, in
--   draft, so no filed row lacks either and the constraint is added without repairing anything. The block below refuses to add it
--   if that has changed, naming the count, rather than failing the deploy on an anonymous constraint error.

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
  v_bad integer;
BEGIN
  SELECT count(*) INTO v_bad FROM public.itr_filings
   WHERE status = 'filed' AND (acknowledgement_number IS NULL OR filing_date IS NULL);
  IF v_bad > 0 THEN
    RAISE EXCEPTION 'migration 807: % income-tax return(s) are recorded as filed with no acknowledgement number or no filing date; '
                    'the CA who filed each must supply them before this rule can be added (POST-B-340)', v_bad;
  END IF;
END $$;

ALTER TABLE public.itr_filings DROP CONSTRAINT IF EXISTS itr_filings_filed_has_its_acknowledgement;
ALTER TABLE public.itr_filings
  ADD CONSTRAINT itr_filings_filed_has_its_acknowledgement
  CHECK (status <> 'filed' OR (acknowledgement_number IS NOT NULL AND filing_date IS NOT NULL));

COMMENT ON CONSTRAINT itr_filings_filed_has_its_acknowledgement ON public.itr_filings IS
  'A return recorded as filed carries the acknowledgement number and filing date the portal gave (migration 807, POST-B-340).';
