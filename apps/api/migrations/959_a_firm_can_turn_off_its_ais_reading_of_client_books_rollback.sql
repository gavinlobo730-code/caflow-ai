-- Rollback of migration 959: a firm can no longer turn off its AI's reading of client books. Which firms had, and who turned it off, is lost.
-- With the API still on this release, a firm's switch then cannot be read, and an unreadable switch counts as off.

-- The member-of-the-firm triggers name the column (migration 566 builds them from the table's keys to users), so they go first and are rebuilt below.
DROP TRIGGER IF EXISTS row_member_in_firm_ins ON public.ai_firm_budgets;
DROP TRIGGER IF EXISTS row_member_in_firm_upd ON public.ai_firm_budgets;

ALTER TABLE public.ai_firm_budgets
    DROP COLUMN IF EXISTS books_off_by,
    DROP COLUMN IF EXISTS books_off_at;

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.ai_firm_budgets');
END $$;
