-- Migration 959: a firm can turn off its AI's reading of its clients' books (ledger POST-B-082, decided by the owner on 29-11-2026).
--
-- WHAT WAS MISSING. The assistant inside a client is given that client's totals for the year and, where the platform has switched it on for the firm, the
-- figures a question points to. A firm that does not want its clients' figures sent to an AI provider had no way to say so but to block each person from the AI.
--
-- WHAT THIS DOES. Two columns on `ai_firm_budgets`, the one row a firm has for how it uses the AI: when the reading was turned off, and by which member. NULL is
-- on, which is what every firm has today, so nothing changes until a Partner turns it off. Read and written by the API's privileged client behind
-- `firm:admin`, as the allowance on the same row is; the table's grants and policies are untouched. The member named is checked to be the firm's own by the guard
-- every person column has (migration 566's `guard_member_firm`, called again below because the column is new).
--
-- Idempotent. Reversible: 959_..._rollback.sql drops the two columns.

ALTER TABLE public.ai_firm_budgets
    ADD COLUMN IF NOT EXISTS books_off_at timestamptz NULL,
    ADD COLUMN IF NOT EXISTS books_off_by uuid NULL REFERENCES public.users(id) ON DELETE SET NULL;

COMMENT ON COLUMN public.ai_firm_budgets.books_off_at IS
    'When the firm turned off its AI''s reading of client books, or NULL while it is on (POST-B-082).';
COMMENT ON COLUMN public.ai_firm_budgets.books_off_by IS
    'The member (public.users.id) who turned it off.';

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.ai_firm_budgets');
    IF (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'ai_firm_budgets'
        AND column_name IN ('books_off_at', 'books_off_by')) <> 2 THEN
        RAISE EXCEPTION 'migration 959: the two columns are not on ai_firm_budgets';
    END IF;
END $$;
