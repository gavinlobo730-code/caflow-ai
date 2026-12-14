"use client";

/**
 * Platform Admin (Super Admin) console — /platform.
 *
 * Sits ABOVE firms; gated by the platform_admins allowlist (server-side). NOT in
 * the firm sidebar. Self-gates: requires a session AND platform-admin status,
 * else redirects away. Visibility + control only (no firm data editing).
 */
import { useState, useEffect, useCallback, useMemo } from "react";
import { arrayOrEmpty } from "@/lib/api/shape";
import { useRouter } from "next/navigation";
import { Building2, Users, ShieldCheck, Ban, RotateCcw, Trash2, Loader2, AlertCircle, RefreshCw, AlertTriangle, KeyRound } from "lucide-react";
import { useAuth } from "@/lib/auth/AuthContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api, type PurgeRequestRow } from "@/lib/api";
import { DataTable } from "@/components/ui/data-table";
import { confirmDialog, promptDialog } from "@/components/ui/confirm-dialog";
import type { Column, FilterDef } from "@/lib/table/types";
import { formatDate } from "@/lib/services/formatting";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion } from "@/components/ui/skeleton";
import { stepUpWithCode, withFreshCode } from "@/lib/auth/freshCodeStepUp";
import { DueDateExtensionsPanel } from "@/components/platform/DueDateExtensionsPanel";
import { PRODUCT_NAME } from "@/lib/brand";

interface FirmRow { id: string; name: string; created_at: string; users: number; clients: number; status: string }
interface Stats { total_firms: number; active_firms: number; suspended_firms: number; total_users: number; total_clients: number }
interface FirmUser { name: string; email: string; role: string; status: string }

const STATUS_BADGE: Record<string, string> = {
  active: "bg-state-ready-surface text-state-ready",
  suspended: "bg-state-attention-surface text-state-attention",
  deleted: "bg-state-done-surface text-state-done",
};

