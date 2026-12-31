/**
 * A list a person looks through can be searched and put in order (POST-A-157).
 *
 * About forty tables that hold a row for each client, employee, asset, bill or certificate had neither: with a hundred and fifty clients a CA read the list from the top to find
 * one. They take a search box and headings that order them from one place (`useList` with `ListSearch`, `SortTh` and `NoMatchRow`), and a screen that is a list draws a `DataTable`.
 *
 * THE RULE. A file that draws a table by hand uses one of the two, or is named below under the reason it needs neither. A new table is neither, so it fails here until somebody
 * has decided. The names only leave this list: a file that has gone, or that has taken the tools, fails as stale.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";

const ROOT = join(import.meta.dirname, "..");
const LEFT: Record<string, { why: string; files: string[] }> = {
  statement: {
    why: "A statement, a return, a book, a report or the working of a figure. Its order is part of what it says, and a line left out of it would change what it says.",
    files: [
      "app/accounting/schedule-iii-mapping/page.tsx", "app/clients/[id]/reports/trend/page.tsx", "app/clients/[id]/year-end/[engagementId]/financial-statements/_page.tsx",
      "app/clients/[id]/year-end/[engagementId]/notes/_page.tsx", "app/clients/[id]/year-end/[engagementId]/schedules/_page.tsx", "app/gst/gstr1/page.tsx",
      "app/gst/gstr3b/page.tsx", "app/payroll/reports/page.tsx", "app/payroll/statutory/page.tsx", "app/practice/benchmark/page.tsx", "app/reports/cash-flow/page.tsx",
      "app/reports/page.tsx", "app/tds/returns/page.tsx", "components/accounting/BudgetVsActuals.tsx", "components/accounting/CashFlowMatrixTable.tsx",
      "components/accounting/CashFlowSectionBlock.tsx", "components/accounting/consolidation/GroupStatements.tsx", "components/accounting/CostCentreBalanceSheet.tsx", "components/accounting/CostCentreTree.tsx",
      "components/accounting/FxRevaluationPanel.tsx", "components/accounting/StatementByGroup.tsx", "components/accounting/books/BalanceSheet.tsx",
      "components/accounting/books/CashFlow.tsx", "components/accounting/books/ProfitAndLoss.tsx", "components/banking/BankBook.tsx", "components/banking/CashBook.tsx",
      "components/currency/FxRatesPanel.tsx", "components/fixed-assets/AssetMovementTab.tsx", "components/fixed-assets/RegisterLedgerTieOut.tsx",
      "components/fixed-assets/ValueMovement.tsx",
      "components/gst/AmendmentsTab.tsx", "components/gst/Cmp08Panel.tsx", "components/gst/CompositionOutwardRows.tsx", "components/gst/GSTR9AnnualFigures.tsx",
      "components/gst/GSTR9Working.tsx", "components/gst/Gstr1aPanel.tsx", "components/gst/Gstr3bCreditLedger.tsx", "components/gst/Gstr3bFindings.tsx",
      "components/gst/Gstr3bPortalStatements.tsx", "components/gst/Gstr4AnnualPanel.tsx", "components/gst/Gstr8Panel.tsx", "components/gst/Gstr9cWorking.tsx",
      "components/gst/Gstr6Return.tsx", "components/gst/Itc04Panel.tsx", "components/gst/OperatorSupplies.tsx", "components/gst/PaidWithoutCreditReport.tsx", "components/gst/RefundPanel.tsx",
      "components/gst/Rule42Panel.tsx", "components/llp/Form11Panel.tsx", "components/llp/Form8Panel.tsx", "components/payroll/MonthlyReview.tsx",
      "components/portal/TdsProjectionTab.tsx", "components/purchases/VendorStatementsTab.tsx", "components/related-parties/RelatedPartyDisclosure.tsx",
      "components/reports/ClientFxReports.tsx", "components/reports/DocumentRegisterReport.tsx", "components/reports/FinalAccountsReport.tsx",
      "components/sales/SalesStatements.tsx", "components/tax/BookToTaxBridge.tsx", "components/tax/BooksSchedulesPanel.tsx", "components/tax/ClaimableCreditPanel.tsx",
      "components/tax/ForeignTaxCreditAnswer.tsx", "components/tax/Form3cdRegister.tsx", "components/tax/ScheduleRows.tsx", "components/tax/Section32Depreciation.tsx",
      "components/tax/Section80jjaa.tsx", "components/tds/OwnStatementSheet.tsx", "components/year-end/XbrlPackage.tsx",
    ],
  },
  lines: {
    why: "The lines of one document, one person or one record, already open.",
    files: [
      "app/accounting/suppliers-compared/page.tsx", "app/client-portal/page.tsx", "app/clients/[id]/tax/filing/page.tsx", "components/FilingDemoWizard.tsx",
      "components/accounting/LoanSchedule.tsx", "components/ai/ReplyText.tsx", "components/allocation/ApplyForeignAdvanceModal.tsx",
      "components/documents/DocumentLines.tsx",
      "components/fixed-assets/AmortisationReclassification.tsx", "components/fixed-assets/AssetSplit.tsx", "components/fixed-assets/ValueChangePreview.tsx",
      "components/gst/Gstr3bDetailDrawer.tsx", "components/gst/Gstr5Tables.tsx",
      "components/gst/ItcReversalDialog.tsx", "components/inventory/ReorderPanel.tsx", "components/inventory/WriteOffCredit.tsx", "components/invoices/InvoiceEditor.tsx",
      "components/invoices/InvoiceViewDrawer.tsx", "components/journal/JournalEditor.tsx", "components/payroll/EmployeeDrawer.tsx", "components/payroll/RecordedSettlement.tsx",
      "components/payroll/StatutoryHandoff.tsx", "components/purchases/AllocatePaymentModal.tsx", "components/purchases/BillOfEntryRecord.tsx",
      "components/purchases/DebitNoteEditor.tsx", "components/purchases/DebitNoteViewDrawer.tsx", "components/purchases/LandedCostPanel.tsx",
      "components/purchases/PurchaseBillEditor.tsx", "components/purchases/PurchaseBillViewDrawer.tsx", "components/purchases/PurchaseCreditNoteEditor.tsx",
      "components/purchases/PurchaseCreditNoteViewDrawer.tsx", "components/purchases/PurchaseOrderPanel.tsx", "components/purchases/RcmDocumentPanel.tsx",
      "components/sales/AllocateReceiptModal.tsx", "components/sales/SalesCreditNoteEditor.tsx", "components/sales/SalesCreditNoteViewDrawer.tsx",
      "components/sales/SalesDebitNoteEditor.tsx", "components/sales/SalesDebitNoteViewDrawer.tsx", "components/tax/AisReview.tsx", "components/tds/ChallansToPay.tsx",
      "components/team/IncrementToPayroll.tsx", "components/time/MyWeekPanel.tsx", "components/year-end/XbrlFilingClass.tsx",
    ],
  },
  file: {
    why: "The rows of a file being brought in, in the file's own order, before they are saved.",
    files: [
      "app/accounting/coa-import/page.tsx", "components/CsvImportModal.tsx", "components/accounting/TrialBalanceImport.tsx", "components/fixed-assets/OpeningRegisterImport.tsx",
      "components/gst/ImportIrns.tsx",
    ],
  },
  server: {
    why: "The server sends a window of the rows. A search in the browser would call a row on the next page absent, so what narrows the list is asked of the server.",
    files: [
      "app/gst/suppliers/page.tsx", "app/income-tax/season/page.tsx", "components/audit/PersonalDataReads.tsx", "components/deadlines/ReturnsDesk.tsx", "components/gst/EwayBillRegister.tsx",
      "components/gst/MissingIrnPanel.tsx", "components/inventory/ProductionRunsPanel.tsx", "components/tds/TdsWorkspace.tsx", "components/tds/UnlinkedChallansPanel.tsx",
    ],
  },
  own: {
    why: "It has a search or a filter of its own, made for what it holds.",
    files: [
      "app/clients/[id]/compliance/page.tsx", "app/settings/firm-hsn-library/page.tsx", "app/workflows/page.tsx", "components/accounting/AccountGroups.tsx",
      "components/accounting/books/TrialBalance.tsx",
    ],
  },
  typing: {
    why: "Each row keeps what a person is typing until it is saved. A search would take the row off the screen, and the words with it.",
    files: [
      "app/payroll/attendance/page.tsx", "components/fixed-assets/VerificationTab.tsx", "components/payroll/ApplyStructureModal.tsx", "components/payroll/OpeningPositions.tsx",
    ],
  },
  short: {
    why: "A few rows by nature: one client's loans, a firm's cost centres, a year's four instalments, one contact's own papers.",
    files: [
      "app/accounting/account-groups/page.tsx", "app/clients/[id]/compliance/mca/page.tsx", "app/clients/[id]/health/page.tsx", "app/clients/[id]/lifecycle/page.tsx",
      "app/clients/[id]/relationships/page.tsx", "app/clients/[id]/year-end/[engagementId]/adjustments/_page.tsx", "app/clients/[id]/year-end/[engagementId]/exports/_page.tsx",
      "app/health/[client_id]/HealthDetailClient.tsx", "app/portal/employee/page.tsx", "app/relationships/[entity_id]/EntityDetailClient.tsx",
      "app/relationships/intelligence/page.tsx", "app/settings/obligation-stages/page.tsx", "app/settings/statutory-values/page.tsx", "app/team/performance/page.tsx",
      "components/accounting/CostCentresTab.tsx", "components/accounting/consolidation/GroupMembers.tsx", "components/accounting/LedgerUses.tsx", "components/accounting/LoansAtTheYearEnd.tsx", "components/banking/AccountsPanel.tsx",
      "components/fixed-assets/CwipTab.tsx", "components/gst/ExpiringEwayBills.tsx", "components/gst/GstFilingBarPanel.tsx", "components/gst/GstWorkspace.tsx",
      "components/gst/Gstr6HandOver.tsx", "components/gst/Gstr6Issue.tsx", "components/gst/Gstr6Recipients.tsx", "components/gst/IsdReceived.tsx",
      "components/gst/ItcRegisterTab.tsx", "components/gst/RegistrationsTab.tsx", "components/inventory/UnrecordedStockPanel.tsx",
      "components/invoices/UnfinishedInvoicesPanel.tsx", "components/llp/PartnersPanel.tsx", "components/payroll/OtherEmployerSalary.tsx",
      "components/payroll/PtRegistrationsTable.tsx", "components/payroll/ReleaseTab.tsx", "components/payroll/StaffLinksPanel.tsx", "components/portal/PortalShell.tsx",
      "components/reports/ExportAndShare.tsx", "components/sales/StatementDeliveryLog.tsx", "components/settings/AiUsagePanel.tsx", "components/settings/ScheduledReportRuns.tsx",
      "components/tax/AdvanceTaxTracker.tsx", "components/tax/SavedComputations.tsx", "components/tds/BuyerTurnoverPanel.tsx", "components/tds/OwnStatementsTab.tsx",
      "components/tds/TypedDeductionsNote.tsx", "components/tds/TypedDeductionsOnStatementNote.tsx", "components/team/LateFilingCosts.tsx", "components/time/TeamWeeksPanel.tsx",
    ],
  },
};

const files = (dir: string): string[] => readdirSync(join(ROOT, dir), { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? files(`${dir}/${e.name}`) : e.name.endsWith(".tsx") ? [relative(ROOT, join(ROOT, dir, e.name)).split(sep).join("/")] : []);

const source = (file: string) => readFileSync(join(ROOT, file), "utf8");
const byHand = (text: string) => text.includes("<tbody");
const hasTools = (text: string) => /from "@\/components\/ui\/list-tools"/.test(text) || /<DataTable\b/.test(text);
/** The frames themselves, which draw the rows they are handed. */
const FRAMES = new Set(["components/ui/list-tools.tsx"]);

