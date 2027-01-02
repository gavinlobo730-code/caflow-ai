// WRITTEN BY apps/api/scripts/write_api_contract.py FROM THE API'S OWN MODELS. Never edited by hand: change the model and run
//     cd apps/api && APP_ENV=development python3 -m scripts.write_api_contract
// Types only, so nothing of it reaches the browser. Read it through `Body`, `Answer` and `Data` in ./contract.
export type AcceptBody = {
  name: string;
  consent?: boolean;
  option_id?: string | null;
};
export type AcceptEmployeeInviteBody = {
  token: string;
};
export type AcceptIn = {
  name: string;
  consent?: boolean;
};
export type AcceptInviteBody = {
  token: string;
};
export type AcceptPortalInviteBody = {
  token: string;
};
export type AcceptedIn = {
  client_id: string;
  accepted_on?: string | null;
};
export type AccessBody = {
  user_id: string;
  client_id: string;
  access: "full" | "read_only";
};
export type AccessRequestBody = {
  resource: string;
  action: string;
  asked_from?: string | null;
  note?: string | null;
};
export type AccountBudgetIn = {
  client_id: string;
  fy: string;
  account_id: string;
  budget_paise?: number | null;
};
export type AccountImportIn = {
  accounts: AccountImportRow[];
};
export type AccountImportRow = {
  account_code: string;
  account_name: string;
  account_type: AccountType;
  account_subtype?: string | null;
  parent_group?: string | null;
  sub_group?: string | null;
  tax_category?: string | null;
  schedule_iii_mapping?: string | null;
};
export type AccountIn = {
  name: string;
  code?: string | null;
  account_type: AccountType;
  parent_id?: string | null;
  description?: string | null;
  is_active?: boolean;
  parent_group?: string | null;
  sub_group?: string | null;
  account_subtype?: string | null;
  schedule_iii_mapping?: string | null;
};
export type AccountType = "Asset" | "Liability" | "Equity" | "Revenue" | "Expense";
export type AccountUpdateIn = {
  name?: string | null;
  code?: string | null;
  description?: string | null;
  is_active?: boolean | null;
  parent_id?: string | null;
  parent_group?: string | null;
  sub_group?: string | null;
  account_subtype?: string | null;
  schedule_iii_mapping?: string | null;
  ind_as_line?: string | null;
};
export type AccountingFrameworkIn = {
  client_id: string;
  framework?: "as" | "ind_as" | null;
  ind_as_from_fy?: string | null;
};
export type AccountsInGroupIn = {
  client_id: string;
  account_ids: string[];
  group_id?: string | null;
};
export type AcknowledgementRequest = {
  acknowledgement_number: string;
  filing_date: string;
};
export type AddDependencyBody = {
  depends_on_task_id: string;
};
export type AddTagBody = {
  tag: string;
};
export type AdjustmentCommentIn = {
  comment?: string | null;
};
export type AdjustmentCreateIn = {
  adjustment_type: string;
  description: string;
  amount_paise: number;
  debit_account_id: string;
  credit_account_id: string;
  adjustment_date: string;
  reference_no?: string | null;
};
export type AdjustmentIn = {
  client_id: string;
  financial_year: string;
  kind: "balance" | "transaction" | "unrealised_profit" | "dividend" | "policy" | "other" | "cash";
  debit: string;
  credit: string;
  amount_paise: number;
  words: string;
  shared_by?: string | null;
};
export type AdjustmentRejectIn = {
  reason: string;
};
export type AdjustmentUpdateIn = {
  description?: string | null;
  amount_paise?: number | null;
  debit_account_id?: string | null;
  credit_account_id?: string | null;
  adjustment_date?: string | null;
  reference_no?: string | null;
};
export type AdvanceTaxInstallmentInput = {
  installment_number: number;
  paid_amount_paise?: number;
  paid_date?: string | null;
  challan_number?: string | null;
};
export type AdvanceVoucherIn = {
  client_id: string;
  receipt_id: string;
  kind: "receipt_voucher" | "refund_voucher";
  amount_paise?: number | null;
  description?: string;
  reverse_charge: boolean;
  document_no?: string | null;
  document_date?: string | null;
};
export type AdvancesOnReturn = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  taxable_value_paise: number;
  rule: string;
};
export type AfterLeavingIn = {
  client_id: string;
  paid_on: string;
  payments?: InLieuIn[];
  leaving_date?: string | null;
};
export type AgeingClassifyIn = {
  client_id: string;
  target: string;
  target_id: string;
  is_disputed?: boolean | null;
  considered_doubtful?: boolean | null;
  credit_risk?: "increased" | "impaired" | null;
  msme_status?: string | null;
  msme_registration_no?: string | null;
  msmed_agreement_days?: number | null;
  unbilled_dues_side?: string | null;
};
export type AlertResolveIn = {
  resolution_notes?: string | null;
};
export type AllocationIn = {
  sales_invoice_id?: string | null;
  purchase_bill_id?: string | null;
  allocated_paise: number;
};
export type AllowanceIn = {
  monthly_token_limit: number | null;
  monthly_page_limit: number | null;
  alert_percent?: number | null;
};
export type AmendedPeriod = {
  period: string;
  window: CorrectionWindow | null;
  counts: PeriodAmendmentCounts;
};
export type AmendmentAlreadyDeclared = {
  section: string;
  table: string;
  from_period: string;
  declared_in: string;
  original_ref: string;
};
export type AmendmentCounts = {
  amendments: number;
  carry_forward: number;
  needs_decision: number;
  already_declared: number;
  source_periods: number;
  expired_periods: number;
  closing_soon_periods: number;
};
export type AmendmentIn = {
  client_id: string;
  gstin?: string | null;
  period: string;
  original_period: string;
  original_supplier_gstin: string;
  original_place_of_supply?: string | null;
  supplier_gstin: string;
  place_of_supply?: string | null;
  gross_registered_paise?: number;
  returns_registered_paise?: number;
  gross_unregistered_paise?: number;
  returns_unregistered_paise?: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  action: "add" | "delete";
  notes?: string | null;
};
export type AmendmentsIncluded = {
  included: true;
  sections: string[];
  counts: AmendmentCounts;
  source_periods: string[];
  expired: AmendedPeriod[];
  needs_decision: DocumentToDecide[];
  carry_forward: DocumentCarriedForward[];
  closing_soon: AmendedPeriod[];
  already_declared: AmendmentAlreadyDeclared[];
};
export type AmendmentsNotAsked = {
  included: false;
};
export type AmortisationReclassIn = {
  client_id: string;
  as_at: string;
  asset_ids: string[];
  expected_total_paise: number;
  carried_over_from_account_id?: string | null;
};
export type AnswerIn = {
  people: routers__data_protection__PersonIn[];
};
export type AnswerLetterIn = {
  people: routers__data_protection__PersonIn[];
  ticked?: string[];
  others?: SharedWithIn[];
};
export type AnswersIn = {
  answers: object;
};
export type AnswersRequest = {
  answers: Record<string, StatedFigure>;
};
export type ApplicationTakenBack = {
  allocation_id: string;
  number: string;
  document_no: string;
  taken_back_on: string;
  journal_entry_id: string | null;
};
export type AppliedTo = {
  document_id: string;
  amount: number;
};
export type ApplyIn = {
  allocations: AppliedTo[];
  applied_on?: string | null;
};
export type ApplyStructureIn = {
  client_id: string;
  effective_from: string;
  assignments: StructureAssignmentIn[];
  reason?: string | null;
  preview?: boolean;
};
export type AppraisalIn = {
  rating: number;
  notes?: string | null;
  increment_monthly_paise?: number | null;
  increment_effective_from?: string | null;
};
export type ApprovalResponseIn = {
  decision: "approved" | "rejected";
  response_notes?: string | null;
  subject?: string | null;
  message?: string | null;
};
export type ApproveBody = {
  client_id?: string | null;
  ends_on?: string | null;
  access?: "full" | "read_only" | null;
};
export type ArrearSliceIn = {
  fy: string;
  amount_paise: number;
  total_income_that_year_paise?: number | null;
  use_new_regime?: boolean | null;
};
export type ArrearsReliefIn = {
  client_id: string;
  receipt_fy: string;
  total_income_receipt_year_paise: number | null;
  arrears?: ArrearSliceIn[];
  use_new_regime: boolean | null;
  form_10e_acknowledgement?: string | null;
};
export type ArticleCreateIn = {
  scope: string;
  title: string;
  content?: string;
  department?: string | null;
  client_id?: string | null;
  tags?: string[];
};
export type ArticleEditIn = {
  content: string;
};
export type AskIn = {
  recipient_name: string;
  days?: number;
};
export type AssessmentRequest = {
  assessed_amount_paise?: number | null;
  assessment_order_reference?: string | null;
  reason: string;
};
export type AssetDisposalsOnReturn = {
  output_tax_paise: number;
  taxable_value_paise: number;
  count: number;
};
export type AssetFacts = {
  over_the_limit?: boolean | null;
  transaction?: "cash" | "in_kind" | null;
};
export type AssetPayee = {
  name: string;
  pan_state: "valid" | "missing" | "inoperative";
  pan?: string | null;
  email?: string | null;
  phone?: string | null;
  certificate_no?: string | null;
  certificate_rate_bps?: number | null;
  transfer_date?: string | null;
  total_value_paise?: number | null;
  cash_paise?: number | null;
  in_kind_paise?: number | null;
  exchange_paise?: number | null;
  earlier_paise?: number | null;
  earlier_taxed_paise?: number | null;
  tax_paid_paise?: number | null;
  tax_paid_bsr?: string | null;
  tax_paid_on?: string | null;
  tax_paid_serial?: string | null;
};
export type AssetStatement = {
  event_on: string;
  deducted_on?: string | null;
  kind: "virtual_asset";
  facts?: AssetFacts;
  payees: AssetPayee[];
};
export type AssetWithSurplus = {
  asset_id: string;
  amount_paise?: number | null;
};
export type AssignBody = {
  preparer_id?: string | null;
  reviewer_id?: string | null;
  approver_id?: string | null;
};
export type AssignmentBody = {
  user_id: string;
  client_id: string;
  ends_on?: string | null;
};
export type AssistantRequest = {
  question: string;
  conversation_history?: ChatTurn[] | null;
  client_id?: string | null;
  conversation_id?: string | null;
};
export type AttendanceIn = {
  client_id: string;
  month: string;
  rows: AttendanceRowIn[];
};
export type AttendanceRowIn = {
  employee_id: string;
  working_days: number;
  days_present: number;
  casual_leaves?: number;
  sick_leaves?: number;
  earned_leaves?: number;
  other_leaves?: number;
  lop_days?: number | null;
};
export type B2BSupplyIn = {
  client_id: string;
  gstin?: string | null;
  financial_year: string;
  supplier_gstin: string;
  place_of_supply: string;
  rate_bps?: number;
  taxable_value_paise?: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  notes?: string | null;
};
export type BFLossRequest = {
  client_id: string;
  assessment_year: string;
  loss_type: string;
  original_amount_paise: number;
  expiry_assessment_year?: string | null;
  source_itr_ack?: string | null;
  notes?: string | null;
};
export type BalanceSheet = {
  as_of_date: string;
  assets: BalanceSheetSection[];
  liabilities: BalanceSheetSection[];
  equity: BalanceSheetSection[];
  total_assets_paise: number;
  total_liabilities_equity_paise: number;
  is_balanced: boolean;
  readings: StatementReading[];
  basis?: "cash";
};
export type BalanceSheetLine = {
  account_id: string;
  account_name: string;
  account_code: string;
  account_type: "Asset" | "Liability" | "Equity";
  account_subtype: string | null;
  schedule_iii_mapping: string | null;
  schedule_iii_caption: string;
  schedule_iii_basis: "mapping" | "subtype" | "residual";
  balance_paise: number;
};
export type BalanceSheetSection = {
  label: string;
  lines: BalanceSheetLine[];
  total_paise: number;
};
export type BankAccountIn = {
  client_id: string;
  bank_name: string;
  account_no: string;
  ifsc?: string | null;
  account_type: string;
  opening_balance_paise?: number;
  opening_balance_date?: string | null;
  coa_account_id?: string | null;
  currency?: string | null;
};
export type BankAccountUpdateIn = {
  bank_name?: string | null;
  ifsc?: string | null;
  account_type?: string | null;
  opening_balance_paise?: number | null;
  opening_balance_date?: string | null;
  coa_account_id?: string | null;
  is_active?: boolean | null;
};
export type BankAttachmentIn = {
  name: string;
  url?: string | null;
  document_id?: string | null;
};
export type BankAttachmentRemoveIn = {
  url?: string | null;
  document_id?: string | null;
};
export type BankBatchIn = {
  transaction_ids: string[];
};
export type BankCostCentreIn = {
  cost_centre_id?: string | null;
};
export type BankLineCostCentre = {
  id: string;
  cost_centre_id: string | null;
};
export type BankLinesOnReturn = {
  itc_paise: number;
  blocked_paise: number;
  output_tax_paise: number;
  inward_line_count: number;
  outward_line_count: number;
};
export type BankMatchAllocationIn = {
  entity_id: string;
  allocated_paise: number;
};
export type BankMatchMultiIn = {
  entity_type: string;
  allocations: BankMatchAllocationIn[];
  reference_no?: string | null;
  notes?: string | null;
  tds_paise?: number;
  currency?: string | null;
  exchange_rate?: number | string | null;
};
export type BankMemoIn = {
  memo?: string | null;
  use_as_narration?: boolean;
};
export type BankPayeeIn = {
  payee_name?: string | null;
  payee_type?: string | null;
  payee_id?: string | null;
};
export type BankSplitLineIn = {
  cost_centre_id?: string | null;
  account_id: string;
  amount_paise: number;
  narration?: string | null;
  gst_rate_bps?: number | null;
  gst_is_interstate?: boolean | null;
  gst_credit_blocked_clause?: string | null;
  gst_place_of_supply?: string | null;
  gst_recipient_class?: string | null;
};
export type BankSplitsIn = {
  splits: BankSplitLineIn[];
};
export type BankTieIn = {
  journal_entry_id: string;
};
export type BankTransferPairIn = {
  counterpart_id: string;
};
export type BatchIn = {
  client_id: string;
  service_catalogue_id: string;
  batch_no: string;
  manufactured_on?: string | null;
  expiry_date?: string | null;
  notes?: string | null;
};
export type Between = {
  financial_year: string;
  pairs: PairBetween[];
  notes: string[];
};
export type BillFrom2BIn = {
  client_id: string;
  period: string;
  section: string;
  document_type: string;
  supplier_gstin: string;
  document_number: string;
};
export type BillInclusiveRateIn = {
  client_id: string;
  inclusive_paise: number;
  basis: "unit" | "line";
  quantity: number;
  gst_rate_bps: number;
  has_cess: boolean;
};
export type BillOfEntryIn = {
  client_id: string;
  be_number: string;
  be_date: string;
  port_code?: string | null;
  vendor_id?: string | null;
  purchase_bill_id?: string | null;
  assessable_value_paise?: number;
  basic_customs_duty_paise?: number;
  social_welfare_surcharge_paise?: number;
  other_duty_paise?: number;
  igst_paise?: number;
  cess_paise?: number;
  ineligible_igst_paise?: number;
  ineligible_cess_paise?: number;
  is_sez: boolean;
  payment_account_id?: string | null;
  duty_expense_account_id?: string | null;
  notes?: string | null;
  is_deferred: boolean;
  deferral_class?: "aeo_tier_two" | "aeo_tier_three" | "manufacturer_importer" | null;
  returned_for_payment_on?: string | null;
  duty_due_on?: string | null;
  tax_waiting_account_id?: string | null;
  lines?: BillOfEntryLineIn[];
};
export type BillOfEntryLineIn = {
  invoice_serial_no?: number | null;
  item_serial_no?: number | null;
  description?: string | null;
  hsn_code?: string | null;
  quantity?: number | null;
  uqc?: string | null;
  assessable_value_paise?: number;
  basic_customs_duty_paise?: number;
  social_welfare_surcharge_paise?: number;
  other_duty_paise?: number;
  igst_paise?: number;
  cess_paise?: number;
  ineligible_igst_paise?: number;
  ineligible_cess_paise?: number;
  purchase_bill_line_id?: string | null;
};
export type BillOfEntryUpdateIn = {
  be_number?: string | null;
  be_date?: string | null;
  port_code?: string | null;
  vendor_id?: string | null;
  purchase_bill_id?: string | null;
  assessable_value_paise?: number | null;
  basic_customs_duty_paise?: number | null;
  social_welfare_surcharge_paise?: number | null;
  other_duty_paise?: number | null;
  igst_paise?: number | null;
  cess_paise?: number | null;
  ineligible_igst_paise?: number | null;
  ineligible_cess_paise?: number | null;
  is_sez?: boolean | null;
  payment_account_id?: string | null;
  duty_expense_account_id?: string | null;
  notes?: string | null;
  is_deferred?: boolean | null;
  deferral_class?: "aeo_tier_two" | "aeo_tier_three" | "manufacturer_importer" | null;
  returned_for_payment_on?: string | null;
  duty_due_on?: string | null;
  tax_waiting_account_id?: string | null;
  lines?: BillOfEntryLineIn[] | null;
};
export type BillOfMaterialsArchiveIn = {
  client_id: string;
};
export type BillOfMaterialsComponentIn = {
  component_item_id: string;
  quantity: number | string;
  notes?: string | null;
};
export type BillOfMaterialsIn = {
  client_id: string;
  finished_item_id: string;
  name: string;
  output_quantity: number | string;
  notes?: string | null;
  components: BillOfMaterialsComponentIn[];
};
export type BilledOnIn = {
  bill_id?: string | null;
};
export type BillingScheduleIn = {
  client_id: string;
  arrangement: string;
  cadence: string;
  amount_paise: number;
  gst_rate: number;
  service_id: string;
  sac_code: string;
  next_run_date?: string | null;
  description?: string | null;
  due_date?: string | null;
  is_active?: boolean;
  engagement_letter_id?: string | null;
};
export type BillingScheduleUpdateIn = {
  arrangement?: string | null;
  cadence?: string | null;
  amount_paise?: number | null;
  gst_rate?: number | null;
  service_id?: string | null;
  sac_code?: string | null;
  next_run_date?: string | null;
  is_active?: boolean | null;
  engagement_letter_id?: string | null;
};
export type Body_record_fx_rate_api_currencies_rates_put = {
  base: string;
  quote: string;
  rate_date: string;
  rate: string;
  rate_type?: string;
};
export type Body_set_client_currency_policy_api_currencies_policy_put = {
  enabled: boolean;
};
export type Body_set_firm_entitlement_api_currencies_entitlement_put = {
  enabled: boolean;
};
export type BonusDeclarationIn = {
  client_id: string;
  accounting_year: string;
  rate_bps?: number | null;
  allocable_surplus_paise?: number | null;
  minimum_wage_monthly_paise?: number | null;
  scheduled_employment?: string | null;
  notes?: string | null;
  governing_law?: "payment_of_bonus_act_1965" | "code_on_wages_2019" | null;
};
export type BonusDisqualificationIn = {
  client_id: string;
  employee_id: string;
  accounting_year: string;
  ground: string;
  dismissed_on: string;
  notes?: string | null;
};
export type BookToTaxBridgeRequest = {
  client_id: string;
  fy: string;
  book_profit_paise?: number | null;
  disallowances_paise?: number | null;
  depreciation_per_books_paise?: number | null;
  brought_forward_loss_set_off_paise?: number;
};
export type BooksAgainstLedger = {
  books_paise: number;
  ledger_paise: number;
  difference_paise: number;
  matched: boolean;
};
export type BooksSwitchIn = {
  reads_books: boolean;
};
export type BrandingUpdate = {
  logo_url?: string | null;
  secondary_logo_url?: string | null;
  tagline?: string | null;
  primary_color?: string | null;
  secondary_color?: string | null;
  accent_color?: string | null;
  font_family?: string | null;
  social_links?: object | null;
};
export type BreachChange = {
  what_happened?: string | null;
  data_affected?: string | null;
  people_affected?: number | null;
  board_intimated_at?: string | null;
  people_intimated_at?: string | null;
  certin_reported_at?: string | null;
  status?: "open" | "closed" | null;
  closed_on?: string | null;
  notes?: string | null;
};
export type BreachIn = {
  client_id?: string | null;
  discovered_at: string;
  what_happened: string;
  data_affected?: string | null;
  people_affected?: number | null;
  notes?: string | null;
};
export type BroughtForwardLossInput = {
  id?: string | null;
  loss_type: string;
  amount_paise: number;
  assessment_year?: string | null;
  expiry_assessment_year?: string | null;
  is_expired?: boolean;
  source_itr_ack?: string | null;
};
export type BuildReturnRequest = {
  client_id: string;
  financial_year: string;
  quarter: string;
  tan?: string | null;
  deductor_name?: string | null;
  deductor_pan?: string | null;
  deductor_address?: string | null;
  return_type: "24Q" | "26Q" | "27Q" | "27EQ";
};
export type BulkFileRequest = {
  client_id: string;
  record_ids: string[];
};
export type BuyerTurnoverIn = {
  client_id: string;
  financial_year: string;
  turnover_paise: number;
  note?: string | null;
};
export type CalendarEntryIn = {
  client_id: string;
  compliance_type: "GSTR1" | "GSTR3B" | "GSTR9" | "ITR";
  period_start: string;
  period_end: string;
  due_date: string;
  notes?: string | null;
};
export type CancelEWBRequest = {
  cancellation_reason: string;
};
export type CancelIRNRequest = {
  cancellation_reason: string;
};
export type CancelIn = {
  client_id: string;
  reason?: string | null;
};
export type CapacityUpdate = {
  user_id: string;
  weekly_capacity_hours: number;
  max_concurrent_tasks: number;
};
export type CapitalGainSellingCostIn = {
  transfer_expense_paise: number | null;
};
export type CapitaliseIn = {
  client_id: string;
  put_to_use_date: string;
  asset_name?: string | null;
  asset_category?: string | null;
  useful_life_years?: number | null;
  depreciation_method?: DepreciationMethod;
  wdv_rate_percent?: number | null;
};
export type CarryIn = {
  financial_year: string;
};
export type CashByHead = {
  igst: number | null;
  cgst: number | null;
  sgst: number | null;
  cess: number | null;
};
export type CashFlow = {
  start_date: string;
  end_date: string;
  operating: CashFlowSection;
  investing: CashFlowSection;
  financing: CashFlowSection;
  exchange_effect_paise: number;
  income_tax_paid_paise: number;
  net_change_paise: number;
  opening_cash_paise: number;
  closing_cash_paise: number;
  reconciles: boolean;
  non_cash_excluded_count: number;
  operating_reconciliation: OperatingReconciliation;
  how_sorted: string[];
  basis?: "cash";
};
export type CashFlowIn = {
  operating?: number;
  working_capital?: number;
  income_tax?: number;
  investing?: Record<string, number>;
  financing?: Record<string, number>;
  opening?: number;
  closing?: number;
};
export type CashFlowLine = {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  account_subtype: string | null;
  amount_paise: number;
};
export type CashFlowSection = {
  label: string;
  lines: CashFlowLine[];
  total_paise: number;
};
export type CashInLedger = {
  igst?: number;
  cgst?: number;
  sgst?: number;
  cess?: number;
};
export type CashLine = {
  line: string;
  section: "operating" | "investing" | "financing";
};
export type CauseBuildersDisagree = {
  kind: "the_two_builders_disagree";
  label: string;
  figures_paise: TaxedValuePaise;
  documents_the_gstr1_could_not_carry: DocumentNotInGstr1[];
};
export type CauseChangedSinceFiling = {
  kind: "documents_changed_since_filing";
  label: string;
  figures_paise: TaxedValuePaise;
  missing_from_return: MissingDocuments;
  missing_from_books: MissingDocuments;
  amount_changed: ChangedDocuments;
  reclassified: ReclassifiedDocuments;
  b2cs_changed: ChangedB2csRows;
};
export type CauseNoGstr1CanCarry = {
  kind: "supplies_no_gstr1_can_carry";
  label: string;
  figures_paise: TaxedValuePaise;
  consequence: string;
};
export type CentreBudgetIn = {
  client_id: string;
  account_id: string;
  financial_year: string;
  budget_paise?: number | null;
};
export type CentreParentIn = {
  client_id: string;
  parent_id?: string | null;
};
export type CentreShareIn = {
  cost_centre_id: string;
  share_bps?: number;
};
export type ChallanLotRetractIn = {
  client_id: string;
  reason: string;
};
export type ChallanReasonCount = {
  reason: string;
  label: string;
  count: number;
};
export type ChallanReturnIn = {
  client_id: string;
  challan_line_id: string;
  returned_on: string;
  quantity_returned?: number;
  quantity_lost_or_wasted?: number;
  job_worker_challan_no?: string | null;
  job_worker_challan_date?: string | null;
  nature_of_job_work?: string | null;
  lot_kind: "back_from_the_same_worker" | "back_from_another_worker" | "supplied_from_the_premises";
  other_worker_name?: string | null;
  other_worker_gstin?: string | null;
  other_worker_state_code?: string | null;
  supply_invoice_no?: string | null;
  supply_invoice_date?: string | null;
  notes?: string | null;
};
export type ChallanStatementFiledIn = {
  acknowledgement_no: string;
  filed_on: string;
  paid_on: string;
  bsr_code?: string | null;
  challan_serial?: string | null;
};
export type ChallanStatementIn = {
  statement: PropertyStatement | RentStatement | ContractStatement | AssetStatement | NonResidentStatement;
};
export type ChangedB2csRow = {
  supply_type: string;
  rate: number | null;
  place_of_supply: string;
  filed: DocumentHeads;
  books: DocumentHeads;
  delta: DocumentHeads;
  declare_in: string;
};
export type ChangedB2csRows = {
  count: number;
  documents: ChangedB2csRow[];
  truncated: boolean;
};
export type ChangedDocument = {
  doc_no: string;
  kind: "invoice" | "note";
  counterparty: string;
  doc_date: string;
  filed: DocumentHeads;
  books: DocumentHeads;
  delta: DocumentHeads;
  books_entry: Record<string, unknown>;
  books_group: string;
  declare_in: string;
  section: string;
  changed: ChangedParticular[];
};
export type ChangedDocuments = {
  count: number;
  documents: ChangedDocument[];
  truncated: boolean;
};
export type ChangedParticular = {
  what: string;
  filed: string;
  books: string;
};
export type ChangedSinceFurnished = {
  reference_no: string;
  kind: string;
  furnished_for: string;
  reason: string;
};
export type ChapterVIAInput = {
  education_loan_interest_paise?: number;
  education_loan_year?: number | null;
  housing_loan_extra_interest_paise?: number;
  housing_loan_sanctioned_on?: string | null;
  has_disabled_dependant: boolean;
  dependant_disability_is_severe: boolean;
  assessee_is_disabled: boolean;
  assessee_disability_is_severe: boolean;
  specified_disease_spend_paise?: number;
  specified_disease_reimbursed_paise?: number;
  patient_is_senior: boolean;
  rent_paid_paise?: number;
  receives_hra: boolean;
};
export type ChartGroupChangeIn = {
  client_id: string;
  name: string;
  parent_id?: string | null;
};
export type ChartGroupIn = {
  client_id: string;
  name: string;
  kind: "Asset" | "Liability" | "Equity" | "Revenue" | "Expense";
  parent_id?: string | null;
};
export type ChatTurn = {
  role: "user" | "assistant";
  content: string;
};
export type ChecklistItemIn = {
  title: string;
};
export type ChecklistItemUpdateIn = {
  status?: string | null;
  notes?: string | null;
};
export type ChecklistStartIn = {
  client_id: string;
  notes?: string | null;
};
export type ChecklistStepIn = {
  status: string;
  notes?: string | null;
};
export type ChecklistTickIn = {
  done: boolean;
};
export type ChequeReturnedIn = {
  returned_on: string;
  reason?: string | null;
  charge_paise?: number;
};
export type ClaimCancelIn = {
  client_id: string;
  note: string;
};
export type ClaimDecisionIn = {
  approve: boolean;
  approved_paise?: number | null;
  pay_month?: string | null;
  note?: string | null;
};
export type ClaimKindIn = {
  client_id: string;
  name: string;
  nature: "work" | "tour" | "daily" | "conveyance" | "helper" | "academic" | "uniform" | "telephone" | "other";
  pf_wages: boolean;
  esi_wages: boolean;
  tax_free: "both" | "old" | "none";
  is_flexible: boolean;
  needs_bill: boolean;
  month_limit_paise?: number | null;
  year_limit_paise?: number | null;
  is_active?: boolean;
};
export type ClaimMonthIn = {
  client_id: string;
  pay_month?: string | null;
};
export type Clause40ConcernIn = {
  client_id: string;
  concern?: "manufacturing" | "trading" | "services" | null;
};
export type Clause40LedgerIn = {
  client_id: string;
  account_id: string;
  part?: "raw_materials" | "stores" | "wages" | "other_expenses" | "in_process" | null;
};
export type ClientAccessBody = {
  client_name: string;
  access: "full" | "read_only";
  until?: string | null;
  note?: string | null;
};
export type ClientClaimDecisionIn = {
  approve: boolean;
  approved_paise?: number | null;
  pay_month?: string | null;
  note?: string | null;
  client_id: string;
};
export type ClientCreate = {
  client_name: string;
  entity_type: EntityType;
  pan: string;
  gstin?: string | null;
  mobile?: string | null;
  email?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  state_code?: string | null;
  gst_filing_frequency?: GSTFilingFrequency | null;
  gst_registration_date?: string | null;
  gst_registration_end_date?: string | null;
  gst_registration_type?: string | null;
  composition_category?: string | null;
  status?: ClientStatus;
  is_test?: boolean;
  notes?: string | null;
  gst_advance_tax_applicable?: boolean | null;
};
export type ClientInvoiceLookIn = {
  tagline?: string | null;
  accent_colour?: string | null;
  bank_account_id?: string | null;
  upi_id?: string | null;
  footer_text?: string | null;
  mail_opening?: string | null;
};
export type ClientStatus = "active" | "inactive" | "archived";
export type ClientUpdate = {
  client_name?: string | null;
  entity_type?: EntityType | null;
  pan?: string | null;
  gstin?: string | null;
  state_code?: string | null;
  mobile?: string | null;
  email?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  gst_filing_frequency?: GSTFilingFrequency | null;
  gst_registration_type?: string | null;
  gst_registration_date?: string | null;
  gst_registration_end_date?: string | null;
  composition_category?: string | null;
  gst_advance_tax_applicable?: boolean | null;
  status?: ClientStatus | null;
  is_test?: boolean | null;
  notes?: string | null;
};
export type CloseRegistrationIn = {
  client_id: string;
  effective_to: string;
};
export type ColleagueDecisionIn = {
  approve: boolean;
  unpaid_days?: number | string | null;
  note?: string | null;
};
export type CommentIn = {
  body: string;
  mentions?: string[];
};
export type CompleteEWayBillRequest = {
  transport_doc_no?: string | null;
  transport_doc_date?: string | null;
  sub_supply_type?: 4 | 5 | 8 | 9 | 10 | 11 | 12 | null;
  sub_supply_desc?: string | null;
  dispatch_address?: string | null;
  dispatch_place?: string | null;
  dispatch_pincode?: string | null;
  ship_to_address?: string | null;
  ship_to_place?: string | null;
  ship_to_pincode?: string | null;
  dispatch_from?: string | null;
  ship_to?: string | null;
  goods_description?: string | null;
  hsn_code?: string | null;
  vehicle_number?: string | null;
  vehicle_type?: "regular" | "over_dimensional" | null;
  transport_mode?: "road" | "rail" | "air" | "ship" | null;
  distance_km?: number | null;
  transporter_id?: string | null;
  transporter_name?: string | null;
};
export type CompoundingRow = {
  section: string;
  offence: string;
  compounded_on?: string | null;
};
export type ComputationDecisionRequest = {
  client_id: string;
  financial_year: string;
  decision: string;
};
export type Compute44ADARequest = {
  fy?: string | null;
  assessee_kind: "individual" | "huf" | "aop" | "boi" | "trust" | "firm" | "llp" | "domestic_company" | "cooperative_society";
  is_resident: boolean;
  gross_receipts_paise: number;
  cash_receipts_paise?: number;
  declared_income_paise?: number | null;
};
export type Compute44ADRequest = {
  fy?: string | null;
  assessee_kind: "individual" | "huf" | "aop" | "boi" | "trust" | "firm" | "llp" | "domestic_company" | "cooperative_society";
  is_resident: boolean;
  turnover_paise: number;
  digital_turnover_paise?: number;
  cash_receipts_paise?: number;
  declared_income_paise?: number | null;
};
export type Compute44AERequest = {
  fy?: string | null;
  vehicles?: GoodsCarriageInput[];
  declared_income_paise?: number | null;
  most_owned_at_once?: number | null;
  partners?: PartnerPaymentInput[];
  book_profit_paise?: number | null;
};
export type ComputeAdvanceTaxRequest = {
  fy: string;
  estimated_tax_paise: number;
  installments?: AdvanceTaxInstallmentInput[];
  unforeseen_income?: UnforeseenIncomeInput[];
  is_presumptive_44ad_44ada: boolean;
  tds_tcs_paise?: number;
  relief_paise?: number;
  entity_type?: string | null;
};
export type ComputeCapitalGainsRequest = {
  asset_type: string;
  purchase_date: string;
  sale_date: string;
  purchase_cost_paise: number;
  sale_value_paise: number;
  transfer_expense_paise?: number | null;
  improvement_cost_paise?: number;
  improvements?: ImprovementIn[];
  is_listed_security?: boolean | null;
  fmv_31_01_2018_paise?: number | null;
  is_zero_coupon_bond?: boolean | null;
  assessee_type?: string;
};
export type ComputeITRRequest = {
  entity_type?: string | null;
  assessee_kind?: string | null;
  aop_shares_determinate?: boolean | null;
  aop_any_member_over_exemption?: boolean | null;
  society_kind?: "cooperative" | "charitable" | null;
  trust_nature?: "charitable" | "private" | null;
  trust_in_writing?: boolean | null;
  trust_shares_known?: boolean | null;
  trust_exception?: "none" | "no_other_income" | "by_will" | "before_1970" | "employee_fund" | "will_for_dependent" | null;
  trust_income_paise?: number;
  specified_income_115bbi_paise?: number;
  anonymous_donations_115bbc_paise?: number;
  society_regime?: "normal" | "115BAD" | "115BAE" | null;
  society_other_income_paise?: number | null;
  deduction_80p_paise?: number;
  company_other_income_paise?: number | null;
  company_is_registered_charity?: boolean;
  is_resident: boolean;
  company_regime?: "normal" | "115BAA" | "115BAB" | null;
  special_purpose_vehicle?: boolean | null;
  turnover_in_reference_year_paise?: number | null;
  book_profit_paise?: number | null;
  claimed_specified_deduction?: boolean;
  assessment_year_end?: number | null;
  mat_credit_brought_forward?: MatCreditIn[];
  client_id?: string | null;
  fy?: string | null;
  gross_salary_paise?: number;
  other_income_paise?: number;
  dividend_income_paise?: number | null;
  house_property_income_paise?: number;
  business_income_paise?: number;
  disallowances_paise?: number;
  capital_gains_stcg_paise?: number;
  capital_gains_ltcg_paise?: number;
  capital_gains_ltcg_other_paise?: number;
  capital_gains_before_split?: GainsBeforeSplitIn | null;
  exempt_income_paise?: number;
  use_new_regime: boolean;
  is_senior_citizen: boolean;
  is_very_senior_citizen: boolean;
  s80c?: S80CInput;
  nps_80ccd1b_paise?: number;
  employer_nps_80ccd2_paise?: number;
  is_government_employee: boolean;
  salary_for_80ccd2_paise?: number | null;
  s80d?: S80DInput;
  chapter_vi_a?: ChapterVIAInput;
  donations_80g?: Donation80GInput[];
  savings_interest_80tta_paise?: number;
  hra?: HRAInput;
  home_loan_interest_24b_paise?: number;
  other_deductions_paise?: number;
  tds_deducted_paise?: number;
  advance_tax_paid_paise?: number;
  relief_90_90a_paise?: number;
  relief_91_paise?: number;
  startup_esop_perquisite_paise?: number;
  startup_esop_tax_deferred_paise?: number;
  startup_esop_tax_due_now_paise?: number;
  brought_forward_losses?: BroughtForwardLossInput[];
  losses_against_gains?: GainsSetOffIn | null;
  presumptive_income_paise?: number | null;
};
export type ComputeSection234ABRequest = {
  fy: string;
  tax_on_total_income_paise: number;
  assessed_tax_paise?: number | null;
  tds_tcs_paise?: number;
  advance_tax_paid_paise?: number;
  relief_paise?: number;
  return_furnished_on?: string | null;
  assessment_date?: string | null;
  entity_type?: string | null;
  has_tax_audit_engagement: boolean;
  has_transfer_pricing_report: boolean;
};
export type ContingentLiability = {
  description: string;
  amount_paise: number;
};
export type ContractFacts = {
  must_deduct_otherwise?: boolean | null;
};
export type ContractPayee = {
  name: string;
  pan_state: "valid" | "missing" | "inoperative";
  pan?: string | null;
  email?: string | null;
  phone?: string | null;
  certificate_no?: string | null;
  certificate_rate_bps?: number | null;
  nature?: "contract" | "commission" | "professional" | null;
  agreement_date?: string | null;
  paid_paise: number;
  earlier_paise?: number | null;
  earlier_taxed_paise?: number | null;
};
export type ContractStatement = {
  event_on: string;
  deducted_on?: string | null;
  kind: "contract";
  facts?: ContractFacts;
  payees: ContractPayee[];
};
export type ConversationCreateIn = {
  title?: string | null;
  context_type?: "global" | "client" | "compliance" | "workflow";
  context_id?: string | null;
};
export type ConversationRenameIn = {
  title: string;
};
export type ConvertIn = {
  client_id: string;
  presented_on?: string | null;
};
export type CorrectNoticeReadingRequest = {
  authority?: string | null;
  notice_type?: string | null;
  reference_no?: string | null;
  issue_date?: string | null;
  response_due_date?: string | null;
  description?: string | null;
};
export type CorrectionWindow = {
  period: string;
  financial_year: string;
  closes_on: string;
  days_left: number;
  status: "open" | "closing_soon" | "closed";
  statutory_cutoff: string;
  shortened_by_annual_return: boolean;
  rule: string;
};
export type CostCentreIn = {
  client_id: string;
  code: string;
  name: string;
  description?: string | null;
  is_active?: boolean;
};
export type CostCentreUpdateIn = {
  code?: string | null;
  name?: string | null;
  description?: string | null;
  is_active?: boolean | null;
};
export type CostIn = {
  client_id: string;
  incurred_on: string;
  description: string;
  amount_paise: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  itc_eligible?: boolean | null;
  itc_blocked_reason?: string | null;
  acquisition_mode?: string | null;
  vendor_id?: string | null;
  purchase_bill_id?: string | null;
  bank_account_id?: string | null;
  payment_mode?: string | null;
  notes?: string | null;
};
export type CostingPolicyIn = {
  client_id: string;
  method: string;
  effective_from?: string | null;
};
export type CountIn = {
  client_id: string;
  verified_on: string;
  counted_by: string;
  note?: string | null;
};
export type CreateCapitalGainsRequest = {
  asset_type: string;
  purchase_date: string;
  sale_date: string;
  purchase_cost_paise: number;
  sale_value_paise: number;
  transfer_expense_paise?: number | null;
  improvement_cost_paise?: number;
  improvements?: ImprovementIn[];
  is_listed_security?: boolean | null;
  fmv_31_01_2018_paise?: number | null;
  is_zero_coupon_bond?: boolean | null;
  assessee_type?: string;
  client_id: string;
  asset_description: string;
  transferred_asset_nature?: string | null;
};
export type CreateCertificateRequest = {
  client_id: string;
  deductee_pan: string;
  deductee_name: string;
  financial_year: string;
  certificate_type: string;
  tds_amount_paise?: number;
  section: string;
  quarter?: "Q1" | "Q2" | "Q3" | "Q4" | null;
};
export type CreateChallanRequest = {
  client_id: string;
  bsr_code: string;
  challan_date: string;
  amount_paise: number;
  challan_no: string;
  section: string;
  financial_year: string;
  quarter: string;
  surcharge_paise?: number;
  interest_paise?: number;
  penalty_paise?: number;
  minor_head: "200" | "400";
  deduction_month?: string | null;
};
export type CreateCompanyRequest = {
  client_id: string;
  cin: string;
  company_name: string;
  incorporation_date?: string | null;
  registered_address?: string | null;
  authorized_capital_paise?: number;
  paid_up_capital_paise?: number;
  company_type: string;
};
export type CreateDeductionRequest = {
  client_id: string;
  vendor_id?: string | null;
  deductee_name: string;
  deductee_pan?: string | null;
  section: string;
  payment_amount_paise: number;
  transaction_date: string;
  nature_of_payment?: string | null;
  challan_no?: string | null;
  notes?: string | null;
  payment_kind?: string | null;
};
export type CreateDirectorRequest = {
  client_id: string;
  company_id?: string | null;
  din: string;
  name: string;
  designation: string;
  date_of_appointment?: string | null;
  pan?: string | null;
  email?: string | null;
  kyc_status?: string;
  kyc_due_date?: string | null;
};
export type CreateDocRequestBody = {
  client_id: string;
  title: string;
  description?: string | null;
  due_date?: string | null;
  is_urgent?: boolean;
};
export type CreateEInvoiceRequest = {
  client_id: string;
  invoice_number: string;
  invoice_date: string;
  sales_invoice_id?: string | null;
  provider?: string;
  gst_treatment?: string | null;
  lut_number?: string | null;
  rcm_document_id?: string | null;
  sales_credit_note_id?: string | null;
  sales_debit_note_id?: string | null;
};
export type CreateEWayBillRequest = {
  transport_doc_no?: string | null;
  transport_doc_date?: string | null;
  sub_supply_type?: 4 | 5 | 8 | 9 | 10 | 11 | 12 | null;
  sub_supply_desc?: string | null;
  dispatch_address?: string | null;
  dispatch_place?: string | null;
  dispatch_pincode?: string | null;
  ship_to_address?: string | null;
  ship_to_place?: string | null;
  ship_to_pincode?: string | null;
  client_id: string;
  invoice_number: string;
  dispatch_from: string;
  ship_to: string;
  goods_description: string;
  taxable_value_paise: number;
  sales_invoice_id?: string | null;
  delivery_challan_id?: string | null;
  hsn_code?: string | null;
  vehicle_number?: string | null;
  vehicle_type?: "regular" | "over_dimensional" | null;
  transport_mode?: "road" | "rail" | "air" | "ship" | null;
  distance_km?: number | null;
  transporter_id?: string | null;
  transporter_name?: string | null;
  provider?: string;
};
export type CreateJobRequest = {
  name: string;
  source_file_name: string;
  target_financial_year: string;
  import_types?: string[];
  description?: string | null;
  source_file_size_bytes?: number | null;
  client_id?: string | null;
};
export type CreateLinkBody = {
  invoice_id: string;
};
export type CreatePackageRequest = {
  client_id: string;
  financial_year: string;
  taxonomy_version?: string;
  year_end_engagement_id?: string | null;
};
export type CreateReturnRequest = {
  client_id: string;
  return_type: "24Q" | "26Q" | "27Q" | "27EQ";
  quarter: string;
  financial_year: string;
  deductee_details?: object[];
  total_deductions_paise?: number | null;
  total_deposits_paise?: number | null;
  deductee_count?: number | null;
  validation_errors?: string[] | null;
};
export type CreateUploadRequest = {
  client_id: string;
  financial_year: string;
  document_id?: string | null;
};
export type CreateUserBody = {
  full_name: string;
  email: string;
  role: string;
};
export type CreditCarriedIn = {
  balance: TaxHeadPaiseTotal;
  period: string;
  status: string;
  as_of: string;
  is_filed: boolean;
};
export type CreditHeld = {
  kind: "receipt" | "credit_note" | "payment" | "debit_note";
  id: string;
  number: string;
  date: string;
  currency: string;
  minor_unit: number;
  left: number;
  carried_paise: number;
};
export type CreditLedgerOpening = {
  source: "recorded" | "previous_return" | "not_recorded" | "unreadable";
  label: string;
  known: boolean;
  window_start: string;
  balance: TaxHeadPaiseTotal | null;
  chain: CreditCarriedIn | null;
  recorded: CreditRecorded | null;
  recorded_minus_chain: TaxHeadPaise | null;
  sentences: string[];
};
export type CreditLedgerStatement = {
  opening: CreditLedgerOpening;
  closing: TaxHeadPaiseTotal | null;
  closing_as_of: string;
  note: string;
};
export type CreditNoteIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  client_id: string;
  customer_id: string;
  credit_note_date: string;
  lines: SalesNoteLineIn[];
  sales_invoice_id?: string | null;
  reason?: string | null;
  goods_returned?: boolean | null;
  is_interstate?: boolean | null;
  registration_gstin?: string | null;
  notes?: string | null;
};
export type CreditNoteUpdateIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  customer_id?: string | null;
  credit_note_date?: string | null;
  sales_invoice_id?: string | null;
  reason?: string | null;
  goods_returned?: boolean | null;
  is_interstate?: boolean | null;
  lines?: SalesNoteLineIn[] | null;
  notes?: string | null;
  registration_gstin?: string | null;
};
export type CreditPaidBack = {
  kind: "receipt" | "credit_note" | "payment" | "debit_note";
  credit_id: string;
  amount: number;
};
export type CreditPutAgainst = {
  kind: "receipt" | "credit_note" | "payment" | "debit_note";
  allocation_id: string;
  number: string | null;
  document_id: string;
  document_no: string;
  applied_on: string;
  currency: string;
  minor_unit: number;
  amount: number;
};
export type CreditRecorded = {
  balance: TaxHeadPaiseTotal;
  note: string | null;
  recorded_at: string | null;
};
export type CreditReversal = {
  permanent_paise: TaxHeadPaise;
  reclaimable_paise: TaxHeadPaise;
  reasons: CreditReversalReason[];
};
export type CreditReversalReason = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  reason: string;
  reclaimable: boolean;
};
export type CreditSpent = {
  igst: TaxByHead;
  cgst: TaxByHead;
  sgst: TaxByHead;
  cess: TaxByHead;
};
export type CreditUse = {
  available_paise: number | null;
  consumed_paise: number | null;
  carried_forward_paise: number | null;
};
export type CreditsHeld = {
  credits: CreditHeld[];
  left_paise: number;
  applications: CreditPutAgainst[];
  refunds: RefundMade[];
};
export type CrossMatchReviewIn = {
  is_confirmed: boolean;
  notes?: string | null;
};
export type CustomerAnswersIn = {
  client_id: string;
  customer_id: string;
  status?: number | null;
  opts_out?: boolean | null;
};
export type CustomerBulkIn = {
  customers: object[];
};
export type CustomerGroupIn = {
  client_id: string;
  name: string;
  price_list_id?: string | null;
};
export type CustomerGroupPatchIn = {
  client_id: string;
  name?: string | null;
  price_list_id?: string | null;
};
export type CustomerIn = {
  client_id: string;
  name: string;
  gstin?: string | null;
  pan?: string | null;
  tan?: string | null;
  state_code?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  opening_balance_paise?: number;
  opening_balance_date?: string | null;
  credit_days?: number | null;
  credit_limit_paise?: number | null;
};
export type CustomerOnInvoice = {
  id: string;
  name: string;
  email: string | null;
  gstin: string | null;
  phone: string | null;
};
export type CustomerUpdateIn = {
  name?: string | null;
  gstin?: string | null;
  pan?: string | null;
  tan?: string | null;
  state_code?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  opening_balance_paise?: number | null;
  opening_balance_date?: string | null;
  credit_days?: number | null;
  credit_limit_paise?: number | null;
  is_active?: boolean | null;
};
export type CycleInclusiveRateIn = {
  client_id: string;
  inclusive_paise: number;
  quantity: number;
  gst_rate_bps: number;
};
export type DSCCreate = {
  holder_name: string;
  pan?: string | null;
  dsc_type: string;
  purpose: string;
  issued_date?: string | null;
  expiry_date: string;
  issued_by?: string | null;
  token_no?: string | null;
  notes?: string | null;
};
export type DSCRenew = {
  new_expiry_date: string;
  new_issued_date?: string | null;
  token_no?: string | null;
};
export type DSCUpdate = {
  holder_name?: string | null;
  pan?: string | null;
  dsc_type?: string | null;
  purpose?: string | null;
  issued_date?: string | null;
  expiry_date?: string | null;
  issued_by?: string | null;
  token_no?: string | null;
  notes?: string | null;
};
export type DebitNoteIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  client_id: string;
  vendor_id: string;
  debit_note_date: string;
  lines: PurchaseNoteLineIn[];
  purchase_bill_id?: string | null;
  reason?: string | null;
  goods_returned?: boolean | null;
  is_interstate?: boolean | null;
  is_reverse_charge: boolean;
  notes?: string | null;
  document_url?: string | null;
  registration_gstin?: string | null;
};
export type DebitNoteUpdateIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  vendor_id?: string | null;
  debit_note_date?: string | null;
  purchase_bill_id?: string | null;
  reason?: string | null;
  goods_returned?: boolean | null;
  is_interstate?: boolean | null;
  is_reverse_charge?: boolean | null;
  lines?: PurchaseNoteLineIn[] | null;
  notes?: string | null;
  document_url?: string | null;
  registration_gstin?: string | null;
};
export type DecisionIn = {
  week_start: string;
  user_id: string;
  decision: "approve" | "return";
  note?: string | null;
  submitted_at?: string | null;
};
export type DeclarationIn = {
  client_id: string;
  employee_id: string;
  fy: string;
  regime: string;
  rent_paid_declared_paise?: number;
  landlord_name?: string | null;
  landlord_address?: string | null;
  landlord_pan?: string | null;
  rent_is_metro: boolean;
  lta_declared_paise?: number;
  home_loan_interest_declared_paise?: number;
  lender_name?: string | null;
  lender_pan?: string | null;
  other_income_declared_paise?: number;
  house_property_loss_declared_paise?: number;
  other_tds_declared_paise?: number;
  other_tcs_declared_paise?: number;
  items?: DeclarationItemIn[];
};
export type DeclarationItemIn = {
  section: string;
  label?: string | null;
  amount_declared_paise?: number;
  amount_verified_paise?: number | null;
  status?: string | null;
  proof_reference?: string | null;
  proof_attachments?: object[] | null;
};
export type DeclarationVerifyIn = {
  client_id: string;
  rent_paid_verified_paise?: number | null;
  lta_verified_paise?: number | null;
  home_loan_interest_verified_paise?: number | null;
  items?: DeclarationItemIn[];
  proofs_verified?: boolean;
};
export type DeclaredMonthIn = {
  wage_month: string;
  kind: string;
  done: boolean;
  done_on?: string | null;
  return_file_id?: string | null;
  trrn?: string | null;
};
export type DeclineBody = {
  reason?: string | null;
};
export type DeclineIn = {
  reason?: string | null;
};
export type DeductionClaimRequest = {
  client_id: string;
  financial_year: string;
  section: string;
  claimed_amount_paise: number;
  sub_head?: string | null;
  evidence_document_id?: string | null;
  notes?: string | null;
};
export type DeductsOnIn = {
  client_id: string;
  gstin: string;
  deducts_on: "every_supply" | "metal_scrap";
};
export type DeliveryChallanIn = {
  client_id: string;
  customer_id?: string | null;
  vendor_id?: string | null;
  document_no: string;
  document_date: string;
  reason: string;
  goods_kind?: string | null;
  extended_to?: string | null;
  sales_invoice_id?: string | null;
  order_id?: string | null;
  consignee_name?: string | null;
  consignee_gstin?: string | null;
  consignee_address?: string | null;
  transporter_name?: string | null;
  transporter_id?: string | null;
  vehicle_no?: string | null;
  place_of_supply?: string | null;
  is_inter_state?: boolean | null;
  notes?: string | null;
  lines?: unknown[];
};
export type DeliveryChallanUpdateIn = {
  document_no?: string | null;
  document_date?: string | null;
  status?: string | null;
  goods_kind?: string | null;
  received_back_on?: string | null;
  extended_to?: string | null;
  sales_invoice_id?: string | null;
  consignee_name?: string | null;
  consignee_gstin?: string | null;
  consignee_address?: string | null;
  transporter_name?: string | null;
  transporter_id?: string | null;
  vehicle_no?: string | null;
  place_of_supply?: string | null;
  is_inter_state?: boolean | null;
  notes?: string | null;
  lines?: unknown[] | null;
};
export type DemoRequestIn = {
  name: string;
  firm_name: string;
  email: string;
  phone?: string | null;
  firm_size?: string | null;
  message?: string | null;
  website?: string | null;
};
export type DepositIn = {
  client_id: string;
  bank_name: string;
  fd_number?: string | null;
  principal_paise: number;
  interest_rate_percent: number | string;
  start_date: string;
  maturity_date: string;
  maturity_amount_paise?: number | null;
  maturity_amount_is_estimate?: boolean | null;
  interest_terms?: "paid_out" | "at_maturity" | "compounded" | null;
  compounding_months?: 1 | 3 | 6 | 12 | null;
  days_left_terms?: "simple_365" | "simple_actual" | "none" | null;
  is_auto_renewed: boolean;
  tds_applicable: boolean;
  notes?: string | null;
};
export type DepreciationIn = {
  period?: string | null;
};
export type DepreciationMethod = "SL" | "WDV";
export type DepreciationRunIn = {
  client_id: string;
  from_period: string;
  to_period: string;
};
export type DisallowanceRequest = {
  client_id: string;
  financial_year: string;
  section: string;
  description: string;
  amount_paise: number;
  evidence_document_id?: string | null;
  journal_entry_id?: string | null;
  notes?: string | null;
};
export type DisallowanceStatusRequest = {
  status: string;
};
export type DisposalIn = {
  disposal_type: string;
  sale_proceeds_paise?: number;
  disposal_date?: string | null;
  notes?: string | null;
  is_supply?: boolean | null;
  gst_rate_bps?: number | null;
  is_interstate?: boolean | null;
  disposal_day_counted?: boolean | null;
};
export type DistributedCredit = {
  id: string;
  document_no: string;
  document_date: string;
  kind: string;
  isd_gstin: string;
  eligible: TaxHeadPaise;
  ineligible: TaxHeadPaise;
  total_paise: number;
  origin: string;
  period: string;
};
export type DistributorOnReturn = {
  received: DistributedCredit[];
  waiting: DistributedCredit[];
  owed_paise: number;
  said: string[];
};
export type DocumentCarriedForward = {
  doc_no: string;
  doc_date: string;
  section: string;
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  cess_paise: number;
  from_period: string;
  window: CorrectionWindow | null;
  counterparty: string;
  reason: string;
};
export type DocumentDetailsIn = {
  description?: string | null;
  folder?: string | null;
  doc_type?: string | null;
  financial_year?: string | null;
};
export type DocumentHeads = {
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  cess_paise: number;
};
export type DocumentIn = {
  client_id: string;
  gstin: string;
  vendor_id: string;
  document_no: string;
  document_date: string;
  document_value_paise: number;
  inter_state: boolean;
  deducted_on: string;
  liable_paise: number;
};
export type DocumentNotInGstr1 = {
  kind: string | null;
  reference_no: string | null;
  reason: string | null;
};
export type DocumentToDecide = {
  doc_no: string;
  doc_date: string;
  section: string;
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  cess_paise: number;
  from_period: string;
  window: CorrectionWindow | null;
  counterparty?: string;
  question: string;
};
export type DocumentTypeIn = {
  name: string;
};
export type Donation80GInput = {
  description?: string;
  amount_paise?: number;
  deduction_pct: number;
  subject_to_qualifying_limit: boolean;
  paid_in_cash?: boolean | null;
};
export type DraftFigures = {
  client_id: string;
  customer_id?: string | null;
  invoice_no?: string | null;
  invoice_date: string;
  due_date?: string | null;
  lines: DraftLine[];
};
export type DraftLine = {
  service_catalogue_id?: string | null;
  what?: string | null;
  quantity?: number | string;
  amount_paise?: number | null;
  for_one: boolean | null;
  includes_gst: boolean | null;
  gst_percent_said?: string | null;
};
export type DriftDocuments = {
  missing_from_return: MissingDocument[];
  missing_from_books: MissingDocument[];
  amount_changed: ChangedDocument[];
  reclassified: ReclassifiedDocument[];
  b2cs_changed: ChangedB2csRow[];
};
export type DutyPaymentIn = {
  paid_on: string;
  paid_from_account_id: string;
  interest_paise?: number;
  interest_account_id?: string | null;
  reference?: string | null;
};
export type DutyRefundIn = {
  applied_on: string;
  amount_paise: number;
  basis: "payment" | "under_protest" | "exemption_order" | "appeal" | "provisional";
  basis_date?: string | null;
  reason: string;
  passed_on?: boolean | null;
  reference?: string | null;
};
export type DutyRefundOutcomeIn = {
  decided_on: string;
  received_on?: string | null;
  received_paise?: number;
  to_the_fund_paise?: number;
  interest_paise?: number;
  received_in_account_id?: string | null;
  credit_account_id?: string | null;
  interest_account_id?: string | null;
};
export type ECRFiledIn = {
  return_type?: string;
  status?: string;
  submitted_on?: string | null;
  approved_on?: string | null;
  return_file_id?: string | null;
  trrn?: string | null;
};
export type EarlierDisallowanceIn = {
  client_id: string;
  bill_id: string;
  disallowed_paise?: number | null;
};
export type EarlierIn = {
  client_id: string;
  vendor_id: string;
  financial_year: string;
  section: string;
  credited_paise: number;
  tds_paise?: number;
  up_to: string;
  note?: string | null;
};
export type EarlierYearIn = {
  fy: string;
  total_income_paise?: number | null;
  use_new_regime?: boolean | null;
};
export type EmailPreferenceIn = {
  event_type: string;
  email_enabled: boolean;
};
export type EmailTemplateUpsert = {
  template_type: string;
  subject: string;
  body: string;
  is_active?: boolean;
};
export type EmployeeDeclarationIn = {
  fy: string;
  regime: string;
  rent_paid_declared_paise?: number;
  landlord_name?: string | null;
  landlord_address?: string | null;
  landlord_pan?: string | null;
  rent_is_metro: boolean;
  lta_declared_paise?: number;
  home_loan_interest_declared_paise?: number;
  lender_name?: string | null;
  lender_pan?: string | null;
  other_income_declared_paise?: number;
  house_property_loss_declared_paise?: number;
  other_tds_declared_paise?: number;
  other_tcs_declared_paise?: number;
  items?: EmployeeDeclarationItemIn[];
};
export type EmployeeDeclarationItemIn = {
  section: string;
  amount_declared_paise: number;
};
export type EmployeeImportIn = {
  client_id: string;
  rows?: object[];
  dry_run?: boolean;
};
export type EmployeeIn = {
  cost_centre_id?: string | null;
  client_id: string;
  name: string;
  employee_code?: string | null;
  pan?: string | null;
  date_of_birth?: string | null;
  aadhaar_last4?: string | null;
  gender?: string | null;
  designation?: string | null;
  department?: string | null;
  joining_date?: string | null;
  basic_paise?: number;
  hra_percent?: number;
  da_percent?: number;
  other_allowances_paise?: number;
  lta_paise?: number;
  medical_paise?: number;
  special_allowance_paise?: number;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pt_applicable?: boolean | null;
  pt_state?: string | null;
  pt_local_body?: "greater_chennai" | "elsewhere" | null;
  pt_half_yearly_income_paise?: number | null;
  pt_half_yearly_income_fy?: string | null;
  lwf_left_out_as?: "manager" | "supervisor" | "apprentice" | "other_work" | null;
  uan?: string | null;
  esi_number?: string | null;
  bank_account_no?: string | null;
  bank_ifsc?: string | null;
  bank_name?: string | null;
  eps_eligible: boolean | null;
  eps_deferred_to_60: boolean;
  esi_disability_relief_from?: string | null;
  person_with_disability: boolean | null;
  gratuity_act_covered: boolean | null;
  pf_on_actual_wages?: boolean | null;
  pf_on_actual_wages_from?: string | null;
  pf_on_actual_wages_reference?: string | null;
  fixed_term_employment?: boolean | null;
  fixed_term_end_date?: string | null;
  staff_user_id?: string | null;
};
export type EmployeeLoanIn = {
  client_id: string;
  principal_paise: number;
  monthly_instalment_paise: number;
  interest_rate_bps: number;
  purpose?: string;
  started_on?: string | null;
};
export type EmployeePayslipEmailIn = {
  enabled: boolean;
};
export type EmployeePortalInviteIn = {
  email: string;
};
export type EmployeeUpdateIn = {
  cost_centre_id?: string | null;
  name?: string | null;
  employee_code?: string | null;
  date_of_birth?: string | null;
  pan?: string | null;
  aadhaar_last4?: string | null;
  gender?: string | null;
  designation?: string | null;
  department?: string | null;
  basic_paise?: number | null;
  hra_percent?: number | null;
  da_percent?: number | null;
  other_allowances_paise?: number | null;
  lta_paise?: number | null;
  medical_paise?: number | null;
  special_allowance_paise?: number | null;
  pf_applicable?: boolean | null;
  esi_applicable?: boolean | null;
  pt_applicable?: boolean | null;
  pt_state?: string | null;
  pt_local_body?: "greater_chennai" | "elsewhere" | null;
  pt_half_yearly_income_paise?: number | null;
  pt_half_yearly_income_fy?: string | null;
  lwf_left_out_as?: "manager" | "supervisor" | "apprentice" | "other_work" | null;
  bank_account_no?: string | null;
  bank_ifsc?: string | null;
  bank_name?: string | null;
  uan?: string | null;
  esi_number?: string | null;
  status?: string | null;
  eps_eligible?: boolean | null;
  eps_deferred_to_60?: boolean | null;
  esi_disability_relief_from?: string | null;
  person_with_disability?: boolean | null;
  gratuity_act_covered?: boolean | null;
  pf_on_actual_wages?: boolean | null;
  pf_on_actual_wages_from?: string | null;
  pf_on_actual_wages_reference?: string | null;
  fixed_term_employment?: boolean | null;
  fixed_term_end_date?: string | null;
  joining_date?: string | null;
};
export type EmployerNpsIn = {
  client_id: string;
  employee_id: string;
  first_month: string;
  last_month?: string | null;
  rate_bps?: number | null;
  amount_paise?: number | null;
  note?: string | null;
};
export type EndIn = {
  last_day: string;
};
export type EndPayHeadIn = {
  client_id: string;
  last_month: string;
};
export type EngagementBillableRateIn = {
  billable_rate_paise?: number | null;
};
export type EngagementBudgetIn = {
  budget_minutes?: number | null;
  budget_fee_paise?: number | null;
  budget_alert_percent?: number | null;
};
export type EngagementCreate = {
  client_id: string;
  service_type: string;
  fee_paise: number;
  billing_cycle: string;
  start_date: string;
  status?: string;
  notes?: string | null;
  assigned_to?: string | null;
  reviewer_id?: string | null;
  partner_id?: string | null;
  due_date?: string | null;
};
export type EngagementCreateIn = {
  client_id: string;
  financial_year: string;
  engagement_name?: string | null;
};
export type EngagementIn = {
  title: string;
  template_id?: string | null;
  lead_id?: string | null;
  client_id?: string | null;
  fee_amount_paise?: number;
  start_date?: string | null;
  expiry_date?: string | null;
  recipient_name?: string | null;
  recipient_email?: string | null;
  notes?: string | null;
};
export type EngagementUdinIn = {
  udin?: string | null;
};
export type EntityIn = {
  full_name: string;
  entity_type: string;
  pan?: string | null;
  gstin?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  date_of_birth?: string | null;
  notes?: string | null;
};
export type EntityRoleIn = {
  client_id: string;
  role_type: string;
  ownership_percent?: number | null;
  effective_from?: string | null;
  effective_to?: string | null;
  notes?: string | null;
};
export type EntityToEntityRelIn = {
  from_entity_id: string;
  to_entity_id: string;
  relationship_type: "holding" | "subsidiary" | "associate" | "joint_venture" | "related_party";
  ownership_percent?: number | null;
  effective_from?: string | null;
  effective_to?: string | null;
  notes?: string | null;
};
export type EntityType = "Proprietorship" | "Partnership" | "LLP" | "Private Limited" | "Public Limited" | "Trust" | "Society" | "Individual" | "HUF" | "AOP" | "BOI";
export type EntityUpdateIn = {
  full_name?: string | null;
  entity_type?: string | null;
  pan?: string | null;
  gstin?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  date_of_birth?: string | null;
  notes?: string | null;
  is_active?: boolean | null;
};
export type EntriesPassReadyIn = {
  client_id: string;
  limit?: number;
  only_trusted?: boolean;
  bank_account_id?: string | null;
  transaction_ids?: string[] | null;
  gst_rate_bps?: number | null;
  is_interstate?: boolean | null;
};
export type EntriesRedraftIn = {
  client_id: string;
  limit?: number;
  stale_before?: string | null;
  transaction_ids?: string[] | null;
};
export type EntryIn = {
  notification_no: string;
  notification_date: string;
  schedule: string;
  serial_no: string;
  codes: string;
  description: string;
  rate_bps: number;
  effective_from: string;
};
export type EntryUpdate = {
  description?: string | null;
  is_billable?: boolean | null;
  started_at?: string | null;
  ended_at?: string | null;
  duration_minutes?: number | null;
  hourly_rate_paise?: number | null;
  billable_rate_paise?: number | null;
};
export type EquityShareFactsIn = {
  weighted_average_shares: number;
  nominal_value_paise: number;
  preference_dividend_paise?: number;
  has_potential_shares?: boolean | null;
  potential_shares?: number | null;
  potential_shares_earnings_paise?: number | null;
  prior_weighted_average_shares?: number | null;
  prior_potential_shares?: number | null;
  note?: string | null;
};
export type EquitySharesIn = {
  client_id: string;
  fy: string;
  facts?: EquityShareFactsIn | null;
};
export type EwayAssessment = {
  consignment_value_paise: number;
  threshold_paise: number;
  exceeds_threshold: boolean;
  goods_lines: number;
  service_lines: number;
  unclassified_lines: number;
  excluded_exempt_paise: number;
  verdict: "required" | "not_required" | "undetermined";
  reason: string;
  gaps: string[];
};
export type ExecuteImportRequest = {
  is_dry_run?: boolean;
};
export type ExemptTurnoverIn = {
  client_id: string;
  period: string;
  duty_or_tax?: number | null;
  interest_or_discount?: number | null;
  ocean_freight?: number | null;
  duty_credit_scrips?: number | null;
};
export type ExpenseLineIn = {
  client_id: string;
  reconciliation_id: string;
  expense_head: string;
  value_paise?: number;
  total_itc_paise?: number;
  eligible_itc_availed_paise?: number;
  line_order?: number;
};
export type ExportJobIn = {
  client_id?: string | null;
  kind: "books" | "statements" | "payroll" | "documents" | "edit_log";
};
export type ExportRequestIn = {
  notes?: string | null;
};
export type ExtendEWBRequest = {
  new_valid_upto: string;
  extension_reason: string;
};
export type ExtractNoticeRequest = {
  client_id: string;
  document_text: string;
  document_type?: string | null;
  source_document_url?: string | null;
};
export type FeedbackIn = {
  rating: number;
  feedback_text?: string | null;
  tags?: string[];
};
export type FilingClassIn = {
  client_id: string;
  financial_year: string;
  listed_or_subsidiary?: boolean | null;
  business?: "nbfc" | "housing_finance" | "banking" | "insurance" | "none" | null;
  ind_as_by_choice?: boolean | null;
};
export type FindingIn = {
  finding: "found" | "found_elsewhere" | "not_found" | "damaged";
  found_in?: string | null;
  note?: string | null;
};
export type FinerLimitIn = {
  member_id?: string | null;
  feature?: string | null;
  monthly_token_limit: number | null;
  monthly_page_limit: number | null;
};
export type FirmCreate = {
  firm_name: string;
  firm_email: string;
  pan?: string | null;
  gstin?: string | null;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  partner_name: string;
  entity_type?: EntityType | null;
};
export type FirmHsnLibraryBulkDeleteIn = {
  ids: string[];
};
export type FirmHsnLibraryBulkIn = {
  codes: object[];
};
export type FirmHsnLibraryIn = {
  hsn_code: string;
  description: string;
  hsn_type: string;
  gst_rate_pct?: number | null;
  uqc?: string | null;
  notes?: string | null;
  source?: string;
};
export type FirmHsnLibraryUpdateIn = {
  description?: string | null;
  gst_rate_pct?: number | null;
  uqc?: string | null;
  notes?: string | null;
  is_active?: boolean | null;
};
export type FirmHsnRateHistoryIn = {
  firm_hsn_library_id: string;
  gst_rate_pct: number;
  cess_rate_pct?: number | null;
  cess_specific_paise_per_unit?: number | null;
  supply_type: string;
  effective_from: string;
  effective_to?: string | null;
  notes?: string | null;
};
export type FirmProfileIn = {
  name?: string | null;
  email?: string | null;
  gstin?: string | null;
  pan?: string | null;
  icai_mrn?: string | null;
  phone?: string | null;
  website?: string | null;
  address?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
};
export type FixedAssetIn = {
  client_id: string;
  asset_name: string;
  asset_code?: string | null;
  asset_category: string;
  purchase_date: string;
  purchase_cost_paise: number;
  salvage_value_paise?: number;
  useful_life_years?: number | null;
  depreciation_method?: DepreciationMethod;
  wdv_rate_percent?: number | null;
  location?: string | null;
  custodian?: string | null;
  notes?: string | null;
  component_of?: string | null;
  it_block_key?: string | null;
  put_to_use_date?: string | null;
  acquisition_mode: string;
  vendor_id?: string | null;
  purchase_bill_id?: string | null;
  bank_account_id?: string | null;
  payment_mode?: string | null;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  itc_eligible?: boolean | null;
  itc_blocked_reason?: string | null;
  rule_43_use?: string | null;
  additional_depreciation_eligible?: boolean | null;
};
export type FixedAssetUpdateIn = {
  asset_name?: string | null;
  location?: string | null;
  custodian?: string | null;
  notes?: string | null;
  component_of?: string | null;
  it_block_key?: string | null;
  put_to_use_date?: string | null;
  purchase_cost_paise?: number | null;
  asset_category?: string | null;
  purchase_date?: string | null;
  acquisition_mode?: string | null;
  vendor_id?: string | null;
  purchase_bill_id?: string | null;
  bank_account_id?: string | null;
  payment_mode?: string | null;
  igst_paise?: number | null;
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  itc_eligible?: boolean | null;
  itc_blocked_reason?: string | null;
  rule_43_use?: string | null;
  additional_depreciation_eligible?: boolean | null;
  extra_shift_class?: string | null;
  useful_life_years?: number | null;
  salvage_value_paise?: number | null;
  depreciation_method?: DepreciationMethod | null;
  wdv_rate_percent?: number | null;
  reason?: string | null;
};
export type FlexibleChoiceIn = {
  choices: Record<string, number>;
};
export type FlexiblePlanIn = {
  choices: Record<string, number>;
  client_id: string;
  employee_id: string;
  financial_year: string;
  total_paise: number;
  choose_by?: string | null;
};
export type ForeignBankEntryIn = {
  entry_date: string;
  direction: "in" | "out";
  amount_minor: number;
  exchange_rate?: number | string | null;
  counter_account_id: string;
  rupees_paise?: number | null;
  narration?: string | null;
};
export type Form26ASUploadRequest = {
  client_id: string;
  financial_year: string;
  file_url?: string | null;
  raw_data?: object;
};
export type Form3cdManualClauses = {
  clauses?: object;
  status?: string | null;
};
export type FromABillIn = {
  client_id: string;
  gstin: string;
  purchase_bill_id: string;
  deducted_on: string;
  liable_paise?: number | null;
};
export type FurnishedDocument = {
  key: string;
  kind: string;
  number: string;
  date: string;
  ctin: string;
  value_paise: number;
  furnished_for: string;
};
export type FurnishedMonth = {
  id: string;
  period: string;
  furnished_on: string;
  arn: string | null;
  note: string | null;
  document_count: number;
  value_paise: number;
  notice: string | null;
};
export type GSTFilingFrequency = "monthly" | "quarterly";
export type GSTR1FromBooksRequest = {
  client_id: string;
  period: string;
  aggregate_turnover_paise?: number | null;
  filed_on?: string | null;
  cash_in_ledger?: CashInLedger | null;
  gstin?: string | null;
  filing_frequency?: string | null;
  include_amendments?: boolean;
};
export type GSTR2BBulkFile = {
  name?: string;
  raw_data?: object;
};
export type GSTR2BBulkRequest = {
  files: GSTR2BBulkFile[];
  drop_id?: string | null;
};
export type GSTR2BUploadRequest = {
  client_id: string;
  period?: string | null;
  file_url?: string | null;
  raw_data?: object;
};
export type GSTR9DemandHeadsIn = {
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  interest_paise?: number;
  penalty_paise?: number;
  late_fee_paise?: number;
};
export type GSTR9FiguresIn = {
  itc_inputs?: GSTR9HeadsIn | null;
  itc_capital_goods?: GSTR9HeadsIn | null;
  itc_input_services?: GSTR9HeadsIn | null;
  itc_availed_next_fy?: GSTR9HeadsIn | null;
  itc_of_preceding_fy?: GSTR9HeadsIn | null;
  igst_imports_availed_next_fy?: GSTR9HeadsIn | null;
  rcm_unregistered_inputs?: GSTR9HeadsIn | null;
  rcm_unregistered_capital_goods?: GSTR9HeadsIn | null;
  rcm_unregistered_input_services?: GSTR9HeadsIn | null;
  rcm_registered_inputs?: GSTR9HeadsIn | null;
  rcm_registered_capital_goods?: GSTR9HeadsIn | null;
  rcm_registered_input_services?: GSTR9HeadsIn | null;
  late_fee_paid?: GSTR9HeadsIn | null;
  itc_reversed_next_fy?: GSTR9HeadsIn | null;
  itc_of_year_availed_next_fy?: GSTR9HeadsIn | null;
  differential_tax_paid?: GSTR9HeadsIn | null;
  refund_claimed?: GSTR9HeadsIn | null;
  refund_sanctioned?: GSTR9HeadsIn | null;
  refund_rejected?: GSTR9HeadsIn | null;
  refund_pending?: GSTR9HeadsIn | null;
  demand_confirmed?: GSTR9DemandHeadsIn | null;
  demand_paid?: GSTR9DemandHeadsIn | null;
  demand_pending?: GSTR9DemandHeadsIn | null;
};
export type GSTR9FromWorkingIn = {
  client_id: string;
  financial_year: string;
  gstin?: string | null;
  figures?: GSTR9FiguresIn | null;
};
export type GSTR9HeadsIn = {
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
};
export type GSTR9In = {
  client_id: string;
  financial_year: string;
  gstin: string;
  payload_json?: object;
  summary_json?: object;
  total_taxable_paise?: number;
  total_igst_paise?: number;
  total_cgst_paise?: number;
  total_sgst_paise?: number;
  total_tax_paise?: number;
};
export type GSTR9WorkingIn = {
  client_id: string;
  financial_year: string;
  gstin?: string | null;
  figures?: GSTR9FiguresIn | null;
};
export type GainsBeforeSplitIn = {
  stcg_paise?: number;
  ltcg_paise?: number;
  ltcg_other_paise?: number;
};
export type GainsSetOffIn = {
  stcg_paise?: number;
  ltcg_paise?: number;
  ltcg_other_paise?: number;
};
export type GenerateBody = {
  client_id?: string | null;
  financial_year?: string | null;
};
export type GiveBody = {
  client_id: string;
  access: "full" | "read_only";
  ends_on?: string | null;
  user_id?: string | null;
};
export type GivePayHeadIn = {
  client_id: string;
  employee_ids: string[];
  amount_paise?: number | null;
  from_month: string;
  last_month?: string | null;
};
export type GodownIn = {
  client_id: string;
  name: string;
  code?: string | null;
  address?: string | null;
  state_code?: string | null;
  gstin?: string | null;
  is_default?: boolean;
  notes?: string | null;
};
export type GoodsCarriageInput = {
  gross_vehicle_weight_kg: number;
  months_owned: number;
};
export type GoodsNotBilledIn = {
  as_at: string;
  answers?: NotBilledAnswerIn[];
  rates?: Record<string, number | string>;
};
export type GoodsReceiptIn = {
  client_id: string;
  vendor_id: string;
  document_no: string;
  received_on: string;
  order_id?: string | null;
  objection_raised_on?: string | null;
  objection_removed_on?: string | null;
  vendor_name?: string | null;
  vendor_challan_no?: string | null;
  vendor_challan_date?: string | null;
  transporter_name?: string | null;
  vehicle_no?: string | null;
  notes?: string | null;
  lines?: unknown[];
};
export type GoodsReceiptUpdateIn = {
  document_no?: string | null;
  received_on?: string | null;
  status?: string | null;
  objection_raised_on?: string | null;
  objection_removed_on?: string | null;
  vendor_name?: string | null;
  vendor_challan_no?: string | null;
  vendor_challan_date?: string | null;
  transporter_name?: string | null;
  vehicle_no?: string | null;
  notes?: string | null;
  lines?: unknown[] | null;
};
export type GroupAdjustment = {
  id: string;
  firm_id: string;
  client_id: string;
  financial_year: string;
  kind: "balance" | "transaction" | "unrealised_profit" | "dividend" | "policy" | "other" | "cash";
  debit: string;
  credit: string;
  amount_paise: number;
  words: string;
  shared_by: string | null;
  created_at?: string;
  updated_by: string | null;
  updated_at: string;
};
export type GroupBalanceSheet = {
  equity_and_liabilities: StatementSection[];
  assets: StatementSection[];
  total_equity_and_liabilities: StatementRow;
  total_assets: StatementRow;
  out_of_balance_paise: number;
};
export type GroupCashFlow = {
  columns: StatementColumn[];
  sections: StatementSection[];
  income_tax_paid: StatementRow | null;
  results: StatementRow[];
  on_the_balance_sheet_paise: number;
  closing_paise: number;
  out_by_paise: number;
};
export type GroupLines = {
  balance_sheet: StatementLine[];
  profit_and_loss: StatementLine[];
  own: StatementLine[];
  cash: CashLine[];
};
export type GroupMember = {
  id: string;
  firm_id: string;
  client_id: string;
  name: string;
  kind: "subsidiary" | "branch" | "associate" | "joint_venture";
  member_client_id: string | null;
  country: string;
  currency: string;
  operation: "integral" | "non_integral" | null;
  holding_bps: number;
  holding_changes: HoldingChange[];
  voting_bps: number | null;
  control_nature: string | null;
  control_from: string;
  control_to: string | null;
  investment_account_id: string | null;
  investment_paise: number | null;
  capital_at_control: number;
  reserves_at_control: number;
  preference_at_control: number;
  rate_at_control: number | string | null;
  minority_bears_losses: boolean;
  left_out: "temporary" | "restricted" | null;
  left_out_reason: string | null;
  created_at?: string;
  updated_by: string | null;
  updated_at: string;
};
export type GroupMemberIn = {
  client_id: string;
  customer_id: string;
  customer_group_id?: string | null;
};
export type GroupOf = {
  members: GroupMember[];
  years: MemberYear[];
  lines: GroupLines;
  currencies: KnownCurrency[];
};
export type GroupProfitAndLoss = {
  sections: StatementSection[];
  results: StatementRow[];
};
export type GroupStatement = {
  columns: StatementColumn[];
  balance_sheet: GroupBalanceSheet;
  profit_and_loss: GroupProfitAndLoss;
  translation_reserve: TranslationReserve | null;
  by_enterprise: OfEachEnterprise[];
};
export type GroupYear = {
  financial_year: string;
  from: string;
  to: string;
  parent: TheParent;
  ready: boolean;
  no_members: boolean;
  problems: WhatIsMissing[];
  statements: GroupStatement | null;
  cash_flow: GroupCashFlow | null;
  cash_flow_problems: WhatIsMissing[];
  cash_flow_notes: string[];
  no_year_before: string | null;
  notes: string[];
  members: MemberInTheYear[];
  left_out: MemberLeftOut[];
  adjustments: GroupAdjustment[];
  not_in_it: string[];
};
export type GstReferencesIn = {
  text: string;
  form: "gstr1" | "gstr3b";
  period: string;
};
export type GstUseChangeIn = {
  changed_on: string;
  from_use: "common" | "exclusively_exempt" | "exclusively_taxable";
  to_use: "common" | "exclusively_exempt" | "exclusively_taxable";
  credit_claimed?: boolean | null;
  note?: string | null;
};
export type Gstr1Counts = {
  b2b: number;
  b2cs_rate_groups: number;
  b2cl: number;
  credit_notes_registered: number;
  credit_notes_unregistered: number;
  exports: number;
  sez: number;
  deemed_exports: number;
  nil_exempt: number;
  operator_collects_tcs: number;
  operator_pays_tax: number;
  client_is_operator: number;
};
export type Gstr1FromBooks = {
  period: string;
  period_window: ReturnPeriodWindow;
  gstin: string;
  source: "posted_general_ledger";
  total_igst_paise: number;
  total_cgst_paise: number;
  total_sgst_paise: number;
  total_cess_paise: number;
  payload: Record<string, unknown>;
  file_payload: Record<string, unknown>;
  iff_furnished: QuarterLessFurnished | null;
  summary: Gstr1Summary;
  invoice_count: number;
  taxable_total_paise: number;
  tax_total_paise: number;
  validation_errors: ReturnProblem[];
  validation_warnings: ReturnProblem[];
  payload_gaps: PayloadGap[];
  table_13_coverage: Table13Coverage;
  cess_gaps: string[];
  reconciliation: Gstr1LedgerReconciliation;
  amendments: AmendmentsIncluded | AmendmentsNotAsked;
  ca_review_required: true;
};
export type Gstr1Kept = {
  period: string;
  period_window: ReturnPeriodWindow;
  gstin: string;
  source: "posted_general_ledger";
  total_igst_paise: number;
  total_cgst_paise: number;
  total_sgst_paise: number;
  total_cess_paise: number;
  payload: Record<string, unknown>;
  file_payload: Record<string, unknown>;
  iff_furnished: QuarterLessFurnished | null;
  summary: Gstr1Summary;
  invoice_count: number;
  taxable_total_paise: number;
  tax_total_paise: number;
  validation_errors: ReturnProblem[];
  validation_warnings: ReturnProblem[];
  payload_gaps: PayloadGap[];
  table_13_coverage: Table13Coverage;
  cess_gaps: string[];
  reconciliation: Gstr1LedgerReconciliation;
  amendments: AmendmentsIncluded | AmendmentsNotAsked;
  ca_review_required: true;
  saved: SavedReturn;
};
export type Gstr1LedgerReconciliation = {
  reconciled: boolean;
  scope?: "client";
  scope_note?: string;
  net_output_gst: BooksAgainstLedger;
};
export type Gstr1Summary = {
  period: string;
  gstin: string;
  counts: Gstr1Counts;
  totals_rupees: Gstr1TotalsRupees;
};
export type Gstr1TotalsRupees = {
  taxable: number;
  cgst: number;
  sgst: number;
  igst: number;
};
export type Gstr3bCredit = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  avail_cgst_paise: number;
  avail_sgst_paise: number;
  avail_igst_paise: number;
  net_cgst_paise: number;
  net_sgst_paise: number;
  net_igst_paise: number;
};
export type Gstr3bFromBooks = {
  period: string;
  period_window: ReturnPeriodWindow;
  months_without_gstr2b: string[];
  gstin: string;
  source: "posted_general_ledger";
  validation_errors: ReturnProblem[];
  validation_warnings: ReturnProblem[];
  tax_liability_paise: number;
  itc_claimed_paise: number;
  net_tax_paise: number | null;
  rcm_cash_paise: number;
  operator_cash_paise: number;
  cash_payable_paise: number | null;
  itc_carried_forward_paise: number | null;
  credit_ledger: CreditLedgerStatement;
  portal_statements: PortalStatement[];
  payload: Record<string, unknown>;
  late_filing: LateFilingNotAsked | LateFilingWorked;
  table_4a_gaps: ReturnRowNote[];
  undeclarable_rows: ReturnRowNote[];
  distributor: DistributorOnReturn;
  inward_untaxed: InwardUntaxed;
  itc_barred: TaxHeadPaise;
  registration_caveat: string | null;
  gstr1_tie_out: TieOutUnavailable | TieOutNotFiled | TieOutPayloadMissing | TieOutTied | TieOutDiffers;
  bank_line_caveats: string[];
  late_bills: LateBill[];
  reverse_charge_timing: ReverseChargeTiming;
  papers_behind_the_credit: PapersBehindCredit;
  imports_waiting: string | null;
  disposal_caveats: string[];
  working: Gstr3bWorking;
  reconciliation: Gstr3bReconciliation;
  ca_review_required: true;
};
export type Gstr3bKept = {
  period: string;
  period_window: ReturnPeriodWindow;
  months_without_gstr2b: string[];
  gstin: string;
  source: "posted_general_ledger";
  validation_errors: ReturnProblem[];
  validation_warnings: ReturnProblem[];
  tax_liability_paise: number;
  itc_claimed_paise: number;
  net_tax_paise: number | null;
  rcm_cash_paise: number;
  operator_cash_paise: number;
  cash_payable_paise: number | null;
  itc_carried_forward_paise: number | null;
  credit_ledger: CreditLedgerStatement;
  portal_statements: PortalStatement[];
  payload: Record<string, unknown>;
  late_filing: LateFilingNotAsked | LateFilingWorked;
  table_4a_gaps: ReturnRowNote[];
  undeclarable_rows: ReturnRowNote[];
  distributor: DistributorOnReturn;
  inward_untaxed: InwardUntaxed;
  itc_barred: TaxHeadPaise;
  registration_caveat: string | null;
  gstr1_tie_out: TieOutUnavailable | TieOutNotFiled | TieOutPayloadMissing | TieOutTied | TieOutDiffers;
  bank_line_caveats: string[];
  late_bills: LateBill[];
  reverse_charge_timing: ReverseChargeTiming;
  papers_behind_the_credit: PapersBehindCredit;
  imports_waiting: string | null;
  disposal_caveats: string[];
  working: Gstr3bWorking;
  reconciliation: Gstr3bReconciliation;
  ca_review_required: true;
  saved: SavedReturn | null;
  not_kept: string | null;
};
export type Gstr3bNetPayable = {
  igst_paise: number | null;
  cgst_paise: number | null;
  sgst_paise: number | null;
  total_paise: number | null;
  rcm_cash_paise: number;
  operator_cash_paise: number;
  challan_total_paise: number | null;
};
export type Gstr3bOutward = {
  taxable_value_paise: number;
  taxable_cgst_paise: number;
  taxable_sgst_paise: number;
  taxable_igst_paise: number;
  zero_rated_paise: number;
  zero_rated_igst_paise: number;
  nil_exempt_paise: number;
  non_gst_paise: number;
};
export type Gstr3bReconciliation = {
  reconciled: boolean;
  scope?: "client";
  scope_note?: string;
  output_gst: OutputAgainstLedger;
  itc: BooksAgainstLedger;
  bank_lines: BankLinesOnReturn;
  asset_disposals: AssetDisposalsOnReturn;
  ledger_by_head: Record<string, number>;
};
export type Gstr3bWorking = {
  outward: Gstr3bOutward;
  operator_3_1_1: OperatorSupplies;
  advances_11: AdvancesOnReturn;
  inter_state_3_2: InterStateSupplies;
  rcm_inward: ReverseChargeInward;
  itc: Gstr3bCredit;
  itc_reversal: CreditReversal;
  rule_36_4: Rule364Working;
  payment_by_head: PaymentByHead;
  reverse_charge_by_supplier: Record<string, TaxByHead>;
  net_payable: Gstr3bNetPayable;
  itc_utilisation: CreditUse;
};
export type Gstr5BillOfEntry = {
  number: string;
  dated: string;
  port_code: string;
  assessable_paise: number;
  value_paise: number;
  rows: Gstr5ImportRate[];
};
export type Gstr5Consumers = {
  rate: number | null;
  taxable_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  place_of_supply: string;
};
export type Gstr5ConsumersPutRight = {
  month: string;
  inter_state: boolean;
  place_of_supply: string;
  rows: Gstr5Rate[];
};
export type Gstr5Credit = {
  igst_paise: number;
  cess_paise: number;
};
export type Gstr5Deadline = {
  state: string;
  closed: boolean;
  message: string;
  obligation_id: string | null;
};
export type Gstr5EarlierMonth = {
  month: string;
  number: string;
  why: string;
};
export type Gstr5FiledAs = {
  filed_on: string;
  arn: string;
};
export type Gstr5HeadInterest = {
  head: string;
  name: string;
  paise: number;
};
export type Gstr5HeadPaid = {
  head: string;
  name: string;
  payable_paise: number;
  cash_paise: number;
  igst_credit_paise: number;
  cess_credit_paise: number;
};
export type Gstr5ImportRate = {
  rate: number | null;
  taxable_paise: number;
  igst_paise: number;
  cess_paise: number;
  itc_igst_paise: number;
  itc_cess_paise: number;
};
export type Gstr5Late = {
  days: number | null;
  on: string;
  interest: Gstr5HeadInterest[];
  fee_paise: number | null;
  said: string[];
};
export type Gstr5Month = {
  gstin: string;
  period: string;
  month: string;
  first_day: string;
  last_day: string;
  due_on: string | null;
  registered_from: string | null;
  registered_to: string | null;
  not_recorded_before: string[];
  filed: Gstr5FiledAs | null;
  table_3: Gstr5BillOfEntry[];
  table_5: Gstr5Sold[];
  table_6: Gstr5Sold[];
  table_7a: Gstr5Consumers[];
  table_7b: Gstr5Consumers[];
  table_8a: Gstr5Sold[];
  table_8b: Gstr5Sold[];
  table_8c: Gstr5Sold[];
  table_9: Gstr5ConsumersPutRight[];
  table_10: Gstr5TaxDue;
  table_11: Gstr5HeadPaid[];
  opening_credit: Gstr5OpeningCredit;
  credit_of_month: Gstr5Credit;
  credit_left: Gstr5Credit;
  no_table_for: Gstr5NoTable[];
  carry_forward: Gstr5EarlierMonth[];
  needs_decision: Gstr5EarlierMonth[];
  to_put_right: string[];
  notes: string[];
  late: Gstr5Late | null;
};
export type Gstr5NoTable = {
  what: string;
  number: string;
  dated: string;
  taxable_paise: number;
  why: string;
};
export type Gstr5OpeningCredit = {
  igst_paise: number;
  cess_paise: number;
  month_name: string | null;
};
export type Gstr5Rate = {
  rate: number | null;
  taxable_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
};
export type Gstr5Recorded = {
  gstin: string;
  period: string;
  month: string;
  filed_on: string;
  arn: string;
  obligation: Gstr5Deadline;
};
export type Gstr5Sold = {
  gstin: string;
  number: string;
  dated: string;
  value_paise: number;
  place_of_supply: string;
  rows: Gstr5Rate[];
  kind?: string;
  original_number?: string;
  original_dated?: string;
  original_gstin?: string;
  why?: string;
};
export type Gstr5TakenBack = {
  gstin: string;
  period: string;
  month: string;
};
export type Gstr5TaxDue = {
  a: Gstr5Rate[];
  c: Gstr5Rate[];
};
export type HRAInput = {
  basic_salary_paise?: number;
  hra_received_paise?: number;
  rent_paid_paise?: number;
  is_metro: boolean;
};
export type HeadingsIn = {
  client_id: string;
};
export type HoldingChange = {
  changed_on: string;
  bps: number;
  equity: number | null;
  profit_before: number | null;
};
export type HoldingChangeIn = {
  changed_on: string;
  bps: number;
  equity?: number | null;
  profit_before?: number | null;
};
export type HolidayIn = {
  on_date: string;
  name: string;
};
export type HolidaysIn = {
  client_id: string;
  year: number;
  days: HolidayIn[];
};
export type ITCReclaimIn = {
  client_id: string;
  journal_entry_id: string;
  period: string;
  reverses_id: string;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  notes?: string | null;
};
export type ITCReversalIn = {
  client_id: string;
  journal_entry_id: string;
  period: string;
  reason_code: string;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  purchase_bill_id?: string | null;
  notes?: string | null;
};
export type IffFurnishedIn = {
  client_id: string;
  period: string;
  gstin?: string | null;
  furnished_on: string;
  arn?: string | null;
  note?: string | null;
  documents: string[];
};
export type IffTakeBackIn = {
  reason: string;
};
export type ImpairmentIn = {
  client_id: string;
  valued_on: string;
  note?: string | null;
  together: boolean;
  selling_price_paise?: number | null;
  value_in_use_paise?: number | null;
  assets: RecoverableAsset[];
  reason: string;
  unit_name?: string | null;
  selling_price_basis?: string | null;
  value_in_use_estimated: boolean;
  discount_rate_percent?: number | string | null;
  earlier_discount_rate_percent?: number | string | null;
  kind: "impairment";
};
export type ImpairmentReversalIn = {
  client_id: string;
  valued_on: string;
  note?: string | null;
  together: boolean;
  selling_price_paise?: number | null;
  value_in_use_paise?: number | null;
  assets: ReversedAsset[];
  reason: string;
  unit_name?: string | null;
  selling_price_basis?: string | null;
  value_in_use_estimated: boolean;
  discount_rate_percent?: number | string | null;
  earlier_discount_rate_percent?: number | string | null;
  kind: "impairment_reversal";
  exceptional_event?: string | null;
};
export type ImportIrnsRequest = {
  client_id: string;
  rows: ImportedIrn[];
};
export type ImportOfServiceIn = {
  client_id: string;
  gstin?: string | null;
  financial_year: string;
  place_of_supply: string;
  rate_bps?: number;
  taxable_value_paise?: number;
  igst_paise?: number;
  cess_paise?: number;
  notes?: string | null;
};
export type ImportedIrn = {
  irn: string;
  ack_number: string;
  ack_date: string;
  qr_data?: string | null;
};
export type ImprovementIn = {
  cost_paise: number;
  financial_year?: string | null;
};
export type InLieuIn = {
  kind: string;
  amount_paise: number;
  label?: string;
  approved_scheme?: boolean | null;
  section_25f_paise?: number;
  vrs_conditions_met?: boolean | null;
};
export type InLieuReliefIn = {
  client_id: string;
  kind: string;
  receipt_fy: string;
  amount_in_income_paise: number;
  total_income_receipt_year_paise: number | null;
  use_new_regime: boolean | null;
  service_years?: number | null;
  unexpired_years?: number | null;
  voluntary_retirement_exemption_claimed: boolean | null;
  earlier?: EarlierYearIn[];
  form_10e_acknowledgement?: string | null;
};
export type InclusiveRateIn = {
  client_id: string;
  inclusive_paise: number;
  basis: "unit" | "line";
  quantity: number;
  gst_rate_bps: number;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  has_cess: boolean;
};
export type InstalmentIn = {
  instalment_no?: number | null;
  due_on: string;
  instalment_paise: number;
  principal_paise: number;
  interest_paise: number;
  balance_paise: number;
};
export type InstantiateRequest = {
  client_id: string;
  assignee_id?: string | null;
  due_date?: string | null;
  title_override?: string | null;
};
export type InstructionCreateIn = {
  title: string;
  body?: string;
  is_pinned?: boolean;
};
export type InstructionUpdateIn = {
  title?: string | null;
  body?: string | null;
  is_pinned?: boolean | null;
};
export type InterStateSupplies = {
  unregistered: Record<string, InterStateValue>;
  composition: Record<string, InterStateValue>;
  uin: Record<string, InterStateValue>;
};
export type InterStateValue = {
  txval: number;
  iamt: number;
};
export type InterestAtControl = {
  as_on: string;
  capital_paise: number;
  reserves_paise: number;
  nothing_posted: boolean;
};
export type InterestStep = {
  from: string;
  to: string;
  days: number;
  rate_bps: number;
};
export type InviteContactBody = {
  email: string;
  name?: string | null;
};
export type InviteSessionBody = {
  token: string;
  open_sign_in?: boolean;
};
export type InvoiceSettingsUpdate = {
  prefix?: string | null;
  include_financial_year?: boolean | null;
  sequence_length?: number | null;
  starting_number?: number | null;
  manual_override_allowed?: boolean | null;
  bank_name?: string | null;
  account_number?: string | null;
  account_holder?: string | null;
  ifsc_code?: string | null;
  upi_id?: string | null;
  upi_qr_url?: string | null;
  footer_text?: string | null;
  credit_limit_blocks?: boolean | null;
};
export type InvoiceTemplateCreate = {
  name: string;
  template_type?: string;
  logo_position?: string;
  header_style?: string;
  footer_style?: string;
  signature_placement?: string;
  is_active?: boolean;
  is_default?: boolean;
};
export type InvoiceTemplateUpdate = {
  name?: string | null;
  template_type?: string | null;
  logo_position?: string | null;
  header_style?: string | null;
  footer_style?: string | null;
  signature_placement?: string | null;
  is_active?: boolean | null;
};
export type InwardUntaxed = {
  composition_exempt_nil_inter_paise: number;
  composition_exempt_nil_intra_paise: number;
  non_gst_inter_paise: number;
  non_gst_intra_paise: number;
  unsaid_paise: number;
  unsaid_documents: string[];
};
export type IrnAssessment = {
  verdict: "required" | "not_required" | "not_known";
  supply_in_scope: boolean | null;
  supply_reason: string;
  threshold_paise: number | null;
  threshold_citation: string;
  turnover_paise: number | null;
  turnover_exceeds: boolean | null;
  turnover_unknown: boolean;
  reason: string;
  gaps: string[];
  irp_findings: IrpFinding[];
};
export type IrpFinding = {
  field: string;
  value: string;
  reason: string;
  source: string;
};
export type IssueIn = {
  client_id: string;
  gstin: string;
  period: string;
  dated: string;
  also?: string[];
};
export type IssueRcmDocumentIn = {
  client_id: string;
  kind: string;
  purchase_bill_id?: string | null;
  purchase_payment_id?: string | null;
  document_no?: string | null;
  document_date?: string | null;
  notes?: string | null;
};
export type ItemMeasuresIn = {
  client_id: string;
  name: "weight_kg" | "volume_cbm";
  figures: Record<string, string | null>;
};
export type JournalApprovalIn = {
  approval_required: boolean;
};
export type JournalEntryDetail = {
  id: string;
  client_id: string;
  entry_date: string;
  reference_no: string | null;
  voucher_no: string | null;
  narration: string;
  entry_type: string;
  is_posted: boolean;
  is_reversed: boolean;
  source_type: string | null;
  created_at: string;
  attachments: KeptPaper[];
  lines: JournalLineDetail[];
  total_debit_paise: number;
  total_credit_paise: number;
  status: "posted" | "draft";
  lock_reason: string | null;
  editable: boolean;
};
export type JournalEntryIn = {
  client_id: string;
  entry_date: string;
  reference_no?: string | null;
  narration?: string | null;
  entry_type?: string;
  status?: string;
  attachments?: object[];
  lines: JournalLineIn[];
};
export type JournalEntryUpdateIn = {
  entry_date?: string | null;
  reference_no?: string | null;
  narration?: string | null;
  entry_type?: string | null;
  lines?: JournalLineIn[] | null;
  attachments?: object[] | null;
};
export type JournalLineDetail = {
  id: string;
  account_id: string;
  debit_paise: number;
  credit_paise: number;
  narration: string | null;
  line_order: number | null;
  created_at: string;
  cost_centre_id: string | null;
  customer_id: string | null;
  vendor_id: string | null;
  settles_invoice_id: string | null;
  settles_bill_id: string | null;
  account_name: string | null;
  account_code: string | null;
  party_name?: string | null;
  settles_no?: string | null;
};
export type JournalLineIn = {
  account_id: string;
  debit_paise?: number;
  credit_paise?: number;
  narration?: string | null;
  cost_centre_id?: string | null;
  customer_id?: string | null;
  vendor_id?: string | null;
  settles_invoice_id?: string | null;
  settles_bill_id?: string | null;
};
export type JournalReversalIn = {
  reversal_date: string;
  narration?: string | null;
};
export type KeepIn = {
  name: string;
  url?: string | null;
  document_id?: string | null;
};
export type KeptCustomer = {
  customer_id: string;
};
export type KeptPaper = {
  name: string;
  url?: string;
  document_id?: string;
};
export type KnownCurrency = {
  code: string;
  name: string;
  minor_unit: number;
};
export type LandedCostBasisIn = {
  client_id: string;
  basis?: string | null;
  bill_id?: string | null;
};
export type LandedCostIn = {
  cost_centre_id?: string | null;
  client_id: string;
  description: string;
  amount_paise: number;
  expense_account_id?: string | null;
  notes?: string | null;
};
export type LastDayBody = {
  user_id: string;
  client_id: string;
  ends_on: string | null;
};
export type LastNoteAnswer = {
  rate_basis: "document_rate" | "own_day_rate";
  note_no: string;
  note_date: string;
};
export type LateBill = {
  bill_id: string;
  bill_no: string;
  supplier: string;
  invoice_date: string;
  booked_on: string;
  credit_paise: number;
  credit_time_over: boolean;
  credit_until: string | null;
};
export type LateFeeRefused = {
  refused: true;
  code: string;
  return_type: string;
  financial_year: string;
  days: number;
  reason: string;
};
export type LateFeeWorked = {
  return_type: string;
  financial_year: string;
  days: number;
  is_nil_return: boolean;
  fee_paise: number;
  capped: boolean;
  cap_paise: number;
  turnover_band_assumed: boolean;
  cap_gap: string | null;
  caveats: string[];
  source: string;
  reliefs: string[];
};
export type LateFilingNotAsked = {
  available: false;
  reason: string;
};
export type LateFilingWorked = {
  available: true;
  due_date: string;
  filed_on: string;
  days_late: number;
  interest_by_head: LateInterest[];
  interest_total_paise: number | null;
  interest_gap: string | null;
  late_fee: LateFeeWorked | LateFeeRefused;
  caveats: string[];
};
export type LateInterest = {
  head: "igst" | "cgst" | "sgst" | "cess";
  section: string;
  base_paise: number;
  rate_bps: number;
  days: number;
  interest_paise: number;
  basis: string;
  caveats: string[];
  steps: InterestStep[];
};
export type LateInterestDraftIn = {
  client_id: string;
  customer_id: string;
  as_of_date?: string | null;
  invoice_ids?: string[] | null;
  document: "invoice" | "debit_note";
};
export type LateInterestTermsIn = {
  client_id: string;
  customer_id: string;
  rate_bps?: number | null;
  grace_days?: number;
  basis?: string;
};
export type LeadConvertIn = {
  client_id?: string | null;
  name?: string | null;
  company_name?: string | null;
  email?: string | null;
  phone?: string | null;
  pan?: string | null;
  gstin?: string | null;
  entity_type?: string | null;
  create_onboarding?: boolean;
};
export type LeadIn = {
  company_name: string;
  contact_name?: string | null;
  email?: string | null;
  phone?: string | null;
  source?: string | null;
  stage?: string;
  estimated_value_paise?: number;
  assigned_to?: string | null;
  expected_close_date?: string | null;
  notes?: string | null;
};
export type LeadUpdateIn = {
  company_name?: string | null;
  contact_name?: string | null;
  email?: string | null;
  phone?: string | null;
  source?: string | null;
  stage?: string | null;
  estimated_value_paise?: number | null;
  assigned_to?: string | null;
  expected_close_date?: string | null;
  notes?: string | null;
};
export type LeaveAskedIn = {
  kind_id: string;
  first_day: string;
  last_day: string;
  from_midday?: boolean;
  until_midday?: boolean;
  reason?: string | null;
};
export type LeaveBalanceIn = {
  employee_id: string;
  year: number;
  casual_leave_balance?: number | null;
  sick_leave_balance?: number | null;
  earned_leave_balance?: number | null;
};
export type LeaveCancelIn = {
  client_id: string;
  note?: string | null;
};
export type LeaveDecisionIn = {
  client_id: string;
  approve: boolean;
  unpaid_days?: number | string | null;
  note?: string | null;
};
export type LeaveKindIn = {
  client_id: string;
  name: string;
  counts_as: "casual" | "sick" | "earned" | "other" | "unpaid";
  gives: "none" | "year" | "month" | "work";
  days?: number | string | null;
  work_days?: number | null;
  needs_days?: number | null;
  carries: boolean;
  carry_most?: number | string | null;
  half_days: boolean;
  holidays_inside_count: boolean;
  counts_as_worked: boolean;
  paid_on_leaving: boolean;
  from_year: number;
  is_active?: boolean;
};
export type LeaveOpeningIn = {
  client_id: string;
  kind_id: string;
  year: number;
  days?: number | string | null;
};
export type LeaveRecordedIn = {
  kind_id: string;
  first_day: string;
  last_day: string;
  from_midday?: boolean;
  until_midday?: boolean;
  reason?: string | null;
  client_id: string;
  employee_id: string;
  approve?: boolean;
  unpaid_days?: number | string | null;
  note?: string | null;
};
export type LeaveSettingsIn = {
  client_id: string;
  weekly_off: number[];
  month_days?: number | null;
};
export type LedgerAccount = {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  start_date: string;
  end_date: string;
  opening_balance_paise: number;
  opening_is_debit: boolean;
  closing_balance_paise: number;
  closing_is_debit: boolean;
  total_debit_paise: number;
  total_credit_paise: number;
  lines: LedgerLine[];
  total_lines?: number;
  limit?: number;
  offset?: number;
  has_foreign_lines?: true;
};
export type LedgerLine = {
  entry_id: string;
  entry_date: string;
  reference_no: string | null;
  voucher_no: string | null;
  narration: string | null;
  debit_paise: number;
  credit_paise: number;
  running_balance_paise: number;
  is_debit: boolean;
  source_type: string | null;
  source_id: string | null;
  txn_currency?: string;
  txn_debit_minor?: number;
  txn_credit_minor?: number;
  exchange_rate?: string;
};
export type LedgerUseIn = {
  key: string;
  account_id: string;
};
export type LeftOut = {
  value: string;
  label: string;
};
export type LinkChallanPaymentRequest = {
  journal_entry_id: string;
};
export type LinkRequest = {
  email: string;
  firm_name: string;
  full_name: string;
};
export type LlpForm11AnswersIn = {
  partner_figures?: Record<string, PartnerFigures>;
  penalties?: PenaltyRow[];
  compounding?: CompoundingRow[];
};
export type LlpForm8AnswersIn = {
  account_lines?: Record<string, string>;
  turnover?: TurnoverByKind;
  turnover_before?: TurnoverByKind;
  able_to_pay?: boolean | null;
  charges_filed?: boolean | null;
  has_contingent?: boolean | null;
  contingent?: ContingentLiability[];
  to_partners_paise?: number | null;
  to_partners_before_paise?: number | null;
};
export type LlpPartnerIn = {
  kind: "individual" | "body_corporate";
  body_type?: "llp" | "company" | "foreign_llp" | "foreign_company" | "llp_outside_india" | "company_outside_india" | null;
  name: string;
  designated: boolean;
  identifier_kind?: "DPIN" | "PAN" | "PASSPORT" | "CIN" | "FCRN" | "LLPIN" | "FLLPIN" | "OTHER" | null;
  identifier?: string | null;
  address?: string | null;
  country?: string | null;
  nominee_name?: string | null;
  nominee_identifier?: string | null;
  nominee_designation?: string | null;
  appointed_on?: string | null;
  ceased_on?: string | null;
  designation_changed_on?: string | null;
  previous_designation?: string | null;
  previous_name?: string | null;
  obligation_paise?: number | null;
  received_paise?: number | null;
  resident_in_india?: boolean | null;
  llps_count?: number | null;
  companies_count?: number | null;
  notes?: string | null;
};
export type LlpinIn = {
  llpin?: string | null;
};
export type LoginEventBody = {
  event: string;
};
export type LowerDeductionCertificateRequest = {
  client_id: string;
  vendor_id: string;
  section: string;
  certificate_no: string;
  rate_bps: number;
  valid_from: string;
  valid_to: string;
  ceiling_paise: number;
  notes?: string | null;
};
export type LwfAmountsIn = {
  state: string;
  effective_from: string;
  employee_paise: number;
  employer_paise: number;
  count_months: number[];
  pay_by_months: number;
  pay_by_day: number;
  establishment: string;
  from_people: number;
  leaves_out?: ("manager" | "supervisor" | "apprentice" | "other_work")[];
  notification_reference: string;
  notification_date: string;
  note?: string | null;
};
export type LwfRegistrationIn = {
  client_id: string;
  state: string;
  reached: boolean;
  since?: string | null;
  number?: string | null;
};
export type ManualEntryCreate = {
  task_id?: string | null;
  client_id?: string | null;
  engagement_id?: string | null;
  description?: string | null;
  started_at: string;
  ended_at?: string | null;
  duration_minutes?: number | null;
  is_billable: boolean;
  hourly_rate_paise?: number | null;
  billable_rate_paise?: number | null;
};
export type ManualLineRequest = {
  client_id: string;
  upload_id: string;
  transaction_type: string;
  payer: string;
  amount_paise: number;
  tds_deducted_paise?: number;
  information_label?: string | null;
};
export type MappedIPsIn = {
  mapped_ips?: string;
};
export type MarkFiledBody = {
  acknowledgement_no?: string | null;
  filed_date?: string | null;
};
export type MarkFiledIn = {
  filed_date: string;
  arn?: string | null;
};
export type MarkIn = {
  ids: string[];
  checked: boolean;
};
export type MarkThreadReadBody = {
  client_id: string;
};
export type MatCreditIn = {
  amount_paise: number;
  last_tax_year: string;
};
export type MatchIn = {
  matched_entity_type: string;
  matched_entity_id: string;
  category?: string | null;
};
export type MatchingRuleIn = {
  client_id: string;
  rule_name: string;
  description_pattern?: string | null;
  amount_min_paise?: number | null;
  amount_max_paise?: number | null;
  txn_type: string;
  priority?: number;
  match_field?: string;
  match_operator?: string;
  description_patterns?: string[] | null;
  suggested_account_id?: string | null;
  suggested_category?: string | null;
  suggested_narration?: string | null;
  suggested_gst_rate_bps?: number | null;
  suggested_is_interstate?: boolean | null;
  payee_type?: string | null;
  payee_id?: string | null;
  flags_tds_decision?: boolean | null;
  is_active?: boolean;
};
export type MatchingRuleUpdateIn = {
  rule_name?: string | null;
  description_pattern?: string | null;
  amount_min_paise?: number | null;
  amount_max_paise?: number | null;
  txn_type?: string | null;
  priority?: number | null;
  match_field?: string | null;
  match_operator?: string | null;
  description_patterns?: string[] | null;
  suggested_account_id?: string | null;
  suggested_category?: string | null;
  suggested_narration?: string | null;
  suggested_gst_rate_bps?: number | null;
  suggested_is_interstate?: boolean | null;
  payee_type?: string | null;
  payee_id?: string | null;
  flags_tds_decision?: boolean | null;
  is_active?: boolean | null;
  is_trusted?: boolean | null;
};
export type McaReferencesIn = {
  text: string;
  financial_year: string;
};
export type MemberIn = {
  client_id: string;
  name: string;
  kind: "subsidiary" | "branch" | "associate" | "joint_venture";
  member_client_id?: string | null;
  country: string;
  currency: string;
  operation?: "integral" | "non_integral" | null;
  holding_bps: number;
  holding_changes?: HoldingChangeIn[];
  voting_bps?: number | null;
  control_nature?: string | null;
  control_from: string;
  control_to?: string | null;
  investment_account_id?: string | null;
  investment_paise?: number | null;
  capital_at_control?: number;
  reserves_at_control?: number;
  preference_at_control?: number;
  rate_at_control?: string | null;
  minority_bears_losses: boolean;
  left_out?: "temporary" | "restricted" | null;
  left_out_reason?: string | null;
};
export type MemberInTheYear = {
  id: string;
  name: string;
  kind: string;
  country: string;
  currency: string;
  operation: string | null;
  holding_bps: number;
  voting_bps: number | null;
  control_nature: string | null;
  control_from: string;
  control_to: string | null;
  left_out: boolean;
  price: "paid" | "got" | null;
  goodwill_paise: number | null;
  capital_reserve_paise: number | null;
  minority_paise: number | null;
  minority_profit_paise: number | null;
  stands_at_paise: number | null;
  profit_share_paise: number | null;
  earned_since_control_paise: number | null;
  translation_reserve_paise: number | null;
};
export type MemberLeftOut = {
  id: string;
  name: string;
  ground: string;
  reason: string;
};
export type MemberYear = {
  id: string;
  firm_id: string;
  client_id: string;
  member_id: string;
  financial_year: string;
  closing_rate: number | string | null;
  average_rate: number | string | null;
  rate_source: string | null;
  statement: StatedStatement | null;
  statement_to: string | null;
  brought_forward_paise: number | null;
  other_movement_paise: number | null;
  stated_figures: Record<string, number>;
  preference_amount: number;
  preference_dividend: number;
  absorbed_before_paise: number | null;
  policy_note: string | null;
  cash_flow: StatedCash | null;
  consideration_paise: number | null;
  consideration_cash_paise: number | null;
  updated_by: string | null;
  updated_at: string;
};
export type MemberYearIn = {
  client_id: string;
  financial_year: string;
  closing_rate?: string | null;
  average_rate?: string | null;
  rate_source?: string | null;
  statement?: StatementIn | null;
  statement_to?: string | null;
  brought_forward_paise?: number | null;
  other_movement_paise?: number | null;
  stated_figures?: Record<string, number>;
  preference_amount?: number;
  preference_dividend?: number;
  absorbed_before_paise?: number | null;
  policy_note?: string | null;
  cash_flow?: CashFlowIn | null;
  consideration_paise?: number | null;
  consideration_cash_paise?: number | null;
};
export type MessageIn = {
  content: string;
  context_type?: "global" | "client" | "compliance" | "workflow" | null;
  context_id?: string | null;
};
export type MintEmployeeActivationSessionBody = {
  token: string;
};
export type MissingDocument = {
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  cess_paise: number;
  kind: "invoice" | "note";
  doc_no: string;
  doc_date: string;
  section: string;
  inv_typ?: string;
  counterparty: string;
  declare_in: string;
};
export type MissingDocuments = {
  count: number;
  documents: MissingDocument[];
  truncated: boolean;
};
export type MonthSummaryIn = {
  points?: string[];
  note?: string | null;
};
export type MovementIn = {
  moved_on: string;
  from_location: string | null;
  from_custodian: string | null;
  to_location?: string | null;
  to_custodian?: string | null;
  note?: string | null;
};
export type MyProfileBody = {
  full_name: string;
};
export type NearDuplicateProbeIn = {
  client_id: string;
  vendor_id: string;
  bill_no?: string | null;
  bill_date?: string | null;
  total_paise?: number;
};
export type NoDeductionDeclarationIn = {
  client_id: string;
  vendor_id?: string | null;
  declarant_name: string;
  declarant_pan: string;
  form: "15G" | "15H" | "121" | "TRANSPORTER";
  financial_year: string;
  received_on: string;
  manner: "paper" | "electronic";
  identification_number?: string | null;
  income_nature?: string | null;
  declared_amount_paise?: number | null;
  aggregate_income_paise?: number | null;
  estimated_total_income_paise?: number | null;
  aged_sixty_or_more?: boolean | null;
  exemption_regime?: "old" | "new" | null;
  copy_delivered_on?: string | null;
  tds_return_id?: string | null;
  note?: string | null;
};
export type NonResidentPayee = {
  name: string;
  pan_state: "valid" | "missing" | "inoperative";
  pan?: string | null;
  email?: string | null;
  phone?: string | null;
  certificate_no?: string | null;
  certificate_rate_bps?: number | null;
  share_bps?: number;
  paid_paise: number;
  previous_paise?: number | null;
  previous_base_paise?: number | null;
  status_code?: "01" | "02" | "03" | "04" | "05" | "06" | "07" | "08" | "09" | "10" | null;
  address?: string | null;
  residency_certificate_no?: string | null;
  tax_id_abroad?: string | null;
  opted_out?: boolean | null;
  gains?: "long_term" | "short_term" | null;
  taxable_paise?: number | null;
  rate_bps?: number | null;
  payer_certificate_no?: string | null;
  form_145_acknowledgement?: string | null;
};
export type NonResidentStatement = {
  event_on: string;
  deducted_on?: string | null;
  kind: "property_non_resident";
  facts: PropertyFacts;
  payees: NonResidentPayee[];
};
export type NotBilledAnswerIn = {
  key: string;
  rate_paise?: number | null;
  account_id?: string | null;
};
export type NotDueIn = {
  client_id: string;
  gstin: string;
  purchase_bill_ids: string[];
  reason: "contract_within_the_limit" | "between_public_bodies" | "both_public_sector_undertakings" | "not_metal_scrap" | "reverse_charge" | "other";
  note?: string | null;
};
export type NoteCurrencyQuestion = {
  currency: string;
  minor_unit: number;
  exchange_rate: string;
  document_no: string;
  document_open_minor: number;
  document_left_to_take_back_minor: number | null;
  note_date: string;
  rate_of_the_day: RateOfTheDay | null;
  question: string;
  choices: NoteRateChoice[];
  standard: ParagraphOfTheStandard[];
  last_answer: LastNoteAnswer | null;
  no_rate_on_record: string | null;
};
export type NoteRateChoice = {
  rate_basis: "document_rate" | "own_day_rate";
  label: string;
  effect: string;
};
export type NoteUpdateIn = {
  title?: string | null;
  content?: string | null;
  note_data?: object | null;
};
export type NotificationCreate = {
  type: string;
  title: string;
  body: string;
  severity?: string;
  user_id?: string | null;
  client_id?: string | null;
  action_url?: string | null;
  metadata?: object | null;
};
export type NrvReviewLineIn = {
  service_catalogue_id: string;
  nrv_per_unit_paise: number;
};
export type NrvReviewPostIn = {
  client_id: string;
  writedown_date: string;
  lines: NrvReviewLineIn[];
  reference_no?: string | null;
  notes?: string | null;
};
export type NrvReviewSheetIn = {
  client_id: string;
  lines?: NrvReviewLineIn[];
};
export type NrvWritedownIn = {
  client_id: string;
  writedown_date: string;
  nrv_per_unit_paise: number;
  reference_no?: string | null;
  notes?: string | null;
};
export type NrvWritedownPreviewIn = {
  client_id: string;
  nrv_per_unit_paise: number;
};
export type ObligationEstimateIn = {
  compliance_type: string;
  estimated_minutes: number;
};
export type OfEachEnterprise = {
  name: string;
  kind: string;
  net_assets_paise: number;
  net_assets_bps: number | null;
  profit_paise: number;
  profit_bps: number | null;
};
export type OnboardingIn = {
  client_id: string;
  notes?: string | null;
};
export type OnboardingStatusIn = {
  status: string;
  notes?: string | null;
};
export type OneTimeEarningIn = {
  employee_id: string;
  kind: string;
  amount_paise?: number | null;
  quantity?: number | string | null;
  rate_paise?: number | null;
  pf_wages: boolean;
  esi_wages: boolean;
  taxable: boolean;
  label?: string | null;
  payment_interval_months?: number | null;
  note?: string | null;
};
export type OneTimeEarningsIn = {
  client_id: string;
  month: string;
  rows: OneTimeEarningIn[];
  cleared_employee_ids?: string[];
};
export type OpeningAssetRowIn = {
  row: number;
  asset_code?: string | null;
  asset_name?: string | null;
  asset_category?: string | null;
  purchase_date?: string | null;
  put_to_use_date?: string | null;
  cost_paise?: number | null;
  accumulated_depreciation_paise?: number | null;
  salvage_value_paise?: number | null;
  depreciation_method?: string | null;
  useful_life_years?: string | null;
  wdv_rate_percent?: string | null;
  it_block_key?: string | null;
  location?: string | null;
  notes?: string | null;
  year_opening_accumulated_paise?: number | null;
  igst_paise?: number | null;
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  credit_taken?: string | null;
};
export type OpeningDocumentBulkIn = {
  client_id: string;
  kind: string;
  rows: OpeningDocumentRowIn[];
  dry_run?: boolean;
};
export type OpeningDocumentIn = {
  client_id: string;
  kind: string;
  party_id: string;
  document_no: string;
  document_date: string;
  due_date?: string | null;
  outstanding_paise: number;
  notes?: string | null;
};
export type OpeningDocumentRowIn = {
  row: number;
  party?: string;
  party_gstin?: string | null;
  document_no?: string;
  document_date?: string;
  due_date?: string | null;
  outstanding_paise?: number | null;
  notes?: string | null;
};
export type OpeningIn = {
  client_id: string;
  period: string;
  gstin?: string | null;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  note?: string | null;
};
export type OpeningPositionIn = {
  employee_id: string;
  first_month_here: string;
  months_paid: number;
  gross_paise: number;
  tds_paise: number;
  pf_employee_paise: number;
  pf_employer_paise: number;
  esi_employee_paise: number;
  esi_employer_paise: number;
  pt_paise: number;
  esi_contributed_earlier_in_period?: boolean | null;
  source_note?: string | null;
};
export type OpeningPositionsImportIn = {
  client_id: string;
  rows: object[];
  dry_run?: boolean;
};
export type OpeningPositionsIn = {
  client_id: string;
  rows: OpeningPositionIn[];
};
export type OpeningRegisterIn = {
  client_id: string;
  as_at: string;
  rows: OpeningAssetRowIn[];
  dry_run?: boolean;
};
export type OperatingReconciliation = {
  net_profit_paise: number;
  non_operating_adjust_paise: number;
  depreciation_addback_paise: number;
  working_capital_change_paise: number;
  other_items_paise: number;
  net_cash_operating_paise: number;
  ties_out: boolean;
};
export type OperatorSupplies = {
  as_operator: TaxedValuePaise;
  through_operator_paise: number;
};
export type OtherEmployerSalaryIn = {
  client_id: string;
  employee_id: string;
  financial_year: string;
  employer_name: string;
  employer_tan?: string | null;
  period_from: string;
  period_to: string;
  salary_paise: number;
  tds_paise: number;
  professional_tax_paise: number;
  furnished_on: string;
  proof_attachments?: object[] | null;
  source_note?: string | null;
};
export type OtherPayerIn = {
  name: string;
  pan?: string | null;
  share_bps: number;
};
export type OutputAgainstLedger = {
  books_paise: number;
  ledger_paise: number;
  difference_paise: number;
  matched: boolean;
  advance_tax_excluded_paise: number;
};
export type OverrideIn = {
  dimension?: string | null;
  override_score: number;
  reason: string;
  expires_at?: string | null;
};
export type PTRegistrationIn = {
  client_id: string;
  state: string;
  ptrc_number?: string | null;
  ptec_number?: string | null;
  note?: string | null;
  return_frequency?: "monthly" | "annual" | null;
  return_frequency_fy?: string | null;
};
export type PTSlabBandIn = {
  from_paise: number;
  to_paise?: number | null;
  amount_paise: number;
  basis: string;
  months?: number[] | null;
};
export type PTSlabSetIn = {
  state: string;
  effective_from: string;
  notification_reference: string;
  notification_date: string;
  bands: PTSlabBandIn[];
  note?: string | null;
};
export type PairBetween = {
  seller: string;
  buyer: string;
  seller_has_it: boolean;
  buyer_has_it: boolean;
  sold_paise: number;
  bought_paise: number;
  owed_to_the_seller_paise: number;
  owed_by_the_buyer_paise: number;
  sold_in_the_group_paise: number;
  owed_in_the_group_paise: number;
  jointly_controlled: string[];
};
export type PapersBehindCredit = {
  to_issue: SelfInvoiceToIssue[];
  not_decided: SelfInvoiceNotDecided[];
  supplier_not_registered: SupplierNotRegistered[];
  rests_on_it: string;
};
export type ParagraphOfTheStandard = {
  paragraph: string;
  words: string;
};
export type ParseRequest = {
  raw_text: string;
};
export type ParseXMLRequest = {
  xml_content: string;
};
export type PartnerFigures = {
  obligation_paise?: number | null;
  received_paise?: number | null;
};
export type PartnerPaymentInput = {
  remuneration_paise?: number;
  is_working_partner: boolean;
  interest_paise?: number;
  interest_rate_bps?: number | null;
};
export type PassEntryIn = {
  gst_rate_bps?: number | null;
  is_interstate?: boolean | null;
  gst_credit_blocked_clause?: string | null;
  gst_place_of_supply?: string | null;
  gst_recipient_class?: string | null;
};
export type PassIn = {
  client_id: string;
  gstin: string;
  source_kind: "bill" | "purchase_return";
  source_id: string;
  dated: string;
};
export type PayHeadFormulaIn = {
  client_id: string;
  formula: string;
  from_month: string;
};
export type PayHeadFormulaTryIn = {
  client_id: string;
  formula: string;
  month: string;
};
export type PayHeadIn = {
  client_id: string;
  name: string;
  side: "earning" | "deduction";
  nature: string;
  pf_wages: boolean;
  esi_wages: boolean;
  taxable: boolean;
  follows_attendance: boolean | null;
  carries_forward: boolean | null;
  is_active?: boolean;
};
export type PayloadGap = {
  kind: string;
  reference_no: string;
  reason: string;
  hsn_sc?: string;
  withheld: boolean;
};
export type PaymentByHead = {
  payable: TaxByHead;
  through_credit: CreditSpent | null;
  cash: CashByHead;
};
export type PayrollDisburseIn = {
  bank_account_id: string;
  payment_date?: string | null;
  payment_reference?: string | null;
};
export type PayrollEnablementIn = {
  client_id: string;
  enabled: boolean;
  note?: string | null;
};
export type PayrollRunIn = {
  client_id: string;
  month: string;
};
export type PayrollSettingsIn = {
  client_id: string;
  inputs_due_day?: number | null;
  note?: string | null;
  employer_pf_in_half_test?: boolean | null;
};
export type PenaltyRow = {
  on: string;
  section: string;
  offence: string;
  penalty: string;
};
export type PeriodAmendmentCounts = {
  amendments: number;
  carry_forward: number;
  needs_decision: number;
};
export type PermissionChangesBody = {
  changes: Record<string, boolean | null>;
};
export type PerquisiteRecordIn = {
  client_id: string;
  fy: string;
  items?: object[];
};
export type PerquisiteValuationIn = {
  client_id: string;
  fy: string;
  salary_for_rule_3_paise?: number | null;
  accommodation: boolean;
  population_lakh?: number | null;
  accommodation_months?: number | null;
  employer_owns_accommodation?: boolean | null;
  actual_lease_rent_paise?: number | null;
  rent_recovered_from_employee_paise?: number;
  motor_car: boolean;
  car_months?: number | null;
  engine_litres?: number | null;
  employer_bears_running_costs?: boolean | null;
  with_driver?: boolean | null;
  car_wholly_official?: boolean | null;
  car_wholly_personal?: boolean | null;
  car_amount_recovered_paise?: number;
  car_running_expenditure_paise?: number | null;
  car_actual_cost_paise?: number | null;
  car_is_electric?: boolean | null;
  loan: boolean;
  loan_maximum_outstanding_paise?: number | null;
  sbi_rate_bps?: number | null;
  loan_interest_charged_paise?: number;
  loan_months?: number | null;
  loan_for_specified_disease?: boolean | null;
  meals_provided?: number;
  cost_per_meal_paise?: number;
  gifts_total_paise?: number;
  gifts_only_the_excess: boolean;
};
export type PfRateIn = {
  client_id: string;
  kind?: string | null;
  first_month?: string | null;
  last_month?: string | null;
};
export type PfTermsIn = {
  client_id: string;
  employee_id: string;
  agreed_wage_paise?: number | null;
  higher_pension_from?: string | null;
  higher_pension_reference?: string | null;
};
export type PickVendorIn = {
  vendor_id: string;
};
export type PinComputationRequest = {
  computation_snapshot_id: string;
};
export type PlaceIn = {
  client_id: string;
  state_code: string;
};
export type PlanIn = {
  client_id: string;
  financial_year: string;
  gross_income_paise?: number;
  ppf_paise?: number;
  elss_paise?: number;
  lic_paise?: number;
  nsc_paise?: number;
  home_loan_principal_paise?: number;
  tuition_fees_paise?: number;
  other_80c_paise?: number;
  hra_paise?: number;
  nps_80ccd_paise?: number;
  health_insurance_80d_paise?: number;
  home_loan_interest_24b_paise?: number;
  other_deductions_paise?: number;
  regime: "old" | "new";
  tax_paise?: number;
};
export type PortalDataRequestIn = {
  kind: "access" | "correction" | "erasure" | "grievance" | "consent_withdrawn" | "nomination";
  about: string;
};
export type PortalFileDocument = {
  kind: "invoice" | "credit_note" | "debit_note" | "self_invoice";
  id: string;
};
export type PortalFileRequest = {
  client_id: string;
  documents: PortalFileDocument[];
};
export type PortalInvitesIn = {
  client_id: string;
  employee_ids: string[];
};
export type PortalMessageBody = {
  body: string;
};
export type PortalStatement = {
  statement: "credit_reclaim" | "reverse_charge";
  name: string;
  where: string;
  adds_label: string;
  uses_label: string;
  source: "recorded" | "carried" | "not_recorded" | "unreadable";
  known: boolean;
  provisional_periods: string[];
  sentence: string;
  opening: TaxHeadPaiseTotal | null;
  adds: TaxHeadPaiseTotal;
  uses: TaxHeadPaiseTotal;
  closing: TaxHeadPaiseTotal | null;
  short_by: TaxHeadPaiseTotal | null;
  recorded_here: boolean;
  note: string | null;
};
export type PostDatedChequeIn = {
  client_id: string;
  direction: "received" | "issued";
  customer_id?: string | null;
  vendor_id?: string | null;
  cheque_no: string;
  cheque_date: string;
  amount_paise: number;
  tds_paise?: number;
  drawee_bank?: string | null;
  bank_account_id?: string | null;
  allocations?: AllocationIn[];
  notes?: string | null;
};
export type PostDatedChequePatchIn = {
  client_id: string;
  cheque_no?: string | null;
  cheque_date?: string | null;
  amount_paise?: number | null;
  tds_paise?: number | null;
  drawee_bank?: string | null;
  bank_account_id?: string | null;
  allocations?: AllocationIn[] | null;
  notes?: string | null;
};
export type PracticeIdentityUpdate = {
  pan?: string | null;
  gstin?: string | null;
  state?: string | null;
  state_code?: string | null;
  entity_type?: EntityType | null;
};
export type PreviewRequest = {
  client_id: string;
  ref?: object;
};
export type PriceListIn = {
  client_id: string;
  name: string;
  description?: string | null;
};
export type PriceListItemIn = {
  client_id: string;
  rate_paise: number;
};
export type PriceListPatchIn = {
  client_id: string;
  name?: string | null;
  description?: string | null;
  is_active?: boolean | null;
};
export type PrintedFiguresIn = {
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  igst_paise?: number | null;
  cess_paise?: number | null;
  total_paise?: number | null;
};
export type ProductionComponentIn = {
  component_item_id: string;
  quantity: number | string;
};
export type ProductionCostIn = {
  account_id: string;
  description: string;
  amount_paise: number;
};
export type ProductionOutputIn = {
  output_item_id: string;
  kind: string;
  quantity: number | string;
  value_paise: number;
  basis: string;
};
export type ProductionRunActionIn = {
  client_id: string;
};
export type ProductionRunIn = {
  client_id: string;
  production_date: string;
  finished_item_id: string;
  quantity_produced: number | string;
  bill_of_materials_id?: string | null;
  notes?: string | null;
  components: ProductionComponentIn[];
  costs?: ProductionCostIn[];
  outputs?: ProductionOutputIn[];
};
export type ProductionRunReverseIn = {
  client_id: string;
  reason: string;
};
export type ProfitLoss = {
  start_date: string;
  end_date: string;
  revenue: ProfitLossSection;
  cost_of_sales: ProfitLossSection;
  gross_profit_paise: number;
  operating_expenses: ProfitLossSection;
  net_profit_paise: number;
  basis?: "cash";
};
export type ProfitLossLine = {
  account_id: string;
  account_name: string;
  account_code: string;
  account_type: string;
  account_subtype: string | null;
  schedule_iii_mapping: string | null;
  schedule_iii_caption: string | null;
  schedule_iii_basis: "mapping" | "subtype" | "residual";
  amount_paise: number;
};
export type ProfitLossSection = {
  label: string;
  lines: ProfitLossLine[];
  total_paise: number;
};
export type ProjectIn = {
  client_id: string;
  project_name: string;
  started_on: string;
  project_code?: string | null;
  asset_category?: string | null;
  approved_completion_date?: string | null;
  approved_cost_paise?: number | null;
  expected_completion_date?: string | null;
  notes?: string | null;
};
export type PropertyFacts = {
  client_share_bps?: number;
  other_payers?: OtherPayerIn[];
  property_address?: string | null;
  property_type?: "land" | "building" | "agricultural" | null;
  agreement_date?: string | null;
  registration_date?: string | null;
  stamp_value_paise?: number | null;
  consideration_paise?: number | null;
  mode: "lumpsum" | "first" | "subsequent" | "last";
  previous_acknowledgement?: string | null;
  stamp_method?: "at_the_last" | "in_proportion" | null;
};
export type PropertyIn = {
  client_id: string;
  entity_id?: string | null;
  address: string;
  property_type: string;
  cost_paise: number;
  annual_rent_paise?: number;
  acquisition_date?: string | null;
  notes?: string | null;
};
export type PropertyPayee = {
  name: string;
  pan_state: "valid" | "missing" | "inoperative";
  pan?: string | null;
  email?: string | null;
  phone?: string | null;
  certificate_no?: string | null;
  certificate_rate_bps?: number | null;
  share_bps?: number;
  paid_paise: number;
  previous_paise?: number | null;
  previous_base_paise?: number | null;
};
export type PropertyStatement = {
  event_on: string;
  deducted_on?: string | null;
  kind: "property";
  facts: PropertyFacts;
  payees: PropertyPayee[];
};
export type ProposalBillingIn = {
  service_id: string;
  sac_code: string;
  gst_rate: number;
};
export type ProposalIn = {
  options?: ProposalOptionIn[];
  how_often?: "one_time" | "monthly" | "quarterly" | "annual" | null;
  letter_template_id?: string | null;
  billing?: ProposalBillingIn | null;
  lead_id?: string | null;
  client_id?: string | null;
  title: string;
  description?: string | null;
  total_value_paise?: number;
  valid_until?: string | null;
  valid_days?: number | null;
  status?: string;
};
export type ProposalLinkIn = {
  email_to?: string | null;
};
export type ProposalOptionIn = {
  name: string;
  detail?: string | null;
  fee_paise: number;
  how_often: "one_time" | "monthly" | "quarterly" | "annual";
};
export type ProposalStatusIn = {
  status: string;
  notes?: string | null;
  option_id?: string | null;
};
export type ProvisionIn = {
  basis: "actuary" | "formula" | "not_provided";
  obligation_paise?: number | null;
  fund_paise?: number;
  valued_by?: string | null;
  valued_on?: string | null;
  reason?: string | null;
};
export type PurchaseBillDetail = {
  ai_extraction_data: unknown;
  bill_date: string;
  bill_no: string | null;
  cancelled_at: string | null;
  cess_paise: number;
  cgst_paise: number;
  client_id: string;
  created_at: string;
  credit_days: number | null;
  credit_note_paise: number;
  credit_note_txn: number;
  debited_paise: number;
  debited_txn: number;
  deleted_at: string | null;
  disallowed_43b_h_paise: number | null;
  document_url: string | null;
  due_date: string | null;
  exchange_rate: number;
  firm_id: string;
  form_15ca_ack_no: string | null;
  form_15ca_filed_on: string | null;
  form_15cb_udin: string | null;
  id: string;
  igst_paise: number;
  ineligible_itc_cess_paise: number;
  ineligible_itc_cgst_paise: number;
  ineligible_itc_igst_paise: number;
  ineligible_itc_sgst_paise: number;
  is_ai_extracted: boolean;
  is_disputed: boolean;
  is_interstate: boolean;
  is_opening: boolean;
  is_reverse_charge: boolean;
  journal_entry_id: string | null;
  landed_cost_basis: string | null;
  net_payable_paise: number;
  notes: string | null;
  opening_day_paise: number | null;
  our_reference: string | null;
  outstanding_paise: number | null;
  paid_paise: number;
  paid_txn: number;
  purchase_order_id: string | null;
  rate_date: string | null;
  rate_overridden: boolean;
  rate_selected_by: string | null;
  rate_source: string | null;
  rate_type: string;
  received_at: string | null;
  recurring_occurrence: string | null;
  recurring_template_id: string | null;
  registration_gstin: string | null;
  rent_month_count: number | null;
  rent_month_from: string | null;
  round_off_paise: number;
  sgst_paise: number;
  source_bills: unknown;
  source_key: string | null;
  supplier_invoice_date: string | null;
  tax_as_printed: boolean;
  taxable_amount_paise: number;
  tds_advance_adjusted_paise: number;
  tds_advance_adjusted_txn: number | null;
  tds_basis: string | null;
  tds_by_month: unknown;
  tds_certificate_no: string | null;
  tds_cess_paise: number;
  tds_exchange_rate: number | null;
  tds_exchange_rate_date: string | null;
  tds_nature_of_income: string | null;
  tds_paise: number;
  tds_rate_bps: number;
  tds_section: string | null;
  tds_surcharge_paise: number;
  total_gst_paise: number;
  total_paise: number;
  txn_currency: string;
  txn_net_payable: number | null;
  txn_outstanding: number | null;
  txn_taxable: number | null;
  txn_total: number | null;
  txn_total_gst: number | null;
  updated_at: string;
  vendor_id: string;
  status: "draft" | "received" | "partially_paid" | "paid" | "cancelled";
  lines: PurchaseBillLineRow[];
  cess_notice: string | null;
  minor_unit?: number | null;
};
export type PurchaseBillIn = {
  client_id: string;
  vendor_id: string;
  bill_date: string;
  supplier_invoice_date?: string | null;
  due_date?: string | null;
  credit_days?: number | null;
  bill_no?: string | null;
  our_reference?: string | null;
  lines: PurchaseBillLineIn[];
  notes?: string | null;
  is_inter_state?: boolean;
  is_reverse_charge: boolean;
  currency?: string | null;
  exchange_rate?: number | string | null;
  document_url?: string | null;
  form_15ca_ack_no?: string | null;
  form_15ca_filed_on?: string | null;
  form_15cb_udin?: string | null;
  registration_gstin?: string | null;
  rent_month_from?: string | null;
  rent_month_count?: number | null;
  tds_exchange_rate?: number | string | null;
  tds_exchange_rate_date?: string | null;
  printed?: PrintedFiguresIn | null;
};
export type PurchaseBillLineIn = {
  cost_centre_id?: string | null;
  description: string;
  hsn_sac?: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  printed_value_paise?: number | null;
  gst_rate_percent: number;
  expense_account_id?: string | null;
  service_catalogue_id?: string | null;
  itc_eligible: boolean;
  blocked_credit_reason?: string | null;
  untaxed_kind?: string | null;
  purchase_order_line_id?: string | null;
  cess_rate_bps?: number | null;
  cess_specific_paise_per_unit?: number | null;
};
export type PurchaseBillLineRow = {
  bill_id: string;
  blocked_credit_reason: string | null;
  cess_paise: number;
  cess_rate_bps: number;
  cess_specific_paise_per_unit: number;
  cgst_paise: number;
  description: string;
  expense_account_id: string | null;
  gst_rate_bps: number;
  hsn_sac: string | null;
  id: string;
  igst_paise: number;
  itc_eligible: boolean;
  line_total_paise: number;
  purchase_order_line_id: string | null;
  quantity: number;
  rate_paise: number;
  service_catalogue_id: string | null;
  sgst_paise: number;
  sort_order: number;
  taxable_amount_paise: number;
  unit: string | null;
  untaxed_kind: string | null;
  charge_kind?: "freight" | "packing" | "insurance" | "other" | null;
  cost_centre_id: string | null;
};
export type PurchaseBillRow = {
  ai_extraction_data: unknown;
  bill_date: string;
  bill_no: string | null;
  cancelled_at: string | null;
  cess_paise: number;
  cgst_paise: number;
  client_id: string;
  created_at: string;
  credit_days: number | null;
  credit_note_paise: number;
  credit_note_txn: number;
  debited_paise: number;
  debited_txn: number;
  deleted_at: string | null;
  disallowed_43b_h_paise: number | null;
  document_url: string | null;
  due_date: string | null;
  exchange_rate: number;
  firm_id: string;
  form_15ca_ack_no: string | null;
  form_15ca_filed_on: string | null;
  form_15cb_udin: string | null;
  id: string;
  igst_paise: number;
  ineligible_itc_cess_paise: number;
  ineligible_itc_cgst_paise: number;
  ineligible_itc_igst_paise: number;
  ineligible_itc_sgst_paise: number;
  is_ai_extracted: boolean;
  is_disputed: boolean;
  is_interstate: boolean;
  is_opening: boolean;
  is_reverse_charge: boolean;
  journal_entry_id: string | null;
  landed_cost_basis: string | null;
  net_payable_paise: number;
  notes: string | null;
  opening_day_paise: number | null;
  our_reference: string | null;
  outstanding_paise: number | null;
  paid_paise: number;
  paid_txn: number;
  purchase_order_id: string | null;
  rate_date: string | null;
  rate_overridden: boolean;
  rate_selected_by: string | null;
  rate_source: string | null;
  rate_type: string;
  received_at: string | null;
  recurring_occurrence: string | null;
  recurring_template_id: string | null;
  registration_gstin: string | null;
  rent_month_count: number | null;
  rent_month_from: string | null;
  round_off_paise: number;
  sgst_paise: number;
  source_bills: unknown;
  source_key: string | null;
  supplier_invoice_date: string | null;
  tax_as_printed: boolean;
  taxable_amount_paise: number;
  tds_advance_adjusted_paise: number;
  tds_advance_adjusted_txn: number | null;
  tds_basis: string | null;
  tds_by_month: unknown;
  tds_certificate_no: string | null;
  tds_cess_paise: number;
  tds_exchange_rate: number | null;
  tds_exchange_rate_date: string | null;
  tds_nature_of_income: string | null;
  tds_paise: number;
  tds_rate_bps: number;
  tds_section: string | null;
  tds_surcharge_paise: number;
  total_gst_paise: number;
  total_paise: number;
  txn_currency: string;
  txn_net_payable: number | null;
  txn_outstanding: number | null;
  txn_taxable: number | null;
  txn_total: number | null;
  txn_total_gst: number | null;
  updated_at: string;
  vendor_id: string;
  status: "draft" | "received" | "partially_paid" | "paid" | "cancelled";
};
export type PurchaseBillUpdateIn = {
  bill_date?: string | null;
  supplier_invoice_date?: string | null;
  due_date?: string | null;
  credit_days?: number | null;
  bill_no?: string | null;
  our_reference?: string | null;
  lines?: PurchaseBillLineIn[] | null;
  printed?: PrintedFiguresIn | null;
  notes?: string | null;
  is_inter_state?: boolean | null;
  document_url?: string | null;
  is_reverse_charge?: boolean | null;
  form_15ca_ack_no?: string | null;
  form_15ca_filed_on?: string | null;
  form_15cb_udin?: string | null;
  line_units?: Record<string, string> | null;
  line_untaxed_kinds?: Record<string, string | null> | null;
  registration_gstin?: string | null;
  rent_month_from?: string | null;
  rent_month_count?: number | null;
  tds_exchange_rate?: number | string | null;
  tds_exchange_rate_date?: string | null;
};
export type PurchaseCreditNoteIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  client_id: string;
  vendor_id: string;
  credit_note_date: string;
  lines: PurchaseNoteLineIn[];
  purchase_bill_id?: string | null;
  reason?: string | null;
  is_interstate?: boolean | null;
  is_reverse_charge: boolean;
  notes?: string | null;
  document_url?: string | null;
  registration_gstin?: string | null;
};
export type PurchaseCreditNoteUpdateIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  vendor_id?: string | null;
  credit_note_date?: string | null;
  purchase_bill_id?: string | null;
  reason?: string | null;
  is_interstate?: boolean | null;
  is_reverse_charge?: boolean | null;
  lines?: PurchaseNoteLineIn[] | null;
  notes?: string | null;
  document_url?: string | null;
  registration_gstin?: string | null;
};
export type PurchaseNoteLineIn = {
  description: string;
  hsn_sac?: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_percent: number;
  is_service?: boolean | null;
  service_catalogue_id?: string | null;
  cess_rate_bps?: number | null;
  cess_specific_paise_per_unit?: number | null;
  cost_centre_id?: string | null;
  itc_eligible: boolean;
  blocked_credit_reason?: string | null;
};
export type PurchaseOrderIn = {
  client_id: string;
  vendor_id: string;
  document_no: string;
  document_date: string;
  expected_date?: string | null;
  vendor_name?: string | null;
  vendor_gstin?: string | null;
  place_of_supply?: string | null;
  is_inter_state?: boolean | null;
  currency?: string | null;
  notes?: string | null;
  lines?: unknown[];
};
export type PurchaseOrderUpdateIn = {
  document_no?: string | null;
  document_date?: string | null;
  expected_date?: string | null;
  status?: string | null;
  vendor_name?: string | null;
  vendor_gstin?: string | null;
  place_of_supply?: string | null;
  is_inter_state?: boolean | null;
  notes?: string | null;
  lines?: unknown[] | null;
};
export type PurchasePaymentAllocationIn = {
  purchase_bill_id: string;
  allocated_paise: number;
};
export type PurchasePaymentAllocationsUpdateIn = {
  allocations: PurchasePaymentAllocationIn[];
};
export type PurchasePaymentIn = {
  client_id: string;
  vendor_id: string;
  payment_date: string;
  amount_paise: number;
  purchase_bill_id?: string | null;
  payment_mode: string;
  bank_account_id?: string | null;
  reference_no?: string | null;
  notes?: string | null;
  currency?: string | null;
  exchange_rate?: number | string | null;
  tds_exchange_rate?: number | string | null;
  tds_exchange_rate_date?: string | null;
  allocations?: PurchasePaymentAllocationIn[] | null;
  discount_paise?: number;
};
export type PurchasePaymentRow = {
  amount_paise: number;
  bank_account_id: string | null;
  cheque_return_reason: string | null;
  cheque_returned_on: string | null;
  client_id: string;
  created_at: string;
  discount_paise: number;
  exchange_rate: number;
  firm_id: string;
  id: string;
  is_reversed: boolean;
  journal_entry_id: string | null;
  notes: string | null;
  payment_date: string;
  payment_mode: string;
  payment_no: string;
  purchase_bill_id: string | null;
  rate_date: string | null;
  rate_overridden: boolean;
  rate_selected_by: string | null;
  rate_source: string | null;
  rate_type: string;
  reference_no: string | null;
  refunded_paise: number;
  refunded_txn: number;
  tds_base_paise: number;
  tds_base_txn: number | null;
  tds_basis: string | null;
  tds_certificate_no: string | null;
  tds_cess_paise: number;
  tds_exchange_rate: number | null;
  tds_exchange_rate_date: string | null;
  tds_nature_of_income: string | null;
  tds_paise: number;
  tds_rate_bps: number | null;
  tds_section: string | null;
  tds_surcharge_paise: number;
  txn_amount: number | null;
  txn_currency: string;
  unallocated_paise: number;
  updated_at: string;
  vendor_id: string;
  attachments: KeptPaper[];
  vendors?: SupplierName | null;
  posting_account_notice: string | null;
  allocated_to_bill_paise?: number;
};
export type PurgeNameBody = {
  firm_name: string;
};
export type PutRightIn = {
  client_id: string;
  gstin: string;
  period: string;
  source_id: string;
  to_all: boolean;
  recipients?: string[];
  dated?: string | null;
};
export type QuarterLessFurnished = {
  months: FurnishedMonth[];
  left_out: FurnishedDocument[];
  changed_since: ChangedSinceFurnished[];
  taxable_left_out_paise: number;
  tax_left_out_paise: number;
  taxable_in_file_paise: number;
  tax_in_file_paise: number;
};
export type QuestionListIn = {
  name: string;
  purpose?: "itr" | "gst" | "other";
  about?: string | null;
  questions: object[];
};
export type QueuedJournal = {
  id: string;
  entry_date: string;
  reference_no: string | null;
  voucher_no: string | null;
  narration: string | null;
  entry_type: string | null;
  source_type: string | null;
  source_id: string | null;
  created_by: string | null;
  created_at: string | null;
  is_posted: boolean;
  posted_at: string | null;
  posted_by: string | null;
  total_debit_paise: number;
  total_credit_paise: number;
  line_count: number;
};
export type QuotationIn = {
  document_no: string;
  document_date: string;
  customer_name?: string | null;
  customer_gstin?: string | null;
  place_of_supply?: string | null;
  supply_state_code?: string | null;
  is_inter_state?: boolean | null;
  currency?: string | null;
  notes?: string | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  client_id: string;
  customer_id: string;
  kind?: string;
  valid_until?: string | null;
  lines?: unknown[];
};
export type QuotationUpdateIn = {
  document_no?: string | null;
  document_date?: string | null;
  valid_until?: string | null;
  status?: string | null;
  customer_name?: string | null;
  customer_gstin?: string | null;
  place_of_supply?: string | null;
  supply_state_code?: string | null;
  is_inter_state?: boolean | null;
  notes?: string | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  lines?: unknown[] | null;
};
export type RateOfTheDay = {
  rate: string;
  source: string;
};
export type RateWiseLineIn = {
  client_id: string;
  reconciliation_id: string;
  table_ref: string;
  rate_description: string;
  taxable_value_paise?: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  line_order?: number;
};
export type RatioExplanationIn = {
  client_id: string;
  fy: string;
  ratio_key: string;
  explanation?: string | null;
};
export type RatioInputsIn = {
  client_id: string;
  fy: string;
  principal_repaid_paise?: number | null;
};
export type ReceiptAllocationIn = {
  sales_invoice_id: string;
  allocated_paise: number;
};
export type ReceiptAllocationsUpdateIn = {
  allocations: ReceiptAllocationIn[];
};
export type ReceiptIn = {
  client_id: string;
  customer_id: string;
  receipt_date: string;
  amount_paise: number;
  tds_paise?: number;
  tds_txn?: number;
  writeoff_paise?: number;
  writeoff_kind?: "bad_debt" | "discount" | null;
  payment_mode: string;
  bank_account_id?: string | null;
  reference_no?: string | null;
  notes?: string | null;
  allocations?: ReceiptAllocationIn[];
  currency?: string | null;
  exchange_rate?: number | string | null;
  gst_rate_bps?: number | null;
  place_of_supply?: string | null;
  is_interstate?: boolean | null;
  registration_gstin?: string | null;
};
export type ReceiptRow = {
  allocated_paise: number;
  amount_paise: number;
  bank_account_id: string | null;
  cheque_return_reason: string | null;
  cheque_returned_on: string | null;
  client_id: string;
  created_at: string;
  customer_id: string;
  exchange_rate: number;
  firm_id: string;
  gst_rate_bps: number | null;
  id: string;
  is_interstate: boolean | null;
  is_reversed: boolean;
  journal_entry_id: string | null;
  notes: string | null;
  payment_mode: string;
  place_of_supply: string | null;
  rate_date: string | null;
  rate_overridden: boolean;
  rate_selected_by: string | null;
  rate_source: string | null;
  rate_type: string;
  receipt_date: string;
  receipt_no: string;
  reference_no: string | null;
  refunded_paise: number;
  refunded_txn: number;
  registration_gstin: string | null;
  tds_paise: number;
  txn_amount: number | null;
  txn_currency: string;
  unallocated_paise: number;
  updated_at: string;
  writeoff_kind: string | null;
  writeoff_paise: number;
  attachments: KeptPaper[];
  posting_account_notice: string | null;
};
export type ReceivedIn = {
  client_id: string;
  gstin: string;
  isd_gstin: string;
  kind: "invoice" | "credit_note";
  document_no: string;
  document_date: string;
  period: string;
  eligible?: Record<string, number>;
  ineligible?: Record<string, number>;
};
export type RecipientIn = {
  recipient_email: string;
  resend?: boolean;
  force?: boolean;
};
export type RecipientYearIn = {
  client_id: string;
  recipient: string;
  place?: string | null;
  financial_year: string;
  turnover_paise?: number | null;
  quarters?: (number | null)[];
  operating: boolean;
};
export type ReclassifiedDocument = {
  doc_no: string;
  kind: "invoice" | "note";
  counterparty: string;
  doc_date: string;
  filed: DocumentHeads;
  books: DocumentHeads;
  delta: DocumentHeads;
  books_entry: Record<string, unknown>;
  books_group: string;
  declare_in: string;
  filed_section: string;
  books_section: string;
  filed_inv_typ: string;
  books_inv_typ: string;
};
export type ReclassifiedDocuments = {
  count: number;
  documents: ReclassifiedDocument[];
  truncated: boolean;
};
export type ReconcileItemsIn = {
  transaction_ids: string[];
};
export type ReconciliationAdjustmentIn = {
  adjustments_paise: number;
  reason?: string | null;
};
export type ReconciliationCreateIn = {
  client_id: string;
  bank_account_id: string;
  statement_start_date: string;
  statement_end_date: string;
  opening_balance_paise?: number | null;
  closing_balance_paise?: number;
};
export type ReconciliationIn = {
  client_id: string;
  gstin?: string | null;
  financial_year: string;
  act_name?: string | null;
  turnover_per_audited_fs_paise?: number | null;
  unbilled_revenue_begin_paise?: number | null;
  unadjusted_advances_end_paise?: number | null;
  deemed_supply_paise?: number | null;
  credit_notes_issued_post_fy_paise?: number | null;
  trade_discount_not_permissible_paise?: number | null;
  unbilled_revenue_end_paise?: number | null;
  unadjusted_advances_begin_paise?: number | null;
  credit_notes_in_fs_not_permissible_paise?: number | null;
  sez_dta_adjustment_paise?: number | null;
  composition_period_turnover_paise?: number | null;
  section_15_adjustment_paise?: number | null;
  forex_adjustment_paise?: number | null;
  other_turnover_adjustment_paise?: number | null;
  turnover_after_adjustments_paise?: number | null;
  turnover_reasons?: string[];
  exempt_nil_nongst_turnover_paise?: number | null;
  zero_rated_no_tax_turnover_paise?: number | null;
  reverse_charge_turnover_paise?: number | null;
  ecommerce_9_5_turnover_paise?: number | null;
  taxable_turnover_after_adjustments_paise?: number | null;
  taxable_turnover_reasons?: string[];
  itc_per_audited_fs_paise?: number | null;
  itc_booked_earlier_fy_claimed_this_fy_paise?: number | null;
  itc_booked_this_fy_claimed_later_fy_paise?: number | null;
  itc_reasons?: string[];
  unreconciled_itc_tax_igst_paise?: number | null;
  unreconciled_itc_tax_cgst_paise?: number | null;
  unreconciled_itc_tax_sgst_paise?: number | null;
  unreconciled_itc_tax_cess_paise?: number | null;
  unreconciled_itc_interest_paise?: number | null;
  unreconciled_itc_penalty_paise?: number | null;
  itc_reasons_16?: string[];
  gstr9c_required?: boolean | null;
  gstr9c_furnished_on?: string | null;
  late_fee_paid_igst_paise?: number | null;
  late_fee_paid_cgst_paise?: number | null;
  late_fee_paid_sgst_paise?: number | null;
  turnover_in_state_paise?: number | null;
  notes?: string | null;
};
export type ReconciliationReopenIn = {
  reason: string;
};
export type ReconciliationUpdateIn = {
  opening_balance_paise?: number | null;
  closing_balance_paise?: number | null;
};
export type RecordEWBGeneratedRequest = {
  ewb_number: string;
  ewb_date: string;
  ewb_valid_upto: string;
  provider_response?: object | null;
};
export type RecordIRNRequest = {
  irn: string;
  ack_number: string;
  ack_date: string;
  qr_data?: string | null;
  provider_response?: object | null;
};
export type RecordRequest = {
  client_id: string;
  ref?: object;
  filed_date?: string | null;
};
export type RecordedAssetBlock = {
  assets_remain: boolean | null;
  block_key: string;
  client_id: string;
  created_at: string;
  created_by: string | null;
  financial_year: string;
  firm_id: string;
  id: string;
  itr_schedule_row: string | null;
  notes: string | null;
  opening_wdv_paise: number;
  rate_percent: number;
  updated_at: string;
  transfer_expense_paise: unknown;
};
export type RecoverableAsset = {
  asset_id: string;
  useful_life_years?: number | null;
  salvage_value_paise?: number | null;
  wdv_rate_percent?: number | string | null;
  selling_price_paise?: number | null;
  value_in_use_paise?: number | null;
  goodwill?: boolean | null;
};
export type RecurringBillLineIn = {
  cost_centre_id?: string | null;
  service_catalogue_id: string;
  description: string;
  hsn_sac?: string | null;
  unit?: string | null;
  quantity: number;
  rate_paise: number;
  gst_rate_percent: number;
  is_service?: boolean | null;
  itc_eligible: boolean;
  blocked_credit_reason?: string | null;
  untaxed_kind?: string | null;
  tds_applicable: boolean;
  expense_account_id?: string | null;
};
export type RecurringBillTemplateIn = {
  client_id: string;
  vendor_id: string;
  title: string;
  description?: string | null;
  frequency: string;
  start_date: string;
  end_date?: string | null;
  notes?: string | null;
  is_inter_state?: boolean;
  is_reverse_charge: boolean;
  lines: RecurringBillLineIn[];
};
export type RecurringBillTemplateUpdateIn = {
  vendor_id?: string | null;
  title?: string | null;
  description?: string | null;
  frequency?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  notes?: string | null;
  is_inter_state?: boolean | null;
  is_reverse_charge?: boolean | null;
  lines?: RecurringBillLineIn[] | null;
};
export type RecurringCreate = {
  client_id?: string | null;
  template_id?: string | null;
  assignee_id?: string | null;
  title?: string | null;
  description?: string | null;
  priority?: string;
  frequency: string;
  next_due_date: string;
  is_active?: boolean;
};
export type RecurringLineIn = {
  cost_centre_id?: string | null;
  service_catalogue_id: string;
  description: string;
  hsn_sac?: string | null;
  quantity: number;
  rate_paise: number;
  gst_rate_percent: number;
  is_service?: boolean | null;
};
export type RecurringTemplateIn = {
  client_id: string;
  customer_id: string;
  title: string;
  description?: string | null;
  frequency: string;
  start_date: string;
  end_date?: string | null;
  notes?: string | null;
  is_inter_state?: boolean;
  supply_type: string;
  invoice_type: string;
  is_reverse_charge: boolean;
  lines: RecurringLineIn[];
};
export type RecurringTemplateUpdateIn = {
  title?: string | null;
  description?: string | null;
  frequency?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  notes?: string | null;
  is_inter_state?: boolean | null;
  supply_type?: string | null;
  invoice_type?: string | null;
  is_reverse_charge?: boolean | null;
  lines?: RecurringLineIn[] | null;
};
export type RecurringUpdate = {
  client_id?: string | null;
  assignee_id?: string | null;
  title?: string | null;
  description?: string | null;
  priority?: string | null;
  frequency?: string | null;
  next_due_date?: string | null;
  is_active?: boolean | null;
};
export type RefundIn = {
  client_id: string;
  credits: CreditPaidBack[];
  refund_date?: string | null;
  rupees_paise?: number | null;
  payment_mode: "bank" | "cash" | "cheque" | "upi" | "neft" | "rtgs" | "online";
  bank_account_id?: string | null;
  reference_no?: string | null;
  notes?: string | null;
};
export type RefundMade = {
  id: string;
  number: string;
  date: string;
  currency: string;
  minor_unit: number;
  amount: number;
  rupees_paise: number;
  reference_no: string | null;
  journal_entry_id: string;
};
export type RefundPlan = {
  refund_date: string;
  currency: string;
  minor_unit: number;
  amount: number;
  carried_paise: number;
  rupees_paise: number;
  exchange_rate: string;
  difference_paise: number;
  why: string;
};
export type RefundPlanIn = {
  client_id: string;
  credits: CreditPaidBack[];
  refund_date?: string | null;
  rupees_paise?: number | null;
};
export type RefundRecorded = {
  refund_date: string;
  currency: string;
  minor_unit: number;
  amount: number;
  carried_paise: number;
  rupees_paise: number;
  exchange_rate: string;
  difference_paise: number;
  why: string;
  id: string;
  refund_no: string;
  journal_entry_id: string | null;
};
export type RefundUndone = {
  id: string;
  refund_no: string;
  reversed_on: string;
  reversal_journal_id: string | null;
};
export type RegenerateLinkIn = {
  resend?: boolean;
  force?: boolean;
};
export type RegimeElectionIn = {
  client_id: string;
  financial_year: string;
  action: "opted_out" | "withdrew" | "none_before";
  form_10iea_filed_on?: string | null;
  form_10iea_acknowledgement?: string | null;
};
export type RegisteredGain = {
  asset_description: string;
  asset_type: string;
  client_id: string;
  created_at: string | null;
  firm_id: string;
  fmv_31_01_2018_paise: number | null;
  gain_type: string | null;
  id: string;
  improvement_cost_paise: number;
  indexed_cost_paise: number | null;
  is_listed_security: boolean | null;
  is_zero_coupon_bond: boolean | null;
  purchase_cost_paise: number;
  purchase_date: string;
  sale_date: string;
  sale_value_paise: number;
  tax_rate_percent: number | null;
  transferred_asset_nature: string | null;
  assessee_type: unknown;
  improvements: unknown;
  transfer_expense_paise: unknown;
  gain_paise: number | null;
  questions: string[];
};
export type RegistrationIn = {
  client_id: string;
  gstin: string;
  state_code?: string | null;
  registration_type: string;
  filing_frequency: string | null;
  composition_category?: string | null;
  trade_name?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  pincode?: string | null;
  effective_from?: string | null;
  effective_to?: string | null;
  notes?: string | null;
};
export type ReinvestmentIn = {
  section: string;
  new_asset_description: string;
  acquisition_kind?: string | null;
  acquisition_date?: string | null;
  cost_paise?: number;
  cgas_deposit_paise?: number;
  cgas_deposit_date?: string | null;
  other_residential_houses_owned?: number | null;
  agricultural_use_two_years?: boolean | null;
  new_asset_transferred_on?: string | null;
  notes?: string | null;
};
export type RejectBody = {
  reason?: string | null;
};
export type RejectIn = {
  rejection_notes?: string | null;
};
export type RelationshipIn = {
  from_entity_id: string;
  to_entity_id: string;
  relationship_type: "Spouse" | "Parent" | "Child" | "Brother or sister" | "Other relative" | "Business partner" | "Other";
  description?: string | null;
  effective_from?: string | null;
  effective_to?: string | null;
};
export type ReleaseIn = {
  override_reason?: string | null;
};
export type ReminderRuleIn = {
  automatic_on: boolean;
  chase_every_days: number;
  chase_at_most: number;
  message?: string | null;
  deadline_kinds?: string[] | null;
  deadline_days_before?: number[] | null;
  deadline_message?: string | null;
};
export type RemittanceIn = {
  scheme: string;
  wage_month: string;
  state?: string | null;
  status?: string;
  submitted_on?: string | null;
  paid_on?: string | null;
  challan_number?: string | null;
  challan_date?: string | null;
  amount_paise?: number;
  run_id?: string | null;
  notes?: string | null;
};
export type RemittancePaymentIn = {
  journal_entry_id: string;
};
export type Removed = {
  id: string;
};
export type RenewalIn = {
  client_id: string;
  financial_year: string;
  service_type?: string | null;
  renewal_date?: string | null;
  value_paise?: number;
  status?: string;
  notes?: string | null;
};
export type RenewalStatusIn = {
  status: string;
  notes?: string | null;
};
export type RentFacts = {
  client_share_bps?: number;
  other_payers?: OtherPayerIn[];
  over_the_limit?: boolean | null;
  property_address?: string | null;
  property_type?: "land" | "building" | "both" | null;
  months?: number | null;
  because?: "year_end" | "tenancy_end" | null;
  year_rent_paise?: number | null;
  highest_month_rent_paise?: number | null;
  last_month_rent_paise?: number | null;
  rent_of_months_over_paise?: number | null;
};
export type RentPayee = {
  name: string;
  pan_state: "valid" | "missing" | "inoperative";
  pan?: string | null;
  email?: string | null;
  phone?: string | null;
  certificate_no?: string | null;
  certificate_rate_bps?: number | null;
  share_bps?: number;
};
export type RentStatement = {
  event_on: string;
  deducted_on?: string | null;
  kind: "rent";
  facts: RentFacts;
  payees: RentPayee[];
};
export type ReopenBody = {
  reason: string;
};
export type ReportBasisIn = {
  client_id: string;
  basis: "accrual" | "cash";
};
export type ReportsToIn = {
  client_id: string;
  reports_to_employee_id?: string | null;
};
export type RequestBody = {
  request_type: string;
  payload: object;
};
export type RequestChange = {
  requester_contact?: string | null;
  about?: string | null;
  respond_by?: string | null;
  status?: "open" | "answered" | "refused" | "withdrawn" | null;
  outcome?: string | null;
  closed_on?: string | null;
};
export type RequestIn = {
  kind: "access" | "correction" | "erasure" | "grievance" | "consent_withdrawn" | "nomination";
  client_id?: string | null;
  requester_name: string;
  requester_contact?: string | null;
  about: string;
  received_on: string;
  respond_by?: string | null;
};
export type ResendIn = {
  to_email?: string | null;
  force?: boolean;
};
export type ResolveFindingRequest = {
  resolution_note?: string | null;
};
export type RetractChallanRequest = {
  reason: string;
};
export type ReturnHeadsIn = {
  heads: Record<string, string | null>;
};
export type ReturnPeriodWindow = {
  key: string;
  frequency: "monthly" | "quarterly";
  start: string;
  end: string;
  months: string[];
  label: string;
  requested: string;
  months_covered: number;
};
export type ReturnProblem = {
  field: string;
  message: string;
  invoice_ref: string | null;
  severity: "error" | "warning";
};
export type ReturnRowNote = {
  row: string;
  label: string;
  reason: string;
};
export type ReturnedChequeIn = {
  kind: "receipt" | "payment" | "bank_line";
  document_id: string;
  reason?: string | null;
};
export type RevaluationIn = {
  client_id: string;
  valued_on: string;
  note?: string | null;
  kind: "revaluation";
  asset_category: string;
  treatment?: "eliminate" | "proportionate";
  assets: RevaluedAsset[];
  valuer_name: string;
  independent_valuer: boolean;
  registered_valuer: boolean;
  from_market_prices: boolean;
  method: string;
  rest_by?: string | null;
};
export type RevaluedAsset = {
  asset_id: string;
  useful_life_years?: number | null;
  salvage_value_paise?: number | null;
  wdv_rate_percent?: number | string | null;
  fair_value_paise: number;
  unimpaired_paise?: number | null;
};
export type ReversalEntryIn = {
  client_id: string;
  ground: "rule_37" | "rule_37a" | "rule_42" | "rule_43";
  period: string;
  entry_date: string;
  debit_account_id: string;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  narration?: string | null;
  purchase_bill_id?: string | null;
  supplier_gstin?: string | null;
  financial_year?: string | null;
  in_addition?: boolean;
};
export type ReverseChargeInward = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  taxable_value_paise: number;
};
export type ReverseChargeMoved = {
  bill_id: string;
  bill_no: string;
  supplier: string;
  bill_date: string;
  fell_due_on: string;
  because: "paid" | "received" | "own_invoice";
  why: string;
  tax_paise: number;
  section: string;
};
export type ReverseChargeTiming = {
  due_earlier: ReverseChargeMoved[];
  due_here: ReverseChargeMoved[];
  not_seen: string | null;
};
export type ReverseRunIn = {
  reason?: string | null;
};
export type ReversedAsset = {
  asset_id: string;
  useful_life_years?: number | null;
  salvage_value_paise?: number | null;
  wdv_rate_percent?: number | string | null;
  selling_price_paise?: number | null;
  value_in_use_paise?: number | null;
  goodwill?: boolean | null;
  unimpaired_paise?: number | null;
};
export type ReviewActionIn = {
  comment?: string | null;
};
export type RoleBody = {
  role: string;
};
export type RowPart = {
  label: string;
  amount_paise: number;
  before_paise: number | null;
};
export type Rule364Document = {
  allowed_igst_paise: number;
  allowed_cgst_paise: number;
  allowed_sgst_paise: number;
  allowed_cess_paise: number;
  withheld_igst_paise: number;
  withheld_cgst_paise: number;
  withheld_sgst_paise: number;
  withheld_cess_paise: number;
  withheld_total_paise: number;
  document_id: string;
  label: string;
  supplier: string;
  verdict: "not_in_2b" | "blocked_by_2b" | "more_than_2b" | "not_assessed";
  reason: string;
};
export type Rule364PerDocument = {
  allowed_igst_paise: number;
  allowed_cgst_paise: number;
  allowed_sgst_paise: number;
  allowed_cess_paise: number;
  withheld_igst_paise: number;
  withheld_cgst_paise: number;
  withheld_sgst_paise: number;
  withheld_cess_paise: number;
  withheld_total_paise: number;
  applied: boolean;
  withheld: Rule364Document[];
  not_assessed: Rule364Document[];
  notes: string[];
};
export type Rule364Working = {
  gstr2a_record_count: number;
  gstr2a_cgst_paise: number;
  gstr2a_sgst_paise: number;
  gstr2a_igst_paise: number;
  cap_applied: boolean;
  compared: boolean;
  self_assessed_cgst_paise: number;
  self_assessed_sgst_paise: number;
  self_assessed_igst_paise: number;
  per_document: Rule364PerDocument;
};
export type Rule42Declared = {
  igst: Rule42Head;
  cgst: Rule42Head;
  sgst: Rule42Head;
};
export type Rule42Head = {
  t: number;
  t1?: number;
  t2?: number;
  t3?: number;
  t4?: number;
};
export type Rule42PeriodIn = {
  client_id: string;
  period: string;
  declared: Rule42Declared;
  non_business_common: boolean;
  exempt_turnover_paise?: number | null;
  total_turnover_paise?: number | null;
};
export type Rule42YearIn = {
  client_id: string;
  financial_year: string;
  declared: Rule42Declared;
  non_business_common: boolean;
  reversed_igst_paise: number;
  reversed_cgst_paise: number;
  reversed_sgst_paise: number;
  exempt_turnover_paise: number;
  total_turnover_paise: number;
  paid_on?: string | null;
};
export type RunReconRequest = {
  client_id: string;
  financial_year: string;
};
export type S80CInput = {
  ppf_paise?: number;
  elss_paise?: number;
  lic_paise?: number;
  nsc_paise?: number;
  home_loan_principal_paise?: number;
  tuition_fees_paise?: number;
  fd_5yr_paise?: number;
  sukanya_samriddhi_paise?: number;
  ulip_paise?: number;
  other_paise?: number;
};
export type S80DInput = {
  self_family_premium_paise?: number;
  self_family_is_senior: boolean;
  parents_premium_paise?: number;
  parents_is_senior: boolean;
  self_family_preventive_paise?: number;
  parents_preventive_paise?: number;
  self_family_medical_paise?: number;
  parents_medical_paise?: number;
};
export type SaidAgainIn = {
  client_id: string;
  gstin: string;
  vendor_id: string;
  document_no: string;
  document_date: string;
  document_value_paise: number;
  inter_state: boolean;
  deducted_on: string;
  liable_paise: number;
  replaces: string[];
};
export type SalaryRevisionIn = {
  client_id: string;
  effective_from: string;
  basic_paise: number;
  hra_percent: number;
  da_percent: number;
  lta_paise: number;
  medical_paise: number;
  special_allowance_paise: number;
  other_allowances_paise: number;
  reason?: string;
};
export type SalaryStructureIn = {
  client_id: string;
  name: string;
  basic_percent: number;
  hra_percent: number;
  da_percent: number;
  lta_percent: number;
  medical_paise: number;
};
export type SalesDebitNoteIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  client_id: string;
  customer_id: string;
  debit_note_date: string;
  lines: SalesNoteLineIn[];
  sales_invoice_id?: string | null;
  reason?: string | null;
  is_interstate?: boolean | null;
  notes?: string | null;
  registration_gstin?: string | null;
};
export type SalesDebitNoteUpdateIn = {
  rate_basis?: "document_rate" | "own_day_rate" | null;
  books_rate?: number | string | null;
  customer_id?: string | null;
  debit_note_date?: string | null;
  sales_invoice_id?: string | null;
  reason?: string | null;
  is_interstate?: boolean | null;
  lines?: SalesNoteLineIn[] | null;
  notes?: string | null;
  registration_gstin?: string | null;
};
export type SalesInvoiceDetail = {
  aging_bucket: string | null;
  billing_period: string | null;
  billing_schedule_id: string | null;
  cess_paise: number;
  cgst_paise: number;
  client_id: string;
  considered_doubtful: boolean;
  created_at: string;
  created_by: string | null;
  credit_days: number | null;
  credit_risk: string | null;
  credited_paise: number;
  credited_txn: number;
  customer_id: string;
  days_overdue: number;
  debit_note_paise: number;
  debit_note_txn: number;
  deleted_at: string | null;
  delivery_address: string | null;
  destination_country: string | null;
  discount_paise: number;
  discount_percent_bps: number | null;
  due_date: string | null;
  ecommerce_gstin: string | null;
  ecommerce_supply: string | null;
  exchange_rate: number;
  firm_id: string;
  id: string;
  igst_paise: number;
  internal_followup_count: number;
  invoice_date: string;
  invoice_no: string;
  invoice_type: string;
  is_disputed: boolean;
  is_interstate: boolean;
  is_opening: boolean;
  is_overdue: boolean;
  is_reverse_charge: boolean;
  issued_at: string | null;
  journal_entry_id: string | null;
  last_internal_followup_at: string | null;
  last_reminded_at: string | null;
  notes: string | null;
  opening_day_paise: number | null;
  outstanding_paise: number | null;
  paid_paise: number;
  paid_txn: number;
  port_code: string | null;
  rate_date: string | null;
  rate_overridden: boolean;
  rate_selected_by: string | null;
  rate_source: string | null;
  rate_type: string;
  recurring_occurrence: string | null;
  recurring_template_id: string | null;
  reference_no: string | null;
  registration_gstin: string | null;
  reminder_count: number;
  round_off_enabled: boolean;
  round_off_paise: number;
  sgst_paise: number;
  shipping_bill_date: string | null;
  shipping_bill_no: string | null;
  source: string | null;
  source_bills: unknown;
  source_key: string | null;
  supply_state_code: string | null;
  supply_type: string;
  tax_as_printed: boolean;
  taxable_amount_paise: number;
  total_gst_paise: number;
  total_paise: number;
  txn_currency: string;
  txn_outstanding: number | null;
  txn_taxable: number | null;
  txn_total: number | null;
  txn_total_gst: number | null;
  updated_at: string;
  status: "draft" | "issued" | "partially_paid" | "paid" | "cancelled";
  attachments: KeptPaper[];
  tcs_kind: string | null;
  tcs_part_paise: number | null;
  tcs_base_paise: number;
  tcs_rate_bps: number;
  tcs_paise: number;
  tcs_reason: string | null;
  tcs_certificate_no: string | null;
  lines: SalesInvoiceLineRow[];
  customers: CustomerOnInvoice | null;
  eway_assessment: EwayAssessment;
  gst_treatment: "regular" | "export_with_payment" | "export_without_payment" | "sez_with_payment" | "sez_without_payment" | "deemed_export";
  cess_notice: string | null;
  classification_notice: string | null;
  operator_notice: string | null;
  document_notice: string | null;
  irn_assessment: IrnAssessment;
  created_by_name: string | null;
  minor_unit?: number | null;
};
export type SalesInvoiceIn = {
  attachments?: object[] | null;
  client_id: string;
  customer_id: string;
  invoice_no: string;
  invoice_date: string;
  due_date?: string | null;
  credit_days?: number | null;
  lines: SalesInvoiceLineIn[];
  reference_no?: string | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  notes?: string | null;
  is_inter_state?: boolean;
  customer_name?: string | null;
  customer_gstin?: string | null;
  place_of_supply?: string | null;
  supply_state_code?: string | null;
  supply_type?: string | null;
  invoice_type?: string | null;
  is_reverse_charge?: boolean | null;
  currency?: string | null;
  exchange_rate?: number | string | null;
  round_off_enabled?: boolean;
  shipping_bill_no?: string | null;
  shipping_bill_date?: string | null;
  port_code?: string | null;
  ecommerce_supply?: "operator_collects_tcs" | "operator_pays_tax" | "client_is_operator" | null;
  ecommerce_gstin?: string | null;
  tcs?: TcsIn | null;
  delivery_address?: string | null;
  destination_country?: string | null;
  registration_gstin?: string | null;
};
export type SalesInvoiceLineIn = {
  description: string;
  hsn_sac?: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_percent: number;
  is_service?: boolean | null;
  service_catalogue_id?: string | null;
  cess_rate_bps?: number | null;
  cess_specific_paise_per_unit?: number | null;
  income_account_id?: string | null;
  cost_centre_id?: string | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  sales_order_line_id?: string | null;
  charge_kind?: "freight" | "packing" | "insurance" | "other" | null;
};
export type SalesInvoiceLineRow = {
  cess_paise: number;
  cess_rate_bps: number;
  cess_specific_paise_per_unit: number;
  cgst_paise: number;
  description: string;
  discount_paise: number;
  discount_percent_bps: number | null;
  gst_rate_bps: number;
  hsn_sac: string | null;
  id: string;
  igst_paise: number;
  income_account_id: string | null;
  is_service: boolean | null;
  line_total_paise: number;
  quantity: number;
  rate_paise: number;
  sales_invoice_id: string;
  sales_order_line_id: string | null;
  service_catalogue_id: string | null;
  sgst_paise: number;
  sort_order: number;
  taxable_amount_paise: number;
  unit: string | null;
  charge_kind: "freight" | "packing" | "insurance" | "other" | null;
  cost_centre_id: string | null;
};
export type SalesInvoiceUpdateIn = {
  attachments?: object[] | null;
  customer_id?: string | null;
  invoice_no?: string | null;
  invoice_date?: string | null;
  due_date?: string | null;
  credit_days?: number | null;
  supply_state_code?: string | null;
  lines?: SalesInvoiceLineIn[] | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  supply_type?: string | null;
  invoice_type?: string | null;
  is_reverse_charge?: boolean | null;
  shipping_bill_no?: string | null;
  shipping_bill_date?: string | null;
  port_code?: string | null;
  reference_no?: string | null;
  notes?: string | null;
  is_inter_state?: boolean | null;
  registration_gstin?: string | null;
  ecommerce_supply?: "operator_collects_tcs" | "operator_pays_tax" | "client_is_operator" | null;
  ecommerce_gstin?: string | null;
  tcs?: TcsIn | null;
  delivery_address?: string | null;
  destination_country?: string | null;
  line_units?: Record<string, string> | null;
  round_off_enabled?: boolean | null;
};
export type SalesInvoiceWithLines = {
  aging_bucket: string | null;
  billing_period: string | null;
  billing_schedule_id: string | null;
  cess_paise: number;
  cgst_paise: number;
  client_id: string;
  considered_doubtful: boolean;
  created_at: string;
  created_by: string | null;
  credit_days: number | null;
  credit_risk: string | null;
  credited_paise: number;
  credited_txn: number;
  customer_id: string;
  days_overdue: number;
  debit_note_paise: number;
  debit_note_txn: number;
  deleted_at: string | null;
  delivery_address: string | null;
  destination_country: string | null;
  discount_paise: number;
  discount_percent_bps: number | null;
  due_date: string | null;
  ecommerce_gstin: string | null;
  ecommerce_supply: string | null;
  exchange_rate: number;
  firm_id: string;
  id: string;
  igst_paise: number;
  internal_followup_count: number;
  invoice_date: string;
  invoice_no: string;
  invoice_type: string;
  is_disputed: boolean;
  is_interstate: boolean;
  is_opening: boolean;
  is_overdue: boolean;
  is_reverse_charge: boolean;
  issued_at: string | null;
  journal_entry_id: string | null;
  last_internal_followup_at: string | null;
  last_reminded_at: string | null;
  notes: string | null;
  opening_day_paise: number | null;
  outstanding_paise: number | null;
  paid_paise: number;
  paid_txn: number;
  port_code: string | null;
  rate_date: string | null;
  rate_overridden: boolean;
  rate_selected_by: string | null;
  rate_source: string | null;
  rate_type: string;
  recurring_occurrence: string | null;
  recurring_template_id: string | null;
  reference_no: string | null;
  registration_gstin: string | null;
  reminder_count: number;
  round_off_enabled: boolean;
  round_off_paise: number;
  sgst_paise: number;
  shipping_bill_date: string | null;
  shipping_bill_no: string | null;
  source: string | null;
  source_bills: unknown;
  source_key: string | null;
  supply_state_code: string | null;
  supply_type: string;
  tax_as_printed: boolean;
  taxable_amount_paise: number;
  total_gst_paise: number;
  total_paise: number;
  txn_currency: string;
  txn_outstanding: number | null;
  txn_taxable: number | null;
  txn_total: number | null;
  txn_total_gst: number | null;
  updated_at: string;
  status: "draft" | "issued" | "partially_paid" | "paid" | "cancelled";
  attachments: KeptPaper[];
  tcs_kind: string | null;
  tcs_part_paise: number | null;
  tcs_base_paise: number;
  tcs_rate_bps: number;
  tcs_paise: number;
  tcs_reason: string | null;
  tcs_certificate_no: string | null;
  lines: SalesInvoiceLineRow[];
};
export type SalesNoteLineIn = {
  description: string;
  hsn_sac?: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_percent: number;
  is_service?: boolean | null;
  service_catalogue_id?: string | null;
  cess_rate_bps?: number | null;
  cess_specific_paise_per_unit?: number | null;
  income_account_id?: string | null;
  cost_centre_id?: string | null;
  charge_kind?: "freight" | "packing" | "insurance" | "other" | null;
};
export type SalesOrderIn = {
  document_no: string;
  document_date: string;
  customer_name?: string | null;
  customer_gstin?: string | null;
  place_of_supply?: string | null;
  supply_state_code?: string | null;
  is_inter_state?: boolean | null;
  currency?: string | null;
  notes?: string | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  client_id: string;
  customer_id: string;
  customer_po_no?: string | null;
  customer_po_date?: string | null;
  expected_delivery_date?: string | null;
  quotation_id?: string | null;
  lines?: unknown[];
};
export type SalesOrderUpdateIn = {
  document_no?: string | null;
  document_date?: string | null;
  customer_po_no?: string | null;
  customer_po_date?: string | null;
  expected_delivery_date?: string | null;
  status?: string | null;
  customer_name?: string | null;
  customer_gstin?: string | null;
  place_of_supply?: string | null;
  supply_state_code?: string | null;
  is_inter_state?: boolean | null;
  notes?: string | null;
  discount_percent_bps?: number | null;
  discount_paise?: number | null;
  lines?: unknown[] | null;
};
export type SaveAdvanceTaxRequest = {
  fy: string;
  estimated_tax_paise: number;
  installments?: AdvanceTaxInstallmentInput[];
  unforeseen_income?: UnforeseenIncomeInput[];
  is_presumptive_44ad_44ada: boolean;
  tds_tcs_paise?: number;
  relief_paise?: number;
  entity_type?: string | null;
  client_id: string;
};
export type SaveGSTR1Request = {
  client_id: string;
  period: string;
  gstin: string;
  payload_json?: object;
  summary_json?: object;
  total_taxable_paise?: number;
  total_igst_paise?: number;
  total_cgst_paise?: number;
  total_sgst_paise?: number;
  total_cess_paise?: number;
};
export type SaveGSTR3BRequest = {
  client_id: string;
  period: string;
  gstin: string;
  payload_json?: object;
  summary_json?: object;
  tax_liability_paise?: number;
  itc_claimed_paise?: number;
  net_tax_paise?: number;
  rcm_cash_paise?: number;
  cash_payable_paise?: number;
  credit_ledger?: object | null;
};
export type SaveWorksheetRequest = {
  client_id: string;
  financial_year: string;
  use_new_regime: boolean;
  payload: object;
};
export type SavedReturn = {
  id: string;
  status: "draft" | "validated";
  revised: boolean;
};
export type ScheduleSwitchIn = {
  is_active: boolean;
};
export type SeasonComputeRequest = {
  financial_year: string;
  chosen_clients: string[];
};
export type SeasonPapersIn = {
  client_id: string;
  financial_year: string;
  received_on?: string | null;
  note?: string | null;
};
export type Section32BlockIn = {
  client_id: string;
  financial_year: string;
  block_key: string;
  rate_percent: number;
  opening_wdv_paise: number;
  assets_remain?: boolean | null;
  transfer_expense_paise?: number | null;
  notes?: string | null;
  itr_schedule_row?: string | null;
};
export type Section32BlockRemainsIn = {
  client_id: string;
  financial_year: string;
  block_key: string;
  assets_remain: boolean | null;
};
export type Section32BlockRowIn = {
  client_id: string;
  financial_year: string;
  block_key: string;
  itr_schedule_row?: string | null;
};
export type Section32BlockSellingCostIn = {
  client_id: string;
  financial_year: string;
  block_key: string;
  transfer_expense_paise: number | null;
};
export type Section32BusinessIn = {
  client_id: string;
  section_32_1_iia_business: boolean;
};
export type SelfAssessmentChallanIn = {
  client_id: string;
  financial_year: string;
  bsr_code: string;
  deposit_date: string;
  challan_serial_no: string;
  tax_paise?: number;
  surcharge_paise?: number;
  cess_paise?: number;
  interest_paise?: number;
  fee_paise?: number;
  total_paise: number;
  major_head: string;
  minor_head: string;
  bank_name?: string | null;
  notes?: string | null;
};
export type SelfInvoiceNotDecided = {
  vendor_id: string;
  supplier: string;
  bills: number;
  tax_paise: number;
  why: string;
};
export type SelfInvoiceToIssue = {
  bill_id: string;
  bill_no: string;
  vendor_id: string;
  supplier: string;
  bill_date: string;
  tax_paise: number;
  received_on: string;
  basis: "receipt_note" | "bill_date";
  state: "in_time" | "last_day" | "late" | "no_limit";
  last_day: string | null;
  days: number;
  says: string;
  stands_in: string | null;
};
export type SendMessageBody = {
  client_id: string;
  text: string;
  from_ca?: boolean;
};
export type SendMonthSummaryIn = {
  to?: string[];
  on_portal?: boolean;
};
export type SendQuestionsIn = {
  client_id: string;
  list_key?: string | null;
  list_id?: string | null;
  title?: string | null;
  period?: string | null;
  about?: string | null;
  due_date?: string | null;
  assigned_to?: string | null;
};
export type SendTradeDocumentIn = {
  to_email?: string | null;
};
export type ServiceBulkIn = {
  services: object[];
  opening_balance_date?: string | null;
};
export type ServiceCatalogueIn = {
  client_id: string;
  name: string;
  description?: string | null;
  kind: string;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  default_rate_paise?: number;
  purchase_price_paise?: number | null;
  unit?: string | null;
  alternate_unit?: string | null;
  units_per_alternate?: number | null;
  reorder_level_units?: number | null;
  category?: string | null;
  notes?: string | null;
  income_account_id?: string | null;
  opening_qty_units?: number | null;
  opening_cost_paise?: number | null;
  opening_balance_date?: string | null;
};
export type ServiceCatalogueUpdateIn = {
  name?: string | null;
  description?: string | null;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  default_rate_paise?: number | null;
  purchase_price_paise?: number | null;
  unit?: string | null;
  alternate_unit?: string | null;
  units_per_alternate?: number | null;
  reorder_level_units?: number | null;
  category?: string | null;
  notes?: string | null;
  income_account_id?: string | null;
  is_active?: boolean | null;
  opening_qty_units?: number | null;
  opening_cost_paise?: number | null;
  opening_balance_date?: string | null;
};
export type SettlementIn = {
  client_id: string;
  leaving_date: string;
  on_death_or_disablement?: boolean | null;
  fixed_term_contract_expired?: boolean;
  fixed_term_one_year_though_left_early?: boolean;
  on_retirement?: boolean | null;
  is_government_employee: boolean;
  salary_to_last_day_paise?: number;
  leave_days_encashed?: number;
  leave_encashment_paise?: number;
  bonus_accounting_year?: string | null;
  bonus_rate_bps?: number | null;
  bonus_months_worked?: number | null;
  bonus_working_days?: number | null;
  minimum_wage_monthly_paise?: number | null;
  notice_pay_recovered_paise?: number;
  loans_outstanding_paise?: number | null;
  other_recoveries_paise?: number;
  gratuity_exemption_already_used_paise?: number | null;
  leave_exemption_already_used_paise?: number | null;
  gratuity_amount_actually_paid_paise?: number | null;
  average_last_ten_months_paise?: number | null;
  in_lieu?: InLieuIn[];
};
export type SettlementRecordIn = {
  client_id: string;
  leaving_date: string;
  on_death_or_disablement?: boolean | null;
  fixed_term_contract_expired?: boolean;
  fixed_term_one_year_though_left_early?: boolean;
  on_retirement?: boolean | null;
  is_government_employee: boolean;
  salary_to_last_day_paise?: number;
  leave_days_encashed?: number;
  leave_encashment_paise?: number;
  bonus_accounting_year?: string | null;
  bonus_rate_bps?: number | null;
  bonus_months_worked?: number | null;
  bonus_working_days?: number | null;
  minimum_wage_monthly_paise?: number | null;
  notice_pay_recovered_paise?: number;
  loans_outstanding_paise?: number | null;
  other_recoveries_paise?: number;
  gratuity_exemption_already_used_paise?: number | null;
  leave_exemption_already_used_paise?: number | null;
  gratuity_amount_actually_paid_paise?: number | null;
  average_last_ten_months_paise?: number | null;
  in_lieu?: InLieuIn[];
  new_status: string;
  payment_date?: string | null;
};
export type SharedCostIn = {
  client_id: string;
  account_id: string;
  from_month: string;
  basis: "percent" | "equal" | "income";
  shares: CentreShareIn[];
};
export type SharedWithIn = {
  who: string;
  what: string;
};
export type ShiftDaysIn = {
  month: string;
  double_days?: number;
  triple_days?: number;
};
export type ShowIn = {
  certificate_ids: string[];
};
export type SignBody = {
  signer_name: string;
  consent?: boolean;
};
export type SignIn = {
  signed_pdf_url?: string | null;
};
export type SnapshotCreateIn = {
  version_label?: string | null;
  notes?: string | null;
};
export type SnapshotRequest = {
  client_id: string;
  financial_year: string;
  assessment_year: string;
  regime: "new" | "old" | "normal" | "115BAA" | "115BAB" | "firm" | "llp" | "cooperative_society" | "115BAD" | "115BAE";
  income?: object;
  computation_result?: object;
  notes?: string | null;
};
export type SplitIn = {
  part_name: string;
  cost_paise: number;
  useful_life_years: number;
  wdv_rate_percent?: number | string | null;
  asset_code?: string | null;
  notes?: string | null;
  preview?: boolean;
};
export type StaffBillableRateIn = {
  default_billable_rate_paise?: number | null;
};
export type StaffCostRateIn = {
  cost_rate_paise?: number | null;
};
export type StaffLinkIn = {
  staff_user_id?: string | null;
};
export type StageListIn = {
  stages?: string[] | null;
  make_task_days_before?: number | null;
};
export type StartTimerBody = {
  task_id?: string | null;
  client_id?: string | null;
  engagement_id?: string | null;
  description?: string | null;
  is_billable: boolean;
};
export type StateLevy = {
  status: "worked_out" | "recorded" | "by_town" | "none" | "not_built";
  note: string;
};
export type StatedCash = {
  operating: number;
  working_capital: number;
  income_tax: number;
  investing: Record<string, number>;
  financing: Record<string, number>;
  opening: number;
  closing: number;
};
export type StatedFigure = {
  current?: number | null;
  previous?: number | null;
};
export type StatedStatement = {
  balance_sheet: Record<string, number>;
  profit_and_loss: Record<string, number>;
};
export type StatementColumn = {
  key: string;
  name: string;
};
export type StatementEmailIn = {
  client_id: string;
  customer_id: string;
  start_date: string;
  end_date: string;
  to_email?: string | null;
};
export type StatementFileRequest = {
  client_id: string;
  financial_year: string;
  quarter: "Q1" | "Q2" | "Q3" | "Q4";
  return_type: "24Q" | "26Q" | "27Q" | "27EQ";
  filed_before?: boolean | null;
  previous_token?: string;
  deductor_moved?: boolean | null;
  responsible_moved?: boolean | null;
};
export type StatementIn = {
  balance_sheet?: Record<string, number>;
  profit_and_loss?: Record<string, number>;
};
export type StatementLine = {
  line: string;
  side: "equity_and_liabilities" | "assets" | "income" | "expenses";
  at_the_day_bought: boolean;
};
export type StatementOpeningIn = {
  client_id: string;
  period: string;
  gstin?: string | null;
  statement: "credit_reclaim" | "reverse_charge";
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  note?: string | null;
};
export type StatementReading = {
  caption: string;
  accounts: string[];
  sentence: string;
};
export type StatementRow = {
  label: string;
  amounts: Record<string, number>;
  before_paise: number | null;
  parts?: RowPart[];
};
export type StatementSection = {
  title: string;
  rows: StatementRow[];
  total: StatementRow | null;
};
export type StatutoryIdentityIn = {
  client_id: string;
  tan?: string | null;
  epf_establishment_code?: string | null;
  esic_employer_code?: string | null;
  lin?: string | null;
  note?: string | null;
};
export type StockAdjustmentIn = {
  client_id: string;
  adjustment_date: string;
  quantity: number;
  direction: string;
  reason: string;
  reverse_itc: boolean;
  bills?: UnitsOnBill[] | null;
  itc_reversal_is_interstate?: boolean | null;
  reference_no?: string | null;
  notes?: string | null;
};
export type StockCountEntryIn = {
  service_catalogue_id: string;
  counted_qty_units?: number | null;
  reverse_itc?: boolean | null;
  itc_reversal_is_interstate?: boolean | null;
  notes?: string | null;
};
export type StockCountOpenIn = {
  client_id: string;
  count_date?: string | null;
  reference_no?: string | null;
  notes?: string | null;
};
export type StockCountSaveIn = {
  client_id: string;
  entries: StockCountEntryIn[];
};
export type StockEffectRetryIn = {
  client_id: string;
  kind: "sales_invoice" | "purchase_bill" | "credit_note" | "debit_note";
  document_id: string;
};
export type StockEffectSettleIn = {
  client_id: string;
  kind: "sales_invoice" | "purchase_bill" | "credit_note" | "debit_note";
  document_id: string;
  reason: string;
};
export type StockMovementLink = {
  id: string;
  service_catalogue_id: string;
  movement_date: string;
};
export type StopEmployerNpsIn = {
  client_id: string;
  last_month: string;
};
export type StopVoluntaryPfIn = {
  client_id: string;
  last_month: string;
};
export type StructureAssignmentIn = {
  employee_id: string;
  monthly_gross_paise: number;
};
export type SupplierAnswersIn = {
  client_id: string;
  vendor_id: string;
  status?: number | null;
  opts_out?: boolean | null;
  grossed_up?: boolean | null;
};
export type SupplierFilingIn = {
  client_id: string;
  supplier_gstin: string;
  periods: string[];
  filed: boolean | null;
};
export type SupplierName = {
  name: string;
};
export type SupplierNotRegistered = {
  bill_id: string;
  bill_no: string;
  vendor_id: string;
  supplier: string;
  bill_date: string;
  tax_paise: number;
  ended_on: string;
  why: string;
};
export type SupplyIn = {
  client_id: string;
  gstin?: string | null;
  period: string;
  supplier_gstin: string;
  place_of_supply?: string | null;
  gross_registered_paise?: number;
  returns_registered_paise?: number;
  gross_unregistered_paise?: number;
  returns_unregistered_paise?: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  notes?: string | null;
};
export type SurplusTransferIn = {
  client_id: string;
  valued_on: string;
  note?: string | null;
  kind: "surplus_transfer";
  assets: AssetWithSurplus[];
};
export type SuspendBody = {
  reason: string;
};
export type TDSAmountRequest = {
  section: string;
  payment_amount_paise: number;
  is_company?: boolean | null;
  fy?: string | null;
  has_pan?: boolean | null;
  pan?: string | null;
  threshold_class?: string | null;
  payment_date?: string | null;
};
export type Table13Challans = {
  read: boolean;
  count: number | null;
  by_reason: ChallanReasonCount[];
  not_declared: number | null;
  needs_answer: boolean;
  note: string;
};
export type Table13Coverage = {
  declared_natures: string[];
  not_read_natures: string[];
  note: string;
  challans: Table13Challans;
  vouchers: Table13Vouchers;
};
export type Table13Vouchers = {
  read: boolean;
  count: number | null;
  needs_answer: boolean;
  note: string;
};
export type TakeBackRequest = {
  reason: string;
};
export type TakeBackVerificationRequest = {
  reason: string;
};
export type TakeOffIn = {
  url?: string | null;
  document_id?: string | null;
};
export type TaskCreate = {
  client_id: string;
  title: string;
  description?: string | null;
  status?: string;
  priority?: string;
  assigned_to?: string | null;
  due_date?: string | null;
  workflow_id?: string | null;
  workflow_step_id?: string | null;
  estimated_minutes?: number | null;
};
export type TaskStatusIn = {
  status: string;
  notes?: string | null;
};
export type TaskUpdate = {
  title?: string | null;
  description?: string | null;
  status?: string | null;
  priority?: string | null;
  assigned_to?: string | null;
  due_date?: string | null;
  client_id?: string | null;
  estimated_minutes?: number | null;
};
export type TaxAuditFields = {
  form_type: "3CA-3CD" | "3CB-3CD";
  status?: "not_started" | "in_progress" | "completed" | "filed";
  auditor_name?: string | null;
  audit_date?: string | null;
  filing_date?: string | null;
  udin?: string | null;
  ack_number?: string | null;
  turnover_paise?: number;
};
export type TaxAuditIn = {
  form_type: "3CA-3CD" | "3CB-3CD";
  status?: "not_started" | "in_progress" | "completed" | "filed";
  auditor_name?: string | null;
  audit_date?: string | null;
  filing_date?: string | null;
  udin?: string | null;
  ack_number?: string | null;
  turnover_paise?: number;
  client_id: string;
  financial_year: string;
};
export type TaxByHead = {
  igst: number;
  cgst: number;
  sgst: number;
  cess: number;
};
export type TaxHeadPaise = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
};
export type TaxHeadPaiseTotal = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  total_paise: number;
};
export type TaxHeadsAnswer = {
  inter_state: boolean | null;
  said: string;
  by: "document" | "person" | "states" | "nobody";
};
export type TaxTakenIn = {
  client_id: string;
  gstin: string;
  kind: "tds" | "tcs";
  customer_id: string;
  sales_invoice_id?: string | null;
  taken_by_gstin?: string | null;
  taken_on: string;
  liable_paise: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  accepted_on?: string | null;
};
export type TaxedValuePaise = {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  taxable_value_paise: number;
};
export type TcsChallan = {
  attachments: unknown;
  bank_name: string | null;
  bsr_code: string;
  challan_no: string;
  client_id: string;
  created_at: string;
  deduction_month: string | null;
  financial_year: string;
  firm_id: string;
  id: string;
  interest_paise: number;
  journal_entry_id: string | null;
  minor_head: string;
  notes: string | null;
  payment_date: string;
  penalty_paise: number;
  quarter: string;
  section: string | null;
  status: string;
  surcharge_paise: number;
  tds_paise: number;
  total_paise: number;
  updated_at: string;
};
export type TcsChoices = {
  kinds: TcsKind[];
  reasons: TcsReason[];
  not_offered_because: string | null;
};
export type TcsIn = {
  kind: string;
  part_paise?: number | null;
  reason?: "A" | "B" | "Z" | null;
  rate_bps?: number | null;
  certificate_no?: string | null;
};
export type TcsKind = {
  kind: string;
  label: string;
  rate_bps: number;
  who_is_left_out: string;
  reasons: string[];
};
export type TcsPeriod = {
  financial_year: string;
  quarter: string;
  start: string;
  end: string;
  due_date: string;
};
export type TcsPreview = {
  tax_paise: number;
  base_paise: number;
  rate_bps: number;
  reason: string | null;
  reason_label: string | null;
  notes: string[];
  who_is_left_out: string;
  round_off_paise: number;
  total_paise: number;
};
export type TcsPreviewIn = {
  client_id: string;
  customer_id?: string;
  invoice_date: string;
  taxable_paise: number;
  payable_paise: number;
  currency?: string | null;
  supply_state_code?: string | null;
  supply_type?: string | null;
  invoice_type?: string | null;
  destination_country?: string | null;
  round_off_enabled?: boolean;
  tcs: TcsIn;
};
export type TcsReason = {
  reason: string;
  label: string;
};
export type TcsRow = {
  deductee_name: string;
  deductee_pan: string;
  section: string;
  section_1961: string;
  payment_code: string;
  payment_code_gap: string | null;
  nature_of_payment: string;
  payment_date: string;
  payment_amount_paise: number;
  tds_rate_pct: number;
  tds_deducted_paise: number;
  tds_deposited_paise: number;
  challan_no: string;
  bsr_code: string;
  challan_date: string;
  is_lower_deduction: boolean;
  lower_deduction_cert: string | null;
  remark_flag: string | null;
  reason_code: string | null;
  nothing_deducted_because: string | null;
  declaration_number: string | null;
  recorded_by: string;
  invoice_id: string;
  customer_id: string | null;
  deposited_by: unknown[][];
};
export type TcsStatement = {
  period: TcsPeriod;
  form: string;
  act: string;
  statutory_gaps: string[];
  source: string;
  tan: string;
  deductor_name: string;
  deductor_pan: string;
  deductor_address: string;
  financial_year: string;
  quarter: string;
  quarter_end_date: string;
  total_payment_paise: number;
  total_tds_deducted_paise: number;
  total_tds_deposited_paise: number;
  deductee_count: number;
  deductees: TcsRow[];
  challans: TcsChallan[];
  challan_gaps: (Record<string, unknown>)[];
  validation_errors: string[];
  warnings: string[];
  reconciliation: TcsTieOut;
  ca_review_required: boolean;
  keying_sheet: Record<string, unknown>;
};
export type TcsTieOut = {
  books_paise: number;
  ledger_paise: number;
  difference_paise: number;
  matched: boolean;
  account_found: boolean;
};
export type TdsReferencesIn = {
  text: string;
  financial_year: string;
  quarter: "Q1" | "Q2" | "Q3" | "Q4";
};
export type TeamBody = {
  name: string;
  led_by?: string | null;
  member_ids?: string[];
};
export type TemplateCreate = {
  name: string;
  description?: string | null;
  default_priority?: string;
  estimated_hours?: number | null;
  tags?: string[];
  default_assignee_role?: string | null;
  checklist?: string[];
};
export type TemplateLineIn = {
  account_id: string;
  debit_paise?: number;
  credit_paise?: number;
  narration?: string | null;
};
export type TemplateUpdateIn = {
  name?: string | null;
  frequency?: string | null;
  day_of_month?: number | null;
  narration?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  next_run_date?: string | null;
  status?: string | null;
  lines?: TemplateLineIn[] | null;
};
export type TheParent = {
  client_id: string;
  name: string;
};
export type TickIn = {
  done: boolean;
};
export type TieOutAttribution = {
  total: TaxedValuePaise;
  drift: TaxedValuePaise;
  books_only: TaxedValuePaise;
  remainder: TaxedValuePaise;
  drift_documents: DriftDocuments;
  held_out_of_gstr1: DocumentNotInGstr1[];
};
export type TieOutDiffers = {
  period: string;
  gstin: string;
  portal_locks_outward_tables: boolean;
  registration_caveat: string | null;
  verified: boolean;
  ca_review_required: true;
  message: string;
  gaps: string[];
  filed_at: string | null;
  filed_on: string | null;
  arn: string | null;
  status: "ok";
  rows: TieOutRow[];
  held_out: TaxedValuePaise;
  filed_amendment_sections: string[];
  tied: false;
  gstr3b_filed: boolean | null;
  difference: TaxedValuePaise;
  attribution: TieOutAttribution;
  causes: (CauseChangedSinceFiling | CauseNoGstr1CanCarry | CauseBuildersDisagree)[];
  route: string[];
};
export type TieOutFigure = {
  gstr1_filed: number;
  books_3b: number;
  difference: number;
};
export type TieOutNotFiled = {
  period: string;
  gstin: string;
  portal_locks_outward_tables: boolean;
  registration_caveat: string | null;
  verified: boolean;
  ca_review_required: true;
  message: string;
  gaps: string[];
  status: "not_filed";
  draft_exists: boolean;
};
export type TieOutPayloadMissing = {
  period: string;
  gstin: string;
  portal_locks_outward_tables: boolean;
  registration_caveat: string | null;
  verified: boolean;
  ca_review_required: true;
  message: string;
  gaps: string[];
  filed_at: string | null;
  filed_on: string | null;
  arn: string | null;
  status: "payload_missing";
};
export type TieOutRow = {
  code: string;
  label: string;
  figures: Record<string, TieOutFigure>;
  state: "matched" | "differs";
};
export type TieOutTied = {
  period: string;
  gstin: string;
  portal_locks_outward_tables: boolean;
  registration_caveat: string | null;
  verified: boolean;
  ca_review_required: true;
  message: string;
  gaps: string[];
  filed_at: string | null;
  filed_on: string | null;
  arn: string | null;
  status: "ok";
  rows: TieOutRow[];
  held_out: TaxedValuePaise;
  filed_amendment_sections: string[];
  tied: true;
};
export type TieOutUnavailable = {
  period: string;
  gstin: string;
  portal_locks_outward_tables: boolean;
  registration_caveat: string | null;
  verified: boolean;
  ca_review_required: true;
  message: string;
  gaps: string[];
  status: "unavailable";
};
export type TimeInvoiceCreateIn = {
  client_id: string;
  entry_ids: string[];
  group_by?: string;
  write_down_paise?: number | null;
  service_id: string;
  write_down_reason?: string | null;
  gst_rate_percent: number;
  sac_code: string;
};
export type TimeInvoiceIn = {
  client_id: string;
  entry_ids: string[];
  group_by?: string;
  write_down_paise?: number | null;
};
export type TimelineEventIn = {
  client_id: string;
  financial_year: string;
  category: "accounting" | "compliance" | "payroll" | "tax" | "document" | "work" | "ai" | "portal" | "team";
  event_type: string;
  severity?: "info" | "success" | "warning" | "critical";
  title: string;
  description?: string | null;
  action_label?: string | null;
  action_url?: string | null;
  entity_type?: string | null;
  entity_id?: string | null;
  amount_paise?: number | null;
  visibility?: "all" | "internal" | "partner_only";
};
export type TimelinePinIn = {
  pinned: boolean;
};
export type TokenBody = {
  token: string;
};
export type TransactionAccountIn = {
  account_id: string;
  derive_category?: boolean;
};
export type TransactionClassifyRequest = {
  transactions: object[];
};
export type TransferIn = {
  client_id: string;
  service_catalogue_id: string;
  from_godown_id: string;
  to_godown_id: string;
  quantity: string;
  movement_date: string;
  batch_id?: string | null;
  reference_no?: string | null;
  notes?: string | null;
};
export type TransferInvoiceIn = {
  client_id: string;
  basis: string;
  stated_paise?: number | null;
  confirmed?: boolean;
  gst_rate_bps?: number | null;
  income_account_id?: string | null;
  invoice_date?: string | null;
};
export type TransitionBody = {
  status: string;
  filed_date?: string | null;
  acknowledgement_no?: string | null;
};
export type TransitionFilingRequest = {
  new_status: string;
  notes?: string | null;
};
export type TranslationReserve = {
  opening_paise: number | null;
  movement_paise: number | null;
  closing_paise: number;
};
export type TreatyRateIn = {
  country_code: string;
  nature: string;
  rate_bps?: number | null;
  no_article: boolean;
  article_ref?: string | null;
  notes?: string | null;
  rate_condition?: string | null;
  second_rate_bps?: number | null;
  second_rate_condition?: string | null;
};
export type TrialBalance = {
  as_of_date: string;
  lines: TrialBalanceLine[];
  total_debit_paise: number;
  total_credit_paise: number;
  is_balanced: boolean;
  difference_paise: number;
  start_date?: string;
  basis?: "cash";
  period_gap?: string;
};
export type TrialBalanceImportIn = {
  client_id: string;
  rows: TrialBalanceRowIn[];
  opening_date?: string | null;
  preview?: boolean;
};
export type TrialBalanceLine = {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  total_debit_paise: number;
  total_credit_paise: number;
  net_paise: number;
  opening_debit_paise?: number;
  opening_credit_paise?: number;
  period_debit_paise?: number;
  period_credit_paise?: number;
};
export type TrialBalanceRowIn = {
  account_name: string;
  account_type: string;
  debit_paise: number;
  credit_paise: number;
  account_code?: string | null;
};
export type TurnoverByKind = {
  domestic_manufactured?: number | null;
  domestic_traded?: number | null;
  domestic_services?: number | null;
  export_manufactured?: number | null;
  export_traded?: number | null;
  export_services?: number | null;
};
export type TurnoverIn = {
  client_id: string;
  financial_year: string;
  aggregate_turnover_paise: number;
  source_note?: string | null;
};
export type UnbilledReviewIn = {
  client_id: string;
  reviewed?: boolean;
  note?: string | null;
};
export type UnforeseenIncomeInput = {
  kind: string;
  arose_on: string;
  tax_paise: number;
  description?: string | null;
};
export type UnitsOnBill = {
  bill_id: string;
  quantity: number;
};
export type UnregisteredAmendmentIn = {
  client_id: string;
  gstin?: string | null;
  period: string;
  original_period: string;
  original_enrolment_id: string;
  enrolment_id: string;
  gross_value_paise?: number;
  returns_paise?: number;
  action: "add" | "delete";
  notes?: string | null;
};
export type UnregisteredSupplyIn = {
  client_id: string;
  gstin?: string | null;
  period: string;
  enrolment_id: string;
  gross_value_paise?: number;
  returns_paise?: number;
  notes?: string | null;
};
export type UpdateCompanyRequest = {
  incorporation_date?: string | null;
  last_agm_date?: string | null;
  registered_address?: string | null;
  authorized_capital_paise?: number | null;
  paid_up_capital_paise?: number | null;
};
export type UpdateDeductionRequest = {
  vendor_id?: string | null;
  deductee_name?: string | null;
  deductee_pan?: string | null;
  section?: string | null;
  payment_amount_paise?: number | null;
  transaction_date?: string | null;
  nature_of_payment?: string | null;
  challan_no?: string | null;
  notes?: string | null;
  payment_kind?: string | null;
};
export type UpdateDirectorRequest = {
  kyc_status?: string | null;
  date_of_cessation?: string | null;
  designation?: string | null;
  kyc_due_date?: string | null;
};
export type UpdateFilingStatusRequest = {
  status: string;
  ca_approved?: boolean;
  srn?: string | null;
  filing_date?: string | null;
  acknowledgement_url?: string | null;
};
export type UpdateNoticeStatusRequest = {
  status: string;
};
export type UpdateReturnStatusRequest = {
  status: string;
  ca_approved?: boolean;
  prn?: string | null;
  ack_number?: string | null;
  filing_date?: string | null;
  acknowledge_incomplete?: boolean;
};
export type UpdateStatusRequest = {
  status: string;
  ca_approved?: boolean;
  acknowledge_stale?: boolean;
  arn?: string | null;
  filed_date?: string | null;
};
export type UploadRequest = {
  client_id: string;
  assessment_year: string;
  raw: string;
  file_name?: string | null;
};
export type UrpSupplyIn = {
  client_id: string;
  gstin?: string | null;
  financial_year: string;
  counterparty_pan?: string | null;
  reverse_charge: boolean;
  place_of_supply: string;
  supply_type?: string | null;
  rate_bps?: number | null;
  taxable_value_paise?: number;
  igst_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  cess_paise?: number;
  notes?: string | null;
};
export type UsedByIn = {
  client_id: string;
  gstin: string;
  source_kind: "bill" | "transfer" | "price_increase" | "purchase_return";
  source_id: string;
  to_all: boolean;
  recipients?: string[];
};
export type VarianceDecisionIn = {
  client_id: string;
  period: string;
  gstin?: string | null;
  keys: string[];
  decision: "accepted" | "with_supplier" | "correct_the_books" | "note";
  note?: string | null;
};
export type VehicleFileRequest = {
  client_id: string;
  record_ids: string[];
  reason: 1 | 2 | 3 | 4;
  from_place: string;
  from_state?: string | null;
  transport_mode: "road" | "rail" | "air" | "ship";
  vehicle_number?: string | null;
  vehicle_type?: "regular" | "over_dimensional" | null;
  transport_doc_no?: string | null;
  transport_doc_date?: string | null;
  remark?: string | null;
};
export type VendorBulkIn = {
  vendors: object[];
};
export type VendorIn = {
  client_id: string;
  name: string;
  gstin?: string | null;
  pan?: string | null;
  state_code?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  opening_balance_paise?: number;
  opening_balance_date?: string | null;
  credit_days?: number | null;
  credit_limit_paise?: number | null;
  tds_applicable: boolean;
  tds_section?: string | null;
  tds_rate_bps?: number;
  interest_threshold_class?: string | null;
  interest_payee_institution?: string | null;
  tds_payment_kind?: string | null;
  residential_status?: string | null;
  pan_inoperative_from?: string | null;
  gst_registration_status?: string | null;
  gst_registration_ended_on?: string | null;
  country_of_residence?: string | null;
  tax_identification_number?: string | null;
  non_resident_payee_class?: string | null;
  section_195_nature_of_income?: string | null;
  trc_on_file: boolean;
  form_10f_on_file: boolean;
  no_pe_declaration_on_file: boolean;
  no_pe_declaration_on?: string | null;
  no_pe_declaration_ref?: string | null;
  treaty_rate_bps?: number | null;
  treaty_rate_condition?: string | null;
};
export type VendorUpdateIn = {
  name?: string | null;
  gstin?: string | null;
  pan?: string | null;
  state_code?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  pincode?: string | null;
  opening_balance_paise?: number | null;
  opening_balance_date?: string | null;
  credit_days?: number | null;
  credit_limit_paise?: number | null;
  tds_applicable?: boolean | null;
  tds_section?: string | null;
  tds_rate_bps?: number | null;
  interest_threshold_class?: string | null;
  tds_payment_kind?: string | null;
  interest_payee_institution?: string | null;
  residential_status?: string | null;
  pan_inoperative_from?: string | null;
  gst_registration_status?: string | null;
  gst_registration_ended_on?: string | null;
  country_of_residence?: string | null;
  tax_identification_number?: string | null;
  non_resident_payee_class?: string | null;
  section_195_nature_of_income?: string | null;
  trc_on_file?: boolean | null;
  form_10f_on_file?: boolean | null;
  no_pe_declaration_on_file?: boolean | null;
  no_pe_declaration_on?: string | null;
  no_pe_declaration_ref?: string | null;
  treaty_rate_bps?: number | null;
  treaty_rate_condition?: string | null;
  is_active?: boolean | null;
};
export type VerificationRequest = {
  how: "electronic" | "itr_v" | "digital_signature";
  verified_on: string;
};
export type VerifyBooksRequest = {
  client_id: string;
};
export type VoluntaryPfIn = {
  client_id: string;
  employee_id: string;
  first_month: string;
  last_month?: string | null;
  rate_bps?: number | null;
  amount_paise?: number | null;
  note?: string | null;
};
export type VoucherImportIn = {
  client_id: string;
  status: "draft" | "posted";
  legs: VoucherLegIn[];
  dry_run?: boolean;
};
export type VoucherLegIn = {
  row: number;
  voucher_no?: string;
  date?: string;
  voucher_type?: string;
  account?: string;
  debit_paise?: number | null;
  credit_paise?: number | null;
  narration?: string | null;
  line_narration?: string | null;
};
export type WeekIn = {
  week_start: string;
};
export type WelfareFundLevy = {
  status: "worked_out" | "recorded" | "by_town" | "none" | "not_built";
  note: string;
  leaves_out: LeftOut[];
};
export type WhatIsMissing = {
  member_id: string;
  name: string;
  words: string;
};
export type WhereIn = {
  question: string;
  offered: string[];
};
export type WithdrawDeclarationIn = {
  client_id: string;
};
export type WorkState = {
  code: string;
  name: string;
  professional_tax: StateLevy;
  labour_welfare_fund: WelfareFundLevy;
};
export type WorkStates = {
  states: WorkState[];
};
export type WorkflowStepIn = {
  step_order: number;
  step_type: "trigger" | "condition" | "action" | "approval" | "delay" | "branch";
  name: string;
  description?: string | null;
  config?: object;
  next_step_id?: string | null;
  true_branch_step_id?: string | null;
  false_branch_step_id?: string | null;
};
export type WorkflowTemplateIn = {
  name: string;
  description?: string | null;
  category?: "general" | "onboarding" | "compliance" | "accounting" | "payroll" | "gst" | "tds" | "mca" | "income_tax" | "lifecycle" | "health" | "relationship";
  trigger_type: string;
  trigger_config?: object;
  conditions?: object;
  steps?: WorkflowStepIn[];
  is_active?: boolean;
};
export type WorkflowTemplateUpdate = {
  name?: string | null;
  description?: string | null;
  category?: "general" | "onboarding" | "compliance" | "accounting" | "payroll" | "gst" | "tds" | "mca" | "income_tax" | "lifecycle" | "health" | "relationship" | null;
  trigger_type?: string | null;
  trigger_config?: object | null;
  conditions?: object | null;
  steps?: WorkflowStepIn[] | null;
  is_active?: boolean | null;
};
export type WorkingRequest = {
  client_id: string;
  books_amount_paise?: number | null;
  status?: string | null;
  note?: string | null;
};
export type WriteOffCreditIn = {
  client_id: string;
  quantity: number;
  bills?: UnitsOnBill[] | null;
  itc_reversal_is_interstate?: boolean | null;
};
export type YearLockIn = {
  financial_year: string;
  lock: boolean;
  pin?: string | null;
};
export type YearLockPinResetIn = {
  reason: string;
};
export type YearUseRequest = {
  financial_year: string;
  amount_paise: number;
  reason: string;
};
export type _BulkInvoicesIn = {
  invoices: object[];
  rates_include_gst: boolean;
};
export type _BulkPurchaseBillsIn = {
  bills: object[];
  rates_include_gst: boolean;
};
export type _SendInvoiceBody = {
  to_email?: string | null;
};
export type models__gst_from_books__FromBooksRequest = {
  client_id: string;
  period: string;
  aggregate_turnover_paise?: number | null;
  filed_on?: string | null;
  cash_in_ledger?: CashInLedger | null;
  gstin?: string | null;
  filing_frequency?: string | null;
};
export type models__tds_from_books__FromBooksRequest = {
  client_id: string;
  financial_year: string;
  quarter: string;
  tan?: string | null;
  deductor_name?: string | null;
  deductor_pan?: string | null;
  deductor_address?: string | null;
};
export type routers__cwip__StatusIn = {
  client_id: string;
  status: string;
  on_date: string;
};
export type routers__data_protection__NoticeIn = {
  request_means: string;
  identifying_particulars?: string | null;
  questions_contact: string;
  grievance_days: number;
};
export type routers__data_protection__PersonIn = {
  kind: string;
  id: string;
};
export type routers__engagement_letters__EngagementUpdate = {
  title?: string | null;
  fee_amount_paise?: number | null;
  start_date?: string | null;
  expiry_date?: string | null;
  recipient_name?: string | null;
  recipient_email?: string | null;
};
export type routers__engagement_letters__SendIn = {
  to_email?: string | null;
};
export type routers__engagement_letters__TemplateIn = {
  name: string;
  service_type: string;
  content: string;
  is_default?: boolean;
};
export type routers__engagement_letters__TemplateUpdate = {
  name?: string | null;
  service_type?: string | null;
  content?: string | null;
  is_default?: boolean | null;
};
export type routers__engagements__EngagementUpdate = {
  client_id?: string | null;
  service_type?: string | null;
  fee_paise?: number | null;
  billing_cycle?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  status?: string | null;
  notes?: string | null;
  assigned_to?: string | null;
  reviewer_id?: string | null;
  partner_id?: string | null;
  due_date?: string | null;
};
export type routers__gst_tds__AskAgainIn = {
  client_id: string;
  purchase_bill_id: string;
};
export type routers__gst_tds__FiledIn = {
  client_id: string;
  gstin: string;
  period: string;
  filed_on: string;
  arn: string;
};
export type routers__gst_tds__MonthIn = {
  client_id: string;
  gstin: string;
  period: string;
};
export type routers__gstr1a__FiledIn = {
  client_id: string;
  period: string;
  gstin?: string | null;
  arn: string;
  filed_on: string;
  entered: string[];
};
export type routers__gstr1a__MonthIn = {
  client_id: string;
  period: string;
  gstin?: string | null;
};
export type routers__gstr5__FiledIn = {
  client_id: string;
  gstin: string;
  period: string;
  filed_on: string;
  arn: string;
};
export type routers__gstr5__MonthIn = {
  client_id: string;
  gstin: string;
  period: string;
};
export type routers__income_tax_notices__NoticeIn = {
  client_id: string;
  section?: string | null;
  assessment_year?: string | null;
  received_on: string;
  response_due_date?: string | null;
  amount_demanded_paise?: number | null;
  reference_no?: string | null;
  notes?: string | null;
  status?: "open" | "in_progress" | "responded" | "closed" | "appeal";
};
export type routers__income_tax_notices__StatusIn = {
  status: "open" | "in_progress" | "responded" | "closed" | "appeal";
};
export type routers__isd__FiledIn = {
  client_id: string;
  gstin: string;
  period: string;
  filed_on: string;
  arn: string;
};
export type routers__isd__MonthIn = {
  client_id: string;
  gstin: string;
  period: string;
};
export type routers__itr_workspace__CreateFilingRequest = {
  client_id: string;
  financial_year: string;
  assessment_year: string;
  itr_form: string;
  computation_snapshot_id?: string | null;
  notes?: string | null;
  return_type: string;
  original_filing_id?: string | null;
  original_acknowledgement_number?: string | null;
  original_filing_date?: string | null;
  form_facts?: string[];
  form_facts_checked?: boolean;
};
export type routers__loan_schedules__ScheduleIn = {
  source: "lenders_own" | "worked_out";
  principal_account_id: string;
  interest_account_id: string;
  lender_is_a_bank?: boolean | null;
  rows?: InstalmentIn[] | null;
  file_name?: string | null;
  balance_paise?: number | null;
  annual_rate_bps?: number | null;
  first_due_on?: string | null;
  instalment_paise?: number | null;
  months?: number | null;
};
export type routers__loans_and_deposits__LoanIn = {
  client_id: string;
  loan_type: "term_loan" | "overdraft" | "cc" | "home_loan" | "vehicle_loan" | "personal_loan" | "other";
  lender_name: string;
  account_number?: string | null;
  principal_paise: number;
  outstanding_paise: number;
  interest_rate_percent: number | string;
  emi_paise?: number | null;
  disbursement_date: string;
  maturity_date?: string | null;
  notes?: string | null;
};
export type routers__mca_workspace__CreateFilingRequest = {
  client_id: string;
  company_id?: string | null;
  form_type: string;
  cin?: string | null;
  status?: "not_started" | "overdue";
  financial_year?: string | null;
  period?: string | null;
  due_date: string;
  description?: string | null;
};
export type routers__narration_templates__TemplateIn = {
  client_id: string;
  narration?: string | null;
};
export type routers__price_lists__AssignIn = {
  client_id: string;
  customer_id: string;
  price_list_id?: string | null;
};
export type routers__questionnaires__AskAgainIn = {
  words?: string | null;
};
export type routers__recurring_journals__TemplateIn = {
  client_id: string;
  name: string;
  frequency: string;
  day_of_month?: number;
  narration?: string | null;
  start_date: string;
  end_date?: string | null;
  next_run_date?: string | null;
  status?: string;
  lines: TemplateLineIn[];
};
export type routers__relationships__LoanIn = {
  client_id: string;
  entity_id: string;
  loan_type: string;
  principal_paise: number;
  interest_rate: number;
  sanction_date?: string | null;
  due_date?: string | null;
  notes?: string | null;
};
export type routers__salary_tds_certificates__AssignIn = {
  employee_id?: string | null;
};
export type routers__scheduled_reports__ScheduleIn = {
  client_id: string;
  report_type: string;
  frequency: string;
  day_of_month: number;
  recipients: string[];
};
export type routers__scheduled_reports__SendIn = {
  recipients?: string[] | null;
};
export type routers__task_templates__TemplateUpdate = {
  name?: string | null;
  description?: string | null;
  default_priority?: string | null;
  estimated_hours?: number | null;
  tags?: string[] | null;
  default_assignee_role?: string | null;
  checklist?: string[] | null;
};
export type routers__tds_statement_file__PersonIn = {
  client_id: string;
  name: string;
  designation: string;
  pan: string;
  address: string;
  city: string;
  state: string;
  pincode: string;
  email: string;
  mobile: string;
  deductor_category?: string | null;
};

