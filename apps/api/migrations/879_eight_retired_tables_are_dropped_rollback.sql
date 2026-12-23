-- Rollback of migration 879: the eight tables come back EMPTY, in the shape a database built from the migrations had them, with row security on and
-- no policy and no grant, so no signed-in session reaches them. Nothing is restored into them: each was empty when it was dropped.

BEGIN;

CREATE TABLE IF NOT EXISTS public.documents (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    client_id uuid NOT NULL,
    document_type text NOT NULL,
    file_name text NOT NULL,
    file_path text NOT NULL,
    file_size_bytes integer,
    mime_type text,
    financial_year text,
    upload_date timestamp with time zone DEFAULT now() NOT NULL,
    extracted_json jsonb,
    confidence_score numeric(5,4),
    review_status text DEFAULT 'pending_review'::text NOT NULL,
    reviewed_by uuid,
    reviewed_at timestamp with time zone,
    uploaded_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    firm_id uuid,
    storage_path text,
    storage_bucket text DEFAULT 'Documents'::text,
    deleted_by uuid,
    CONSTRAINT documents_confidence_score_check CHECK (((confidence_score >= (0)::numeric) AND (confidence_score <= (1)::numeric))),
    CONSTRAINT documents_document_type_check CHECK ((document_type = ANY (ARRAY['FORM16'::text, 'GST_INVOICE'::text, 'BANK_STATEMENT'::text, 'AIS'::text, 'FORM26AS'::text, 'TDS_CERTIFICATE'::text, 'RENTAL_AGREEMENT'::text, 'CAPITAL_GAINS_STATEMENT'::text, 'OTHER'::text]))),
    CONSTRAINT documents_review_status_check CHECK ((review_status = ANY (ARRAY['pending_review'::text, 'approved'::text, 'rejected'::text]))),
    CONSTRAINT documents_pkey PRIMARY KEY (id),
    CONSTRAINT documents_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id),
    CONSTRAINT documents_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id),
    CONSTRAINT documents_reviewed_by_fkey FOREIGN KEY (reviewed_by) REFERENCES public.users(id),
    CONSTRAINT documents_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES public.users(id)
);

CREATE TABLE IF NOT EXISTS public.document_extractions (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    document_id uuid NOT NULL,
    firm_id uuid,
    extraction_status text DEFAULT 'pending'::text NOT NULL,
    provider text DEFAULT 'mock'::text,
    confidence_score numeric(4,3),
    extracted_data jsonb,
    validation_results jsonb,
    error_message text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT document_extractions_extraction_status_check CHECK ((extraction_status = ANY (ARRAY['pending'::text, 'processing'::text, 'completed'::text, 'failed'::text]))),
    CONSTRAINT document_extractions_provider_check CHECK ((provider = ANY (ARRAY['mock'::text, 'aws_textract'::text, 'google_docai'::text, 'azure_formrec'::text, 'claude_vision'::text]))),
    CONSTRAINT document_extractions_pkey PRIMARY KEY (id),
    CONSTRAINT document_extractions_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id),
    CONSTRAINT document_extractions_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id)
);

CREATE TABLE IF NOT EXISTS public.document_risks (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    document_id uuid NOT NULL,
    client_id uuid NOT NULL,
    firm_id uuid,
    severity text NOT NULL,
    category text NOT NULL,
    title text NOT NULL,
    description text NOT NULL,
    resolution_status text DEFAULT 'open'::text NOT NULL,
    resolved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT document_risks_category_check CHECK ((category = ANY (ARRAY['AIS_MISMATCH'::text, 'TDS_MISMATCH'::text, 'MISSING_INVOICE'::text, 'GST_MISMATCH'::text, 'BANK_RECONCILIATION'::text, 'HIGH_LIABILITY'::text, 'MISSING_FORM16'::text, 'MCA_OVERDUE'::text, 'DUPLICATE_ENTRY'::text, 'CLASSIFICATION_ERROR'::text, 'OTHER'::text]))),
    CONSTRAINT document_risks_resolution_status_check CHECK ((resolution_status = ANY (ARRAY['open'::text, 'acknowledged'::text, 'resolved'::text, 'false_positive'::text]))),
    CONSTRAINT document_risks_severity_check CHECK ((severity = ANY (ARRAY['critical'::text, 'high'::text, 'medium'::text, 'low'::text, 'info'::text]))),
    CONSTRAINT document_risks_pkey PRIMARY KEY (id),
    CONSTRAINT document_risks_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id),
    CONSTRAINT document_risks_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id),
    CONSTRAINT document_risks_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id)
);

