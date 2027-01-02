"use client";

/**
 * The GST registrations a client holds (GST-20).
 *
 * WHAT WAS MISSING
 *   `clients.gstin` held exactly one, and both return tables were
 *   UNIQUE (client_id, period) — so a client registered in more than one state
 *   could not hold both registrations' returns whatever the code did. CGST Act
 *   s.25(1) requires registration in EVERY State or Union territory from which
 *   a taxable supply is made and s.25(2)'s proviso allows one per place of
 *   business, so a manufacturer with a depot, a services firm with two offices
 *   or an e-commerce seller holding warehouse-state registrations is an
 *   ordinary client, not an edge case. The CA's only route was a second fake
 *   "client" per GSTIN, which splits ONE entity's accounting across two
 *   ledgers and breaks every client-scoped report.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Whether a GSTIN is well formed,
 * which state it belongs to, whether the client already holds it and which
 * registration types file GSTR-1 and GSTR-3B at all are
 * `domain/gst/registrations.py`'s answers, served by
 * /api/client-gst-registrations.
 */
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { EmptyState } from "@/components/ui/states";
import dynamic from "next/dynamic";
import { Fragment, useCallback, useEffect, useState } from "react";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { Plus, AlertTriangle, Info } from "lucide-react";
import { api, type ClientGstRegistration, type GstRegistrationKinds,
         type ClientGstTurnover } from "@/lib/api";
import { gstTdsApi } from "@/lib/api/gstTds";
import { isdApi } from "@/lib/api/isd";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { YearPicker } from "@/components/ui/year-picker";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { formatPaise } from "@/lib/money/format";
import { Cmp08Panel } from "@/components/gst/Cmp08Panel";
import { Gstr8Panel } from "@/components/gst/Gstr8Panel";
import { Gstr4AnnualPanel } from "@/components/gst/Gstr4AnnualPanel";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

// Few clients have a distributor or deduct tax, so each one's month is loaded when one is on the list (POST-B-102).
const Gstr6Panel = dynamic(() => import("@/components/gst/Gstr6Panel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the distributor's month"><SkeletonText lines={4} /></LoadingRegion>,
});
const Gstr5Panel = dynamic(() => import("@/components/gst/Gstr5Panel"), { ssr: false, loading: () => <LoadingRegion label="Opening the return"><SkeletonText lines={4} /></LoadingRegion> });
const Gstr7Panel = dynamic(() => import("@/components/gst/Gstr7Panel"), { ssr: false, loading: () => <LoadingRegion label="Opening the tax deducted"><SkeletonText lines={4} /></LoadingRegion> });
const TaxCustomersDeducted = dynamic(() => import("@/components/gst/TaxCustomersDeducted").then((m) => m.TaxCustomersDeducted), { ssr: false, loading: () => <LoadingRegion label="Opening the tax customers deducted"><SkeletonText lines={1} /></LoadingRegion> });
const IsdReceived = dynamic(() => import("@/components/gst/IsdReceived").then((m) => m.IsdReceived), { ssr: false, loading: () => <LoadingRegion label="Opening the credit received"><SkeletonText lines={1} /></LoadingRegion> });

type Msg = { type: "ok" | "err"; text: string } | null;

const BLANK = {
  gstin: "",
  registration_type: "",
  filing_frequency: "",
  trade_name: "",
  effective_from: "",
  composition_category: "",
};

/** Underscores out, first letter up — the same derivation the day book uses on
 *  a journal source, rather than a label map that would be a second copy of
 *  the server's list. */
function pretty(value: string): string {
  const spaced = value.replace(/_/g, " ").trim();
  return spaced ? spaced[0].toUpperCase() + spaced.slice(1) : value;
}

