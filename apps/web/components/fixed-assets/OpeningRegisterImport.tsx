"use client";

/**
 * Bring a migrated client's assets over WITH the depreciation each already
 * carries, from a spreadsheet (accounting-18).
 *
 * WHAT WAS MISSING
 *   An asset could be added one way: the Add Asset drawer, which starts the
 *   accumulated depreciation at nil and posts a fresh acquisition. A client
 *   arriving from Tally has tens or hundreds of part-depreciated assets, and the
 *   only route to their real position was to let the depreciation runner charge
 *   every month since the purchase on top of what the opening balances carry.
 *
 * THIS SCREEN DECIDES NOTHING. Which category Schedule II holds, what basis an
 * asset gets, whether a position is possible for its cost, which code is already
 * on the register and what a re-upload means are
 * `domain/fixed_assets/opening_register`'s answers. What is here is the choice
 * the CA has to make before anything is sent (the date the figures are stated
 * as at — chosen, never defaulted, because it decides which month the next
 * depreciation run starts at), the shared import dialog, and the result.
 *
 * AND THE RESULT SAYS WHAT WAS NOT DONE. The server posts nothing to the ledger —
 * the register is the asset-by-asset breakup of balances the opening balances
 * carry — and says so in a sentence it serves. The two are then compared by the
 * server and the difference shown (POST-B-227). A quiet success would read as "the
 * balance sheet now carries these", which is exactly what it does not mean.
 */
import { useState } from "react";
import { Upload } from "lucide-react";
import { Modal } from "@/components/ui/modal";
import { Callout, GapList } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportMeta, ImportResult, ImportRow } from "@/components/CsvImportModal";
import { request, type ApiResp } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { formatDate, formatMonthYear } from "@/lib/dates/format";
import { RegisterLedgerFigures } from "@/components/fixed-assets/RegisterLedgerTieOut";
import { fetchIncomeTaxBlocks } from "@/lib/fixedAssets/fetchIncomeTaxBlocks";
import { offeredNames } from "@/lib/fixedAssets/incomeTaxBlocks";
import {
  buildOpeningRegisterRows, openingRegisterColumns, openingRegisterHeadline,
  openingRegisterCheckFrom, openingRegisterOutcome, openingRegisterWarnings, positionChoices,
  type OpeningRegisterResult, type PositionChoice,
} from "@/lib/fixedAssets/openingRegister";
import type { Body } from "@/lib/api/contract";