export interface RouteBodies {
  "PATCH /api/accounting/accounts/{account_id}": AccountUpdateIn;
  "PATCH /api/accounting/journal/{entry_id}": JournalEntryUpdateIn;
  "PATCH /api/assignments/access": AccessBody;
  "PATCH /api/assignments/last-day": LastDayBody;
  "PATCH /api/banking/accounts/{account_id}": BankAccountUpdateIn;
  "PATCH /api/banking/reconciliations/{recon_id}": ReconciliationUpdateIn;
  "PATCH /api/banking/rules/{rule_id}": MatchingRuleUpdateIn;
  "PATCH /api/banking/transactions/{txn_id}": TransactionAccountIn;
  "PATCH /api/billing/schedules/{schedule_id}": BillingScheduleUpdateIn;
  "PATCH /api/bills-of-entry/{be_id}": BillOfEntryUpdateIn;
  "PATCH /api/client-documents/{doc_id}": DocumentDetailsIn;
  "PATCH /api/clients/{client_id}": ClientUpdate;
  "PATCH /api/clients/{client_id}/instructions/{instruction_id}": InstructionUpdateIn;
  "PATCH /api/compliance/calendar/{record_id}/filed": MarkFiledIn;
  "PATCH /api/copilot/conversations/{conversation_id}": ConversationRenameIn;
  "PATCH /api/cost-centres/{centre_id}": CostCentreUpdateIn;
  "PATCH /api/credit-notes/{cn_id}": CreditNoteUpdateIn;
  "PATCH /api/customers/{customer_id}": CustomerUpdateIn;
  "PATCH /api/data-protection/breaches/{breach_id}": BreachChange;
  "PATCH /api/data-protection/requests/{request_id}": RequestChange;
  "PATCH /api/debit-notes/{dn_id}": DebitNoteUpdateIn;
  "PATCH /api/document-intelligence-v2/notices/{notice_id}/reading": CorrectNoticeReadingRequest;
  "PATCH /api/document-intelligence-v2/notices/{notice_id}/status": UpdateNoticeStatusRequest;
  "PATCH /api/dsc/{dsc_id}": DSCUpdate;
  "PATCH /api/engagement-letters/templates/{template_id}": routers__engagement_letters__TemplateUpdate;
  "PATCH /api/engagement-letters/{engagement_id}": routers__engagement_letters__EngagementUpdate;
  "PATCH /api/engagement-letters/{engagement_id}/recipient": RecipientIn;
  "PATCH /api/engagements/{engagement_id}": routers__engagements__EngagementUpdate;
  "PATCH /api/eway-bill/records/{record_id}": CompleteEWayBillRequest;
  "PATCH /api/firm-hsn-library/{library_id}": FirmHsnLibraryUpdateIn;
  "PATCH /api/firms/profile": FirmProfileIn;
  "PATCH /api/fixed-assets/{asset_id}": FixedAssetUpdateIn;
  "PATCH /api/fixed-assets/{asset_id}/dispose": DisposalIn;
  "PATCH /api/gst-workspace/gstr1/{return_id}/status": UpdateStatusRequest;
  "PATCH /api/gst-workspace/gstr3b/{return_id}/status": UpdateStatusRequest;
  "PATCH /api/identity/me": MyProfileBody;
  "PATCH /api/identity/users/{user_id}/role": RoleBody;
  "PATCH /api/income-tax/notices/{notice_id}": routers__income_tax_notices__StatusIn;
  "PATCH /api/income-tax/tax-audits/{audit_id}": TaxAuditFields;
  "PATCH /api/inventory/count-sessions/{session_id}": StockCountSaveIn;
  "PATCH /api/itr/disallowances/{disallowance_id}/status": DisallowanceStatusRequest;
  "PATCH /api/lifecycle/leads/{lead_id}": LeadUpdateIn;
  "PATCH /api/lifecycle/onboarding/{workflow_id}/status": OnboardingStatusIn;
  "PATCH /api/lifecycle/onboarding/{workflow_id}/tasks/{task_id}": TaskStatusIn;
  "PATCH /api/lifecycle/proposals/{proposal_id}/status": ProposalStatusIn;
  "PATCH /api/lifecycle/renewals/{renewal_id}/status": RenewalStatusIn;
  "PATCH /api/mca-workspace/companies/{company_id}": UpdateCompanyRequest;
  "PATCH /api/mca-workspace/directors/{director_id}": UpdateDirectorRequest;
  "PATCH /api/mca-workspace/filings/{filing_id}/status": UpdateFilingStatusRequest;
  "PATCH /api/memory/anomalies/{anomaly_id}/status": object;
  "PATCH /api/payroll/clients/{client_id}/remittances/{remittance_id}/payment": RemittancePaymentIn;
  "PATCH /api/payroll/employees/{employee_id}": EmployeeUpdateIn;
  "PATCH /api/payroll/tax-certificates/{certificate_id}": routers__salary_tds_certificates__AssignIn;
  "PATCH /api/post-dated-cheques/{cheque_id}": PostDatedChequePatchIn;
  "PATCH /api/practice/identity": PracticeIdentityUpdate;
  "PATCH /api/price-lists/groups/{group_id}": CustomerGroupPatchIn;
  "PATCH /api/price-lists/{list_id}": PriceListPatchIn;
  "PATCH /api/purchase-bills/{bill_id}": PurchaseBillUpdateIn;
  "PATCH /api/purchase-credit-notes/{pcn_id}": PurchaseCreditNoteUpdateIn;
  "PATCH /api/purchase-cycle/orders/{order_id}": PurchaseOrderUpdateIn;
  "PATCH /api/purchase-cycle/receipts/{receipt_id}": GoodsReceiptUpdateIn;
  "PATCH /api/purchase-payments/{payment_id}/allocate": PurchasePaymentAllocationsUpdateIn;
  "PATCH /api/receipts/{receipt_id}/allocate": ReceiptAllocationsUpdateIn;
  "PATCH /api/recurring-journals/{template_id}": TemplateUpdateIn;
  "PATCH /api/relationships/cross-client-matches/{match_id}/review": CrossMatchReviewIn;
  "PATCH /api/relationships/entities/{entity_id}": EntityUpdateIn;
  "PATCH /api/sales-cycle/challans/{challan_id}": DeliveryChallanUpdateIn;
  "PATCH /api/sales-cycle/orders/{order_id}": SalesOrderUpdateIn;
  "PATCH /api/sales-cycle/quotations/{quotation_id}": QuotationUpdateIn;
  "PATCH /api/sales-debit-notes/{sdn_id}": SalesDebitNoteUpdateIn;
  "PATCH /api/sales-invoices/{invoice_id}": SalesInvoiceUpdateIn;
  "PATCH /api/scheduled-reports/schedules/{schedule_id}": ScheduleSwitchIn;
  "PATCH /api/service-catalogue/{service_id}": ServiceCatalogueUpdateIn;
  "PATCH /api/settings/invoice-templates/{template_id}": InvoiceTemplateUpdate;
  "PATCH /api/tasks/{task_id}": TaskUpdate;
  "PATCH /api/tasks/{task_id}/checklist/{item_id}": ChecklistTickIn;
  "PATCH /api/tds-workspace/deductions/{deduction_id}": UpdateDeductionRequest;
  "PATCH /api/tds-workspace/returns/{return_id}/status": UpdateReturnStatusRequest;
  "PATCH /api/time-entries/{entry_id}": EntryUpdate;
  "PATCH /api/timeline/events/{event_id}/pin": TimelinePinIn;
  "PATCH /api/vendors/{vendor_id}": VendorUpdateIn;
  "PATCH /api/workflows/templates/{template_id}": WorkflowTemplateUpdate;
  "PATCH /api/year-end/engagements/{engagement_id}/udin": EngagementUdinIn;
  "PATCH /api/year-end/{engagement_id}/adjustments/{adjustment_id}": AdjustmentUpdateIn;
  "PATCH /api/year-end/{engagement_id}/checklist/{item_id}": ChecklistItemUpdateIn;
  "PATCH /api/year-end/{engagement_id}/notes/{note_id}": NoteUpdateIn;
  "POST /api/accounting/accounts": AccountIn;
  "POST /api/accounting/accounts/import": AccountImportIn;
  "POST /api/accounting/fixed-deposits": DepositIn;
  "POST /api/accounting/journal": JournalEntryIn;
  "POST /api/accounting/journal/{entry_id}/reverse": JournalReversalIn;
  "POST /api/accounting/loans": routers__loans_and_deposits__LoanIn;
  "POST /api/accounting/schedule-iii/ageing/classify": AgeingClassifyIn;
  "POST /api/accounting/trial-balance/import": TrialBalanceImportIn;
  "POST /api/accounting/vouchers/import": VoucherImportIn;
  "POST /api/accounting/year-lock": YearLockIn;
  "POST /api/accounting/year-lock/pin-reset": YearLockPinResetIn;
  "POST /api/advance-vouchers": AdvanceVoucherIn;
  "POST /api/advance-vouchers/preview": AdvanceVoucherIn;
  "POST /api/ais/records": ManualLineRequest;
  "POST /api/ais/uploads": UploadRequest;
  "POST /api/approvals": RequestBody;
  "POST /api/approvals/access-requests": AccessRequestBody;
  "POST /api/approvals/client-requests": ClientAccessBody;
  "POST /api/approvals/{request_id}/approve": ApproveBody | null | undefined;
  "POST /api/approvals/{request_id}/reject": RejectBody;
  "POST /api/assignments": AssignmentBody;
  "POST /api/assistant": AssistantRequest;
  "POST /api/assistant/draft-figures": DraftFigures;
  "POST /api/banking/accounts": BankAccountIn;
  "POST /api/banking/accounts/{bank_account_id}/foreign-entries": ForeignBankEntryIn;
  "POST /api/banking/accounts/{bank_account_id}/foreign-entries/preview": ForeignBankEntryIn;
  "POST /api/banking/entries/pass-ready": EntriesPassReadyIn;
  "POST /api/banking/entries/redraft": EntriesRedraftIn;
  "POST /api/banking/reconciliations": ReconciliationCreateIn;
  "POST /api/banking/reconciliations/{recon_id}/preview": ReconcileItemsIn;
  "POST /api/banking/reconciliations/{recon_id}/reconcile": ReconcileItemsIn;
  "POST /api/banking/reconciliations/{recon_id}/reopen": ReconciliationReopenIn;
  "POST /api/banking/reconciliations/{recon_id}/unreconcile": ReconcileItemsIn;
  "POST /api/banking/rules": MatchingRuleIn;
  "POST /api/banking/transactions/batch-exclude": BankBatchIn;
  "POST /api/banking/transactions/batch-include": BankBatchIn;
  "POST /api/banking/transactions/{txn_id}/attachments": BankAttachmentIn;
  "POST /api/banking/transactions/{txn_id}/attachments/remove": BankAttachmentRemoveIn;
  "POST /api/banking/transactions/{txn_id}/match": MatchIn;
  "POST /api/banking/transactions/{txn_id}/match-multi": BankMatchMultiIn;
  "POST /api/banking/transactions/{txn_id}/pass": PassEntryIn | null | undefined;
  "POST /api/banking/transactions/{txn_id}/returned-cheque": ReturnedChequeIn;
  "POST /api/banking/transactions/{txn_id}/tie": BankTieIn;
  "POST /api/banking/transactions/{txn_id}/transfer-pair": BankTransferPairIn;
  "POST /api/billing/schedules": BillingScheduleIn;
  "POST /api/billing/time-invoices": TimeInvoiceCreateIn;
  "POST /api/billing/time-invoices/preview": TimeInvoiceIn;
  "POST /api/bills-of-entry": BillOfEntryIn;
  "POST /api/bills-of-entry/{be_id}/duty-payment": DutyPaymentIn;
  "POST /api/bills-of-entry/{be_id}/refunds": DutyRefundIn;
  "POST /api/bills-of-entry/{be_id}/refunds/{refund_id}/outcome": DutyRefundOutcomeIn;
  "POST /api/bills-of-materials": BillOfMaterialsIn;
  "POST /api/bills-of-materials/{recipe_id}/archive": BillOfMaterialsArchiveIn;
  "POST /api/chart-groups": ChartGroupIn;
  "POST /api/chart-groups/from-headings": HeadingsIn;
  "POST /api/client-documents/types": DocumentTypeIn;
  "POST /api/client-gst-registrations": RegistrationIn;
  "POST /api/client-gst-registrations/{registration_id}/close": CloseRegistrationIn;
  "POST /api/clients": ClientCreate;
  "POST /api/clients/{client_id}/instructions": InstructionCreateIn;
  "POST /api/compliance/calendar": CalendarEntryIn;
  "POST /api/compliance/obligations/generate": GenerateBody | null | undefined;
  "POST /api/compliance/obligations/{record_id}/assign": AssignBody;
  "POST /api/compliance/obligations/{record_id}/mark-filed": MarkFiledBody;
  "POST /api/compliance/obligations/{record_id}/not-required": ReopenBody;
  "POST /api/compliance/obligations/{record_id}/reopen": ReopenBody;
  "POST /api/compliance/obligations/{record_id}/required-again": ReopenBody;
  "POST /api/compliance/obligations/{record_id}/transition": TransitionBody;
  "POST /api/consolidation/adjustments": AdjustmentIn;
  "POST /api/consolidation/members": MemberIn;
  "POST /api/copilot/conversations": ConversationCreateIn;
  "POST /api/copilot/conversations/{conversation_id}/messages": MessageIn;
  "POST /api/copilot/messages/{message_id}/feedback": FeedbackIn;
  "POST /api/cost-centres": CostCentreIn;
  "POST /api/cost-centres/shared-costs": SharedCostIn;
  "POST /api/credit-notes/": CreditNoteIn;
  "POST /api/credits-held/{party}/{party_id}/refund": RefundIn;
  "POST /api/credits-held/{party}/{party_id}/refund/preview": RefundPlanIn;
  "POST /api/customer-statements/email": StatementEmailIn;
  "POST /api/customers/": CustomerIn;
  "POST /api/customers/bulk": CustomerBulkIn;
  "POST /api/cwip": ProjectIn;
  "POST /api/cwip/{cwip_id}/capitalise": CapitaliseIn;
  "POST /api/cwip/{cwip_id}/costs": CostIn;
  "POST /api/data-export/jobs": ExportJobIn;
  "POST /api/data-protection/breaches": BreachIn;
  "POST /api/data-protection/requests": RequestIn;
  "POST /api/data-protection/requests/{request_id}/answer": AnswerIn;
  "POST /api/data-protection/requests/{request_id}/answer.pdf": AnswerLetterIn;
  "POST /api/debit-notes/": DebitNoteIn;
  "POST /api/document-acceptance/documents/{document_id}": AskIn;
  "POST /api/document-intelligence-v2/notices/extract": ExtractNoticeRequest;
  "POST /api/dsc": DSCCreate;
  "POST /api/dsc/{dsc_id}/renew": DSCRenew;
  "POST /api/ecommerce-operator/amendments": AmendmentIn;
  "POST /api/ecommerce-operator/supplies": SupplyIn;
  "POST /api/ecommerce-operator/unregistered-amendments": UnregisteredAmendmentIn;
  "POST /api/ecommerce-operator/unregistered-supplies": UnregisteredSupplyIn;
  "POST /api/einvoice/import": ImportIrnsRequest;
  "POST /api/einvoice/records": CreateEInvoiceRequest;
  "POST /api/einvoice/records/{record_id}/cancel": CancelIRNRequest;
  "POST /api/einvoice/records/{record_id}/irn-generated": RecordIRNRequest;
  "POST /api/einvoice/upload-file": PortalFileRequest;
  "POST /api/engagement-letters": EngagementIn;
  "POST /api/engagement-letters/templates": routers__engagement_letters__TemplateIn;
  "POST /api/engagement-letters/{engagement_id}/regenerate-link": RegenerateLinkIn | null | undefined;
  "POST /api/engagement-letters/{engagement_id}/reject": RejectIn;
  "POST /api/engagement-letters/{engagement_id}/resend": ResendIn | null | undefined;
  "POST /api/engagement-letters/{engagement_id}/send": routers__engagement_letters__SendIn | null | undefined;
  "POST /api/engagement-letters/{engagement_id}/sign": SignIn;
  "POST /api/engagements": EngagementCreate;
  "POST /api/eway-bill/records": CreateEWayBillRequest;
  "POST /api/eway-bill/records/{record_id}/cancel": CancelEWBRequest;
  "POST /api/eway-bill/records/{record_id}/extend": ExtendEWBRequest;
  "POST /api/eway-bill/records/{record_id}/generated": RecordEWBGeneratedRequest;
  "POST /api/eway-bill/upload-file": BulkFileRequest;
  "POST /api/eway-bill/vehicle-file": VehicleFileRequest;
  "POST /api/filing-demo/{flow}/preview": PreviewRequest;
  "POST /api/filing-demo/{flow}/record": RecordRequest;
  "POST /api/firm-hsn-library/": FirmHsnLibraryIn;
  "POST /api/firm-hsn-library/bulk": FirmHsnLibraryBulkIn;
  "POST /api/firm-hsn-library/bulk-delete": FirmHsnLibraryBulkDeleteIn;
  "POST /api/firm-hsn-rate-history/": FirmHsnRateHistoryIn;
  "POST /api/fixed-assets": FixedAssetIn;
  "POST /api/fixed-assets/amortisation-reclassification": AmortisationReclassIn;
  "POST /api/fixed-assets/opening-register": OpeningRegisterIn;
  "POST /api/fixed-assets/run-depreciation": DepreciationRunIn;
  "POST /api/fixed-assets/valuations": RevaluationIn | ImpairmentIn | ImpairmentReversalIn | SurplusTransferIn;
  "POST /api/fixed-assets/valuations/preview": RevaluationIn | ImpairmentIn | ImpairmentReversalIn | SurplusTransferIn;
  "POST /api/fixed-assets/verifications": CountIn;
  "POST /api/fixed-assets/{asset_id}/depreciate": DepreciationIn;
  "POST /api/fixed-assets/{asset_id}/gst-uses": GstUseChangeIn;
  "POST /api/fixed-assets/{asset_id}/movements": MovementIn;
  "POST /api/fixed-assets/{asset_id}/shift-days": ShiftDaysIn;
  "POST /api/fixed-assets/{asset_id}/split": SplitIn;
  "POST /api/foreign-advances/{kind}/{paid_id}/apply": ApplyIn;
  "POST /api/foreign-advances/{kind}/{paid_id}/preview": ApplyIn;
  "POST /api/form-26as/reconcile": RunReconRequest;
  "POST /api/form-26as/uploads": CreateUploadRequest;
  "POST /api/form-26as/uploads/{upload_id}/parse": ParseRequest;
  "POST /api/fx-revaluation/preview": object | undefined;
  "POST /api/fx-revaluation/run": object;
  "POST /api/gst-tds/credits": TaxTakenIn;
  "POST /api/gst-tds/credits/{credit_id}/accepted": AcceptedIn;
  "POST /api/gst-tds/deductions/bill": FromABillIn;
  "POST /api/gst-tds/deductions/correct": SaidAgainIn;
  "POST /api/gst-tds/deductions/document": DocumentIn;
  "POST /api/gst-tds/deducts-on": DeductsOnIn;
  "POST /api/gst-tds/filed": routers__gst_tds__FiledIn;
  "POST /api/gst-tds/filed/take-back": routers__gst_tds__MonthIn;
  "POST /api/gst-tds/not-due": NotDueIn;
  "POST /api/gst-tds/not-due/ask-again": routers__gst_tds__AskAgainIn;
  "POST /api/gst-workspace/gstr1": SaveGSTR1Request;
  "POST /api/gst-workspace/gstr1/build": GSTR1FromBooksRequest;
  "POST /api/gst-workspace/gstr1a/close": routers__gstr1a__MonthIn;
  "POST /api/gst-workspace/gstr1a/filed": routers__gstr1a__FiledIn;
  "POST /api/gst-workspace/gstr1a/open": routers__gstr1a__MonthIn;
  "POST /api/gst-workspace/gstr2b/bulk": GSTR2BBulkRequest;
  "POST /api/gst-workspace/gstr2b/differences/decisions": VarianceDecisionIn;
  "POST /api/gst-workspace/gstr2b/inspect": GSTR2BUploadRequest;
  "POST /api/gst-workspace/gstr2b/upload": GSTR2BUploadRequest;
  "POST /api/gst-workspace/gstr3b": SaveGSTR3BRequest;
  "POST /api/gst-workspace/gstr3b/build": models__gst_from_books__FromBooksRequest;
  "POST /api/gst-workspace/gstr9": GSTR9In;
  "POST /api/gst-workspace/gstr9/save-working": GSTR9FromWorkingIn;
  "POST /api/gst-workspace/gstr9/working": GSTR9WorkingIn;
  "POST /api/gst-workspace/iff/furnished": IffFurnishedIn;
  "POST /api/gst-workspace/iff/furnished/{record_id}/take-back": IffTakeBackIn;
  "POST /api/gst-workspace/itc/register/reclaim": ITCReclaimIn;
  "POST /api/gst-workspace/itc/register/reversal": ITCReversalIn;
  "POST /api/gst-workspace/itc/reversal-entry": ReversalEntryIn;
  "POST /api/gst-workspace/itc/rule-42": Rule42PeriodIn;
  "POST /api/gst-workspace/itc/rule-42/year": Rule42YearIn;
  "POST /api/gst-workspace/itc/rule37a/supplier-filing": SupplierFilingIn;
  "POST /api/gst/classify": TransactionClassifyRequest;
  "POST /api/gst/gstr1/from-books": GSTR1FromBooksRequest;
  "POST /api/gst/gstr1/with-amendments": models__gst_from_books__FromBooksRequest;
  "POST /api/gst/gstr3b/from-books": models__gst_from_books__FromBooksRequest;
  "POST /api/gstr4-annual/b2b-rc-supplies": B2BSupplyIn;
  "POST /api/gstr4-annual/b2b-supplies": B2BSupplyIn;
  "POST /api/gstr4-annual/import-of-services": ImportOfServiceIn;
  "POST /api/gstr4-annual/urp-supplies": UrpSupplyIn;
  "POST /api/gstr5/filed": routers__gstr5__FiledIn;
  "POST /api/gstr5/filed/take-back": routers__gstr5__MonthIn;
  "POST /api/gstr9c/expense-lines": ExpenseLineIn;
  "POST /api/gstr9c/rate-wise-lines": RateWiseLineIn;
  "POST /api/gstr9c/reconciliation": ReconciliationIn;
  "POST /api/guide/where": WhereIn;
  "POST /api/health/alerts/{alert_id}/resolve": AlertResolveIn;
  "POST /api/health/scores/{client_id}/override": OverrideIn;
  "POST /api/identity/accept-invite": AcceptInviteBody;
  "POST /api/identity/accept-invite/session": InviteSessionBody;
  "POST /api/identity/login-event": LoginEventBody;
  "POST /api/identity/users": CreateUserBody;
  "POST /api/income-tax/advance-tax": SaveAdvanceTaxRequest;
  "POST /api/income-tax/advance-tax/compute": ComputeAdvanceTaxRequest;
  "POST /api/income-tax/book-to-tax-bridge": BookToTaxBridgeRequest;
  "POST /api/income-tax/capital-gains": CreateCapitalGainsRequest;
  "POST /api/income-tax/capital-gains/compute": ComputeCapitalGainsRequest;
  "POST /api/income-tax/capital-gains/{record_id}/reinvestments": ReinvestmentIn;
  "POST /api/income-tax/compute": ComputeITRRequest;
  "POST /api/income-tax/interest/234ab": ComputeSection234ABRequest;
  "POST /api/income-tax/notices": routers__income_tax_notices__NoticeIn;
  "POST /api/income-tax/presumptive/44ad": Compute44ADRequest;
  "POST /api/income-tax/presumptive/44ada": Compute44ADARequest;
  "POST /api/income-tax/presumptive/44ae": Compute44AERequest;
  "POST /api/income-tax/self-assessment": SelfAssessmentChallanIn;
  "POST /api/income-tax/tax-audits": TaxAuditIn;
  "POST /api/inventory/batches": BatchIn;
  "POST /api/inventory/count-sessions": StockCountOpenIn;
  "POST /api/inventory/godowns": GodownIn;
  "POST /api/inventory/items/{service_catalogue_id}/adjust": StockAdjustmentIn;
  "POST /api/inventory/items/{service_catalogue_id}/write-off-credit": WriteOffCreditIn;
  "POST /api/inventory/items/{service_catalogue_id}/writedown": NrvWritedownIn;
  "POST /api/inventory/items/{service_catalogue_id}/writedown-preview": NrvWritedownPreviewIn;
  "POST /api/inventory/nrv-review/post": NrvReviewPostIn;
  "POST /api/inventory/nrv-review/preview": NrvReviewSheetIn;
  "POST /api/inventory/stock-effects/retry": StockEffectRetryIn;
  "POST /api/inventory/stock-effects/settle": StockEffectSettleIn;
  "POST /api/inventory/transfer": TransferIn;
  "POST /api/inventory/transfer-supplies/{supply_id}/invoice": TransferInvoiceIn;
  "POST /api/isd/filed": routers__isd__FiledIn;
  "POST /api/isd/filed/take-back": routers__isd__MonthIn;
  "POST /api/isd/issue": IssueIn;
  "POST /api/isd/put-right": PutRightIn;
  "POST /api/isd/received": ReceivedIn;
  "POST /api/isd/recipient-year": RecipientYearIn;
  "POST /api/isd/recipient/remove": PlaceIn;
  "POST /api/isd/take-back": routers__isd__MonthIn;
  "POST /api/isd/transfers": PassIn;
  "POST /api/isd/used-by": UsedByIn;
  "POST /api/itr/bf-losses": BFLossRequest;
  "POST /api/itr/bf-losses/{loss_id}/assessment": AssessmentRequest;
  "POST /api/itr/bf-losses/{loss_id}/uses/{entry_id}/take-back": TakeBackRequest;
  "POST /api/itr/bf-losses/{loss_id}/year-use": YearUseRequest;
  "POST /api/itr/deductions": DeductionClaimRequest;
  "POST /api/itr/disallowances": DisallowanceRequest;
  "POST /api/itr/filings": routers__itr_workspace__CreateFilingRequest;
  "POST /api/itr/filings/{filing_id}/acknowledge": AcknowledgementRequest;
  "POST /api/itr/filings/{filing_id}/computation": PinComputationRequest;
  "POST /api/itr/filings/{filing_id}/transition": TransitionFilingRequest;
  "POST /api/itr/filings/{filing_id}/verification": VerificationRequest;
  "POST /api/itr/filings/{filing_id}/verification/take-back": TakeBackVerificationRequest;
  "POST /api/itr/season/compute": SeasonComputeRequest;
  "POST /api/itr/snapshots": SnapshotRequest;
  "POST /api/kept-documents/asset-valuation/{record_id}": KeepIn;
  "POST /api/kept-documents/asset-valuation/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/credit-note/{record_id}": KeepIn;
  "POST /api/kept-documents/credit-note/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/customer/{record_id}": KeepIn;
  "POST /api/kept-documents/customer/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/debit-note/{record_id}": KeepIn;
  "POST /api/kept-documents/debit-note/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/fixed-asset/{record_id}": KeepIn;
  "POST /api/kept-documents/fixed-asset/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/quotation/{record_id}": KeepIn;
  "POST /api/kept-documents/quotation/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/receipt/{record_id}": KeepIn;
  "POST /api/kept-documents/receipt/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/sales-order/{record_id}": KeepIn;
  "POST /api/kept-documents/sales-order/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/supplier-payment/{record_id}": KeepIn;
  "POST /api/kept-documents/supplier-payment/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/supplier/{record_id}": KeepIn;
  "POST /api/kept-documents/supplier/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/task/{record_id}": KeepIn;
  "POST /api/kept-documents/task/{record_id}/remove": TakeOffIn;
  "POST /api/kept-documents/tds-challan/{record_id}": KeepIn;
  "POST /api/kept-documents/tds-challan/{record_id}/remove": TakeOffIn;
  "POST /api/knowledge/articles": ArticleCreateIn;
  "POST /api/knowledge/articles/{article_id}/versions": ArticleEditIn;
  "POST /api/late-interest/drafts": LateInterestDraftIn;
  "POST /api/lifecycle/leads": LeadIn;
  "POST /api/lifecycle/leads/{lead_id}/convert": LeadConvertIn;
  "POST /api/lifecycle/onboarding": OnboardingIn;
  "POST /api/lifecycle/onboarding/checklist": ChecklistStartIn;
  "POST /api/lifecycle/proposals": ProposalIn;
  "POST /api/lifecycle/proposals/{proposal_id}/link": ProposalLinkIn | null | undefined;
  "POST /api/lifecycle/renewals": RenewalIn;
  "POST /api/llp/{client_id}/partners": LlpPartnerIn;
  "POST /api/mca-workspace/companies": CreateCompanyRequest;
  "POST /api/mca-workspace/directors": CreateDirectorRequest;
  "POST /api/mca-workspace/filings": routers__mca_workspace__CreateFilingRequest;
  "POST /api/month-summary/send": SendMonthSummaryIn;
  "POST /api/narration-templates": routers__narration_templates__TemplateIn;
  "POST /api/notifications": NotificationCreate;
  "POST /api/onboarding/firm": FirmCreate;
  "POST /api/opening-documents": OpeningDocumentIn;
  "POST /api/opening-documents/bulk": OpeningDocumentBulkIn;
  "POST /api/payments/links": CreateLinkBody;
  "POST /api/payroll/claims/flexible/{plan_id}/pay-what-is-left": ClaimMonthIn;
  "POST /api/payroll/claims/kinds": ClaimKindIn;
  "POST /api/payroll/claims/{claim_id}/cancel": ClaimCancelIn;
  "POST /api/payroll/claims/{claim_id}/decide": ClientClaimDecisionIn;
  "POST /api/payroll/claims/{claim_id}/month": ClaimMonthIn;
  "POST /api/payroll/clients/{client_id}/ecr-months": DeclaredMonthIn;
  "POST /api/payroll/clients/{client_id}/remittances": RemittanceIn;
  "POST /api/payroll/declarations/{declaration_id}/verify": DeclarationVerifyIn;
  "POST /api/payroll/employees": EmployeeIn;
  "POST /api/payroll/employees/import": EmployeeImportIn;
  "POST /api/payroll/employees/{employee_id}/after-leaving": AfterLeavingIn;
  "POST /api/payroll/employees/{employee_id}/after-leaving/record": AfterLeavingIn;
  "POST /api/payroll/employees/{employee_id}/arrears-relief": ArrearsReliefIn;
  "POST /api/payroll/employees/{employee_id}/in-lieu-relief": InLieuReliefIn;
  "POST /api/payroll/employees/{employee_id}/loans": EmployeeLoanIn;
  "POST /api/payroll/employees/{employee_id}/perquisites/value": PerquisiteValuationIn;
  "POST /api/payroll/employees/{employee_id}/portal-invite": EmployeePortalInviteIn;
  "POST /api/payroll/employees/{employee_id}/salary-revisions": SalaryRevisionIn;
  "POST /api/payroll/employees/{employee_id}/settlement": SettlementIn;
  "POST /api/payroll/employees/{employee_id}/settlement/record": SettlementRecordIn;
  "POST /api/payroll/employer-nps": EmployerNpsIn;
  "POST /api/payroll/employer-nps/{choice_id}/stop": StopEmployerNpsIn;
  "POST /api/payroll/increments/{member_id}": CarryIn;
  "POST /api/payroll/leave/kinds": LeaveKindIn;
  "POST /api/payroll/leave/requests": LeaveRecordedIn;
  "POST /api/payroll/leave/requests/{request_id}/cancel": LeaveCancelIn;
  "POST /api/payroll/leave/requests/{request_id}/decide": LeaveDecisionIn;
  "POST /api/payroll/opening-positions/import": OpeningPositionsImportIn;
  "POST /api/payroll/other-employer-salary": OtherEmployerSalaryIn;
  "POST /api/payroll/pay-heads": PayHeadIn;
  "POST /api/payroll/pay-heads/amounts/{amount_id}/end": EndPayHeadIn;
  "POST /api/payroll/pay-heads/{head_id}/formula": PayHeadFormulaIn;
  "POST /api/payroll/pay-heads/{head_id}/formula-preview": PayHeadFormulaTryIn;
  "POST /api/payroll/pay-heads/{head_id}/give": GivePayHeadIn;
  "POST /api/payroll/portal-invites": PortalInvitesIn;
  "POST /api/payroll/runs": PayrollRunIn;
  "POST /api/payroll/runs/{run_id}/disburse": PayrollDisburseIn;
  "POST /api/payroll/runs/{run_id}/ecr/filed": ECRFiledIn;
  "POST /api/payroll/runs/{run_id}/esic/mapped-ips": MappedIPsIn;
  "POST /api/payroll/runs/{run_id}/finalize": ReleaseIn | null | undefined;
  "POST /api/payroll/runs/{run_id}/reverse": ReverseRunIn | null | undefined;
  "POST /api/payroll/salary-structures": SalaryStructureIn;
  "POST /api/payroll/salary-structures/{structure_id}/apply": ApplyStructureIn;
  "POST /api/payroll/tax-certificates/show": ShowIn;
  "POST /api/payroll/voluntary-pf": VoluntaryPfIn;
  "POST /api/payroll/voluntary-pf/{choice_id}/stop": StopVoluntaryPfIn;
  "POST /api/platform/firms/{firm_id}/purge-requests": PurgeNameBody;
  "POST /api/platform/firms/{firm_id}/suspend": SuspendBody;
  "POST /api/platform/gst-rates": EntryIn;
  "POST /api/platform/gst-rates/mark": MarkIn;
  "POST /api/platform/gst-rates/{entry_id}/end": EndIn;
  "POST /api/platform/purge-requests/{request_id}/confirm": PurgeNameBody;
  "POST /api/portal/accept-invite": AcceptPortalInviteBody;
  "POST /api/portal/clients/{client_id}/contacts": InviteContactBody;
  "POST /api/portal/data-rights/requests": PortalDataRequestIn;
  "POST /api/portal/document-requests": CreateDocRequestBody;
  "POST /api/portal/employee/accept-invite": AcceptEmployeeInviteBody;
  "POST /api/portal/employee/activation-session": MintEmployeeActivationSessionBody;
  "POST /api/portal/employee/claims/{claim_id}/decide": ClaimDecisionIn;
  "POST /api/portal/employee/data-rights/requests": PortalDataRequestIn;
  "POST /api/portal/employee/leave/requests": LeaveAskedIn;
  "POST /api/portal/employee/leave/requests/{request_id}/decide": ColleagueDecisionIn;
  "POST /api/portal/messages": SendMessageBody;
  "POST /api/portal/messages/read": MarkThreadReadBody;
  "POST /api/portal/self/messages": PortalMessageBody;
  "POST /api/portal/self/questions/{questionnaire_id}/send": AnswersIn;
  "POST /api/post-dated-cheques": PostDatedChequeIn;
  "POST /api/post-dated-cheques/{cheque_id}/cancel": CancelIn;
  "POST /api/post-dated-cheques/{cheque_id}/convert": ConvertIn;
  "POST /api/price-lists": PriceListIn;
  "POST /api/price-lists/groups": CustomerGroupIn;
  "POST /api/production-runs": ProductionRunIn;
  "POST /api/production-runs/{run_id}/post": ProductionRunActionIn;
  "POST /api/production-runs/{run_id}/reverse": ProductionRunReverseIn;
  "POST /api/public/demo-request": DemoRequestIn;
  "POST /api/public/document-acceptance/{token}/accept": AcceptIn;
  "POST /api/public/document-acceptance/{token}/decline": DeclineIn;
  "POST /api/public/engagement-letters/{token}/reject": RejectBody;
  "POST /api/public/engagement-letters/{token}/sign": SignBody;
  "POST /api/public/proposals/{token}/accept": AcceptBody;
  "POST /api/public/proposals/{token}/decline": DeclineBody;
  "POST /api/purchase-bills/": PurchaseBillIn;
  "POST /api/purchase-bills/bulk": _BulkPurchaseBillsIn;
  "POST /api/purchase-bills/from-2b": BillFrom2BIn;
  "POST /api/purchase-bills/inclusive-rate": BillInclusiveRateIn;
  "POST /api/purchase-bills/near-duplicates": NearDuplicateProbeIn;
  "POST /api/purchase-bills/tds-preview": PurchaseBillIn;
  "POST /api/purchase-bills/uploads/{item_id}/vendor": PickVendorIn;
  "POST /api/purchase-bills/{bill_id}/landed-costs": LandedCostIn;
  "POST /api/purchase-credit-notes/": PurchaseCreditNoteIn;
  "POST /api/purchase-cycle/orders": PurchaseOrderIn;
  "POST /api/purchase-cycle/orders/{order_id}/send": SendTradeDocumentIn;
  "POST /api/purchase-cycle/receipts": GoodsReceiptIn;
  "POST /api/purchase-cycle/received-not-billed": GoodsNotBilledIn;
  "POST /api/purchase-cycle/received-not-billed/working": GoodsNotBilledIn;
  "POST /api/purchase-payments": PurchasePaymentIn;
  "POST /api/purchase-payments/tds-preview": PurchasePaymentIn;
  "POST /api/purchase-payments/{payment_id}/cheque-returned": ChequeReturnedIn;
  "POST /api/purchase-payments/{payment_id}/reverse": JournalReversalIn;
  "POST /api/questionnaires": SendQuestionsIn;
  "POST /api/questionnaires/lists": QuestionListIn;
  "POST /api/questionnaires/{questionnaire_id}/ask-again": routers__questionnaires__AskAgainIn;
  "POST /api/questionnaires/{questionnaire_id}/work/{key}": TickIn;
  "POST /api/rcm-documents": IssueRcmDocumentIn;
  "POST /api/receipts/": ReceiptIn;
  "POST /api/receipts/{receipt_id}/cheque-returned": ChequeReturnedIn;
  "POST /api/receipts/{receipt_id}/reverse": JournalReversalIn;
  "POST /api/reconciliation/findings/{finding_id}/resolve": ResolveFindingRequest;
  "POST /api/reconciliation/verify": VerifyBooksRequest;
  "POST /api/recurring-invoices": RecurringTemplateIn;
  "POST /api/recurring-journals": routers__recurring_journals__TemplateIn;
  "POST /api/recurring-purchase-bills": RecurringBillTemplateIn;
  "POST /api/relationships/entities": EntityIn;
  "POST /api/relationships/entities/{entity_id}/roles": EntityRoleIn;
  "POST /api/relationships/entity-to-entity": EntityToEntityRelIn;
  "POST /api/relationships/loans": routers__relationships__LoanIn;
  "POST /api/relationships/properties": PropertyIn;
  "POST /api/relationships/relationships": RelationshipIn;
  "POST /api/returns-desk/gst/references": GstReferencesIn;
  "POST /api/returns-desk/mca/references": McaReferencesIn;
  "POST /api/returns-desk/tds/references": TdsReferencesIn;
  "POST /api/sales-cycle/challans": DeliveryChallanIn;
  "POST /api/sales-cycle/challans/{challan_id}/returns": ChallanReturnIn;
  "POST /api/sales-cycle/challans/{challan_id}/returns/{lot_id}/retract": ChallanLotRetractIn;
  "POST /api/sales-cycle/inclusive-rate": CycleInclusiveRateIn;
  "POST /api/sales-cycle/orders": SalesOrderIn;
  "POST /api/sales-cycle/quotations": QuotationIn;
  "POST /api/sales-cycle/quotations/{quotation_id}/send": SendTradeDocumentIn;
  "POST /api/sales-debit-notes/": SalesDebitNoteIn;
  "POST /api/sales-invoices/": SalesInvoiceIn;
  "POST /api/sales-invoices/bulk": _BulkInvoicesIn;
  "POST /api/sales-invoices/inclusive-rate": InclusiveRateIn;
  "POST /api/sales-invoices/tcs-preview": TcsPreviewIn;
  "POST /api/sales-invoices/{invoice_id}/resend": _SendInvoiceBody;
  "POST /api/sales-invoices/{invoice_id}/send": _SendInvoiceBody;
  "POST /api/scheduled-reports/runs/{run_id}/send": routers__scheduled_reports__SendIn;
  "POST /api/scheduled-reports/schedules": routers__scheduled_reports__ScheduleIn;
  "POST /api/service-catalogue/": ServiceCatalogueIn;
  "POST /api/service-catalogue/bulk": ServiceBulkIn;
  "POST /api/settings/email-templates": EmailTemplateUpsert;
  "POST /api/settings/invoice-templates": InvoiceTemplateCreate;
  "POST /api/signup/link": LinkRequest;
  "POST /api/signup/link/look": TokenBody;
  "POST /api/signup/link/session": TokenBody;
  "POST /api/staff-teams": TeamBody;
  "POST /api/staff-teams/{team_id}/clients": GiveBody;
  "POST /api/tally-migration/jobs": CreateJobRequest;
  "POST /api/tally-migration/jobs/{job_id}/import": ExecuteImportRequest;
  "POST /api/tally-migration/jobs/{job_id}/parse": ParseXMLRequest;
  "POST /api/task-recurring": RecurringCreate;
  "POST /api/task-templates": TemplateCreate;
  "POST /api/task-templates/{template_id}/instantiate": InstantiateRequest;
  "POST /api/tasks": TaskCreate;
  "POST /api/tasks/{task_id}/checklist": ChecklistItemIn;
  "POST /api/tasks/{task_id}/comments": CommentIn;
  "POST /api/tasks/{task_id}/dependencies": AddDependencyBody;
  "POST /api/tasks/{task_id}/tags": AddTagBody;
  "POST /api/tds-workspace/certificates": CreateCertificateRequest;
  "POST /api/tds-workspace/challans": CreateChallanRequest;
  "POST /api/tds-workspace/challans/{challan_id}/link-payment": LinkChallanPaymentRequest;
  "POST /api/tds-workspace/challans/{challan_id}/retract": RetractChallanRequest;
  "POST /api/tds-workspace/declarations": NoDeductionDeclarationIn;
  "POST /api/tds-workspace/declarations/{declaration_id}/withdraw": WithdrawDeclarationIn;
  "POST /api/tds-workspace/deductions": CreateDeductionRequest;
  "POST /api/tds-workspace/deductions/preview": CreateDeductionRequest;
  "POST /api/tds-workspace/form26as/upload": Form26ASUploadRequest;
  "POST /api/tds-workspace/lower-deduction-certificates": LowerDeductionCertificateRequest;
  "POST /api/tds-workspace/returns": CreateReturnRequest;
  "POST /api/tds-workspace/returns/build": BuildReturnRequest;
  "POST /api/tds/24q/from-books": models__tds_from_books__FromBooksRequest;
  "POST /api/tds/26q/from-books": models__tds_from_books__FromBooksRequest;
  "POST /api/tds/27eq/from-books": models__tds_from_books__FromBooksRequest;
  "POST /api/tds/27q/from-books": models__tds_from_books__FromBooksRequest;
  "POST /api/tds/challan-statements/{client_id}": ChallanStatementIn;
  "POST /api/tds/challan-statements/{client_id}/{statement_id}/filed": ChallanStatementFiledIn;
  "POST /api/tds/compute-amount": TDSAmountRequest;
  "POST /api/tds/statement-file": StatementFileRequest;
  "POST /api/time-entries": ManualEntryCreate;
  "POST /api/time-entries/start": StartTimerBody;
  "POST /api/timeline/events": TimelineEventIn;
  "POST /api/timesheets/mine/submit": WeekIn;
  "POST /api/timesheets/mine/take-back": WeekIn;
  "POST /api/timesheets/team/decide": DecisionIn;
  "POST /api/vendors/": VendorIn;
  "POST /api/vendors/bulk": VendorBulkIn;
  "POST /api/workflows/approvals/{approval_id}/respond": ApprovalResponseIn;
  "POST /api/workflows/templates": WorkflowTemplateIn;
  "POST /api/workflows/templates/{template_id}/trigger": object | undefined;
  "POST /api/xbrl/packages": CreatePackageRequest;
  "POST /api/year-end/engagements": EngagementCreateIn;
  "POST /api/year-end/engagements/{engagement_id}/reviews/approve": ReviewActionIn | undefined;
  "POST /api/year-end/engagements/{engagement_id}/reviews/final-approve": ReviewActionIn | undefined;
  "POST /api/year-end/engagements/{engagement_id}/reviews/reopen": ReviewActionIn | undefined;
  "POST /api/year-end/engagements/{engagement_id}/reviews/request-revision": ReviewActionIn | undefined;
  "POST /api/year-end/engagements/{engagement_id}/reviews/submit-for-review": ReviewActionIn | undefined;
  "POST /api/year-end/{engagement_id}/adjustments": AdjustmentCreateIn;
  "POST /api/year-end/{engagement_id}/adjustments/{adjustment_id}/approve": AdjustmentCommentIn | undefined;
  "POST /api/year-end/{engagement_id}/adjustments/{adjustment_id}/reject": AdjustmentRejectIn;
  "POST /api/year-end/{engagement_id}/exports/complete-pack": ExportRequestIn | undefined;
  "POST /api/year-end/{engagement_id}/exports/financial-statements": ExportRequestIn | undefined;
  "POST /api/year-end/{engagement_id}/exports/notes": ExportRequestIn | undefined;
  "POST /api/year-end/{engagement_id}/financial-statements/snapshot": SnapshotCreateIn | undefined;
  "PUT /api/accounting/budgets": AccountBudgetIn;
  "PUT /api/accounting/equity-shares": EquitySharesIn;
  "PUT /api/accounting/framework": AccountingFrameworkIn;
  "PUT /api/accounting/journal-approval": JournalApprovalIn;
  "PUT /api/accounting/ledger-uses": LedgerUseIn;
  "PUT /api/accounting/loans/{loan_id}/schedule": routers__loan_schedules__ScheduleIn;
  "PUT /api/accounting/report-basis": ReportBasisIn;
  "PUT /api/accounting/schedule-iii/ageing/unbilled-review": UnbilledReviewIn;
  "PUT /api/accounting/schedule-iii/ratios/explanation": RatioExplanationIn;
  "PUT /api/accounting/schedule-iii/ratios/inputs": RatioInputsIn;
  "PUT /api/ai-status/books": BooksSwitchIn;
  "PUT /api/ai-status/budget": AllowanceIn;
  "PUT /api/ai-status/limits": FinerLimitIn;
  "PUT /api/ais/computation-lines/{line_key}/decision": ComputationDecisionRequest;
  "PUT /api/ais/records/{record_id}/working": WorkingRequest;
  "PUT /api/banking/reconciliations/{recon_id}/adjustment": ReconciliationAdjustmentIn;
  "PUT /api/banking/transactions/{txn_id}/cost-centre": BankCostCentreIn;
  "PUT /api/banking/transactions/{txn_id}/memo": BankMemoIn;
  "PUT /api/banking/transactions/{txn_id}/payee": BankPayeeIn;
  "PUT /api/banking/transactions/{txn_id}/splits": BankSplitsIn;
  "PUT /api/billing/staff-billable-rates/{user_id}": StaffBillableRateIn;
  "PUT /api/billing/staff-cost-rates/{user_id}": StaffCostRateIn;
  "PUT /api/bills-of-materials/{recipe_id}": BillOfMaterialsIn;
  "PUT /api/chart-groups/accounts": AccountsInGroupIn;
  "PUT /api/chart-groups/{group_id}": ChartGroupChangeIn;
  "PUT /api/client-gst-registrations/turnover": TurnoverIn;
  "PUT /api/client-reminders/rule": ReminderRuleIn;
  "PUT /api/compliance/obligation-stages/{obligation_type}": StageListIn;
  "PUT /api/consolidation/adjustments/{adjustment_id}": AdjustmentIn;
  "PUT /api/consolidation/members/{member_id}": MemberIn;
  "PUT /api/consolidation/members/{member_id}/year": MemberYearIn;
  "PUT /api/cost-centres/{centre_id}/budget": CentreBudgetIn;
  "PUT /api/cost-centres/{centre_id}/parent": CentreParentIn;
  "PUT /api/currencies/entitlement": Body_set_firm_entitlement_api_currencies_entitlement_put;
  "PUT /api/currencies/policy": Body_set_client_currency_policy_api_currencies_policy_put;
  "PUT /api/currencies/rates": Body_record_fx_rate_api_currencies_rates_put;
  "PUT /api/cwip/{cwip_id}/status": routers__cwip__StatusIn;
  "PUT /api/data-protection/notice": routers__data_protection__NoticeIn;
  "PUT /api/engagements/{engagement_id}/billable-rate": EngagementBillableRateIn;
  "PUT /api/engagements/{engagement_id}/budget": EngagementBudgetIn;
  "PUT /api/fixed-assets/verifications/{verification_id}/findings/{asset_id}": FindingIn;
  "PUT /api/gst-workspace/credit-ledger/opening": OpeningIn;
  "PUT /api/gst-workspace/itc/exempt-turnover": ExemptTurnoverIn;
  "PUT /api/gst-workspace/portal-statements/opening": StatementOpeningIn;
  "PUT /api/identity/users/{user_id}/permissions": PermissionChangesBody;
  "PUT /api/income-tax/capital-gains/{record_id}/selling-cost": CapitalGainSellingCostIn;
  "PUT /api/income-tax/form-3cd": Form3cdManualClauses;
  "PUT /api/income-tax/form-3cd/clause-40": Clause40ConcernIn;
  "PUT /api/income-tax/form-3cd/clause-40/ledger": Clause40LedgerIn;
  "PUT /api/income-tax/msme-43bh/carried-over": EarlierDisallowanceIn;
  "PUT /api/income-tax/regime-election": RegimeElectionIn;
  "PUT /api/income-tax/section-32/blocks": Section32BlockIn;
  "PUT /api/income-tax/section-32/blocks/remains": Section32BlockRemainsIn;
  "PUT /api/income-tax/section-32/blocks/row": Section32BlockRowIn;
  "PUT /api/income-tax/section-32/blocks/selling-cost": Section32BlockSellingCostIn;
  "PUT /api/income-tax/section-32/business": Section32BusinessIn;
  "PUT /api/income-tax/tax-planning": PlanIn;
  "PUT /api/income-tax/worksheets/{kind}": SaveWorksheetRequest;
  "PUT /api/inventory/costing-policy": CostingPolicyIn;
  "PUT /api/invoice-look": ClientInvoiceLookIn;
  "PUT /api/itr/filings/{filing_id}/return-heads": ReturnHeadsIn;
  "PUT /api/itr/season/papers": SeasonPapersIn;
  "PUT /api/late-interest/terms": LateInterestTermsIn;
  "PUT /api/lifecycle/onboarding/checklist/{workflow_id}/step/{step_number}": ChecklistStepIn;
  "PUT /api/llp/{client_id}/form-11": LlpForm11AnswersIn;
  "PUT /api/llp/{client_id}/form-8": LlpForm8AnswersIn;
  "PUT /api/llp/{client_id}/llpin": LlpinIn;
  "PUT /api/llp/{client_id}/partners/{partner_id}": LlpPartnerIn;
  "PUT /api/month-summary": MonthSummaryIn;
  "PUT /api/notifications/email-preferences": EmailPreferenceIn;
  "PUT /api/payroll/attendance": AttendanceIn;
  "PUT /api/payroll/attendance/settings": PayrollSettingsIn;
  "PUT /api/payroll/bonus-declaration": BonusDeclarationIn;
  "PUT /api/payroll/bonus-disqualification": BonusDisqualificationIn;
  "PUT /api/payroll/claims/flexible": FlexiblePlanIn;
  "PUT /api/payroll/claims/kinds/{kind_id}": ClaimKindIn;
  "PUT /api/payroll/declarations": DeclarationIn;
  "PUT /api/payroll/employees/{employee_id}/perquisites": PerquisiteRecordIn;
  "PUT /api/payroll/employees/{employee_id}/staff-link": StaffLinkIn;
  "PUT /api/payroll/enablement": PayrollEnablementIn;
  "PUT /api/payroll/labour-welfare-fund": LwfRegistrationIn;
  "PUT /api/payroll/labour-welfare-fund/amounts": LwfAmountsIn;
  "PUT /api/payroll/leave-balance": LeaveBalanceIn;
  "PUT /api/payroll/leave/employee/{employee_id}/opening": LeaveOpeningIn;
  "PUT /api/payroll/leave/employee/{employee_id}/reports-to": ReportsToIn;
  "PUT /api/payroll/leave/holidays": HolidaysIn;
  "PUT /api/payroll/leave/kinds/{kind_id}": LeaveKindIn;
  "PUT /api/payroll/leave/settings": LeaveSettingsIn;
  "PUT /api/payroll/one-time-earnings": OneTimeEarningsIn;
  "PUT /api/payroll/opening-positions": OpeningPositionsIn;
  "PUT /api/payroll/other-employer-salary/{record_id}": OtherEmployerSalaryIn;
  "PUT /api/payroll/pay-heads/{head_id}": PayHeadIn;
  "PUT /api/payroll/pf-rate": PfRateIn;
  "PUT /api/payroll/pf-terms": PfTermsIn;
  "PUT /api/payroll/statutory-identity": StatutoryIdentityIn;
  "PUT /api/payroll/statutory-identity/pt": PTRegistrationIn;
  "PUT /api/payroll/statutory-values/pt": PTSlabSetIn;
  "PUT /api/portal/employee/claims/flexible": FlexibleChoiceIn;
  "PUT /api/portal/employee/payslip-email": EmployeePayslipEmailIn;
  "PUT /api/portal/employee/tax-declaration": EmployeeDeclarationIn;
  "PUT /api/portal/self/questions/{questionnaire_id}/draft": AnswersIn;
  "PUT /api/price-lists/assign": routers__price_lists__AssignIn;
  "PUT /api/price-lists/group-member": GroupMemberIn;
  "PUT /api/price-lists/{list_id}/items/{service_catalogue_id}": PriceListItemIn;
  "PUT /api/production-runs/{run_id}": ProductionRunIn;
  "PUT /api/purchase-bills/landed-cost-basis": LandedCostBasisIn;
  "PUT /api/purchase-bills/{bill_id}/item-measures": ItemMeasuresIn;
  "PUT /api/purchase-cycle/receipts/{receipt_id}/billed-on": BilledOnIn;
  "PUT /api/questionnaires/lists/{list_id}": QuestionListIn;
  "PUT /api/recurring-invoices/{template_id}": RecurringTemplateUpdateIn;
  "PUT /api/recurring-purchase-bills/{template_id}": RecurringBillTemplateUpdateIn;
  "PUT /api/settings/branding": BrandingUpdate;
  "PUT /api/settings/invoice-settings": InvoiceSettingsUpdate;
  "PUT /api/staff-teams/{team_id}": TeamBody;
  "PUT /api/task-recurring/{config_id}": RecurringUpdate;
  "PUT /api/task-templates/{template_id}": routers__task_templates__TemplateUpdate;
  "PUT /api/tds-workspace/buyer-turnover": BuyerTurnoverIn;
  "PUT /api/tds-workspace/declarations/{declaration_id}": NoDeductionDeclarationIn;
  "PUT /api/tds-workspace/earlier-in-the-year": EarlierIn;
  "PUT /api/tds/challan-statements/{client_id}/{statement_id}": ChallanStatementIn;
  "PUT /api/tds/statement-file/customer": CustomerAnswersIn;
  "PUT /api/tds/statement-file/person": routers__tds_statement_file__PersonIn;
  "PUT /api/tds/statement-file/supplier": SupplierAnswersIn;
  "PUT /api/tds/treaty-rates": TreatyRateIn;
  "PUT /api/team/appraisals/{member_id}": AppraisalIn;
  "PUT /api/workload/capacity": CapacityUpdate;
  "PUT /api/workload/obligation-estimates": ObligationEstimateIn;
  "PUT /api/xbrl/filing-class": FilingClassIn;
  "PUT /api/xbrl/packages/{package_id}/data": AnswersRequest;
  "PUT /api/year-end/{engagement_id}/gratuity-provision": ProvisionIn;
}

