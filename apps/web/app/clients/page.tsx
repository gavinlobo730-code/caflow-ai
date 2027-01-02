"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { pruneSelection } from "@/lib/table/pruneSelection";
import Link from "next/link";
import {
  ChevronRight, Plus, Search, RefreshCw, Pencil, KanbanSquare, Upload, Download,
  MoreVertical, Archive, RotateCcw, Trash2, X,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ClientFormModal } from "@/components/ClientFormModal";
import {
  getClientsStale, archiveClient, restoreClient, permanentDeleteClient,
  type ClientFilter, DeleteBlockedError,
} from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { filterClients } from "@/lib/clients/search";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { getSupabaseClient } from "@/lib/supabase/client";
import { forgetReads, readAtText } from "@/lib/cache/readCache";
import { getLatestHealthScores } from "@/lib/services/health-score-compute";
import { HealthBadgeLight } from "@/components/HealthBadge";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { api } from "@/lib/api";
import { gstinProblem } from "@/lib/gst/gstin";
import { panProblem } from "@/lib/identifiers/pan";
import { PageHeader } from "@/components/ui/page-header";
import { wantsToAddClient } from "@/lib/clients/addClient";
import AskForClient from "@/components/clients/AskForClient";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion } from "@/components/ui/skeleton";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";
const CLIENT_IMPORT_COLUMNS = [
  { key: "client_name",  label: "Client Name",    required: true,  hint: "e.g. ABC Pvt Ltd" },
  { key: "entity_type",  label: "Entity Type",    required: true,  hint: "Proprietorship | Partnership | LLP | Private Limited | Public Limited | Trust | Society | Individual | HUF | AOP | BOI" },
  { key: "pan",          label: "PAN",            required: true,  hint: "e.g. AABCU9603R — 10 chars" },
  { key: "gstin",        label: "GSTIN",          required: false, hint: "e.g. 27AABCU9603R1ZN — 15 chars" },
  { key: "mobile",       label: "Mobile",         required: false, hint: "e.g. 9876543210" },
  { key: "email",        label: "Email",          required: false, hint: "e.g. client@example.com" },
  { key: "city",         label: "City",           required: false, hint: "e.g. Mumbai" },
  { key: "state",        label: "State",          required: false, hint: "e.g. Maharashtra" },
  { key: "pincode",      label: "Pincode",        required: false, hint: "6-digit" },
  { key: "gst_registration_type", label: "GST Registration Type", required: false, hint: "regular | composition — needed where there is a GSTIN; any other type is recorded on the client afterwards" },
  { key: "gst_filing_frequency", label: "GST Frequency", required: false, hint: "monthly | quarterly — needed for a regular registration" },
];

// Raw entity_type (not the friendly ENTITY_LABELS) so an exported CSV can be
// re-imported via CLIENT_IMPORT_COLUMNS above without a manual translation step.
/** One client's standing on this payroll month, as the firm-grain endpoint
 *  returns it (GET /api/payroll/client-states). `run_status` is null when no
 *  run exists for the month, which for an ENABLED client means "not started"
 *  and for a disabled one means nothing at all — the two are rendered
 *  differently rather than collapsed into one word. */
type PayrollState = {
  client_id: string;
  payroll_enabled: boolean;
  run_status: string | null;
  headcount: number | null;
};

/** The badge for a client's payroll month, or null where there is nothing
 *  honest to say. Colour follows the module's own vocabulary: a released run
 *  (finalized/paid) is settled, a draft is in hand, and an enabled client with
 *  no run is the one that needs somebody. */
function payrollBadge(p: PayrollState | undefined):
    { label: string; className: string; title: string } | null {
  if (!p) return null;
  if (!p.payroll_enabled) {
    return {
      label: "Payroll off",
      className: "bg-ps-muted text-ps-label",
      title: "This firm does not run payroll for this client. Existing payroll "
           + "records stay readable; nothing new can be created.",
    };
  }
  const status = p.run_status;
  if (status === "paid" || status === "finalized") {
    return {
      label: status === "paid" ? "Payroll paid" : "Payroll finalised",
      className: "bg-state-ready-surface text-state-ready",
      title: `This month's payroll is ${status}.`,
    };
  }
  if (status) {
    return {
      label: "Payroll draft",
      className: "bg-state-working-surface text-state-working",
      title: "This month's payroll run exists and has not been released.",
    };
  }
  return {
    label: "Payroll due",
    className: "bg-state-attention-surface text-state-attention",
    title: "Payroll is switched on for this client and this month's run has "
         + "not been started.",
  };
}


const CLIENT_EXPORT_COLUMNS: { key: string; header: string; accessor: (row: Client) => unknown }[] = [
  { key: "client_name", header: "Client Name", accessor: (c) => c.client_name },
  { key: "entity_type", header: "Entity Type", accessor: (c) => c.entity_type },
  { key: "pan",         header: "PAN",         accessor: (c) => c.pan },
  { key: "gstin",       header: "GSTIN",       accessor: (c) => c.gstin },
  { key: "mobile",      header: "Mobile",      accessor: (c) => c.mobile },
  { key: "email",       header: "Email",       accessor: (c) => c.email },
  { key: "city",        header: "City",        accessor: (c) => c.city },
  { key: "state",       header: "State",       accessor: (c) => c.state },
  { key: "pincode",     header: "Pincode",     accessor: (c) => c.pincode },
  { key: "status",      header: "Status",      accessor: (c) => c.status },
];

