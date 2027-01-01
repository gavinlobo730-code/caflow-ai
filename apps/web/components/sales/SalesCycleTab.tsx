"use client";

/**
 * The sales cycle BEFORE the tax invoice (SALES-21).
 *
 * WHAT THE PRODUCT COULD NOT DO
 *   The cycle started at the invoice. A client quotes, takes an order,
 *   delivers against it and bills afterwards — and none of the first three
 *   documents existed, so the CA either raised the tax invoice EARLY
 *   (declaring a supply that had not happened) or kept the quotation in a
 *   spreadsheet and re-typed every line when it converted.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Which of CGST Rule 55's movements
 * a challan covers, what that document must contain, whether its lines carry
 * tax, and which deemed-supply clock is running are all
 * `domain/gst/delivery_challan.py`'s answers, served through
 * `GET /api/sales-cycle/vocabulary` so no label lives here.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { AlertTriangle, Clock, FileText, Info, Plus, Truck, X } from "lucide-react";
import {
  api,
  type ChallanParticulars,
  type DeliveryChallan,
  type OrderInvoiceSeed,
  type OrderPosition,
  type SalesCycleVocabulary,
  type SalesOrder,
  type SalesQuotation,
} from "@/lib/api";
import { paiseFromRupeeInput, parseQuantity, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { Itc04Panel } from "@/components/gst/Itc04Panel";
import { StateLookup } from "@/components/lookups/StateLookup";
import { Button } from "@/components/ui/button";
import { PapersButton } from "@/components/documents/RecordPapers";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DraftChallanEditor } from "@/components/sales/DraftChallanEditor";
import { ChallanEwayBill } from "@/components/sales/ChallanEwayBill";
import { PaperPdfButton } from "@/components/documents/PaperPdfButton";
import { QuotationPanel } from "@/components/sales/QuotationPanel";
import { SalesOrderMoves } from "@/components/sales/SalesOrderMoves";
import { usePermissions } from "@/lib/auth/AuthContext";
import { JobWorkerStateBox } from "@/components/sales/JobWorkerStateBox";
import { jobWorkerHasNoGstin, owesItsBackDay } from "@/lib/sales/challanOffers";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useRouter } from "next/navigation";
import { writeDuplicateSeed } from "@/lib/invoices/duplicateSeed";
import { newInvoiceHref } from "@/lib/invoices/workspaceNav";
import { invoiceDetailFromOrderSeed } from "@/lib/sales/orderInvoiceSeed";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { serviceToLine, type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { priceListRate } from "@/lib/sales/priceListRate";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { useInclusivePrices, type AmountsAre } from "@/components/invoices/useInclusivePrices";
import { AmountsAreNote, AmountsAreSwitch, InclusivePriceCell } from "@/components/invoices/AmountsAre";
import { mainAction } from "@/lib/keys/onScreen";
import { CycleTable } from "@/components/documents/CycleTable";
import { useList } from "@/lib/table/useList";
import { useTaxHeads } from "@/lib/gst/useTaxHeads";
import { gstPercentOf, linesNotSaid } from "@/lib/sales/cycleLines";
import { TaxHeadsChoice } from "@/components/gst/TaxHeadsChoice";

type Tab = "quotations" | "orders" | "challans";
type Msg = { type: "ok" | "err"; text: string } | null;

interface Customer { id: string; name?: string; customer_name?: string }

/** One line of a quotation, order or challan as the form holds it. The catalogue item is the line's product or service (POST-A-104): an
 *  invoice raised from an order needs one on every line, and a pick fills the line from the catalogue the way the invoice editor does. */
type CycleLineDraft = {
  description: string; hsn_sac: string; quantity: string; unit: string; rate: string; gst_rate_percent: string;
  service_catalogue_id: string | null; is_service: boolean | null; product: ServiceCatalogueItem | null;
  /** A challan line only: the line of the chosen sales order this delivery is against (POST-A-421). */
  order_line_id?: string | null;
  /** The line's own key, so a price including GST stays with its line when lines are added (POST-A-587 (2)). Never sent. */
  _k: number;
};
let lineKeySeq = 1;
function blankLine(): CycleLineDraft {
  return { description: "", hsn_sac: "", quantity: "1", unit: "", rate: "", gst_rate_percent: "",
           service_catalogue_id: null, is_service: null, product: null, _k: lineKeySeq++ };
}

/** Whether a challan's lines carry a GST rate: a movement that is a supply, and job work, whose ITC-04 states it (CGST Rule 45(3)). Any other movement
 *  bears no tax and the server records none, so the form does not insist on one. */
function challanBearsARate(vocab: SalesCycleVocabulary | null, reason: string): boolean {
  return reason === "job_work" || (vocab?.challan_reasons ?? []).find((r) => r.value === reason)?.is_a_supply !== false;
}

// Which movements can deliver a sales order is the server's to say; until its answer is in, none is offered.
function canDeliverAnOrder(vocab: SalesCycleVocabulary | null, reason: string): boolean {
  return Boolean((vocab?.challan_reasons ?? []).find((r) => r.value === reason)?.can_deliver_an_order);
}

