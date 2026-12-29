"use client";

/**
 * The purchase cycle BEFORE the bill (PUR-25).
 *
 * WHAT THE PRODUCT COULD NOT DO
 *   The cycle started at the bill. A client raises a purchase order, receives
 *   the goods against it and only then books the supplier's invoice; neither
 *   of the first two documents existed, so there was nothing to check the bill
 *   against — and no record at all of WHEN the goods arrived.
 *
 *   That second absence is statutory twice over: CGST s.16(2)(b) allows the
 *   input tax credit only where the goods have been RECEIVED, and MSMED s.15
 *   runs its fifteen days from the day of ACCEPTANCE, which s.2(b)'s
 *   Explanation makes the day of actual delivery.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Both statutory sentences, the
 * status vocabularies and the no-tolerance rule are served by
 * `GET /api/purchase-cycle/vocabulary`; the differences, the gaps and the
 * acceptance date are `domain/purchases/three_way_match.py`'s answers.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { AlertTriangle, ClipboardList, Hourglass, Info, PackageCheck, Plus, X } from "lucide-react";
import {
  api,
  type GoodsReceipt,
  type PurchaseCycleVocabulary,
  type PurchaseOrder,
  type PurchaseOrderPosition,
  type ThreeWayMatch,
} from "@/lib/api";
import { paiseFromRupeeInput, parseQuantity, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { getSupabaseClient } from "@/lib/supabase/client";
import { typedForLike } from "@/lib/supabase/searchText";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { useInclusivePrices, type AmountsAre } from "@/components/invoices/useInclusivePrices";
import { AmountsAreNote, AmountsAreSwitch, InclusivePriceCell } from "@/components/invoices/AmountsAre";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { GoodsNotBilled } from "@/components/purchases/GoodsNotBilled";
import { GoodsReceiptLines, type ReceiptLineDraft } from "@/components/purchases/GoodsReceiptLines";
import { GoodsReceiptPanel, type BillChoice } from "@/components/purchases/GoodsReceiptPanel";
import { PurchaseOrderPanel } from "@/components/purchases/PurchaseOrderPanel";
import { usePermissions } from "@/lib/auth/AuthContext";
import { purchaseServiceToLine, type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { mainAction } from "@/lib/keys/onScreen";

type Tab = "orders" | "receipts" | "unbilled";
type Msg = { type: "ok" | "err"; text: string } | null;

/** What the form takes from a line of the order itself. */
interface OrderLineRow { id: string; hsn_sac: string | null; unit: string | null; service_catalogue_id: string | null }
interface Vendor { id: string; name?: string; vendor_name?: string }

/** One line of a purchase order as the form holds it. `_k` keeps a price including GST with its line when
 *  lines are added (POST-A-587 (2)); it is never sent. */
type CycleLineDraft = { description: string; hsn_sac: string; quantity: string; unit: string; rate: string;
                        gst_rate_percent: string; service_catalogue_id: string | null; is_service: boolean; product: ServiceCatalogueItem | null; _k: number };
let lineKeySeq = 1;
function blankLine(): CycleLineDraft {
  return { description: "", hsn_sac: "", quantity: "1", unit: "", rate: "", gst_rate_percent: "18", service_catalogue_id: null, is_service: false, product: null, _k: lineKeySeq++ };
}
/** One line of a delivery. It has no price: a price typed on one was never kept (POST-B-210). */
function blankArrival(): ReceiptLineDraft {
  return { description: "", hsn_sac: "", quantity: "1", unit: "", service_catalogue_id: null, product: null, order_line_id: null, rejected: "", rejection_reason: "", _k: lineKeySeq++ };
}

/** The line's GST rate as a number the server can be asked about, or null while the box cannot be read. */
function gstPercentOf(text: string): number | null {
  const t = text.trim();
  if (!/^\d+(\.\d+)?$/.test(t)) return null;
  return Number(t);
}

