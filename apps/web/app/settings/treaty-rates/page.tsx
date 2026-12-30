"use client";

/**
 * The firm's own reading of the DTAA rates it withholds under.
 *
 * WHY A TABLE AND NOT A FIELD ON A VENDOR
 *   A treaty rate is a fact about a COUNTRY and an ARTICLE, not about a
 *   supplier: royalty to Switzerland is the same rate whichever Swiss company
 *   is paid, and the same agreement commonly gives royalty, fees for technical
 *   services, interest and dividends four different rates.
 *
 * WHAT TWO TEXTS SAY IS OFFERED, NEVER RECORDED FOR YOU (POST-C-119): the agreements with two countries are stored and read, so for those
 *   the form shows the article's own rates and conditions and can fill its boxes from them. The CA still saves it.
 *
 * AN ARTICLE WITH TWO RATES takes both, each with what it is for; the supplier's record says which it meets.
 *
 * THIS SHIPS EMPTY AND IS NEVER SEEDED
 *   India has agreements with over ninety countries, their articles differ, MFN
 *   clauses need their own §90(1) notification (AO v. Nestlé SA, 2023), and a
 *   wrong rate too low disallows the whole expenditure under IT Act §40(a)(i)
 *   while too high takes money off a supplier who can only recover it by filing
 *   an Indian return. A CA reads the agreement and records what they read.
 *
 * Zero business logic here (CLAUDE.md): the backend validates every field and
 * owns §90(2), which gives the assessee whichever of this and the Act TOTAL is
 * lower.
 */
