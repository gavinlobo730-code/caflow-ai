"use client";

/**
 * POST-C-119: what a tax treaty's article says for one nature of income, beside the box a CA records it in, and which of an article's two rates
 * a supplier meets.
 *
 * The words and the rates are the server's (`domain/tds/treaty_articles`, read off the stored texts of the Singapore and UAE agreements). They
 * are for the CA to check and record: no bill is ever charged from them. What a bill is charged from is the firm's own reading, and where that
 * holds two rates the supplier says which it meets, in the reading's own words. Until it does the bill is refused, because the lower would
 * under-deduct and the higher would over-deduct.
 */
import { useEffect, useState } from "react";
import { api, type TreatyArticleRead, type TreatyRateRow } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";

/** 1250 as "12.5", for a box or a sentence. */
export const percentText = (bps: number): string => String(bps / 100);

export function TreatyArticleNote({ article, children }: { article: TreatyArticleRead; children?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-ps-border bg-ps-bg p-3 space-y-1 text-xs text-ps-body">
      <p className="font-medium text-ps-ink">{article.country}, {article.article}</p>
      {article.no_article ? <p>No article for this nature of income.</p> : article.second_rate_bps == null ? (
        <p>{percentText(article.rate_bps ?? 0)}%</p>
      ) : (
        <>
          <p>{percentText(article.rate_bps ?? 0)}%: {article.rate_condition}</p>
          <p>{percentText(article.second_rate_bps)}%: {article.second_rate_condition}</p>
        </>
      )}
      <p className="text-2xs text-ps-label">{article.note}</p>
      <p className="text-2xs text-ps-hint">Read from the Department&apos;s published text on {formatDate(article.read_on)}. Check it before you rely on it.</p>
      {children}
    </div>
  );
}

/** On a supplier: which of the recorded article's two rates it meets, or what a stored text says where nothing is recorded yet. */
export function SupplierTreatyRate({ country, nature, chosen, onChoose }: {
  country: string; nature: string; chosen: string; onChoose: (condition: string) => void;
}) {
  const [rows, setRows] = useState<TreatyRateRow[] | null>(null);
  const [read, setRead] = useState<TreatyArticleRead[]>([]);

  useEffect(() => {
    let live = true;
    api.treatyRates.list()
      .then((res) => {
        if (!live || !res?.success) return;
        setRows(arrayOrEmpty<TreatyRateRow>(res.data?.rates));
        setRead(arrayOrEmpty<TreatyArticleRead>(res.data?.articles_read));
      })
      .catch(() => { /* the bill asks the same question again, in words */ });
    return () => { live = false; };
  }, []);

  if (rows === null) return null;
  const at = (r: { country_code: string; nature: string }) => r.country_code === country.trim().toUpperCase() && r.nature === nature;
  const row = rows.find(at);
  if (!row) {
    const article = read.find(at);
    return article ? <TreatyArticleNote article={article} /> : null;
  }
  if (row.second_rate_bps == null) return null;
  const conditions = [row.rate_condition ?? "", row.second_rate_condition ?? ""];
  const known = conditions.includes(chosen);
  return (
    <div>
      <label htmlFor="treaty-condition" className="block text-xs font-medium text-ps-label mb-1">Which treaty rate this supplier meets</label>
      <select id="treaty-condition" value={known ? chosen : ""} onChange={(e) => onChoose(e.target.value)}
        className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand">
        <option value="">Not chosen</option>
        <option value={conditions[0]}>{percentText(row.rate_bps ?? 0)}%: {conditions[0]}</option>
        <option value={conditions[1]}>{percentText(row.second_rate_bps)}%: {conditions[1]}</option>
      </select>
      {!known && (
        <p className="text-2xs text-state-attention mt-0.5">
          {chosen ? "What was chosen before is no longer one of the two. " : ""}A bill for this supplier is refused until one is chosen.
        </p>
      )}
    </div>
  );
}
