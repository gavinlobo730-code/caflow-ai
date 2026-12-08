-- Migration 819: an account's code and name are unique within what one client sees, not across the whole firm (POST-B-337).
--
-- WHAT WAS WRONG
--   chart_of_accounts carried chart_of_accounts_firm_code_unique (firm_id, account_code) and chart_of_accounts_firm_name_unique
--   (firm_id, account_name), migration 015's, keyed on the FIRM whichever client owns the account. So two clients of one practice
--   could not each have an account called 'Rent' or numbered 5001, and a client's own ledger (a per-bank ledger, one typed from
--   inside a voucher) was refused because ANOTHER client already used the name. The owner decided on 1-12-2026 that a code and a
--   name are unique per client.
--
-- WHAT THIS DOES
--   A client sees its own accounts and the firm-level accounts every client shares (client_id NULL; migration 360 lets one stand
--   on any of the firm's entries), and lookups read "this client's or firm-level" by name or code. So the rule is uniqueness
--   within that view:
--     * one client's own accounts: the code by migration 003's (firm_id, client_id, account_code) key, which stays, and the name
--       by chart_of_accounts_client_name_unique;
--     * the firm-level accounts among themselves: chart_of_accounts_shared_code_unique and chart_of_accounts_shared_name_unique,
--       partial on client_id IS NULL (migration 003's key treats two NULL client ids as different, so it never covered them);
--     * a client's own account against a firm-level one: never the same code or name, by the trigger below, because a lookup that
--       reads both would otherwise find two. It takes a per-firm advisory lock so two inserts cannot pass it together, runs as the
--       table's owner so row security does not hide a clashing account in a client the caller is not assigned to, and refuses
--       with SQLSTATE 23505 naming chart_of_accounts_own_and_shared_code_unique or _name_unique, which core/exceptions turns into
--       a sentence.
--   Then the two firm-wide keys are dropped. Every rule above is implied by them, so no row in production breaks one (read on
--   8-12-2026: no two accounts of a firm share a code or a name).
--
-- WHAT IT DOES NOT DO
--   Names are compared exactly, as the old keys did. No account is changed, and nothing that inserts accounts names the old keys
--   (the four writers are plain inserts in apps/api; the ON CONFLICT clauses naming chart_of_accounts_firm_code_unique are in
--   migrations that ran once, before this one, on every database).
--
-- FOR A LATER MIGRATION THAT SEEDS A FIRM-LEVEL ACCOUNT FOR EVERY FIRM: `ON CONFLICT DO NOTHING` no longer skips a firm where one
--   client already owns an account of that name or code. Before this migration the firm-wide key turned that into a conflict the
--   clause swallowed; now the trigger refuses it, and ON CONFLICT does not catch a trigger's error, so the whole migration stops.
--   Test NOT EXISTS over the firm's whole chart instead. The tests that replay migrations 397, 482 and 553 put this migration's
--   rollback on their throwaway database first (tests/_chart_keys_before_819.py), because those ran against the old keys.
SELECT set_config('lock_timeout', '15s', true);

CREATE UNIQUE INDEX IF NOT EXISTS chart_of_accounts_client_name_unique
  ON public.chart_of_accounts (firm_id, client_id, account_name) WHERE client_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS chart_of_accounts_shared_code_unique
  ON public.chart_of_accounts (firm_id, account_code) WHERE client_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS chart_of_accounts_shared_name_unique
  ON public.chart_of_accounts (firm_id, account_name) WHERE client_id IS NULL;

CREATE OR REPLACE FUNCTION public.chart_of_accounts_own_and_shared_do_not_clash()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_clash text;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('chart_of_accounts:' || NEW.firm_id::text, 0));
  SELECT CASE WHEN a.account_code = NEW.account_code THEN 'code' ELSE 'name' END
    INTO v_clash
    FROM public.chart_of_accounts a
   WHERE a.firm_id = NEW.firm_id
     AND a.id <> NEW.id
     AND ((NEW.client_id IS NULL AND a.client_id IS NOT NULL) OR (NEW.client_id IS NOT NULL AND a.client_id IS NULL))
     AND (a.account_code = NEW.account_code OR a.account_name = NEW.account_name)
   ORDER BY (a.account_code = NEW.account_code) DESC
   LIMIT 1;
  IF v_clash = 'code' THEN
    RAISE EXCEPTION 'duplicate key value violates unique constraint "chart_of_accounts_own_and_shared_code_unique"'
      USING ERRCODE = 'unique_violation', CONSTRAINT = 'chart_of_accounts_own_and_shared_code_unique',
            DETAIL = 'A client''s own account and a firm-level account every client shares cannot have the same code.';
  ELSIF v_clash = 'name' THEN
    RAISE EXCEPTION 'duplicate key value violates unique constraint "chart_of_accounts_own_and_shared_name_unique"'
      USING ERRCODE = 'unique_violation', CONSTRAINT = 'chart_of_accounts_own_and_shared_name_unique',
            DETAIL = 'A client''s own account and a firm-level account every client shares cannot have the same name.';
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.chart_of_accounts_own_and_shared_do_not_clash() FROM PUBLIC;

DROP TRIGGER IF EXISTS chart_of_accounts_own_and_shared_do_not_clash ON public.chart_of_accounts;
CREATE TRIGGER chart_of_accounts_own_and_shared_do_not_clash
  BEFORE INSERT OR UPDATE OF firm_id, client_id, account_code, account_name ON public.chart_of_accounts
  FOR EACH ROW EXECUTE FUNCTION public.chart_of_accounts_own_and_shared_do_not_clash();

ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_firm_code_unique;
ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_firm_name_unique;