export default function RegistrationsTab({ clientId, openDoc }: { clientId: string; openDoc?: string | null }) {
  const [rows, setRows] = useState<ClientGstRegistration[]>([]);
  const [kinds, setKinds] = useState<GstRegistrationKinds | null>(null);
  const [loading, setLoading] = useState(true);
  /** Why the list could not be read — the server's sentence — or null. A
   *  failed read and a client with no GSTIN are opposite facts, so the empty
   *  state below is withheld while this is set. */
  const [loadFailed, setLoadFailed] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(BLANK);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  /** Which registration is having its s.29 end date recorded, and the date so
   *  far. A real date control rather than a text prompt: the column is a DATE
   *  and a typed "31/03/2027" reaches the server as a 400 the CA cannot act on. */
  const [closing, setClosing] = useState<{ id: string; on: string } | null>(null);
  // "Registered from" is optional and read as "not given" when blank, and the cancellation date is what closes the registration's returns:
  // text that is not a date used to read as blank, so the first saved a registration without it and the second left Record dead with
  // nothing said (frontend_ux-19).
  const regDates = useDateProblems();
  const closeDates = useDateProblems();
  // The drawer is a full-screen overlay, so the page's own message line is behind it: the refusal is shown inside the drawer, once a save
  // has been tried and for as long as the date is wrong.
  const regRefusal = useDateRefusal(regDates.first);
  const [msg, setMsg] = useState<Msg>(null);
  // GST-17 — the aggregate turnover Table 12's HSN digit requirement reads on.
  const [turnover, setTurnover] = useState<ClientGstTurnover | null>(null);
  const [tvForm, setTvForm] = useState({ fy: "", amount: "", note: "" });
  const [tvSaving, setTvSaving] = useState(false);

  // ONE flag, derived from every action on this tab. Two independent ones let
  // the Record button start while Add is still running, and the two requests
  // fight over the same screen — `scripts/concurrent-actions.test.ts` states
  // the rule and caught exactly that when the turnover panel was added.
  const busy = saving || tvSaving || busyId !== null;
  // Who can receive credit from a distributor: a registration that takes it in a GSTR-3B.
  const receivers = rows.filter((r) => r.files_gstr1_and_3b);
  // Whose sales a customer can deduct tax from: those, and a composition dealer's.
  const sellers = rows.filter((r) => r.files_gstr1_and_3b || r.files_cmp08);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.clientGstRegistrations.list(clientId);
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't read the registrations.");
      setRows(arrayOrEmpty(res.data));
      setLoadFailed(null);
    } catch (e) {
      // Not swallowed into an empty list: on this tab "none" reads as an
      // invitation to add the primary a second time.
      setRows([]);
      setLoadFailed(e instanceof Error && e.message ? e.message : "Couldn't read the registrations.");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  const loadTurnover = useCallback(async () => {
    try {
      const res = await api.clientGstRegistrations.turnover(clientId);
      if (res.success && res.data) {
        setTurnover(objectWithLists<ClientGstTurnover>(res.data, "years"));
        // Open on the year that GOVERNS, which is the one a CA is here to
        // record — not on "this year", whose figure is not known until it ends.
        setTvForm((f) => f.fy ? f : { ...f, fy: res.data!.governing_financial_year });
      }
    } catch { /* the panel says it could not read rather than showing nothing */ }
  }, [clientId]);

  // A ledger entry that moved a distributor's credit, or that deducted tax, names its own record: the registration and month it is in are opened (POST-B-102).
  const [opened, setOpened] = useState<{ gstin: string; period: string | null } | null>(null);
  useEffect(() => {
    if (!openDoc) return;
    let live = true;
    // The link says a document and not which kind it is, so both are asked and one of them knows it.
    Promise.allSettled([isdApi.run(clientId, openDoc), gstTdsApi.entry(clientId, openDoc)]).then((answers) => {
      const found = answers.flatMap((a) => (a.status === "fulfilled" && a.value.success && a.value.data?.gstin ? [a.value.data] : []))[0];
      if (!live) return;
      if (found) setOpened(found);
      else setMsg({ type: "err", text: "The month this entry belongs to could not be found. Choose it on the registration's panel below." });
    });
    return () => { live = false; };
  }, [clientId, openDoc]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadTurnover(); }, [loadTurnover]);

  async function saveTurnover() {
    const paise = paiseFromRupeeInput(tvForm.amount);
    if (paise === null) {
      setMsg({ type: "err", text: "Enter the aggregate turnover in rupees." });
      return;
    }
    setTvSaving(true);
    setMsg(null);
    try {
      const res = await api.clientGstRegistrations.recordTurnover({
        client_id: clientId,
        financial_year: tvForm.fy,
        aggregate_turnover_paise: paise,
        source_note: tvForm.note.trim() || null,
      });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the turnover.");
      setTvForm((f) => ({ ...f, amount: "", note: "" }));
      setMsg({ type: "ok", text: `Aggregate turnover recorded for FY ${tvForm.fy}.` });
      await loadTurnover();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't record the turnover." });
    } finally {
      setTvSaving(false);
    }
  }

  useEffect(() => {
    let alive = true;
    api.clientGstRegistrations.kinds()
      .then((r) => { if (alive && r.success && r.data) setKinds(objectWithLists<GstRegistrationKinds>(r.data, "registration_types", "composition_categories")); })
      .catch(() => { /* the pickers offer nothing to choose, and the save says so */ });
    return () => { alive = false; };
  }, []);

  // Monthly or quarterly is a question about GSTR-1 and GSTR-3B: a type that files neither has its own period and is not asked.
  const asksFrequency = kinds?.registration_types?.find((t) => t.value === form.registration_type)?.files_gstr1_and_3b !== false;

  async function handleSave() {
    if (regDates.first) {
      regRefusal.refuse();
      return;
    }
    if (!form.registration_type) { setMsg({ type: "err", text: "Choose the registration type: it decides which returns this GSTIN files." }); return; }
    if (asksFrequency && !form.filing_frequency) { setMsg({ type: "err", text: "Choose whether this GSTIN files monthly or quarterly." }); return; }
    setSaving(true);
    setMsg(null);
    try {
      const chosenType = kinds?.registration_types?.find(
        t => t.value === form.registration_type);
      const res = await api.clientGstRegistrations.create({
        client_id: clientId,
        gstin: form.gstin.trim().toUpperCase(),
        registration_type: form.registration_type,
        filing_frequency: asksFrequency ? form.filing_frequency : null,
        trade_name: form.trade_name.trim() || null,
        effective_from: form.effective_from || null,
        composition_category: chosenType?.files_cmp08
          ? (form.composition_category || null) : null,
      });
      if (!res.success) throw new Error(res.error ?? "Couldn't add the registration.");
      setShowForm(false);
      setForm(BLANK);
      setMsg({ type: "ok", text: "Registration added. Its returns are prepared separately." });
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't add the registration." });
    } finally {
      setSaving(false);
    }
  }

  async function handleClose(r: ClientGstRegistration, on: string) {
    if (closeDates.first) {
      closeDates.refuseWith(setMsg, (text) => ({ type: "err" as const, text }));
      return;
    }
    if (!on) {
      setMsg({ type: "err", text: "Enter the date the registration was cancelled or surrendered." });
      return;
    }
    setBusyId(r.id ?? null);
    setMsg(null);
    try {
      const res = await api.clientGstRegistrations.close(r.id as string, clientId, on);
      if (!res.success) throw new Error(res.error ?? "Couldn't record the cancellation.");
      setClosing(null);
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't record the cancellation." });
    } finally {
      setBusyId(null);
    }
  }

  async function handleWithdraw(r: ClientGstRegistration) {
    const ok = await confirmDialog({
      title: `Remove ${r.gstin}?`,
      message: "Only for a registration recorded in error. If it was real and has "
             + "ended, record the cancellation date instead — the returns for the "
             + "periods it was live are still owed.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    setBusyId(r.id ?? null);
    setMsg(null);
    try {
      const res = await api.clientGstRegistrations.remove(r.id as string, clientId);
      if (!res.success) throw new Error(res.error ?? "Couldn't remove the registration.");
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't remove the registration." });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">GST registrations</h2>
          <p className="text-2xs text-ps-label mt-1 max-w-2xl">
            One client, one legal person — and as many GSTINs as it is registered
            under. CGST Act s.25(1) makes registration state-wise and s.25(2)
            allows one per place of business, so each registration prepares and
            files its own GSTR-1 and GSTR-3B. The primary is the GSTIN on the
            client record, where its type and the days it began and ended are
            changed too; add the rest here.
          </p>
        </div>
        <button onClick={() => { setForm(BLANK); regRefusal.clear(); setShowForm(true); }} disabled={busy}
          className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1.5">
          <Plus size={13} /> Add a registration
        </button>
      </div>

      {msg && (
        <div className={`rounded-lg px-3 py-2 text-xs ${msg.type === "ok"
          ? "bg-state-ready-surface border border-state-ready-border text-state-ready"
          : "bg-state-problem-surface border border-state-problem-border text-state-problem"}`}>
          {msg.text}
        </div>
      )}

      {/* AGGREGATE TURNOVER (GST-17).
          Beside the registrations because it is the same kind of fact: a
          thing about the client's own registration status that no book of
          theirs can answer. CGST s.2(6) is computed on the PAN, all-India,
          and includes exempt supplies and exports, so a second registration's
          supplies count toward it — which is exactly why it is typed here and
          not summed from this client's ledger. */}
      <div className="rounded-lg border border-ps-border bg-white p-4 space-y-3">
        <div>
          <h3 className="text-xs font-semibold text-ps-ink">Aggregate turnover</h3>
          <p className="text-2xs text-ps-label mt-1 max-w-2xl">
            CGST Act s.2(6) aggregate turnover, per financial year. GSTR-1 Table
            12&apos;s minimum HSN digits come off the <strong>preceding</strong>{" "}
            year&apos;s figure (Notification 78/2020-Central Tax): six digits above
            ₹5 crore, four on B2B at or below it. It is computed on the PAN,
            all-India, and includes exempt supplies, exports and inter-State
            supplies between distinct persons — so it cannot be read off this
            client&apos;s books.
          </p>
        </div>

        {turnover && (
          <div className={`rounded-lg px-3 py-2 text-2xs flex items-start gap-1.5 ${
            turnover.governing_turnover_paise === null
              ? "bg-state-attention-surface border border-state-attention-border text-state-attention"
              : "bg-ps-bg border border-ps-border text-ps-label"}`}>
            <Info size={12} className="shrink-0 mt-0.5" />
            <span>
              A return prepared today is governed by{" "}
              <strong>FY {turnover.governing_financial_year}</strong>.{" "}
              {/* The server's own sentence. Re-wording it here would give one
                  gap two descriptions. */}
              {turnover.note ?? "Recorded."}
            </span>
          </div>
        )}

        {turnover && (turnover.years ?? []).length > 0 && (
          <div className="ps-table-scroll">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                  <th className="py-1.5 font-semibold">Financial year</th>
                  <th className="py-1.5 font-semibold text-right">Aggregate turnover</th>
                  <th className="py-1.5 font-semibold">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {turnover.years.map((y) => (
                  <tr key={y.id}>
                    <td className="py-1.5 font-mono text-ps-body">{y.financial_year}</td>
                    <td className="py-1.5 text-right font-mono tabular-nums text-ps-body">
                      {formatPaise(y.aggregate_turnover_paise)}
                    </td>
                    <td className="py-1.5 text-ps-label">{y.source_note || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex items-end gap-2 flex-wrap">
          <label className="text-xs">
            <span className="block text-ps-body font-medium mb-1">Financial year</span>
            <YearPicker value={tvForm.fy} onChange={v => setTvForm(f => ({ ...f, fy: v }))}
            count={8} size="sm" className="w-auto" />
          </label>
          <label className="text-xs">
            <span className="block text-ps-body font-medium mb-1">Aggregate turnover (₹)</span>
            <Input value={tvForm.amount} inputMode="decimal"
              onChange={(e) => setTvForm(f => ({ ...f, amount: e.target.value }))}
              aria-label="Aggregate turnover in rupees"
              placeholder="e.g. 6,50,00,000"
              size="sm" className="w-44" />
          </label>
          <label className="text-xs flex-1 min-w-[12rem]">
            <span className="block text-ps-body font-medium mb-1">Where it came from</span>
            <Input value={tvForm.note}
              onChange={(e) => setTvForm(f => ({ ...f, note: e.target.value }))}
              aria-label="Source of the turnover figure"
              placeholder="GSTR-9 Table 5N, audited accounts, …"
              size="sm" />
          </label>
          <Button variant="plain" size="none" spinner={false} onClick={saveTurnover} disabled={busy || !tvForm.fy || !tvForm.amount.trim()}
            className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
            {tvSaving ? "Saving…" : "Record"}
          </Button>
        </div>
      </div>

      {loadFailed && (
        <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 text-xs text-state-problem flex gap-2">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span className="flex-1">
            The registrations could not be read: {loadFailed} Nothing is listed
            below because nothing could be read — not because the client holds
            no GSTIN. Reload before adding one.
          </span>
          <button onClick={() => load()} disabled={loading}
            className="shrink-0 px-2 py-0.5 border border-state-problem-border rounded hover:bg-state-problem-hover disabled:opacity-50">
            Reload
          </button>
        </div>
      )}

      {/* THE EMPTY STATE IS A CLAIM ABOUT THE CLIENT, so it is made only when
          the read succeeded. It used to render on a failed read too, telling
          the CA to go and record a GSTIN the client already had. */}
      {loading ? (
        <LoadingRegion label="Loading the registrations"><SkeletonText lines={4} /></LoadingRegion>
      ) : loadFailed ? null : rows.length === 0 ? (
        <EmptyState
          className="py-6"
          title="No GSTIN is recorded for this client"
          description="A GST return cannot be prepared without one. Record it by editing the client from the Clients list."
        />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label text-left bg-ps-bg">
                <th className="py-2 font-semibold">GSTIN</th>
                <th className="py-2 font-semibold">State</th>
                <th className="py-2 font-semibold">Type</th>
                <th className="py-2 font-semibold">Frequency</th>
                <th className="py-2 font-semibold">Status</th>
                <th className="py-2 font-semibold" />
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {rows.map((r) => (
                <Fragment key={r.gstin}>
                <tr className="align-top">
                  <td className="py-2">
                    <span className="font-mono text-ps-ink">{r.gstin}</span>
                    {r.trade_name && (
                      <span className="block text-3xs text-ps-label">{r.trade_name}</span>
                    )}
                    {/* The primary is the client record's own GSTIN, so it is
                        shown and never editable here. */}
                    {r.is_primary && (
                      <span className="inline-block mt-0.5 px-1.5 py-0.5 rounded bg-brand-surface text-brand text-3xs">
                        Primary
                      </span>
                    )}
                  </td>
                  <td className="py-2 font-mono text-ps-label">{r.state_code}</td>
                  <td className="py-2">
                    {r.registration_type ? pretty(r.registration_type) : "Not recorded"}
                    {r.not_recorded && <span className="block text-3xs text-state-attention max-w-xs mt-0.5">{r.not_recorded}</span>}
                    {/* A registration that files a DIFFERENT form says which
                        one — offering it a GSTR-3B screen offers a return it
                        must not file. */}
                    {r.other_return_form && (
                      <span className="block text-3xs text-state-attention max-w-xs flex gap-1 mt-0.5">
                        <Info size={10} className="shrink-0 mt-0.5" />{r.other_return_form}
                      </span>
                    )}
                  </td>
                  <td className="py-2">{!r.files_gstr1_and_3b ? "—" : r.filing_frequency ? pretty(r.filing_frequency) : "Not recorded"}</td>
                  <td className="py-2">
                    {r.effective_to
                      ? <span className="text-ps-label">
                          Cancelled {String(r.effective_to).slice(0, 10)}
                          {/* s.29: a cancelled registration still owes the returns
                              for every period it was live, so it stays listed. */}
                          <span className="block text-3xs text-ps-hint">
                            Returns for the periods it was live are still owed
                          </span>
                        </span>
                      : <span className="text-state-ready">Active</span>}
                  </td>
                  <td className="py-2 text-right whitespace-nowrap">
                    {!r.is_primary && (
                      <>
                        {!r.effective_to && closing?.id !== r.id && (
                          <button onClick={() => setClosing({ id: r.id as string, on: "" })}
                            disabled={busy}
                            className="px-2 py-1 text-2xs border border-ps-border rounded hover:bg-ps-bg disabled:opacity-40">
                            Cancelled…
                          </button>
                        )}
                        {closing?.id === r.id && (
                          <span className="inline-flex items-center gap-1">
                            <DateInput value={closing.on} autoFocus
                              aria-label={`Date ${r.gstin} was cancelled or surrendered`}
                              onChange={(v) => setClosing({ id: r.id as string, on: v })}
                              onStateChange={closeDates.watch("closing", "Date cancelled or surrendered")}
                              size="sm" className="px-1.5 py-1 text-2xs w-auto" />
                            <Button variant="plain" size="none" spinner={false} onClick={() => handleClose(r, closing.on)}
                              disabled={busy}
                              className="px-2 py-1 text-2xs bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-40">
                              Record
                            </Button>
                            <button onClick={() => setClosing(null)} disabled={busy}
                              className="px-1.5 py-1 text-2xs text-ps-hint hover:text-ps-body">
                              Cancel
                            </button>
                          </span>
                        )}
                        <Button variant="plain" size="none" spinner={false} onClick={() => handleWithdraw(r)} disabled={busy}
                          className="ml-1 px-2 py-1 text-2xs text-ps-hint hover:text-state-problem disabled:opacity-40">
                          Remove
                        </Button>
                      </>
                    )}
                  </td>
                </tr>
                {/* A composition registration never files GSTR-1/3B — CMP-08
                    is the return it DOES owe, so it is offered right here
                    rather than on a return screen it must not open. Not for
                    a cancelled one: s.29 closes it, but the returns it still
                    owes are for periods already past, not a fresh quarter. */}
                {r.files_cmp08 && !r.effective_to && (
                  <tr>
                    <td colSpan={6} className="pb-2">
                      <Cmp08Panel clientId={clientId} gstin={r.gstin} />
                    </td>
                  </tr>
                )}
                {/* A s.52 e-commerce operator files GSTR-8, never GSTR-1/3B —
                    same reasoning as CMP-08 above. */}
                {r.files_gstr8 && !r.effective_to && (
                  <tr>
                    <td colSpan={6} className="pb-2">
                      <Gstr8Panel clientId={clientId} gstin={r.gstin} />
                    </td>
                  </tr>
                )}
                {/* The same COMPOSITION registration that files CMP-08 also
                    files GSTR-4 Annual — a separate boolean and a separate
                    panel, never inferred from files_cmp08 coinciding today. */}
                {r.files_gstr4_annual && !r.effective_to && (
                  <tr>
                    <td colSpan={6} className="pb-2">
                      <Gstr4AnnualPanel clientId={clientId} gstin={r.gstin} />
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {/* A distributor files GSTR-6, never GSTR-1/3B: it shares out the credit of services billed to it (POST-B-102). Its month is a page's work, so it stands under the
          table and not in a row of it, where a phone would have to be pushed sideways to read a sentence. */}
      {!loading && !loadFailed && rows.filter((r) => r.files_gstr6 && !r.effective_to)
        .map((r) => <Gstr6Panel key={r.gstin} clientId={clientId} gstin={r.gstin} openPeriod={opened?.gstin === r.gstin ? opened.period : null} />)}
      {!loading && !loadFailed && rows.filter((r) => r.files_gstr7 && !r.effective_to)
        .map((r) => <Gstr7Panel key={r.gstin} clientId={clientId} gstin={r.gstin} isPrimary={!!r.is_primary} openPeriod={opened?.gstin === r.gstin ? opened.period : null} />)}
      {/* The one kind whose panel stays after the registration has ended: its last return is due within seven days AFTER that day (CGST section 39(5), POST-A-966). */}
      {!loading && !loadFailed && rows.filter((r) => r.files_gstr5)
        .map((r) => <Gstr5Panel key={r.gstin} clientId={clientId} gstin={r.gstin} from={r.effective_from} to={r.effective_to} />)}
      {receivers.length > 0 && <IsdReceived clientId={clientId} registrations={receivers} />}
      {sellers.length > 0 && <TaxCustomersDeducted clientId={clientId} registrations={sellers} open={opened !== null && opened.period === null} />}

      {showForm && (
        // The shared side sheet (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×)
        // is held while the registration is being added.
        <Drawer open title={<span className="font-sans">Add a GST registration</span>} ariaLabel="Add a GST registration" widthClass="sm:max-w-md"
          onClose={() => { if (!busy) setShowForm(false); }}>
          <div className="flex min-h-[calc(100%-3rem)] flex-col">
            <div className="flex-1 px-5 py-4 space-y-4">
              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">GSTIN *</span>
                <Input value={form.gstin} maxLength={15}
                  onChange={(e) => setForm(f => ({ ...f, gstin: e.target.value.toUpperCase() }))}
                  placeholder="29AABCU9603R1ZJ"
                  size="sm" className="font-mono" />
                <span className="block text-3xs text-ps-hint mt-1 leading-tight">
                  The state is the GSTIN&apos;s own first two characters and is not asked
                  for separately — a registration is state-wise.
                </span>
              </label>

              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">Registration type</span>
                <Select value={form.registration_type}
                  onChange={(e) => setForm(f => ({ ...f, registration_type: e.target.value }))}
                  size="sm">
                  <option value="">Choose</option>
                  {(kinds?.registration_types ?? [])
                    .map((t) => (
                      <option key={t.value} value={t.value}>{pretty(t.value)}</option>
                    ))}
                </Select>
                {(() => {
                  const chosen = kinds?.registration_types?.find(t => t.value === form.registration_type);
                  if (!chosen?.other_return_form) return null;
                  // Every type that owes another form has its return prepared here once the registration is added (POST-A-966 was the last).
                  return (
                    <span className="block text-3xs text-state-attention mt-1 leading-tight">
                      {chosen.other_return_form}. No GSTR-1 or GSTR-3B will be prepared for it: its own return is, once this registration is added.
                    </span>
                  );
                })()}
              </label>

              {kinds?.registration_types?.find(t => t.value === form.registration_type)?.files_cmp08 && (
                <label className="text-xs block">
                  <span className="block text-ps-body font-medium mb-1">
                    Which s.10 rate applies
                  </span>
                  <Select value={form.composition_category}
                    onChange={(e) => setForm(f => ({ ...f, composition_category: e.target.value }))}
                    size="sm">
                    <option value="">Not recorded yet</option>
                    {/* The server says which categories are offered: the old single manufacturer-or-trader value is
                        still read on a stored row and never chosen afresh (POST-A-742). */}
                    {(kinds?.composition_categories ?? [])
                      .filter((c) => c.offered !== false)
                      .map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label ?? pretty(c.value)} ({(c.rate_bps / 100).toFixed(0)}%)
                        </option>
                      ))}
                  </Select>
                  <span className="block text-3xs text-ps-hint mt-1 leading-tight">
                    Rule 7 of the CGST Rules charges a manufacturer on its whole
                    turnover, any other supplier (such as a trader) on its taxable
                    supplies only, and a restaurant and a supplier under
                    section 10(2A) at their own rates. Leaving this unrecorded still lets its
                    return be prepared — it names the gap instead of a figure.
                    {kinds?.composition_rates_note && <> {kinds.composition_rates_note}</>}
                  </span>
                </label>
              )}

              {asksFrequency && <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">Filing frequency</span>
                <Select value={form.filing_frequency}
                  onChange={(e) => setForm(f => ({ ...f, filing_frequency: e.target.value }))}
                  size="sm">
                  <option value="">Choose</option>
                  {(kinds?.filing_frequencies ?? []).map((v) => (
                    <option key={v} value={v}>{pretty(v)}</option>
                  ))}
                </Select>
              </label>}

              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">Trade name</span>
                <Input value={form.trade_name}
                  onChange={(e) => setForm(f => ({ ...f, trade_name: e.target.value }))}
                  placeholder="Bengaluru depot"
                  size="sm" />
                <span className="block text-3xs text-ps-hint mt-1 leading-tight">
                  Two registrations in one state are told apart only by this.
                </span>
              </label>

              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">Registered from</span>
                <DateInput id="gst-reg-registered-from" value={form.effective_from}
                  onChange={(v) => setForm(f => ({ ...f, effective_from: v }))}
                  onStateChange={regDates.watch("from", "Registered from")}
                  className="px-2.5 py-1.5" />
              </label>
              {regRefusal.shown && (
                <p role="alert" className="text-xs text-state-problem">{regRefusal.shown}</p>
              )}
            </div>

            <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex justify-end gap-2">
              <button disabled={busy} onClick={() => setShowForm(false)}
                className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">
                Cancel
              </button>
              <Button variant="plain" size="none" spinner={false} onClick={handleSave} disabled={busy || !form.gstin.trim()}
                className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
                {saving ? "Adding…" : "Add"}
              </Button>
            </div>
          </div>
        </Drawer>
      )}
    </div>
  );
}
