-- Rollback of migration 823: gives `authenticated` back the write verbs a database built from the migrations held on the six
-- tables before 823. THIS RE-OPENS THE HOLE: a signed-in session can again write these tables over PostgREST, outside the server's
-- rules. No code depends on the revoke (the screens and the API write through the server since POST-A-619), so nothing else needs
-- rolling back first. TRUNCATE is not given back: no migration granted it (it is a platform default) and PostgREST does not expose it.
GRANT INSERT, UPDATE, DELETE ON public.chart_of_accounts, public.customers, public.gstr1_returns, public.gstr3b_returns
    TO authenticated;
GRANT INSERT, UPDATE ON public.clients TO authenticated;
GRANT UPDATE (is_pinned) ON public.client_timeline_events TO authenticated;