function rupees(paise: number): string {
  return `₹${(paise / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function SalesCycleTab({ clientId }: { clientId: string }) {
  const [tab, setTab] = useState<Tab>("quotations");
  const [vocab, setVocab] = useState<SalesCycleVocabulary | null>(null);
  const [quotations, setQuotations] = useState<SalesQuotation[]>([]);
  const [orders, setOrders] = useState<SalesOrder[]>([]);
  const [challans, setChallans] = useState<DeliveryChallan[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();
  // The date each open challan was recorded back on, typed and not yet sent, and the unreadable ones: a box of its own for each challan, so
  // one challan's unreadable date holds that challan's button and nothing else.
  const [backOn, setBackOn] = useState<Record<string, string>>({});
  const backDates = useDateProblems();
  // The challan whose "Record goods back" was pressed last, and what the server answered that press with, for WHICH challan (the answer to an attempt: cleared by the next
  // press). Each is said in its own challan's row, beside the button that raised it: with many challans open the block's end is out of sight of the button, and a late answer
  // to one challan must not stand in another's row.
  const [backTried, setBackTried] = useState<string | null>(null);
  const [backAnswer, setBackAnswer] = useState<{ id: string; text: string } | null>(null);
  const backNo = challans.find((c) => c.id === backTried)?.document_no;
  const backProblem = backTried === null ? null
    : (backDates.problems[`back-${backTried}`] ?? ((backOn[backTried] ?? "") ? null : `Enter the date the goods on ${backNo ?? "the challan"} came back.`));
  const backRefusal = useDateRefusal(backProblem);
  /** What is said in one challan's row: the server's answer to the press on THAT challan (named, because the server's sentence names no challan), or else the sentence about its box. */
  const backSaid = (c: DeliveryChallan): string | null =>
    (backAnswer && backAnswer.id === c.id ? `${c.document_no}: ${backAnswer.text}` : null) || (backTried === c.id ? backRefusal.shown : null);
  const [detail, setDetail] = useState<ChallanParticulars | null>(null);
  // What the server answered the last press of "Issue challan" with, for WHICH challan: said beside the button that raised it, in the open detail (POST-A-398).
  const [issueAnswer, setIssueAnswer] = useState<{ id: string; text: string } | null>(null);
  // The same for "Cancel draft" (POST-A-417), and whether the draft's correction form is open (it is the open detail's, and closes with it).
  const [cancelAnswer, setCancelAnswer] = useState<{ id: string; text: string } | null>(null);
  const [correcting, setCorrecting] = useState(false);
  const { can } = usePermissions();
  const [openQuote, setOpenQuote] = useState<string | null>(null);
  const quoteOpen = quotations.find((q) => q.id === openQuote);
  const [position, setPosition] = useState<OrderPosition | null>(null);
  // POST-A-104 — raising an invoice from the open order: the server's sentences to read first, held until the CA goes on, and its
  // refusal in its own words. Both belong to the order shown, and closing the order clears them.
  const router = useRouter();
  const [seeding, setSeeding] = useState(false);
  const [seedNotes, setSeedNotes] = useState<{ notes: string[]; go: () => void } | null>(null);
  const [seedProblem, setSeedProblem] = useState<string | null>(null);
  // Which press and which order an answer belongs to: an answer that arrives after the order was closed or another was opened is
  // dropped, and a second press while one is in flight is ignored (a ref, so two clicks in one tick cannot both pass).
  const seedRun = useRef(0);
  const seedBusy = useRef(false);
  const positionRun = useRef(0);
  const forgetTheSeed = () => {
    seedRun.current += 1;
    seedBusy.current = false;
    setSeeding(false);
    setSeedNotes(null);
    setSeedProblem(null);
  };

  const [form, setForm] = useState({
    kind: "quotation",
    customer_id: "",
    document_no: "",
    document_date: "",
    valid_until: "",
    customer_po_no: "",
    expected_delivery_date: "",
    reason: "",
    order_id: "",
    goods_kind: "",
    consignee_name: "",
    consignee_gstin: "",
    consignee_address: "",
    transporter_name: "",
    vehicle_no: "",
    place_of_supply: "",
    notes: "",
  });
  const [lines, setLines] = useState<CycleLineDraft[]>(() => [blankLine()]);
  const heads = useTaxHeads({ clientId, side: tab === "challans" ? "movement" : "sale", partyId: form.customer_id,
    consigneeGstin: tab === "challans" ? form.consignee_gstin : "" });
  // Where a rate came from, when the customer is on a price list (POST-B-205).
  const [priceNotice, setPriceNotice] = useState<string | null>(null);
  // "Amounts are: Including GST" (POST-A-587 (2)): each line's price including GST is worked back by the server, by the
  // invoice editor's rule, and the rate box takes the answer, so what is saved is the ordinary line. A line whose GST rate
  // cannot be read keeps its plain rate box, because the answer turns on that rate.
  const [amountsAre, setAmountsAre] = useState<AmountsAre>("excluding");
  const inclusiveOn = amountsAre === "including";
  const inclusiveLines = useMemo(() => lines.flatMap((l) => {
    const pct = gstPercentOf(l.gst_rate_percent);
    return pct === null ? [] : [{ _k: l._k, qty: l.quantity, gstRatePercent: pct }];
  }), [lines]);
  const inclusive = useInclusivePrices({
    clientId, documentKind: "sales-cycle", active: inclusiveOn, lines: inclusiveLines,
    writeRate: (key, rate) => setLines((prev) => prev.map((l) => (l._k === key ? { ...l, rate } : l))),
  });
  // POST-A-421 — a challan may name the sales order it delivers against, and each line the order line. The server lists the orders still open to delivery and says what each line has undelivered;
  // the screen offers them and decides nothing (the server refuses a delivery of more than is left, when the challan is issued).
  const [openOrders, setOpenOrders] = useState<SalesOrder[]>([]);
  const [orderPick, setOrderPick] = useState<{ orderId: string; lines: OrderPosition["lines"] } | null>(null);
  const [orderPickProblem, setOrderPickProblem] = useState<string | null>(null);
  const orderPickRun = useRef(0);
  useEffect(() => {
    if (!showForm || tab !== "challans") return;
    let current = true;
    void api.salesCycle.orders(clientId, true).then((r) => {
      if (current && r.success) setOpenOrders(arrayOrEmpty<SalesOrder>(r.data));
    }).catch(() => { if (current) setOpenOrders([]); });
    return () => { current = false; };
  }, [showForm, tab, clientId]);
  function pickOrder(orderId: string) {
    const mine = ++orderPickRun.current;
    setForm((f) => ({ ...f, order_id: orderId }));
    setLines((ls) => ls.map((l) => ({ ...l, order_line_id: null })));
    setOrderPick(null);
    setOrderPickProblem(null);
    if (!orderId) return;
    void api.salesCycle.orderPosition(orderId, clientId).then((r) => {
      if (mine !== orderPickRun.current) return;
      const got = r.success ? objectWithLists<OrderPosition>(r.data, "lines") : null;
      if (!got) { setOrderPickProblem(r.error || "What this order has left to deliver could not be read, so its lines cannot be chosen."); return; }
      setOrderPick({ orderId, lines: got.lines });
    }).catch((e: unknown) => {
      if (mine === orderPickRun.current) setOrderPickProblem(e instanceof Error && e.message ? e.message : "What this order has left to deliver could not be read.");
    });
  }

  // The tab shows "Loading…" for the FIRST read of a client's lists and keeps itself drawn for every read after it (POST-A-385). A reload replaced the whole tab with "Loading…", which unmounted the
  // FORM GST ITC-04 panel inside it: recording a lot calls `onChanged` (this reload), so the panel's "Recorded. That was the last lot — … its s.143 clock has stopped." line, the year and window it had
  // chosen and any other open lot form were lost, and the person saw the list change without being told it had worked. Keyed by the client, because a tab reused for another client must not show
  // the last client's lists while the new ones load.
  const loadedFor = useRef<string | null>(null);
  // Which read is the latest: a reload can be asked for while an earlier one is in flight (the panel does not wait for it), and the last ANSWER must not win over the last QUESTION.
  const latestRead = useRef(0);
  // Bumped when a reload has landed, so the ITC-04 panel inside the tab reads its statement again: it is derived from the challans this tab changes ("Record goods back", a new
  // job-work challan), and before POST-A-385 it was re-read only because the reload unmounted and remounted it. A prop, not a key, so the panel keeps what it has said.
  const [itc04Refresh, setItc04Refresh] = useState(0);
  const load = useCallback(async () => {
    const mine = ++latestRead.current;
    if (loadedFor.current !== clientId) setLoading(true);
    setLoadFailed(false);
    try {
      const [v, q, o, c, cust] = await Promise.all([
        api.salesCycle.vocabulary(),
        api.salesCycle.quotations(clientId),
        api.salesCycle.orders(clientId),
        api.salesCycle.challans(clientId),
        api.customers.list(clientId),
      ]);
      if (mine !== latestRead.current) return;   // a later read has been asked for: its answer is the one to show
      if (v.success && v.data) setVocab(objectWithLists<SalesCycleVocabulary>(v.data, "challan_reasons", "goods_kinds", "quote_kinds"));
      if (q.success && q.data) setQuotations(arrayOrEmpty(q.data));
      if (o.success && o.data) setOrders(arrayOrEmpty(o.data));
      if (c.success && c.data) setChallans(arrayOrEmpty(c.data));
      if (cust.success && cust.data) setCustomers(arrayOrEmpty<Customer>(cust.data));
      // Only a read that CAME BACK counts as the first: "Try again" after a failed first read blocks with "Loading…" again, and does not show lists that were never read as empty ones.
      loadedFor.current = clientId;
      setItc04Refresh((n) => n + 1);
    } catch {
      if (mine !== latestRead.current) return;
      // A failed read, first or later, is answered with the could-not-be-loaded box; "Try again" is then a first read again and blocks with "Loading…" until it answers.
      loadedFor.current = null;
      setLoadFailed(true);
    } finally {
      if (mine === latestRead.current) setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load]);

  /** Every challan whose s.143 or s.31(7) period has run out and whose goods
   *  are not back. This is the figure the whole feature exists for: nothing in
   *  a ledger shows it, because no journal was ever posted. */
  const overdue = useMemo(
    () => challans.filter((c) => c.clock?.overdue === true && !c.received_back_on),
    [challans]);

  /** Challans whose clock cannot be run because the kind of goods was never
   *  recorded. NOT counted as safe — s.143's periods differ by a factor of
   *  three and the module refuses to pick one. */
  const undecided = useMemo(
    () => challans.filter((c) => (c.clock?.gaps || []).length > 0), [challans]);

  const buildLines = () => lines
    .filter((l) => l.description.trim())
    .map((l) => ({
      description: l.description.trim(),
      hsn_sac: l.hsn_sac.trim() || null,
      quantity: parseQuantity(l.quantity) ?? 1,
      unit: l.unit.trim() || null,
      rate_paise: paiseFromRupeeInput(l.rate) ?? 0,
      gst_rate_percent: gstPercentOf(l.gst_rate_percent) ?? 0,               // `save` refuses a line whose rate is not said
      service_catalogue_id: l.service_catalogue_id,
      is_service: l.is_service,
      ...(tab === "challans" && form.order_id && l.order_line_id ? { order_line_id: l.order_line_id } : {}),
    }));

  async function save() {
    if (dates.first) { dates.refuseWith(setMsg, (text) => ({ type: "err" as const, text })); return; }
    // A line whose quantity or rate is typed and cannot be read was saved as a quantity of 1 or a rate of nothing (POST-A-569): it is refused
    // and named instead. So is one left blank: a blank quantity was saved as 1, a blank price as nothing and a blank GST rate as no tax (POST-A-998).
    const unreadable = unreadableBoxesSentence(lines.flatMap((l, i): TypedBox[] => (l.description.trim()
      ? [[`Line ${i + 1} quantity`, l.quantity, "quantity"], [`Line ${i + 1} rate`, l.rate]] : [])));
    if (unreadable) { setMsg({ type: "err", text: unreadable }); return; }
    if (tab === "challans" && !form.reason) { setMsg({ type: "err", text: "Say why the goods are moving: what the challan owes follows from it." }); return; }
    const notSaid = linesNotSaid(lines, { priced: true, taxed: tab !== "challans" || challanBearsARate(vocab, form.reason) });
    if (notSaid) { setMsg({ type: "err", text: notSaid }); return; }
    // A price including GST the server has not worked back is not a rate: nothing is saved on a guess (POST-A-587).
    const waiting = inclusive.unresolved();
    if (waiting.length) {
      setMsg({ type: "err", text: `The price including GST on line ${waiting.join(", ")} has not been worked back to a rate before GST yet. Wait for it, or correct what it says under the price.` });
      return;
    }
    const body = buildLines();
    if (!body.length) {
      setMsg({ type: "err", text: "Add at least one line." });
      return;
    }
    setSaving(true);
    setMsg(null);
    try {
      let res;
      if (tab === "quotations") {
        res = await api.salesCycle.createQuotation({
          client_id: clientId, customer_id: form.customer_id,
          kind: form.kind, document_no: form.document_no,
          document_date: form.document_date,
          valid_until: form.valid_until || null,
          is_inter_state: heads.said,
          notes: form.notes || null, lines: body,
        });
      } else if (tab === "orders") {
        res = await api.salesCycle.createOrder({
          client_id: clientId, customer_id: form.customer_id,
          document_no: form.document_no, document_date: form.document_date,
          customer_po_no: form.customer_po_no || null,
          expected_delivery_date: form.expected_delivery_date || null,
          is_inter_state: heads.said,
          notes: form.notes || null, lines: body,
        });
      } else {
        res = await api.salesCycle.createChallan({
          client_id: clientId,
          customer_id: form.customer_id || null,
          document_no: form.document_no, document_date: form.document_date,
          reason: form.reason,
          order_id: form.order_id || null,
          goods_kind: form.reason === "job_work" && form.goods_kind
            ? form.goods_kind : null,
          consignee_name: form.consignee_name || null,
          consignee_gstin: form.consignee_gstin || null,
          consignee_address: form.consignee_address || null,
          transporter_name: form.transporter_name || null,
          vehicle_no: form.vehicle_no || null,
          is_inter_state: heads.said,
          place_of_supply: heads.isInterstate && form.place_of_supply ? form.place_of_supply : null,
          notes: form.notes || null, lines: body,
        });
      }
      if (!res.success) {
        setMsg({ type: "err", text: res.error || "That was refused." });
        return;
      }
      setShowForm(false);
      heads.pick(null);
      setLines([blankLine()]);
      setAmountsAre("excluding");
      setForm((f) => ({ ...f, order_id: "" }));
      setOrderPick(null);
      setMsg({ type: "ok", text: "Saved." });
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Failed." });
    } finally {
      setSaving(false);
    }
  }

  async function markBack(challan: DeliveryChallan) {
    // Recording goods back stops the s.143 clock for the whole challan, so it is a button the person presses on a date they can read, and
    // not the act of picking a date (the box used to write the moment a date was chosen, and a half-typed one was a write).
    // A new press begins, so what the last one was answered with is no longer true; a sentence about THE BOX is derived from it (`backProblem`) and said
    // through the latch, and is not copied into the answer, where it would stay after the date is right.
    setBackAnswer(null);
    setBackTried(challan.id);
    if (backDates.problems[`back-${challan.id}`] || !(backOn[challan.id] ?? "")) { backRefusal.refuse(); return; }
    const on = backOn[challan.id] ?? "";
    // A refusal arrives as a thrown sentence (the API answers it with an error status), and it used to escape here unshown: the person pressed
    // the box, nothing happened and nothing said why. `save()` above has always caught it; this did not. It is said beside the button, in the block
    // the button is in: the page's message line is above the whole tab, out of sight of a long list of challans.
    try {
      const res = await api.salesCycle.updateChallan(challan.id, clientId,
        { received_back_on: on });
      if (!res.success) {
        setBackAnswer({ id: challan.id, text: res.error || "That was refused." });
        return;
      }
    } catch (e) {
      setBackAnswer({ id: challan.id, text: e instanceof Error ? e.message : "That was refused." });
      return;
    }
    setBackOn((prev) => {
      const next = { ...prev };
      delete next[challan.id];
      return next;
    });
    setBackTried(null);
    backRefusal.clear();
    await load();
  }

  /** Issue a draft challan: the goods leave on it (POST-A-398). The server asks what a challan must hold when it leaves (goods on it, a date that has come, Rule 55(1)'s particulars, what a job-work
   *  challan sends) and answers a refusal in a sentence, which is said beside the button. This screen decides none of it. */
  async function issue(challan: DeliveryChallan) {
    setIssueAnswer(null);
    try {
      const res = await api.salesCycle.issueChallan(challan.id, clientId);
      if (!res.success) {
        setIssueAnswer({ id: challan.id, text: res.error || "That was refused." });
        return;
      }
    } catch (e) {
      setIssueAnswer({ id: challan.id, text: e instanceof Error ? e.message : "That was refused." });
      return;
    }
    setMsg({ type: "ok", text: `Challan ${challan.document_no} issued.` });
    await load();
    // The open detail is the draft's; read it again so it shows the challan as issued. If that read fails the list already shows the new status, so the stale detail is closed. Only the detail of THIS
    // challan is replaced: the person may have opened another while the press was answered, and that one is not written over (nor one they closed opened again).
    await reopen(challan.id);
  }

  /** Read the open detail again (after a correction or an issue), replacing it only if it is still the same challan's. If that read fails the stale detail is closed rather than left standing. */
  async function reopen(challanId: string) {
    const fresh = await api.salesCycle.challan(challanId, clientId).then(
      (r) => (r.success && r.data ? objectWithLists<ChallanParticulars>(r.data, "copies", "missing", "particulars", "lines") : null),
      () => null);
    setDetail((open) => (open && open.challan?.id === challanId ? fresh : open));
  }

  /** A sales order was confirmed, closed, opened again or cancelled: the list and what is open on it are read again. */
  async function orderMoved(orderId: string) {
    const mine = ++positionRun.current;
    const [, answer] = await Promise.all([load(), api.salesCycle.orderPosition(orderId, clientId)]);
    if (mine === positionRun.current && answer.success) setPosition(objectWithLists<OrderPosition>(answer.data, "gaps", "lines", "moves"));
  }

  /** A correction was taken by the server (POST-A-417): the lists and the open detail are read again, so the draft shows what it now holds and what is still to be recorded. */
  async function corrected(challanId: string, said = "The draft was corrected.") {
    setCorrecting(false);
    setMsg({ type: "ok", text: said });
    await load();
    await reopen(challanId);
  }

  /** The job worker's State was taken by the server (POST-A-423): the lists and the open detail are read again. It leaves the draft correction form alone, because the person may have opened another draft
   *  and be typing in it by the time this save has finished. */
  async function stateRecorded(challanId: string) {
    setMsg({ type: "ok", text: "The job worker's State was recorded." });
    await load();
    await reopen(challanId);
  }

  /** Cancel a draft challan (POST-A-417): a draft whose goods did not leave keeps its number and is cancelled, not deleted. Asked first, in the shared dialog, because it cannot be undone; the server's
   *  status table decides whether it may be (a refusal is its sentence, said beside the button). This screen decides none of it. */
  async function cancelDraft(challan: DeliveryChallan) {
    setCancelAnswer(null);
    const ok = await confirmDialog({
      title: `Cancel draft ${challan.document_no}?`,
      message: `Challan ${challan.document_no} keeps its number and is not a document the goods left on. A cancelled challan cannot be issued and its status cannot change again; this cannot be undone.`,
      confirmLabel: "Cancel the draft",
      cancelLabel: "Keep it",
      danger: true,
    });
    if (!ok) return;
    try {
      const res = await api.salesCycle.cancelChallan(challan.id, clientId);
      if (!res.success) {
        setCancelAnswer({ id: challan.id, text: res.error || "That was refused." });
        return;
      }
    } catch (e) {
      setCancelAnswer({ id: challan.id, text: e instanceof Error ? e.message : "That was refused." });
      return;
    }
    setMsg({ type: "ok", text: `Challan ${challan.document_no} cancelled.` });
    setDetail((open) => (open && open.challan?.id === challan.id ? null : open));
    await load();
  }

  const quotationList = useList(quotations, {
    kind: (q) => q.title || q.kind, number: (q) => q.document_no, dated: (q) => q.document_date, until: (q) => q.valid_until, status: (q) => q.status, total: (q) => q.total_paise,
  });
  const orderList = useList(orders, {
    number: (o) => o.document_no, dated: (o) => o.document_date, po: (o) => o.customer_po_no, expected: (o) => o.expected_delivery_date, status: (o) => o.status, total: (o) => o.total_paise,
  });
  const challanList = useList(challans, {
    number: (c) => c.document_no, dated: (c) => c.document_date, why: (c) => c.reason_label || c.reason, due: (c) => c.clock?.due_back_by, status: (c) => (c.received_back_on ? "back" : c.status), value: (c) => c.total_paise,
  });
  if (loading) {
    return <LoadingRegion label="Loading the sales cycle" className="p-4 sm:p-6"><SkeletonText lines={4} /></LoadingRegion>;
  }
  if (loadFailed) {
    return (
      <div className="p-4 sm:p-6">
        <div className="rounded border border-state-problem-border bg-state-problem-surface p-4 text-sm text-state-problem">
          The sales cycle could not be loaded.{" "}
          <button onClick={() => void load()} className="underline">Try again</button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 p-1">
      {/* Nothing here is a tax invoice, and the server says so once. */}
      {vocab && (
        <div className="flex items-start gap-2 rounded border border-ps-border bg-ps-muted p-3 text-sm text-ps-body">
          <Info size={16} className="mt-0.5 shrink-0" />
          <span>{vocab.not_a_tax_invoice}</span>
        </div>
      )}

      {overdue.length > 0 && (
        <div className="rounded border border-state-problem bg-state-problem-surface p-3 text-sm text-state-problem">
          <div className="flex items-center gap-2 font-medium">
            <AlertTriangle size={16} />
            {overdue.length} challan{overdue.length === 1 ? "" : "s"} past the
            statutory period with the goods not back
          </div>
          <ul className="mt-2 space-y-1">
            {overdue.map((c) => (
              <li key={c.id}>
                <span className="font-mono">{c.document_no}</span> — due back{" "}
                {c.clock.due_back_by}. {c.clock.consequence}
              </li>
            ))}
          </ul>
        </div>
      )}

      {undecided.length > 0 && (
        <div className="rounded border border-state-attention-border bg-state-attention-surface p-3 text-sm text-state-attention">
          <div className="flex items-center gap-2 font-medium">
            <Clock size={16} />
            {undecided.length} challan{undecided.length === 1 ? "" : "s"} cannot
            be timed yet
          </div>
          <ul className="mt-2 space-y-1">
            {undecided.map((c) => (
              <li key={c.id}>
                <span className="font-mono">{c.document_no}</span> —{" "}
                {c.clock.gaps.join(" ")}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {([
          ["quotations", "Quotations & Proforma", FileText],
          ["orders", "Sales Orders", FileText],
          ["challans", "Delivery Challans", Truck],
        ] as const).map(([id, label, Icon]) => (
          <button
            key={id}
            onClick={() => { setTab(id); setShowForm(false); setDetail(null); setIssueAnswer(null); setCancelAnswer(null); setCorrecting(false); setBackTried(null); setBackAnswer(null); backRefusal.clear(); }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm ${
              tab === id ? "bg-brand text-white" : "bg-ps-muted text-ps-body"
            }`}
          >
            <Icon size={14} /> {label}
          </button>
        ))}
        <button
          onClick={() => setShowForm((v) => !v)}
          className="ml-auto flex items-center gap-1.5 rounded-md bg-gold px-3 py-1.5 text-sm text-brand-dark"
        >
          <Plus size={14} /> New
        </button>
      </div>

      {msg && (
        <div role={msg.type === "ok" ? "status" : "alert"} className={`rounded p-2 text-sm ${
          msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"
        }`}>{msg.text}</div>
      )}

      {showForm && vocab && (
        <div className="rounded border border-ps-border bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold">
              New {tab === "quotations" ? "quotation or proforma"
                : tab === "orders" ? "sales order" : "delivery challan"}
            </h3>
            <button aria-label="Close the form" onClick={() => setShowForm(false)}><X size={16} /></button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {tab === "quotations" && (
              <label className="text-sm">
                <span className="mb-1 block text-ps-label">Document</span>
                <Select
                  value={form.kind}
                  onChange={(e) => setForm({ ...form, kind: e.target.value })}
                  className="pl-2 py-1.5"
                >
                  {vocab.quote_kinds.map((k) => (
                    <option key={k.value} value={k.value}>{k.label}</option>
                  ))}
                </Select>
              </label>
            )}

            {tab === "challans" && (
              <label className="text-sm sm:col-span-2">
                <span className="mb-1 block text-ps-label">
                  Why the goods are moving (CGST Rule 55)
                </span>
                <Select
                  value={form.reason}
                  onChange={(e) => {
                    const reason = e.target.value;
                    setForm((f) => ({ ...f, reason }));
                    // An order chosen for another reason is not sent with this one: the server says which movements can deliver one.
                    if (form.order_id && !canDeliverAnOrder(vocab, reason)) pickOrder("");
                  }}
                  className="pl-2 py-1.5"
                >
                  <option value="">Choose</option>
                  {vocab.challan_reasons.map((r) => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </Select>
              </label>
            )}

            {tab === "challans" && form.reason === "job_work" && (
              <label className="text-sm">
                <span className="mb-1 block text-ps-label">
                  What is being sent (CGST s.143)
                </span>
                <Select
                  value={form.goods_kind}
                  onChange={(e) => setForm({ ...form, goods_kind: e.target.value })}
                  className="pl-2 py-1.5"
                >
                  <option value="">Not recorded</option>
                  {vocab.goods_kinds.map((g) => (
                    <option key={g.value} value={g.value}>{g.label}</option>
                  ))}
                </Select>
              </label>
            )}

            <label className="text-sm">
              <span className="mb-1 block text-ps-label">
                {tab === "challans" ? "Consignee (customer)" : "Customer"}
              </span>
              <Select
                value={form.customer_id}
                onChange={(e) => setForm({ ...form, customer_id: e.target.value })}
                className="pl-2 py-1.5"
              >
                <option value="">Select…</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name || c.customer_name || c.id}
                  </option>
                ))}
              </Select>
            </label>

            {tab === "challans" && canDeliverAnOrder(vocab, form.reason) && (
              <label className="text-sm">
                <span className="mb-1 block text-ps-label">Against a sales order (optional)</span>
                <Select
                  value={form.order_id}
                  onChange={(e) => pickOrder(e.target.value)}
                  className="pl-2 py-1.5"
                >
                  <option value="">Not against an order</option>
                  {openOrders.map((o) => (
                    <option key={o.id} value={o.id}>{o.document_no}</option>
                  ))}
                </Select>
                {orderPickProblem && <span role="alert" className="mt-1 block text-xs text-state-problem">{orderPickProblem}</span>}
              </label>
            )}

            <label className="text-sm">
              <span className="mb-1 block text-ps-label">Number</span>
              <Input
                value={form.document_no}
                onChange={(e) => setForm({ ...form, document_no: e.target.value })}
                placeholder="QT/2026-27/0001"
                className="px-2 py-1.5"
              />
            </label>

            <label className="text-sm">
              <span className="mb-1 block text-ps-label">Date</span>
              <DateInput
                id="sc-date"
                value={form.document_date}
                onChange={(v) => setForm({ ...form, document_date: v })}
                onStateChange={dates.watch("document_date", "Date")}
                className="px-2 py-1.5"
              />
            </label>

            {tab === "quotations" && (
              <label className="text-sm">
                <span className="mb-1 block text-ps-label">Valid until</span>
                <DateInput
                  id="sc-valid-until"
                  anchor={form.document_date || null} notBefore={form.document_date || null}
                  value={form.valid_until}
                  onChange={(v) => setForm({ ...form, valid_until: v })}
                  onStateChange={dates.watch("valid_until", "Valid until")}
                  className="px-2 py-1.5"
                />
              </label>
            )}

            {tab === "orders" && (
              <>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">
                    Customer&apos;s PO number
                  </span>
                  <Input
                    value={form.customer_po_no}
                    onChange={(e) => setForm({ ...form, customer_po_no: e.target.value })}
                    className="px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Expected delivery</span>
                  <DateInput
                    id="sc-expected-delivery"
                    anchor={form.document_date || null} notBefore={form.document_date || null}
                    value={form.expected_delivery_date}
                    onChange={(v) => setForm({ ...form, expected_delivery_date: v })}
                    onStateChange={dates.watch("expected_delivery_date", "Expected delivery")}
                    className="px-2 py-1.5"
                  />
                </label>
              </>
            )}

            {tab === "challans" && (
              <>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Consignee name</span>
                  <Input
                    value={form.consignee_name}
                    onChange={(e) => setForm({ ...form, consignee_name: e.target.value })}
                    className="px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">
                    Consignee GSTIN (if registered)
                  </span>
                  <Input
                    value={form.consignee_gstin}
                    onChange={(e) => setForm({ ...form, consignee_gstin: e.target.value })}
                    className="font-mono px-2 py-1.5"
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  <span className="mb-1 block text-ps-label">Consignee address</span>
                  <Input
                    value={form.consignee_address}
                    onChange={(e) => setForm({ ...form, consignee_address: e.target.value })}
                    className="px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Transporter</span>
                  <Input
                    value={form.transporter_name}
                    onChange={(e) => setForm({ ...form, transporter_name: e.target.value })}
                    className="px-2 py-1.5"
                  />
                </label>
                <label className="text-sm">
                  <span className="mb-1 block text-ps-label">Vehicle number</span>
                  <Input
                    value={form.vehicle_no}
                    onChange={(e) => setForm({ ...form, vehicle_no: e.target.value })}
                    className="px-2 py-1.5"
                  />
                </label>
              </>
            )}

            <TaxHeadsChoice heads={heads} movement={tab === "challans"} />

            {tab === "challans" && heads.isInterstate && (
              <div className="text-sm">
                <span className="mb-1 block text-ps-label">Place of supply (CGST Rule 55(1)(viii))</span>
                <StateLookup placeOfSupply value={form.place_of_supply} onChange={(code) => setForm({ ...form, place_of_supply: code })}
                  placeholder="— Select —" ariaLabel="Place of supply" clearable />
              </div>
            )}
          </div>

          <div className="mt-4">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium text-ps-body">Lines</span>
              <AmountsAreSwitch id="sales-cycle-amounts-are" value={amountsAre} onChange={setAmountsAre} />
            </div>
            {inclusiveOn && <AmountsAreNote />}
            <div className="space-y-2">
              {lines.map((l, i) => (
                <div key={l._k} className="grid gap-2 sm:grid-cols-7">
                  <ServiceCataloguePicker
                    clientId={clientId}
                    value={l.product}
                    onPick={(item) => {
                      const filled = serviceToLine(item);
                      const next = [...lines];
                      next[i] = {
                        ...l, description: filled.description || item.name, hsn_sac: filled.hsn_sac, rate: filled.rate,
                        gst_rate_percent: filled.gst_rate === null ? "" : String(filled.gst_rate), unit: filled.unit || l.unit,
                        service_catalogue_id: item.id, is_service: item.kind ? item.kind === "service" : null, product: item,
                      };
                      setLines(next);
                      setPriceNotice(null);
                      if (!form.customer_id) return;
                      void priceListRate(clientId, form.customer_id, item.id).then(({ rate, note }) => {
                        if (rate !== null) setLines((prev) => prev.map((x) => (x._k === l._k && x.service_catalogue_id === item.id && x.rate === filled.rate ? { ...x, rate } : x)));
                        setPriceNotice(note);
                      });
                    }}
                    ariaLabel={`Line ${i + 1} product or service`}
                  />
                  <Input aria-label={`Line ${i + 1} description`}
                    value={l.description}
                    placeholder="Description"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, description: e.target.value };
                      setLines(next);
                    }}
                    className="sm:col-span-2 px-2 py-1.5 w-auto"
                  />
                  <Input aria-label={`Line ${i + 1} HSN or SAC code`}
                    value={l.hsn_sac}
                    placeholder="HSN"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, hsn_sac: e.target.value };
                      setLines(next);
                    }}
                    className="font-mono px-2 py-1.5 w-auto"
                  />
                  <Input aria-label={`Line ${i + 1} quantity`}
                    value={l.quantity}
                    placeholder="Qty"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, quantity: e.target.value };
                      setLines(next);
                    }}
                    className="px-2 py-1.5 w-auto"
                  />
                  {inclusiveOn && gstPercentOf(l.gst_rate_percent) !== null ? (
                    <InclusivePriceCell lineNumber={i + 1} typed={inclusive.typed[l._k] ?? ""} state={inclusive.states[l._k]}
                      rateText={l.rate} onType={(t) => inclusive.type(l._k, t)} />
                  ) : (
                  <Input aria-label={`Line ${i + 1} rate (₹)`}
                    value={l.rate}
                    placeholder="Rate ₹"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, rate: e.target.value };
                      setLines(next);
                    }}
                    className="px-2 py-1.5 w-auto"
                  />
                  )}
                  <Input aria-label={`Line ${i + 1} GST rate (%)`}
                    value={l.gst_rate_percent}
                    placeholder="GST %"
                    onChange={(e) => {
                      const next = [...lines];
                      next[i] = { ...l, gst_rate_percent: e.target.value };
                      setLines(next);
                    }}
                    className="px-2 py-1.5 w-auto"
                  />
                  {tab === "challans" && orderPick && (
                    <Select aria-label={`Line ${i + 1} order line`}
                      value={l.order_line_id ?? ""}
                      onChange={(e) => {
                        const next = [...lines];
                        next[i] = { ...l, order_line_id: e.target.value || null };
                        setLines(next);
                      }}
                      className="sm:col-span-2 pl-2 py-1.5 w-auto"
                    >
                      <option value="">Not an order line</option>
                      {orderPick.lines.map((ol) => (
                        <option key={ol.order_line_id} value={ol.order_line_id}>
                          {ol.description} — {ol.undelivered_qty} undelivered
                        </option>
                      ))}
                    </Select>
                  )}
                </div>
              ))}
            </div>
            <button
              onClick={() => setLines([...lines, blankLine()])}
              className="mt-2 text-sm text-link"
            >
              + Add line
            </button>
            {priceNotice && <p className="mt-1 text-xs text-ps-label" role="status">{priceNotice}</p>}
          </div>

          {tab === "challans"
            && vocab.challan_reasons.find((r) => r.value === form.reason)
              ?.is_a_supply === false && (
            <p className="mt-3 text-xs text-ps-label">
              {vocab.no_tax_on_a_non_supply}
              {form.reason === "job_work" && vocab.job_work_keeps_the_rate ? ` ${vocab.job_work_keeps_the_rate}` : ""}
            </p>
          )}

          {tab === "challans" && (
            <p className="mt-3 text-xs text-ps-label">
              CGST Rule 55(1) asks for the HSN code of every line, the consignee and, for an inter-State movement, the place of supply. A job-work challan also says what it sends, because the period under
              s.143 depends on it. A challan is saved as a draft and issued when its goods leave; a draft saved without one of these is corrected from its panel (open it from the list) before it is issued.
            </p>
          )}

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

      {tab === "quotations" && (
        <CycleTable
          list={quotationList}
          label="Search the quotations"
          head={[["Kind", "kind"], ["Number", "number"], ["Date", "dated"], ["Valid until", "until"], ["Status", "status"], ["Total", "total"], "Papers"]}
          rows={quotationList.rows.map((q) => [
            q.title || q.kind,
            q.document_no,
            formatDate(q.document_date),
            q.is_expired === true
              ? `${formatDate(q.valid_until)} (expired)`
              : formatDate(q.valid_until),
            q.status,
            rupees(q.total_paise),
            <PapersButton key="papers" kind="quotation" recordId={q.id} label={q.document_no} />,
          ])}
          empty="No quotations or proforma invoices yet."
          onRow={(i) => setOpenQuote(quotationList.rows[i].id)}
        />
      )}
      {tab === "quotations" && quoteOpen && (
        <QuotationPanel clientId={clientId} quotation={quoteOpen} canWrite={can("invoice", "write")} onClose={() => setOpenQuote(null)} onChanged={load} />
      )}

      {tab === "orders" && (
        <div className="space-y-3">
          <CycleTable
            list={orderList}
            label="Search the sales orders"
            head={[["Number", "number"], ["Date", "dated"], ["Customer PO", "po"], ["Expected", "expected"], ["Status", "status"], ["Total", "total"], "Papers"]}
            rows={orderList.rows.map((o) => [
              o.document_no, formatDate(o.document_date), o.customer_po_no || "—",
              formatDate(o.expected_delivery_date), o.status, rupees(o.total_paise),
              <PapersButton key="papers" kind="sales-order" recordId={o.id} label={o.document_no} />,
            ])}
            empty="No sales orders yet."
            onRow={(i) => {
              forgetTheSeed();
              const mine = ++positionRun.current;
              void api.salesCycle.orderPosition(orderList.rows[i].id, clientId)
                .then((r) => {
                  if (mine !== positionRun.current) return;
                  if (r.success && r.data) setPosition(objectWithLists<OrderPosition>(r.data, "gaps", "lines", "moves"));
                });
            }}
          />
          {position && (
            <div className="rounded border border-ps-border bg-white p-4">
              <div className="mb-2 flex items-center justify-between">
                <h4 className="text-sm font-semibold">What is still open</h4>
                <button aria-label="Close" onClick={() => { positionRun.current += 1; setPosition(null); forgetTheSeed(); }}><X size={14} /></button>
              </div>
              <CycleTable
                head={["Line", "Ordered", "Delivered", "Undelivered", "Invoiced", "Unbilled"]}
                rows={position.lines.map((l) => [
                  l.description, l.ordered_qty, l.delivered_qty,
                  l.undelivered_qty, l.invoiced_qty, l.unbilled_qty,
                ])}
                empty="This order has no lines."
              />
              {position.gaps.map((g) => (
                <p key={g} className="mt-2 text-xs text-state-attention">{g}</p>
              ))}
              {position.order && can("invoice", "write") && (
                <SalesOrderMoves clientId={clientId} orderId={position.order.id} moves={position.moves} onMoved={() => orderMoved(position.order!.id)} />
              )}
              {position.order && position.lines.some((l) => l.unbilled_qty !== "0.000") && (
                <div className="mt-3 space-y-2">
                  <button
                    type="button"
                    data-testid="raise-invoice-from-order"
                    disabled={seeding}
                    className="rounded border border-ps-border px-3 py-1.5 text-xs font-medium text-ps-ink hover:bg-ps-muted disabled:opacity-50"
                    onClick={() => {
                      const order = position.order;
                      if (!order || seedBusy.current) return;
                      seedBusy.current = true;
                      const mine = ++seedRun.current;
                      setSeeding(true);
                      setSeedNotes(null);
                      setSeedProblem(null);
                      void api.salesCycle.orderInvoiceSeed(order.id, clientId).then((r) => {
                        if (mine !== seedRun.current) return;
                        if (!r.success || !r.data) {
                          setSeedProblem(r.error || "The invoice could not be prepared from this order.");
                          return;
                        }
                        const answer = objectWithLists<OrderInvoiceSeed>(r.data, "notes");
                        const seed = answer ? objectWithLists<OrderInvoiceSeed["seed"]>(answer.seed, "lines") : null;
                        const detail = answer && seed ? invoiceDetailFromOrderSeed({ ...answer, seed }) : null;
                        if (!answer || !detail) {
                          setSeedProblem("The answer about this order could not be read, so no invoice was prepared from it.");
                          return;
                        }
                        const go = () => {
                          writeDuplicateSeed(detail, { keepOrderLinks: true });
                          router.push(newInvoiceHref(clientId));
                        };
                        if (answer.notes.length > 0) setSeedNotes({ notes: answer.notes, go });
                        else go();
                      }).catch((e: unknown) => {
                        if (mine !== seedRun.current) return;
                        setSeedProblem(e instanceof Error && e.message ? e.message : "The invoice could not be prepared from this order.");
                      }).finally(() => {
                        if (mine !== seedRun.current) return;
                        seedBusy.current = false;
                        setSeeding(false);
                      });
                    }}
                  >
                    {seeding ? "Preparing…" : "Raise an invoice for what is unbilled"}
                  </button>
                  {seedProblem && <p className="text-xs text-state-problem" role="alert">{seedProblem}</p>}
                  {seedNotes && (
                    <div className="rounded border border-ps-border bg-ps-muted p-3" data-testid="order-invoice-notes">
                      <p className="text-xs font-semibold text-ps-ink">Read before the invoice opens</p>
                      <ul className="mt-1 list-disc space-y-1 pl-4">
                        {seedNotes.notes.map((n, k) => <li key={`${k}:${n}`} className="text-xs text-ps-body">{n}</li>)}
                      </ul>
                      <button
                        type="button"
                        className="mt-2 rounded border border-ps-border bg-white px-3 py-1.5 text-xs font-medium text-ps-ink hover:bg-ps-muted"
                        onClick={seedNotes.go}
                      >
                        Open the invoice
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "challans" && (
        <div className="space-y-3">
          <CycleTable
            list={challanList}
            label="Search the delivery challans"
            head={[["Number", "number"], ["Date", "dated"], ["Why", "why"], ["Due back", "due"], ["Status", "status"], ["Value", "value"]]}
            rows={challanList.rows.map((c) => [
              c.document_no,
              formatDate(c.document_date),
              c.reason_label || c.reason,
              c.clock?.due_back_by
                ? `${formatDate(c.clock.due_back_by)}${c.clock.overdue ? " — OVERDUE" : ""}`
                : "—",
              c.received_back_on ? `back ${formatDate(c.received_back_on)}` : c.status,
              rupees(c.total_paise),
            ])}
            empty="No delivery challans yet."
            onRow={(i) => {
              setIssueAnswer(null);       // an answer to an earlier press is not the answer to a challan opened now
              setCancelAnswer(null);
              setCorrecting(false);
              void api.salesCycle.challan(challanList.rows[i].id, clientId)
                .then((r) => { if (r.success && r.data) setDetail(objectWithLists<ChallanParticulars>(r.data, "copies", "missing", "particulars", "lines")); });
            }}
          />

          {challans.some((c) => c.status === "draft") && (
            <p className="text-xs text-ps-label">
              {challans.filter((c) => c.status === "draft").length} in draft. A draft is not recorded as issued: no period runs on it here and it is not on FORM GST ITC-04. If the goods on a
              draft have left, open it and issue it.
            </p>
          )}

          {challans.some(owesItsBackDay) && (
            <div className="rounded border border-ps-border bg-white p-4">
              <h4 className="mb-1 text-sm font-semibold">
                Mark a whole challan back at once
              </h4>
              <p className="mb-2 text-xs text-ps-label">
                This records the day the goods on the whole challan came back. Where a
                period is running on the challan it stops that period for every line, and
                the FORM GST ITC-04 statement lists the goods against that day.
                Goods that come back in lots are recorded lot by lot under ITC-04 below,
                which keeps what is still outstanding.
              </p>
              <div className="space-y-2">
                {challans.filter(owesItsBackDay)
                  .map((c) => (
                    <div key={c.id} className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-mono">{c.document_no}</span>
                      <DateInput
                        aria-label={`Date the goods came back, challan ${c.document_no}`}
                        value={backOn[c.id] ?? ""}
                        onChange={(v) => setBackOn((prev) => ({ ...prev, [c.id]: v }))}
                        onStateChange={backDates.watch(`back-${c.id}`, `Date back, ${c.document_no}`, { afterMax: true })}
                        anchor={c.document_date}
                        notBefore={c.document_date}
                        notAfter={todayIstISO()}
                        className="px-2 py-1 w-auto"
                      />
                      <Button variant="plain" size="none"
                        onClick={() => markBack(c)}
                        className="rounded bg-gold px-3 py-1 text-xs text-brand-dark disabled:opacity-50"
                      >
                        Record goods back
                      </Button>
                      {/* In the row of the challan it is about, beside its button. The newest answer is shown: the server's answer to a press clears with the next press, so one that is here came after the date's sentence. */}
                      {backSaid(c) && <p role="alert" className="basis-full text-xs text-state-problem">{backSaid(c)}</p>}
                    </div>
                  ))}
              </div>
            </div>
          )}

          {correcting && vocab && detail?.challan && detail.challan.status === "draft" && (
            <DraftChallanEditor detail={detail} clientId={clientId} goodsKinds={vocab.goods_kinds}
              onSaved={corrected} onClose={() => setCorrecting(false)} />
          )}

          {detail && (
            <div className="rounded border border-ps-border bg-white p-4">
              <div className="mb-2 flex items-center justify-between">
                <h4 className="text-sm font-semibold">
                  {detail.rule} — {detail.reason_label}
                </h4>
                <button aria-label="Close the challan" onClick={() => { setDetail(null); setIssueAnswer(null); setCancelAnswer(null); setCorrecting(false); }}><X size={14} /></button>
              </div>
              {detail.challan && detail.challan.status === "draft" && (
                <div className="mb-3 rounded border border-ps-border bg-ps-muted p-3 text-sm">
                  <div className="font-medium text-ps-ink">Challan {detail.challan.document_no} is a draft</div>
                  <p className="mt-1 text-xs text-ps-body">
                    A draft is not recorded as issued. Issuing records that the goods left on {formatDate(detail.challan.document_date)}, the challan&apos;s date: any period under the Act is run from that day, a job-work
                    challan is listed on FORM GST ITC-04, and goods can be recorded as back on it only once it is issued. Nothing is sent to any portal.
                  </p>
                  {detail.clock.consequence && <p className="mt-1 text-xs text-ps-body">{detail.clock.consequence}</p>}
                  {detail.missing.length > 0 && (
                    <p className="mt-1 text-xs text-state-attention">
                      Rule 55(1) asks for what is listed under &ldquo;Still to be recorded&rdquo; below, and the server will not issue the challan without it. Correct draft records the consignee, what a job-work challan sends, the place of supply and the HSN code of each line; the consigner is the client&apos;s own details, read from the client&apos;s profile.
                    </p>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <Button variant="plain" size="none" onClick={() => issue(detail.challan as DeliveryChallan)}
                      className="rounded bg-gold px-3 py-1 text-xs text-brand-dark disabled:opacity-50">
                      Issue challan
                    </Button>
                    <Button variant="plain" size="none" onClick={() => setCorrecting(true)}
                      className="rounded border border-ps-border px-3 py-1 text-xs">
                      Correct draft
                    </Button>
                    <Button variant="plain" size="none" onClick={() => cancelDraft(detail.challan as DeliveryChallan)}
                      className="rounded border border-state-problem-border px-3 py-1 text-xs text-state-problem">
                      Cancel draft
                    </Button>
                  </div>
                  {issueAnswer && issueAnswer.id === detail.challan.id && (
                    <p role="alert" className="mt-2 text-xs text-state-problem">{issueAnswer.text}</p>
                  )}
                  {cancelAnswer && cancelAnswer.id === detail.challan.id && (
                    <p role="alert" className="mt-2 text-xs text-state-problem">{cancelAnswer.text}</p>
                  )}
                </div>
              )}
              {detail.challan && (detail.challan.status === "issued" || detail.challan.status === "received_back") && (
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <PaperPdfButton label="PDF, three copies" save={() => api.salesCycle.challanPdf((detail.challan as DeliveryChallan).id, clientId)} />
                  <span className="text-xs text-ps-label">For the consignee, the transporter and the client&apos;s file. A copy travels with the goods.</span>
                </div>
              )}
              {detail.challan && jobWorkerHasNoGstin(detail.challan) && (
                <JobWorkerStateBox key={detail.challan.id} challan={detail.challan} clientId={clientId} onSaved={stateRecorded} />
              )}
              <CycleTable
                head={["Clause", "Particular", "On the document"]}
                rows={detail.particulars.map((p) => [
                  p.clause,
                  p.required ? p.label : `${p.label} (not required here)`,
                  p.value || "—",
                ])}
                empty=""
              />
              {detail.missing.length > 0 && (
                <div className="mt-3 rounded border border-state-attention-border bg-state-attention-surface p-3 text-sm text-state-attention">
                  <div className="font-medium">Still to be recorded</div>
                  <ul className="mt-1 list-disc pl-5">
                    {detail.missing.map((m) => <li key={m}>{m}</li>)}
                  </ul>
                </div>
              )}
              <div className="mt-3 text-xs text-ps-label">
                <div className="font-medium text-ps-body">
                  Three copies (Rule 55(2))
                </div>
                <ul className="mt-1">
                  {detail.copies.map((c) => <li key={c.copy}>{c.legend}</li>)}
                </ul>
              </div>
              {detail.challan && detail.eway && (
                <ChallanEwayBill key={detail.challan.id} clientId={clientId} challan={detail.challan} verdict={detail.eway}
                  hsn={String(detail.lines.find((l) => !l.is_service)?.hsn_sac ?? "")} />
              )}
              {detail.clock.applies && (
                <p className="mt-3 text-xs text-ps-body">{detail.clock.consequence}</p>
              )}
              {detail.rule_55_5.gaps.map((g) => (
                <p key={g} className="mt-2 text-xs text-state-attention">{g}</p>
              ))}
              {detail.clock.statute.includes("s.143") && (
                <p className="mt-2 text-xs text-ps-label">
                  {detail.itc_04.refusal}
                </p>
              )}
            </div>
          )}

          {/* The challan that was opened is above this panel, so the card a row opens (and the Issue challan in it) is next to the list and not under a form that can be a screen long. */}
          <Itc04Panel clientId={clientId} onChanged={() => void load()} refreshToken={itc04Refresh} />
        </div>
      )}
    </div>
  );
}
