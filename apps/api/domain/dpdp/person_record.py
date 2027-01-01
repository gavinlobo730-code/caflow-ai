"""What this product can hold about one person, what is done with it and who it goes to (POST-A-954): the table behind an answer under the DPDP Act's section 11(1).

SECTION 11(1) asks for (a) a summary of the personal data processed and the processing activities, (b) the identities of all other Data Fiduciaries and Data Processors it has been
shared with, with a description of what was shared, and (c) any other information prescribed (the Rules prescribe none). It applies from 13 May 2027 with the rest of Chapter III.

ONE ROW A KIND OF RECORD THAT IS A PERSON. `held` is what the record says of them, in words; `related` is what else hangs from it, counted; `doing` is what it is kept and used for;
`shared` is who it can go to. Two tests keep the table true: every column of such a record is either shown or named in `not_shown` with why, and every table that points at one is
either counted or named in `nothing_more`.

NOTHING HERE IS A FINDING THAT A THING WAS SHARED. A line of `shared` with a `seen` is ticked only where a record shows it; one without is offered for the firm to say, because the
product does not know. The software's own providers are true of every record it holds.

AN IDENTIFIER IS SHOWN BY ITS LAST FOUR CHARACTERS. The answer usually leaves by e-mail, the section asks for a summary, and four are enough to see which one is held.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from core.brand import PRODUCT_NAME

PLAIN, MASKED, DAY, YES_NO, RUPEES = "plain", "masked", "day", "yes_no", "rupees"


@dataclass(frozen=True)
class Held:
    column: str
    label: str
    how: str = PLAIN


@dataclass(frozen=True)
class Related:
    table: str
    column: str
    says: str


@dataclass(frozen=True)
class Shared:
    key: str
    who: str
    what: str
    #: The evidence the service looks for (`person_answer_service._SEEN`), or None where the product holds none and only the firm knows.
    seen: Optional[str] = None


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    table: str
    #: The permission its own screens ask. A caller without it is told this kind was not looked at.
    may: tuple[str, str]
    names: tuple[str, ...]
    emails: tuple[str, ...]
    phones: tuple[str, ...]
    pans: tuple[str, ...]
    held: tuple[Held, ...]
    doing: str
    #: How the client stands to the person ("your employer"), where the record is in a client's books; empty where it is the firm's own.
    of_client: str = ""
    related: tuple[Related, ...] = ()
    shared: tuple[Shared, ...] = ()
    not_shown: tuple[str, ...] = ()
    nothing_more: tuple[str, ...] = ()
    #: A client of the firm is a person only where it is an individual; the service leaves the others out.
    only_individuals: bool = False


_BOOKKEEPING = ("id", "firm_id", "client_id", "created_at", "updated_at", "created_by", "is_active")
_ADDRESS = (Held("address", "Address"), Held("city", "City"), Held("state", "State"), Held("pincode", "PIN code"))

EVERY_RECORD: tuple[Shared, ...] = (
    Shared("software", f"{PRODUCT_NAME}, the software this firm keeps its records in", "All of the details above", "always"),
    Shared("database", f"Supabase, which keeps {PRODUCT_NAME}'s database, stored files and sign-ins (in Mumbai)", "All of the details above", "always"),
    Shared("server", f"Render, whose server runs {PRODUCT_NAME} (in Singapore)", "The details above as they pass through the server. No record is kept there", "always"),
)
_MAIL = Shared("mail", f"Resend, which sends {PRODUCT_NAME}'s e-mail", "Your e-mail address and what was e-mailed to you", "mailed")
_AI = Shared("ai", f"Groq and Google, whose AI reads documents for {PRODUCT_NAME} (outside India)", "What was in a document of yours that the AI read")


def _the_client(what: str) -> Shared:
    return Shared("client", "{client}", what, "always")


KINDS: tuple[Kind, ...] = (
    Kind("employee", "Employee on a client's payroll", "payroll_employees", ("payroll", "read"), ("name",), ("email",), (), ("pan",),
         held=(Held("name", "Name"), Held("employee_code", "Employee code"), Held("designation", "Designation"), Held("department", "Department"), Held("gender", "Gender"),
               Held("date_of_birth", "Date of birth", DAY), Held("joining_date", "Date of joining", DAY), Held("status", "Status"), Held("email", "E-mail"),
               Held("city", "City"), Held("state", "State"), Held("pan", "PAN", MASKED), Held("aadhaar_last4", "Aadhaar, last four digits", MASKED), Held("uan", "Provident fund number (UAN)", MASKED),
               Held("esi_number", "ESI number", MASKED), Held("bank_name", "Bank"), Held("bank_account_no", "Bank account", MASKED), Held("bank_ifsc", "Bank branch code (IFSC)"),
               Held("basic_paise", "Basic salary a month", RUPEES), Held("person_with_disability", "Recorded as a person with a disability", YES_NO),
               Held("fixed_term_end_date", "End of the fixed term", DAY)),
         doing="Working out and paying your salary; deducting income tax, provident fund, ESI, professional tax and other deductions where they apply; and preparing your employer's returns of them.", of_client="your employer",
         related=(Related("payroll_slips", "employee_id", "salary slips"), Related("payroll_it_declarations", "employee_id", "yearly tax declarations"),
                  Related("employee_tax_certificates", "employee_id", "tax certificates (Form 16)"), Related("attendance", "employee_id", "attendance entries"),
                  Related("leave_balances", "employee_id", "leave balances"), Related("payroll_leave_requests", "employee_id", "leave asked for and taken"),
                  Related("payroll_leave_openings", "employee_id", "leave brought into a year"), Related("payroll_loans", "employee_id", "loans and advances"),
                  Related("payroll_claims", "employee_id", "expense claims, with their bills"), Related("payroll_flexible_plans", "employee_id", "flexible benefits"),
                  Related("payroll_perquisites", "employee_id", "perquisites"), Related("payroll_other_employer_salary", "employee_id", "statements of another employer's salary"),
                  Related("payroll_salary_revisions", "employee_id", "salary revisions"), Related("payroll_settlements", "employee_id", "final settlements"),
                  Related("payroll_one_time_earnings", "employee_id", "one-time payments")),
         shared=(_the_client("Your salary, deductions and the details above"),
                 Shared("epfo", "Employees' Provident Fund Organisation", "Your name, provident fund number, wages and contributions, on the monthly return", "pf_return"),
                 Shared("esic", "Employees' State Insurance Corporation", "Your name, ESI number, wages and contributions, on the monthly return"),
                 Shared("tax", "Income Tax Department", "Your PAN, salary and the tax deducted, on the quarterly statement", "salary_statement"),
                 Shared("pt", "The State's professional tax department", "Your salary band and the tax deducted"),
                 Shared("bank", "Your employer's bank", "Your name, bank account and net salary, on the payment file"), _MAIL, _AI),
         not_shown=(*_BOOKKEEPING, "cost_centre_id", "hra_percent", "da_percent", "other_allowances_paise", "lta_paise", "medical_paise", "special_allowance_paise", "pf_applicable", "esi_applicable",
                    "pt_applicable", "pt_state", "auth_user_id", "portal_enabled", "portal_invite_token_hash", "portal_invite_expires_at", "portal_invited_at", "portal_invited_by",
                    "portal_activated_at", "eps_eligible", "gratuity_act_covered", "pf_on_actual_wages", "pf_on_actual_wages_from", "pf_on_actual_wages_reference",
                    "fixed_term_employment", "staff_user_id", "eps_deferred_to_60", "esi_disability_relief_from", "payslip_email_enabled", "payslip_email_chosen_at", "reports_to_employee_id", "attachments",
                    "attachments_changed_at", "pt_local_body", "pt_half_yearly_income_paise", "pt_half_yearly_income_fy", "lwf_left_out_as"),
         nothing_more=("bonus_disqualifications", "payroll_loan_recoveries", "payroll_opening_positions", "payroll_voluntary_pf",
                       "payroll_employee_pay_heads", "payroll_employer_nps", "payroll_pf_terms")),
    Kind("client", "Client of the firm who is an individual", "clients", ("client", "read"), ("client_name", "legal_name", "trade_name"), ("email",), ("mobile", "phone"), ("pan",),
         held=(Held("client_name", "Name"), Held("legal_name", "Legal name"), Held("trade_name", "Trade name"), Held("entity_type", "Kind of client"), Held("pan", "PAN", MASKED),
               Held("gstin", "GSTIN", MASKED), Held("mobile", "Mobile"), Held("phone", "Phone"), Held("email", "E-mail"), Held("address_line1", "Address"),
               Held("address_line2", "Address, second line"), Held("city", "City"), Held("state", "State"), Held("pincode", "PIN code"), Held("gst_registration_date", "Registered under GST from", DAY)),
         doing="Keeping your books, preparing your tax, GST and other returns, advising you, and billing you for the firm's work.",
         related=(Related("client_sales_invoices", "client_id", "sales invoices in your books"), Related("purchase_bills", "client_id", "purchase bills in your books"),
                  Related("journal_entries", "client_id", "ledger entries"), Related("bank_transactions", "client_id", "bank statement lines"),
                  Related("itr_filings", "client_id", "income-tax returns"), Related("client_documents", "client_id", "stored documents"), Related("engagements", "client_id", "engagement letters")),
         shared=(Shared("tax", "Income Tax Department", "Your return of income and what it states", "return_of_income"),
                 Shared("gst", "The GST department, through its portal", "Your GSTIN, sales, purchases and tax, on your returns", "gst_return"), _MAIL, _AI),
         not_shown=(*_BOOKKEEPING, "state_code", "financial_year_start", "financial_year_end", "gst_filing_frequency", "assigned_to", "status", "notes", "deleted_at", "assigned_manager",
                    "assigned_executive", "onboarding_status", "portal_enabled", "portal_user_id", "portal_invited_at", "credit_limit_paise", "payment_terms_days", "is_test", "is_internal",
                    "is_archived", "archived_at", "archived_by", "is_deleted", "deleted_by", "functional_currency", "multi_currency_enabled", "gst_advance_tax_applicable",
                    "inventory_costing_method", "landed_cost_basis", "section_32_1_iia_business", "gst_registration_type", "composition_category", "report_basis", "accounting_framework",
                    "ind_as_from_fy", "clause_40_concern", "gst_registration_end_date"),
         only_individuals=True),
    Kind("customer", "Customer in a client's books", "customers", ("accounting", "read"), ("name",), ("email",), ("phone",), ("pan",),
         held=(Held("name", "Name"), Held("pan", "PAN", MASKED), Held("gstin", "GSTIN", MASKED), Held("tan", "TAN", MASKED), Held("email", "E-mail"), Held("phone", "Phone"), *_ADDRESS),
         doing="Recording what was sold to you and what you paid, asking for what is due, and preparing the seller's GST and tax returns.",
         of_client="which sold to you",
         related=(Related("client_sales_invoices", "customer_id", "invoices"), Related("receipts", "customer_id", "payments received"), Related("credit_notes", "customer_id", "credit notes"),
                  Related("sales_debit_notes", "customer_id", "debit notes"), Related("sales_orders", "customer_id", "orders"), Related("sales_quotations", "customer_id", "quotations"),
                  Related("delivery_challans", "customer_id", "delivery challans"), Related("post_dated_cheques", "customer_id", "post-dated cheques"),
                  Related("customer_statement_deliveries", "customer_id", "account statements e-mailed"), Related("gst_tds_credits", "customer_id", "records of GST you deducted"), Related("party_refunds", "customer_id", "refunds paid to you")),
         shared=(_the_client("Your account with it and the details above"),
                 Shared("tax", "Income Tax Department", "Your PAN, what you were charged and the income tax collected from you, on the quarterly statement", "collection_statement"),
                 Shared("gst", "The GST department, through its portal", "Your GSTIN and each invoice to it, on the seller's return", "gst_return_naming_them"), _MAIL, _AI),
         not_shown=(*_BOOKKEEPING, "state_code", "opening_balance_paise", "opening_balance_date", "credit_days", "credit_limit_paise", "price_list_id", "late_interest_rate_bps",
                    "late_interest_grace_days", "late_interest_from", "customer_group_id", "attachments", "tcs_statement_status", "tcs_opts_out_of_new_regime"),
         nothing_more=("advance_vouchers", "carried_over_voucher_parties", "client_firm_customer_links", "journal_lines", "late_interest_charges", "recurring_invoice_templates")),
    Kind("supplier", "Supplier in a client's books", "vendors", ("accounting", "read"), ("name",), ("email",), ("phone",), ("pan",),
         held=(Held("name", "Name"), Held("pan", "PAN", MASKED), Held("gstin", "GSTIN", MASKED), Held("email", "E-mail"), Held("phone", "Phone"), *_ADDRESS,
               Held("residential_status", "Residence for tax"), Held("country_of_residence", "Country"), Held("tax_identification_number", "Tax number abroad", MASKED),
               Held("msme_status", "Size as a small enterprise"), Held("msme_registration_no", "Udyam registration", MASKED)),
         doing="Recording what was bought from you and what was paid, deducting tax where the law asks for it, and preparing the buyer's returns.",
         of_client="which bought from you",
         related=(Related("purchase_bills", "vendor_id", "bills"), Related("purchase_payments", "vendor_id", "payments made"), Related("tds_deductions", "vendor_id", "tax deductions"),
                  Related("no_deduction_declarations", "vendor_id", "declarations for no deduction of tax"), Related("tds_lower_deduction_certificates", "vendor_id", "lower-deduction certificates"),
                  Related("purchase_orders", "vendor_id", "purchase orders"), Related("goods_receipt_notes", "vendor_id", "goods receipt notes"), Related("delivery_challans", "vendor_id", "delivery challans"),
                  Related("post_dated_cheques", "vendor_id", "post-dated cheques"), Related("gst_tds_deductions", "vendor_id", "deductions of GST"),
                  Related("party_refunds", "vendor_id", "refunds you paid")),
         shared=(_the_client("Your account with it and the details above"),
                 Shared("tax", "Income Tax Department", "Your PAN, what you were paid and the tax deducted, on the quarterly statement", "deduction_statement"),
                 Shared("gst", "The GST department, through its portal", "Your GSTIN, your documents and the GST deducted, on the buyer's monthly return", "gst_deduction_return"),
                 Shared("bank", "The buyer's bank", "Your name, bank account and the sum paid"), _MAIL, _AI),
         not_shown=(*_BOOKKEEPING, "state_code", "tds_applicable", "tds_section", "tds_rate_bps", "opening_balance_paise", "opening_balance_date", "credit_days",
                    "section_195_nature_of_income", "trc_on_file", "form_10f_on_file", "no_pe_declaration_on_file", "treaty_rate_bps", "no_pe_declaration_on", "no_pe_declaration_by",
                    "no_pe_declaration_ref", "non_resident_payee_class", "msmed_agreement_days", "credit_limit_paise", "gst_registration_status", "gst_registration_ended_on", "interest_threshold_class",
                    "pan_inoperative_from", "interest_payee_institution", "tds_payment_kind", "treaty_rate_condition", "attachments", "tds_statement_status", "tds_opts_out_of_new_regime",
                    "tds_grossed_up"),
         nothing_more=("fixed_assets", "bills_of_entry", "carried_over_voucher_parties", "cwip_additions", "journal_lines", "rcm_documents", "recurring_purchase_bill_templates", "vendor_tds_carried_in")),
    Kind("register", "Person in the firm's register of people and companies", "entities", ("client", "read"), ("full_name",), ("email",), ("phone",), ("pan",),
         held=(Held("full_name", "Name"), Held("entity_type", "Kind"), Held("pan", "PAN", MASKED), Held("gstin", "GSTIN", MASKED), Held("date_of_birth", "Date of birth", DAY),
               Held("email", "E-mail"), Held("phone", "Phone"), Held("address", "Address"), Held("notes", "Notes")),
         doing="Knowing who owns, manages or is related to the firm's clients, which related-party disclosures and company filings ask for.",
         related=(Related("entity_client_links", "entity_id", "links to clients"), Related("entity_roles", "entity_id", "roles held"),
                  Related("related_party_loans", "entity_id", "loans with a client")),
         shared=(_AI,), not_shown=_BOOKKEEPING, nothing_more=("cross_client_matches", "entity_relationships")),
    Kind("director", "Director or officer of a client", "mca_directors", ("mca", "read"), ("director_name",), ("email",), ("mobile",), ("pan",),
         held=(Held("director_name", "Name"), Held("din", "Director identification number", MASKED), Held("pan", "PAN", MASKED), Held("designation", "Designation"),
               Held("date_of_appointment", "Appointed on", DAY), Held("date_of_cessation", "Ceased on", DAY), Held("email", "E-mail"), Held("mobile", "Mobile"), Held("address", "Address"),
               Held("kyc_status", "KYC status"), Held("kyc_srn", "KYC reference"), Held("notes", "Notes")),
         doing="Preparing the company's filings and your yearly KYC with the Ministry of Corporate Affairs.", of_client="where you hold office",
         shared=(_the_client("The details above"), Shared("mca", "Ministry of Corporate Affairs", "Your name, identification number and office, on the company's forms", "mca_filing"), _MAIL),
         not_shown=(*_BOOKKEEPING, "kyc_due_date", "kyc_filed_date", "company_id")),
    Kind("llp_partner", "Partner of a client that is an LLP, or who signs for one", "llp_partners", ("mca", "read"), ("name", "nominee_name", "previous_name"), (), (),
         ("identifier", "nominee_identifier"),
         held=(Held("name", "Name"), Held("previous_name", "Name before"), Held("designated", "Designated partner", YES_NO), Held("identifier_kind", "Kind of identification number"),
               Held("identifier", "Identification number", MASKED), Held("address", "Address"), Held("country", "Country"), Held("nominee_name", "Who signs for a company or LLP that is a partner"),
               Held("nominee_identifier", "That person's number", MASKED), Held("nominee_designation", "That person's designation"), Held("appointed_on", "Became a partner on", DAY),
               Held("ceased_on", "Left on", DAY), Held("designation_changed_on", "Designation changed on", DAY), Held("previous_designation", "Designation before"),
               Held("obligation_paise", "Contribution agreed", RUPEES), Held("received_paise", "Contribution received", RUPEES), Held("resident_in_india", "Resident in India", YES_NO),
               Held("llps_count", "Other LLPs where a partner"), Held("companies_count", "Companies where a director"), Held("notes", "Notes")),
         doing="Preparing the LLP's yearly return and its Statement of Account and Solvency for the Registrar.", of_client="where you are a partner",
         shared=(_the_client("The details above"), Shared("mca", "Ministry of Corporate Affairs", "The details above, on the LLP's yearly return", "mca_filing")),
         not_shown=(*_BOOKKEEPING, "kind", "body_type", "updated_by", "removed_at", "removed_by")),
    Kind("signatory", "Person who signs a client's TDS statements", "client_tds_signatories", ("tds", "read"), ("name",), ("email",), ("mobile",), ("pan",),
         held=(Held("name", "Name"), Held("designation", "Designation"), Held("pan", "PAN", MASKED), Held("email", "E-mail"), Held("mobile", "Mobile"), *_ADDRESS),
         doing="Naming the person responsible for deducting tax on the client's quarterly statements.", of_client="for which you sign",
         shared=(_the_client("The details above"), Shared("tax", "Income Tax Department", "The details above, on the quarterly statement", "any_statement")),
         not_shown=(*_BOOKKEEPING, "deductor_category", "updated_by")),
    Kind("payee_of_a_statement", "Seller, landlord or contractor on a statement of tax deducted", "tds_challan_statement_payees", ("tds", "read"), ("name",), ("email",), ("phone",),
         ("pan",),
         held=(Held("name", "Name"), Held("pan", "PAN", MASKED), Held("email", "E-mail"), Held("phone", "Phone"), Held("address", "Address"),
               Held("certificate_no", "Lower-rate certificate")),
         doing="Working out the tax the client deducts from what it pays you, and the statement it files with that tax.", of_client="which paid you",
         shared=(_the_client("The details above"), Shared("tax", "Income Tax Department", "The details above and the tax deducted, on the statement the client files")),
         not_shown=(*_BOOKKEEPING, "statement_id", "position", "pan_state", "share_bps", "certificate_rate_bps", "particulars")),
    Kind("enquiry", "Person who enquired about the firm's services", "leads", ("client", "read"), ("contact_name", "company_name"), ("email",), ("phone",), (),
         held=(Held("contact_name", "Name"), Held("company_name", "Business"), Held("email", "E-mail"), Held("phone", "Phone"), Held("source", "How you came to the firm"), Held("notes", "Notes")),
         doing="Answering your enquiry and offering you the firm's services.",
         related=(Related("proposals", "lead_id", "proposals"), Related("engagements", "lead_id", "engagement letters")),
         shared=(_MAIL,), nothing_more=("onboarding_workflows",), not_shown=(*_BOOKKEEPING, "stage", "estimated_value_paise", "assigned_to", "expected_close_date", "is_converted", "converted_client_id", "converted_at")),
    Kind("portal_contact", "Client's contact on the client portal", "client_portal_users", ("portal", "read"), ("name",), ("email",), (), (),
         held=(Held("name", "Name"), Held("email", "E-mail"), Held("status", "Access"), Held("invited_at", "Invited on", DAY), Held("activated_at", "First signed in on", DAY)),
         doing="Letting you sign in to the client portal and see what the firm shares there.", of_client="for which you use the portal",
         shared=(_the_client("That you have access"), _MAIL),
         not_shown=(*_BOOKKEEPING, "auth_user_id", "invited_by", "deactivated_at", "invite_token", "invite_expires_at")),
    Kind("member", "Member of the firm's staff", "users", ("firm", "admin"), ("full_name",), ("email",), (), (),
         held=(Held("full_name", "Name"), Held("email", "E-mail"), Held("role", "Role"), Held("job_title", "Job title"), Held("status", "Status"), Held("last_seen_at", "Last seen", DAY),
               Held("cost_rate_paise", "Cost an hour", RUPEES), Held("default_billable_rate_paise", "Billing rate an hour", RUPEES)),
         doing="Letting you sign in and work, knowing who did what in the clients' records, and planning and billing the firm's work.",
         related=(Related("time_entries", "user_id", "time entries"), Related("login_sessions", "user_id", "devices signed in")),
         shared=(_MAIL,),
         not_shown=(*_BOOKKEEPING, "avatar_initials", "deleted_at", "auth_user_id", "sessions_revoked_at", "invite_token", "invite_expires_at", "first_run_dismissed_at",
                    "other_sessions_revoked_at", "other_sessions_kept_session_id", "former_auth_user_id")),
    Kind("signature", "Holder of a digital signature the firm keeps track of", "dsc_records", ("dsc", "read"), ("holder_name",), (), (), ("pan",),
         held=(Held("holder_name", "Name"), Held("pan", "PAN", MASKED), Held("dsc_type", "Kind of signature"), Held("purpose", "Used for"), Held("issued_date", "Issued on", DAY),
               Held("expiry_date", "Expires on", DAY), Held("issued_by", "Issued by"), Held("token_no", "Token", MASKED), Held("notes", "Notes")),
         doing="Knowing where your digital signature is and when it expires.", not_shown=(*_BOOKKEEPING, "deleted_at", "deleted_by")),
)
BY_KEY: dict[str, Kind] = {k.key: k for k in KINDS}

#: Where a person can also be named, that the search does not read. Said on the screen and never left for the firm to discover.
NOT_SEARCHED = ("Not searched: names inside bank statement lines, stored documents, notes, tasks, messages and answers to a question list, a landlord or lender named on an employee's declaration, a payee typed on "
                "a tax deduction with no supplier, and the record of who changed what. Look there yourself where the person may be named.")
#: Tables with a person's PAN, e-mail or telephone that are not a kind above: covered by the sentence above, or the product's own running records.
ELSEWHERE: dict[str, str] = {
    "ais_uploads": "a client's own statement, under the client", "approval_requests": "the member who asked or decided", "audit_log": "who changed what",
    "client_portal_sessions": "a portal contact's sign-ins", "client_questionnaire_answers": "a client's answers to a question list, and the portal contact who sent them", "clients_external": "a view of clients without the practice", "customer_statement_deliveries": "counted under the customer",
    "due_date_extensions": "the platform's own staff", "engagements": "counted under the client or the enquiry", "firms": "the practice itself",
    "form_26as_records": "a deductor on a client's own statement, under the client",
    "gst_rate_list": "the platform's own staff, who checked or added a rate",
    "gstr4_annual_urp_supplies": "a supplier typed on a composition dealer's yearly return", "invoice_deliveries": "the member who sent it", "login_events": "a member's sign-ins",
    "mca_companies": "a company's own address", "mca_filings": "an auditor's number on a filing", "no_deduction_declarations": "counted under the supplier",
    "payroll_it_declarations": "a landlord or a lender on a declaration", "pending_invites": "a member not yet joined", "personal_data_access_log": "who opened a record",
    "platform_admins": "the platform's own staff", "platform_audit": "the platform's own staff", "platform_purge_requests": "the platform's own staff",
    "practice_email_log": "mail sent to a member or a client", "signup_links": "the platform's own record", "tds_certificates": "a payee, under the supplier",
    "tds_deductions": "counted under the supplier", "team_members": "the retired list of members",
}


def masked(value: str) -> str:
    text = "".join(str(value).split())
    return text if len(text) <= 4 else f"ending {text[-4:]}"
