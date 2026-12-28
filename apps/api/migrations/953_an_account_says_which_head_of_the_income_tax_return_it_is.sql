-- Migration 953: which head of the return's profit and loss account an account is (ledger POST-A-343).
--
-- WHY
--   ITR-3, ITR-5 and ITR-6 take income and expenditure in about eighty boxes of their own (freight, rents, repairs, audit fee, and the
--   trading and manufacturing accounts above them), and an account carries one Schedule III caption, so the books could fill seven of them.
--
-- WHAT THIS DOES
--   `chart_of_accounts.itr_head`: the key of one head in `domain/income_tax/itr_heads.py`, as the CA chose it. NULL is not chosen, and nothing
--   infers it. It is on the account because what an account is does not change from client to client; what is a factory cost in one client's
--   books and an office cost in another's is two accounts. The heads themselves are the forms' and change with them each year, so the
--   vocabulary is held in the code, where a test reads it against the Department's schemas, and the column holds only its shape.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 953_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.chart_of_accounts ADD COLUMN IF NOT EXISTS itr_head text;
ALTER TABLE public.chart_of_accounts DROP CONSTRAINT IF EXISTS chart_of_accounts_itr_head_is_a_key;
ALTER TABLE public.chart_of_accounts ADD CONSTRAINT chart_of_accounts_itr_head_is_a_key CHECK (itr_head IS NULL OR itr_head ~ '^[a-z][a-z0-9_]{1,59}$');
COMMENT ON COLUMN public.chart_of_accounts.itr_head IS 'Which head of the income-tax return''s trading, manufacturing or profit and loss account this account is, as the CA chose it (POST-A-343). A key of domain/income_tax/itr_heads.py.';

COMMIT;