export default function PlatformAdminPage() {
  const { session, loading: authLoading, signOut, refreshUserContext } = useAuth();
  const router = useRouter();
  // "error" is distinct from "denied": denied = the server authoritatively said
  // "not a platform admin" (→ redirect); error = we could NOT get an answer
  // (network/timeout/backend/config failure) and must NOT silently bounce a
  // legitimate admin. We surface the real error + a Retry instead.
  const [gate, setGate] = useState<"checking" | "denied" | "error" | "ok">("checking");
  const [gateErr, setGateErr] = useState<string>("");
  const [dataErr, setDataErr] = useState<string>("");
  const [stats, setStats] = useState<Stats | null>(null);
  const [firms, setFirms] = useState<FirmRow[]>([]);
  const [detail, setDetail] = useState<{ firm: FirmRow; users: FirmUser[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);
  // Permanent (hard) delete — MFA step-up + typed confirmation.
  const [purgeTarget, setPurgeTarget] = useState<FirmRow | null>(null);
  const [purgeCode, setPurgeCode] = useState("");
  const [purgeName, setPurgeName] = useState("");
  const [purgeBusy, setPurgeBusy] = useState(false);
  const [purgeErr, setPurgeErr] = useState("");
  // POST-B-350: the permanent deletes asked for and waiting their 24 hours, and the one being confirmed.
  const [purgeReqs, setPurgeReqs] = useState<PurgeRequestRow[]>([]);
  const [confirmTarget, setConfirmTarget] = useState<PurgeRequestRow | null>(null);
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = purgeBusy || rowBusy;

  const cleanErr = (e: unknown, fallback: string) =>
    e instanceof Error ? e.message.replace(/^API error \d+:\s*/, "") : fallback;

  // Firms table columns/filters for the shared DataTable. Defined at the top so
  // the hooks run unconditionally (the gate branch below early-returns). Row
  // actions live inline via the `rowActions` prop, where the handlers are in scope.
  const columns: Column<FirmRow>[] = useMemo(() => [
    {
      key: "name", header: "Firm", accessor: (f) => f.name,
      searchable: true, sortable: true, sticky: true, hideable: false,
      render: (f) => <span className="font-medium text-ps-ink">{f.name}</span>,
    },
    {
      key: "created_at", header: "Created", accessor: (f) => f.created_at,
      sortable: true,
      render: (f) => <span className="text-ps-label whitespace-nowrap">{f.created_at ? formatDate(f.created_at) : "—"}</span>,
    },
    {
      key: "users", header: "Users", accessor: (f) => f.users,
      sortable: true, align: "right",
    },
    {
      key: "clients", header: "Clients", accessor: (f) => f.clients,
      sortable: true, align: "right",
    },
    {
      key: "status", header: "Status", accessor: (f) => f.status,
      sortable: true,
      render: (f) => (
        <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[f.status] ?? "bg-ps-muted text-ps-label"}`}>
          {f.status}
        </span>
      ),
    },
  ], []);

  const filters: FilterDef<FirmRow>[] = useMemo(() => [
    {
      key: "status", label: "Status", type: "select", accessor: (f) => f.status,
      options: [
        { value: "active", label: "Active" },
        { value: "suspended", label: "Suspended" },
        { value: "deleted", label: "Deleted" },
      ],
    },
  ], []);

  const load = useCallback(async () => {
    const [s, f, r] = await Promise.all([api.platform.stats(), api.platform.firms(), api.platform.listPurgeRequests()]);
    setStats(s.data);
    setFirms(arrayOrEmpty(f.data));
    // The deletes still open: waiting, under way or stopped part-way (POST-A-700).
    setPurgeReqs(arrayOrEmpty<PurgeRequestRow>(r.data?.open));
  }, []);

  // Gate: must be signed in AND a platform admin. Authorization (is_platform_admin)
  // is decided ONLY by a SUCCESSFUL /me response; any request failure is treated
  // as "couldn't verify" (error state), never as "denied".
  const verify = useCallback(async () => {
    // A gate that is already open stays open while it is read again (POST-A-528): the effect below runs `verify` whenever the context's
    // session object changes, which a verified code and the hourly token refresh both cause, and "checking" draws a spinner in place of
    // the page, so an administrator who had stepped up or had typed something lost it. Only a first check, or one after a failure or a
    // refusal, shows "checking". A re-check that says no takes the page away at once (`denied`, below), and one that fails shows the
    // error state, exactly as before: the gate is never kept open by a read that did not confirm it.
    setGate((g) => (g === "ok" ? g : "checking"));
    setGateErr("");
    // Authoritative session check. /platform is a PUBLIC, self-gating route, so
    // (unlike AuthGuard-protected pages) its body runs even while the context
    // session is transiently null — e.g. a slow token refresh trips AuthContext's
    // 5s safety timeout, or a one-off getSession error. Trusting the context
    // `session` here would bounce a signed-in admin to /login. Read the session
    // straight from the Supabase store (the same source the api client uses), so
    // only a CONFIRMED-null session means "not signed in".
    let live;
    try {
      ({ data: { session: live } } = await getSupabaseClient().auth.getSession());
    } catch {
      ({ data: { session: live } } = await getSupabaseClient().auth.getSession());
    }
    if (!live) { router.replace("/login"); return; }
    try {
      // Cold-start tolerance: the free-tier backend may be asleep and the first
      // call can exceed the client abort. Retry once before giving up so a
      // legitimate admin isn't bounced by a 50s wake-up.
      let me;
      try {
        me = await api.platform.me();
      } catch {
        me = await api.platform.me();
      }
      if (me.data?.is_platform_admin !== true) {
        setGate("denied");
        router.replace("/");
        return;
      }
      setGate("ok");
    } catch (e) {
      setGateErr(cleanErr(e, "Could not verify platform access."));
      setGate("error");
    }
  }, [router]);

  // Wait for the initial auth resolution to settle, then verify authoritatively.
  // We intentionally do NOT branch on the context `session` here — verify() reads
  // the live session itself, which is race-proof against the 5s safety timeout.
  useEffect(() => {
    if (authLoading) return;
    verify();
  }, [authLoading, session, verify]);

  // Load firm data only AFTER the gate opens, in a separate effect. A failure
  // here shows an inline banner — it must never re-enter the auth gate and
  // redirect a verified admin away (the original bug).
  useEffect(() => {
    if (gate !== "ok") return;
    setDataErr("");
    load().catch((e) => setDataErr(cleanErr(e, "Could not load platform data.")));
  }, [gate, load]);

  // While a permanent delete runs (in steps on the server, POST-A-700), the list is read again every few seconds, so its progress and
  // its end are seen without a reload.
  const deleteUnderWay = purgeReqs.some((r) => r.under_way || r.status === "scheduled");
  useEffect(() => {
    if (gate !== "ok" || !deleteUnderWay) return;
    const timer = setTimeout(() => { load().catch(() => {}); }, 4000);
    return () => clearTimeout(timer);
  }, [gate, deleteUnderWay, purgeReqs, load]);

  function notify(msg: string, ok: boolean) {
    setToast({ msg, ok });
    setTimeout(() => setToast(null), 5000);
  }

  async function act(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    try {
      await fn();
      notify(ok, true);
      await load();
      setDetail(null);
      // If the current user's own firm was deleted, sign them out cleanly.
      try {
        const stillHasFirm = await refreshUserContext();
        if (!stillHasFirm) { await signOut(); router.replace("/login"); return; }
      } catch { /* network error — leave session intact */ }
    } catch (e) {
      notify(e instanceof Error ? e.message.replace(/^API error \d+:\s*/, "") : "Action failed", false);
    } finally {
      setBusy(false);
    }
  }

  // A FRESH AUTHENTICATOR CODE (POST-A-484): `stepUpWithCode` and `withFreshCode` live in lib/auth/freshCodeStepUp, shared with
  // the year-lock screen's PIN reset (POST-B-335).
  async function suspend(f: FirmRow) {
    const reason = await promptDialog({
      title: `Suspend "${f.name}"?`,
      message: "This blocks all its users.",
      label: "Reason (required)",
      required: true,
      danger: true,
      confirmLabel: "Suspend",
    });
    if (!reason || !reason.trim()) return;
    await act(() => withFreshCode(() => api.platform.suspend(f.id, reason.trim())), `Suspended ${f.name}`);
  }
  async function unsuspend(f: FirmRow) { await act(() => api.platform.unsuspend(f.id), `Reactivated ${f.name}`); }
  async function softDelete(f: FirmRow) {
    if (!(await confirmDialog({ message: `Soft-delete "${f.name}"? Records are preserved but all access is blocked.`, danger: true }))) return;
    await act(() => withFreshCode(() => api.platform.softDelete(f.id)), `Deleted ${f.name}`);
  }
  async function view(f: FirmRow) {
    setRowBusy(true);
    try {
    const u = await api.platform.firmUsers(f.id);
    // `detail` is built HERE from a row already in hand plus one payload, so
    // the object is not the thing that needs a kind-check — the LIST is.
    // `arrayOrEmpty` is the whole of the fix; `objectWithLists` would be
    // narrowing an object this screen just constructed.
    setDetail({ firm: f, users: arrayOrEmpty<FirmUser>(u.data) });
  } finally { setRowBusy(false); }
  }

  function openPurge(f: FirmRow) {
    setPurgeTarget(f); setPurgeCode(""); setPurgeName(""); setPurgeErr("");
  }

  function openConfirm(r: PurgeRequestRow) {
    setConfirmTarget(r); setPurgeCode(""); setPurgeName(""); setPurgeErr("");
  }

  // A waiting request is cancelled with a fresh code (the server asks for one); nothing was ever deleted.
  async function cancelPurge(r: PurgeRequestRow) {
    if (!(await confirmDialog({ message: `Cancel the permanent delete of ${r.firm_name}? Nothing has been deleted.`,
      confirmLabel: "Cancel the request" }))) return;
    await act(() => withFreshCode(() => api.platform.cancelPurge(r.id)), `The permanent delete of ${r.firm_name} is cancelled`);
  }

  // ASKING for a permanent delete (POST-B-350). The code is proved to the sign-in service first, so the request carries a code
  // entered a moment ago, and the server checks it and the typed name again. Nothing is deleted: the request waits 24 hours.
  async function requestPurge() {
    if (!purgeTarget) return;
    if (purgeName.trim() !== purgeTarget.name) { setPurgeErr("Firm name does not match."); return; }
    const code = purgeCode.replace(/\s/g, "");
    if (!/^\d{6}$/.test(code)) { setPurgeErr("Enter the 6-digit code from your authenticator app."); return; }
    setPurgeBusy(true); setPurgeErr("");
    try {
      await stepUpWithCode(code);
      const res = await api.platform.requestPurge(purgeTarget.id, purgeName);
      const when = res?.data?.wipe_after_words;
      notify(`Asked to delete ${purgeTarget.name} permanently. Nothing is deleted yet${when ? `: it can be confirmed from ${when}` : ""}.`, true);
      setPurgeTarget(null);
      await load();
    } catch (e) {
      setPurgeErr(e instanceof Error ? e.message.replace(/^API error \d+:\s*/, "") : "The request could not be made.");
    } finally {
      setPurgeBusy(false);
    }
  }

  // CONFIRMING a waiting request after its wait: the one step that deletes. A fresh code and the name typed again, both checked by
  // the server, which also refuses the administrator who asked once a second administrator exists.
  async function confirmPurge() {
    if (!confirmTarget) return;
    if (purgeName.trim() !== confirmTarget.firm_name) { setPurgeErr("Firm name does not match."); return; }
    const code = purgeCode.replace(/\s/g, "");
    if (!/^\d{6}$/.test(code)) { setPurgeErr("Enter the 6-digit code from your authenticator app."); return; }
    setPurgeBusy(true); setPurgeErr("");
    try {
      await stepUpWithCode(code);
      const begun = confirmTarget.status !== "waiting";
      const out = await api.platform.confirmPurge(confirmTarget.id, purgeName);
      // A FIRST confirmation schedules the delete thirty minutes on and tells the firm's people (POST-A-701); a delete that stopped
      // part-way, or one whose thirty minutes passed with nothing begun, begins now and runs in steps (POST-A-700).
      notify(begun
        ? `The permanent delete of ${confirmTarget.firm_name} has begun; the list below shows how far it has got.`
        : `The permanent delete of ${confirmTarget.firm_name} is confirmed and begins at ${out?.data?.erase_after_words ?? "thirty minutes from now"}. Its people have been told; it can be cancelled until then.`, true);
      setConfirmTarget(null);
      await load();
      setDetail(null);
      // If the purged firm was the current user's own firm, sign them out.
      try {
        const stillHasFirm = await refreshUserContext();
        if (!stillHasFirm) { await signOut(); router.replace("/login"); return; }
      } catch { /* network error — leave session intact */ }
    } catch (e) {
      setPurgeErr(e instanceof Error ? e.message.replace(/^API error \d+:\s*/, "") : "Permanent delete failed.");
    } finally {
      setPurgeBusy(false);
    }
  }

  if (gate !== "ok") {
    if (gate === "error") {
      return (
        <div className="flex h-screen items-center justify-center bg-ps-bg p-4 sm:p-6">
          <div className="bg-white rounded-2xl border border-ps-border shadow-sm max-w-md w-full p-4 sm:p-6 text-center space-y-4">
            <div className="w-10 h-10 rounded-full bg-state-attention-surface flex items-center justify-center mx-auto"><AlertCircle size={18} className="text-state-attention" /></div>
            <div>
              <h2 className="text-base font-semibold text-ps-ink">Couldn’t verify access</h2>
              <p className="text-sm text-ps-label mt-1">We couldn’t reach the platform service to confirm your access. This is not a denial — it’s a connection problem.</p>
              {gateErr && <p className="text-xs text-ps-hint mt-2 break-words font-mono bg-ps-bg rounded-md px-2 py-1">{gateErr}</p>}
            </div>
            <button onClick={() => verify()} className="inline-flex items-center gap-2 rounded-lg bg-brand-dark text-white text-sm font-medium px-4 py-2 hover:bg-brand">
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        </div>
      );
    }
    return (
      <div className="flex h-screen items-center justify-center text-ps-label">
        {gate === "checking" ? (
          <LoadingRegion label="Verifying access" noticeClassName="justify-center text-center">
            <span className="flex items-center gap-2"><Loader2 className="animate-spin" size={16} /> Verifying access…</span>
          </LoadingRegion>
        ) : "Redirecting…"}
      </div>
    );
  }

  const KPIS = stats ? [
    { label: "Total Firms", value: stats.total_firms, icon: Building2 },
    { label: "Active", value: stats.active_firms, icon: ShieldCheck },
    { label: "Suspended", value: stats.suspended_firms, icon: Ban },
    { label: "Total Users", value: stats.total_users, icon: Users },
    { label: "Total Clients", value: stats.total_clients, icon: Building2 },
  ] : [];

  return (
    <div className="min-h-screen bg-ps-bg p-4 sm:p-6 lg:p-8 max-w-ps-data mx-auto space-y-6">
      <PageHeader
        icon={<div className="w-8 h-8 rounded-lg bg-brand-dark flex items-center justify-center"><ShieldCheck size={16} className="text-white" /></div>}
        title="Platform Admin"
        subtitle={`Manage firms using ${PRODUCT_NAME}`}
      />

      {toast && (
        <div className={`rounded-lg px-4 py-3 text-sm font-medium flex items-center gap-2 ${toast.ok ? "bg-state-ready-surface text-state-ready border border-state-ready-border" : "bg-state-problem-surface text-state-problem border border-state-problem-border"}`}>
          <AlertCircle size={14} /> {toast.msg}
        </div>
      )}

      {/* KPI cards */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {KPIS.map((k) => (
          <div key={k.label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <div className="w-8 h-8 rounded-lg bg-ps-bg flex items-center justify-center mb-2"><k.icon size={15} className="text-ps-label" /></div>
            <p className="text-2xl font-bold text-ps-ink">{k.value}</p>
            <p className="text-xs text-ps-label mt-0.5">{k.label}</p>
          </div>
        ))}
      </div>

      {/* Firms table — shared DataTable (search, sort, status filter, pagination, export, prefs) */}
      <div className="space-y-2">
        <h2 className="text-sm font-semibold text-ps-ink">{firms.length} firms</h2>
        <DataTable
          data={firms}
          columns={columns}
          filters={filters}
          getRowId={(f) => f.id}
          error={dataErr || null}
          onRetry={() => { setDataErr(""); load().catch((e) => setDataErr(cleanErr(e, "Could not load platform data."))); }}
          onRefresh={() => { setDataErr(""); load().catch((e) => setDataErr(cleanErr(e, "Could not load platform data."))); }}
          searchPlaceholder="Search firms by name…"
          initialSort={{ key: "created_at", dir: "desc" }}
          exportFilename="platform-firms"
          persistKey="platform.firms"
          emptyTitle="No firms yet"
          rowActions={(f) => (
            <div className="flex items-center justify-end gap-3 flex-wrap text-xs">
              <button disabled={actionInFlight} onClick={() => view(f)} className="text-link hover:underline">View</button>
              {f.status === "active" && <Button variant="plain" size="none" onClick={() => suspend(f)} disabled={busy} className="text-state-attention hover:underline flex items-center gap-1"><Ban size={11} /> Suspend</Button>}
              {f.status === "suspended" && <Button variant="plain" size="none" onClick={() => unsuspend(f)} disabled={busy} className="text-state-ready hover:underline flex items-center gap-1"><RotateCcw size={11} /> Unsuspend</Button>}
              {f.status !== "deleted" && <Button variant="plain" size="none" onClick={() => softDelete(f)} disabled={busy} className="text-state-problem hover:underline flex items-center gap-1"><Trash2 size={11} /> Delete</Button>}
              <button onClick={() => openPurge(f)} disabled={busy} className="text-state-problem hover:underline flex items-center gap-1 font-medium"><AlertTriangle size={11} /> Delete permanently</button>
            </div>
          )}
        />
      </div>

      {/* Firm detail (read-only) */}
      {detail && (
        // The shared dialog (POST-A-130): named for the firm, modal, Tab kept inside, Escape closes it, focus given back. It only reads.
        <Modal title={detail.firm.name} maxWidthClass="max-w-lg" onClose={() => setDetail(null)}>
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div><p className="text-xs text-ps-hint">Created</p><p className="text-ps-ink">{detail.firm.created_at ? formatDate(detail.firm.created_at) : "—"}</p></div>
                <div><p className="text-xs text-ps-hint">Status</p><p className="text-ps-ink">{detail.firm.status}</p></div>
                <div><p className="text-xs text-ps-hint">Users</p><p className="text-ps-ink">{detail.firm.users}</p></div>
                <div><p className="text-xs text-ps-hint">Clients</p><p className="text-ps-ink">{detail.firm.clients}</p></div>
              </div>
              <div>
                <p className="text-xs font-semibold text-ps-label uppercase tracking-wide mb-2">Users (read-only)</p>
                <div className="rounded-lg border border-ps-border divide-y divide-ps-border">
                  {detail.users.map((u, i) => (
                    <div key={i} className="flex items-center justify-between px-3 py-2 text-sm">
                      <div><p className="text-ps-ink">{u.name || u.email}</p><p className="text-xs text-ps-hint">{u.email}</p></div>
                      <span className="text-xs text-ps-label">{u.role}</span>
                    </div>
                  ))}
                  {detail.users.length === 0 && <div className="px-3 py-3 text-xs text-ps-hint">No users</div>}
                </div>
              </div>
            </div>
        </Modal>
      )}

      {/* POST-B-324: the central list of due-date extensions, recorded from notifications that were read. */}
      <DueDateExtensionsPanel />

      {/* Permanent deletes asked for (POST-B-350): each waits 24 hours, can be cancelled, and is confirmed again to delete; a confirmed
          one runs in steps and says how far it has got, and one that stopped part-way is carried on (POST-A-700). */}
      {purgeReqs.length > 0 && (
        <section aria-label="Permanent deletes asked for" className="rounded-xl border border-state-problem-border bg-white p-4 space-y-2">
          <p className="text-sm font-semibold text-ps-ink">Permanent deletes asked for</p>
          <ul className="divide-y divide-ps-border">
            {purgeReqs.map((r) => (
              <li key={r.id} className="flex items-center justify-between gap-3 py-2 text-sm flex-wrap">
                <div>
                  <p className="text-ps-ink font-medium">{r.firm_name}</p>
                  <p className="text-xs text-ps-hint">
                    Asked by {r.requested_by ?? "a platform administrator"}.{" "}
                    {r.status === "waiting" && r.can_confirm_now ? "The 24-hour wait is over: it can be confirmed now." : r.state_words}
                  </p>
                </div>
                <div className="flex items-center gap-3 text-xs">
                  {r.status === "waiting" && <>
                    <Button variant="plain" size="none" onClick={() => cancelPurge(r)} disabled={actionInFlight}
                      className="text-ps-label hover:underline">Cancel the request</Button>
                    <Button variant="plain" size="none" onClick={() => openConfirm(r)} disabled={actionInFlight || !r.can_confirm_now}
                      className="text-state-problem hover:underline font-medium disabled:opacity-50">Confirm and delete</Button>
                  </>}
                  {/* POST-A-701: a confirmed delete waits thirty minutes and can be cancelled in them; once due with nothing begun it is begun here. */}
                  {r.status === "scheduled" && <>
                    <Button variant="plain" size="none" onClick={() => cancelPurge(r)} disabled={actionInFlight}
                      className="text-ps-label hover:underline">Cancel the delete</Button>
                    {r.can_begin_now && (
                      <Button variant="plain" size="none" onClick={() => openConfirm(r)} disabled={actionInFlight}
                        className="text-state-problem hover:underline font-medium disabled:opacity-50">Begin the delete</Button>
                    )}
                  </>}
                  {r.can_carry_on && (
                    <Button variant="plain" size="none" onClick={() => openConfirm(r)} disabled={actionInFlight}
                      className="text-state-problem hover:underline font-medium disabled:opacity-50">Carry on with the delete</Button>
                  )}
                  {r.under_way && <span className="text-ps-label">Under way</span>}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {confirmTarget && (
        // The shared dialog (POST-A-130), held while the deletion is out. The one step that deletes.
        <Modal title="Confirm the permanent delete" maxWidthClass="max-w-md" onClose={() => { if (!purgeBusy) setConfirmTarget(null); }}
          footer={<>
            <button onClick={() => setConfirmTarget(null)} disabled={purgeBusy} className="text-sm text-ps-label px-3 py-2 hover:underline disabled:opacity-50">Back</button>
            <Button variant="plain" size="none" onClick={confirmPurge}
              disabled={actionInFlight || purgeName.trim() !== confirmTarget.firm_name || purgeCode.replace(/\s/g, "").length !== 6}
              className="inline-flex items-center gap-2 rounded-lg bg-state-problem text-white text-sm font-medium px-4 py-2 hover:bg-state-problem/90 disabled:opacity-50">
              {purgeBusy ? <Loader2 className="animate-spin" size={14} /> : <Trash2 size={14} />} Delete permanently
            </Button>
          </>}>
            <div className="space-y-4">
              <p className="text-sm text-ps-label flex items-start gap-2">
                <AlertTriangle size={16} className="text-state-problem shrink-0 mt-0.5" aria-hidden="true" />
                <span>
                {confirmTarget.can_carry_on
                  ? <>Part of <span className="font-semibold">{confirmTarget.firm_name}</span>&apos;s data has already been removed. This <span className="font-semibold text-state-problem">irreversibly</span> finishes the delete from where it stopped.</>
                  : confirmTarget.can_begin_now
                    ? <>This delete was confirmed and its thirty minutes are up. It <span className="font-semibold text-state-problem">irreversibly</span> deletes <span className="font-semibold">{confirmTarget.firm_name}</span> and all of its data, in steps, and this page shows how far it has got.</>
                    : <>This <span className="font-semibold text-state-problem">irreversibly</span> deletes <span className="font-semibold">{confirmTarget.firm_name}</span> and all of its data. Its people are told it is erased in thirty minutes, and it can still be cancelled until then; then the delete runs in steps and this page shows how far it has got. This cannot be undone.</>}
                </span>
              </p>
              <div>
                <label className="text-xs font-medium text-ps-label">Type the firm name to confirm</label>
                <input aria-label="Type the firm name to confirm the delete" value={purgeName} onChange={(e) => setPurgeName(e.target.value)} placeholder={confirmTarget.firm_name}
                  className="mt-1 w-full rounded-lg border border-ps-border px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-state-problem-border" />
              </div>
              <div>
                <label className="text-xs font-medium text-ps-label flex items-center gap-1"><KeyRound size={12} /> Authenticator code</label>
                <input aria-label="Authenticator code for the delete" value={purgeCode} onChange={(e) => setPurgeCode(e.target.value)} inputMode="numeric" maxLength={6} placeholder="6-digit code"
                  className="mt-1 w-full rounded-lg border border-ps-border px-3 py-2 text-sm tracking-[0.3em] focus:outline-none focus:ring-2 focus:ring-state-problem-border" />
              </div>
              {purgeErr && <Callout tone="problem">{purgeErr}</Callout>}
            </div>
        </Modal>
      )}

      {/* Permanent delete — MFA step-up + typed confirmation */}
      {purgeTarget && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and
        // its Cancel are held while the deletion is out.
        <Modal title="Ask to delete this firm permanently" maxWidthClass="max-w-md" onClose={() => { if (!purgeBusy) setPurgeTarget(null); }}
          footer={<>
            <button onClick={() => setPurgeTarget(null)} disabled={purgeBusy} className="text-sm text-ps-label px-3 py-2 hover:underline disabled:opacity-50">Cancel</button>
            <Button variant="plain" size="none" onClick={requestPurge}
              disabled={actionInFlight || purgeName.trim() !== purgeTarget.name || purgeCode.replace(/\s/g, "").length !== 6}
              className="inline-flex items-center gap-2 rounded-lg bg-state-problem text-white text-sm font-medium px-4 py-2 hover:bg-state-problem/90 disabled:opacity-50">
              {purgeBusy ? <Loader2 className="animate-spin" size={14} /> : <Trash2 size={14} />} Ask to delete permanently
            </Button>
          </>}>
            <div className="space-y-4">
              <p className="text-sm text-ps-label flex items-start gap-2">
                <AlertTriangle size={16} className="text-state-problem shrink-0 mt-0.5" aria-hidden="true" />
                <span>
                A permanent delete <span className="font-semibold text-state-problem">irreversibly</span> removes <span className="font-semibold">{purgeTarget.name}</span> and all of its data — {purgeTarget.users} user(s), {purgeTarget.clients} client(s), and every related record.
                </span>
              </p>
              <p className="text-sm text-ps-label">
                Nothing is deleted now. The request waits 24 hours and can be cancelled until then; after that a platform administrator
                confirms it, with a fresh code and the name typed again, and only that deletes. Once a second administrator exists, the
                one who confirms must not be the one who asked.
              </p>
              <p className="text-xs text-ps-hint">Login accounts in authentication are not removed — only the firm and its data.</p>
              <div>
                <label className="text-xs font-medium text-ps-label">Type the firm name to confirm</label>
                <input aria-label="Type the firm name to confirm" value={purgeName} onChange={(e) => setPurgeName(e.target.value)} placeholder={purgeTarget.name}
                  className="mt-1 w-full rounded-lg border border-ps-border px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-state-problem-border" />
              </div>
              <div>
                <label className="text-xs font-medium text-ps-label flex items-center gap-1"><KeyRound size={12} /> Authenticator code</label>
                <input aria-label="Authenticator code" value={purgeCode} onChange={(e) => setPurgeCode(e.target.value)} inputMode="numeric" maxLength={6} placeholder="6-digit code"
                  className="mt-1 w-full rounded-lg border border-ps-border px-3 py-2 text-sm tracking-[0.3em] focus:outline-none focus:ring-2 focus:ring-state-problem-border" />
                <p className="text-2xs text-ps-hint mt-1">From the authenticator app you enrolled for this account.</p>
              </div>
              {purgeErr && <Callout tone="problem">{purgeErr}</Callout>}
            </div>
        </Modal>
      )}
    </div>
  );
}