export interface RouteAnswers {
  "DELETE /api/consolidation/adjustments/{adjustment_id}": Removed;
  "DELETE /api/consolidation/members/{member_id}": Removed;
  "GET /api/accounting/balance-sheet": BalanceSheet;
  "GET /api/accounting/cash-flow": CashFlow;
  "GET /api/accounting/journal/{entry_id}": JournalEntryDetail;
  "GET /api/accounting/journals": QueuedJournal[];
  "GET /api/accounting/ledger": LedgerAccount;
  "GET /api/accounting/profit-loss": ProfitLoss;
  "GET /api/accounting/trial-balance": TrialBalance;
  "GET /api/consolidation/between": Between;
  "GET /api/consolidation/interest-at-control": InterestAtControl;
  "GET /api/consolidation/members": GroupOf;
  "GET /api/consolidation/statements": GroupYear;
  "GET /api/credits-held/{party}/{party_id}": CreditsHeld | null;
  "GET /api/gstr5": Gstr5Month;
  "GET /api/inventory/movements/{movement_id}": StockMovementLink;
  "GET /api/note-currency/{kind}": NoteCurrencyQuestion | null;
  "GET /api/payroll/work-states": WorkStates;
  "GET /api/purchase-bills/": PurchaseBillRow[];
  "GET /api/purchase-bills/{bill_id}": PurchaseBillDetail;
  "GET /api/purchase-payments": PurchasePaymentRow[];
  "GET /api/receipts/": ReceiptRow[];
  "GET /api/sales-invoices/": SalesInvoiceWithLines[];
  "GET /api/sales-invoices/tcs-choices": TcsChoices;
  "GET /api/sales-invoices/{invoice_id}": SalesInvoiceDetail;
  "GET /api/tax-heads": TaxHeadsAnswer;
  "POST /api/consolidation/adjustments": GroupAdjustment;
  "POST /api/consolidation/members": GroupMember;
  "POST /api/credits-held/applications/{kind}/{allocation_id}/take-back": ApplicationTakenBack | null;
  "POST /api/credits-held/refunds/{refund_id}/undo": RefundUndone | null;
  "POST /api/credits-held/{party}/{party_id}/refund": RefundRecorded | null;
  "POST /api/credits-held/{party}/{party_id}/refund/preview": RefundPlan | null;
  "POST /api/gst-workspace/gstr1/build": Gstr1Kept;
  "POST /api/gst-workspace/gstr3b/build": Gstr3bKept;
  "POST /api/gst/gstr1/from-books": Gstr1FromBooks;
  "POST /api/gst/gstr1/with-amendments": Gstr1FromBooks;
  "POST /api/gst/gstr3b/from-books": Gstr3bFromBooks;
  "POST /api/gstr5/filed": Gstr5Recorded;
  "POST /api/gstr5/filed/take-back": Gstr5TakenBack;
  "POST /api/sales-invoices/tcs-preview": TcsPreview;
  "POST /api/tds/27eq/from-books": TcsStatement;
  "PUT /api/banking/transactions/{txn_id}/cost-centre": BankLineCostCentre;
  "PUT /api/consolidation/adjustments/{adjustment_id}": GroupAdjustment;
  "PUT /api/consolidation/members/{member_id}": GroupMember;
  "PUT /api/consolidation/members/{member_id}/year": MemberYear;
  "PUT /api/income-tax/capital-gains/{record_id}/selling-cost": RegisteredGain;
  "PUT /api/income-tax/section-32/blocks/remains": RecordedAssetBlock;
  "PUT /api/income-tax/section-32/blocks/selling-cost": RecordedAssetBlock;
  "PUT /api/tds/statement-file/customer": KeptCustomer;
}
