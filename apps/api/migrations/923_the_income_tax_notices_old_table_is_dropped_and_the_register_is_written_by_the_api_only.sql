-- Migration 923: the income-tax notices' old table is dropped, and the register of notices is written by the API only (POST-A-917).
--
-- WHAT WAS WRONG
--
-- Two registers of notices, and the owner chose one (14 December 2026, POST-B-123). Since that change is live the income-tax notices screen reads and
-- writes `government_notices` through the server, and nothing in the product names `it_notices`. Both were still open to a hand-made request with a
-- signed-in token: a notice could be written into the dead table, where nobody would ever see it, or into the register, where it would count in the
-- client's health with no task, no bell and no audit row, or be marked approved by nobody.
--
-- WHAT THIS DOES
--
--   1. MOVES any row of `it_notices` into the register, as the screen would have recorded it, and refuses (rolls back) if one is left behind. Production
--      held none when it was read on 27 December 2026; a row typed on the old screen since is the only reason this step exists. 'pending' is 'open'. An
--      amount of nil becomes NULL, because the old screen saved nil for a box left empty and the two cannot be told apart. The documents keep the paths
--      they are stored under. A moved notice makes no task and tells nobody.
--   2. DROPS `it_notices`, without CASCADE, so an object that came to depend on it stops the migration instead of going with it. Its policies go with it.
--   3. REVOKES INSERT, UPDATE, DELETE and TRUNCATE on `government_notices` from PUBLIC, `authenticated` and `anon`. Reading stays: the client's
--      compliance page reads the register with the person's own session. The three write policies of 489 stay as the second lock, as 823 left its own.
--
-- DEPLOY ORDER: after the code of POST-B-123. The code before it wrote the register with the caller's own session and would be refused.
-- Idempotent. Reversible: the rollback brings the table back empty and gives the verbs back.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
    left_behind integer;
BEGIN
    IF to_regclass('public.it_notices') IS NULL THEN
        RETURN;
    END IF;
    INSERT INTO public.government_notices
        (id, firm_id, client_id, notice_type, authority, section, assessment_year, received_on, amount_demanded_paise, response_due_date, status,
         description, notice_storage_path, response_storage_path, ca_approved, ca_approved_at, created_at, updated_at)
    SELECT n.id, n.firm_id, n.client_id, 'income_tax_notice', 'Income Tax Department', NULLIF(btrim(n.notice_type), ''), n.assessment_year, n.date_received,
           NULLIF(n.amount_demanded_paise, 0), n.response_due_date, CASE n.status WHEN 'pending' THEN 'open' ELSE n.status END,
           COALESCE(n.notes, ''), n.notice_storage_path, n.response_storage_path, true, COALESCE(n.created_at, now()), COALESCE(n.created_at, now()), now()
      FROM public.it_notices n
    ON CONFLICT (id) DO NOTHING;
    SELECT count(*) INTO left_behind FROM public.it_notices n WHERE NOT EXISTS (SELECT 1 FROM public.government_notices g WHERE g.id = n.id);
    IF left_behind > 0 THEN
        RAISE EXCEPTION 'migration 923: % income-tax notices were not moved into the register', left_behind;
    END IF;
END $$;

DROP TABLE IF EXISTS public.it_notices;

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.government_notices FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    r text;
    verb text;
BEGIN
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
            IF has_table_privilege(r, 'public.government_notices', verb) THEN
                RAISE EXCEPTION 'migration 923: % still holds % on government_notices', r, verb;
            END IF;
        END LOOP;
        IF has_any_column_privilege(r, 'public.government_notices', 'INSERT') OR has_any_column_privilege(r, 'public.government_notices', 'UPDATE') THEN
            RAISE EXCEPTION 'migration 923: % still holds a column-level write privilege on government_notices', r;
        END IF;
    END LOOP;
    IF NOT has_table_privilege('authenticated', 'public.government_notices', 'SELECT') THEN
        RAISE EXCEPTION 'migration 923: authenticated no longer reads government_notices';
    END IF;
    FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE'] LOOP
        IF NOT has_table_privilege('service_role', 'public.government_notices', verb) THEN
            RAISE EXCEPTION 'migration 923: service_role no longer holds % on government_notices', verb;
        END IF;
    END LOOP;
END $$;

COMMIT;
