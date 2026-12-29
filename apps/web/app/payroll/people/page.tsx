"use client";

/**
 * PEOPLE — the roster across every client, and its exception index.
 *
 * WHY IT IS ITS OWN SCREEN (payroll v1 item 10)
 *
 * /payroll had grown into a rival of /clients/[id]/payroll: both could add an
 * employee, compute a run and read payslips, this one behind a client dropdown.
 * Two places to do one job is how the salary register and the ECR each ended up
 * implemented twice, once per surface, with only one of them right.
 *
 * The split is not "firm page loses everything". It is by GRAIN:
 *
 *   a MONTH is completed for one client   → /clients/[id]/payroll
 *   a ROSTER spans every client           → here
 *
 * An employee belongs to a client but is maintained across the firm — one form,
 * one bulk import, one place to see who is missing a UAN. That is what this
 * screen is, and it is why the Employees and Exceptions tabs moved off the rail
 * rather than being deleted with it.
 */

import { useState, useEffect, useCallback, useMemo } from "react";
import { useFirstRead } from "@/lib/loading/firstRead";
import {
  Users, Plus, X, AlertCircle, Upload, Pencil, Ban, Trash2, RotateCcw,
  ShieldAlert, } from "lucide-react";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { Column, FilterDef, BulkAction } from "@/lib/table/types";
import { formatPaise } from "@/lib/services/formatting";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { api, type ApiResp } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import {
  apiErr,
  type Client, type Employee,
} from "@/components/payroll/shared";
import { EMPLOYEE_IMPORT_COLUMNS as SERVER_COLUMNS, EMPLOYEE_REIMPORT_NOTE } from "@/lib/imports/mappers";
import { LazyAddEmployeeModal } from "@/components/payroll/LazyAddEmployeeModal";
import { PortalAccessModal } from "@/components/payroll/PortalAccessModal";
import { ExceptionIndexTab } from "@/components/payroll/ExceptionIndex";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { PagePlaceholder } from "@/components/ui/page-frame";

/** The importable columns: the server-mirrored list, plus the one column only a
 *  FIRM-wide import needs.
 *
 *  lib/imports/mappers.EMPLOYEE_IMPORT_COLUMNS mirrors
 *  domain/payroll/employee_import.COLUMNS and a Python parity test holds the two
 *  identical — a column the browser offers and the server ignores is one a CA
 *  fills in that silently does nothing. `client_name` is added here rather than
 *  there because the per-client import takes a client_id parameter and has
 *  nothing to resolve; only this screen does. */
const PEOPLE_IMPORT_COLUMNS = [
  { key: "client_name", label: "Client Name", required: true,
    hint: "Must match an existing client — the roster spans all of them" },
  ...SERVER_COLUMNS,
];

