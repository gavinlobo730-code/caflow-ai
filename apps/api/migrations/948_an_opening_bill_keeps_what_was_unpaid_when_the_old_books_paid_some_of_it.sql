-- 948: a bill carried over from the old books keeps what was unpaid on it on the opening day, once the old books' own vouchers have moved it (POST-A-946).
--
-- A client's unpaid bills come over as they stood on the day its books here begin (migration 391), and the vouchers of the old books that came in after
-- them (944) paid some and raised others. The bills are now brought to where those vouchers leave them, and since more vouchers may come, or the ones
-- that came be undone, what each bill was on the opening day has to be kept beside what it is.
--
--   `opening_day_paise` on the two document headers: NULL, the bill is as it was on the opening day; nil, the old vouchers raised it; anything else, what
--     was unpaid then. A row that is deleted and still has it is a bill the old books paid in full, which comes back if they no longer do.
--   `carried_over_moved`: what the old vouchers moved for each customer and supplier of a client, in one document. An opening balance and this together
--     are what the party's bills have to add up to, and a client's vouchers are not a set of rows to fetch for a total.
--
-- WHO MAY TOUCH IT: the two headers are written by the API alone (POST-A-471), and the function is the server's alone.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.client_sales_invoices ADD COLUMN IF NOT EXISTS opening_day_paise BIGINT;
ALTER TABLE public.purchase_bills        ADD COLUMN IF NOT EXISTS opening_day_paise BIGINT;

ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_opening_day_check;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_opening_day_check
    CHECK (opening_day_paise IS NULL OR (is_opening AND opening_day_paise >= 0));
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_opening_day_check;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_opening_day_check
    CHECK (opening_day_paise IS NULL OR (is_opening AND opening_day_paise >= 0));

COMMENT ON COLUMN public.client_sales_invoices.opening_day_paise IS
    'POST-A-946, migration 948. On an invoice carried over from the old books: what was unpaid on the opening day, where their own vouchers have moved it since. Nil: they raised it. NULL: it is as it was.';
COMMENT ON COLUMN public.purchase_bills.opening_day_paise IS
    'POST-A-946, migration 948. On a bill carried over from the old books: what was unpaid on the opening day, where their own vouchers have moved it since. Nil: they raised it. NULL: it is as it was.';

CREATE OR REPLACE FUNCTION public.carried_over_moved(p_firm_id uuid, p_client_id uuid)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $function$
    -- Above nil where the party owes more, or is owed more, than on the opening day.
    SELECT jsonb_build_object(
        'customer', COALESCE((SELECT jsonb_object_agg(m.party, m.paise) FROM (
            SELECT p.customer_id::text AS party, SUM(p.debit_paise - p.credit_paise)::bigint AS paise FROM public.carried_over_voucher_parties p
             WHERE p.firm_id = p_firm_id AND p.client_id = p_client_id AND p.customer_id IS NOT NULL GROUP BY p.customer_id) m), '{}'::jsonb),
        'vendor', COALESCE((SELECT jsonb_object_agg(m.party, m.paise) FROM (
            SELECT p.vendor_id::text AS party, SUM(p.credit_paise - p.debit_paise)::bigint AS paise FROM public.carried_over_voucher_parties p
             WHERE p.firm_id = p_firm_id AND p.client_id = p_client_id AND p.vendor_id IS NOT NULL GROUP BY p.vendor_id) m), '{}'::jsonb));
$function$;

COMMENT ON FUNCTION public.carried_over_moved(uuid, uuid) IS
    'POST-A-946, migration 948. What the vouchers of a client''s old books moved for each customer and supplier since the opening day. The server alone.';

REVOKE ALL ON FUNCTION public.carried_over_moved(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.carried_over_moved(uuid, uuid) TO service_role;

COMMIT;
