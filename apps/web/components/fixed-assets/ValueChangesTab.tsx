"use client";

/** Fixed assets revalued and impaired (POST-B-222): what has been recorded, what each entry did, and the way to record one or take it back. */
import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Plus, Scale } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { TableSkeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { PapersButton } from "@/components/documents/RecordPapers";
import { ValueChangeDrawer } from "@/components/fixed-assets/ValueChangeDrawer";
import { MovesTable } from "@/components/fixed-assets/ValueChangePreview";
import { request, type ApiResp } from "@/lib/api";
import { assetValuesApi, type ValueChange, type ValueChangeInFull } from "@/lib/api/assetValues";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { useList } from "@/lib/table/useList";
import type { HeldAsset } from "@/lib/fixedAssets/valueChange";

const NOT_READ = "The value changes could not be read.";
const ONE_NOT_READ = "This entry could not be read.";

export function ValueChangesTab({ clientId, openDoc }: { clientId: string; openDoc?: string | null }) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [entries, setEntries] = useState<ValueChange[] | null>(null);
  const [held, setHeld] = useState<HeldAsset[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<string | null>(openDoc ?? null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setProblem(null);
    try {
      const [listed, assets] = await Promise.all([assetValuesApi.list(clientId), request<ApiResp<HeldAsset[]>>(`/api/fixed-assets?client_id=${encodeURIComponent(clientId)}&include_disposed=true`)]);
      const got = listed.success ? objectWithLists<{ entries: ValueChange[] }>(listed.data, "entries") : null;
      if (!got) throw new Error(listed.error ?? NOT_READ);
      setEntries(got.entries);
      setHeld(arrayOrEmpty<HeldAsset>(assets.data));
    } catch (e) {
      setProblem(failureSentence(e, NOT_READ, "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (openDoc) setOpen(openDoc); }, [openDoc]);

  async function takeBack(entry: ValueChange) {
    const sure = await confirmDialog({ title: `Take back ${entry.valuation_no}?`, confirmLabel: "Take it back",
      message: "Each asset goes back to what it stood at before, and the entry in the books is reversed on the same day. This can be done while nothing has been charged or recorded on the assets since." });
    if (!sure) return;
    setProblem(null);
    setSaid(null);
    try {
      const res = await assetValuesApi.takeBack(entry.id);
      if (!res.success) { setProblem(res.error ?? "This was not taken back."); return; }
      setSaid(`${entry.valuation_no} is taken back.`);
      await load();
    } catch (e) {
      setProblem(failureSentence(e, "This was not taken back.", "write"));
    }
  }

  const list = useList(entries ?? [], {
    number: (e) => e.valuation_no, what: (e) => e.title, on: (e) => e.valued_on, about: (e) => e.asset_category ?? "", from: (e) => e.totals.stood_at_paise ?? 0, to: (e) => e.totals.stands_at_paise ?? 0,
  });
  return (
    <div className="mx-auto max-w-ps-data space-y-4">
      <div className="flex items-start justify-between gap-3 max-sm:flex-col">
        <p className="max-w-prose text-xs text-ps-label">
          When an asset is worth more or less than the books say, record it here and not as a journal: the depreciation then follows the new value, and the notes to the accounts say what they must.
        </p>
        {mayWrite && entries !== null && entries.length > 0 && <Button size="sm" onClick={() => setAdding(true)}><Plus size={13} /> Change a value</Button>}
      </div>
      {said && <Callout tone="note">{said}</Callout>}
      {problem && <Callout tone="problem">{problem} {entries === null && <Button variant="link" size="sm" onClick={load}>Try again</Button>}</Callout>}
      {entries === null ? (!problem && <TableSkeleton cols={7} rows={3} />) : entries.length === 0 ? (
        <div className="rounded-xl border border-ps-border bg-white shadow-sm">
          <EmptyState icon={<Scale size={32} />} title="No value has been changed"
            description="Every asset is carried at what it cost, less its depreciation. If a class has been valued, or an asset can no longer bring back what it stands at, record it here."
            action={<EmptyStateActions><EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Change a value" onClick={() => setAdding(true)} /></EmptyStateActions>} />
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
          <ListSearch list={list} label="Search the value changes" of={clientId} />
          <table className="w-full text-xs">
            <thead><tr className="border-b border-ps-border bg-ps-bg text-ps-label">
              <th scope="col" className="w-5 px-4 py-3"><span className="sr-only">Open</span></th>
              <SortTh list={list} by="number" className="px-3 py-3 text-left font-semibold">Number</SortTh>
              <SortTh list={list} by="what" className="px-3 py-3 text-left font-semibold">What</SortTh>
              <SortTh list={list} by="on" className="px-3 py-3 text-left font-semibold">As on</SortTh>
              <SortTh list={list} by="about" className="px-3 py-3 text-left font-semibold">Assets</SortTh>
              <SortTh list={list} by="from" className="px-3 py-3 text-right font-semibold">From</SortTh>
              <SortTh list={list} by="to" className="px-3 py-3 text-right font-semibold">To</SortTh>
              <th scope="col" className="px-3 py-3 text-right font-semibold"><span className="sr-only">Papers and taking back</span></th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((e) => <Entry key={e.id} entry={e} open={open === e.id} onOpen={() => setOpen(open === e.id ? null : e.id)} onTakeBack={mayWrite && !e.taken_back ? () => takeBack(e) : null} />)}
              <NoMatchRow list={list} span={8} />
            </tbody>
          </table>
        </div>
      )}
      {adding && <ValueChangeDrawer clientId={clientId} held={held} onClose={() => setAdding(false)}
        onRecorded={(id, words) => { setAdding(false); setSaid(words); setOpen(id); void load(); }} />}
    </div>
  );
}

function Entry({ entry, open, onOpen, onTakeBack }: { entry: ValueChange; open: boolean; onOpen: () => void; onTakeBack: (() => Promise<void>) | null }) {
  const n = entry.totals.assets ?? 0;
  return (
    <>
      <tr className={open ? "bg-ps-bg" : undefined}>
        <td className="px-4 py-2.5">
          <Button variant="plain" size="none" onClick={onOpen} aria-expanded={open} aria-label={`${open ? "Close" : "Open"} ${entry.valuation_no}`} className="text-ps-hint">{open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}</Button>
        </td>
        <td className="px-3 py-2.5 font-mono text-ps-ink">{entry.valuation_no}</td>
        <td className="px-3 py-2.5 text-ps-ink">{entry.title}{entry.taken_back && <span className="ml-2 rounded-full bg-state-done-surface px-1.5 py-0.5 text-3xs text-state-done">taken back</span>}</td>
        <td className="px-3 py-2.5 text-ps-label">{formatDate(entry.valued_on)}</td>
        <td className="px-3 py-2.5 text-ps-label">{entry.asset_category ? `${entry.asset_category}, ` : ""}{n} {n === 1 ? "asset" : "assets"}</td>
        <td className="px-3 py-2.5 text-right font-mono text-ps-label">{formatPaise(entry.totals.stood_at_paise ?? 0)}</td>
        <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{formatPaise(entry.totals.stands_at_paise ?? 0)}</td>
        <td className="px-3 py-2.5 text-right"><div className="flex justify-end gap-3">
          <PapersButton kind="asset-valuation" recordId={entry.id} label={entry.valuation_no} />
          {onTakeBack && <Button variant="plain" size="none" onClick={onTakeBack} className="text-2xs text-link hover:underline">Take back</Button>}
        </div></td>
      </tr>
      {open && <tr className="bg-ps-bg"><td colSpan={8} className="px-8 py-3"><div><Details id={entry.id} /></div></td></tr>}
    </>
  );
}

function Details({ id }: { id: string }) {
  const [full, setFull] = useState<ValueChangeInFull | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    assetValuesApi.one(id)
      .then((res) => {
        const got = res.success ? objectWithLists<ValueChangeInFull>(res.data, "assets", "said") : null;
        if (!live) return;
        if (got) setFull(got); else setProblem(res.error ?? ONE_NOT_READ);
      })
      .catch((e: unknown) => { if (live) setProblem(failureSentence(e, ONE_NOT_READ, "read")); });
    return () => { live = false; };
  }, [id]);
  if (problem) return <p role="alert" className="text-xs text-state-problem">{problem}</p>;
  if (!full) return <TableSkeleton cols={4} rows={2} />;
  return (
    <div className="space-y-3">
      <MovesTable rows={full.assets} />
      <ul className="space-y-1 text-xs text-ps-label">{full.said.map((s) => <li key={s}>{s}</li>)}</ul>
    </div>
  );
}