export default function PayrollPeoplePage() {
  const [clients, setClients] = useState<Client[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  // "Loading the roster…" for the first read only (POST-A-400): the portal access dialog changes an employee's access and
  // asks for this read again (`onChanged={load}`), and a read that replaced the page unmounted the dialog and its answer.
  const { loading, reader: firstRead } = useFirstRead("roster");
  // A failed read must not render as an empty roster — that is indistinguishable
  // from a firm with no employees, and it is the mistake M17 fixed across this
  // module.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  const [showImportEmp, setShowImportEmp] = useState(false);

  const load = useCallback(async () => {
    const read = firstRead.begin();
    setLoadError(null);
    try {
      const [cRes, eRes] = await Promise.all([
        api.clients.list(),
        api.payroll.listEmployees() as Promise<ApiResp<Employee[]>>,
      ]);
      if (!firstRead.isLatest(read)) return;   // a later read has been asked for: its answer is the one to show
      if (!cRes.success || !eRes.success) {
        firstRead.failed(read);
        setLoadError(cRes.error ?? eRes.error ?? "Could not load the roster.");
        return;
      }
      // `GET /api/clients` answers `{clients, total}`. The cast above used to
      // say `ApiResp<Client[]>`, so this put the whole ENVELOPE OBJECT into a
      // `Client[]` state and the next `clients.find(...)` threw
      // "clients.find is not a function". `useState<Client[]>([])` cannot see
      // that and neither could tsc, because the cast asserted it away.
      setClients(arrayOrEmpty<Client>(cRes.data?.clients));
      setEmployees(eRes.data ?? []);
      firstRead.landed(read);
    } catch (e) {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setLoadError(apiErr(e, "Could not load the roster."));
    } finally {
      firstRead.settled(read);
    }
  }, [firstRead]);

  useEffect(() => { load(); }, [load]);

  // ── Employee roster CRUD (edit / deactivate / delete + bulk) ────────────────
  const [editEmployee, setEditEmployee] = useState<Employee | null>(null);
  // Which employee's portal access is being managed, if any.
  const [portalEmployee, setPortalEmployee] = useState<Employee | null>(null);
  const [empActionMsg, setEmpActionMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const setEmployeeStatus = useCallback(async (emp: Employee, status: "active" | "resigned") => {
    const deactivating = status !== "active";
    if (!(await confirmDialog({ message: `${deactivating ? "Deactivate" : "Reactivate"} ${emp.name}? ${deactivating ? "They will be excluded from new payroll runs; existing payslips are unaffected." : "They will be eligible for payroll runs again."}`, confirmLabel: deactivating ? "Deactivate" : "Reactivate" }))) return;
    try {
      const res = await api.payroll.updateEmployee(emp.id, { status }) as ApiResp<unknown>;
      if (!res.success) { setEmpActionMsg({ type: "err", text: res.error ?? "Could not update the employee." }); return; }
      setEmpActionMsg({ type: "ok", text: `${emp.name} ${deactivating ? "deactivated" : "reactivated"}.` });
      load();
    } catch (e) { setEmpActionMsg({ type: "err", text: apiErr(e, "Could not update the employee.") }); }
  }, [load]);

  const deleteEmployeeAction = useCallback(async (emp: Employee) => {
    if (!(await confirmDialog({ message: `Permanently delete ${emp.name}? Only an employee with no payroll history can be deleted — otherwise deactivate them instead.`, danger: true, confirmLabel: "Delete" }))) return;
    try {
      const res = await api.payroll.deleteEmployee(emp.id) as ApiResp<unknown>;
      if (!res.success) { setEmpActionMsg({ type: "err", text: res.error ?? "Could not delete the employee." }); return; }
      setEmpActionMsg({ type: "ok", text: `${emp.name} deleted.` });
      load();
    } catch (e) { setEmpActionMsg({ type: "err", text: apiErr(e, "Could not delete the employee.") }); }
  }, [load]);

  // Bulk: set status for the selected rows (deactivate → resigned, reactivate → active).
  const bulkSetEmployeeStatus = useCallback(async (rows: Employee[], status: "active" | "resigned"): Promise<void> => {
    const targets = rows.filter(e => (e.status ?? "active") !== status);
    if (targets.length === 0) { setEmpActionMsg({ type: "ok", text: "Nothing to change — the selected employees are already in that state." }); return; }
    let ok = 0; const failures: string[] = [];
    await Promise.all(targets.map(async (e) => {
      try {
        const res = await api.payroll.updateEmployee(e.id, { status }) as ApiResp<unknown>;
        if (!res.success) throw new Error(res.error ?? "failed");
        ok++;
      } catch (err) { failures.push(`${e.name}: ${apiErr(err, "failed")}`); }
    }));
    const verb = status === "active" ? "reactivated" : "deactivated";
    setEmpActionMsg(failures.length
      ? { type: "err", text: `${ok} ${verb}, ${failures.length} failed. ${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""}` }
      : { type: "ok", text: `${ok} employee${ok === 1 ? "" : "s"} ${verb}.` });
    if (ok) load();
  }, [load]);

  // Bulk delete: employees with payroll history are skipped (backend 409s); report both.
  const bulkDeleteEmployees = useCallback(async (rows: Employee[]): Promise<void> => {
    let deleted = 0, skipped = 0; const failures: string[] = [];
    await Promise.all(rows.map(async (e) => {
      try {
        const res = await api.payroll.deleteEmployee(e.id) as ApiResp<unknown>;
        if (!res.success) throw new Error(res.error ?? "failed");
        deleted++;
      } catch (err) {
        const msg = apiErr(err, "failed");
        if (/payroll history/i.test(msg)) skipped++;
        else failures.push(`${e.name}: ${msg}`);
      }
    }));
    const parts = [`${deleted} deleted`];
    if (skipped) parts.push(`${skipped} skipped (has payroll history — deactivate instead)`);
    if (failures.length) parts.push(`${failures.length} failed`);
    setEmpActionMsg({ type: failures.length ? "err" : "ok", text: parts.join(", ") + "." });
    if (deleted) load();
  }, [load]);

  /** The whole file, in ONE request, decided by the server.
   *
   *  Whole-file validation, whole-file refusal, and idempotent on
   *  `employee_code` (migration 333) — so "fix the spreadsheet and upload it
   *  again" is actually the answer to a refusal, rather than a second copy of
   *  everyone who imported cleanly the first time.
   */
  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; skipped?: number; skippedDetail?: string[] }> {
    // The roster spans clients, so the file names its client per row and the
    // import is grouped by it — a single client_id here would be a guess.
    const byClient = new Map<string, ImportRow[]>();
    for (const r of rows) {
      const name = String(r.client_name ?? "").trim().toLowerCase();
      const c = clients.find((x) => x.client_name.trim().toLowerCase() === name);
      if (!c) continue;
      const list = byClient.get(c.id) ?? [];
      list.push(r);
      byClient.set(c.id, list);
    }
    let matched = 0;
    byClient.forEach((l) => { matched += l.length; });
    const unmatched = rows.length - matched;
    if (unmatched > 0) {
      // Named rather than silently dropped: a row whose client this firm does
      // not have is a typo in the file, and importing the rest without saying
      // so leaves a roster short by exactly the rows nobody looked at.
      return { imported: 0, errors: [`${unmatched} row(s) name a client this firm does not have. Fix the Client Name column and re-upload; nothing was imported.`] };
    }

    let created = 0, updated = 0;
    const errors: string[] = [];
    for (const [clientId, clientRows] of Array.from(byClient.entries())) {
      try {
        const res = await api.payroll.importEmployees(clientId, clientRows as Record<string, string>[]);
        created += res?.data?.created ?? 0;
        updated += res?.data?.updated ?? 0;
      } catch (e) {
        const cname = clients.find((c) => c.id === clientId)?.client_name ?? clientId;
        errors.push(`${cname}: ${apiErr(e, "import failed")}`);
      }
    }
    if (created || updated) await load();
    return {
      imported: created,
      errors,
      skipped: updated,
      skippedDetail: updated > 0 ? [`${updated} existing employee(s) updated from their employee code`, EMPLOYEE_REIMPORT_NOTE] : undefined,
    };
  }

  // ── Employees table (shared DataTable) ─────────────────────────────────────

  const employeeColumns: Column<Employee>[] = useMemo(() => [
    { key: "name", header: "Name", accessor: (e) => e.name, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (e) => <span className="font-medium text-ps-ink">{e.name}</span> },
    { key: "pan", header: "PAN", accessor: (e) => e.pan ?? "", searchable: true,
      render: (e) => <span className="font-mono text-xs">{e.pan || "—"}</span> },
    { key: "designation", header: "Designation", accessor: (e) => e.designation ?? "", searchable: true, sortable: true,
      render: (e) => <span className="text-ps-label">{e.designation || "—"}</span> },
    // Money column — accessor returns integer paise, right-aligned, rendered via formatPaise.
    // The server's figure for a full month. CTC would be the wrong word: that adds the employer's PF, ESI, EDLI and
    // admin charge, which only the CTC report (read off the slips) carries. A row without the figure shows a dash.
    { key: "gross", header: "Monthly gross", accessor: (e) => e.full_month_gross_paise ?? null, sortable: true, align: "right",
      render: (e) => <span className="font-mono">{e.full_month_gross_paise == null ? "—" : formatPaise(e.full_month_gross_paise)}</span> },
    { key: "pf_applicable", header: "PF", accessor: (e) => e.pf_applicable, sortable: true, align: "center",
      render: (e) => (
        <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${e.pf_applicable ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>
          {e.pf_applicable ? "Yes" : "No"}
        </span>
      ) },
    { key: "esi_applicable", header: "ESI", accessor: (e) => e.esi_applicable, sortable: true, align: "center",
      render: (e) => (
        <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${e.esi_applicable ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>
          {e.esi_applicable ? "Yes" : "No"}
        </span>
      ) },
    // Reads portal_enabled straight off the employee row rather than calling
    // portal-status per row — one request per employee would be N requests for
    // a column most firms will not use. The modal fetches the detail on open.
    { key: "portal", header: "Payslip portal", accessor: (e) => (e.portal_enabled ? "on" : "off"),
      sortable: true, align: "center",
      render: (e) => (
        <button
          onClick={() => setPortalEmployee(e)}
          className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium hover:ring-1 hover:ring-brand ${
            e.portal_enabled ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}
          title={e.portal_enabled ? "Portal access is on — click to manage" : "Give this employee portal access"}
        >
          {e.portal_enabled ? "Active" : "Give access"}
        </button>
      ) },
    { key: "status", header: "Status", accessor: (e) => e.status ?? "active", sortable: true, align: "center",
      render: (e) => {
        const s = e.status ?? "active";
        const cls = s === "active" ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label";
        return <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium capitalize ${cls}`}>{s}</span>;
      } },
  ], []);

  const employeeFilters: FilterDef<Employee>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (e) => e.status ?? "active",
      options: [{ value: "active", label: "Active" }, { value: "resigned", label: "Resigned" }, { value: "retired", label: "Retired" },
        { value: "terminated", label: "Terminated" }, { value: "deceased", label: "Deceased" }] },
    { key: "pf_applicable", label: "PF", type: "boolean", accessor: (e) => e.pf_applicable, trueLabel: "Applicable", falseLabel: "Not applicable" },
    { key: "esi_applicable", label: "ESI", type: "boolean", accessor: (e) => e.esi_applicable, trueLabel: "Applicable", falseLabel: "Not applicable" },
  ], []);

  const employeeBulkActions: BulkAction<Employee>[] = useMemo(() => [
    { id: "deactivate", label: "Deactivate", icon: <Ban size={13} />,
      confirm: "Deactivate the selected employees? They will be excluded from new payroll runs. Existing payslips are unaffected and this can be undone.",
      run: (rows) => bulkSetEmployeeStatus(rows, "resigned") },
    { id: "reactivate", label: "Reactivate", icon: <RotateCcw size={13} />,
      confirm: "Reactivate the selected employees so they are eligible for payroll runs again?",
      run: (rows) => bulkSetEmployeeStatus(rows, "active") },
    { id: "delete", label: "Delete", icon: <Trash2 size={13} />, variant: "danger",
      confirm: "Permanently delete the selected employees? Anyone with payroll history is skipped (deactivate them instead). This cannot be undone.",
      run: bulkDeleteEmployees },
    exportSelectedAction<Employee>("employees-selected.csv", employeeColumns),
  ], [bulkSetEmployeeStatus, bulkDeleteEmployees, employeeColumns]);

  // ── Payslips table (shared DataTable) ──────────────────────────────────────

  if (loading) {
    return <PagePlaceholder label="Loading the roster" shape="table" />;
  }

  if (loadError) {
    return (
      <div className="min-h-screen bg-ps-bg p-8">
        <Card className="max-w-2xl mx-auto">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <AlertCircle size={18} className="text-state-problem" />Couldn&apos;t load the roster
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-ps-label">{loadError}</p>
            <Button size="sm" variant="outline" onClick={load}>Retry</Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-ps-bg p-8">
      <div className="max-w-ps-data mx-auto">
        <PageHeader
          back={{ href: "/payroll", label: "Payroll" }}
          icon={<Users size={22} className="text-brand" />}
          title="People"
          subtitle="Every employee of the clients you can see, and what the statutory outputs still need from them."
          className="mb-6"
        />

        <Tabs defaultValue="roster">
          <TabsList className="mb-6">
            <TabsTrigger value="roster" className="flex items-center gap-1.5"><Users size={14} />Roster</TabsTrigger>
            <TabsTrigger value="exceptions" className="flex items-center gap-1.5"><ShieldAlert size={14} />Exceptions</TabsTrigger>
          </TabsList>

          <TabsContent value="roster">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between max-md:flex-wrap max-md:gap-2">
                <CardTitle>Employees</CardTitle>
                <div className="flex items-center gap-2 max-md:flex-wrap">
                  <Button size="sm" variant="outline" onClick={() => setShowImportEmp(true)} className="flex items-center gap-1.5">
                    <Upload size={14} />Import CSV
                  </Button>
                  <Button size="sm" onClick={() => { setEditEmployee(null); setShowAdd(true); }} className="flex items-center gap-1.5">
                    <Plus size={14} />Add Employee
                  </Button>
                </div>
              </CardHeader>
              <CardContent>
                {empActionMsg && (
                  <div className={`mb-3 flex items-center gap-2 px-3 py-2 rounded-lg text-xs ${empActionMsg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
                    {empActionMsg.text}
                    <button aria-label="Dismiss this message" onClick={() => setEmpActionMsg(null)} className="ml-auto"><X size={12} /></button>
                  </div>
                )}
                <DataTable
                  data={employees}
                  columns={employeeColumns}
                  filters={employeeFilters}
                  getRowId={(e) => e.id}
                  loading={loading}
                  onRefresh={load}
                  searchPlaceholder="Search by name, PAN, or designation…"
                  initialSort={{ key: "name", dir: "asc" }}
                  initialFilters={{ status: "active" }}
                  exportFilename="employees"
                  persistKey="payroll.employees"
                  bulkActions={employeeBulkActions}
                  rowActions={(e) => {
                    const active = (e.status ?? "active") === "active";
                    return (
                      <div className="flex items-center justify-end gap-1">
                        <button onClick={() => { setEditEmployee(e); setShowAdd(true); }} title="Edit"
                          className="p-1.5 rounded-lg text-ps-label hover:bg-ps-muted hover:text-ps-body"><Pencil size={14} /></button>
                        {active ? (
                          <Button variant="plain" size="none" spinner={false} onClick={() => setEmployeeStatus(e, "resigned")} title="Deactivate"
                            className="p-1.5 rounded-lg text-ps-label hover:bg-state-attention-hover hover:text-state-attention"><Ban size={14} /></Button>
                        ) : (
                          <Button variant="plain" size="none" spinner={false} onClick={() => setEmployeeStatus(e, "active")} title="Reactivate"
                            className="p-1.5 rounded-lg text-ps-label hover:bg-state-ready-surface hover:text-state-ready"><RotateCcw size={14} /></Button>
                        )}
                        <Button variant="plain" size="none" spinner={false} onClick={() => deleteEmployeeAction(e)} title="Delete (only if no payroll history)"
                          className="p-1.5 rounded-lg text-ps-label hover:bg-state-problem-hover hover:text-state-problem"><Trash2 size={14} /></Button>
                      </div>
                    );
                  }}
                  emptyTitle="No employees yet"
                  emptyDescription="Add the people a client pays, or import them from a CSV file. Their PAN, UAN and joining date are what TDS, the PF return and a part-year salary are worked from later."
                  emptyAction={
                    <EmptyStateActions>
                      <EmptyStateAction requires={["payroll", "write"]} icon={<Plus size={14} />} label="Add Employee"
                        onClick={() => { setEditEmployee(null); setShowAdd(true); }} />
                      <EmptyStateAction requires={["payroll", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import CSV"
                        onClick={() => setShowImportEmp(true)} />
                    </EmptyStateActions>
                  }
                />
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="exceptions">
            <ExceptionIndexTab />
          </TabsContent>
        </Tabs>
      </div>

      {showAdd && (
        <LazyAddEmployeeModal
          clients={clients}
          employee={editEmployee}
          onClose={() => { setShowAdd(false); setEditEmployee(null); }}
          onSaved={() => { setShowAdd(false); setEditEmployee(null); load(); }}
        />
      )}
      {portalEmployee && (
        <PortalAccessModal
          employee={portalEmployee}
          onClose={() => setPortalEmployee(null)}
          onChanged={load}
        />
      )}
      {showImportEmp && (
        <CsvImportModal
          title="Import Employees"
          columns={PEOPLE_IMPORT_COLUMNS}
          templateFilename="employees-template.csv"
          onImport={handleImport}
          onClose={() => setShowImportEmp(false)}
        />
      )}
    </div>
  );
}
