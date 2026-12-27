-- Migration 927: a firm edits the stages an obligation is worked in, and may have the task made by itself before the due date (POST-A-206).
--
-- WHAT WAS MISSING
--   An obligation can be worked as a task whose checklist is its stages (13-12-2026), but the stages were the product's own words for every firm, and
--   the task was made only when somebody pressed the button, so work nobody pressed for was on nobody's list.
--
-- WHAT THIS DOES
--   `obligation_stage_lists`: one row per firm and kind of obligation that the firm has changed. No row is the product's own stages and no task made by
--   itself, which is how every firm stands today. `stages` is the firm's list in order, NULL where it keeps the product's; `make_task_days_before` is how
--   many days before the due date the nightly run makes the task, NULL where it does not. The words of a stage are the firm's; the API checks each, and
--   the database holds the shape: 1 to 20 stages, and a day count from 1 to 90.
--
-- WHO MAY TOUCH IT: the API alone. The signed-in role holds no privilege, row security is on and there is no policy.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.obligation_stage_lists (
    id                    uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id               uuid        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    -- The calendar's own key ("GSTR3B"), or 'GENERAL' for every kind that has no list of its own.
    obligation_type       text        NOT NULL,
    stages                jsonb,
    make_task_days_before integer,
    updated_by            uuid        REFERENCES public.users(id) ON DELETE SET NULL,
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT obligation_stage_lists_one_a_kind UNIQUE (firm_id, obligation_type),
    CONSTRAINT obligation_stage_lists_kind_check CHECK (obligation_type ~ '^[A-Z0-9_]{1,40}$'),
    CONSTRAINT obligation_stage_lists_stages_check CHECK (
        stages IS NULL OR (jsonb_typeof(stages) = 'array' AND jsonb_array_length(stages) BETWEEN 1 AND 20)),
    CONSTRAINT obligation_stage_lists_days_check CHECK (make_task_days_before IS NULL OR make_task_days_before BETWEEN 1 AND 90),
    CONSTRAINT obligation_stage_lists_says_something CHECK (stages IS NOT NULL OR make_task_days_before IS NOT NULL)
);

COMMENT ON TABLE public.obligation_stage_lists IS
    'POST-A-206, migration 927. A firm''s own stages for a kind of obligation, and how many days before the due date its task is made by itself. '
    'No row is the product''s stages and no task made by itself. Written by the API only.';

SELECT public.guard_member_firm('public.obligation_stage_lists');

DROP TRIGGER IF EXISTS trg_audit_capture ON public.obligation_stage_lists;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.obligation_stage_lists
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.obligation_stage_lists ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.obligation_stage_lists FROM PUBLIC;
REVOKE ALL ON public.obligation_stage_lists FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.obligation_stage_lists TO service_role;

COMMIT;
