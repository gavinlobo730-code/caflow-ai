-- Rollback of migration 923: `it_notices` comes back EMPTY, with row security on and no policy and no grant, so no signed-in session reaches it, and the
-- register's write verbs go back to `authenticated` as migration 252 gave them. THIS RE-OPENS THE HOLE: a signed-in session can again write a notice past the
-- server's rules, held only by the tiers of migration 489. The rows 923 moved stay in `government_notices`, where the screen reads them.

BEGIN;

CREATE TABLE IF NOT EXISTS public.it_notices (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id               UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id             UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    notice_type           TEXT NOT NULL,
    assessment_year       TEXT NOT NULL,
    date_received         DATE NOT NULL,
    amount_demanded_paise BIGINT DEFAULT 0,
    response_due_date     DATE,
    status                TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'responded', 'closed', 'appeal')),
    notice_storage_path   TEXT,
    response_storage_path TEXT,
    notes                 TEXT,
    created_at            TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE public.it_notices ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.it_notices FROM PUBLIC, anon, authenticated;
GRANT ALL ON public.it_notices TO service_role;

GRANT INSERT, UPDATE, DELETE ON public.government_notices TO authenticated;

COMMIT;
