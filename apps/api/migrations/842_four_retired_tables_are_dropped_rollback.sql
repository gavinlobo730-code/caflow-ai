-- Rollback of migration 842: the four tables come back EMPTY, in production's shape as read on 17-12-2026, with row security on and no
-- policy and no grant, so no signed-in session reaches them (as migration 558 had left two of them). Nothing is restored into them:
-- suppliers, msme_payments and msme_vendors were empty, and tds_section_limits' fifteen stale rows are in migration 037 should anyone
-- ever want them back, which nobody should (migration 371 says why).

BEGIN;

CREATE TABLE IF NOT EXISTS public.suppliers (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id             UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id           UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    supplier_name       TEXT NOT NULL,
    gstin               TEXT,
    pan                 TEXT,
    tds_section         TEXT,
    tds_rate_percent    NUMERIC(5,2),
    credit_limit_paise  BIGINT DEFAULT 0,
    payment_terms_days  INTEGER DEFAULT 30,
    is_active           BOOLEAN DEFAULT true,
    created_at          TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.tds_section_limits (
    section          TEXT PRIMARY KEY,
    description      TEXT NOT NULL,
    threshold_paise  BIGINT NOT NULL DEFAULT 0,
    rate_individual  NUMERIC(5,2) NOT NULL,
    rate_company     NUMERIC(5,2) NOT NULL,
    return_type      TEXT NOT NULL CHECK (return_type = ANY (ARRAY['24Q', '26Q', '27Q', '27EQ'])),
    is_active        BOOLEAN NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS public.msme_payments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id       UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    supplier_name   TEXT NOT NULL,
    invoice_number  TEXT,
    invoice_date    DATE NOT NULL,
    amount_paise    BIGINT NOT NULL,
    agreement_type  TEXT NOT NULL DEFAULT 'oral' CHECK (agreement_type = ANY (ARRAY['written', 'oral'])),
    payment_date    DATE,
    created_at      TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.msme_vendors (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id            UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id          UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    vendor_name        TEXT NOT NULL,
    vendor_pan         TEXT,
    msme_reg_no        TEXT,
    msme_category      TEXT NOT NULL DEFAULT 'Micro' CHECK (msme_category = ANY (ARRAY['Micro', 'Small', 'Medium'])),
    outstanding_paise  BIGINT NOT NULL DEFAULT 0,
    invoice_date       DATE,
    due_date           DATE,
    payment_date       DATE,
    status             TEXT NOT NULL DEFAULT 'outstanding' CHECK (status = ANY (ARRAY['outstanding', 'paid', 'overdue'])),
    financial_year     TEXT NOT NULL DEFAULT '2025-26',
    notes              TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.suppliers          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tds_section_limits ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.msme_payments      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.msme_vendors       ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.suppliers, public.tds_section_limits, public.msme_payments, public.msme_vendors FROM anon, authenticated;

COMMIT;