function rupees(paise: number): string {
  return `₹${(paise / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** apex-sales-purchases-03: the picker for the three-way match's own bill. */
type BillMatchOption = BillChoice;

type BillRow = { id: string; bill_no: string | null; our_reference: string | null;
                 bill_date: string; vendor_id: string; vendors: { name: string } | null };

function toBillOption(r: BillRow): BillMatchOption {
  return { id: r.id, bill_no: r.bill_no, our_reference: r.our_reference,
           bill_date: r.bill_date, vendor_name: r.vendors?.name ?? "—" };
}

/** Searches this client's purchase_bills by bill number, our_reference,
 * vendor name and date — a CA picks from these, rather than typing a raw
 * bill id (apex-sales-purchases-03). Three narrow, LIMITed queries rather
 * than one unpaged read of the whole register (CLAUDE.md's reporting-
 * performance rule): text match on the bill's own two reference columns,
 * vendor name resolved to ids first (purchase_bills carries no vendor NAME
 * column to search directly), and an exact/range match when the query looks
 * like a date. Merged and deduped by id, most recent first. */
async function searchPurchaseBills(clientId: string, q: string): Promise<BillMatchOption[]> {
  const supabase = getSupabaseClient();
  // apps/api/tests/test_frontend_columns_exist_pg.py can only check a
  // .select() whose column list is a LITERAL string against the real schema
  // — a shared variable is invisible to it, the same trap CLAUDE.md records
  // for the identical backend guard — so the list is written out at each of
  // the four call sites below rather than held in one constant.
  const query = q.trim();

  if (!query) {
    const { data } = await supabase.from("purchase_bills")
      .select("id, bill_no, our_reference, bill_date, vendor_id, vendors(name)")
      .eq("client_id", clientId).order("bill_date", { ascending: false }).limit(20);
    return ((data ?? []) as unknown as BillRow[]).map(toBillOption);
  }

  const like = typedForLike(query);
  const byRef = supabase.from("purchase_bills")
    .select("id, bill_no, our_reference, bill_date, vendor_id, vendors(name)")
    .eq("client_id", clientId)
    .or(`bill_no.ilike.%${like}%,our_reference.ilike.%${like}%`)
    .order("bill_date", { ascending: false }).limit(20);

  const byVendor = supabase.from("vendors").select("id")
    .eq("client_id", clientId).ilike("name", `%${like}%`).limit(20);

  // YYYY, YYYY-MM or YYYY-MM-DD — a range covering whichever precision was
  // typed, since bill_date is a real date column and cannot be ILIKE'd.
  const dateMatch = /^\d{4}(-\d{2}(-\d{2})?)?$/.exec(query);
  const dateRange = dateMatch ? (() => {
    if (query.length === 10) return { gte: query, lte: query };
    if (query.length === 7) {
      const [y, m] = query.split("-").map(Number);
      const lastDay = new Date(y, m, 0).getDate();
      return { gte: `${query}-01`, lte: `${query}-${String(lastDay).padStart(2, "0")}` };
    }
    return { gte: `${query}-01-01`, lte: `${query}-12-31` };
  })() : null;

  const [refRes, vendorRes] = await Promise.all([byRef, byVendor]);
  const vendorIds = (vendorRes.data ?? []).map((v: { id: string }) => v.id);

  const [vendorBillsRes, dateBillsRes] = await Promise.all([
    vendorIds.length
      ? supabase.from("purchase_bills")
          .select("id, bill_no, our_reference, bill_date, vendor_id, vendors(name)")
          .eq("client_id", clientId).in("vendor_id", vendorIds)
          .order("bill_date", { ascending: false }).limit(20)
      : Promise.resolve({ data: [] as BillRow[] }),
    dateRange
      ? supabase.from("purchase_bills")
          .select("id, bill_no, our_reference, bill_date, vendor_id, vendors(name)")
          .eq("client_id", clientId).gte("bill_date", dateRange.gte).lte("bill_date", dateRange.lte)
          .order("bill_date", { ascending: false }).limit(20)
      : Promise.resolve({ data: [] as BillRow[] }),
  ]);

  const merged = new Map<string, BillRow>();
  for (const row of [
    ...((refRes.data ?? []) as unknown as BillRow[]),
    ...((vendorBillsRes.data ?? []) as unknown as BillRow[]),
    ...((dateBillsRes.data ?? []) as unknown as BillRow[]),
  ]) merged.set(row.id, row);

  return Array.from(merged.values())
    .sort((a, b) => (a.bill_date < b.bill_date ? 1 : -1))
    .slice(0, 20)
    .map(toBillOption);
}

export default function PurchaseCycleTab({ clientId }: { clientId: string }) {
  const address = useSearchParams();
  // An entry in the ledger for goods received and not billed names its run (`?doc=`), and the year-end checklist asks for that page (`?view=unbilled`).
  const openRun = address.get("doc");
  const asksForUnbilled = !!openRun || address.get("view") === "unbilled";
  const [tab, setTab] = useState<Tab>(asksForUnbilled ? "unbilled" : "orders");
  useEffect(() => { if (asksForUnbilled) setTab("unbilled"); }, [asksForUnbilled, openRun]);
  const [vocab, setVocab] = useState<PurchaseCycleVocabulary | null>(null);
  const [orders, setOrders] = useState<PurchaseOrder[]>([]);
  const [receipts, setReceipts] = useState<GoodsReceipt[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [openOrder, setOpenOrder] = useState<string | null>(null);
  const [openReceipt, setOpenReceipt] = useState<string | null>(null);
  const [arrivals, setArrivals] = useState<ReceiptLineDraft[]>(() => [blankArrival()]);
  const { can } = usePermissions();
  const [matchBillId, setMatchBillId] = useState("");
  const [matched, setMatched] = useState<ThreeWayMatch | null>(null);
  const [matchSelected, setMatchSelected] = useState<BillMatchOption | null>(null);
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();

  const [form, setForm] = useState({
    vendor_id: "",
    document_no: "",
    document_date: "",
    expected_date: "",
    received_on: "",
    order_id: "",
    vendor_challan_no: "",
    vehicle_no: "",
    is_inter_state: false,
    notes: "",
  });
  const [lines, setLines] = useState<CycleLineDraft[]>(() => [blankLine()]);
  // "Amounts are: Including GST" (POST-A-587 (2)): each line's price including GST is worked back by the server, by the
  // supplier bill's rule (a purchase order or goods receipt line is priced as a bill line is, and the bill's route asks the
  // same permission these documents do), and the rate box takes the answer. A line whose GST rate cannot be read keeps its
  // plain rate box, because the answer turns on that rate.
  const [amountsAre, setAmountsAre] = useState<AmountsAre>("excluding");
  const inclusiveOn = amountsAre === "including";
  const inclusiveLines = useMemo(() => lines.flatMap((l) => {
    const pct = gstPercentOf(l.gst_rate_percent);
    return pct === null ? [] : [{ _k: l._k, qty: l.quantity, gstRatePercent: pct }];
  }), [lines]);
  const inclusive = useInclusivePrices({
    clientId, documentKind: "bill", active: inclusiveOn, lines: inclusiveLines,
    writeRate: (key, rate) => setLines((prev) => prev.map((l) => (l._k === key ? { ...l, rate } : l))),
  });

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const [v, o, g, ven] = await Promise.all([
        api.purchaseCycle.vocabulary(),
        api.purchaseCycle.orders(clientId),
        api.purchaseCycle.receipts(clientId),
        api.vendors.list(clientId),
      ]);
      if (v.success && v.data) setVocab(v.data);
      if (o.success && o.data) setOrders(arrayOrEmpty(o.data));
      if (g.success && g.data) setReceipts(arrayOrEmpty(g.data));
      if (ven.success && ven.data) setVendors(arrayOrEmpty<Vendor>(ven.data));
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load]);

  /** The lists again after a change to one of their rows, with the panel that made it left open. */
  const refresh = useCallback(async () => {
    const [o, g] = await Promise.all([api.purchaseCycle.orders(clientId), api.purchaseCycle.receipts(clientId)]);
    if (o.success) setOrders(arrayOrEmpty(o.data));
    if (g.success) setReceipts(arrayOrEmpty(g.data));
  }, [clientId]);

  // apex-sales-purchases-03: "Match against order" on a bill's own drawer
  // hands off here as ?matchBill=<id> (PurchaseBillViewDrawer.matchAgainstOrder)
  // rather than a prop threaded through PurchaseBills/PurchasesPage — the page
  // already syncs ?tab= reactively (ACC-22), so switching to this tab is
  // enough to land here, and this reads the id once and strips it so a
  // refresh doesn't repeat the match. Keyed on the param VALUE, matching the
  // page-level ?tab=/?doc= effect's own fix, not the searchParams object.
  const matchBillParam = useSearchParams().get("matchBill");
  useEffect(() => {
    if (!matchBillParam) return;
    setMatchBillId(matchBillParam);
    void runMatch(matchBillParam);
    // Resolve a real label for the picker (it was handed only an id) so the
    // box reads the bill's own number rather than sitting blank over a value
    // nobody can see.
    void (async () => {
      const supabase = getSupabaseClient();
      const { data } = await supabase.from("purchase_bills")
        .select("id, bill_no, our_reference, bill_date, vendor_id, vendors(name)")
        .eq("id", matchBillParam).eq("client_id", clientId).maybeSingle();
      if (data) setMatchSelected(toBillOption(data as unknown as BillRow));
    })();
    const p = new URLSearchParams(window.location.search);
    p.delete("matchBill");
    const qs = p.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runMatch is stable across the id it's called with; re-running on it would fight the param strip above
  }, [matchBillParam]);

  /** Orders that are live work: approved or part-received. */
  const open = useMemo(
    () => orders.filter((o) => (vocab?.order_open_statuses || [])
      .includes(o.status)), [orders, vocab]);

  /** Receipts where an objection was raised and not yet removed. The MSMED
   *  s.2(b) clock has not started on these, so nothing can be said yet about
   *  when payment falls due. */
  const openObjections = useMemo(
    () => receipts.filter((g) => g.objection_raised_on && !g.objection_removed_on),
    [receipts]);

  /** A delivery against an order starts with what that order is still waiting for, each line naming the order's own (POST-B-210). */
  async function chooseOrder(orderId: string) {
    setForm((f) => ({ ...f, order_id: orderId, vendor_id: orders.find((o) => o.id === orderId)?.vendor_id ?? f.vendor_id }));
    setMsg(null);
    if (!orderId) { setArrivals([blankArrival()]); return; }
    try {
      const [written, position] = await Promise.all([api.purchaseCycle.orderLines(orderId, clientId), api.purchaseCycle.orderPosition(orderId, clientId)]);
      const open = position.success ? objectWithLists<PurchaseOrderPosition>(position.data, "lines") : null;
      if (!written.success || !open) throw new Error(written.error ?? position.error ?? "");
      const byId = new Map(arrayOrEmpty<OrderLineRow>(written.data).map((l) => [l.id, l]));
      const waiting = open.lines.filter((l) => l.unreceived_qty !== "0.000").map((l): ReceiptLineDraft => ({
        ...blankArrival(), description: l.description, hsn_sac: byId.get(l.order_line_id)?.hsn_sac ?? "", unit: byId.get(l.order_line_id)?.unit ?? "",
        service_catalogue_id: byId.get(l.order_line_id)?.service_catalogue_id ?? null, order_line_id: l.order_line_id, quantity: l.unreceived_qty,
      }));
      setArrivals(waiting.length ? waiting : [blankArrival()]);
      if (!waiting.length) setMsg({ type: "err", text: "Everything on this order has already arrived." });
    } catch (e) {
      setArrivals([blankArrival()]);
      setMsg({ type: "err", text: failureSentence(e, "The order's lines could not be read, so nothing is filled in.", "read") });
    }
  }

  function buildLines() {
    return lines.filter((l) => l.description.trim()).map((l) => ({
      description: l.description.trim(),
      hsn_sac: l.hsn_sac.trim() || null,
      quantity: parseQuantity(l.quantity) ?? 1,
      unit: l.unit.trim() || null,
      rate_paise: paiseFromRupeeInput(l.rate) ?? 0,
      gst_rate_percent: Number(l.gst_rate_percent) || 0,
      service_catalogue_id: l.service_catalogue_id,
      is_service: l.is_service,
    }));
  }

  function buildArrivals() {
    return arrivals.filter((l) => l.description.trim()).map((l) => ({
      description: l.description.trim(), hsn_sac: l.hsn_sac.trim() || null, quantity: parseQuantity(l.quantity) ?? 1, unit: l.unit.trim() || null,
      rejected_qty: parseQuantity(l.rejected) ?? 0, rejection_reason: l.rejection_reason.trim() || null,
      service_catalogue_id: l.service_catalogue_id, order_line_id: l.order_line_id,
    }));
  }

  async function save() {
    if (dates.first) { dates.refuseWith(setMsg, (text) => ({ type: "err" as const, text })); return; }
    // A line whose quantity or rate is typed and cannot be read was saved as a quantity of 1 or a rate of nothing (POST-A-569): it is refused
    // and named instead. A blank quantity is still 1 and a blank rate nothing, which is this form's own rule.
    const unreadable = unreadableBoxesSentence(tab === "orders"
      ? lines.flatMap((l, i): TypedBox[] => (l.description.trim() ? [[`Line ${i + 1} quantity`, l.quantity, "quantity"], [`Line ${i + 1} rate`, l.rate]] : []))
      : arrivals.flatMap((l, i): TypedBox[] => (l.description.trim()
        ? [[`Line ${i + 1} quantity`, l.quantity, "quantity"], [`Line ${i + 1} quantity turned back`, l.rejected, "quantity"]] : [])));
    if (unreadable) { setMsg({ type: "err", text: unreadable }); return; }
    // A price including GST the server has not worked back is not a rate: nothing is saved on a guess (POST-A-587).
    const waiting = inclusive.unresolved();
    if (waiting.length) {
      setMsg({ type: "err", text: `The price including GST on line ${waiting.join(", ")} has not been worked back to a rate before GST yet. Wait for it, or correct what it says under the price.` });
      return;
    }
    const body = buildLines();
    const arrived = buildArrivals();
    if (!(tab === "orders" ? body : arrived).length) {
      setMsg({ type: "err", text: "Add at least one line." });
      return;
    }
    setSaving(true);
    setMsg(null);
    try {
      const res = tab === "orders"
        ? await api.purchaseCycle.createOrder({
            client_id: clientId, vendor_id: form.vendor_id,
            document_no: form.document_no, document_date: form.document_date,
            expected_date: form.expected_date || null,
            is_inter_state: form.is_inter_state,
            notes: form.notes || null, lines: body,
          })
        : await api.purchaseCycle.createReceipt({
            client_id: clientId, vendor_id: form.vendor_id,
            document_no: form.document_no, received_on: form.received_on,
            order_id: form.order_id || null,
            vendor_challan_no: form.vendor_challan_no || null,
            vehicle_no: form.vehicle_no || null,
            notes: form.notes || null,
            lines: arrived,
          });
      if (!res.success) {
        setMsg({ type: "err", text: res.error || "That was refused." });
        return;
      }
      setShowForm(false);
      setLines([blankLine()]);
      setArrivals([blankArrival()]);
      setForm((f) => ({ ...f, document_no: "", order_id: "", vendor_challan_no: "", vehicle_no: "", notes: "" }));
      setAmountsAre("excluding");
      setMsg({ type: "ok", text: "Saved." });
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Failed." });
    } finally {
      setSaving(false);
    }
  }

  async function runMatch(id?: string) {
    const target = (id ?? matchBillId).trim();
    if (!target) return;
    const res = await api.purchaseCycle.matchBill(target, clientId);
    if (!res.success) {
      setMsg({ type: "err", text: res.error || "That bill was not found." });
      return;
    }
    setMatched(objectWithLists<ThreeWayMatch>(res.data, "caveats", "differences", "gaps", "lines") ?? null);
  }

  if (loading) return <LoadingRegion label="Loading the purchase cycle" className="p-4 sm:p-6"><SkeletonText lines={4} /></LoadingRegion>;
  if (loadFailed) {
    return (
      <div className="p-4 sm:p-6">
        <div className="rounded border border-state-problem-border bg-state-problem-surface p-4 text-sm text-state-problem">
          The purchase cycle could not be loaded.{" "}
          <button onClick={() => void load()} className="underline">Try again</button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 p-1">
      {vocab && (
        <div className="flex items-start gap-2 rounded border border-ps-border bg-ps-muted p-3 text-sm text-ps-body">
          <Info size={16} className="mt-0.5 shrink-0" />
          <span>{vocab.posts_nothing}</span>
        </div>
      )}

      {openObjections.length > 0 && (
        <div className="rounded border border-state-attention-border bg-state-attention-surface p-3 text-sm text-state-attention">
          <div className="flex items-center gap-2 font-medium">
            <AlertTriangle size={16} />
            {openObjections.length} goods receipt
            {openObjections.length === 1 ? "" : "s"} with an objection still open
          </div>
          {vocab && <p className="mt-1">{vocab.msmed_acceptance}</p>}
          <ul className="mt-2 space-y-1">
            {openObjections.map((g) => (
              <li key={g.id}>
                <span className="font-mono">{g.document_no}</span> — objected{" "}
                {formatDate(g.objection_raised_on)}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {([
          ["orders", "Purchase Orders", ClipboardList],
          ["receipts", "Goods Receipts", PackageCheck],
          ["unbilled", "Received, not billed", Hourglass],
        ] as const).map(([id, label, Icon]) => (
          <button
            key={id}
            onClick={() => { setTab(id); setShowForm(false); setOpenOrder(null); setOpenReceipt(null); setMsg(null); setAmountsAre("excluding"); }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm ${
              tab === id ? "bg-brand text-white" : "bg-ps-muted text-ps-body"
            }`}
          >
            <Icon size={14} /> {label}
          </button>
        ))}
        <span className="ml-3 text-xs text-ps-hint">
          {open.length} order{open.length === 1 ? "" : "s"} still open
        </span>
        {tab !== "unbilled" && (
          <button
            onClick={() => setShowForm((v) => !v)}
            className="ml-auto flex items-center gap-1.5 rounded-md bg-gold px-3 py-1.5 text-sm text-brand-dark"
          >
            <Plus size={14} /> New
          </button>
        )}
      </div>

      {msg && (
        <div className={`rounded p-2 text-sm ${
          msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"
        }`}>{msg.text}</div>
      )}

      {showForm && tab !== "unbilled" && (
        <div className="rounded border border-ps-border bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold">
              New {tab === "orders" ? "purchase order" : "goods receipt"}
            </h3>
            <button aria-label="Close the form" onClick={() => setShowForm(false)}><X size={16} /></button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="text-sm">
              <span className="mb-1 block text-ps-label">Supplier</span>
              <select
                value={form.vendor_id}
                onChange={(e) => setForm({ ...form, vendor_id: e.target.value })}
                className="w-full rounded border border-ps-border px-2 py-1.5"
              >
                <option value="">Select…</option>
                {vendors.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name || v.vendor_name || v.id}
                  </option>
                ))}
              </select>
            </label>

            <label className="text-sm">
              <span className="mb-1 block text-ps-label">Number</span>
              <input
                value={form.document_no}
                onChange={(e) => setForm({ ...form, document_no: e.target.value })}
                placeholder={tab === "orders" ? "PO/2026-27/0001" : "GRN/2026-27/0001"}
                className="w-full rounded border border-ps-border px-2 py-1.5"
              />
            </label>

            {tab === "orders" ? (
              <>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Order date</span>
                  <DateInput
                    id="po-date"
                    value={form.document_date}
                    onChange={(v) => setForm({ ...form, document_date: v })}
                    onStateChange={dates.watch("document_date", "Order date")}
                    className="w-full rounded border border-ps-border px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Expected by</span>
                  <DateInput
                    id="po-expected"
                    anchor={form.document_date || null} notBefore={form.document_date || null}
                    value={form.expected_date}
                    onChange={(v) => setForm({ ...form, expected_date: v })}
                    onStateChange={dates.watch("expected_date", "Expected by")}
                    className="w-full rounded border border-ps-border px-2 py-1.5"
                  />
                </label>
              </>
            ) : (
              <>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">
                    Goods arrived on
                  </span>
                  <DateInput
                    id="grn-received"
                    value={form.received_on}
                    onChange={(v) => setForm({ ...form, received_on: v })}
                    onStateChange={dates.watch("received_on", "Goods arrived on")}
                    className="w-full rounded border border-ps-border px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Against order</span>
                  <select
                    value={form.order_id}
                    onChange={(e) => void chooseOrder(e.target.value)}
                    className="w-full rounded border border-ps-border px-2 py-1.5"
                  >
                    <option value="">No order</option>
                    {open.map((o) => (
                      <option key={o.id} value={o.id}>{o.document_no}</option>
                    ))}
                  </select>
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">
                    Supplier&apos;s challan number
                  </span>
                  <input
                    value={form.vendor_challan_no}
                    onChange={(e) => setForm({ ...form, vendor_challan_no: e.target.value })}
                    className="w-full rounded border border-ps-border px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Vehicle number</span>
                  <input
                    value={form.vehicle_no}
                    onChange={(e) => setForm({ ...form, vehicle_no: e.target.value })}
                    className="w-full rounded border border-ps-border px-2 py-1.5"
                  />
                </label>
              </>
            )}

            {tab === "orders" && (
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.is_inter_state}
                  onChange={(e) => setForm({ ...form, is_inter_state: e.target.checked })}
                />
                Inter-state supply
              </label>
            )}
          </div>

          <div className="mt-4">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium text-ps-body">{tab === "orders" ? "Lines" : "What arrived"}</span>
              {tab === "orders" && <AmountsAreSwitch id="purchase-cycle-amounts-are" value={amountsAre} onChange={setAmountsAre} />}
            </div>
            {inclusiveOn && <AmountsAreNote />}
            {tab === "receipts" && (
              <GoodsReceiptLines clientId={clientId} lines={arrivals}
                onChange={(i, part) => setArrivals((prev) => prev.map((l, n) => (n === i ? { ...l, ...part } : l)))}
                onRemove={(i) => setArrivals((prev) => (prev.length > 1 ? prev.filter((_, n) => n !== i) : [blankArrival()]))} />
            )}
            {tab === "orders" && <div className="space-y-2">
              {lines.map((l, i) => (
                <div key={l._k} className="grid gap-2 sm:grid-cols-7">
                  <ServiceCataloguePicker clientId={clientId} value={l.product} ariaLabel={`Line ${i + 1} product or service`}
                    onPick={(item) => {
                      const filled = purchaseServiceToLine(item);
                      setLines((prev) => prev.map((x) => (x._k === l._k ? {
                        ...x, description: filled.description || item.name, hsn_sac: filled.hsn_sac, rate: filled.rate || x.rate, gst_rate_percent: String(filled.gst_rate),
                        unit: filled.unit || x.unit, service_catalogue_id: item.id, is_service: item.kind === "service", product: item,
                      } : x)));
                    }} />
                  <input aria-label={`Line ${i + 1} description`}
                    value={l.description}
                    placeholder="Description"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, description: e.target.value };
                      setLines(next);
                    }}
                    className="rounded border border-ps-border px-2 py-1.5 text-sm sm:col-span-2"
                  />
                  <input aria-label={`Line ${i + 1} HSN or SAC code`}
                    value={l.hsn_sac}
                    placeholder="HSN"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, hsn_sac: e.target.value };
                      setLines(next);
                    }}
                    className="rounded border border-ps-border px-2 py-1.5 text-sm font-mono"
                  />
                  <input aria-label={`Line ${i + 1} quantity`}
                    value={l.quantity}
                    placeholder="Qty"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, quantity: e.target.value };
                      setLines(next);
                    }}
                    className="rounded border border-ps-border px-2 py-1.5 text-sm"
                  />
                  {inclusiveOn && gstPercentOf(l.gst_rate_percent) !== null ? (
                    <InclusivePriceCell lineNumber={i + 1} typed={inclusive.typed[l._k] ?? ""} state={inclusive.states[l._k]}
                      rateText={l.rate} onType={(t) => inclusive.type(l._k, t)} />
                  ) : (
                  <input aria-label={`Line ${i + 1} rate (₹)`}
                    value={l.rate}
                    placeholder="Rate ₹"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, rate: e.target.value };
                      setLines(next);
                    }}
                    className="rounded border border-ps-border px-2 py-1.5 text-sm"
                  />
                  )}
                  <input aria-label={`Line ${i + 1} GST rate (%)`}
                    value={l.gst_rate_percent}
                    placeholder="GST %"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, gst_rate_percent: e.target.value };
                      setLines(next);
                    }}
                    className="rounded border border-ps-border px-2 py-1.5 text-sm"
                  />
                </div>
              ))}
            </div>}
            <button
              onClick={() => (tab === "orders" ? setLines([...lines, blankLine()]) : setArrivals([...arrivals, blankArrival()]))}
              className="mt-2 text-sm text-link"
            >
              + Add line
            </button>
          </div>

          <div className="mt-4 flex gap-2">
            <Button variant="plain" size="none" {...mainAction()}
              disabled={saving}
              onClick={() => save()}
              className="rounded bg-gold px-4 py-1.5 text-sm text-brand-dark disabled:opacity-50"
            >
              {saving ? "Saving…" : "Save"}
            </Button>
            <button
              onClick={() => setShowForm(false)}
              className="rounded border border-ps-border px-4 py-1.5 text-sm"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {tab === "orders" && (
        <div className="space-y-3">
          <Table
            head={["Number", "Date", "Expected", "Status", "Value"]}
            rows={orders.map((o) => [
              o.document_no, o.document_date, o.expected_date || "—",
              o.status, rupees(o.total_paise),
            ])}
            empty="No purchase orders yet."
            onRow={(i) => setOpenOrder(orders[i].id)}
          />
          {openOrder && <PurchaseOrderPanel clientId={clientId} orderId={openOrder} canWrite={can("accounting", "write")} onClose={() => setOpenOrder(null)} onChanged={refresh} />}
        </div>
      )}

      {tab === "receipts" && (
        <div className="space-y-3">
        <Table
          head={["Number", "Arrived", "Against order", "Objection", "Status"]}
          rows={receipts.map((g) => [
            g.document_no,
            g.received_on,
            orders.find((o) => o.id === g.order_id)?.document_no || "—",
            g.objection_raised_on
              ? `${g.objection_raised_on}${g.objection_removed_on
                  ? ` → removed ${g.objection_removed_on}` : " (open)"}`
              : "—",
            g.status,
          ])}
          empty="No goods receipts yet."
          onRow={(i) => setOpenReceipt(receipts[i].id)}
        />
        {receipts.filter((g) => g.id === openReceipt).map((g) => (
          <GoodsReceiptPanel key={g.id} clientId={clientId} receipt={g} canWrite={can("accounting", "write")} searchBills={(q) => searchPurchaseBills(clientId, q)}
            onClose={() => setOpenReceipt(null)} onChanged={refresh} />
        ))}
        </div>
      )}

      {tab === "unbilled" && <GoodsNotBilled clientId={clientId} canRecord={can("accounting", "write")} openRun={openRun} />}

      {/* The three-way match, against a bill the CA names. */}
      <div className="rounded border border-ps-border bg-white p-4">
        <h4 className="mb-2 text-sm font-semibold">
          Match a bill against its order and its receipts
        </h4>
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-72">
            <EntityLookup<BillMatchOption>
              items={matchSelected ? [matchSelected] : []}
              value={matchBillId}
              onChange={(id) => { setMatchBillId(id); if (!id) setMatchSelected(null); }}
              onSelect={setMatchSelected}
              getId={(b) => b.id}
              getLabel={(b) => b.bill_no || b.our_reference || b.id}
              getSecondary={(b) => `${b.vendor_name} · ${b.bill_date}`}
              fetchOptions={(q) => searchPurchaseBills(clientId, q)}
              placeholder="Search bill number, reference, vendor or date…"
              searchPlaceholder="Search bill number, reference, vendor or date…"
              emptyText="No matching bills"
              clearable
              size="sm"
              ariaLabel="Purchase bill to match"
            />
          </div>
          <button
            onClick={() => void runMatch()}
            className="rounded bg-gold px-3 py-1.5 text-sm text-brand-dark"
          >
            Match
          </button>
        </div>
        {matched && (
          <div className="mt-3 space-y-2 text-sm">
            <Table
              head={["Line", "Ordered", "Received", "Billed", "Rate difference"]}
              rows={matched.lines.map((l) => [
                l.description,
                l.ordered_qty ?? "—",
                l.received_qty ?? "—",
                l.billed_qty,
                l.rate_difference_paise === null
                  ? "—" : rupees(l.rate_difference_paise),
              ])}
              empty="This bill has no lines."
            />
            {matched.differences.map((d) => (
              <p key={d} className="rounded bg-state-problem-surface p-2 text-state-problem">{d}</p>
            ))}
            {matched.gaps.map((g) => (
              <p key={g} className="rounded bg-state-attention-surface p-2 text-state-attention">{g}</p>
            ))}
            {matched.acceptance_date && (
              <p className="text-ps-body">
                Day of acceptance: {formatDate(matched.acceptance_date)}.{" "}
                {matched.acceptance_source}
              </p>
            )}
            {matched.caveats.map((c) => (
              <p key={c} className="text-xs text-ps-label">{c}</p>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function Table({ head, rows, empty, onRow }: {
  head: string[];
  rows: (string | number)[][];
  empty: string;
  onRow?: (index: number) => void;
}) {
  if (!rows.length) return <p className="p-4 text-sm text-ps-hint">{empty}</p>;
  return (
    <div className="overflow-x-auto rounded border border-ps-border">
      <table className="w-full text-sm">
        <thead className="bg-ps-muted text-left text-xs uppercase text-ps-label">
          <tr>{head.map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={i}
              onClick={onRow ? () => onRow(i) : undefined}
              className={`border-t border-ps-border ${onRow ? "cursor-pointer hover:bg-ps-hover" : ""}`}
            >
              {r.map((cell, j) => (
                <td key={j} className="px-3 py-2 tabular-nums">
                  {/* The row's own button, so it opens from the keyboard; its press reaches the row's handler. */}
                  {onRow && j === 0 ? <button type="button" className="text-link underline-offset-2 hover:underline">{cell}</button> : cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