CREATE TABLE IF NOT EXISTS public.sales_invoices (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid NOT NULL,
    invoice_no text NOT NULL,
    invoice_date date DEFAULT CURRENT_DATE NOT NULL,
    invoice_type text DEFAULT 'Tax Invoice'::text NOT NULL,
    place_of_supply text,
    is_igst boolean DEFAULT false NOT NULL,
    subtotal_paise bigint DEFAULT 0 NOT NULL,
    cgst_paise bigint DEFAULT 0 NOT NULL,
    sgst_paise bigint DEFAULT 0 NOT NULL,
    igst_paise bigint DEFAULT 0 NOT NULL,
    total_paise bigint DEFAULT 0 NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT sales_invoices_invoice_type_check CHECK ((invoice_type = ANY (ARRAY['Tax Invoice'::text, 'Bill of Supply'::text, 'Credit Note'::text, 'Debit Note'::text]))),
    CONSTRAINT sales_invoices_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'sent'::text, 'paid'::text, 'cancelled'::text]))),
    CONSTRAINT sales_invoices_pkey PRIMARY KEY (id),
    CONSTRAINT sales_invoices_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id) ON DELETE CASCADE,
    CONSTRAINT sales_invoices_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS public.client_health_scores (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    client_id uuid NOT NULL,
    firm_id uuid NOT NULL,
    financial_year text NOT NULL,
    overall_score smallint NOT NULL,
    compliance_score smallint DEFAULT 0 NOT NULL,
    accounting_score smallint DEFAULT 0 NOT NULL,
    responsiveness_score smallint DEFAULT 0 NOT NULL,
    document_score smallint DEFAULT 0 NOT NULL,
    financial_score smallint DEFAULT 0 NOT NULL,
    signals jsonb DEFAULT '[]'::jsonb NOT NULL,
    trend text,
    delta smallint,
    computed_at timestamp with time zone DEFAULT now() NOT NULL,
    snapshot_period text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT client_health_scores_accounting_score_check CHECK (((accounting_score >= 0) AND (accounting_score <= 100))),
    CONSTRAINT client_health_scores_compliance_score_check CHECK (((compliance_score >= 0) AND (compliance_score <= 100))),
    CONSTRAINT client_health_scores_document_score_check CHECK (((document_score >= 0) AND (document_score <= 100))),
    CONSTRAINT client_health_scores_financial_score_check CHECK (((financial_score >= 0) AND (financial_score <= 100))),
    CONSTRAINT client_health_scores_overall_score_check CHECK (((overall_score >= 0) AND (overall_score <= 100))),
    CONSTRAINT client_health_scores_responsiveness_score_check CHECK (((responsiveness_score >= 0) AND (responsiveness_score <= 100))),
    CONSTRAINT client_health_scores_trend_check CHECK ((trend = ANY (ARRAY['improving'::text, 'stable'::text, 'declining'::text]))),
    CONSTRAINT client_health_scores_pkey PRIMARY KEY (id),
    CONSTRAINT client_health_scores_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id) ON DELETE CASCADE,
    CONSTRAINT client_health_scores_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS public.ledger_balances (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid NOT NULL,
    account_id uuid NOT NULL,
    as_of_date date NOT NULL,
    balance_paise bigint DEFAULT 0 NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ledger_balances_client_id_account_id_as_of_date_key UNIQUE (client_id, account_id, as_of_date),
    CONSTRAINT ledger_balances_pkey PRIMARY KEY (id),
    CONSTRAINT ledger_balances_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.chart_of_accounts(id),
    CONSTRAINT ledger_balances_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id),
    CONSTRAINT ledger_balances_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id)
);

CREATE TABLE IF NOT EXISTS public.demo_filings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid,
    compliance_entry_id uuid,
    compliance_type text NOT NULL,
    period_start date,
    period_end date,
    demo_reference text NOT NULL,
    demo_status text DEFAULT 'demo_filed'::text NOT NULL,
    simulated_by uuid,
    simulated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT demo_filings_demo_status_check CHECK ((demo_status = 'demo_filed'::text)),
    CONSTRAINT demo_filings_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.reminders (
    id uuid DEFAULT public.uuid_generate_v4() NOT NULL,
    task_id uuid,
    client_id uuid,
    reminder_type text NOT NULL,
    scheduled_for timestamp with time zone NOT NULL,
    sent_at timestamp with time zone,
    status text DEFAULT 'pending'::text NOT NULL,
    message text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    firm_id uuid,
    CONSTRAINT reminders_reminder_type_check CHECK ((reminder_type = ANY (ARRAY['email'::text, 'whatsapp'::text, 'system'::text]))),
    CONSTRAINT reminders_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'sent'::text, 'failed'::text]))),
    CONSTRAINT reminders_pkey PRIMARY KEY (id),
    CONSTRAINT reminders_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id),
    CONSTRAINT reminders_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id),
    CONSTRAINT reminders_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.tasks(id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_health_scores_unique_period ON public.client_health_scores USING btree (client_id, financial_year, snapshot_period);
CREATE UNIQUE INDEX IF NOT EXISTS uq_demo_filings_entry ON public.demo_filings USING btree (compliance_entry_id) WHERE (compliance_entry_id IS NOT NULL);

ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_extractions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_risks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sales_invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.client_health_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ledger_balances ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.demo_filings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reminders ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.documents, public.document_extractions, public.document_risks, public.sales_invoices, public.client_health_scores, public.ledger_balances, public.demo_filings, public.reminders FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.documents, public.document_extractions, public.document_risks, public.sales_invoices, public.client_health_scores, public.ledger_balances, public.demo_filings, public.reminders TO service_role;

COMMIT;
