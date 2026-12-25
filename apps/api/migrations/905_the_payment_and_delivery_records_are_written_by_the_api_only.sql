-- Migration 905: the payment and delivery records are written by the API only (ledger POST-A-008, the payment-and-delivery-records
-- tranche, part 2 of 2).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- `customer_payment_links` (a hosted payment link for an invoice), `customer_payments` (a payment a gateway reported, sealed to its
-- receipt), `customer_payment_events` (each gateway callback), `invoice_deliveries` (that an invoice, a reminder or a payment link was
-- mailed, to whom, and whether it bounced) and `customer_statement_deliveries` (the same for a statement of account) were granted to the
-- signed-in role with INSERT, UPDATE, DELETE and TRUNCATE (and `anon` TRUNCATE; read from production on 25-12-2026). The policies on the
-- links and on the two delivery tables ask the firm and the client assignment and no role tier; the events table asks the firm and that
-- the payment it names is one the caller can see; none asks the per-person permission a Partner sets, which only the API asks. So a
-- Reviewer assigned to a client could, with their own sign-in and a hand-made request, record that an invoice was mailed, mark a delivery
-- as bounced, or write a payment-link row carrying an address of their choosing. The browser writes none of the five.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════
-- REVOKES INSERT, UPDATE, DELETE and TRUNCATE on the five from `authenticated`, `anon` and PUBLIC, then checks the EFFECTIVE privilege
-- (table level, column level, through PUBLIC) and that `service_role` kept its writes: migration 595's closing check. Reading and the row
-- policies are untouched: a member still reads the deliveries and the links of the clients they are assigned, and a portal client still
-- reads their own.
--
-- THE PORTAL'S PAY LINK. Migration 441 widened the link's policies so that a portal client could insert and activate the link for their
-- own invoice under their own sign-in, because the API made those two writes with the caller's client. Part 1 of this tranche makes them
-- with the API's privileged client after the route has proved the invoice is the portal client's own, so the portal needs no write of its
-- own on the table. Migration 441's policies stay as the second lock; this takes the first.
--
-- DEPLOY ORDER. Part 1 (every write to the five made with the API's privileged client, each update naming the firm and the client) must
-- be LIVE before this is applied: with `USE_USER_JWT` on, a writer still on the caller's own client is refused the moment the grant goes.
-- `tests/test_the_payment_and_delivery_records_are_written_with_the_privileged_client.py` holds part 1.
--
-- The REVOKEs are written out, one statement a table, for the reason migration 902 records: the comparison of production's grants with the
-- migrations' finds a table in flight by reading the statement.
--
-- Idempotent. Reversible: 905_..._rollback.sql restores the verbs production held.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.customer_payment_events FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.customer_payment_links FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.customer_payments FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.customer_statement_deliveries FROM PUBLIC, authenticated, anon;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.invoice_deliveries FROM PUBLIC, authenticated, anon;

DO $$
DECLARE
    t text;
    r text;
    verb text;
BEGIN
    FOREACH t IN ARRAY ARRAY['customer_payment_events', 'customer_payment_links', 'customer_payments', 'customer_statement_deliveries', 'invoice_deliveries'] LOOP
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'] LOOP
                IF has_table_privilege(r, format('public.%I', t), verb) THEN
                    RAISE EXCEPTION 'migration 905: % still holds % on %', r, verb, t;
                END IF;
            END LOOP;
            IF has_any_column_privilege(r, format('public.%I', t), 'INSERT')
               OR has_any_column_privilege(r, format('public.%I', t), 'UPDATE') THEN
                RAISE EXCEPTION 'migration 905: % still holds a column-level write privilege on %', r, t;
            END IF;
        END LOOP;
        IF NOT has_table_privilege('service_role', format('public.%I', t), 'INSERT')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'UPDATE')
           OR NOT has_table_privilege('service_role', format('public.%I', t), 'DELETE') THEN
            RAISE EXCEPTION 'migration 905: service_role lost its write on %', t;
        END IF;
    END LOOP;
END $$;