const all = [...files("app"), ...files("components")].filter((f) => byHand(source(f)) && !FRAMES.has(f) && !f.includes("components/ui/"));
const named = Object.values(LEFT).flatMap((g) => g.files);

test("a table drawn by hand has a search box and headings that order it, or says why it needs neither", () => {
  assert.ok(all.length > 200, `only ${all.length} hand-drawn tables were found, so the scan is not reading the tree`);
  const without = all.filter((f) => !hasTools(source(f)));
  assert.deepEqual(without.filter((f) => !named.includes(f)), [],
    "a list of clients, employees, bills or assets takes `useList` with `ListSearch`, `SortTh` and `NoMatchRow` (components/ui/list-tools); a table that is none of these is named under its reason");
});

test("a file named here is still a table without them, named once, and each reason is a sentence", () => {
  assert.deepEqual(named.filter((f) => !all.includes(f) || hasTools(source(f))), [], "take these names out: the file is gone or has the tools now");
  assert.equal(new Set(named).size, named.length, "a file is named under two reasons");
  for (const g of Object.values(LEFT)) assert.match(g.why, /^[A-Z].{40,}\.$/);
});

test("a list with a search box says when nothing matches, and searches what it lists", () => {
  for (const f of all.filter((x) => source(x).includes("<ListSearch"))) {
    const text = source(f);
    const boxes = [...text.matchAll(/<ListSearch list=\{(\w+)\} label="([^"]+)"/g)];
    assert.ok(boxes.length > 0 || f === "components/documents/CycleTable.tsx", `${f}: a search box without a name of what it searches`);
    for (const [, list, label] of boxes) {
      assert.match(text, new RegExp(`<NoMatchRow list=\\{${list}\\}`), `${f}: nothing says that no row matches`);
      assert.match(text, new RegExp(`\\b${list}\\.rows\\b`), `${f}: the box searches ${list} and the table draws something else`);
      assert.match(label, /^Search the /, `${f}: the box says what it searches`);
    }
  }
});
