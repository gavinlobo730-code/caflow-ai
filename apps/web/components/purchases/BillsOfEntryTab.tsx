"use client";

/**
 * Bills of Entry — the customs assessment on an import of goods (PUR-18).
 *
 * WHAT WAS MISSING
 *   IGST on imported goods is paid to CUSTOMS against a Bill of Entry, not to
 *   the supplier: IGST Act s.5(1)'s proviso puts the levy under Customs Tariff
 *   Act s.3(7), collected under the Customs Act. It is often the largest single
 *   ITC item of an importer's month, and there was no document that could carry
 *   it. Putting it on the vendor's purchase bill overstates Trade Payables by
 *   the whole of it; leaving it off loses the credit — and GSTR-3B Table
 *   4(A)(1) filed NIL against a GSTR-2B whose own `impg` section shows the
 *   Bill of Entry.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Which figure is input tax and which
 * is cost — CGST Act s.2(62)(a) against AS-2 paragraph 6 — is
 * `domain/gst/bill_of_entry.py`'s answer. Every derived total, every refusal
 * and every caveat below comes off the wire, and the two citations are served
 * by /api/bills-of-entry/authorities rather than written here.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { Plus, AlertTriangle, Info, Pencil, Ship, Trash2 } from "lucide-react";
import { api, type BillOfEntry, type BillOfEntryAuthorities } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { formatPaise } from "@/lib/services/formatting";
import type { AccountLike } from "@/components/lookups/AccountLookup";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { BillOfEntryForm } from "@/components/purchases/BillOfEntryForm";
import { BillOfEntryRecord } from "@/components/purchases/BillOfEntryRecord";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

type Msg = { type: "ok" | "err"; text: string } | null;

export function BillsOfEntryTab({ clientId, openDoc }:
    { clientId: string;
      /** ACC-22 — the bill of entry a ledger drill-through arrived at. */
      openDoc?: string | null }) {
  const [rows, setRows] = useState<BillOfEntry[]>([]);
  const [accounts, setAccounts] = useState<AccountLike[]>([]);
  // A chart of accounts that could not be read is not a client with no accounts (POST-A-527): the form says so.
  const [accountsUnread, setAccountsUnread] = useState(false);
  const [authorities, setAuthorities] = useState<BillOfEntryAuthorities | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  // The document being typed ("new", or a draft being corrected), and the posted one whose duty and refunds are open.
  const [form, setForm] = useState<BillOfEntry | "new" | null>(null);
  const [recordId, setRecordId] = useState<string | null>(null);
  const [postingId, setPostingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [msg, setMsg] = useState<Msg>(null);

  // One action at a time — every button that starts a write waits for
  // whichever is already running.
  const busy = postingId !== null || deletingId !== null;
  const record = rows.find((r) => r.id === recordId) ?? null;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.billsOfEntry.list({ client_id: clientId });
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't read the register.");
      setRows(arrayOrEmpty(res.data));
      setLoadFailed(false);
    } catch {
      // Swallowed, a failed fetch renders as "no bills of entry yet", which on
      // this tab is an invitation to re-enter documents that exist.
      setRows([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    let alive = true;
    api.billsOfEntry.authorities()
      .then((r) => { if (alive && r.success && r.data) setAuthorities(objectWithLists<BillOfEntryAuthorities>(r.data, "not_modelled")); })
      .catch(() => { /* the citations simply do not render */ });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      const supabase = getSupabaseClient();
      const { data, error } = await selectAll(() => supabase
        .from("chart_of_accounts")
        .select("id, account_code, account_name, account_type, account_subtype, is_active, client_id")
        .or(`client_id.eq.${clientId},client_id.is.null`)
        .eq("is_active", true)
        .order("account_code")
        .order("id"));
      // The pager hands a failure back as `error` and does not throw.
      if (alive) { setAccountsUnread(!!error); setAccounts(error ? [] : (data as AccountLike[]) ?? []); }
    })();
    return () => { alive = false; };
  }, [clientId]);

  const totals = useMemo(() => rows.reduce((acc, r) => ({
    credit: acc.credit + r.creditable_igst_paise + r.creditable_cess_paise,
    cost: acc.cost + r.non_creditable_duty_paise,
    paid: acc.paid + r.total_paise,
  }), { credit: 0, cost: 0, paid: 0 }), [rows]);

  /** A drawer saved something: what it says is the page's line, and the list is read again. The record stays open on its new state. */
  async function changed(said: string) {
    setForm(null);
    setMsg({ type: "ok", text: said });
    await load();
  }

  async function handlePost(r: BillOfEntry) {
    const ok = await confirmDialog({
      title: `Post Bill of Entry ${r.be_number}?`,
      message: "This writes the journal: the creditable tax to input credit, the "
             + "duty to the expense account, and the whole assessment out of the "
             + "account it was paid from. A posted entry cannot be rewritten.",
      confirmLabel: "Post",
    });
    if (!ok) return;
    setPostingId(r.id);
    setMsg(null);
    try {
      const res = await api.billsOfEntry.post(r.id, clientId);
      if (!res.success) throw new Error(res.error ?? "Couldn't post the Bill of Entry.");
      setMsg({ type: "ok", text: `Bill of Entry ${r.be_number} posted.` });
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't post the Bill of Entry." });
    } finally {
      setPostingId(null);
    }
  }

  async function handleDelete(r: BillOfEntry) {
    const ok = await confirmDialog({
      title: `Withdraw Bill of Entry ${r.be_number}?`,
      message: "It is removed from the register and from the return. Nothing is posted or unposted.",
      confirmLabel: "Withdraw",
      danger: true,
    });
    if (!ok) return;
    setDeletingId(r.id);
    setMsg(null);
    try {
      const res = await api.billsOfEntry.remove(r.id, clientId);
      if (!res.success) throw new Error(res.error ?? "Couldn't withdraw the Bill of Entry.");
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't withdraw the Bill of Entry." });
    } finally {
      setDeletingId(null);
    }
  }

  const list = useList(rows, {
    number: (r) => r.be_number,
    dated: (r) => r.be_date,
    port: (r) => r.port_code,
    credit: (r) => r.creditable_igst_paise + r.creditable_cess_paise,
    duty: (r) => r.non_creditable_duty_paise,
    paid: (r) => r.total_paise,
    status: (r) => (r.status === "posted" ? "Posted" : "Draft"),
  });
  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
            <Ship size={15} className="text-brand" /> Bills of Entry
          </h2>
          <p className="text-2xs text-ps-label mt-1 max-w-2xl">
            The customs assessment on an import of goods. The tax here is paid to
            customs, not to the supplier, so no accounts payable is touched.
            {authorities && (
              <>
                {" "}Integrated tax and cess are input tax ({authorities.credit_authority})
                and reach GSTR-3B Table {authorities.table_4a_row}; basic customs duty and
                the surcharge are recoverable from nobody and are cost ({authorities.cost_authority}).
              </>
            )}
          </p>
        </div>
        <button onClick={() => { setMsg(null); setForm("new"); }}
          disabled={busy}
          className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1.5">
          <Plus size={13} /> Record a Bill of Entry
        </button>
      </div>

      {msg && !form && (
        <div className={`rounded-lg px-3 py-2 text-xs ${msg.type === "ok"
          ? "bg-state-ready-surface border border-state-ready-border text-state-ready"
          : "bg-state-problem-surface border border-state-problem-border text-state-problem"}`}>
          {msg.text}
        </div>
      )}

      {loadFailed && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 text-xs text-state-attention flex gap-2">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span>The register could not be read, so this list is not the whole of it. Reload before recording anything.</span>
        </div>
      )}

      {rows.length > 0 && (
        <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
          {[
            ["Input tax credit", totals.credit, "Table 4(A)(1), which also shows any blocked tax"],
            ["Duty in cost", totals.cost, "not input tax"],
            ["Paid to customs", totals.paid, "total assessed"],
          ].map(([label, value, note]) => (
            <div key={String(label)} className="border border-ps-border rounded-lg px-3 py-2">
              <p className="text-3xs text-ps-hint">{label}</p>
              <p className="text-sm font-semibold text-ps-ink tabular-nums">
                {formatPaise(Number(value))}
              </p>
              <p className="text-3xs text-ps-hint">{note}</p>
            </div>
          ))}
        </div>
      )}

      {loading ? (
        <LoadingRegion label="Loading the bills of entry"><SkeletonText lines={4} /></LoadingRegion>
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<Ship size={28} />}
          className="py-10"
          title="No Bills of Entry recorded"
          description="Record one for every import of goods so the IGST paid to customs reaches the return."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Record a Bill of Entry"
                disabled={busy} onClick={() => { setMsg(null); setForm("new"); }} />
            </EmptyStateActions>
          }
        />
      ) : (
        <div className="overflow-x-auto">
          <ListSearch list={list} label="Search the bills of entry" of={clientId} className="px-0 pt-0" />
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label text-left bg-ps-bg">
                <SortTh list={list} by="number" className="py-2 font-semibold">Number</SortTh>
                <SortTh list={list} by="dated" className="py-2 font-semibold">Date</SortTh>
                <SortTh list={list} by="port" className="py-2 font-semibold">Port</SortTh>
                <SortTh list={list} by="credit" className="py-2 font-semibold text-right">Credit</SortTh>
                <SortTh list={list} by="duty" className="py-2 font-semibold text-right">Duty (cost)</SortTh>
                <SortTh list={list} by="paid" className="py-2 font-semibold text-right">Paid</SortTh>
                <SortTh list={list} by="status" className="py-2 font-semibold">Status</SortTh>
                <th className="py-2 font-semibold" />
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((r) => (
                // ACC-22 — a ledger drill-through rings the document it arrived
                // at. A hand-rolled table rather than DataTable here, so the
                // ring is spelled out; the rule is the same one
                // `highlightRowId` states there.
                <tr key={r.id} className={"align-top" +
                     (openDoc && r.id === openDoc ? " bg-state-attention-surface ring-2 ring-inset ring-state-attention-border" : "")}>
                  <td className="py-2 font-mono text-ps-ink">
                    {r.be_number}
                    <span className="ml-1.5 text-3xs text-ps-hint uppercase">{r.gstr2b_section}</span>
                  </td>
                  <td className="py-2">{formatDate(r.be_date)}</td>
                  <td className="py-2 font-mono text-ps-label">{r.port_code || "—"}</td>
                  <td className="py-2 text-right tabular-nums">
                    {formatPaise(r.creditable_igst_paise + r.creditable_cess_paise)}
                  </td>
                  <td className="py-2 text-right tabular-nums">{formatPaise(r.non_creditable_duty_paise)}</td>
                  <td className="py-2 text-right tabular-nums">{formatPaise(r.total_paise)}</td>
                  <td className="py-2">
                    <span className={`px-1.5 py-0.5 rounded text-3xs ${r.status === "posted"
                      ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>
                      {r.status === "posted" ? "Posted" : "Draft"}
                    </span>
                    {r.status === "posted" && r.deferral && !r.deferral.is_paid && (
                      <p className={`mt-1 text-3xs max-w-xs ${r.deferral.days_late > 0 ? "text-state-problem" : "text-ps-label"}`}>{r.deferral.sentence}</p>
                    )}
                    {/* A refusal stops a posting; a caveat is true and stops
                        nothing. Rendered apart so a note does not read as a
                        block. */}
                    {r.refusals.length > 0 && (
                      <div className="mt-1 text-3xs text-state-problem space-y-0.5 max-w-xs">
                        {r.refusals.map((x, i) => <p key={i}>{x}</p>)}
                      </div>
                    )}
                    {r.caveats.length > 0 && (
                      <div className="mt-1 text-3xs text-ps-label space-y-0.5 max-w-xs">
                        {r.caveats.map((x, i) => (
                          <p key={i} className="flex gap-1"><Info size={10} className="shrink-0 mt-0.5" />{x}</p>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="py-2 text-right whitespace-nowrap">
                    {r.status === "posted" && (
                      <button type="button" onClick={() => { setMsg(null); setRecordId(r.id); }} disabled={busy}
                        className="px-2 py-1 text-2xs border border-ps-border rounded hover:bg-ps-bg disabled:opacity-40">
                        Items, duty and refund
                      </button>
                    )}
                    {r.status !== "posted" && (
                      <>
                        <button type="button" onClick={() => { setMsg(null); setForm(r); }} disabled={busy} aria-label={`Edit ${r.be_number}`}
                          className="mr-1 px-1.5 py-1 text-ps-hint hover:text-ps-ink disabled:opacity-40"><Pencil size={12} /></button>
                        <Button variant="plain" size="none" onClick={() => handlePost(r)}
                          disabled={busy || !r.can_post}
                          title={r.can_post ? "" : r.refusals.join(" ")}
                          className="px-2 py-1 text-2xs border border-ps-border rounded hover:bg-ps-bg disabled:opacity-40">
                          {postingId === r.id ? "Posting…" : "Post"}
                        </Button>
                        <Button variant="plain" size="none" spinner={false} onClick={() => handleDelete(r)} disabled={busy}
                          aria-label={`Withdraw ${r.be_number}`}
                          className="ml-1 px-1.5 py-1 text-ps-hint hover:text-state-problem disabled:opacity-40">
                          <Trash2 size={12} />
                        </Button>
                      </>
                    )}
                  </td>
                </tr>
              ))}

              <NoMatchRow list={list} span={8} />
            </tbody>
          </table>
        </div>
      )}

      {authorities && (authorities.not_modelled ?? []).length > 0 && (
        <div className="bg-ps-bg border border-ps-border rounded-lg px-3 py-2 text-2xs text-ps-label space-y-1">
          <p className="font-semibold">What this document does not say</p>
          {authorities.not_modelled.map((x, i) => <p key={i}>{x}</p>)}
        </div>
      )}

      {form && (
        <BillOfEntryForm clientId={clientId} accounts={accounts} accountsUnread={accountsUnread} authorities={authorities} editing={form === "new" ? null : form}
          onClose={() => setForm(null)} onSaved={changed} />
      )}
      {record && (
        <BillOfEntryRecord key={`${record.id}-${record.duty_paid_on ?? ""}-${JSON.stringify((record.refund?.claims ?? []).map((c) => [c.id, c.decided_on]))}`} clientId={clientId}
          row={record} accounts={accounts} authorities={authorities} onChanged={changed} onClose={() => setRecordId(null)} />
      )}
    </div>
  );
}
