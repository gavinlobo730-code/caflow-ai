-- Migration 841: a GSTR-3B return always names the GSTIN it is filed under (POST-B-314).
--
-- WHAT WAS WRONG
--   `gstr3b_returns.gstin` has been a bare nullable TEXT since migration 234 added it (036's CREATE TABLE left it out), while
--   `gstr1_returns.gstin` has been NOT NULL since 036. Migration 390 back-filled the blanks from `clients.gstin` and keyed the unique
--   index on (client_id, period, coalesce(gstin, '')), and deliberately did not SET NOT NULL, because a merge applies a migration to
--   production with no review step and one row it could not back-fill would have aborted the deploy. So the key constrained only
--   through the coalesce, and nothing refused a return saved with no GSTIN at all: a GSTR-3B is filed under one registration (CGST
--   Act s.39(1) with s.25(1), a registration per State), and a return that names none cannot be filed or matched to its GSTR-1.
--
-- WHAT WAS READ FIRST
--   Production, read-only, on 17-12-2026 (IST): 13 GSTR-3B returns, none with a NULL GSTIN (and 13 GSTR-1 returns, none either).
--   The one door that saves a GSTR-3B (routers/gst_workspace.py) takes the GSTIN as a required field and checks it, and a rebuild
--   keeps the saved row's own; the robot CA saves through that door. So nothing writes a NULL today.
--
-- WHAT THIS DOES
--   1. Back-fills again from `clients.gstin`, as 390 did, for any row written between the read and this migration (none is expected).
--   2. Refuses in words if a row still has no GSTIN, before the ALTER would refuse in Postgres's.
--   3. SET NOT NULL. The coalesce index of 390 stays: it is now exactly the plain key, and an index that does not depend on the
--      column's nullability cannot drift with it.
--
-- WHO: unchanged. Nothing is granted; the table is written by the API alone.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

UPDATE public.gstr3b_returns r
   SET gstin = c.gstin
  FROM public.clients c
 WHERE c.id = r.client_id
   AND r.gstin IS NULL
   AND c.gstin IS NOT NULL;

DO $$
DECLARE
    n BIGINT;
BEGIN
    SELECT count(*) INTO n FROM public.gstr3b_returns WHERE gstin IS NULL;
    IF n > 0 THEN
        RAISE EXCEPTION 'migration 841 refused: % GSTR-3B return(s) name no GSTIN and their client records none to fill it from', n;
    END IF;
END $$;

ALTER TABLE public.gstr3b_returns ALTER COLUMN gstin SET NOT NULL;

COMMENT ON COLUMN public.gstr3b_returns.gstin IS
    'The GSTIN this return is filed under (CGST Act s.39(1), one registration per State under s.25(1)). NOT NULL since migration '
    '841 (POST-B-314), as gstr1_returns.gstin has been since 036.';

COMMIT;