const VALID_ENTITY_TYPES = ["Proprietorship","Partnership","LLP","Private Limited","Public Limited","Trust","Society","Individual","HUF","AOP","BOI"];
// PAN — IT Act §139A, through `lib/identifiers/pan.panProblem`, which
// normalises the way `domain/validators.validate_pan` does. This tested the
// raw cell, so a spreadsheet column left in lower case failed every row.
// The GSTIN rule is `lib/gst/gstin.gstinProblem` and there is one of it — a
// shape regex here accepted every transposition inside the PAN, on the door
// that writes a whole spreadsheet of clients at once.

const ENTITY_LABELS: Record<string, string> = {
  Proprietorship: "Prop.", Partnership: "Partner.", LLP: "LLP",
  "Private Limited": "Pvt Ltd", "Public Limited": "Pub Ltd",
  Trust: "Trust", Society: "Society", Individual: "Individual",
  HUF: "HUF", AOP: "AOP", BOI: "BOI",
};

const FILTER_TABS: { id: ClientFilter; label: string }[] = [
  { id: "active",   label: "Active"   },
  { id: "archived", label: "Archived" },
  { id: "all",      label: "All"      },
];

export default function ClientsPage() {
  const [filter, setFilter]       = useState<ClientFilter>("active");
  const [clients, setClients]     = useState<Client[]>([]);
  const [filtered, setFiltered]   = useState<Client[]>([]);
  const [healthScores, setHealthScores] = useState<Record<string, number>>({});
  /** client_id -> this month's payroll state (migration 332, payroll v1 item 11).
   *  Only clients the firm has a payroll setting or run for appear, so a client
   *  the firm does not run payroll for shows no badge at all rather than an
   *  "off" one — most clients have no payroll and a badge on all forty would
   *  be noise. */
  const [payrollStates, setPayrollStates] = useState<Record<string, PayrollState>>({});
  const [loading, setLoading]     = useState(true);
  /** When the list on screen was last read, while it is the PREVIOUS answer painted ahead of the real read (POST-A-124); null once the real read lands. */
  const [paintedFrom, setPaintedFrom] = useState<number | null>(null);
  const [error, setError]         = useState<string | null>(null);
  const [search, setSearch]       = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editClient, setEditClient] = useState<Client | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  // Action dropdown
  const [menuOpenId, setMenuOpenId] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  // Lifecycle modals
  const [archiveTarget, setArchiveTarget]         = useState<Client | null>(null);
  const [restoreTarget, setRestoreTarget]         = useState<Client | null>(null);
  const [deleteTarget, setDeleteTarget]           = useState<Client | null>(null);
  const [deleteConfirmName, setDeleteConfirmName] = useState("");
  const [deleteBlockers, setDeleteBlockers]       = useState<string[] | null>(null);
  const [actionBusy, setActionBusy]               = useState(false);
  const [actionError, setActionError]             = useState<string | null>(null);

  // Bulk select (Archive) — mirrors the BankMatchQueue selection pattern
  // (app/clients/[id]/accounting/page.tsx): Set<id>, toggle/select-all/clear,
  // bulk action bar shown only when something is selected.
  const [selected, setSelected]   = useState<Set<string>>(new Set());

  // A selection may only name rows still on screen (see lib/table/pruneSelection).
  useEffect(() => { setSelected((s) => pruneSelection(s, clients.map((c) => c.id))); }, [clients]);

  // Escape on a lifecycle confirmation (Archive, Restore, Permanently Delete) is the shared Modal's now (POST-A-130): each dialog's own
  // `onClose` below is held on `actionBusy`, so an archive, restore or delete in flight cannot be abandoned mid-request. The listener
  // this page kept for its hand-built overlays is gone: the Modal acts on the key first and stops it, so that listener never ran.
  const [bulkBusy, setBulkBusy]   = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = actionBusy || bulkBusy;
  const [bulkError, setBulkError] = useState<string | null>(null);
  const [bulkMessage, setBulkMessage] = useState<string | null>(null);

  // Read from the backend's permission map rather than a role list copied here:
  // archive/delete are rbac("client","write") and rbac("client","delete"), and a
  // second copy of who holds those is a copy that can drift out of step.
  const { can, resolved: permissionsResolved } = usePermissions();
  // A Partner has every client, so an empty list means the firm has none; anybody else sees the ones assigned to them (POST-B-043).
  const seesEveryClient = useAuth().userRole === "Partner";
  const canArchive = can("client", "write");
  // Adding (and importing) a client is the same permission: `rbac("client","write")` on the route and the same pair in the
  // database's policy. The button used to be drawn for every role and ended, for one without it, in a refusal (POST-A-488).
  const canAdd = can("client", "write");
  const canDelete  = can("client", "delete");
  const hasActions = canArchive || canDelete;

  // ── Data loading ────────────────────────────────────────────────────────────

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // The last answer is painted at once and the real read always follows; the line under the title says so while they differ.
      const data = await getClientsStale(filter, (last, readAt) => {
        setClients(last); setFiltered(last); setPaintedFrom(readAt); setLoading(false);
      });
      setPaintedFrom(null);
      setClients(data);
      setFiltered(data);
      getLatestHealthScores(data.map((c) => c.id)).then(setHealthScores).catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load clients");
      // A list painted from the last read stays up and says it is not current; one that was never read stays empty.
    } finally {
      setLoading(false);
    }
  }, [filter]);

  // One firm-wide request, not one per client, and only for somebody who may read payroll. Failure is silent and the badges simply do not
  // appear: a payroll state is useful context on this screen, never the reason it exists, and a client list that refuses to render because
  // payroll could not be read would be a worse screen.
  const mayReadPayroll = permissionsResolved && can("payroll", "read");
  useEffect(() => {
    if (!mayReadPayroll) return;
    let live = true;
    api.payroll.payrollClientStates()
      .then((res) => {
        const rows = (res as { data?: { clients?: PayrollState[] } })?.data?.clients ?? [];
        if (live) setPayrollStates(Object.fromEntries(rows.map((r) => [r.client_id, r])));
      })
      .catch(() => { /* the badges simply do not appear, as the note above says; the list itself is unaffected */ });
    return () => { live = false; };
  }, [mayReadPayroll]);

  // Wait for Supabase session before fetching (RLS requires auth.uid()).
  useEffect(() => {
    const sb = getSupabaseClient();
    sb.auth.getSession().then(({ data }) => {
      if (data.session) load();
      else setLoading(false);
    });
    const { data: { subscription } } = sb.auth.onAuthStateChange((event) => {
      if (event === "SIGNED_IN") load();
    });
    return () => subscription.unsubscribe();
  }, [load]);

  // Client-side search filter. Null-safe across every searchable field (see
  // lib/clients/search): pan/gstin/email/etc. are nullable, so the search must
  // never call a string method on a missing value (BUG 001 — NULL pan crash).
  useEffect(() => {
    setFiltered(filterClients(clients, search));
  }, [search, clients]);

  // Close action dropdown on outside click
  useEffect(() => {
    if (!menuOpenId) return;
    function handleClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpenId(null);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [menuOpenId]);

  // Selection is over the visible list — a new filter tab shows a different
  // set of clients, so stale selected ids no longer make sense.
  useEffect(() => {
    setSelected(new Set());
    setBulkError(null);
    setBulkMessage(null);
  }, [filter]);

  // ── Handlers ────────────────────────────────────────────────────────────────

  function handleSaved(client: Client) {
    setClients(prev => {
      const idx = prev.findIndex(c => c.id === client.id);
      if (idx >= 0) {
        const updated = [...prev];
        updated[idx] = client;
        return updated;
      }
      return [client, ...prev];
    });
  }

  function openEdit(e: React.MouseEvent, client: Client) {
    e.preventDefault();
    e.stopPropagation();
    setEditClient(client);
    setModalOpen(true);
  }

  function openCreate() {
    setEditClient(null);
    setModalOpen(true);
  }

  // The client dropdown and the sidebar's Clients panel link here with `?add=1` (POST-A-488). The request is taken out of the
  // address at once so that a reload does not open the form again, and it is waited for until the permission map has
  // answered: asking sooner would read "not allowed" for a Partner.
  useEffect(() => {
    if (!permissionsResolved) return;
    if (!wantsToAddClient(window.location.search)) return;
    window.history.replaceState(null, "", window.location.pathname);
    if (canAdd) { setEditClient(null); setModalOpen(true); }
     
  }, [permissionsResolved, canAdd]);

  async function handleArchive() {
    if (!archiveTarget) return;
    setActionBusy(true);
    setActionError(null);
    try {
      await archiveClient(archiveTarget.id);
      setArchiveTarget(null);
      load();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Archive failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleRestore() {
    if (!restoreTarget) return;
    setActionBusy(true);
    setActionError(null);
    try {
      await restoreClient(restoreTarget.id);
      setRestoreTarget(null);
      load();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Restore failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleDelete() {
    if (!deleteTarget || deleteConfirmName !== deleteTarget.client_name) return;
    setActionBusy(true);
    setActionError(null);
    setDeleteBlockers(null);
    try {
      await permanentDeleteClient(deleteTarget.id);
      setDeleteTarget(null);
      setDeleteConfirmName("");
      load();
    } catch (e) {
      if (e instanceof DeleteBlockedError) {
        setDeleteBlockers(e.blockers);
        setActionError(null);
      } else {
        setActionError(e instanceof Error ? e.message : "Delete failed");
      }
    } finally {
      setActionBusy(false);
    }
  }

  function toggleRow(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  function toggleSelectAll() {
    setSelected((prev) => (prev.size === filtered.length ? new Set() : new Set(filtered.map((c) => c.id))));
  }

  function clearSelection() {
    setSelected(new Set());
    setBulkError(null);
    setBulkMessage(null);
  }

  // Bulk archive: skips already-archived clients client-side, runs the rest
  // in parallel, and reports partial failures without silently clearing the
  // selection — a prior bug in this codebase's shared DataTable component
  // cleared selection on partial failure and hid which rows still needed
  // attention, so this deliberately keeps selection whenever anything failed.
  async function bulkArchive() {
    if (selected.size === 0) return;
    setBulkBusy(true);
    setBulkError(null);
    setBulkMessage(null);

    const ids = Array.from(selected);
    const targets = ids.filter((id) => clients.find((c) => c.id === id)?.status !== "archived");
    const skipped = ids.length - targets.length;

    const results = await Promise.all(
      targets.map((id) =>
        archiveClient(id).then(
          () => ({ id, error: null as string | null }),
          (e) => ({ id, error: e instanceof Error ? e.message : "Archive failed" }),
        ),
      ),
    );
    const failed = results.filter((r) => r.error !== null);
    const succeeded = targets.length - failed.length;

    try {
      if (succeeded > 0) await load();
    } catch (e) {
      // The archives went through; only the refresh failed, so the roster on
      // screen still lists rows that are no longer active. Say which it is
      // rather than leaving the bulk bar disabled.
      setBulkError(e instanceof Error ? e.message : "Archived, but the client list could not be refreshed.");
      return;
    } finally {
      setBulkBusy(false);
    }

    if (failed.length > 0) {
      // The action completed with partial failures — report them, but still
      // clear the selection. The successfully-archived clients have left this
      // active-only roster, so keeping them selected just leaves a stale
      // "N selected" count. Mirrors the shared DataTable's bulk-action behavior.
      setBulkError(
        `Archived ${succeeded} of ${targets.length} client${targets.length === 1 ? "" : "s"}` +
        (skipped > 0 ? `, skipped ${skipped} already archived` : "") +
        `. Failed: ${failed.length} — ${failed[0].error}${failed.length > 1 ? ` (+${failed.length - 1} more)` : ""}.`
      );
      setSelected(new Set());
      return;
    }

    // Full success (skips are not failures) — clear selection.
    if (targets.length === 0) {
      setBulkMessage(`All ${skipped} selected client${skipped === 1 ? " is" : "s are"} already archived.`);
    } else {
      setBulkMessage(
        `Archived ${succeeded} client${succeeded === 1 ? "" : "s"}` +
        (skipped > 0 ? `. Skipped ${skipped} already archived.` : ".")
      );
    }
    setSelected(new Set());
  }

  // Bulk RESTORE — the other direction (sweep-clients-admin-05). The bulk bar
  // used to offer Archive alone, so on the Archived tab selecting a client and
  // pressing the only button reported "already archived" and wrote nothing;
  // the per-row Restore sits in a menu that only appears on hover. Same
  // partial-failure discipline as bulkArchive: report, then clear.
  async function bulkRestore() {
    if (selected.size === 0) return;
    setBulkBusy(true);
    setBulkError(null);
    setBulkMessage(null);

    const targets = Array.from(selected).filter(
      (id) => clients.find((c) => c.id === id)?.status === "archived");
    const results = await Promise.all(
      targets.map((id) =>
        restoreClient(id).then(
          () => ({ id, error: null as string | null }),
          (e) => ({ id, error: e instanceof Error ? e.message : "Restore failed" }),
        ),
      ),
    );
    const failed = results.filter((r) => r.error !== null);
    const succeeded = targets.length - failed.length;

    try {
      if (succeeded > 0) await load();
    } catch (e) {
      setBulkError(e instanceof Error ? e.message : "Restored, but the client list could not be refreshed.");
      return;
    } finally {
      setBulkBusy(false);
    }

    if (failed.length > 0) {
      setBulkError(
        `Restored ${succeeded} of ${targets.length} client${targets.length === 1 ? "" : "s"}` +
        `. Failed: ${failed.length} — ${failed[0].error}${failed.length > 1 ? ` (+${failed.length - 1} more)` : ""}.`
      );
    } else {
      setBulkMessage(`Restored ${succeeded} client${succeeded === 1 ? "" : "s"} to the active list.`);
    }
    setSelected(new Set());
  }

  // Which way each action would move the selection. A button is offered only
  // when it has something to act on, so the Archived tab offers Restore and
  // the Active tab offers Archive, and "All" offers whichever applies.
  const selectedArchived = clients.filter((c) => selected.has(c.id) && c.status === "archived").length;
  const selectedActive = selected.size - selectedArchived;

  async function handleClientImport(rows: ImportRow[]) {
    // Each row is created THROUGH THE SERVER (POST-A-619), which checks the PAN and the GSTIN's check digit and asks
    // the client permission; a row it refuses is reported with its own sentence and the others are still created.
    let imported = 0;
    const errors: string[] = [];
    for (const row of rows) {
      const kind = (row.gst_registration_type || "").trim().toLowerCase(), often = (row.gst_filing_frequency || "").trim().toLowerCase();
      if (row.gstin?.trim() && (!kind || (kind === "regular" && !often))) {
        errors.push(`${row.client_name}: say ${kind ? "whether it files GST returns monthly or quarterly" : "what type of GST registration it has"}`);
        continue;
      }
      try {
        const res = (await api.clients.create({
          client_name: row.client_name,
          entity_type: row.entity_type as Body<"POST /api/clients">["entity_type"],
          pan: row.pan.toUpperCase(),
          gstin: row.gstin?.toUpperCase() || null,
          mobile: row.mobile || null,
          email: row.email || null,
          city: row.city || null,
          state: row.state || null,
          pincode: row.pincode || null,
          gst_registration_type: kind || null,
          gst_filing_frequency: (often || null) as Body<"POST /api/clients">["gst_filing_frequency"],
        })) as { success?: boolean; error?: string | null };
        if (!res?.success) errors.push(`${row.client_name}: ${res?.error || "not created"}`);
        else imported++;
      } catch (e) {
        errors.push(`${row.client_name}: ${e instanceof Error ? e.message : "not created"}`);
      }
    }
    if (imported > 0) { forgetReads("clients"); load(); }
    return { imported, errors };
  }

  // ── Render ──────────────────────────────────────────────────────────────────

  return (
    <div className="p-4 sm:p-6 max-w-4xl mx-auto space-y-4">

      {/* Header */}
      <PageHeader
        title="Clients"
        subtitle={loading ? "\u00a0" : `${filtered.length} client${filtered.length !== 1 ? "s" : ""}`}
        actions={
          <div className="flex items-center gap-2">
            <button
              onClick={load}
              className="p-2 rounded-lg border border-ps-border hover:bg-ps-bg text-ps-label"
              title="Refresh"
            >
              <RefreshCw size={15} className={loading ? "animate-spin" : ""} />
            </button>
            {can("pipeline", "read") && (
              <Link
                href="/pipeline"
                className="flex items-center gap-2 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg transition-colors"
              >
                <KanbanSquare size={15} />
                Pipeline
              </Link>
            )}
            {canAdd && (
              <button
                onClick={() => setImportOpen(true)}
                className="flex items-center gap-2 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg transition-colors"
              >
                <Upload size={15} />
                Import CSV
              </button>
            )}
            <button
              onClick={() => downloadCsv("clients.csv", toCsv(filtered, CLIENT_EXPORT_COLUMNS))}
              disabled={filtered.length === 0}
              className="flex items-center gap-2 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Download size={15} />
              Export
            </button>
            {clients.length > 0 && <AskForClient />}
            {canAdd && (
              <button
                onClick={openCreate}
                className="flex items-center gap-2 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover transition-colors"
              >
                <Plus size={15} />
                Add Client
              </button>
            )}
          </div>
        }
      />

      {/* Filter tabs */}
      <div className="flex border-b border-ps-border ps-tabs">
        {FILTER_TABS.map(tab => (
          <button
            key={tab.id}
            onClick={() => { setFilter(tab.id); setSearch(""); }}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
              filter === tab.id
                ? "border-brand text-brand"
                : "border-transparent text-ps-label hover:text-ps-ink"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Search */}
      <div className="relative">
        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-ps-hint" />
        <Input aria-label="Search clients"
          value={search}
          onChange={e => setSearch(e.target.value)}
          placeholder="Search by name, PAN, GSTIN, email, city…"
          className="py-2.5 pl-9 pr-4"
        />
      </div>

      {/* Error */}
      {error && (
        <div role="alert" className="rounded-lg bg-state-problem-surface border border-state-problem-border px-4 py-3 text-sm text-state-problem">
          {error} —{" "}
          <button onClick={load} className="underline">retry</button>
        </div>
      )}

      {/* A list painted ahead of the real read says when it was read, and says so again if the real read failed (POST-A-124). */}
      {paintedFrom !== null && (
        <p role="status" className="text-xs text-ps-hint">
          {error
            ? `Showing the list as it was read at ${readAtText(paintedFrom)}. It could not be refreshed, so it may not be current.`
            : `Showing the list as it was read at ${readAtText(paintedFrom)} while the current one loads…`}
        </p>
      )}

      {/* Loading skeleton */}
      {loading && (
        <Card>
          <LoadingRegion label="Loading clients" noticeClassName="px-6">
            <div className="divide-y divide-ps-border">
              {[...Array(4)].map((_, i) => (
                <div key={i} className="flex items-center gap-4 px-4 sm:px-6 py-4">
                  <div className="w-10 h-10 rounded-full bg-ps-muted animate-pulse shrink-0" />
                  <div className="flex-1 space-y-2">
                    <div className="h-3 bg-ps-muted rounded animate-pulse w-48" />
                    <div className="h-2.5 bg-ps-muted rounded animate-pulse w-32" />
                  </div>
                </div>
              ))}
            </div>
          </LoadingRegion>
        </Card>
      )}

      {/* Empty state */}
      {!loading && !error && clients.length === 0 && (
        <div className="text-center py-16">
          <div className="w-14 h-14 rounded-2xl bg-brand-surface flex items-center justify-center mx-auto mb-4">
            {filter === "archived" ? <Archive size={24} className="text-ps-hint" /> : <Plus size={24} className="text-brand" />}
          </div>
          <h3 className="text-base font-semibold text-ps-ink mb-1">
            {filter === "archived" ? "No archived clients" : "No clients yet"}
          </h3>
          <p className="text-sm text-ps-label mb-4">
            {filter === "archived" ? "Archived clients will appear here"
              : seesEveryClient ? "Add your first client to get started" : "No client is assigned to you yet. Ask your firm's Partners for the ones you work on."}
          </p>
          {filter === "active" && !seesEveryClient && <span className="mr-2 inline-block"><AskForClient prominent /></span>}
          {filter === "active" && canAdd && (
            <button
              onClick={openCreate}
              className="inline-flex items-center gap-2 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover"
            >
              <Plus size={15} /> Add Client
            </button>
          )}
        </div>
      )}

      {/* No search results */}
      {!loading && !error && clients.length > 0 && filtered.length === 0 && (
        <div className="text-center py-10 text-sm text-ps-label">
          No clients match &ldquo;{search}&rdquo;
        </div>
      )}

      {/* Bulk select — Archive / Restore (Manager+). Selection is over `filtered`. */}
      {!loading && filtered.length > 0 && canArchive && (
        <div className="flex items-center gap-2 px-1">
          <input
            type="checkbox"
            aria-label="Select all visible clients"
            checked={filtered.length > 0 && selected.size === filtered.length}
            ref={(el) => { if (el) el.indeterminate = selected.size > 0 && selected.size < filtered.length; }}
            onChange={toggleSelectAll}
            className="h-3.5 w-3.5 rounded border-ps-border-strong"
          />
          <span className="text-3xs text-ps-hint">Select all visible</span>
        </div>
      )}

      {!loading && canArchive && selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-brand-light bg-brand-surface px-3 py-2 text-xs">
          <span className="font-semibold text-brand-dark">{selected.size} selected</span>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {selectedActive > 0 && (
              <Button variant="plain" size="none"
                onClick={bulkArchive}
                disabled={actionInFlight}
                className="inline-flex items-center gap-1.5 rounded-lg border border-brand-light bg-white px-2.5 py-1.5 font-medium text-brand hover:bg-ps-hover disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Archive size={12} />
                {bulkBusy ? "Working…" : selectedArchived > 0 ? `Archive ${selectedActive}` : "Archive"}
              </Button>
            )}
            {selectedArchived > 0 && (
              <Button variant="plain" size="none"
                onClick={bulkRestore}
                disabled={actionInFlight}
                className="inline-flex items-center gap-1.5 rounded-lg border border-brand-light bg-white px-2.5 py-1.5 font-medium text-brand hover:bg-ps-hover disabled:cursor-not-allowed disabled:opacity-50"
              >
                <RotateCcw size={12} />
                {bulkBusy ? "Working…" : selectedActive > 0 ? `Restore ${selectedArchived}` : "Restore"}
              </Button>
            )}
            <button onClick={clearSelection} disabled={bulkBusy} className="text-ps-label hover:text-brand disabled:opacity-50" aria-label="Clear selection">
              <X size={14} />
            </button>
          </div>
        </div>
      )}
      {!loading && canArchive && bulkError && <p className="text-xs text-state-problem px-1">{bulkError}</p>}
      {!loading && canArchive && bulkMessage && <p className="text-xs text-ps-label px-1">{bulkMessage}</p>}

      {/* Client list */}
      {!loading && filtered.length > 0 && (
        <Card>
          <CardContent className="p-0 divide-y divide-ps-border">
            {filtered.map((c) => {
              const isArchived = c.status === "archived";
              return (
                <div
                  key={c.id}
                  className="relative flex items-center gap-4 px-4 sm:px-6 py-4 hover:bg-ps-bg transition-colors group max-sm:flex-wrap max-sm:gap-x-3 max-sm:gap-y-2 max-sm:px-4"
                >
                  {/* Full-row clickable link, behind buttons */}
                  <Link
                    href={`/clients/${c.id}`}
                    className="absolute inset-0"
                    aria-label={`Open ${c.client_name}`}
                  />

                  {/* Bulk-select checkbox — z-10 to sit above the full-row Link */}
                  {canArchive && (
                    <input
                      type="checkbox"
                      aria-label={`Select ${c.client_name}`}
                      checked={selected.has(c.id)}
                      onChange={() => toggleRow(c.id)}
                      className="relative z-10 h-3.5 w-3.5 rounded border-ps-border-strong shrink-0"
                    />
                  )}

                  {/* Avatar */}
                  <div className={`w-10 h-10 rounded-full flex items-center justify-center font-bold text-sm shrink-0 ${
                    isArchived ? "bg-ps-muted text-ps-label" : "bg-brand-surface text-brand"
                  }`}>
                    {c.client_name[0]}
                  </div>

                  {/* Name + identifier */}
                  <div className="flex-1 min-w-0 max-sm:basis-[calc(100%-6rem)]">
                    <p className={`text-sm font-semibold ${isArchived ? "text-ps-hint" : "text-ps-ink"}`}>
                      {c.client_name}
                    </p>
                    <p className="text-xs text-ps-label font-mono mt-0.5">{c.gstin ?? c.pan}</p>
                  </div>

                  {/* Entity + PAN. On a phone the identifier is already under the name, and the row has no room. */}
                  <div className="text-right mr-2 max-sm:hidden">
                    <p className="text-xs text-ps-label">{ENTITY_LABELS[c.entity_type] ?? c.entity_type}</p>
                    <p className="text-xs font-mono text-ps-label">{c.pan}</p>
                  </div>

                  {healthScores[c.id] !== undefined && (
                    <HealthBadgeLight score={healthScores[c.id]} />
                  )}

                  {(() => {
                    const p = payrollBadge(payrollStates[c.id]);
                    return p ? (
                      <Badge variant="secondary" className={`text-xs ${p.className}`} title={p.title}>
                        {p.label}
                      </Badge>
                    ) : null;
                  })()}

                  <Badge
                    variant="secondary"
                    className={`text-xs ${isArchived ? "bg-ps-muted text-ps-label" : "bg-state-ready-surface text-state-ready"}`}
                  >
                    {statusWords(c.status)}
                  </Badge>

                  {/* Edit button */}
                  {canAdd && (
                    <button
                      onClick={e => openEdit(e, c)}
                      className="relative z-10 p-1.5 rounded-md opacity-0 group-hover:opacity-100 hover:bg-ps-muted text-ps-label transition-all [@media(pointer:coarse)]:opacity-100"
                      title="Edit client"
                    >
                      <Pencil size={13} />
                    </button>
                  )}

                  {/* Action dropdown */}
                  {hasActions && (
                    <div
                      className="relative z-10"
                      ref={menuOpenId === c.id ? menuRef : undefined}
                    >
                      <button
                        onClick={e => {
                          e.preventDefault();
                          e.stopPropagation();
                          setMenuOpenId(menuOpenId === c.id ? null : c.id);
                        }}
                        className="p-1.5 rounded-md opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:bg-ps-muted text-ps-label transition-all [@media(pointer:coarse)]:opacity-100"
                        title="More actions"
                      >
                        <MoreVertical size={13} />
                      </button>

                      {menuOpenId === c.id && (
                        <div className="absolute right-0 top-8 bg-white rounded-lg shadow-lg border border-ps-border py-1 min-w-40">
                          {canArchive && !isArchived && (
                            <button
                              onClick={() => {
                                setMenuOpenId(null);
                                setArchiveTarget(c);
                                setActionError(null);
                              }}
                              className="w-full flex items-center gap-2 px-3 py-2 text-sm text-ps-label hover:bg-ps-bg"
                            >
                              <Archive size={13} /> Archive
                            </button>
                          )}
                          {canArchive && isArchived && (
                            <button
                              onClick={() => {
                                setMenuOpenId(null);
                                setRestoreTarget(c);
                                setActionError(null);
                              }}
                              className="w-full flex items-center gap-2 px-3 py-2 text-sm text-ps-label hover:bg-ps-bg"
                            >
                              <RotateCcw size={13} /> Restore
                            </button>
                          )}
                          {canDelete && (
                            <>
                              {canArchive && <div className="my-1 border-t border-ps-border" />}
                              <button
                                onClick={() => {
                                  setMenuOpenId(null);
                                  setDeleteTarget(c);
                                  setDeleteConfirmName("");
                                  setDeleteBlockers(null);
                                  setActionError(null);
                                }}
                                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-state-problem hover:bg-state-problem-hover"
                              >
                                <Trash2 size={13} /> Permanent Delete
                              </button>
                            </>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  <ChevronRight size={16} className="relative z-10 text-ps-hint group-hover:text-ps-label shrink-0" />
                </div>
              );
            })}
          </CardContent>
        </Card>
      )}

      {/* ── Archive modal ─────────────────────────────────────────────────── */}
      {archiveTarget && (
        <Modal title="Archive Client" onClose={() => { if (!actionBusy) { setArchiveTarget(null); setActionError(null); } }}>
            <p className="text-sm text-ps-label mb-1">
              Archive <span className="font-semibold">{archiveTarget.client_name}</span>?
            </p>
            <p className="text-sm text-ps-label mb-4">
              This client will be hidden from the active list. All data and history are preserved and can be restored at any time.
            </p>
            {actionError && <p className="text-sm text-state-problem mb-3">{actionError}</p>}
            <div className="flex justify-end gap-2">
              <button
                onClick={() => { setArchiveTarget(null); setActionError(null); }}
                disabled={actionBusy}
                className="px-4 py-2 text-sm rounded-lg border border-ps-border text-ps-label hover:bg-ps-bg disabled:opacity-50"
              >
                Cancel
              </button>
              <Button variant="plain" size="none"
                onClick={handleArchive}
                disabled={actionInFlight}
                className="px-4 py-2 text-sm rounded-lg bg-state-attention text-white hover:bg-state-attention/90 disabled:opacity-50"
              >
                {actionBusy ? "Archiving…" : "Archive"}
              </Button>
            </div>
        </Modal>
      )}

      {/* ── Restore modal ─────────────────────────────────────────────────── */}
      {restoreTarget && (
        <Modal title="Restore Client" onClose={() => { if (!actionBusy) { setRestoreTarget(null); setActionError(null); } }}>
            <p className="text-sm text-ps-label mb-4">
              Restore <span className="font-semibold">{restoreTarget.client_name}</span> to the active client list?
            </p>
            {actionError && <p className="text-sm text-state-problem mb-3">{actionError}</p>}
            <div className="flex justify-end gap-2">
              <button
                onClick={() => { setRestoreTarget(null); setActionError(null); }}
                disabled={actionBusy}
                className="px-4 py-2 text-sm rounded-lg border border-ps-border text-ps-label hover:bg-ps-bg disabled:opacity-50"
              >
                Cancel
              </button>
              <Button variant="plain" size="none"
                onClick={handleRestore}
                disabled={actionInFlight}
                className="px-4 py-2 text-sm rounded-lg bg-state-ready text-white hover:bg-state-ready/90 disabled:opacity-50"
              >
                {actionBusy ? "Restoring…" : "Restore"}
              </Button>
            </div>
        </Modal>
      )}

      {/* ── Delete modal ──────────────────────────────────────────────────── */}
      {deleteTarget && (
        <Modal title="Permanently Delete" note={<span className="font-medium text-state-problem">This cannot be undone</span>}
          onClose={() => { if (!actionBusy) { setDeleteTarget(null); setDeleteConfirmName(""); setDeleteBlockers(null); setActionError(null); } }}>
            {!deleteBlockers && (
              <>
                <p className="text-sm text-ps-label mb-3">
                  Permanently delete <span className="font-semibold">{deleteTarget.client_name}</span>? Consider archiving to preserve history instead.
                </p>
                <label className="block text-xs font-medium text-ps-label mb-1">
                  Type <span className="font-mono font-bold">{deleteTarget.client_name}</span> to confirm
                </label>
                <Input aria-label={`Type ${deleteTarget.client_name} to confirm`}
                  value={deleteConfirmName}
                  onChange={e => setDeleteConfirmName(e.target.value)}
                  placeholder={deleteTarget.client_name}
                  className="mb-4"
                />
                {actionError && <p className="text-sm text-state-problem mb-3">{actionError}</p>}
              </>
            )}

            {deleteBlockers && (
              <div className="mb-4 bg-state-attention-surface border border-state-attention-border rounded-lg p-3">
                <p className="text-xs font-semibold text-state-attention mb-1">Cannot delete — linked records exist:</p>
                <ul className="text-xs text-state-attention list-disc list-inside space-y-0.5">
                  {deleteBlockers.map((b, i) => <li key={i}>{b}</li>)}
                </ul>
                <p className="text-xs font-medium text-state-attention mt-2">Archive this client instead to preserve all history.</p>
              </div>
            )}

            <div className="flex justify-end gap-2">
              <button
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteConfirmName("");
                  setDeleteBlockers(null);
                  setActionError(null);
                }}
                disabled={actionBusy}
                className="px-4 py-2 text-sm rounded-lg border border-ps-border text-ps-label hover:bg-ps-bg disabled:opacity-50"
              >
                {deleteBlockers ? "Close" : "Cancel"}
              </button>

              {deleteBlockers && canArchive && (
                <button
                  onClick={() => {
                    const target = deleteTarget;
                    setDeleteTarget(null);
                    setDeleteBlockers(null);
                    setDeleteConfirmName("");
                    setActionError(null);
                    setArchiveTarget(target);
                  }}
                  className="px-4 py-2 text-sm rounded-lg bg-state-attention text-white hover:bg-state-attention/90"
                >
                  Archive Instead
                </button>
              )}

              {!deleteBlockers && (
                <Button variant="plain" size="none"
                  onClick={handleDelete}
                  disabled={actionInFlight || deleteConfirmName !== deleteTarget.client_name}
                  className="px-4 py-2 text-sm rounded-lg bg-state-problem text-white hover:bg-state-problem/90 disabled:opacity-40"
                >
                  {actionBusy ? "Deleting…" : "Delete Permanently"}
                </Button>
              )}
            </div>
        </Modal>
      )}

      {/* ── Form modal ────────────────────────────────────────────────────── */}
      <ClientFormModal
        open={modalOpen}
        onClose={() => { setModalOpen(false); setEditClient(null); }}
        onSaved={handleSaved}
        editClient={editClient}
      />

      {importOpen && (
        <CsvImportModal
          title="Import Clients from CSV"
          columns={CLIENT_IMPORT_COLUMNS}
          templateFilename="practicesync-clients-template.xlsx"
          onClose={() => setImportOpen(false)}
          onImport={handleClientImport}
          validateRow={(row) => {
            const errs: string[] = [];
            const panIssue = row.pan?.trim() ? panProblem(row.pan) : "PAN is required. IT Act §139A — e.g. AABCU9603R.";
            if (panIssue) errs.push(panIssue);
            const gstinIssue = gstinProblem(row.gstin);
            if (gstinIssue) errs.push(gstinIssue);
            if (row.entity_type && !VALID_ENTITY_TYPES.includes(row.entity_type)) errs.push(`Invalid entity type`);
            return errs;
          }}
        />
      )}
    </div>
  );
}