export function OpeningRegisterImportButton({ clientId, onImported }: {
  clientId: string;
  /** The register changed — reload whatever lists it. */
  onImported: () => void;
}) {
  const [step, setStep] = useState<"closed" | "choose" | "import" | "summary">("closed");
  const [choices, setChoices] = useState<PositionChoice[]>([]);
  const [asAt, setAsAt] = useState("");
  const [categories, setCategories] = useState<string[]>([]);
  const [blocks, setBlocks] = useState<string[]>([]);
  const [result, setResult] = useState<OpeningRegisterResult | null>(null);

  async function open() {
    setAsAt("");
    setResult(null);
    setChoices(positionChoices());
    setStep("choose");
    // The category list is the SERVER's; it only words a hint, so a failure to
    // ask for it costs a less specific hint and nothing else.
    try {
      const res = await request<ApiResp<unknown>>(
        `/api/fixed-assets/categories?client_id=${encodeURIComponent(clientId)}`);
      const names = res.success
        ? arrayOrEmpty<{ category?: unknown }>(res.data)
            .map((c) => c?.category)
            .filter((c): c is string => typeof c === "string")
        : [];
      setCategories(names);
    } catch {
      setCategories([]);
    }
    setBlocks(offeredNames(await fetchIncomeTaxBlocks(clientId)));
  }

  const yearOpened = choices.find((c) => c.value === asAt)?.yearOpened ?? null;

  async function send(rows: ImportRow[], meta: ImportMeta | undefined, dryRun: boolean): Promise<OpeningRegisterResult> {
    if (!asAt) throw new Error("Choose the date the accumulated depreciation is stated as at.");
    const res = await request<ApiResp<unknown>>("/api/fixed-assets/opening-register", {
      method: "POST",
      body: JSON.stringify({
        client_id: clientId,
        as_at: asAt,
        rows: buildOpeningRegisterRows(rows, meta?.rowNumbers),
        dry_run: dryRun,
      } satisfies Body<"POST /api/fixed-assets/opening-register">),
    });
    if (!res.success) throw new Error(res.error ?? "The import did not complete.");
    // `{}` passes a shape check and `.map` on it throws, so the lists are named.
    const data = objectWithLists<OpeningRegisterResult>(res.data, "rows", "by_category", "gaps");
    if (!data) throw new Error("The server's answer to the import could not be read.");
    return data;
  }

  async function handleImport(rows: ImportRow[], meta?: ImportMeta): Promise<ImportResult> {
    const data = await send(rows, meta, false);
    setResult(data);
    onImported();
    return openingRegisterOutcome(data);
  }

  const warnings = result ? openingRegisterWarnings(result) : [];

  return (
    <>
      <button
        type="button"
        onClick={open}
        className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-body px-3 py-1.5 rounded-lg hover:bg-ps-bg"
      >
        <Upload size={12} /> Import opening register
      </button>

      {step === "choose" && (
        <Modal title="Import an opening register" maxWidthClass="max-w-md"
               onClose={() => setStep("closed")}
               note="Assets brought over from the client's previous books, with the depreciation each already carries. Nothing is sent until you have chosen a file and seen the preview.">
          <div className="space-y-4 text-xs">
            <label className="block space-y-1.5">
              <span className="font-medium text-ps-body">
                The accumulated depreciation in your file is stated as at
              </span>
              <Select
                size="sm" className="pl-3 py-2"
                value={asAt}
                onChange={(e) => setAsAt(e.target.value)}
              >
                <option value="">Choose the date…</option>
                {choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </Select>
              <span className="block text-3xs text-ps-hint">
                The end of a month. The depreciation runner starts at the month after it.
                {yearOpened && <> This date is inside a financial year, so the file also gives what each asset had
                  accumulated on {formatDate(yearOpened)}: the rest of the year is charged from there.</>}
              </span>
            </label>
            <p className="text-3xs text-ps-hint">
              This records each asset with its own accumulated depreciation and posts
              nothing to the ledger. Uploading the same file again adds nothing twice: an
              asset code already on the register is skipped.
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setStep("closed")}
                      className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg">
                Cancel
              </button>
              <button type="button" disabled={!asAt} onClick={() => setStep("import")}
                      className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
                Choose the file…
              </button>
            </div>
          </div>
        </Modal>
      )}

      {step === "import" && asAt && (
        <CsvImportModal
          title="Import an opening asset register"
          columns={openingRegisterColumns(categories, blocks, yearOpened)}
          templateFilename="opening-asset-register-template.csv"
          onCheck={async (rows, meta) => openingRegisterCheckFrom(await send(rows, meta, true))}
          onImport={handleImport}
          onClose={() => setStep(result ? "summary" : "closed")}
          skippedHeading="Already on the register — skipped, so uploading the same file again adds nothing twice:"
        />
      )}

      {step === "summary" && result && (
        <Modal title="Opening register" maxWidthClass="max-w-2xl"
               onClose={() => setStep("closed")}>
          <div className="space-y-3 text-xs">
            <p className="text-ps-ink">{openingRegisterHeadline(result, formatPaise)}</p>

            {result.by_category.length > 0 && (
              <div className="ps-table-scroll">
                <table className="w-full text-xs border border-ps-border rounded-lg overflow-hidden">
                  <thead>
                    <tr className="bg-ps-bg text-ps-label">
                      <th className="px-3 py-2 text-left font-semibold">Class</th>
                      <th className="px-3 py-2 text-right font-semibold">Assets</th>
                      <th className="px-3 py-2 text-right font-semibold">Cost</th>
                      <th className="px-3 py-2 text-right font-semibold">Accumulated</th>
                      <th className="px-3 py-2 text-right font-semibold">Net block</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.by_category.map((c) => (
                      <tr key={c.asset_category} className="border-t border-ps-border">
                        <td className="px-3 py-1.5">{c.asset_category}</td>
                        <td className="px-3 py-1.5 text-right font-mono">{c.assets}</td>
                        <td className="px-3 py-1.5 text-right font-mono">{formatPaise(c.cost_paise)}</td>
                        <td className="px-3 py-1.5 text-right font-mono">{formatPaise(c.accumulated_paise)}</td>
                        <td className="px-3 py-1.5 text-right font-mono">{formatPaise(c.net_paise)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {result.created > 0 && result.ledger_note && (
              <Callout tone="note" title="Nothing was posted">
                {result.ledger_note}
              </Callout>
            )}

            <div className="space-y-2">
              <p className="font-semibold text-ps-body">The register and the ledger now</p>
              <RegisterLedgerFigures clientId={clientId} />
            </div>

            {result.created > 0 && result.next_depreciation_month && (
              <p className="text-ps-body">
                The next depreciation run starts at {formatMonthYear(`${result.next_depreciation_month}-01`)}, from each
                asset&apos;s stated position.
              </p>
            )}

            <GapList gaps={result.gaps} tone="withheld" title="Not recorded" bulleted />
            <GapList gaps={warnings} tone="attention" title="Check these" bulleted />

            <div className="flex justify-end">
              <button type="button" onClick={() => setStep("closed")}
                      className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover">
                Done
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