import { Button } from "@/components/ui/button";
import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { ChevronLeft, Plus, Trash2, Globe2, X } from "lucide-react";
import { ReadOnlyNotice, useMayChange } from "@/components/settings/ChangePart";
import { api, type TreatyArticleRead, type TreatyRateRow } from "@/lib/api/index";
import { TreatyArticleNote, percentText } from "@/components/tds/TreatyArticleNote";
import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { TableSkeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

const NATURE_LABELS: Record<string, string> = {
  royalty: "Royalty",
  fees_for_technical_services: "Fees for technical services",
  interest: "Interest",
  interest_194lc: "Interest — §194LC concessional",
  dividend: "Dividend",
  ltcg_112: "Long-term capital gains — §112",
  ltcg_112a: "Long-term capital gains — §112A",
  stcg_111a: "Short-term capital gains — §111A",
  business_profits_no_pe: "Business profits — no PE",
  other_sums: "Other sums chargeable",
};

export default function TreatyRatesPage() {
  // Who may record or remove a reading: the pair the server asks for those writes (POST-A-545).
  const mayChange = useMayChange("tds", "write");
  const [rows, setRows] = useState<TreatyRateRow[]>([]);
  const [natures, setNatures] = useState<string[]>([]);
  const [articlesRead, setArticlesRead] = useState<TreatyArticleRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);

  const [country, setCountry] = useState("");
  const [nature, setNature] = useState("");
  const [rate, setRate] = useState("");
  const [noArticle, setNoArticle] = useState(false);
  const [twoRates, setTwoRates] = useState(false);
  const [condition, setCondition] = useState("");
  const [secondRate, setSecondRate] = useState("");
  const [secondCondition, setSecondCondition] = useState("");
  const [articleRef, setArticleRef] = useState("");
  const [notes, setNotes] = useState("");
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = rowBusy || saving;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.treatyRates.list();
      if (res.success && res.data) {
        setRows(res.data.rates ?? []);
        setNatures(res.data.natures ?? []);
        setArticlesRead(res.data.articles_read ?? []);
      } else {
        setMsg({ type: "err", text: res.error ?? "Could not load treaty rates." });
      }
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Could not load treaty rates." });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  function reset() {
    setCountry(""); setNature(""); setRate(""); setNoArticle(false);
    setArticleRef(""); setNotes("");
    setTwoRates(false); setCondition(""); setSecondRate(""); setSecondCondition("");
  }

  const read = articlesRead.find((a) => a.country_code === country.trim().toUpperCase() && a.nature === nature);

  function fillFrom(a: TreatyArticleRead) {
    setNoArticle(a.no_article);
    setRate(a.rate_bps == null ? "" : percentText(a.rate_bps));
    setArticleRef(a.article);
    setTwoRates(a.second_rate_bps != null);
    setCondition(a.rate_condition ?? "");
    setSecondRate(a.second_rate_bps == null ? "" : percentText(a.second_rate_bps));
    setSecondCondition(a.second_rate_condition ?? "");
  }

  async function save() {
    setMsg(null);
    // Read the rate through the exact percentage parser, like every other rate
    // in this app — "10" is 1000 bps and a blank field is genuinely unset.
    let bps: number | null = null;
    if (!noArticle) {
      bps = bpsFromPercentInput(rate);
      if (bps === null) {
        setMsg({ type: "err", text: "Rate must be a percentage, e.g. 10 or 7.5 — or tick 'no article' if the agreement has none for this nature." });
        return;
      }
    }
    const second = twoRates && !noArticle;
    const secondBps = second ? bpsFromPercentInput(secondRate) : null;
    if (second && secondBps === null) {
      setMsg({ type: "err", text: "The second rate must be a percentage, e.g. 15 or 12.5. Untick 'two rates' if the article has one." });
      return;
    }
    setSaving(true);
    try {
      const res = await api.treatyRates.upsert({
        country_code: country.trim().toUpperCase(),
        nature,
        rate_bps: noArticle ? null : bps,
        no_article: noArticle,
        article_ref: articleRef.trim() || null,
        notes: notes.trim() || null,
        rate_condition: second ? condition.trim() || null : null,
        second_rate_bps: secondBps,
        second_rate_condition: second ? secondCondition.trim() || null : null,
      });
      if (!res.success) throw new Error(res.error ?? "Could not save.");
      setMsg({ type: "ok", text: "Saved." });
      setShowForm(false);
      reset();
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Could not save." });
    } finally {
      setSaving(false);
    }
  }

  async function remove(row: TreatyRateRow) {
    setRowBusy(true);
    try {
    const ok = await confirmDialog({
      title: "Remove this reading?",
      message: `${row.country_code} · ${NATURE_LABELS[row.nature] ?? row.nature}. Bills already booked keep what they withheld — a deduction records what was true at the time, not what this table says today.`,
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.treatyRates.remove(row.id);
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Could not remove." });
    }
  } finally { setRowBusy(false); }
  }

  const list = useList(rows, {
    country: (r) => r.country_code,
    nature: (r) => NATURE_LABELS[r.nature] ?? r.nature,
    rate: (r) => r.rate_bps,
    article: (r) => r.article_ref,
    recorded: (r) => r.verified_on,
  });
  return (
    <>
      <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
        <Link href="/settings" className="inline-flex items-center gap-1 text-xs text-ps-label hover:text-ps-ink">
          <ChevronLeft size={14} /> Settings
        </Link>

        <PageHeader
          icon={<Globe2 size={18} className="text-brand" />}
          title="DTAA Treaty Rates"
          subtitle="Your firm&apos;s reading of the agreements it withholds under, one row per country and nature of income. Nothing is recorded for you: each agreement, with any notification that puts it or a change to it into effect (§90(1)), is yours to read, and a wrong rate too low disallows the whole expenditure under §40(a)(i). §90(2) then applies whichever comes to LESS IN TOTAL. Your treaty rate is a ceiling on the whole tax, so it carries no surcharge and no cess; the Act rate does. A treaty rate equal to the Act rate is therefore still the cheaper of the two."
          actions={mayChange ? (
            <button
              onClick={() => { reset(); setShowForm(true); }}
              className="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 bg-gold text-brand-dark text-sm rounded-lg hover:bg-gold-hover"
            >
              <Plus size={14} /> Add reading
            </button>
          ) : undefined}
        />

        <ReadOnlyNotice resource="tds" action="write" page="DTAA Treaty Rates" />

        {msg && (
          <div className={`text-xs px-3 py-2 rounded-lg ${msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
            {msg.text}
          </div>
        )}

        {showForm && (
          <div className="border border-ps-border rounded-xl p-4 space-y-3 bg-white shadow-sm">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium text-ps-ink">Record a reading</p>
              <button aria-label="Close the form" onClick={() => setShowForm(false)} className="text-ps-hint hover:text-ps-ink"><X size={16} /></button>
            </div>
            <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
              <div>
                <label htmlFor="tr-country" className="block text-xs font-medium text-ps-label mb-1">Country (ISO code)</label>
                <input id="tr-country" value={country} onChange={(e) => setCountry(e.target.value.toUpperCase())} maxLength={2} placeholder="AE"
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg font-mono focus:outline-none focus:ring-2 focus:ring-brand" />
              </div>
              <div>
                <label htmlFor="tr-nature" className="block text-xs font-medium text-ps-label mb-1">Nature of income</label>
                <select id="tr-nature" value={nature} onChange={(e) => setNature(e.target.value)}
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand">
                  <option value="">Select…</option>
                  {natures.map((n) => <option key={n} value={n}>{NATURE_LABELS[n] ?? n}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="tr-rate" className="block text-xs font-medium text-ps-label mb-1">Rate (%)</label>
                <input id="tr-rate" value={rate} onChange={(e) => setRate(e.target.value)} disabled={noArticle} placeholder="10"
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:bg-ps-bg disabled:text-ps-hint" />
              </div>
            </div>
            {read && (
              <TreatyArticleNote article={read}>
                <button type="button" onClick={() => fillFrom(read)} className="underline font-medium">Fill the boxes from this</button>
              </TreatyArticleNote>
            )}
            {!noArticle && (
              <label className="flex items-center gap-2 text-xs text-ps-label">
                <input type="checkbox" checked={twoRates} onChange={(e) => setTwoRates(e.target.checked)} className="rounded" />
                The article has two rates, each for a different payee or payment
              </label>
            )}
            {twoRates && !noArticle && (
              <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
                <div className="col-span-3 max-sm:col-span-1">
                  <label htmlFor="tr-condition" className="block text-xs font-medium text-ps-label mb-1">What the rate above is for</label>
                  <input id="tr-condition" value={condition} onChange={(e) => setCondition(e.target.value)} maxLength={300}
                    className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
                </div>
                <div>
                  <label htmlFor="tr-second-rate" className="block text-xs font-medium text-ps-label mb-1">Second rate (%)</label>
                  <input id="tr-second-rate" value={secondRate} onChange={(e) => setSecondRate(e.target.value)}
                    className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
                </div>
                <div className="col-span-2 max-sm:col-span-1">
                  <label htmlFor="tr-second-condition" className="block text-xs font-medium text-ps-label mb-1">What the second rate is for</label>
                  <input id="tr-second-condition" value={secondCondition} onChange={(e) => setSecondCondition(e.target.value)} maxLength={300}
                    className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
                </div>
                <p className="col-span-3 max-sm:col-span-1 text-2xs text-ps-hint">
                  Each supplier paid under this article then says which of the two it meets, on its own record. A bill is refused until it does.
                </p>
              </div>
            )}
            <label className="flex items-start gap-2 text-xs text-ps-label">
              <input type="checkbox" checked={noArticle} onChange={(e) => setNoArticle(e.target.checked)} className="rounded mt-0.5" />
              <span>
                The agreement has <strong>no article</strong> for this nature. Some have no
                fees-for-technical-services article: read the agreement and its protocols before you tick this. Without one the
                income is Article 7 business profits and not taxable in India without a permanent
                establishment. That is an answer, not a missing rate.
              </span>
            </label>
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <div>
                <label htmlFor="tr-article" className="block text-xs font-medium text-ps-label mb-1">Article relied on</label>
                <input id="tr-article" value={articleRef} onChange={(e) => setArticleRef(e.target.value)} placeholder="Article 12(2)"
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
              </div>
              <div>
                <label htmlFor="tr-notes" className="block text-xs font-medium text-ps-label mb-1">Notes</label>
                <input id="tr-notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="MFN position, protocol date, conditions…"
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button onClick={() => setShowForm(false)} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Cancel</button>
              <Button variant="plain" size="none" spinner={false} onClick={save} disabled={actionInFlight || !country || !nature} className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
                {saving ? "Saving…" : "Save reading"}
              </Button>
            </div>
          </div>
        )}

        {loading ? <TableSkeleton /> : rows.length === 0 ? (
          <div className="border border-dashed border-ps-border rounded-xl">
            <EmptyState
              className="py-10"
              title="No treaty readings recorded"
              description="Until a country and nature are recorded here, a bill for a non-resident vendor holding a Tax Residency Certificate is refused rather than withheld at the Act rate, which would over-deduct on a payment a treaty already covers."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["tds", "write"]} icon={<Plus size={14} />} label="Record a reading"
                    onClick={() => { reset(); setShowForm(true); }} />
                </EmptyStateActions>
              }
            />
          </div>
        ) : (
          <div className="border border-ps-border rounded-xl overflow-hidden bg-white shadow-sm">
            <ListSearch list={list} label="Search the treaty rates" />
            <table className="w-full text-sm">
              <thead className="bg-ps-bg text-xs text-ps-label">
                <tr>
                  <SortTh list={list} by="country" className="text-left px-4 py-2 font-medium">Country</SortTh>
                  <SortTh list={list} by="nature" className="text-left px-4 py-2 font-medium">Nature of income</SortTh>
                  <SortTh list={list} by="rate" className="text-right px-4 py-2 font-medium">Rate</SortTh>
                  <SortTh list={list} by="article" className="text-left px-4 py-2 font-medium">Article</SortTh>
                  <SortTh list={list} by="recorded" className="text-left px-4 py-2 font-medium">Recorded</SortTh>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {list.rows.map((r) => (
                  <tr key={r.id} className="border-t border-ps-border">
                    <td className="px-4 py-2 font-mono text-ps-ink">{r.country_code}</td>
                    <td className="px-4 py-2 text-ps-label">{NATURE_LABELS[r.nature] ?? r.nature}</td>
                    <td className="px-4 py-2 text-right">
                      {r.no_article
                        ? <span className="text-xs px-2 py-0.5 rounded-full bg-state-attention-surface text-state-attention">No article</span>
                        : <span className="font-medium text-ps-ink">{((r.rate_bps ?? 0) / 100).toFixed(2)}%</span>}
                      {r.second_rate_bps != null && (
                        <span className="block text-2xs text-ps-label">
                          {r.rate_condition}<br />
                          <span className="font-medium text-ps-ink">{(r.second_rate_bps / 100).toFixed(2)}%</span> {r.second_rate_condition}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-xs text-ps-label">{r.article_ref ?? "—"}</td>
                    <td className="px-4 py-2 text-xs text-ps-hint">{formatDate(r.verified_on)}</td>
                    <td className="px-4 py-2 text-right">
                      {mayChange && (
                        <Button variant="plain" size="none" spinner={false} disabled={actionInFlight} onClick={() => remove(r)} aria-label={`Remove ${r.country_code} ${r.nature}`}
                          className="text-ps-hint hover:text-state-problem"><Trash2 size={14} /></Button>
                      )}
                    </td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={6} />
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
